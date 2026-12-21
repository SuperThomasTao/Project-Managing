#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""dsh_dispatch.py — 把一段自包含提示词发给 DSH Desktop，等它干完活，留档。

用法：
    python dsh_dispatch.py --prompt-file p.txt --timeout 1800 [--model M] [--no-wait] [--no-log]

流程：调 `Super Agent/dsh/dsh_call.py` 发送 → `wait_dsh_idle.py` 等 DSH 真正空闲 → 读页面尾部回复。
注意：dsh_call.py 的 stdout 可能是提示词回显，**回复以页面为准**。
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import pathlib
import subprocess
import sys
import urllib.request

REPO = pathlib.Path(__file__).resolve().parents[2]  # Project Managing/
DSH_CALL = REPO / "Super Agent" / "dsh" / "dsh_call.py"
WAIT = REPO / "Super Agent Two" / "tools" / "wait_dsh_idle.py"
LOG_DIR = REPO / "Super Agent Two" / "reports" / "dsh-log"


def page_tail(n: int = 80) -> str:
    try:
        with urllib.request.urlopen("http://127.0.0.1:9222/json/list", timeout=8) as r:
            tabs = json.loads(r.read().decode("utf-8"))
        pages = [t for t in tabs if t.get("type") == "page"]
        if not pages:
            return ""
        import websocket
        ws = websocket.create_connection(pages[0]["webSocketDebuggerUrl"], timeout=20, suppress_origin=True)
        try:
            ws.send(json.dumps({"id": 1, "method": "Runtime.evaluate", "params": {
                "expression": "document.body.innerText", "returnByValue": True}}))
            while True:
                m = json.loads(ws.recv())
                if m.get("id") == 1:
                    text = (m.get("result", {}).get("result") or {}).get("value") or ""
                    break
        finally:
            ws.close()
        lines = [l for l in text.splitlines() if l.strip()]
        return "\n".join(lines[-n:])
    except Exception as exc:  # noqa: BLE001
        return f"[page_tail error] {exc}"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--prompt-file", required=True)
    ap.add_argument("--timeout", type=float, default=1800.0, help="等 DSH 空闲的总超时")
    ap.add_argument("--send-timeout", type=float, default=25.0, help="dsh_call 自身超时（发出去即可）")
    ap.add_argument("--model", default="")
    ap.add_argument("--no-wait", action="store_true")
    ap.add_argument("--no-log", action="store_true")
    args = ap.parse_args()

    prompt = pathlib.Path(args.prompt_file).read_text(encoding="utf-8")
    cmd = [sys.executable, str(DSH_CALL), prompt, f"--timeout={args.send_timeout:g}"]
    if args.model:
        cmd += ["--model", args.model]

    t0 = dt.datetime.now()
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    send_err = (proc.stderr or "").strip()
    sent_ok = "没找到输入框" not in send_err

    idle = False
    if sent_ok and not args.no_wait:
        remaining = max(30.0, args.timeout - (dt.datetime.now() - t0).total_seconds())
        w = subprocess.run([sys.executable, str(WAIT), "--timeout", str(remaining)])
        idle = (w.returncode == 0)

    tail = page_tail(80)
    elapsed = int((dt.datetime.now() - t0).total_seconds())
    print(f"[dsh_dispatch] sent_ok={sent_ok} idle={idle} elapsed={elapsed}s")
    if send_err:
        print("[stderr]", send_err[-800:], file=sys.stderr)
    print("---- page tail ----")
    print(tail)

    if not args.no_log:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        stamp = t0.strftime("%Y%m%d-%H%M%S")
        (LOG_DIR / f"{stamp}-prompt.txt").write_text(prompt, encoding="utf-8")
        (LOG_DIR / f"{stamp}-reply.txt").write_text(
            f"--- sent_ok={sent_ok} idle={idle} elapsed={elapsed}s\n--- stderr ---\n{send_err}\n--- page tail ---\n{tail}\n",
            encoding="utf-8")
    return 0 if (sent_ok and (idle or args.no_wait)) else 1


if __name__ == "__main__":
    sys.exit(main())
