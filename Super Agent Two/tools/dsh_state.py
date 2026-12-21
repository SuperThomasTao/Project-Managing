#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""dsh_state.py — 看 DSH 页面尾部文本（判断是否还在干活 / 读最终回复）。

用法：python dsh_state.py [tail_lines]
"""
import json
import sys
import urllib.request

import websocket


def page_text():
    with urllib.request.urlopen("http://127.0.0.1:9222/json/list", timeout=10) as r:
        tabs = json.loads(r.read().decode("utf-8"))
    pages = [t for t in tabs if t.get("type") == "page"]
    if not pages:
        return None, None
    ws = websocket.create_connection(pages[0]["webSocketDebuggerUrl"], timeout=30, suppress_origin=True)
    try:
        ws.send(json.dumps({"id": 1, "method": "Runtime.evaluate", "params": {
            "expression": "document.body.innerText", "returnByValue": True}}))
        while True:
            m = json.loads(ws.recv())
            if m.get("id") == 1:
                return (m.get("result", {}).get("result") or {}).get("value") or "", pages[0].get("title")
    finally:
        ws.close()


def main() -> int:
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 25
    text, title = page_text()
    if text is None:
        print("no page")
        return 1
    lines = [l for l in text.splitlines() if l.strip()]
    print("title:", title)
    print("---- tail ----")
    print("\n".join(lines[-n:]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
