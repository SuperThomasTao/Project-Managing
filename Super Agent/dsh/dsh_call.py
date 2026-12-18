#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""dsh-call —— 用命令行调用 DSH Desktop 一次对话，打印回复正文。

依赖：python websocket-client；DSH Desktop 需以 --remote-debugging-port 启动。
脚本会自检并自动拉起缺失的部分（桥接 / DSH）。

用法：
    python dsh_call.py "你的问题"
    python dsh_call.py --model deepseek-v4-1-flash-261214 "你的问题"
    python dsh_call.py --timeout 180 --raw "你的问题"

退出码：0 拿到回复；1 失败。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import websocket

HERE = Path(__file__).resolve().parent
BRIDGE = HERE / "ark_bridge.py"
BRIDGE_URL = "http://127.0.0.1:8788"
CDP_URL = "http://127.0.0.1:9222"
DSH_EXE = Path(r"D:\Deepseek Harness\DSH Desktop\DSH Desktop.exe")
DEFAULT_MODEL = "deepseek-v4-1-flash-261214"

TRAIL_PATTERNS = [
    re.compile(r"^用量\b"),
    re.compile(r"^\d{1,2}:\d{2}$"),
    re.compile(r"^\d+ 轮.*步"),
    re.compile(r"^[0-9.]+[KkMm]? tok"),
    re.compile(r"^已完成"),
    re.compile(r"^\d+%$"),
    re.compile(r"^DeepSeek-V4.*$"),
    re.compile(r"^Off$"),
    re.compile(r"^发消息或创建任务"),
]


def http_ok(url: str, timeout: float = 3.0) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return r.status == 200
    except (urllib.error.URLError, OSError):
        return False


def ensure_bridge(model: str) -> None:
    target = model or DEFAULT_MODEL
    for pid in _pids_of("ark_bridge.py"):
        subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True)
    time.sleep(0.5)
    print(f"[dsh-call] 启动桥接 model={target}", file=sys.stderr)
    out_log = open(HERE / "bridge.log", "a", encoding="utf-8")
    err_log = open(HERE / "bridge.err.log", "a", encoding="utf-8")
    subprocess.Popen(
        [sys.executable, str(BRIDGE), "--bind", "127.0.0.1", "--port", "8788",
         "--model", target],
        cwd=str(HERE),
        stdout=out_log, stderr=err_log,
        creationflags=0x00000008,  # DETACHED_PROCESS
    )
    for _ in range(20):
        time.sleep(0.5)
        if http_ok(BRIDGE_URL + "/health"):
            return
    raise SystemExit("桥接启动失败")


def _pids_of(needle: str) -> list:
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-Command",
                              "Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | "
                              f"Where-Object {{ $_.CommandLine -like '*{needle}*' }} | "
                              "ForEach-Object { $_.ProcessId }"],
                             capture_output=True, text=True, encoding="utf-8", errors="replace").stdout
        return [ln.strip() for ln in out.splitlines() if ln.strip().isdigit()]
    except OSError:
        return []


def ensure_dsh() -> None:
    if http_ok(CDP_URL + "/json/version"):
        return
    if not DSH_EXE.exists():
        raise SystemExit(f"找不到 DSH：{DSH_EXE}")
    print("[dsh-call] DSH 未带调试口运行，重启中…", file=sys.stderr)
    subprocess.run(["taskkill", "/F", "/IM", "DSH Desktop.exe"], capture_output=True)
    time.sleep(2)
    subprocess.Popen([str(DSH_EXE), "--remote-debugging-port=9222"], cwd=str(DSH_EXE.parent))
    for _ in range(60):
        time.sleep(1)
        if http_ok(CDP_URL + "/json/version"):
            time.sleep(3)
            return
    raise SystemExit("DSH 调试口没起来")


def page_ws() -> str:
    with urllib.request.urlopen(CDP_URL + "/json/list", timeout=10) as r:
        data = json.loads(r.read().decode("utf-8"))
    pages = [t for t in data if t.get("type") == "page"]
    if not pages:
        raise SystemExit("CDP 没有 page 目标")
    return pages[0]["webSocketDebuggerUrl"]


class Cdp:
    def __init__(self, url: str):
        self.ws = websocket.create_connection(url, timeout=120, suppress_origin=True)
        self.mid = 0
        self.call("Runtime.enable")

    def call(self, method: str, params=None) -> dict:
        self.mid += 1
        self.ws.send(json.dumps({"id": self.mid, "method": method, "params": params or {}}))
        while True:
            msg = json.loads(self.ws.recv())
            if msg.get("id") == self.mid:
                return msg

    def js(self, expr: str):
        r = self.call("Runtime.evaluate", {"expression": expr, "returnByValue": True})
        return (r.get("result", {}).get("result") or {}).get("value")

    def close(self) -> None:
        try:
            self.ws.close()
        except Exception:
            pass


STOP_LINE = [
    re.compile(r"^用量\b"),
    re.compile(r"^已完成"),
    re.compile(r"^\d{1,2}:\d{2}$"),
    re.compile(r"^工作区内修改$"),
    re.compile(r"^请选择模型$"),
    re.compile(r"^发消息或创建任务"),
    re.compile(r"^\d+ 轮.*步"),
    re.compile(r"^\d+$"),
    re.compile(r"^[0-9.]+[KkMm]? tok"),
    re.compile(r"^缓存命中"),
]


def clean_reply(delta: str, prompt: str) -> str:
    lines = [ln.rstrip() for ln in delta.splitlines()]
    while lines and (prompt in lines[0] or any(p.match(lines[0].strip()) for p in STOP_LINE)):
        lines = lines[1:]
    kept = []
    for ln in lines:
        s = ln.strip()
        if any(p.match(s) for p in STOP_LINE):
            break
        kept.append(ln)
    return "\n".join(kept).strip()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("prompt", help="要发给 DSH 的话")
    ap.add_argument("--model", default="", help=f"重启桥并指定模型（默认 {DEFAULT_MODEL}）")
    ap.add_argument("--timeout", type=float, default=150.0)
    ap.add_argument("--raw", action="store_true", help="同时打印新增的原始文本")
    args = ap.parse_args()

    ensure_bridge(args.model)
    ensure_dsh()

    cdp = Cdp(page_ws())
    try:
        before = cdp.js("document.body.innerText") or ""
        box = cdp.js("""(() => { const e = document.querySelector('[contenteditable="true"], textarea, [role="textbox"]'); if (!e) return ''; const r = e.getBoundingClientRect(); return JSON.stringify({x: r.x + r.width / 2, y: r.y + r.height / 2}); })()""")
        if not box:
            # 没有输入框：把应用壳导航回根地址，回到会话视图
            cdp.call("Page.enable")
            cdp.call("Page.navigate", {"url": "dsh-app://app/"})
            time.sleep(6)
            box = cdp.js("""(() => { const e = document.querySelector('[contenteditable="true"], textarea, [role="textbox"]'); if (!e) return ''; const r = e.getBoundingClientRect(); return JSON.stringify({x: r.x + r.width / 2, y: r.y + r.height / 2}); })()""")
            before = cdp.js("document.body.innerText") or ""
        before_marks = before.count("用量")
        if not box:
            raise SystemExit("没找到输入框")
        pos = json.loads(box)
        for kind in ("mousePressed", "mouseReleased"):
            cdp.call("Input.dispatchMouseEvent", {"type": kind, "x": pos["x"], "y": pos["y"],
                                                  "button": "left", "clickCount": 1})
        time.sleep(0.3)
        cdp.call("Input.insertText", {"text": args.prompt})
        time.sleep(0.6)
        send_pos = cdp.js("""(() => {
            const b = [...document.querySelectorAll('button,[role="button"]')]
                .find(e => (e.getAttribute('aria-label') || '').includes('发送'));
            if (!b || b.disabled) return '';
            const r = b.getBoundingClientRect();
            return JSON.stringify({x: r.x + r.width / 2, y: r.y + r.height / 2});
        })()""")
        if send_pos:
            sp = json.loads(send_pos)
            for kind in ("mousePressed", "mouseReleased"):
                cdp.call("Input.dispatchMouseEvent", {"type": kind, "x": sp["x"], "y": sp["y"],
                                                      "button": "left", "clickCount": 1})
        else:
            for kind in ("rawKeyDown", "keyUp"):
                cdp.call("Input.dispatchKeyEvent", {
                    "type": kind, "key": "Enter", "code": "Enter",
                    "windowsVirtualKeyCode": 13, "nativeVirtualKeyCode": 13,
                })

        deadline = time.time() + args.timeout
        log_path = HERE / "bridge.log"
        start_offset = log_path.stat().st_size if log_path.exists() else 0

        def bridge_done() -> bool:
            try:
                with open(log_path, "r", encoding="utf-8", errors="replace") as f:
                    f.seek(start_offset)
                    tail = f.read()
            except OSError:
                return False
            return ("done stream" in tail) or ("done sync" in tail)

        reply_delta = ""
        while time.time() < deadline:
            time.sleep(1.0)
            if bridge_done():
                time.sleep(2.0)
                now = cdp.js("document.body.innerText") or ""
                idx = now.rfind(args.prompt)
                if idx >= 0:
                    seg = now[idx:]
                elif now.startswith(before):
                    seg = now[len(before):]
                else:
                    seg = now[-1500:]
                cut = seg.find("用量")
                if cut >= 0:
                    seg = seg[:cut]
                reply_delta = clean_reply(seg, args.prompt)
                if reply_delta:
                    break
    finally:
        cdp.close()

    if not reply_delta:
        print("[dsh-call] 超时未拿到回复", file=sys.stderr)
        return 1
    if args.raw:
        print(reply_delta)
        print("---")
    print(reply_delta)
    return 0


if __name__ == "__main__":
    sys.exit(main())
