#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""极简 MCP（Model Context Protocol）stdio 客户端，只用 Python 标准库。

只实现执行器所需子集：initialize / notifications/initialized / tools/list / tools/call。
传输规范：每行一条 JSON-RPC 2.0 消息（MCP stdio transport 即 newline-delimited JSON）。

用法（由 run_worker.py 的 HttpApiAdapter 调用）：
    cli = MCPClient("filesystem", "npx", ["-y", "@modelcontextprotocol/server-filesystem", "."], cwd=项目根)
    cli.start()
    tools = cli.list_tools()            # [{name, description, inputSchema}, ...]
    text = cli.call_tool("read_file", {"path": "README.md"})
    cli.close()
"""

from __future__ import annotations

import json
import os
import queue
import shutil
import subprocess
import threading
import time

PROTOCOL_VERSION = "2025-06-18"


class MCPError(Exception):
    pass


class MCPClient:
    def __init__(self, name, command, args=None, cwd=None, env_extra=None, timeout=30.0):
        self.name = name
        self.command = (command or "").strip()
        self.args = [str(a) for a in (args or [])]
        self.cwd = cwd
        self.timeout = float(timeout)
        self.env = os.environ.copy()
        if env_extra:
            self.env.update({str(k): str(v) for k, v in env_extra.items()})
        self.proc = None
        self._queue = queue.Queue()
        self._id = 0
        self._reader = None

    # ---- 进程与传输 ----

    def start(self):
        if not self.command:
            raise MCPError(f"MCP 服务器「{self.name}」未配置 command")
        exe = shutil.which(self.command) or self.command
        self.proc = subprocess.Popen(
            [exe] + self.args,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=self.cwd,
            env=self.env,
        )
        self._reader = threading.Thread(target=self._read_loop, daemon=True)
        self._reader.start()
        self._handshake()

    def _read_loop(self):
        try:
            for line in self.proc.stdout:
                text = line.decode("utf-8", "replace") if isinstance(line, bytes) else line
                self._queue.put(text.strip())
        except Exception:
            pass
        finally:
            self._queue.put(None)

    def _send(self, obj: dict):
        data = (json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8")
        self.proc.stdin.write(data)
        self.proc.stdin.flush()

    def _request(self, method: str, params: dict):
        self._id += 1
        rid = self._id
        self._send({"jsonrpc": "2.0", "id": rid, "method": method, "params": params})
        deadline = time.time() + self.timeout
        while True:
            remain = deadline - time.time()
            if remain <= 0:
                raise MCPError(f"MCP「{self.name}」{method} 超时（{self.timeout}s）")
            try:
                line = self._queue.get(timeout=remain)
            except queue.Empty:
                raise MCPError(f"MCP「{self.name}」{method} 超时（{self.timeout}s）")
            if line is None:
                raise MCPError(f"MCP「{self.name}」进程已退出（{method} 无响应）")
            if not line:
                continue
            try:
                msg = json.loads(line)
            except (json.JSONDecodeError, TypeError):
                continue  # 忽略非 JSON 噪声输出
            if not isinstance(msg, dict) or msg.get("id") != rid:
                continue  # 忽略通知 / 其他往返
            if "error" in msg:
                err = msg.get("error") or {}
                raise MCPError(f"MCP「{self.name}」{method} 出错：{err.get('message') or err}")
            return msg.get("result")

    def _notify(self, method: str, params: dict):
        self._send({"jsonrpc": "2.0", "method": method, "params": params})

    def _handshake(self):
        self._request(
            "initialize",
            {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "harness-worker", "version": "1.0"},
            },
        )
        self._notify("notifications/initialized", {})

    # ---- MCP 能力 ----

    def list_tools(self) -> list:
        result = self._request("tools/list", {}) or {}
        return result.get("tools") or []

    def call_tool(self, tool: str, arguments: dict) -> str:
        result = self._request("tools/call", {"name": tool, "arguments": arguments}) or {}
        parts = []
        for item in result.get("content") or []:
            if isinstance(item, dict) and item.get("type") == "text":
                text = str(item.get("text") or "")
                if text:
                    parts.append(text)
            elif isinstance(item, dict):
                parts.append(f"[{item.get('type') or 'non-text'} 内容]")
        text = "\n".join(parts).strip()
        if result.get("isError"):
            return f"[工具报错] {text or '未知错误'}"
        return text or "（工具无输出）"

    def close(self):
        try:
            proc = self.proc
            if proc and proc.poll() is None:
                try:
                    proc.stdin.close()
                except Exception:
                    pass
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except Exception:
                    proc.kill()
        except Exception:
            pass
