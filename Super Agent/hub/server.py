#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""server.py — Super Agent Hub 后端（S3）。

零依赖（Python 标准库）。聚合 Harness 的 runs/*.json 与各项目 SPEC/TASKS/PROGRESS，
对外提供任务列、交付物、运行记录与 SSE 事件流。契约见 PMO/契约与验收.md。

启动：
    python server.py                        # 127.0.0.1:8770
    python server.py --port 8770 --bind 0.0.0.0 --token <TOKEN>   # 云服形态

接口：
    GET /api/health
    GET /api/tasks
    GET /api/deliverables
    GET /api/runs?limit=100
    GET /api/batches?project=<可选>&limit=50
    GET /api/events           SSE，支持 Last-Event-ID 补发
    GET /                     看板前端
"""

from __future__ import annotations

import argparse
import json
import os
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import store
import turns

HERE = Path(__file__).resolve().parent
MAX_EVENTS = 500

STATE = {
    "seq": 0,
    "events": [],          # [{seq, ts, type, data}]
    "lock": threading.Lock(),
    "signature": None,
}
STORE = store.FileStore()
CONFIG = {"token": None, "bind": "127.0.0.1", "port": 8770}
LOG_SINK = None
MAX_LOG_BYTES = 5 * 1024 * 1024
LOG_BACKUP_COUNT = 3


class LogSink:
    """控制台行为不变；每条输出额外追加到文件，并在写入前按大小轮转。"""

    def __init__(self, path: str, max_bytes: int = MAX_LOG_BYTES, backups: int = LOG_BACKUP_COUNT):
        self.path = Path(path).expanduser()
        self.max_bytes = max_bytes
        self.backups = backups
        self.lock = threading.Lock()
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass

    def emit(self, message: str) -> None:
        print(message)
        with self.lock:
            try:
                self._rotate_if_needed()
                with self.path.open("a", encoding="utf-8") as handle:
                    handle.write(message + "\n")
            except OSError as exc:
                print(f"[警告] 日志文件写入失败：{exc}")

    def _rotate_if_needed(self) -> None:
        try:
            if not self.path.exists() or self.path.stat().st_size <= self.max_bytes:
                return
            oldest = self.path.with_name(f"{self.path.name}.{self.backups}")
            if oldest.exists():
                oldest.unlink()
            for index in range(self.backups - 1, 0, -1):
                source = self.path.with_name(f"{self.path.name}.{index}")
                target = self.path.with_name(f"{self.path.name}.{index + 1}")
                if source.exists():
                    if target.exists():
                        target.unlink()
                    os.replace(source, target)
            first = self.path.with_name(f"{self.path.name}.1")
            if first.exists():
                first.unlink()
            os.replace(self.path, first)
        except OSError as exc:
            print(f"[警告] 日志轮转失败：{exc}")


def emit(message: str = "") -> None:
    sink = LOG_SINK
    if sink is None:
        print(message)
    else:
        sink.emit(message)


class HubHTTPServer(ThreadingHTTPServer):
    # Windows 下显式关闭地址复用，确保旧实例占用端口时第二个进程收到 10048。
    allow_reuse_address = False


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def push_event(etype: str, data: dict) -> None:
    with STATE["lock"]:
        STATE["seq"] += 1
        STATE["events"].append({"seq": STATE["seq"], "ts": now_iso(), "type": etype, "data": data})
        if len(STATE["events"]) > MAX_EVENTS:
            del STATE["events"][: len(STATE["events"]) - MAX_EVENTS]


def snapshot_signature() -> tuple:
    """用文件 mtime 与数量做轻量变更检测，避免每 2 秒重算两遍。"""
    sig = []
    if store.RUNS.exists():
        for proj in sorted(store.RUNS.iterdir()):
            if proj.is_dir():
                files = sorted(proj.glob("*.json"))
                sig.append((proj.name, len(files), files[-1].stat().st_mtime if files else 0))
    for path in STORE.project_paths().values():
        for name in ("TASKS.md", "PROGRESS.md"):
            f = path / "docs" / "harness" / name
            sig.append((path.name, name, f.stat().st_mtime if f.exists() else 0))
    return tuple(sig)


def watcher(interval: float = 2.0) -> None:
    while True:
        try:
            sig = snapshot_signature()
            if STATE["signature"] is None:
                STATE["signature"] = sig
            elif sig != STATE["signature"]:
                STATE["signature"] = sig
                snap = store.build_snapshot(STORE)
                counts = {}
                for t in snap["tasks"]:
                    counts[t["state"]] = counts.get(t["state"], 0) + 1
                push_event("board.changed", {"counts": counts, "tasks": len(snap["tasks"])})
                for t in snap["tasks"]:
                    push_event("task.update", {
                        "task_id": t["task"], "project": t["project"], "status": t["state"],
                        "lane": t["lane"], "executor": t["executor"], "attempts": t["attempts"],
                        "finished_at": t["finished_at"],
                    })
        except Exception as exc:  # 守护线程不得因单次异常退出
            push_event("hub.error", {"message": str(exc)[:300]})
        time.sleep(interval)


class Handler(BaseHTTPRequestHandler):
    server_version = "SuperAgentHub/0.1"

    def log_message(self, fmt, *args):  # 安静一点，且不得把 token 写进日志
        if "/api/events" in self.path:
            return
        safe = urlparse(self.path).path
        emit(f"[hub] {self.address_string()} {self.command} {safe} -> {args[1] if len(args) > 1 else ''}")

    # ---- 工具 ----
    def _authorized(self) -> bool:
        token = CONFIG["token"]
        if not token:
            return True
        q = parse_qs(urlparse(self.path).query)
        if q.get("token", [""])[0] == token:
            return True
        return self.headers.get("Authorization", "") == f"Bearer {token}"

    def _json(self, payload: dict, code: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _file(self, path: Path, ctype: str) -> None:
        if not path.is_file():
            self._json({"error": "not found"}, 404)
            return
        body = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    # ---- 路由 ----
    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"

        if path == "/":
            self._file(HERE / "index.html", "text/html; charset=utf-8")
            return
        if path == "/api/health":
            self._json({"ok": True, "seq": STATE["seq"], "storage": STORE.name, "token": bool(CONFIG["token"])})
            return
        if not self._authorized():
            self._json({"error": "unauthorized"}, 401)
            return
        if path == "/api/tasks":
            self._json(store.build_snapshot(STORE))
            return
        if path == "/api/deliverables":
            self._json(store.build_deliverables(STORE))
            return
        if path == "/api/runs":
            raw_limit = parse_qs(parsed.query).get("limit", ["100"])[0]
            try:
                limit = int(raw_limit)
            except (TypeError, ValueError):
                limit = 100
            limit = max(1, min(limit, 1000))
            runs = STORE.load_runs()[:limit]
            for r in runs:
                r.pop("_mtime", None)
            self._json({"generated_at": now_iso(), "runs": runs})
            return
        if path == "/api/batches":
            q = parse_qs(parsed.query)
            project = (q.get("project") or [""])[0].strip() or None
            raw_limit = q.get("limit", ["50"])[0]
            try:
                limit = int(raw_limit)
            except (TypeError, ValueError):
                limit = 50
            limit = max(1, min(limit, 500))
            batches = STORE.load_batches(project=project, limit=limit)
            self._json({"generated_at": now_iso(), "batches": batches})
            return
        if path == "/api/turns":
            q = parse_qs(parsed.query)
            project = (q.get("project") or [""])[0]
            task = (q.get("task") or [""])[0]
            if not project or not task:
                self._json({"error": "project 或 task 缺失"}, 400)
                return
            record = next(
                (r for r in STORE.load_runs() if r.get("_project") == project and r.get("task") == task),
                None,
            )
            if record is None:
                self._json({"error": "run record not found"}, 404)
                return
            self._json(turns.load_turns(record))
            return
        if path == "/api/diff":
            q = parse_qs(parsed.query)
            alias = (q.get("project") or [""])[0]
            rel = (q.get("path") or [""])[0]
            proj = STORE.project_paths().get(alias)
            if not proj or not rel:
                self._json({"error": "project 或 path 缺失/未知"}, 400)
                return
            self._json(STORE.git_diff(proj, rel))
            return
        if path == "/api/events":
            self._sse(parsed)
            return
        self._json({"error": "not found", "path": path}, 404)

    # ---- SSE ----
    def _sse(self, parsed) -> None:
        if not self._authorized():
            self._json({"error": "unauthorized"}, 401)
            return
        last_id = 0
        q = parse_qs(parsed.query)
        if q.get("last_event_id"):
            try:
                last_id = int(q["last_event_id"][0])
            except ValueError:
                last_id = 0
        hdr = self.headers.get("Last-Event-ID")
        if hdr:
            try:
                last_id = max(last_id, int(hdr))
            except ValueError:
                pass

        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.end_headers()

        def send(ev: dict) -> None:
            chunk = f"id: {ev['seq']}\ndata: {json.dumps(ev, ensure_ascii=False)}\n\n"
            self.wfile.write(chunk.encode("utf-8"))
            self.wfile.flush()

        try:
            with STATE["lock"]:
                replay = [e for e in STATE["events"] if e["seq"] > last_id]
            for ev in replay:
                send(ev)
            cursor = STATE["seq"]
            idle = 0.0
            while True:
                time.sleep(0.5)
                with STATE["lock"]:
                    fresh = [e for e in STATE["events"] if e["seq"] > cursor]
                for ev in fresh:
                    send(ev)
                    cursor = ev["seq"]
                    idle = 0.0
                if not fresh:
                    idle += 0.5
                    if idle >= 15:
                        self.wfile.write(b": ping\n\n")
                        self.wfile.flush()
                        idle = 0.0
        except (BrokenPipeError, ConnectionResetError):
            return


def main() -> int:
    ap = argparse.ArgumentParser(description="Super Agent Hub 后端")
    ap.add_argument("--bind", default=os.environ.get("HUB_BIND", "127.0.0.1"))
    ap.add_argument("--port", type=int, default=int(os.environ.get("HUB_PORT", "8770")))
    ap.add_argument("--token", default=os.environ.get("HUB_TOKEN"))
    ap.add_argument("--storage", default=os.environ.get("HUB_STORAGE", "file"),
                    help="存储后端：file（本地文件，默认）或 memory（启动内存快照）")
    ap.add_argument("--log-file", default=os.environ.get("HUB_LOG_FILE", ""),
                    help="同时追加写入的日志文件；为空则只输出到控制台")
    ap.add_argument("--allow-insecure-no-token", dest="allow_insecure", action="store_true",
                    help="绑定非回环地址时允许无 token（不建议）")
    args = ap.parse_args()

    global STORE, LOG_SINK
    if args.log_file.strip():
        LOG_SINK = LogSink(args.log_file.strip())

    try:
        STORE = store.create_storage(args.storage)
    except ValueError as exc:
        emit(f"[错误] {exc}")
        return 2

    CONFIG.update({"bind": args.bind, "port": args.port, "token": args.token})

    loopback = args.bind in ("127.0.0.1", "localhost", "::1")
    if not loopback and not args.token and not args.allow_insecure:
        emit("[错误] 绑定非回环地址时必须同时提供 --token（或用 --allow-insecure-no-token 显式确认风险）。")
        return 2
    threading.Thread(target=watcher, daemon=True).start()

    try:
        httpd = HubHTTPServer((args.bind, args.port), Handler)
    except OSError as exc:
        if getattr(exc, "winerror", None) == 10048:
            emit(f"[错误] 端口 {args.port} 已被占用（可能已有 Hub 在运行）。查看占用：Get-NetTCPConnection -LocalPort {args.port} -State Listen。如需服务新代码请先结束旧进程再启动。")
        else:
            emit(str(exc))
        return 3

    shown = "127.0.0.1" if args.bind in ("0.0.0.0", "") else args.bind
    emit(f"[hub] 启动：pid={os.getpid()} http://{shown}:{args.port}  (bind={args.bind}, storage={STORE.name}, token={'on' if args.token else 'off'})")
    emit(f"[hub] 数据源：{store.RUNS}")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        emit("\n[hub] 已停止")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
