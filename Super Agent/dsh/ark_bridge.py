#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ark_bridge.py — 把 Anthropic Messages 协议桥到火山方舟 OpenAI 兼容接口（C1/C2）。

背景：DSH Desktop 的 llm-deepseek 插件只会说 Anthropic Messages
（`POST {baseURL}/v1/messages`，header `anthropic-version` / `x-api-key`）。
火山方舟只提供 OpenAI 兼容的 `/api/v3/chat/completions`，实测 `/api/v3/messages`
与 `/api/v3/anthropic/v1/messages` 均返回 404。所以在本机加一层协议转换。

零依赖，只用标准库。默认监听 127.0.0.1:8788。

用法：
    python ark_bridge.py                       # 默认端口 8788
    python ark_bridge.py --port 8788 --model doubao-seed-2-2-turbo-261215

密钥来源（按优先级）：
    1) 请求头 x-api-key / authorization
    2) 环境变量 ARK_API_KEY
    3) %APPDATA%\\dsh-desktop\\harness\\.credentials.yaml 里的 DEEPSEEK_API_KEY
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import socket
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

ARK_HOST = "https://ark.cn-beijing.volces.com"
ARK_PATH = "/api/v3/chat/completions"
DEFAULT_MODEL = "deepseek-v4-1-flash-261214"
CREDENTIALS = Path(os.environ.get("APPDATA", "")) / "dsh-desktop" / "harness" / ".credentials.yaml"


def log(msg: str) -> None:
    print(f"[bridge] {msg}", flush=True)


def load_key_from_credentials() -> str:
    if not CREDENTIALS.exists():
        return ""
    try:
        text = CREDENTIALS.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    m = re.search(r"^\s*DEEPSEEK_API_KEY\s*:\s*(\S+)\s*$", text, re.M)
    return m.group(1).strip() if m else ""


def resolve_key(headers) -> str:
    """只有形如 Ark Key（ark- 开头）的客户端凭据才采信，否则回落到本机配置。

    DSH 会把 .credentials.yaml 里的真 Key 放进请求头；而调试脚本常塞占位串，
    早期版本直接把占位串发上游，得到误导性的 401 API key format is incorrect。
    """
    for name in ("x-api-key", "authorization"):
        raw = headers.get(name) or ""
        if raw:
            candidate = raw.split()[-1].strip()
            if candidate.startswith("ark-"):
                return candidate
    env = (os.environ.get("ARK_API_KEY") or "").strip()
    if env:
        return env
    return load_key_from_credentials()


# ---------------- 请求转换 ----------------

def text_of(content) -> str:
    if isinstance(content, str):
        return content
    parts = []
    for block in content or []:
        if isinstance(block, dict) and block.get("type") == "text":
            parts.append(str(block.get("text") or ""))
    return "\n".join(p for p in parts if p)


def content_to_openai(content):
    """把 Anthropic 的 content（str 或 block 数组）转成 OpenAI 的 content。

    纯文字返回字符串；含 image 块时返回 [text?, image_url...] 数组。
    之前的实现只取 text 块，导致工具结果（read_image / CUA 截屏）里的图片
    被静默丢掉，模型只看到一行文件信息。
    """
    if isinstance(content, str):
        return content
    pieces, images = [], []
    for b in content or []:
        if isinstance(b, str):
            pieces.append(b)
            continue
        if not isinstance(b, dict):
            continue
        if b.get("type") == "text":
            pieces.append(str(b.get("text") or ""))
        elif b.get("type") == "image":
            src = b.get("source") or {}
            if src.get("type") == "base64":
                data_url = f"data:{src.get('media_type') or 'image/png'};base64,{src.get('data') or ''}"
                images.append({"type": "image_url", "image_url": {"url": data_url}})
            elif src.get("type") == "url" and src.get("url"):
                images.append({"type": "image_url", "image_url": {"url": src["url"]}})
    text = "\n".join(p for p in pieces if p)
    if not images:
        return text
    parts = []
    if text.strip():
        parts.append({"type": "text", "text": text})
    return parts + images


def to_openai_messages(body) -> list:
    out = []

    system = body.get("system")
    if system:
        out.append({"role": "system", "content": text_of(system)})

    for msg in body.get("messages") or []:
        role = msg.get("role") or "user"
        content = msg.get("content")
        if isinstance(content, str):
            out.append({"role": role, "content": content})
            continue

        blocks = content or []
        tool_results = [b for b in blocks if isinstance(b, dict) and b.get("type") == "tool_result"]
        others = [b for b in blocks if isinstance(b, dict) and b.get("type") != "tool_result"]

        if role == "assistant":
            text_parts, tool_calls = [], []
            for b in others:
                if b.get("type") == "text":
                    text_parts.append(str(b.get("text") or ""))
                elif b.get("type") == "tool_use":
                    tool_calls.append({
                        "id": b.get("id") or f"call_{uuid.uuid4().hex[:12]}",
                        "type": "function",
                        "function": {
                            "name": b.get("name") or "",
                            "arguments": json.dumps(b.get("input") or {}, ensure_ascii=False),
                        },
                    })
            entry = {"role": "assistant", "content": "\n".join(text_parts)}
            if tool_calls:
                entry["tool_calls"] = tool_calls
            out.append(entry)
            continue

        # user：图像块转 OpenAI image_url，其余按文本处理
        converted = content_to_openai(others)
        if isinstance(converted, list) or converted:
            out.append({"role": "user", "content": converted})

        for tr in tool_results:
            # 工具结果（read_image / CUA 截屏）里的 image 块必须保留，
            # 否则模型只收到一行文本说明，看不到图。
            tr_content = content_to_openai(tr.get("content"))
            if not tr_content:
                tr_content = json.dumps(tr.get("content"), ensure_ascii=False)[:20000]
            out.append({
                "role": "tool",
                "tool_call_id": tr.get("tool_use_id") or "",
                "content": tr_content,
            })
    return out


def to_openai_tools(body, thinking: bool) -> dict:
    extra = {}
    tools = body.get("tools") or []
    if tools:
        extra["tools"] = [{
            "type": "function",
            "function": {
                "name": t.get("name") or "",
                "description": t.get("description") or "",
                "parameters": t.get("input_schema") or {"type": "object", "properties": {}},
            },
        } for t in tools if isinstance(t, dict) and t.get("name")]
        choice = body.get("tool_choice") or {}
        if isinstance(choice, dict):
            ctype = choice.get("type")
            if ctype == "any":
                extra["tool_choice"] = "required"
            elif ctype == "tool" and choice.get("name"):
                extra["tool_choice"] = {"type": "function", "function": {"name": choice["name"]}}
            elif ctype == "none":
                extra["tool_choice"] = "none"
    if body.get("stop_sequences"):
        extra["stop"] = body["stop_sequences"]
    if body.get("temperature") is not None:
        extra["temperature"] = body["temperature"]
    if body.get("top_p") is not None:
        extra["top_p"] = body["top_p"]
    return extra


def build_ark_payload(body, model: str) -> dict:
    # 默认开思考：方舟的 reasoning_effort 取值 minimal/low/medium/high/max 会被校验，
    # 默认取 ARK_REASONING_EFFORT（max），客户端显式给 reasoning_effort 时以客户端为准；
    # 客户端显式 thinking.type=disabled 时可关。
    switch = os.environ.get("ARK_BRIDGE_THINKING", "on").strip().lower()
    client_thinking = (body.get("thinking") or {}).get("type")
    if switch in ("off", "0", "false", "no"):
        thinking_on = client_thinking == "enabled"
    else:
        thinking_on = client_thinking != "disabled"
    stream = bool(body.get("stream"))
    payload = {
        "model": model,
        "messages": to_openai_messages(body),
        "max_tokens": int(body.get("max_tokens") or os.environ.get("ARK_MAX_TOKENS") or 32768),
        "thinking": {"type": "enabled" if thinking_on else "disabled"},
        "stream": stream,
    }
    if thinking_on:
        # DSH 的 dsh-llm-deepseek 把用户选的档位放在 Anthropic Messages 的
        # output_config.effort 里（off/low/high/max），并不发 reasoning_effort。
        # 之前不读这个字段，UI 上选 High 实际仍走 ARK_REASONING_EFFORT=max。
        output_config = body.get("output_config") or {}
        effort = (body.get("reasoning_effort")
                  or (output_config.get("effort") if isinstance(output_config, dict) else None)
                  or os.environ.get("ARK_REASONING_EFFORT") or "max")
        payload["reasoning_effort"] = str(effort).strip().lower()
    payload.update(to_openai_tools(body, thinking_on))
    if stream:
        payload["stream_options"] = {"include_usage": True}
    return payload


STOP_MAP = {
    "stop": "end_turn",
    "length": "max_tokens",
    "tool_calls": "tool_use",
    "function_call": "tool_use",
    "content_filter": "end_turn",
}


# ---------------- 响应转换 ----------------

def forward_reasoning() -> bool:
    """是否把 reasoning_content 作为 Anthropic thinking 块回给客户端。

    ARK_BRIDGE_REASONING=thinking（默认）| none。客户端历史里的 thinking 块在
    to_openai_messages 里会被忽略，不会回传上游。
    """
    return (os.environ.get("ARK_BRIDGE_REASONING", "thinking").strip().lower() != "none")


def openai_to_anthropic(body, model: str, request_model: str) -> dict:
    choice = (body.get("choices") or [{}])[0]
    msg = choice.get("message") or {}
    content = []
    reasoning = msg.get("reasoning_content")
    if forward_reasoning() and isinstance(reasoning, str) and reasoning.strip():
        content.append({"type": "thinking", "thinking": reasoning, "signature": ""})
    text = msg.get("content")
    if isinstance(text, list):
        text = "\n".join(str(x.get("text") or "") for x in text if isinstance(x, dict))
    if text:
        content.append({"type": "text", "text": text})
    for call in msg.get("tool_calls") or []:
        fn = call.get("function") or {}
        try:
            args = json.loads(fn.get("arguments") or "{}")
        except json.JSONDecodeError:
            args = {"_raw": fn.get("arguments")}
        content.append({"type": "tool_use", "id": call.get("id") or f"call_{uuid.uuid4().hex[:12]}",
                        "name": fn.get("name") or "", "input": args})
    usage = body.get("usage") or {}
    return {
        "id": body.get("id") or f"msg_{uuid.uuid4().hex[:16]}",
        "type": "message",
        "role": "assistant",
        "model": request_model or model,
        "content": content or [{"type": "text", "text": ""}],
        "stop_reason": STOP_MAP.get(choice.get("finish_reason") or "stop", "end_turn"),
        "stop_sequence": None,
        "usage": {
            "input_tokens": int(usage.get("prompt_tokens") or 0),
            "output_tokens": int(usage.get("completion_tokens") or 0),
        },
    }


class StreamTranslator:
    """把 Ark 的 OpenAI SSE 增量翻译成 Anthropic SSE 事件。"""

    def __init__(self, model: str, request_model: str):
        self.model = request_model or model
        self.index = -1
        self.text_open = False
        self.think_open = False
        self.tools = {}          # openai tool index -> anthropic block index
        self.started = False
        self.input_tokens = 0
        self.output_tokens = 0
        self.stop_reason = "end_turn"

    def _ev(self, etype: str, data: dict) -> bytes:
        return f"event: {etype}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n".encode("utf-8")

    def start(self) -> bytes:
        self.started = True
        return self._ev("message_start", {"type": "message_start", "message": {
            "id": f"msg_{uuid.uuid4().hex[:16]}", "type": "message", "role": "assistant",
            "model": self.model, "content": [], "stop_reason": None, "stop_sequence": None,
            "usage": {"input_tokens": 0, "output_tokens": 0},
        }})

    def _open_thinking(self) -> bytes:
        if self.think_open:
            return b""
        self.index += 1
        self.think_open = True
        return self._ev("content_block_start", {
            "type": "content_block_start", "index": self.index,
            "content_block": {"type": "thinking", "thinking": "", "signature": ""},
        })

    def _close_thinking(self) -> bytes:
        if not self.think_open:
            return b""
        self.think_open = False
        return self._ev("content_block_stop", {"type": "content_block_stop", "index": self.index})

    def _open_text(self) -> bytes:
        if self.text_open:
            return b""
        self.index += 1
        self.text_open = True
        return self._ev("content_block_start", {
            "type": "content_block_start", "index": self.index,
            "content_block": {"type": "text", "text": ""},
        })

    def feed(self, chunk: dict) -> bytes:
        out = b""
        usage = chunk.get("usage") or {}
        if usage:
            self.input_tokens = int(usage.get("prompt_tokens") or self.input_tokens)
            self.output_tokens = int(usage.get("completion_tokens") or self.output_tokens)
        for choice in chunk.get("choices") or []:
            delta = choice.get("delta") or {}
            reason = delta.get("reasoning_content")
            if forward_reasoning() and isinstance(reason, str) and reason:
                if not self.text_open:
                    out += self._open_thinking()
                    out += self._ev("content_block_delta", {
                        "type": "content_block_delta", "index": self.index,
                        "delta": {"type": "thinking_delta", "thinking": reason},
                    })
            text = delta.get("content")
            if isinstance(text, str) and text:
                out += self._close_thinking()
                out += self._open_text()
                out += self._ev("content_block_delta", {
                    "type": "content_block_delta", "index": self.index,
                    "delta": {"type": "text_delta", "text": text},
                })
            for call in delta.get("tool_calls") or []:
                oi = call.get("index", 0)
                fn = call.get("function") or {}
                if oi not in self.tools:
                    out += self._close_thinking()
                    if self.text_open:
                        out += self._ev("content_block_stop", {"type": "content_block_stop", "index": self.index})
                        self.text_open = False
                    self.index += 1
                    self.tools[oi] = self.index
                    out += self._ev("content_block_start", {
                        "type": "content_block_start", "index": self.index,
                        "content_block": {"type": "tool_use", "id": call.get("id") or f"call_{uuid.uuid4().hex[:10]}",
                                          "name": fn.get("name") or "", "input": {}},
                    })
                args = fn.get("arguments")
                if args:
                    out += self._ev("content_block_delta", {
                        "type": "content_block_delta", "index": self.tools[oi],
                        "delta": {"type": "input_json_delta", "partial_json": args},
                    })
            if choice.get("finish_reason"):
                self.stop_reason = STOP_MAP.get(choice["finish_reason"], "end_turn")
        return out

    def finish(self) -> bytes:
        out = b""
        out += self._close_thinking()
        if self.text_open:
            out += self._ev("content_block_stop", {"type": "content_block_stop", "index": self.index})
            self.text_open = False
        for oi, idx in sorted(self.tools.items(), key=lambda kv: kv[1]):
            out += self._ev("content_block_stop", {"type": "content_block_stop", "index": idx})
        out += self._ev("message_delta", {"type": "message_delta", "delta": {
            "stop_reason": self.stop_reason, "stop_sequence": None,
        }, "usage": {"input_tokens": self.input_tokens, "output_tokens": self.output_tokens}})
        out += self._ev("message_stop", {"type": "message_stop"})
        return out


# ---------------- HTTP 服务 ----------------

ALLOWED_MODELS = {
    "doubao-seed-2-2-turbo-261215",
    "doubao-seed-2-1-lite-260915",
    "deepseek-v4-1-flash-261214",
    "deepseek-v4-1-flash-economy-261214",
    "coze-2-2-turbo-261215",
}
MODEL_ALIASES = {
    "deepseek-flash": "deepseek-v4-1-flash-261214",
    "deepseek-v4-flash": "deepseek-v4-1-flash-261214",
    "doubao": "doubao-seed-2-2-turbo-261215",
}


def resolve_model(requested: str) -> str:
    req = (requested or "").strip()
    req = MODEL_ALIASES.get(req, req)
    return req if req in ALLOWED_MODELS else CONFIG["model"]


class Handler(BaseHTTPRequestHandler):
    server_version = "ArkBridge/0.1"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        if "/health" in self.path:
            return
        print(f"[bridge] {self.address_string()} {self.command} {urlparse(self.path).path}")

    def _json(self, obj, code=200, headers=None):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        if headers:
            for key, value in headers.items():
                self.send_header(key, str(value))
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _begin_sse(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        self.end_headers()

    def do_GET(self):
        path = urlparse(self.path).path
        if path in ("/health", "/"):
            self._json({"ok": True, "upstream": ARK_HOST + ARK_PATH, "model": CONFIG["model"],
                        "key_present": bool(load_key_from_credentials() or os.environ.get("ARK_API_KEY"))})
            return
        self._json({"error": "not found"}, 404)

    def do_POST(self):
        path = urlparse(self.path).path
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"

        if path.endswith("/count_tokens"):
            try:
                body = json.loads(raw.decode("utf-8"))
            except json.JSONDecodeError:
                body = {}
            chars = len(json.dumps(body.get("messages") or [], ensure_ascii=False))
            self._json({"input_tokens": max(1, chars // 2)})
            return

        if not path.endswith("/messages"):
            self._json({"error": f"unsupported path {path}"}, 404)
            return

        key = resolve_key(self.headers)
        if not key:
            self._json({"type": "error", "error": {
                "type": "authentication_error",
                "message": "没有可用的 Ark API Key：请在 Super Agent/dsh/API密钥.md 里填写后运行 apply-key.ps1",
            }}, 401)
            return

        try:
            body = json.loads(raw.decode("utf-8"))
        except json.JSONDecodeError as exc:
            self._json({"type": "error", "error": {"type": "invalid_request_error", "message": f"bad json: {exc}"}}, 400)
            return

        requested = (body.get("model") or "").strip()
        model = resolve_model(requested)
        payload = build_ark_payload(body, model)
        request_model = requested or model
        stream = bool(body.get("stream"))
        log(f"{'stream' if stream else 'sync'} model={model} msgs={len(payload['messages'])} tools={len(payload.get('tools') or [])}")

        req = urllib.request.Request(
            ARK_HOST + ARK_PATH,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json",
                     "Accept": "text/event-stream" if stream else "application/json"},
            method="POST",
        )

        if not stream:
            try:
                with urllib.request.urlopen(req, timeout=600) as resp:
                    data = json.loads(resp.read().decode("utf-8", "replace"))
            except urllib.error.HTTPError as exc:
                detail = exc.read().decode("utf-8", "replace")[:800]
                if exc.code == 429:
                    retry_after = exc.headers.get("Retry-After") if exc.headers else None
                    extra_headers = {"Retry-After": retry_after} if retry_after else None
                    self._json({"type": "error", "error": {"type": "api_error", "message": f"ark 429: {detail}"}}, 429, extra_headers)
                    return
                self._json({"type": "error", "error": {"type": "api_error", "message": f"ark {exc.code}: {detail}"}}, 502)
                return
            except Exception as exc:
                self._json({"type": "error", "error": {"type": "api_error", "message": str(exc)[:400]}}, 502)
                return
            self._json(openai_to_anthropic(data, model, request_model))
            return

        tr = StreamTranslator(model, request_model)
        try:
            resp = urllib.request.urlopen(req, timeout=900)
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:600]
            log(f"上游失败 {exc.code}: {detail}")
            if exc.code == 429:
                retry_after = exc.headers.get("Retry-After") if exc.headers else None
                extra_headers = {"Retry-After": retry_after} if retry_after else None
                self._json({"type": "error", "error": {"type": "api_error", "message": f"ark 429: {detail}"}}, 429, extra_headers)
                return
            self._begin_sse()
            try:
                self.wfile.write(tr.start())
                self.wfile.write(tr._ev("error", {"type": "error", "error": {
                    "type": "api_error", "message": f"ark {exc.code}: {detail}"}}))
                self.wfile.flush()
            except OSError:
                pass
            return
        except Exception as exc:
            log(f"异常：{exc}")
            self._begin_sse()
            try:
                self.wfile.write(tr.start())
                self.wfile.write(tr._ev("error", {"type": "error", "error": {"type": "api_error", "message": str(exc)[:300]}}))
                self.wfile.flush()
            except OSError:
                pass
            return

        self._begin_sse()
        try:
            self.wfile.write(tr.start())
            self.wfile.flush()
            with resp:
                for line in resp:
                    line = line.strip()
                    if not line.startswith(b"data:"):
                        continue
                    chunk_raw = line[5:].strip()
                    if chunk_raw == b"[DONE]":
                        break
                    try:
                        chunk = json.loads(chunk_raw.decode("utf-8", "replace"))
                    except json.JSONDecodeError:
                        continue
                    if chunk.get("error"):
                        break
                    out = tr.feed(chunk)
                    if out:
                        self.wfile.write(out)
                        self.wfile.flush()
            self.wfile.write(tr.finish())
            self.wfile.flush()
            log(f"done stream model={model} stop={tr.stop_reason} in={tr.input_tokens} out={tr.output_tokens}")
        except (BrokenPipeError, ConnectionResetError):
            return
        except Exception as exc:
            log(f"异常：{exc}")
            try:
                self.wfile.write(tr._ev("error", {"type": "error", "error": {"type": "api_error", "message": str(exc)[:300]}}))
                self.wfile.flush()
            except OSError:
                pass

CONFIG = {"model": DEFAULT_MODEL, "port": 8788, "bind": "127.0.0.1"}


def main() -> int:
    ap = argparse.ArgumentParser(description="Anthropic Messages → 火山方舟 桥")
    ap.add_argument("--port", type=int, default=int(os.environ.get("ARK_BRIDGE_PORT", "8788")))
    ap.add_argument("--bind", default=os.environ.get("ARK_BRIDGE_BIND", "127.0.0.1"))
    ap.add_argument("--model", default=os.environ.get("ARK_BRIDGE_MODEL", DEFAULT_MODEL))
    args = ap.parse_args()
    CONFIG.update({"model": args.model, "port": args.port, "bind": args.bind})

    key = load_key_from_credentials() or (os.environ.get("ARK_API_KEY") or "")
    log(f"启动 http://{args.bind}:{args.port}  upstream={ARK_HOST}{ARK_PATH}  model={args.model}")
    log(f"密钥：{'已找到' if key else '缺失（等 API密钥.md 填好后运行 apply-key.ps1）'}")
    httpd = ThreadingHTTPServer((args.bind, args.port), Handler)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        log("已停止")
    return 0


if __name__ == "__main__":
    sys.exit(main())
