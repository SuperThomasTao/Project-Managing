#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Harness AI — API Management 本地管理界面（零依赖，仅 Python 标准库）。

用法:
    python server.py                       # 默认 http://127.0.0.1:8765 并自动打开浏览器
    python server.py --port 9000 --no-browser
    python server.py --apis <apis.json> --env-file <.env>   # 指向自定义文件（测试用）

管理对象（与 run_worker.py 读写同一份数据）:
    Harness AI/config/apis.json   多 API 注册表（命名/别名/模型/Key/兜底链/启停）
    Harness AI/.env               Key 环境变量（界面只显示「是否已配置」，绝不回显 Key 值）
"""

from __future__ import annotations

import argparse
import json
import re
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
HARNESS_ROOT = APP_DIR.parent
DEFAULT_APIS = HARNESS_ROOT / "config" / "apis.json"
DEFAULT_ENV = HARNESS_ROOT / ".env"
INDEX = APP_DIR / "index.html"

CFG = {"apis_path": DEFAULT_APIS, "env_path": DEFAULT_ENV}
_lock = threading.Lock()
ENV_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.]*$")


def _clean_env_name(var: str) -> str:
    var = str(var or "").strip()
    if var and not ENV_NAME_RE.match(var):
        raise ValueError("环境变量名只能由字母、数字、下划线、点组成，且不能以数字开头")
    return var


# ---------------- .env 读写 ----------------

def read_env() -> dict:
    p = CFG["env_path"]
    out = {}
    if p.exists():
        for raw in p.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            out[k.strip()] = v.split("#", 1)[0].strip()
    return out


def set_env_var(name: str, value: str) -> None:
    p = CFG["env_path"]
    lines = p.read_text(encoding="utf-8").splitlines() if p.exists() else []
    done = False
    for i, raw in enumerate(lines):
        s = raw.strip()
        if s and not s.startswith("#") and "=" in s and s.split("=", 1)[0].strip() == name:
            lines[i] = f"{name}={value}"
            done = True
            break
    if not done:
        lines.append(f"{name}={value}")
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")


# ---------------- apis.json 读写 ----------------

def load_cfg() -> dict:
    p = CFG["apis_path"]
    if not p.exists():
        return {"version": 1, "default": None, "apis": []}
    data = json.loads(p.read_text(encoding="utf-8"))
    data.setdefault("apis", [])
    return data


def save_cfg(data: dict) -> None:
    p = CFG["apis_path"]
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(p)


def find_entry(apis: list, key: str):
    for e in apis:
        if key in (e.get("id"), e.get("name")) or key in (e.get("aliases") or []):
            return e
    return None


def next_id(apis: list) -> str:
    n = 1
    ids = {str(e.get("id")) for e in apis}
    while f"api{n}" in ids:
        n += 1
    return f"api{n}"


def all_keys_lower(apis: list, skip_id=None) -> list:
    out = []
    for e in apis:
        if e.get("id") == skip_id:
            continue
        names = [str(e.get("id") or ""), str(e.get("name") or "")] + [str(a) for a in (e.get("aliases") or [])]
        out.extend(n.lower() for n in names if n)
    return out


def validate_name(name: str, apis: list, skip_id=None) -> None:
    if not name:
        raise ValueError("名称不能为空")
    if len(name) > 40:
        raise ValueError("名称最长 40 个字符")
    if not re.match(r"^[\w\u4e00-\u9fff][\w\u4e00-\u9fff .\-]*$", name):
        raise ValueError("名称只能包含中英文、数字、空格、点、横线")
    if name.lower() in all_keys_lower(apis, skip_id):
        raise ValueError(f"名称/别名「{name}」已被占用（id、其他名称或别名）")


def auto_env_name(apis: list, name: str) -> str:
    base = re.sub(r"[^A-Z0-9]+", "_", name.upper()).strip("_") or "API"
    existing = {str(e.get("api_key_env") or "").upper() for e in apis}
    cand, i = f"{base}_KEY", 1
    while cand in existing:
        i += 1
        cand = f"{base}_KEY_{i}"
    return cand


def public_entry(e: dict, env: dict) -> dict:
    inline = bool(str(e.get("api_key") or "").strip())
    envname = str(e.get("api_key_env") or "").strip()
    env_ok = bool(env.get(envname, "").strip()) if envname else False
    if inline:
        status = "inline"
    elif envname and env_ok:
        status = "env-ok"
    elif envname:
        status = "env-missing"
    else:
        status = "none"
    return {
        "id": e.get("id"),
        "name": e.get("name"),
        "aliases": e.get("aliases") or [],
        "model": e.get("model"),
        "base_url": e.get("base_url"),
        "api_key_env": envname,
        "has_inline_key": inline,
        "key_status": status,
        "enabled": bool(e.get("enabled", True)),
        "thinking": e.get("thinking") or "enabled",
        "timeout": e.get("timeout") or 120,
        "fallback": e.get("fallback"),
        "notes": e.get("notes") or "",
    }


def state() -> dict:
    data = load_cfg()
    env = read_env()
    return {
        "ok": True,
        "default": data.get("default"),
        "apis": [public_entry(e, env) for e in data.get("apis", [])],
        "env_vars": sorted(k for k in env if k.upper().endswith(("_KEY", "KEY")) or "KEY" in k.upper()),
        "paths": {"apis": str(CFG["apis_path"]), "env": str(CFG["env_path"])},
    }


# ---------------- 业务动作 ----------------

def _clean_base_url(v) -> str:
    u = str(v or "").strip().rstrip("/")
    if not u.startswith(("http://", "https://")):
        raise ValueError("base_url 必须以 http:// 或 https:// 开头")
    return u


def _clean_fallback(apis: list, v, self_id=None):
    v = str(v or "").strip()
    if not v:
        return None
    hit = find_entry(apis, v)
    if hit is None:
        raise ValueError(f"fallback 指向的 API 不存在：{v}")
    if hit.get("id") == self_id:
        raise ValueError("fallback 不能指向自己")
    return hit.get("name")


def _clean_timeout(v) -> int:
    try:
        n = int(v)
    except (TypeError, ValueError):
        raise ValueError("timeout 必须是整数秒")
    if n <= 0 or n > 3600:
        raise ValueError("timeout 范围 1~3600 秒")
    return n


def act_add(body: dict) -> None:
    data = load_cfg()
    apis = data["apis"]
    name = str(body.get("name") or "").strip()
    validate_name(name, apis)
    entry = {
        "id": next_id(apis),
        "name": name,
        "aliases": [],
        "protocol": "openai-chat",
        "base_url": _clean_base_url(body.get("base_url")),
        "model": str(body.get("model") or "").strip(),
        "thinking": str(body.get("thinking") or "enabled").strip().lower() or "enabled",
        "timeout": _clean_timeout(body.get("timeout") or 120),
        "fallback": _clean_fallback(apis, body.get("fallback")),
        "enabled": True,
        "notes": str(body.get("notes") or "").strip(),
    }
    if not entry["model"]:
        raise ValueError("model 不能为空")
    if entry["thinking"] not in ("disabled", "enabled", "auto"):
        raise ValueError("thinking 只能是 disabled / enabled / auto")
    key = str(body.get("api_key") or "").strip()
    mode = str(body.get("key_mode") or "env").strip()
    if key:
        if mode == "inline":
            entry["api_key"] = key
        else:
            var = _clean_env_name(body.get("api_key_env") or "") or auto_env_name(apis, name)
            set_env_var(var, key)
            entry["api_key_env"] = var
    elif body.get("api_key_env"):
        entry["api_key_env"] = str(body["api_key_env"]).strip()
    apis.append(entry)
    if not data.get("default"):
        data["default"] = name
    save_cfg(data)


def act_update(body: dict) -> None:
    data = load_cfg()
    apis = data["apis"]
    e = find_entry(apis, str(body.get("id") or ""))
    if e is None:
        raise ValueError("找不到要修改的 API")
    if "name" in body:
        new = str(body.get("name") or "").strip()
        validate_name(new, apis, skip_id=e.get("id"))
        old = str(e.get("name") or "")
        if new != old:
            aliases = [a for a in (e.get("aliases") or []) if str(a).lower() != new.lower() and a != old]
            if old and old.lower() != new.lower():
                aliases.insert(0, old)
            e["aliases"] = aliases
            if data.get("default") == old:
                data["default"] = new
            for other in apis:
                if other is not e and other.get("fallback") == old:
                    other["fallback"] = new
            e["name"] = new
    if "aliases" in body:
        raw = body.get("aliases")
        if isinstance(raw, str):
            raw = re.split(r"[,，、;；\s]+", raw)
        cleaned = []
        for a in raw or []:
            a = str(a).strip()
            if a and a.lower() != str(e.get("name")).lower() and a not in cleaned:
                cleaned.append(a)
        e["aliases"] = cleaned
    if "base_url" in body:
        e["base_url"] = _clean_base_url(body.get("base_url"))
    if "model" in body:
        m = str(body.get("model") or "").strip()
        if not m:
            raise ValueError("model 不能为空")
        e["model"] = m
    if "thinking" in body:
        t = str(body.get("thinking") or "enabled").strip().lower()
        if t not in ("disabled", "enabled", "auto"):
            raise ValueError("thinking 只能是 disabled / enabled / auto")
        e["thinking"] = t
    if "timeout" in body:
        e["timeout"] = _clean_timeout(body.get("timeout"))
    if "fallback" in body:
        e["fallback"] = _clean_fallback(apis, body.get("fallback"), self_id=e.get("id"))
    if "enabled" in body:
        e["enabled"] = bool(body.get("enabled"))
    if "notes" in body:
        e["notes"] = str(body.get("notes") or "").strip()
    if "api_key_env" in body:
        var = _clean_env_name(body.get("api_key_env"))
        if var:
            e["api_key_env"] = var
    save_cfg(data)


def act_set_key(body: dict) -> None:
    data = load_cfg()
    apis = data["apis"]
    e = find_entry(apis, str(body.get("id") or ""))
    if e is None:
        raise ValueError("找不到要换 Key 的 API")
    value = str(body.get("value") or "").strip()
    if not value:
        raise ValueError("Key 不能为空")
    mode = str(body.get("mode") or "env").strip()
    if mode == "inline":
        e["api_key"] = value
    else:
        var = _clean_env_name(body.get("api_key_env") or e.get("api_key_env") or "") or auto_env_name(apis, str(e.get("name")))
        set_env_var(var, value)
        e["api_key_env"] = var
        e.pop("api_key", None)
    save_cfg(data)


def act_delete(body: dict) -> None:
    data = load_cfg()
    apis = data["apis"]
    e = find_entry(apis, str(body.get("id") or ""))
    if e is None:
        raise ValueError("找不到要删除的 API")
    if len(apis) <= 1:
        raise ValueError("这是最后一条 API，不能删（否则调度器没有可用的手）")
    name = e.get("name")
    apis.remove(e)
    if data.get("default") == name:
        data["default"] = apis[0].get("name")
    for other in apis:
        if other.get("fallback") == name:
            other["fallback"] = None
    save_cfg(data)


def act_set_default(body: dict) -> None:
    data = load_cfg()
    hit = find_entry(data["apis"], str(body.get("id") or ""))
    if hit is None:
        raise ValueError("找不到要设为默认的 API")
    data["default"] = hit.get("name")
    save_cfg(data)


def act_toggle(body: dict) -> None:
    data = load_cfg()
    hit = find_entry(data["apis"], str(body.get("id") or ""))
    if hit is None:
        raise ValueError("找不到要启停的 API")
    hit["enabled"] = bool(body.get("enabled"))
    save_cfg(data)


ACTIONS = {
    "/api/add": act_add,
    "/api/update": act_update,
    "/api/set-key": act_set_key,
    "/api/delete": act_delete,
    "/api/set-default": act_set_default,
    "/api/toggle": act_toggle,
}


# ---------------- HTTP 层 ----------------

class Handler(BaseHTTPRequestHandler):
    server_version = "HarnessApiManagement/1.0"

    def log_message(self, fmt, *args):
        pass

    def _send(self, code: int, body: bytes, ctype: str):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj: dict, code: int = 200):
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path in ("/", "/index.html"):
            if not INDEX.exists():
                self._send(404, "index.html 不存在".encode("utf-8"), "text/plain; charset=utf-8")
                return
            self._send(200, INDEX.read_bytes(), "text/html; charset=utf-8")
            return
        if path == "/api/state":
            with _lock:
                self._json(state())
            return
        self._json({"ok": False, "error": f"未知路径：{path}"}, 404)

    def do_POST(self):
        path = self.path.split("?", 1)[0]
        action = ACTIONS.get(path)
        if action is None:
            self._json({"ok": False, "error": f"未知接口：{path}"}, 404)
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length).decode("utf-8") or "{}") if length else {}
        except (ValueError, json.JSONDecodeError):
            self._json({"ok": False, "error": "请求体不是合法 JSON"}, 400)
            return
        try:
            with _lock:
                action(body)
                self._json(state())
        except (ValueError, KeyError) as exc:
            self._json({"ok": False, "error": str(exc)}, 400)
        except Exception as exc:  # 兜底
            self._json({"ok": False, "error": f"{type(exc).__name__}: {exc}"}, 500)


def main() -> int:
    ap = argparse.ArgumentParser(description="Harness AI 的 API 管理界面")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-browser", action="store_true", help="启动后不自动打开浏览器")
    ap.add_argument("--apis", default=str(DEFAULT_APIS), help="apis.json 路径（默认 config/apis.json）")
    ap.add_argument("--env-file", default=str(DEFAULT_ENV), help=".env 路径（默认 Harness AI/.env）")
    args = ap.parse_args()

    CFG["apis_path"] = Path(args.apis)
    CFG["env_path"] = Path(args.env_file)

    srv = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    url = f"http://127.0.0.1:{args.port}/"
    print(f"[API Management] 已启动：{url}")
    print(f"  管理文件：{CFG['apis_path']}")
    print(f"  Key 文件：{CFG['env_path']}")
    print("  按 Ctrl+C 停止。")
    if not args.no_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n[API Management] 已停止。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
