#!/usr/bin/env python3
r"""Mr.PM 本地服务 —— 前端页面和引擎之间的那一层。

只做一件事：把引擎吐出的 JSON 原样通过 HTTP 交给浏览器。
不碰文件、不执行任何操作，真活仍然全在 engine.py 里。

  python mrpm.py serve
  python mrpm.py serve --root "D:\My File\Cursor Project" --port 8765 --open

零依赖（只用标准库）。只监听 127.0.0.1，不对外网开放。

接口
----
  GET /api/health                  引擎连通性
  GET /api/projects                项目列表（含体积、类型、venv/git 标记）
  GET /api/residue?project=<path>  只读清点这个项目在 Cursor 里的残留
  GET /api/reports                 报告目录清单
  GET /api/report?name=<file>      取一份报告的内容
  GET /                            静态页面（webui/）
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import re
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
WEBUI = os.path.join(HERE, "webui")
REPORT_DIR = os.path.join(HERE, "reports")

# 自己不算受管项目
NOT_A_PROJECT = {"Mr.PM", "__pycache__", "node_modules", ".git"}

CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
    ".woff2": "font/woff2",
    ".map": "application/json; charset=utf-8",
}


def default_root() -> str:
    r"""Mr.PM 在 ...\Cursor Project\Project Managing\Mr.PM，项目们和 Project Managing 同级。"""
    return os.path.dirname(os.path.dirname(HERE))


def dir_stats(path: str) -> tuple[int, int]:
    files = 0
    total = 0
    for base, dirs, names in os.walk(path):
        dirs[:] = [d for d in dirs if d not in ("__pycache__", ".git")]
        for name in names:
            try:
                total += os.path.getsize(os.path.join(base, name))
                files += 1
            except OSError:
                pass
    return files, total


def _marks_of(folder: str) -> tuple[set[str], bool]:
    marks: set[str] = set()
    has_venv = False
    try:
        for name in os.listdir(folder):
            low = name.lower()
            full = os.path.join(folder, name)
            if os.path.isdir(full):
                if low in (".venv", "venv"):
                    has_venv = True
                continue
            if low.endswith((".py", ".pyw")):
                marks.add("py")
            elif low == "package.json":
                marks.add("web")
            elif low.endswith((".sln", ".vcxproj", ".cmakelists.txt",
                               ".cpp", ".cc", ".c", ".h", ".hpp")):
                marks.add("cpp")
    except OSError:
        pass
    return marks, has_venv


def detect_kind(path: str) -> tuple[str, bool]:
    """靠几个标志文件猜项目类型 —— 只用于列表上的小徽标，不是判定。

    顶层没有标志文件时再看一层子目录：Job 这种「容器」里装着 LD_RG4F1，
    不往下一层看就全是「—」，列表等于没信息。
    """
    marks, has_venv = _marks_of(path)
    nested = False
    try:
        subs = [n for n in sorted(os.listdir(path), key=str.lower)
                if n not in NOT_A_PROJECT and not n.startswith(".")
                and os.path.isdir(os.path.join(path, n))]
    except OSError:
        subs = []
    for sub in subs[:12]:
        m2, v2 = _marks_of(os.path.join(path, sub))
        if m2 or v2:
            nested = True
            marks |= m2
            has_venv = has_venv or v2
    order = ["py", "cpp", "web"]
    label = "+".join(m for m in order if m in marks) or "—"
    if nested:
        label = "容器·" + label
    return label + ("+venv" if has_venv else ""), has_venv


def project_of(entry_path: str, name: str) -> dict:
    files, size = dir_stats(entry_path)
    try:
        mtime = int(os.path.getmtime(entry_path))
    except OSError:
        mtime = 0
    kind, has_venv = detect_kind(entry_path)
    return {
        "name": name,
        "path": os.path.abspath(entry_path),
        "files": files,
        "bytes": size,
        "kind": kind,
        "has_venv": has_venv,
        "has_git": os.path.isdir(os.path.join(entry_path, ".git")),
        "mtime": mtime,
    }


def list_projects(root: str) -> list[dict]:
    out: list[dict] = []
    if not os.path.isdir(root):
        return out
    for name in sorted(os.listdir(root), key=str.lower):
        full = os.path.join(root, name)
        if not os.path.isdir(full):
            continue
        if name in NOT_A_PROJECT or name.startswith("."):
            continue
        try:
            out.append(project_of(full, name))
        except OSError:
            continue
    return out


def engine_call(requests: list[dict]) -> tuple[dict, str]:
    """借 mrpm 的桥跑一次引擎，顺手把它的终端输出收走（HTTP 里不需要进度条）。"""
    import mrpm

    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        res = mrpm.call_engine(requests, quiet_progress=True)
    return res, buf.getvalue().strip()


def list_reports() -> list[dict]:
    out: list[dict] = []
    if not os.path.isdir(REPORT_DIR):
        return out
    for name in os.listdir(REPORT_DIR):
        if not name.endswith(".md"):
            continue
        full = os.path.join(REPORT_DIR, name)
        try:
            st = os.stat(full)
        except OSError:
            continue
        stem = name[:-3]
        m = re.match(r"^([a-z]+)-(\d{8}-\d{6})", stem)
        out.append({
            "name": name,
            "kind": m.group(1) if m else "report",
            "stamp": m.group(2) if m else "",
            "bytes": st.st_size,
            "mtime": int(st.st_mtime),
        })
    out.sort(key=lambda r: (r["stamp"], r["mtime"]), reverse=True)
    return out


class Handler(BaseHTTPRequestHandler):
    server_version = "MrPM/0.1"
    root = ""
    _apply_lock = threading.Lock()

    # --- 基础设施 ---------------------------------------------------------
    def log_message(self, fmt: str, *args) -> None:
        sys.stderr.write("  · %s\n" % (fmt % args))

    def _json(self, obj, status: int = 200) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def _text(self, text: str, status: int = 200,
              ctype: str = "text/plain; charset=utf-8") -> None:
        body = text.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    # --- 路由 -------------------------------------------------------------
    def do_OPTIONS(self) -> None:  # 给将来 Vite 开发服务器用
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.end_headers()

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)
        try:
            if path.startswith("/api/"):
                self.route_api(path, qs)
            else:
                self.route_static(path)
        except BrokenPipeError:
            pass
        except Exception as exc:  # 任何异常都要变成 JSON，不要让页面拿到空响应
            self._json({"error": f"{type(exc).__name__}: {exc}"}, 500)

    def do_POST(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        try:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length else b"{}"
            body = json.loads(raw.decode("utf-8"))
            if parsed.path == "/api/ops/plan":
                self.route_plan(body)
                return
            if parsed.path == "/api/ops/apply":
                self.route_apply(body)
                return
            if parsed.path == "/api/scan":
                self.route_scan(body)
                return
            if parsed.path == "/api/reports/rescan":
                self.route_rescan(body)
                return
            self._json({"error": f"未知接口 {parsed.path}"}, 404)
        except BrokenPipeError:
            pass
        except Exception as exc:
            self._json({"error": f"{type(exc).__name__}: {exc}"}, 400)

    def route_plan(self, body: dict) -> None:
        mode = body.get("mode")
        if mode == "move":
            if not body.get("src") or not body.get("dst"):
                self._json({"error": "move 计划需要 src 和 dst"}, 400)
                return
            req = {"op": "move", "src": body["src"], "dst": body["dst"],
                   "apply": False, "create_parents": True}
        elif mode == "merge":
            if not body.get("srcs") or not body.get("dst"):
                self._json({"error": "merge 计划需要 srcs 和 dst"}, 400)
                return
            req = {"op": "merge", "mode": body.get("merge_mode", "into"),
                   "srcs": body["srcs"], "dst": body["dst"],
                   "deep": bool(body.get("deep", False)),
                   "on_conflict": body.get("on_conflict", "abort"),
                   "apply": False}
        else:
            self._json({"error": "mode 只能是 move 或 merge"}, 400)
            return
        result, log_text = engine_call([req])
        event = result.get("events", {}).get(mode)
        if event is None:
            errs = result.get("errors") or []
            self._json(self._engine_failure(errs, log_text), 400)
            return
        self._json({"mode": mode, "plan": event, "engine_log": log_text})

    @staticmethod
    def _engine_failure(errs: list[str], log_text: str) -> dict:
        """把引擎的异常翻译成人话：拦截原因才是用户要看的，不是「没返回」。"""
        msg = errs[0] if errs else "引擎没有返回结果"
        for prefix in ("ValueError: ", "FileNotFoundError: ", "PermissionError: "):
            if msg.startswith(prefix):
                msg = msg[len(prefix):]
                break
        detail = errs[1:] if len(errs) > 1 else []
        return {"error": msg, "detail": detail, "engine_log": log_text}

    def route_scan(self, body: dict) -> None:
        """只读扫描。参数与 CLI 的 scan 一致：old（可多个）/ new / root。"""
        old = body.get("old") or []
        if isinstance(old, str):
            old = [old]
        new = body.get("new")
        if not old or not new:
            self._json({"error": "scan 需要 old（一个或多个旧根）和 new"}, 400)
            return
        req = {"op": "scan", "old_roots": old, "new_root": new,
               "root": body.get("root") or new,
               "only": body.get("only") or "all",
               "doc_mode": "list" if body.get("with_docs") else "fold"}
        result, log_text = engine_call([req])
        event = result.get("events", {}).get("scan")
        if event is None:
            self._json(self._engine_failure(result.get("errors") or [], log_text), 400)
            return
        self._json({"scan": event, "engine_log": log_text})

    def route_apply(self, body: dict) -> None:
        """真正动刀的唯一入口。

        三道闸：confirm=true、串行锁、引擎自己再校验一次。
        计划是只读的，执行是另一件事 —— 中间人可能改过目录，
        所以引擎收到的是完整参数，而不是"照着刚才的计划搬"。
        """
        import mrpm

        if body.get("confirm") is not True:
            self._json({"error": "执行必须带 confirm=true —— 先看计划，再确认"}, 400)
            return
        mode = body.get("mode")
        if mode not in ("move", "merge"):
            self._json({"error": "mode 只能是 move 或 merge"}, 400)
            return
        if mode == "merge" and (body.get("merge_mode") or "into") != "into":
            self._json({"error": "这一批界面只放行「目录合并 into」；"
                                 "归并容器请用命令 mrpm.py merge --mode container"}, 400)
            return

        if not Handler._apply_lock.acquire(blocking=False):
            self._json({"error": "另一个执行正在进行，等它跑完再点"}, 409)
            return
        try:
            if mode == "move":
                src, dst = body.get("src"), body.get("dst")
                if not src or not dst:
                    self._json({"error": "move 需要 src 和 dst"}, 400)
                    return
                reqs = [{"op": "move", "src": src, "dst": dst,
                         "apply": True, "create_parents": True},
                        {"op": "scan", "old_roots": [src], "new_root": dst,
                         "root": dst, "only": "all", "doc_mode": "fold"}]
            else:
                srcs, dst = body.get("srcs") or [], body.get("dst")
                if not srcs or not dst:
                    self._json({"error": "merge 需要 srcs 和 dst"}, 400)
                    return
                reqs = [{"op": "merge", "mode": "into", "srcs": srcs, "dst": dst,
                         "on_conflict": body.get("on_conflict") or "abort",
                         "deep": bool(body.get("deep")), "apply": True},
                        {"op": "scan", "old_roots": srcs, "new_root": dst,
                         "root": dst, "only": "all", "doc_mode": "fold"}]

            result, log_text = engine_call(reqs)
            events = result.get("events", {})
            main = events.get(mode)
            if main is None:
                self._json(self._engine_failure(result.get("errors") or [], log_text), 400)
                return
            scan = events.get("scan")

            blocked = (mode == "move" and not main.get("ok")) or \
                      (mode == "merge" and bool(main.get("conflicts")) and not main.get("applied"))

            written: list[str] = []
            md = ""
            if not blocked:
                payload = {mode: main}
                if scan:
                    payload["scan"] = scan
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    # prune=False：执行记录是证据，不能因为"报告只留一份"被后来的操作抹掉
                    written = mrpm.write_reports(mode, payload, prune=False)
                for p in written:
                    if p.endswith(".md") and (mode != "merge" or p.endswith("-merge.md")):
                        try:
                            with open(p, "r", encoding="utf-8") as fh:
                                md = fh.read()
                        except OSError:
                            md = ""
                        break

            self._json({
                "mode": mode, "blocked": blocked,
                "result": main, "scan": scan,
                "written": [os.path.basename(p) for p in written],
                "report": next((os.path.basename(p) for p in written
                                if p.endswith(".md") and (mode != "merge" or p.endswith("-merge.md"))), ""),
                "md": md, "engine_log": log_text,
            })
        finally:
            Handler._apply_lock.release()

    def route_rescan(self, body: dict) -> None:
        """拿已有扫描报告里的参数再扫一遍，顺便落一份新报告。只读 + 写报告。"""
        import mrpm

        name = os.path.basename(body.get("name") or "")
        if not name.endswith(".json"):
            self._json({"error": "重新扫描只支持 .json 扫描报告"}, 400)
            return
        full = os.path.join(REPORT_DIR, name)
        if not os.path.isfile(full):
            self._json({"error": f"没有这份报告: {name}"}, 404)
            return
        try:
            # utf-8-sig：Windows 下手滑用记事本存过一次就有 BOM，不能因此读不了
            with open(full, "r", encoding="utf-8-sig") as fh:
                old = json.load(fh)
        except (OSError, ValueError) as exc:
            self._json({"error": f"读不了这份报告: {exc}"}, 400)
            return
        if not (old.get("old_roots") and old.get("new_root") and old.get("root")):
            self._json({"error": "这份报告里没有扫描参数（不是 scan 报告？）"}, 400)
            return

        req = {"op": "scan", "old_roots": old["old_roots"], "new_root": old["new_root"],
               "root": old["root"], "only": old.get("only") or "all",
               "doc_mode": old.get("doc_mode") or "fold"}
        result, log_text = engine_call([req])
        scan = result.get("events", {}).get("scan")
        if scan is None:
            self._json(self._engine_failure(result.get("errors") or [], log_text), 400)
            return

        # 只新增，不清理：write_reports 会执行「报告只留一份」的策略，
        # 在界面上点按钮不该顺手把别人的报告删掉。
        stamp = time.strftime("%Y%m%d-%H%M%S")
        base = os.path.join(REPORT_DIR, f"scan-{stamp}")
        written = [base + ".json", base + ".md"]
        with open(written[0], "w", encoding="utf-8") as fh:
            json.dump(scan, fh, ensure_ascii=False, indent=2)
        with open(written[1], "w", encoding="utf-8") as fh:
            fh.write(mrpm.buglist_md(scan))
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            mrpm.append_history("scan", {"scan": scan}, written)

        md_name = os.path.basename(written[1])
        md = ""
        try:
            with open(written[1], "r", encoding="utf-8") as fh:
                md = fh.read()
        except OSError:
            md = ""
        self._json({"scan": scan, "report": md_name, "md": md,
                    "written": [os.path.basename(p) for p in written],
                    "engine_log": log_text})

    def route_api(self, path: str, qs: dict) -> None:
        one = lambda k, d=None: (qs.get(k) or [d])[0]

        if path == "/api/health":
            res, _ = engine_call([{"op": "ping"}])
            self._json({"ok": bool(res.get("ok")), "root": self.root,
                        "engine": os.environ.get("MRPM_ENGINE_EXE") or "python",
                        "engine_info": res.get("events", {}).get("ping")})
            return

        if path == "/api/projects":
            root = os.path.abspath(one("root") or self.root)
            self._json({"root": root, "projects": list_projects(root)})
            return

        if path == "/api/residue":
            project = one("project")
            if not project:
                self._json({"error": "缺少 project 参数"}, 400)
                return
            req = {"op": "residue", "project": project}
            if one("search_root"):
                req["search_root"] = one("search_root")
            res, log_text = engine_call([req])
            if "residue" not in res.get("events", {}):
                self._json({"error": "引擎没有返回清点结果",
                            "detail": res.get("errors") or log_text}, 500)
                return
            plan = res["events"]["residue"]
            plan.pop("cursor_paths", None)  # 内部路径不往前端扔
            self._json(plan)
            return

        if path == "/api/reports":
            self._json({"reports": list_reports(), "dir": REPORT_DIR})
            return

        if path == "/api/report":
            name = one("name")
            if not name:
                reports = list_reports()
                name = reports[0]["name"] if reports else ""
            safe = os.path.basename(name or "")
            full = os.path.join(REPORT_DIR, safe)
            if not safe or not os.path.isfile(full):
                self._json({"error": f"没有这份报告: {safe}"}, 404)
                return
            with open(full, "r", encoding="utf-8-sig", errors="replace") as fh:
                self._json({"name": safe, "md": fh.read()})
            return

        self._json({"error": f"未知接口 {path}"}, 404)

    def route_static(self, path: str) -> None:
        rel = urllib.parse.unquote(path).lstrip("/") or "index.html"
        if rel.endswith("/"):
            rel += "index.html"
        full = os.path.normpath(os.path.join(WEBUI, rel))
        if not (full == WEBUI or full.startswith(WEBUI + os.sep)) or not os.path.isfile(full):
            self._json({"error": f"静态文件不存在: {rel}",
                        "hint": f"把页面放在 {WEBUI}"}, 404)
            return
        ext = os.path.splitext(full)[1].lower()
        with open(full, "rb") as fh:
            body = fh.read()
        self.send_response(200)
        self.send_header("Content-Type", CONTENT_TYPES.get(ext, "application/octet-stream"))
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)


def run(host: str = "127.0.0.1", port: int = 8765, root: str | None = None,
        open_browser: bool = False) -> int:
    if not os.path.isdir(WEBUI):
        os.makedirs(WEBUI, exist_ok=True)
    Handler.root = os.path.abspath(root or default_root())
    srv = ThreadingHTTPServer((host, port), Handler)
    url = f"http://{host}:{port}/"
    print()
    print("=" * 74)
    print(" Mr.PM 本地服务")
    print("=" * 74)
    print(f"  地址     {url}")
    print(f"  项目根   {Handler.root}")
    print(f"  页面     {WEBUI}")
    print(f"  报告     {REPORT_DIR}")
    print("  Ctrl+C 停止")
    print()
    if open_browser:
        import threading
        import webbrowser
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n  已停止")
    finally:
        srv.server_close()
    return 0


if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser(prog="serve", description="Mr.PM 本地服务")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--root", default=None, help="受管项目的根目录")
    ap.add_argument("--open", action="store_true", help="启动后自动打开浏览器")
    a = ap.parse_args()
    raise SystemExit(run(a.host, a.port, a.root, a.open))
