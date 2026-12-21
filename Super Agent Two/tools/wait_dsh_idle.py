#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""wait_dsh_idle.py — 等 DSH 干完活（页面从“运行中/深度求索中”回到空闲）。

用法：python wait_dsh_idle.py [--timeout 900] [--quiet]
退出码 0=空闲；1=超时。
"""
from __future__ import annotations

import json
import sys
import time
import urllib.request

import websocket

BUSY = ("深度求索中", "运行中", "思考中", "执行中", "排队中", "生成中")


def page_text() -> str | None:
    try:
        with urllib.request.urlopen("http://127.0.0.1:9222/json/list", timeout=8) as r:
            tabs = json.loads(r.read().decode("utf-8"))
    except OSError:
        return None
    pages = [t for t in tabs if t.get("type") == "page"]
    if not pages:
        return None
    try:
        ws = websocket.create_connection(pages[0]["webSocketDebuggerUrl"], timeout=20, suppress_origin=True)
    except OSError:
        return None
    try:
        ws.send(json.dumps({"id": 1, "method": "Runtime.evaluate", "params": {
            "expression": "document.body.innerText", "returnByValue": True}}))
        while True:
            m = json.loads(ws.recv())
            if m.get("id") == 1:
                return (m.get("result", {}).get("result") or {}).get("value") or ""
    except OSError:
        return None
    finally:
        try:
            ws.close()
        except OSError:
            pass


def is_idle(text: str) -> bool:
    tail = "\n".join(l for l in text.splitlines() if l.strip())[-1200:]
    has_input = "发消息或创建任务" in tail
    busy = any(b in tail for b in BUSY)
    return has_input and not busy


def main() -> int:
    timeout = 900.0
    quiet = False
    args = sys.argv[1:]
    i = 0
    while i < len(args):
        if args[i] == "--timeout":
            timeout = float(args[i + 1]); i += 2
        elif args[i] == "--quiet":
            quiet = True; i += 1
        else:
            i += 1
    t0 = time.time()
    while time.time() - t0 < timeout:
        text = page_text()
        if text is not None and is_idle(text):
            if not quiet:
                print(f"[wait_dsh] idle after {int(time.time()-t0)}s")
            return 0
        time.sleep(8)
    print(f"[wait_dsh] timeout after {int(time.time()-t0)}s", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
