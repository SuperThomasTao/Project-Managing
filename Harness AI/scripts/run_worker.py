#!/usr/bin/env pxthon3
# -*- coding: utf-8 -*-
"""
跨项目全局 Harness 调度器（Stage 1 骨架）

用法:
    pxthon run_worker.py --task T01 --adapter mock [--project <根目录>]
    python run_worker.py --task T01 --adapter api [--api <API名>] [--project <根目录>]
    python run_worker.py --plan [--task T01] [--project <根目录>]
    python run_worker.py --list-apis
    python run_worker.py --rollback T01 [--project <根目录>]

设计说明:
- 外置状态：SPEC.md / TASKS.md / PROGRESS.md 统一在 <项目>/docs/harness/。
- 可插拔执行器：Mock（默认，干跑）/ HttpApi / Cli，通过 --adapter 切换。
- 双模型自评审（P1）：任务块写 `评审：<API名>` 后，验收通过还会交给该 API 复审
  （回包首行 PASS / FAIL: 原因）；FAIL 时原因回灌执行AI 重跑，最多重试 MAX_RETRY 次。
- 调度模式：单模型（默认）/ 双模型（执行+评审）/ 指定模型（`执行器：` 或 --api）。
  `--plan` 只打印派工计划，不执行任何任务。
- 执行前自动对任务涉及的文件做快照（Harness AI/snapshots/<项目>/<任务>_<时间>/），--rollback 可还原。
- 必须通过 TASKS 声明的 `验收` 命令后，才自动把 TASKS 改为 [x] 并写入 PROGRESS。

本脚本只用 Python 标准库，零外部依赖。
"""

from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import hashlib
import http.client
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
import urllib.error
import urllib.request
from pathlib import Path
from typing import Optional, Tuple

TASK_LINE_RE = re.compile(r"^-\s*\[([ x])\]\s*(T\d+)\b(.*)$")
MAX_RETRY = 2

# ── 注入与截断上限（字符数）───────────────────────────────────────────
# 决策：早期 1200/1500 是随手定的保守值，会把长技能/教训库/回灌的尾部静默切掉，
# 且不打印任何提示——人为硬指标导致内容丢失的直接原因。
# 以下常量是“自动续传的单片上限”：一片太长时，超出部分不再丢弃，而是自动
# 分片接力注入（API 用多轮消息，CLI 写成交接文件让 agent 自行读取），内容一字不漏。
# 决策记录：MD/01-需求与决策/注入上限放宽与可见截断_20261217.md
LIMIT_SPEC = 8000
LIMIT_AGENTS = 8000
LIMIT_LESSONS = 6000
LIMIT_SKILL_EACH = 8000
LIMIT_EXAMPLE_EACH = 6000
LIMIT_FEEDBACK = 6000
LIMIT_TOOL_RESULT = 16000
LIMIT_EXTRAS_TOTAL = 40000     # 超过此值只打印提醒，不再截断
CLI_INLINE_MAX = 4000          # CLI 提示词内直接内联上限；超长写成交接文件

HARNESS_ROOT = Path(__file__).resolve().parent.parent
LANES_ROOT = HARNESS_ROOT.parent / "Super Agent" / "lanes"


class HarnessError(Exception):
    pass


def now_str() -> str:
    return dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def stamp() -> str:
    return dt.datetime.now().strftime("%Y%m%d_%H%M%S")


class Paths:
    def __init__(self, project_root: Path):
        self.root = project_root.resolve()
        self.harness = self.root / "docs" / "harness"
        self.spec = self.harness / "SPEC.md"
        self.tasks = self.harness / "TASKS.md"
        self.progress = self.harness / "PROGRESS.md"

    def snapshot_dir(self, task_id: str) -> Path:
        return HARNESS_ROOT / "snapshots" / self.root.name / f"{task_id}_{stamp()}"


def read_text(p: Path) -> str:
    """读文本并统一去 BOM：PowerShell 的 Set-Content -Encoding utf8 会写 BOM，
    带 BOM 时首行任务 `- [ ] T01` 匹配不到，会被静默跳过。"""
    return p.read_text(encoding="utf-8-sig")


def find_task_block(tasks_text: str, task_id: str) -> str:
    lines = tasks_text.splitlines()
    start = None
    for i, line in enumerate(lines):
        m = TASK_LINE_RE.match(line)
        if m and m.group(2) == task_id:
            if m.group(1) == "x":
                raise HarnessError(f"任务 {task_id} 已经是 [x]，无需重复执行。")
            start = i
            break
    if start is None:
        raise HarnessError(f"TASKS.md 中找不到未完成的任务 {task_id}。")
    end = len(lines)
    for j in range(start + 1, len(lines)):
        if TASK_LINE_RE.match(lines[j]):
            end = j
            break
    return "\n".join(lines[start:end])


def pending_task_blocks(tasks_text: str) -> list:
    """解析 TASKS.md 中全部未完成（[ ]）任务块，返回 [(任务ID, 块文本)]。"""
    out = []
    cur_id, cur = None, []

    def flush():
        nonlocal cur_id, cur
        if cur_id and cur:
            out.append((cur_id, "\n".join(cur)))
        cur_id, cur = None, []

    for line in tasks_text.splitlines():
        m = TASK_LINE_RE.match(line)
        if m:
            flush()
            if m.group(1) == " ":
                cur_id, cur = m.group(2), [line]
        elif cur_id:
            cur.append(line)
    flush()
    return out


def resolve_mode(task_block: str, cli_api: Optional[str]) -> str:
    """调度模式：dual=双模型（执行+评审）/ designated=指定模型 / single=单模型。"""
    if review_api_of(task_block):
        return "dual"
    if (parse_task_field(task_block, "执行器") or "").strip() or cli_api:
        return "designated"
    return "single"


def route_adapter(task_block: str) -> Tuple[Optional[str], str]:
    """A6 分流：纯文本交付走豆包 API 直连，需读写文件或跑工具才走 Codex CLI。

    理由：Codex 每次开场即两万多 token 系统提示，最容易撞方舟突发保护；
    而 API 直连没有这层系统提示，同样的文本任务成本更低、几乎不触发限流。
    """
    switch = (os.environ.get("HARNESS_ROUTE") or "auto").strip().lower()
    if switch == "off":
        return None, "off"
    files = (parse_task_field(task_block, "目标文件") or "").strip()
    tools = (parse_task_field(task_block, "工具") or "").strip()
    if wants_isolation(task_block) or tools or files:
        return "codex", "auto-files"
    return "api", "auto-text"


def print_plan(paths: Paths, task_id: Optional[str], adapter_name: str, cli_api: Optional[str]) -> int:
    """--plan：只打印派工计划（谁执行、谁评审、兜底链、隔离、验收），不执行任何任务。"""
    registry = None
    if adapter_name == "api":
        try:
            registry = ApiRegistry.load()
        except HarnessError as exc:
            print(f"[plan] 警告：API 注册表不可用（{exc}），执行者信息将不完整。")
    pending = pending_task_blocks(read_text(paths.tasks))
    if task_id:
        pending = [(tid, blk) for tid, blk in pending if tid == task_id]
        if not pending:
            print(f"[plan] 任务 {task_id} 不存在或已完成 [x]。")
            return 1
    if not pending:
        print("[plan] 没有未完成的任务。")
        return 0
    print(f"[plan] 项目：{paths.root.name} | 适配器：{adapter_name}（来自 --adapter 或 .env WORKER_BACKEND）")
    for tid, block in pending:
        mode = resolve_mode(block, cli_api)
        mode_cn = {"dual": "双模型（执行+评审）", "designated": "指定模型", "single": "单模型"}[mode]
        executor = cli_api or (parse_task_field(block, "执行器") or "").strip()
        if registry is not None:
            chain = registry.resolve_chain(executor or None)
            executor_desc = chain[0].name if executor else f"{chain[0].name}（默认）"
            chain_desc = " → ".join(e.name for e in chain)
        else:
            executor_desc = executor or "（默认）"
            chain_desc = "（cli/mock 通道无 API 兜底链）"
        reviewer = review_api_of(block) or "无（不启用评审）"
        iso_raw = (parse_task_field(block, "隔离") or "").strip().lower()
        if iso_raw in ("on", "开", "true", "1"):
            isolation = "开（worktree 分支隔离，通过后自动合并）" if shutil.which("git") else "开（本机无 git，将报错）"
        else:
            isolation = "关（快照兜底）"
        verify_cmd = parse_task_field(block, "验收") or "（缺失！将按失败处理）"
        print(f"- {tid} | 模式：{mode_cn}")
        print(f"    执行者：{executor_desc}    兜底链：{chain_desc}")
        print(f"    评审者：{reviewer}")
        print(f"    隔离：{isolation}")
        print(f"    验收：{verify_cmd}")
    return 0


def parse_task_field(task_block: str, field: str) -> Optional[str]:
    m = re.search(rf"{field}\s*[:：]\s*([^\n|]*)", task_block)
    return m.group(1).strip() if m else None


REVIEW_OFF_VALUES = {"", "off", "none", "无", "关", "n/a"}


def review_api_of(task_block: str) -> Optional[str]:
    """任务字段「评审：<API名>」。未写或写 off/无/关 时返回 None（单模型模式，不启用评审）。"""
    raw = (parse_task_field(task_block, "评审") or "").strip()
    return None if raw.lower() in REVIEW_OFF_VALUES else raw


def parse_review_verdict(text: str) -> Tuple[bool, str]:
    """评审回包首行必须是 PASS 或 FAIL: 原因；格式不符按 FAIL 处理（宁严勿松）。"""
    first = next((ln.strip() for ln in (text or "").splitlines() if ln.strip()), "")
    upper = first.upper()
    if upper.startswith("PASS"):
        return True, first
    if upper.startswith("FAIL"):
        return False, first
    return False, f"评审输出格式不符（首行应以 PASS 或 FAIL 开头）：{first[:200]}"


def read_optional(p: Path) -> Optional[str]:
    """读取可选文稿的完整内容（上限与续传由调用处统一处理）。"""
    if p.exists() and p.is_file():
        t = read_text(p).strip()
        return t or None
    return None


def clip(text: str, limit: int, label: str) -> str:
    """仅用于控制台/存档等“预览”场景的可见截断；注入路径一律用 shard() 自动续传，不丢内容。"""
    if len(text) <= limit:
        return text
    dropped = len(text) - limit
    print(f"[预览截断] {label} 共 {len(text)} 字，仅显示前 {limit} 字（后 {dropped} 字只影响预览，不影响注入）。")
    return text[:limit]


def shard(text: str, size: int, label: str) -> list:
    """把一段注入文本切成 ≤size 的片；超过单片时打印 [续传] 警告，
    后续片带【续传 i/N】标头。与 clip() 的本质区别：不丢内容——剩余部分自动接力注入。"""
    text = (text or "").strip()
    if not text:
        return []
    if len(text) <= size:
        return [text]
    pieces = [text[i:i + size] for i in range(0, len(text), size)]
    print(f"[续传] {label} 共 {len(text)} 字，超过单片上限 {size}，自动分 {len(pieces)} 片接力注入（内容完整，不丢失）")
    return [pieces[0]] + [
        f"【续传 {i}/{len(pieces)}：{label}（接上文，同一份内容）】\n{p}"
        for i, p in enumerate(pieces[1:], 2)
    ]


def strip_html_comments(text: str) -> str:
    return re.sub(r"<!--.*?-->", "", text, flags=re.S).strip()


def collect_examples(raw: Optional[str], paths: Paths) -> list:
    """正例/反例字段：值可以是项目内文件的相对路径，也可以是直接内联的文字；
    多个之间用 、 或 ; 分隔。文件存在就读文件（更推荐），否则按字面处理。返回完整文本列表。"""
    if not raw:
        return []
    out = []
    for tok in re.split(r"[、;；]", raw):
        tok = tok.strip()
        if not tok:
            continue
        p = (paths.root / tok).resolve()
        try:
            p.relative_to(paths.root)
            is_file = p.exists() and p.is_file()
        except ValueError:
            is_file = False
        out.append(f"（来自文件 {tok}）\n{read_text(p).strip()}" if is_file else tok)
    return out


def load_skills(raw: Optional[str], paths: Paths) -> list:
    """技能包：项目 docs/harness/skills/<名>.md 优先，其次全局 Harness AI/skills/<名>.md。"""
    if not raw:
        return []
    found, missing = [], []
    for name in re.split(r"[、,，;；]", raw):
        name = name.strip()
        if not name:
            continue
        for cand in (
            paths.harness / "skills" / f"{name}.md",
            HARNESS_ROOT / "skills" / f"{name}.md",
        ):
            if cand.exists() and cand.is_file():
                found.append((name, read_text(cand).strip()))
                break
        else:
            missing.append(name)
    if missing:
        print(f"[skills] 未找到技能包：{', '.join(missing)}（查找位置：docs/harness/skills/ 与 Harness AI/skills/）")
    return found


def build_handoff_extras(task_block: str, paths: Paths, feedback: str = "") -> list:
    """主 AI → 执行 AI 的附加交接包：正例/反例 + 规则文件 + 教训库 + 技能包 + 失败回灌。
    返回“已分片的注入块列表”：任一块超过单片上限时自动接力续传，不截断、不丢失。"""
    chunks = []
    for ex in collect_examples(parse_task_field(task_block, "正例"), paths):
        chunks += shard(f"【正例（参照此质量与风格）】\n{ex}", LIMIT_EXAMPLE_EACH, "正例")
    for ex in collect_examples(parse_task_field(task_block, "反例"), paths):
        chunks += shard(f"【反例（禁止照此写）】\n{ex}", LIMIT_EXAMPLE_EACH, "反例")
    rules = read_optional(paths.root / "AGENTS.md")
    if rules:
        chunks += shard(f"【项目规则文件 AGENTS.md（必须遵守）】\n{rules}", LIMIT_AGENTS, "AGENTS.md 规则文件")
    for label, p in (
        ("全局教训库", HARNESS_ROOT / "LESSONS.md"),
        ("项目教训库", paths.harness / "LESSONS.md"),
    ):
        t = read_optional(p)
        if t:
            t = strip_html_comments(t)
            if t:
                chunks += shard(f"【{label}（过往踩坑经验，必须遵守）】\n{t}", LIMIT_LESSONS, label)
    for name, body in load_skills(parse_task_field(task_block, "技能"), paths):
        chunks += shard(f"【技能包：{name}】\n{body}", LIMIT_SKILL_EACH, f"技能包 {name}")
    if feedback:
        chunks += shard(f"【上一次尝试失败反馈（必须针对它修复）】\n{feedback}", LIMIT_FEEDBACK, "失败回灌")
    total = sum(len(c) for c in chunks)
    if total > LIMIT_EXTRAS_TOTAL:
        print(f"[续传] 交接包共 {total} 字，超过警戒线 {LIMIT_EXTRAS_TOTAL}；不会截断，已分 {len(chunks)} 片注入（建议思考AI 考虑拆分任务）")
    return chunks


def collect_artifacts(paths: Paths, files_str: Optional[str]) -> list:
    """采集任务声明的产物清单（存在性 + 字节数 + sha256 前 16 位），供看板与审计使用。"""
    out = []
    if not files_str:
        return out
    root = paths.root.resolve()
    for raw in re.split(r"[、,;；\n]", files_str):
        rel = raw.strip().strip("`").strip()
        if not rel:
            continue
        p = (paths.root / rel).resolve()
        try:
            p.relative_to(root)
        except ValueError:
            continue
        if not p.exists() or not p.is_file():
            continue
        data = p.read_bytes()
        out.append({
            "path": p.relative_to(root).as_posix(),
            "kind": "file",
            "bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest()[:16],
        })
    return out


def snapshot_files(paths: Paths, task_id: str, files_str: Optional[str]) -> Optional[Path]:
    if not files_str or files_str.strip() in {"", "无", "N/A", "n/a", "无/"}:
        return None
    tokens = re.split(r"[、;,；\s]+", files_str.strip())
    snap_dir = paths.snapshot_dir(task_id)
    snap_dir.mkdir(parents=True, exist_ok=True)
    copied = 0
    for tok in tokens:
        src = (paths.root / tok).resolve()
        if src.exists() and src.is_file():
            shutil.copy2(src, snap_dir / src.name)
            copied += 1
    print(f"[snapshot] 已备份 {copied} 个文件到 {snap_dir}")
    return snap_dir


def rollback(paths: Paths, task_id: str) -> None:
    base = HARNESS_ROOT / "snapshots" / paths.root.name
    if not base.exists():
        raise HarnessError(f"找不到任务 {task_id} 的快照目录，无法回滚。")
    matches = sorted([d for d in base.iterdir() if d.is_dir() and d.name.startswith(f"{task_id}_")])
    if not matches:
        raise HarnessError(f"找不到任务 {task_id} 的快照，无法回滚。")
    snap_dir = matches[-1]
    restored = 0
    for src in snap_dir.iterdir():
        dst = paths.root / src.name
        shutil.copy2(src, dst)
        restored += 1
    print(f"[rollback] 已从 {snap_dir} 还原 {restored} 个文件。")


class BaseAdapter:
    name = "base"

    def __init__(self, api_name: Optional[str] = None):
        self.api_name = api_name

    def run(self, task_id: str, task_block: str, spec_text: str, paths: Paths, feedback: str = "") -> Tuple[bool, str]:
        raise NotImplementedError


class MockAdapter(BaseAdapter):
    name = "mock"

    def run(self, task_id: str, task_block: str, spec_text: str, paths: Paths, feedback: str = "") -> Tuple[bool, str]:
        prompt = (
            f"[MockExecutor] 项目：{paths.root.name}\n"
            f"任务：{task_id}\n"
            f"SPEC 约束（前 {LIMIT_SPEC} 字）：\n{spec_text[:LIMIT_SPEC]}...\n"
            f"任务详情：\n{task_block}\n\n"
            "（Mock 模式：不联网、不修改业务代码，仅模拟执行器返回成功）"
        )
        extras = build_handoff_extras(task_block, paths, feedback)
        if extras:
            preview = "\n\n".join(extras)
            prompt += f"\n\n[将注入的交接包（共 {len(extras)} 片 / {len(preview)} 字，此处仅预览前 800 字）]\n{clip(preview, 800, 'Mock 交接包预览')}"
        print(prompt)
        return True, "Mock 执行器已按任务步骤完成模拟修改；未实际写入业务代码。"


class ApiEntry:
    """一条已注册的 API 执行AI（worker）。

    设计（对应需求 2/3/4）：
    - 多执行AI：config/apis.json 可挂任意多条 API，一条任务只派给一个执行AI。
    - 无感替换：协议统一为 OpenAI 兼容；换执行AI=改本条目或沿 fallback 链自动降级，任务文件零改动。
    - 命名：id 是稳定机器键；name 是默认人读名，可自由重命名（旧名放进 aliases 后旧引用仍生效）。
    - Key 不进本文件：只登记环境变量名（api_key_env），真实 Key 在 Harness AI/.env。
    """

    def __init__(self, data: dict, source: str = "config/apis.json"):
        self.source = source
        data = data or {}
        self.id = str(data.get("id") or "").strip()
        self.name = str(data.get("name") or self.id).strip()
        if not self.name:
            raise HarnessError(f"apis 配置中有条目缺少 id/name：{data}")
        self.aliases = [str(a).strip() for a in (data.get("aliases") or []) if str(a).strip()]
        self.protocol = (str(data.get("protocol") or "openai-chat")).strip().lower()
        self.base_url = str(data.get("base_url") or "").strip().rstrip("/")
        self.model = str(data.get("model") or "").strip()
        self.api_key = str(data.get("api_key") or "").strip()
        self.api_key_env = str(data.get("api_key_env") or "").strip()
        self.thinking = str(data.get("thinking") or "enabled").strip().lower()
        try:
            self.timeout = int(data.get("timeout") or 120)
        except (TypeError, ValueError):
            self.timeout = 120
        # 输出约束（都可选）：温度、最大输出、停止词（最多 4 个）、输出格式（json/text）
        self.temperature = data.get("temperature", None)
        self.max_tokens = data.get("max_tokens", None)
        self.stop = [str(s) for s in (data.get("stop") or []) if str(s).strip()]
        self.response_format = str(data.get("response_format") or "").strip().lower()
        self.fallback = str(data.get("fallback") or "").strip() or None
        self.enabled = bool(data.get("enabled", True))
        self.notes = str(data.get("notes") or "")

    def key_names(self) -> list:
        return [self.id, self.name] + self.aliases

    def matches(self, token: str) -> bool:
        t = token.strip().lower()
        return bool(t) and any(t == k.lower() for k in self.key_names())

    def resolve_key(self) -> str:
        # 两种填法二选一：
        # 1) api_key 直接写在 apis.json 本条目里（最简单）
        # 2) api_key_env 填环境变量名，真实 Key 放 .env
        key = self.api_key
        if not key and self.api_key_env:
            key = os.environ.get(self.api_key_env, "").strip()
        if not key:
            where = (
                f"在 apis.json 该条目填 api_key，或在 Harness AI/.env 写 {self.api_key_env}=..."
                if self.api_key_env
                else "在 apis.json 该条目填 api_key"
            )
            raise HarnessError(f"API「{self.name}」缺少 Key：请{where}。")
        return key


class ApiRegistry:
    """多 API 注册表：命名/多手/替换逻辑全在这里，Key 仍只在 .env。"""

    def __init__(self, entries: list, default: Optional[str], source: str):
        self.entries = entries
        self.default = default or (entries[0].name if entries else None)
        self.source = source

    @classmethod
    def load(cls) -> "ApiRegistry":
        cfg_path = HARNESS_ROOT / "config" / "apis.json"
        if cfg_path.exists():
            try:
                data = json.loads(read_text(cfg_path))
            except json.JSONDecodeError as exc:
                raise HarnessError(f"config/apis.json 不是合法 JSON：{exc}")
            raw = data.get("apis") or []
            entries = [ApiEntry(item, str(cfg_path)) for item in raw]
            if not entries:
                raise HarnessError("config/apis.json 里没有任何 API 条目。")
            names = [k.lower() for e in entries for k in e.key_names()]
            dup = {n for n in names if names.count(n) > 1}
            if dup:
                raise HarnessError(f"config/apis.json 存在重复的名称/别名：{sorted(dup)}")
            return cls(entries, data.get("default"), str(cfg_path))

        # 兼容旧模式：没有 apis.json 时按 ARK_* 环境变量合成一条
        if os.environ.get("ARK_API_KEY", "").strip():
            legacy = ApiEntry(
                {
                    "id": "api1",
                    "name": "ark-env",
                    "base_url": os.environ.get("ARK_BASE_URL") or "https://ark.cn-beijing.volces.com/api/v3",
                    "model": os.environ.get("ARK_MODEL") or "doubao-seed-2-1-lite-260915",
                    "api_key_env": "ARK_API_KEY",
                    "thinking": os.environ.get("ARK_THINKING") or "enabled",
                    "timeout": os.environ.get("ARK_TIMEOUT") or 120,
                },
                source=".env（兼容模式）",
            )
            return cls([legacy], "ark-env", "环境变量（兼容模式，建议迁移到 config/apis.json）")
        raise HarnessError(
            "没有任何 API 可用：请创建 Harness AI/config/apis.json 并登记至少一条 API"
            "（fields: id/name/base_url/model/api_key）。"
        )

    def find(self, token: Optional[str]) -> Optional[ApiEntry]:
        if not token:
            return None
        for e in self.entries:
            if e.matches(token):
                return e
        return None

    def default_entry(self) -> ApiEntry:
        e = self.find(self.default)
        if e:
            return e
        enabled = [x for x in self.entries if x.enabled]
        if not enabled:
            raise HarnessError("所有 API 条目都被 enabled=false 禁用。")
        return enabled[0]

    def resolve_chain(self, requested: Optional[str]) -> list:
        """请求名 → 主用条目 → 沿 fallback 组成兜底链（去重、跳过禁用）。"""
        entry = self.find(requested)
        if entry is None and requested:
            print(f"[api] 注册表中找不到「{requested}」，改用默认 API「{self.default_entry().name}」")
            entry = self.default_entry()
        elif entry is None:
            entry = self.default_entry()
        chain, seen = [], set()
        cur = entry
        while cur is not None and cur.id not in seen:
            seen.add(cur.id)
            if cur.enabled:
                chain.append(cur)
            cur = self.find(cur.fallback) if cur.fallback else None
        if not chain:
            raise HarnessError(f"API「{entry.name}」及其兜底链全部被禁用。")
        return chain

    def describe(self) -> str:
        lines = [f"API 注册表：{self.source}（默认：{self.default}）"]
        for e in self.entries:
            flag = "启用" if e.enabled else "禁用"
            fb = f" → fallback:{e.fallback}" if e.fallback else ""
            if e.api_key:
                keyinfo = "Key 已在 apis.json 内填写"
            elif e.api_key_env:
                has = "已配置" if os.environ.get(e.api_key_env, "").strip() else "未配置"
                keyinfo = f"Key 走 .env 变量 {e.api_key_env}（{has}）"
            else:
                keyinfo = "Key 未填（运行会报错提示）"
            lines.append(
                f"- {e.name}  [id={e.id}]  {flag}  model={e.model}{fb}\n"
                f"    别名：{', '.join(e.aliases) or '（无）'}  {keyinfo}\n"
                f"    说明：{e.notes or '（无）'}"
            )
            extra = []
            if e.temperature is not None:
                extra.append(f"temperature={e.temperature}")
            if e.max_tokens is not None:
                extra.append(f"max_tokens={e.max_tokens}")
            if e.stop:
                extra.append(f"stop={e.stop}")
            if e.response_format:
                extra.append(f"response_format={e.response_format}")
            if extra:
                lines.append("    输出约束：" + " ".join(extra))
        return "\n".join(lines)


def _mcp_module():
    """按需导入同目录的 mcp_client 模块（独立文件，保持 run_worker 可读）。"""
    try:
        import mcp_client
    except ImportError:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import mcp_client
    return mcp_client


class HttpApiAdapter(BaseAdapter):
    """文本型执行器：按注册表选择 API（任务字段「执行器」或 --api），
    调用 OpenAI 兼容 /chat/completions；失败沿 fallback 链自动降级（无感替换）。
    增强能力：
    - 交接包注入：正例/反例/AGENTS.md/教训库/技能包/失败回灌（build_handoff_extras）
    - 输出约束：stop / temperature / max_tokens / response_format（任务字段或 apis.json）
    - MCP 工具循环：任务字段「工具：on 或 服务器名」时挂载 config/mcp.json 的工具
    回包文字写入任务声明的 `交付物：<相对路径>`，落盘由本适配器完成，验收仍由调度器统一执行。"""

    name = "api"
    last_usage: Optional[dict] = None
    last_api: Optional[str] = None
    MAX_TOOL_ROUNDS = 8

    @staticmethod
    def _strip_fence(text: str) -> str:
        """仅当整段输出被一层 ``` 代码块包裹时剥掉外层围栏。"""
        t = text.strip()
        if t.startswith("```") and t.endswith("```") and t.count("```") == 2:
            lines = t.splitlines()
            if len(lines) >= 2:
                return "\n".join(lines[1:-1]).strip()
        return t

    @staticmethod
    def _task_stop(task_block: str) -> list:
        raw = parse_task_field(task_block, "停止词") or ""
        return [s.strip() for s in re.split(r"[,，、;；]", raw) if s.strip()]

    @staticmethod
    def _task_format(task_block: str) -> str:
        return (parse_task_field(task_block, "输出格式") or "").strip().lower()

    def _payload(self, entry: ApiEntry, messages: list, tools: list, task_block: str) -> dict:
        payload = {"model": entry.model, "messages": messages}
        if entry.thinking in ("disabled", "enabled", "auto"):
            payload["thinking"] = {"type": entry.thinking}
        if entry.temperature is not None:
            payload["temperature"] = entry.temperature
        if entry.max_tokens is not None:
            payload["max_tokens"] = entry.max_tokens
        fmt = self._task_format(task_block) or entry.response_format
        if fmt == "json":
            payload["response_format"] = {"type": "json_object"}
        elif fmt == "text":
            payload["response_format"] = {"type": "text"}
        stops = list(entry.stop) + self._task_stop(task_block)
        if stops:
            payload["stop"] = stops[:4]
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"
        return payload

    def _post(self, entry: ApiEntry, key: str, payload: dict):
        """单次请求；返回 (True, data) 或 (False, 错误说明)。"""
        req = urllib.request.Request(
            f"{entry.base_url}/chat/completions",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {key}",
                "Content-Type": "application/json; charset=utf-8",
            },
            method="POST",
        )
        print(
            f"[api] 使用「{entry.name}」POST {entry.base_url}/chat/completions "
            f"model={entry.model} thinking={entry.thinking}（timeout {entry.timeout}s）"
        )
        try:
            with urllib.request.urlopen(req, timeout=entry.timeout) as resp:
                raw = resp.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "replace")[:400]
            hints = {
                401: "鉴权失败（Key 错/失效）",
                404: "模型不存在或未开通（检查 model / 控制台开通）",
                429: "限流（TPM/RPM）或余额不足",
                400: "请求体不合法（检查字段/编码）",
            }
            return False, f"API HTTP {e.code}：{hints.get(e.code, '请求失败')}；响应：{body}"
        except Exception as e:  # 网络异常等
            return False, f"API 调用异常：{type(e).__name__} {e}"
        try:
            return True, json.loads(raw)
        except json.JSONDecodeError:
            return False, f"API 响应不是合法 JSON：{raw[:400]}"

    def _init_tools(self, task_block: str, paths: Paths):
        """按任务字段「工具：」挂载 MCP 工具。返回 (clients, tool_map, tools_payload)。"""
        raw = (parse_task_field(task_block, "工具") or "").strip()
        if not raw or raw.lower() in ("off", "无", "none"):
            return [], {}, []
        cfg_path = HARNESS_ROOT / "config" / "mcp.json"
        if not cfg_path.exists():
            print("[mcp] 任务要求工具，但没有 config/mcp.json，跳过工具挂载。")
            return [], {}, []
        try:
            servers_cfg = (json.loads(read_text(cfg_path)) or {}).get("servers") or {}
        except json.JSONDecodeError as exc:
            print(f"[mcp] config/mcp.json 不是合法 JSON：{exc}")
            return [], {}, []
        tokens = [t for t in re.split(r"[,，、;；\s]+", raw) if t]
        if any(t.lower() == "on" for t in tokens):
            chosen = [n for n, c in servers_cfg.items() if c.get("enabled", False)]
        else:
            chosen = []
            for t in tokens:
                if t in servers_cfg and servers_cfg[t].get("enabled", False):
                    chosen.append(t)
                else:
                    print(f"[mcp] 服务器「{t}」不存在或未启用，跳过。")
        mc = _mcp_module()
        clients, tool_map, tools_payload, used = [], {}, [], set()
        for name in chosen:
            c = servers_cfg.get(name) or {}
            cli = None
            try:
                cli = mc.MCPClient(
                    name,
                    c.get("command", ""),
                    c.get("args") or [],
                    cwd=str(paths.root),
                    env_extra=c.get("env") or {},
                )
                cli.start()
                tool_list = cli.list_tools()
            except Exception as e:
                print(f"[mcp] 服务器「{name}」启动失败：{type(e).__name__} {e}")
                if cli is not None:
                    cli.close()
                continue
            clients.append(cli)
            for t in tool_list:
                orig = str(t.get("name") or "tool")
                fname = re.sub(r"[^a-zA-Z0-9_-]", "_", f"{name}__{orig}")[:64]
                while fname in used:
                    fname = fname[:60] + "_x"
                used.add(fname)
                tool_map[fname] = (cli, orig)
                tools_payload.append(
                    {
                        "type": "function",
                        "function": {
                            "name": fname,
                            "description": (t.get("description") or "")[:512],
                            "parameters": t.get("inputSchema") or {"type": "object", "properties": {}},
                        },
                    }
                )
            print(f"[mcp] 已连接「{name}」，可用工具 {len(tool_list)} 个")
        return clients, tool_map, tools_payload

    def run(self, task_id: str, task_block: str, spec_text: str, paths: Paths, feedback: str = "") -> Tuple[bool, str]:
        deliverable = parse_task_field(task_block, "交付物")
        if not deliverable:
            raise HarnessError(
                "api 适配器需要在任务里声明「交付物：<相对路径>」；"
                "文本型执行器不会自己写文件，由本适配器按该路径落盘。"
            )
        target = (paths.root / deliverable).resolve()
        try:
            target.relative_to(paths.root)
        except ValueError:
            raise HarnessError(f"交付物路径越出项目根目录：{deliverable}")

        registry = ApiRegistry.load()
        requested = self.api_name or parse_task_field(task_block, "执行器")
        chain = registry.resolve_chain(requested)

        sys = "你是执行AI（worker）。严格只输出任务要求的最终内容，不寒暄、不解释、不使用代码块包裹整体。"
        spec_shards = shard(spec_text, LIMIT_SPEC, "SPEC 节选")
        user = (
            f"【当前任务 {task_id}】\n{task_block}\n\n"
            f"【SPEC 约束（节选）】\n{spec_shards[0] if spec_shards else '（无）'}\n\n"
            f"请直接输出要写入 `{deliverable}` 的完整文件内容。"
        )
        extras = build_handoff_extras(task_block, paths, feedback)
        if extras:
            user += "\n\n" + extras[0]
        messages_base = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        # 自动续传：SPEC 与交接包超出单片上限的余量作为后续消息接力注入，不丢内容
        for s in spec_shards[1:]:
            messages_base.append({"role": "user", "content": s})
        for c in extras[1:]:
            messages_base.append({"role": "user", "content": c})
        fmt = self._task_format(task_block)
        if fmt == "json":
            messages_base.append({"role": "user", "content": "【输出格式约束】只输出一个合法 JSON 对象，不要输出任何解释或其他文字。"})
        elif fmt == "text":
            messages_base.append({"role": "user", "content": "【输出格式约束】输出纯文本，不要使用 Markdown 代码块包裹。"})

        clients, tool_map, tools_payload = self._init_tools(task_block, paths)
        errors = []
        try:
            for idx, entry in enumerate(chain):
                try:
                    key = entry.resolve_key()
                except HarnessError as exc:
                    errors.append(f"[{entry.name}] {exc}")
                    if idx + 1 < len(chain):
                        print(f"[api] 「{entry.name}」不可用，降级到兜底「{chain[idx + 1].name}」")
                    continue

                messages = [dict(m) for m in messages_base]
                content = ""
                failed: Optional[str] = None
                mantissa_usage = None
                resp_model = entry.model

                for _round in range(self.MAX_TOOL_ROUNDS):
                    payload = self._payload(entry, messages, tools_payload, task_block)
                    ok_call, data = self._post(entry, key, payload)
                    if not ok_call:
                        failed = data
                        break
                    mantissa_usage = data.get("usage") or mantissa_usage
                    resp_model = data.get("model") or entry.model
                    choices = data.get("choices") or []
                    msg = (choices[0].get("message") if choices else None) or {}
                    tool_calls = msg.get("tool_calls") or []
                    if tool_calls and tools_payload:
                        messages.append(
                            {
                                "role": "assistant",
                                "content": msg.get("content") or None,
                                "tool_calls": tool_calls,
                            }
                        )
                        for tc in tool_calls:
                            fn = tc.get("function") or {}
                            fname = str(fn.get("name") or "")
                            raw_args = str(fn.get("arguments") or "{}")
                            try:
                                args = json.loads(raw_args) if raw_args.strip() else {}
                            except json.JSONDecodeError:
                                args = {}
                            hit = tool_map.get(fname)
                            if hit is None:
                                result = f"未知工具：{fname}"
                            else:
                                tool_cli, orig_name = hit
                                try:
                                    result = tool_cli.call_tool(orig_name, args)
                                except Exception as e:
                                    result = f"[工具调用失败] {type(e).__name__} {e}"
                            print(f"[mcp] 工具 {fname} 已执行（返回 {len(result)} 字符）")
                            result_pieces = shard(result, LIMIT_TOOL_RESULT, f"工具 {fname} 返回")
                            messages.append(
                                {
                                    "role": "tool",
                                    "tool_call_id": str(tc.get("id") or ""),
                                    "content": result_pieces[0],
                                }
                            )
                            # 工具返回超长：余量作为续传消息，不丢失输出
                            for p_ in result_pieces[1:]:
                                messages.append(
                                    {
                                        "role": "user",
                                        "content": f"【工具 {fname} 返回续（接上文）】\n{p_}",
                                    }
                                )
                        continue
                    content = str(msg.get("content") or "").strip()
                    break

                if failed is not None:
                    errors.append(f"[{entry.name}] {failed}")
                elif not content:
                    errors.append(f"[{entry.name}] API 返回空内容；model={resp_model}")
                else:
                    self.last_usage = mantissa_usage
                    self.last_api = entry.name
                    text = self._strip_fence(content)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_text(text + "\n", encoding="utf-8")
                    summary = (
                        f"api={entry.name} model={resp_model}（来自回包） delivery={deliverable} "
                        f"usage={json.dumps(self.last_usage, ensure_ascii=False)}\n"
                        f"回执（前 200 字）：{text[:200]}"
                    )
                    return True, summary

                if idx + 1 < len(chain):
                    print(f"[api] 「{entry.name}」失败，自动降级到兜底「{chain[idx + 1].name}」")
        finally:
            for c in clients:
                c.close()

        return False, "；".join(errors) if errors else "API 兜底链为空或全部被禁用。"


class DshAdapter(BaseAdapter):
    """DSH 直连文本执行器：用 Anthropic Messages 协议调用本机 DSH/Ark 直连桥。

    环境变量：
    - HARNESS_DSH_BRIDGE：桥地址，默认 http://127.0.0.1:8788
    - HARNESS_DSH_MODEL：模型名，默认 deepseek-v4-1-flash-261214
    - HARNESS_DSH_TIMEOUT：HTTP 超时秒数，默认 600（与桥上游超时一致）
    - HARNESS_DSH_MAX_TOKENS：最大输出 token 数，默认 32768
    - HARNESS_DSH_THINKING：thinking 开关，enabled（默认）或 disabled

    这是 text-only 执行器：没有工具循环，也没有自主文件读写能力，只把模型返回的
    text 块写入任务声明的「交付物：<相对路径>」。需要工具、命令执行或多文件修改的
    任务仍应走 codex。
    """

    name = "dsh"
    last_usage: Optional[dict] = None
    last_api: Optional[str] = None

    def run(self, task_id: str, task_block: str, spec_text: str, paths: Paths, feedback: str = "") -> Tuple[bool, str]:
        self.last_usage = None
        self.last_api = None
        deliverable = parse_task_field(task_block, "交付物")
        if not deliverable:
            raise HarnessError(
                "dsh 适配器需要在任务里声明「交付物：<相对路径>」；"
                "文本型执行器不会自己写文件，由本适配器按该路径落盘。"
            )
        target = (paths.root / deliverable).resolve()
        try:
            target.relative_to(paths.root)
        except ValueError:
            raise HarnessError(f"交付物路径越出项目根目录：{deliverable}")
        target_resolved = target.resolve()
        if target_resolved == paths.root or target_resolved.is_dir():
            raise HarnessError(f"交付物必须是项目内的文件路径（不能是目录/根目录）：{target_resolved}")

        bridge = (os.environ.get("HARNESS_DSH_BRIDGE") or "http://127.0.0.1:8788").strip().rstrip("/")
        model = (os.environ.get("HARNESS_DSH_MODEL") or "deepseek-v4-1-flash-261214").strip()
        try:
            timeout_s = int(os.environ.get("HARNESS_DSH_TIMEOUT") or "600")
            max_tokens = int(os.environ.get("HARNESS_DSH_MAX_TOKENS") or "32768")
        except ValueError as exc:
            raise HarnessError(f"DSH 环境变量中的数字配置无效：{exc}")
        if timeout_s <= 0 or max_tokens <= 0:
            raise HarnessError("HARNESS_DSH_TIMEOUT 与 HARNESS_DSH_MAX_TOKENS 必须是正整数。")
        thinking = (os.environ.get("HARNESS_DSH_THINKING") or "enabled").strip().lower()
        if thinking not in ("enabled", "disabled"):
            raise HarnessError("HARNESS_DSH_THINKING 只能是 enabled 或 disabled。")

        system = "你是执行AI（worker）。严格只输出任务要求的最终内容，不寒暄、不解释、不使用代码块包裹整体。"
        spec_shards = shard(spec_text, LIMIT_SPEC, "SPEC 节选")
        user_parts = [
            f"【当前任务 {task_id}】\n{task_block}",
            f"【SPEC 约束（节选）】\n{spec_shards[0] if spec_shards else '（无）'}",
            f"请直接输出要写入 `{deliverable}` 的完整文件内容。",
        ]
        extras = build_handoff_extras(task_block, paths, feedback)
        if extras:
            user_parts.append(extras[0])
        user_parts.extend(spec_shards[1:])
        user_parts.extend(extras[1:])

        fmt = (parse_task_field(task_block, "输出格式") or "").strip().lower()
        if fmt == "json":
            user_parts.append("【输出格式约束】只输出一个合法 JSON 对象，不要输出任何解释或其他文字。")
        elif fmt == "text":
            user_parts.append("【输出格式约束】输出纯文本，不要使用 Markdown 代码块包裹。")

        endpoint = bridge + "/v1/messages"
        payload = {
            "model": model,
            "max_tokens": max_tokens,
            "thinking": {"type": thinking},
            "system": system,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": "\n\n".join(part for part in user_parts if part)}
                    ],
                }
            ],
        }
        print(f"[dsh] POST {endpoint} model={model} thinking={thinking}（timeout {timeout_s}s）")

        raw = ""
        for attempt in range(2):
            try:
                request = urllib.request.Request(
                    endpoint,
                    data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(request, timeout=timeout_s) as resp:
                    raw = resp.read().decode("utf-8", "replace")
                break
            except urllib.error.HTTPError as exc:
                body = exc.read().decode("utf-8", "replace")[:400]
                if exc.code == 429:
                    if attempt == 0:
                        retry_after = exc.headers.get("Retry-After") if exc.headers else None
                        try:
                            delay_s = int(str(retry_after).strip())
                        except (TypeError, ValueError):
                            delay_s = 10
                        if delay_s <= 0:
                            delay_s = 10
                        delay_s = min(delay_s, 60)
                        print(f"[dsh] 收到 HTTP 429，按 Retry-After 等待 {delay_s} 秒后重试 1 次")
                        time.sleep(delay_s)
                        continue
                    return False, f"DSH HTTP 429：429 已重试一次仍失败；响应：{body}"
                return False, f"DSH HTTP {exc.code}：{body}"
            except (socket.timeout, TimeoutError):
                return False, f"DSH 请求超时（{timeout_s}s），桥或上游未在时限内响应"
            except (ConnectionRefusedError, urllib.error.URLError) as exc:
                reason = getattr(exc, "reason", exc)
                if (
                    isinstance(exc, (socket.timeout, TimeoutError))
                    or isinstance(reason, (socket.timeout, TimeoutError))
                    or "timed out" in str(reason).lower()
                ):
                    return False, f"DSH 请求超时（{timeout_s}s），桥或上游未在时限内响应"
                if (
                    isinstance(exc, ConnectionRefusedError)
                    or isinstance(reason, ConnectionRefusedError)
                    or "refused" in str(reason).lower()
                ):
                    return (
                        False,
                        f"直连桥未启动：{endpoint}。先运行 python \"Super Agent/dsh/ark_bridge.py\""
                        f"（或 start-bridge.bat）再试。原始错误：{type(exc).__name__} {exc}",
                    )
                return False, f"DSH 请求失败：{type(exc).__name__}：{exc}"
            except ValueError:
                return False, f"HARNESS_DSH_BRIDGE 地址不合法：{bridge}"
            except (http.client.HTTPException, http.client.IncompleteRead) as exc:
                return False, f"DSH 响应读取中断：{type(exc).__name__}"
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            return False, f"DSH 响应不是合法 JSON：{raw[:400]}"

        if not isinstance(data, dict):
            return False, f"DSH 回包顶层不是 JSON 对象：{raw[:400]}"

        self.last_usage = data.get("usage")
        stop_reason = data.get("stop_reason")
        if stop_reason == "max_tokens":
            return False, (
                f"DSH 回包被 max_tokens 截断（stop_reason=max_tokens）。"
                f"请调高 HARNESS_DSH_MAX_TOKENS（当前 {max_tokens}）或降低思考档位后重试。"
            )

        content = data.get("content")
        text_parts = []
        if isinstance(content, str):
            text_parts.append(content)
        elif isinstance(content, list):
            for block in content:
                if isinstance(block, dict) and block.get("type") == "text":
                    piece = block.get("text")
                    if piece:
                        text_parts.append(str(piece))
        text = "".join(text_parts).strip()
        text = HttpApiAdapter._strip_fence(text)
        if not text:
            preview = json.dumps(data, ensure_ascii=False)[:400]
            return False, f"DSH 回包 content 为空、无 text 块或剥离围栏后为空，未写入交付物；响应：{preview}"

        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text + "\n", encoding="utf-8")
        except OSError as exc:
            return False, f"写入交付物失败（{type(exc).__name__}）：{exc}"

        usage = self.last_usage
        self.last_api = f"dsh:{model}"
        summary = (
            f"api=dsh model={model} delivery={deliverable} "
            f"usage={json.dumps(usage, ensure_ascii=False)}\n"
            f"回执（前 200 字）：{text[:200]}"
        )
        return True, summary

class CliAdapter(BaseAdapter):
    name = "cli"
    last_usage: Optional[dict] = None

    def _build_base_cmd(self) -> list:
        exe = os.environ.get("HARNESS_CLI_PATH", "").strip()
        if exe:
            return [exe]
        versions = Path.home() / ".local" / "share" / "cursor-agent" / "versions"
        if versions.exists():
            found = sorted(versions.glob("*/dist-package/index.js"))
            if found:
                pkg = found[-1].parent
                node = pkg / "node.exe"
                if node.exists():
                    return [str(node), str(found[-1])]
        for cand in ("agent", "cursor-agent"):
            hit = shutil.which(cand)
            if hit:
                return [hit]
        raise HarnessError(
            "找不到 Cursor CLI（agent）。请先安装 Cursor CLI（Windows 包解压到 ~/.local/share/cursor-agent/versions/<版本>/），"
            "或在 .env 中设置 HARNESS_CLI_PATH 指向 agent 可执行文件。"
        )

    def run(self, task_id: str, task_block: str, spec_text: str, paths: Paths, feedback: str = "") -> Tuple[bool, str]:
        base = self._build_base_cmd()
        model = (os.environ.get("HARNESS_CLI_MODEL") or "auto").strip()
        timeout_s = int(os.environ.get("HARNESS_CLI_TIMEOUT") or "600")
        files_str = parse_task_field(task_block, "目标文件") or "（未声明，禁止创建新文件）"

        spec_shards = shard(spec_text, LIMIT_SPEC, "SPEC 节选")
        extras = build_handoff_extras(task_block, paths, feedback)
        prompt = (
            f"你是 Harness 执行器（无人值守非交互模式）。项目根目录：{paths.root}\n\n"
            f"【SPEC 约束（节选）】\n{spec_shards[0] if spec_shards else '（无）'}\n\n"
            f"【当前任务 {task_id}】\n{task_block}\n\n"
            "【执行要求】\n"
            f"1. 只完成上面这一条任务；只允许修改或创建这些文件：{files_str}。禁止改动其他文件。\n"
            "2. 不要运行验收命令，不要编辑 TASKS.md / PROGRESS.md；验收与勾选由调度器完成。\n"
            "3. 完成后用一句话说明实际改动。"
        )
        # 自动续传：CLI 提示词走命令行参数（Windows 有长度上限），超长部分完整写成交接文件，由 agent 自己读取
        handoff_file = None
        handoff_parts = spec_shards[1:] + extras
        if handoff_parts:
            joined = "\n\n".join(handoff_parts)
            if len(joined) > CLI_INLINE_MAX:
                handoff_file = paths.root / ".harness" / f"handoff_{task_id}_{stamp()}.md"
                handoff_file.parent.mkdir(parents=True, exist_ok=True)
                handoff_file.write_text(joined, encoding="utf-8")
                prompt += (
                    f"\n\n【附加交接包（完整内容在交接文件中）】共 {len(joined)} 字，"
                    f"已写入 `{handoff_file.relative_to(paths.root).as_posix()}`。"
                    "开始执行前必须先完整读取该文件，并严格遵守其中全部规则、正例/反例、教训与技能要求。"
                )
                print(f"[续传] 交接包共 {len(joined)} 字（超过内联上限 {CLI_INLINE_MAX}），已写入 {handoff_file}，由 agent 自行读取")
            else:
                prompt += "\n\n" + joined
        fmt = (parse_task_field(task_block, "输出格式") or "").strip().lower()
        if fmt == "json":
            prompt += "\n\n【输出格式约束】交付文件内容必须是合法 JSON。"
        cmd = base + [
            "-p", prompt,
            "--model", model,
            "--output-format", "json",
            "--force", "--trust",
            "--workspace", str(paths.root),
        ]
        print(f"[cli] 调用：{base[0]} --model {model} --workspace {paths.root}（timeout {timeout_s}s）")
        try:
            proc = subprocess.run(
                cmd,
                shell=False, cwd=str(paths.root),
                capture_output=True, text=True,
                encoding="utf-8", errors="replace", timeout=timeout_s,
            )
        except subprocess.TimeoutExpired:
            return False, f"Cursor CLI 执行超时（>{timeout_s}s），已终止。"
        finally:
            if handoff_file is not None:
                try:
                    handoff_file.unlink(missing_ok=True)
                except OSError:
                    pass

        out = (proc.stdout or "").strip()
        err = (proc.stderr or "").strip()
        payload = None
        for line in out.splitlines():
            line = line.strip()
            if line.startswith("{"):
                try:
                    payload = json.loads(line)
                    break
                except json.JSONDecodeError:
                    continue
        if payload is None:
            tail = (out or err)[-800:]
            return False, f"Cursor CLI 未返回可解析 JSON（退出码 {proc.returncode}）。输出尾部：\n{tail}"

        self.last_usage = payload.get("usage")
        result_text = (payload.get("result") or "").strip()
        ok = (not payload.get("is_error", True)) and proc.returncode == 0
        summary = (
            f"model={model} session={payload.get('session_id')} "
            f"duration={payload.get('duration_ms')}ms "
            f"usage={json.dumps(self.last_usage, ensure_ascii=False)}\n"
            f"回执：{result_text[:500]}"
        )
        return ok, summary


class CodexAdapter(BaseAdapter):
    """Codex CLI 执行器：codex exec --json -o -C -p（非交互，结构化回执）。

    与 CliAdapter 的区别：回执是 JSONL 事件流，能拿到 usage / 工具调用 / 错误类别；
    且通过 -p <profile> 绑定每个 lane 自己的 provider 与 Key。
    契约见 Super Agent/PMO/契约与验收.md 第 3 节。
    """

    name = "codex"
    last_usage = None
    last_lane = None
    last_events_path = None
    last_error_kind = None
    last_backoff_count = 0
    last_warmup_requests = 0
    last_warmup_tokens = 0

    def _exe(self) -> str:
        exe = os.environ.get("HARNESS_CODEX_PATH", "").strip()
        if exe:
            return exe
        hit = shutil.which("codex")
        if hit:
            return hit
        npm_global = Path(r"D:\My File\Cursor Project\Material\node\global\codex.cmd")
        if npm_global.exists():
            return str(npm_global)
        raise HarnessError(
            "找不到 codex 可执行文件。请安装 Codex CLI（npm i -g @openai/codex），"
            "或在 .env 中设置 HARNESS_CODEX_PATH。"
        )

    def _lane(self) -> Tuple[str, str]:
        """返回 (lane 名, codex profile 名)。lane 只管凭据与并发槽，与 worktree 正交。

        优先级：显式 --lane / HARNESS_CODEX_LANE > --api 名 > lanes.json 中第一个启用的 lane > doubao。
        """
        raw = os.environ.get("HARNESS_CODEX_LANE") or getattr(self, "api_name", None)
        if not raw:
            manifest = LANES_ROOT / "lanes.json"
            if manifest.exists():
                try:
                    data = json.loads(manifest.read_text(encoding="utf-8"))
                    for name, rec in (data.get("lanes") or {}).items():
                        if (rec or {}).get("enabled", True):
                            raw = name
                            break
                except (json.JSONDecodeError, OSError):
                    raw = None
        lane = str(raw or "doubao").strip() or "doubao"
        return lane, lane

    def _codex_env(self, lane: str) -> dict:
        """按 lane 注入 CODEX_HOME，否则子进程会用到默认 ~/.codex 的凭据与状态。"""
        env = dict(os.environ)
        lane_home = LANES_ROOT / lane
        if lane_home.is_dir():
            env["CODEX_HOME"] = str(lane_home)
        return env

    def _prompt(self, task_id: str, task_block: str, spec_text: str, paths: Paths, feedback: str) -> str:
        files_str = parse_task_field(task_block, "目标文件") or "（未声明，禁止创建新文件）"
        shards = shard(spec_text, LIMIT_SPEC, "SPEC 节选")
        extras = build_handoff_extras(task_block, paths, feedback)
        prompt = (
            f"你是 Harness 执行器（无人值守非交互）。项目根目录：{paths.root}\n\n"
            f"【SPEC 约束（节选）】\n{shards[0] if shards else '（无）'}\n\n"
            f"【当前任务 {task_id}】\n{task_block}\n\n"
            "【执行要求】\n"
            f"1. 只完成上面这一条任务；只允许修改或创建这些文件：{files_str}。禁止改动其他文件。\n"
            "2. 不要运行验收命令，不要编辑 TASKS.md / PROGRESS.md；验收与勾选由调度器完成。\n"
            "3. 需要写文件时用 PowerShell（Set-Content -Encoding utf8），不要用 apply_patch。\n"
            "4. 完成后用一句话说明实际改动。"
        )
        parts = shards[1:] + extras
        if parts:
            joined = "\n\n".join(parts)
            if len(joined) > CLI_INLINE_MAX:
                handoff = paths.root / ".harness" / f"handoff_{task_id}_{stamp()}.md"
                handoff.parent.mkdir(parents=True, exist_ok=True)
                handoff.write_text(joined, encoding="utf-8")
                prompt += (
                    f"\n\n【附加交接包】共 {len(joined)} 字，已写入 "
                    f"`{handoff.relative_to(paths.root).as_posix()}`，开始前必须完整读取。"
                )
            else:
                prompt += "\n\n" + joined
        if (parse_task_field(task_block, "输出格式") or "").strip().lower() == "json":
            prompt += "\n\n【输出格式约束】交付文件内容必须是合法 JSON。"
        return prompt

    @staticmethod
    def _parse_events(raw_lines: list) -> Tuple[Optional[dict], str, str, int]:
        """解析 JSONL。返回 (usage, 末条 message, error_kind, unknown 行数)。"""
        usage = None
        last_msg = ""
        error_kind = None
        unknown = 0
        for line in raw_lines:
            line = line.strip()
            if not line.startswith("{"):
                if line:
                    unknown += 1
                continue
            try:
                ev = json.loads(line)
            except json.JSONDecodeError:
                unknown += 1
                continue
            etype = ev.get("type")
            if etype == "turn.completed":
                usage = ev.get("usage") or usage
                continue
            if etype != "item.completed":
                continue
            item = ev.get("item") or {}
            itype = item.get("type")
            if itype == "agent_message":
                last_msg = (item.get("text") or "").strip() or last_msg
            elif itype == "error":
                msg = str(item.get("message") or "")
                if "Model metadata" in msg and "not found" in msg:
                    continue  # 无害告警：豆包不在 OpenAI 模型目录
                low = msg.lower()
                if "requestbursttoofast" in low or "burst" in low:
                    error_kind = "burst"
                elif "rate limit" in low or "quota" in low or "429" in low:
                    error_kind = "quota"
                else:
                    error_kind = error_kind or "crash"
        return usage, last_msg, error_kind, unknown

    def run(self, task_id: str, task_block: str, spec_text: str, paths: Paths, feedback: str = "") -> Tuple[bool, str]:
        exe = self._exe()
        lane, profile = self._lane()
        self.last_lane = lane
        self.last_backoff_count = 0

        sandbox = (os.environ.get("HARNESS_CODEX_SANDBOX") or "workspace-write").strip()
        timeout_s = int(os.environ.get("HARNESS_CODEX_TIMEOUT") or "900")
        max_backoff = int(os.environ.get("HARNESS_CODEX_BACKOFF_MAX") or "2")
        backoff_base = int(os.environ.get("HARNESS_CODEX_BACKOFF_BASE") or "8")

        prompt = self._prompt(task_id, task_block, spec_text, paths, feedback)

        try:
            warm = ArkWarmup(lane)
            _, warm_note = warm.run(len(prompt))
            self.last_warmup_requests = warm.requests
            self.last_warmup_tokens = warm.fed_tokens
        except Exception as exc:  # 预热失败绝不能挡住真正的派发
            warm_note = f"预热异常（已忽略）：{exc}"
        print(f"[warmup] lane={lane} {warm_note}")

        runs_dir = HARNESS_ROOT / "runs" / paths.root.name
        runs_dir.mkdir(parents=True, exist_ok=True)
        events_path = runs_dir / f"{task_id}_{stamp()}.events.jsonl"
        last_msg_path = runs_dir / f"{task_id}_{stamp()}.last.txt"

        cmd = [
            exe, "exec",
            "--json",
            "-o", str(last_msg_path),
            "-C", str(paths.root),
            "-p", profile,
            "-s", sandbox,
            "-c", 'approval_policy="never"',
            "--skip-git-repo-check",
            "-",
        ]
        print(f"[codex] lane={lane} profile={profile} sandbox={sandbox} timeout={timeout_s}s CODEX_HOME={LANES_ROOT / lane if (LANES_ROOT / lane).is_dir() else '默认'}")

        attempt = 0
        proc = None
        while True:
            attempt += 1
            try:
                proc = subprocess.run(
                    cmd,
                    cwd=str(paths.root),
                    input=prompt,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=timeout_s,
                    env=self._codex_env(lane),
                )
            except subprocess.TimeoutExpired:
                self.last_error_kind = "timeout"
                return False, f"codex exec 超时（>{timeout_s}s），已终止。"
            except FileNotFoundError as exc:
                raise HarnessError(f"codex 启动失败：{exc}")

            events_path.write_text(proc.stdout or "", encoding="utf-8")
            self.last_events_path = str(events_path)

            usage, last_msg, error_kind, unknown = self._parse_events((proc.stdout or "").splitlines())
            self.last_usage = usage
            self.last_error_kind = error_kind

            if proc.returncode == 0:
                break
            burst = error_kind in ("burst", "quota") or "RequestBurstTooFast" in ((proc.stdout or "") + (proc.stderr or ""))
            if burst and attempt <= max_backoff:
                wait = backoff_base * (2 ** (attempt - 1))
                self.last_backoff_count += 1
                print(f"[codex] 命中限流（{error_kind or 'burst'}），{wait}s 后第 {attempt + 1} 次尝试")
                time.sleep(wait)
                continue
            break

        if last_msg_path.exists():
            try:
                written = last_msg_path.read_text(encoding="utf-8").strip()
                if written:
                    last_msg = written
            except OSError:
                pass

        if proc is None:
            return False, "codex 未执行。"
        ok = proc.returncode == 0
        tail = ((proc.stderr or "").strip() or (proc.stdout or "").strip())[-600:]
        summary = (
            f"lane={lane} profile={profile} exit={proc.returncode} attempts={attempt} "
            f"backoff={self.last_backoff_count} "
            f"usage={json.dumps(self.last_usage, ensure_ascii=False) if self.last_usage else '（无）'} "
            f"error_kind={self.last_error_kind or 'none'} events={events_path.name}\n"
            f"回执：{last_msg[:500] or tail}"
        )
        return ok, summary


ADAPTER_REGISTRY: dict[str, type] = {}


def register_adapter(name: str, cls: type) -> type:
    """统一登记执行器适配器并原样返回 cls（便于装饰器式复用）。"""
    ADAPTER_REGISTRY[name] = cls
    return cls


register_adapter("mock", MockAdapter)
register_adapter("api", HttpApiAdapter)
register_adapter("cli", CliAdapter)
register_adapter("codex", CodexAdapter)
register_adapter("dsh", DshAdapter)

# 别名：既有调度/分流代码继续引用 ADAPTERS，与注册表指向同一个 dict。
ADAPTERS = ADAPTER_REGISTRY


def run_review(review_api: str, task_id: str, task_block: str, spec_text: str, paths: Paths, verify_out: str) -> Tuple[bool, str, Optional[dict], Optional[str]]:
    """双模型自评审的评审环节：把任务 + SPEC + 验收输出 + 交付物交给独立 API 复审。
    回包首行 PASS → 通过；FAIL: 原因 → 失败（原因回灌执行AI 重跑）。
    返回 (passed, verdict, usage, 实际评审API名)。"""
    registry = ApiRegistry.load()
    chain = registry.resolve_chain(review_api)

    contents = []
    deliverable = parse_task_field(task_block, "交付物")
    if deliverable:
        p = (paths.root / deliverable).resolve()
        if p.exists() and p.is_file():
            contents.append((deliverable, read_text(p)))
    for tok in re.split(r"[、;,；\s]+", parse_task_field(task_block, "目标文件") or ""):
        tok = tok.strip()
        if not tok or tok in {"无", "N/A", "n/a"}:
            continue
        p = (paths.root / tok).resolve()
        if p.exists() and p.is_file() and all(name != tok for name, _ in contents):
            contents.append((tok, read_text(p)))
    if not contents:
        return False, "评审失败：找不到可评审的交付物文件（任务需声明 交付物： 或 目标文件：）", None, None

    system = (
        "你是评审AI（reviewer），与执行AI 相互独立，只做质量裁决，不修改任何文件。"
        "严格对照任务要求与 SPEC 审查交付物。第一行必须只输出 PASS 或 `FAIL: 原因`（一行写完），"
        "通过后可在后续行补充简短意见；发现问题必须判 FAIL。"
    )
    spec_shards = shard(spec_text, LIMIT_SPEC, "SPEC 节选（评审用）")
    file_shards = []
    for name, body in contents:
        file_shards += shard(f"（文件 {name}）\n{body}", LIMIT_SPEC, f"评审交付物 {name}")
    user = (
        f"【待评审任务 {task_id}】\n{task_block}\n\n"
        f"【SPEC 约束（节选）】\n{spec_shards[0] if spec_shards else '（无）'}\n\n"
        f"【验收命令输出】\n{(verify_out or '（无）').strip()[-2000:]}\n\n"
        f"【交付物内容】\n{file_shards[0] if file_shards else '（空）'}"
    )
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    for s in spec_shards[1:] + file_shards[1:]:
        messages.append({"role": "user", "content": s})

    reviewer = HttpApiAdapter()
    errors = []
    for entry in chain:
        try:
            key = entry.resolve_key()
        except HarnessError as exc:
            errors.append(f"[{entry.name}] {exc}")
            continue
        payload = {"model": entry.model, "messages": messages}
        if entry.thinking in ("disabled", "enabled", "auto"):
            payload["thinking"] = {"type": entry.thinking}
        if entry.max_tokens is not None:
            payload["max_tokens"] = entry.max_tokens
        ok_call, data = reviewer._post(entry, key, payload)
        if not ok_call:
            errors.append(f"[{entry.name}] {data}")
            continue
        choices = data.get("choices") or []
        msg = (choices[0].get("message") if choices else None) or {}
        content = str(msg.get("content") or "").strip()
        if not content:
            errors.append(f"[{entry.name}] 评审返回空内容")
            continue
        passed, verdict = parse_review_verdict(content)
        return passed, verdict, data.get("usage"), entry.name
    return False, "；".join(errors) if errors else "评审兜底链为空", None, None


ISOLATE_VALUES = {"on", "开", "true", "1"}


def wants_isolation(task_block: str) -> bool:
    return (parse_task_field(task_block, "隔离") or "").strip().lower() in ISOLATE_VALUES


def _git(args: list, cwd: Path) -> Tuple[int, str]:
    try:
        r = subprocess.run(
            ["git", *args], cwd=str(cwd),
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
    except FileNotFoundError:
        raise HarnessError("未找到 git 命令：任务声明了「隔离：on」但本机没有 Git，请安装后重试。")
    return r.returncode, ((r.stdout or "") + (r.stderr or "")).strip()


class Isolation:
    """P1-2 worktree 隔离现场：独立分支 + 独立工作目录，通过后自动合并（用户 2026-12-17 拍板）。"""

    def __init__(self, repo_root: Path, branch: str, worktree: Path, project_rel: Path, paths: Paths, orig_branch: str):
        self.repo_root = repo_root
        self.branch = branch
        self.worktree = worktree
        self.project_rel = project_rel  # 项目根相对仓库根的路径
        self.paths = paths              # 隔离区内的项目 Paths（执行器落盘与验收都在这里跑）
        self.orig_branch = orig_branch


def prepare_isolation(paths: Paths, task_id: str) -> Isolation:
    """建 harness/<任务>_<时间戳> 分支与 worktree（Harness AI/worktrees/<项目>/<任务>_<时间戳>）。"""
    rc, out = _git(["rev-parse", "--show-toplevel"], paths.root)
    if rc != 0:
        raise HarnessError(f"「隔离：on」要求项目位于 git 仓库内，但 {paths.root} 不在仓库中：{out[:200]}")
    repo_root = Path(out.splitlines()[-1].strip()).resolve()
    rc, branch_out = _git(["rev-parse", "--abbrev-ref", "HEAD"], repo_root)
    if rc != 0:
        raise HarnessError(f"读取当前分支失败：{branch_out[:200]}")
    orig_branch = branch_out.splitlines()[-1].strip()
    try:
        rel = paths.root.resolve().relative_to(repo_root)
    except ValueError:
        rel = Path(".")
    s = stamp()
    branch = f"harness/{task_id}_{s}"
    wt_root = HARNESS_ROOT / "worktrees" / paths.root.name / f"{task_id}_{s}"
    wt_root.parent.mkdir(parents=True, exist_ok=True)
    rc, out = _git(["worktree", "add", "-b", branch, str(wt_root), "HEAD"], repo_root)
    if rc != 0:
        raise HarnessError(f"git worktree 创建失败：{out[:400]}")
    iso_paths = Paths(wt_root / rel)
    print(f"[isolate] 隔离区已就绪：分支 {branch} | worktree {wt_root}（落盘与验收均在隔离区执行）")
    return Isolation(repo_root, branch, wt_root, rel, iso_paths, orig_branch)


def finalize_isolation(iso: Isolation, task_block: str, task_id: str, verified_ok: bool) -> dict:
    """任务结束后处理隔离区：通过 → 提交声明的交付文件并自动合并回原分支，再清理；未通过 → 保留现场待查。"""
    info = {"branch": iso.branch, "worktree": str(iso.worktree), "original_branch": iso.orig_branch, "merged": False}
    if not verified_ok:
        info["note"] = "任务未通过，保留隔离区与分支待排查（清理：git worktree remove --force <worktree> && git branch -D <branch>）"
        print(f"[isolate] 任务未通过：保留现场（分支 {iso.branch} 不合并）")
        return info

    declared = []
    d = parse_task_field(task_block, "交付物")
    if d:
        declared.append(d)
    for tok in re.split(r"[、;,；\s]+", parse_task_field(task_block, "目标文件") or ""):
        tok = tok.strip()
        if tok and tok not in {"无", "N/A", "n/a"} and tok not in declared:
            declared.append(tok)
    existing = [f for f in declared if (iso.paths.root / f).exists()]
    if existing:
        wt_files = [(iso.project_rel / f).as_posix() for f in existing]
        rc, out = _git(["add", "--", *wt_files], iso.worktree)
        if rc != 0:
            info["note"] = f"git add 失败：{out[:200]}；保留隔离区"
            print(f"[isolate] git add 失败：{out[:300]}")
            return info

    rc, status_out = _git(["status", "--porcelain"], iso.worktree)
    info["worktree_status"] = status_out[:500]
    if status_out.strip():
        title = next((ln.strip() for ln in task_block.splitlines() if ln.strip()), task_id)
        title = re.sub(r"^-\s*\[[ x]\]\s*", "", title)[:80]
        msg = f"harness {task_id}: {title}"
        rc, out = _git(["commit", "-m", msg, "--quiet"], iso.worktree)
        if rc != 0:
            info["note"] = f"隔离区提交失败：{out[:200]}；保留现场"
            print(f"[isolate] 提交失败：{out[:300]}")
            return info
        print(f"[isolate] 已在隔离区提交：{msg}")
    else:
        print("[isolate] 隔离区无文件变化，跳过提交")

    rc, out = _git(["merge", "--no-ff", "-m", f"Merge {iso.branch}（{task_id} 通过验收后自动合并）", iso.branch], iso.repo_root)
    if rc != 0:
        info["note"] = f"自动合并失败（主工作区可能有未提交改动或冲突）：{out[:200]}；分支已保留待人工处理"
        print(f"[isolate] 自动合并失败：{out[:300]}")
        return info
    info["merged"] = True
    rc, head_out = _git(["rev-parse", "HEAD"], iso.repo_root)
    info["merge_commit"] = head_out.splitlines()[-1].strip() if rc == 0 else None
    rc, out = _git(["worktree", "remove", str(iso.worktree)], iso.repo_root)
    if rc != 0:
        _git(["worktree", "remove", "--force", str(iso.worktree)], iso.repo_root)
    _git(["branch", "-d", iso.branch], iso.repo_root)
    print(f"[isolate] 已自动合并 {iso.branch} → {iso.orig_branch}（{str(info.get('merge_commit'))[:8]}）并清理隔离区")
    return info


def run_verify(command: str, cwd: Path) -> Tuple[int, str]:
    print(f"[verify] 执行：{command}")
    result = subprocess.run(command, shell=True, cwd=str(cwd), capture_output=True, text=True, encoding="utf-8", errors="replace")
    out = (result.stdout or "") + (result.stderr or "")
    print(out)
    return result.returncode, out


def append_progress(paths: Paths, task_id: str, ok: bool, files_str: str, output: str, note: str) -> None:
    section = (
        f"\n### {now_str()} — {task_id}\n"
        f"- 状态：{'通过' if ok else '失败'}\n"
        f"- 改动文件：{files_str or '无'}\n"
        f"- 校验输出：{output.strip()[:800]}\n"
        f"- 备注：{note}\n"
    )
    with paths.progress.open("a", encoding="utf-8") as f:
        f.write(section)


@contextlib.contextmanager
def file_lock(target: Path, timeout: float = 30.0):
    """跨进程互斥：并行子进程会同时读改写 TASKS.md，必须串行化，否则 [x] 会被覆盖。"""
    lock = target.with_name(target.name + ".lock")
    deadline = time.monotonic() + timeout
    while True:
        try:
            fd = os.open(str(lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            break
        except FileExistsError:
            try:
                if time.time() - lock.stat().st_mtime > 120:  # 陈旧锁兜底
                    lock.unlink(missing_ok=True)
                    continue
            except OSError:
                pass
            if time.monotonic() > deadline:
                raise HarnessError(f"等待文件锁超时：{lock}")
            time.sleep(0.1)
    try:
        yield
    finally:
        try:
            os.close(fd)
        except OSError:
            pass
        try:
            lock.unlink(missing_ok=True)
        except OSError:
            pass


def tick_task(paths: Paths, task_id: str) -> None:
    with file_lock(paths.tasks):
        text = read_text(paths.tasks)
        pattern = re.compile(rf"^(-\s*)\[ \]\s*({re.escape(task_id)}\b.*)$", re.M)
        new_text, count = pattern.subn(r"\1[x] \2", text, count=1)
        if count == 0:
            raise HarnessError(f"TASKS.md 中未找到可勾选的任务 {task_id}。")
        paths.tasks.write_text(new_text, encoding="utf-8")


def load_env(*env_paths: Path) -> None:
    for p in env_paths:
        if not p.exists():
            continue
        for raw in read_text(p).splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.split("#", 1)[0].strip()
            if key and key not in os.environ:
                os.environ[key] = value


class ArkWarmup:
    """按需爬坡预热（A3）。

    方舟的突发保护按输入体积增长速度判 429，Codex 每次开场就是两万多 token。
    这里在真正派发前，用同一 lane 的凭据把体积按几何阶梯喂上去，把窗口喂热。
    只在该 lane 输入预计超阈值时触发；多 lane 各自独立，不共享预热结果。
    """

    def __init__(self, lane: str):
        self.lane = lane
        self.requests = 0
        self.fed_tokens = 0
        self.last_status = None
        self.model = ""
        self.endpoint = ""
        self.key = ""
        self._load()

    def _load(self) -> None:
        lane_dir = LANES_ROOT / self.lane
        cfg = lane_dir / "config.toml"
        auth = lane_dir / "auth.json"
        if not cfg.exists():
            return
        text = cfg.read_text(encoding="utf-8", errors="replace")
        m = re.search(r'^model\s*=\s*"([^"]+)"', text, re.M)
        if m:
            self.model = m.group(1)
        b = re.search(r'^base_url\s*=\s*"([^"]+)"', text, re.M)
        if b:
            self.endpoint = b.group(1).rstrip("/") + "/chat/completions"
        if auth.exists():
            try:
                self.key = (json.loads(auth.read_text(encoding="utf-8")) or {}).get("OPENAI_API_KEY", "")
            except (json.JSONDecodeError, OSError):
                self.key = ""

    def available(self) -> bool:
        return bool(self.model and self.endpoint and self.key)

    @staticmethod
    def estimate_tokens(chars: int) -> int:
        # 保守估计：按 2 字符/token 算，宁可多喂一档，也不要漏预热
        return max(1, chars // 2)

    def _post(self, chars: int) -> Optional[int]:
        filler = "预热" * (chars // 2 + 1)
        payload = {
            "model": self.model,
            "max_tokens": 16,
            "messages": [{"role": "user", "content": "只回复 OK。" + filler[:chars]}],
            "thinking": {"type": "disabled"},
        }
        req = urllib.request.Request(
            self.endpoint,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Authorization": f"Bearer {self.key}", "Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                body = json.loads(resp.read().decode("utf-8", "replace"))
            self.requests += 1
            usage = (body or {}).get("usage") or {}
            self.fed_tokens = int(usage.get("prompt_tokens") or 0)
            self.last_status = 200
            return 200
        except urllib.error.HTTPError as exc:
            self.requests += 1
            self.last_status = exc.code
            return exc.code
        except Exception:
            self.last_status = -1
            return -1

    def run(self, prompt_chars: int) -> Tuple[bool, str]:
        """按几何阶梯预热到目标体积。返回 (是否继续, 摘要)。"""
        switch = (os.environ.get("HARNESS_WARMUP") or "auto").strip().lower()
        if switch == "off":
            return True, "预热关闭（HARNESS_WARMUP=off）"
        if not self.available():
            return True, f"lane {self.lane} 缺配置或凭据，跳过预热"

        # Codex 每次开场自带两万多 token 系统提示，必须计入目标体积，否则会低估一整个量级
        baseline = int(os.environ.get("HARNESS_CODEX_BASELINE_TOKENS") or "20000")
        need = baseline + self.estimate_tokens(prompt_chars)
        threshold = int(os.environ.get("HARNESS_WARMUP_THRESHOLD") or "8000")
        if switch == "auto" and need < threshold:
            return True, f"预计 {need} token，低于阈值 {threshold}，跳过预热"

        ttl = int(os.environ.get("HARNESS_WARMUP_TTL") or "600")
        mark = LANES_ROOT / self.lane / ".warmup"
        if switch == "auto" and mark.exists():
            age = time.time() - mark.stat().st_mtime
            if age < ttl:
                return True, f"窗口还热（{int(age)}s 前预热过，TTL {ttl}s），跳过"

        target_chars = max(400, need * 2)
        ladder = []
        chars = 200
        while chars < target_chars and len(ladder) < 12:
            ladder.append(chars)
            chars = int(chars * 2.2)
        ladder.append(target_chars)

        t0 = time.time()
        statuses = []
        for c in ladder:
            st = self._post(c)
            statuses.append(st)
            if st in (401, 403):
                return True, f"预热中止：凭据被拒（{st}）"
            time.sleep(0.35)
        if all(s == 200 for s in statuses):
            try:
                mark.write_text(str(int(time.time())), encoding="utf-8")
            except OSError:
                pass
        summary = (
            f"预热 {len(ladder)} 档 / {self.requests} 次，目标 {target_chars} 字符"
            f"（约 {target_chars // 2} token，含 Codex 基线 {baseline}），"
            f"末档 {self.last_status}，耗时 {int((time.time() - t0) * 1000)}ms"
            + ("" if all(s == 200 for s in statuses) else f"，含非 200 档：{statuses}")
        )
        return True, summary


class LaneGate:
    """按 lane 的令牌桶 + 并发闸门（S4）。

    lane = 凭据与并发槽，与 worktree 正交（见 PMO/契约与验收.md 第 6 节）。
    目的：让请求按配额节奏发出，而不是一次性打满后靠 429 退避兜底。
    """

    def __init__(self, rpm: int, burst: int, concurrency: int):
        self.rpm = max(1, rpm)
        self.burst = max(1, burst)
        self.concurrency = max(1, concurrency)
        self._lock = threading.Lock()
        self._tokens = {}
        self._last = {}
        self._sems = {}

    def _sem(self, lane: str) -> threading.Semaphore:
        with self._lock:
            if lane not in self._sems:
                self._sems[lane] = threading.Semaphore(self.concurrency)
            return self._sems[lane]

    def _take_token(self, lane: str) -> float:
        """返回需要等待的秒数（0 表示可立即发出）。"""
        now = time.monotonic()
        with self._lock:
            tokens = self._tokens.get(lane, float(self.burst))
            last = self._last.get(lane, now)
            tokens = min(self.burst, tokens + (now - last) * (self.rpm / 60.0))
            if tokens >= 1.0:
                self._tokens[lane] = tokens - 1.0
                self._last[lane] = now
                return 0.0
            self._tokens[lane] = tokens
            self._last[lane] = now
            return (1.0 - tokens) * 60.0 / self.rpm

    def acquire(self, lane: str) -> None:
        sem = self._sem(lane)
        sem.acquire()
        while True:
            wait = self._take_token(lane)
            if wait <= 0:
                return
            print(f"[gate] lane={lane} 令牌不足，等待 {wait:.1f}s（rpm={self.rpm}）")
            time.sleep(min(wait, 30.0))

    def release(self, lane: str) -> None:
        try:
            self._sem(lane).release()
        except ValueError:
            pass


def _lane_pool() -> list:
    raw = os.environ.get("HARNESS_CODEX_LANES") or os.environ.get("HARNESS_CODEX_LANE") or ""
    lanes = [x.strip() for x in raw.split(",") if x.strip()]
    return lanes or [None]


def run_parallel(paths: Paths, args, workers: int) -> int:
    """批量并行派工：每条任务一个子进程，失败即停（停止领取新任务，不强杀在跑的）。

    用子进程而不是线程：每个任务各自的工作目录、CODEX_HOME、快照与 worktree 互不干扰，
    也不会共享 sqlite 状态。
    """
    tasks_text = read_text(paths.tasks)
    pending = pending_task_ids(tasks_text)
    if args.task:
        pending = [t for t in pending if t == args.task]
    if not pending:
        print("[parallel] 没有待派任务（全部已勾选或无匹配）。")
        return 0

    # 父进程不替子进程指定执行器：留空则子进程按任务特征各自分流
    adapter_name = (args.adapter or "").strip()
    tasks_text_check = tasks_text
    unisolated = []
    for tid in pending:
        block = find_task_block(tasks_text_check, tid)
        if block and not wants_isolation(block):
            unisolated.append(tid)
    if workers > 1 and unisolated:
        print(f"[parallel] 警告：{len(unisolated)} 条任务未声明「隔离：on」（{', '.join(unisolated[:5])}），"
              "并行会共用同一工作树互相覆盖，已自动降为串行。")
        workers = 1

    gate = LaneGate(
        rpm=int(os.environ.get("HARNESS_LANE_RPM") or "12"),
        burst=int(os.environ.get("HARNESS_LANE_BURST") or "2"),
        concurrency=int(os.environ.get("HARNESS_LANE_CONCURRENCY") or str(max(1, workers))),
    )
    lanes = _lane_pool()
    print(f"[parallel] 待派 {len(pending)} 条，并行度 {workers}，lane 池 {lanes}，"
          f"rpm={gate.rpm}，每 lane 并发槽={gate.concurrency}")

    results = []
    stop = threading.Event()
    lock = threading.Lock()

    def run_one(tid: str, lane: Optional[str]) -> None:
        if stop.is_set():
            with lock:
                results.append({"task": tid, "lane": lane, "status": "skipped", "rc": None})
            print(f"[parallel] {tid} 跳过（前序任务失败，停止领取新任务）")
            return
        lane_key = lane or "default"
        gate.acquire(lane_key)
        if stop.is_set():
            gate.release(lane_key)
            with lock:
                results.append({"task": tid, "lane": lane, "status": "skipped", "rc": None})
            print(f"[parallel] {tid} 跳过（拿到令牌前已有任务失败）")
            return
        cmd = [sys.executable, str(Path(__file__).resolve()), "--task", tid,
               "--project", str(paths.root)]
        if adapter_name:
            cmd += ["--adapter", adapter_name]
        if args.api:
            cmd += ["--api", args.api]
        if lane:
            cmd += ["--lane", lane]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True,
                                  encoding="utf-8", errors="replace")
            rc = proc.returncode
            tail = ((proc.stdout or "").strip().splitlines() or [""])[-1][:200]
        except Exception as exc:  # 子进程本身起不来
            rc, tail = 1, f"子进程异常：{exc}"
        finally:
            gate.release(lane_key)
        with lock:
            results.append({"task": tid, "lane": lane, "status": "pass" if rc == 0 else "fail", "rc": rc, "tail": tail})
        print(f"[parallel] {tid} lane={lane_key} {'通过' if rc == 0 else '失败(' + str(rc) + ')'} :: {tail}")
        if rc != 0:
            stop.set()

    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        futures = []
        for i, tid in enumerate(pending):
            lane = lanes[i % len(lanes)]
            futures.append(pool.submit(run_one, tid, lane))
        for f in futures:
            f.result()

    runs_dir = HARNESS_ROOT / "runs" / paths.root.name
    runs_dir.mkdir(parents=True, exist_ok=True)
    batch_path = runs_dir / f"batch_{stamp()}.json"
    batch_path.write_text(json.dumps({
        "batch": stamp(),
        "adapter": adapter_name or "auto",
        "workers": workers,
        "lanes": lanes,
        "results": results,
        "finished_at": now_str(),
    }, ensure_ascii=False, indent=2), encoding="utf-8")

    ok = sum(1 for r in results if r["status"] == "pass")
    print(f"[parallel] 完成：通过 {ok} / {len(results)}，批次记录 {batch_path}")
    return 0 if ok == len(results) and results else 1


def pending_task_ids(tasks_text: str) -> list:
    out = []
    for m in re.finditer(TASK_LINE_RE.pattern, tasks_text, re.M):
        if m.group(1) == " ":
            out.append(m.group(2))
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="跨项目全局 Harness 调度器（Stage 1）")
    ap.add_argument("--task", required=False, help="任务 ID，如 T01")
    ap.add_argument("--adapter", default=None, choices=["mock", "api", "cli", "codex", "dsh"], help="执行器后端（缺省读 .env 的 WORKER_BACKEND，否则 mock）。任务字段「执行器：dsh」优先于 --api，覆盖需显式 --adapter")
    ap.add_argument("--lane", default=None, help="codex 执行器的 lane（凭据/并发槽名，映射到 $CODEX_HOME/<lane>.config.toml）")
    ap.add_argument("--parallel", type=int, default=0, metavar="N", help="批量并行派工：同时跑 N 条待派任务（失败即停，不再领取新任务）")
    ap.add_argument("--api", default=None, help="执行本任务的 API 名称/别名（覆盖任务字段「执行器」与默认 API）")
    ap.add_argument("--plan", action="store_true", help="只打印派工计划（执行者/评审者/兜底链/隔离/验收），不执行任务")
    ap.add_argument("--list-apis", action="store_true", help="列出 config/apis.json 中注册的所有 API 后退出")
    ap.add_argument("--project", default=".", help="目标项目根目录（默认当前目录）")
    ap.add_argument("--rollback", metavar="TASK_ID", help="回滚指定任务的最新快照")
    args = ap.parse_args()

    paths = Paths(Path(args.project))
    load_env(HARNESS_ROOT / ".env", paths.root / ".env")
    if args.lane:
        os.environ["HARNESS_CODEX_LANE"] = args.lane

    if args.list_apis:
        try:
            print(ApiRegistry.load().describe())
        except HarnessError as exc:
            print(f"[错误] {exc}")
            return 1
        return 0
    if args.plan:
        if not paths.tasks.exists():
            print(f"[错误] 缺失状态文件：{paths.tasks}")
            return 1
        plan_adapter = (args.adapter or "").strip()
        plan_route = (os.environ.get("HARNESS_ROUTE") or "auto").strip().lower()
        if not plan_adapter and args.task and paths.tasks.exists():
            try:
                plan_task_block = find_task_block(read_text(paths.tasks), args.task)
                if (parse_task_field(plan_task_block, "执行器") or "").strip() == "dsh":
                    plan_adapter = "dsh"
            except HarnessError:
                plan_adapter = None
        if not plan_adapter and plan_route != "off":
            if args.task and paths.tasks.exists():
                try:
                    plan_adapter, _ = route_adapter(find_task_block(read_text(paths.tasks), args.task))
                except HarnessError:
                    plan_adapter = None
        if not plan_adapter:
            plan_adapter = (os.environ.get("WORKER_BACKEND") or "mock").strip()
        if plan_adapter not in ADAPTERS:
            print(f"[错误] 未知适配器：{plan_adapter}（可选 {'/'.join(sorted(ADAPTER_REGISTRY))}）")
            return 1
        return print_plan(paths, args.task, plan_adapter, args.api)
    for f in (paths.spec, paths.tasks, paths.progress):
        if not f.exists():
            print(f"[错误] 缺失状态文件：{f}")
            return 1

    if args.rollback:
        rollback(paths, args.rollback)
        return 0

    if args.parallel and args.parallel > 0:
        return run_parallel(paths, args, args.parallel)

    task_id = args.task
    if not task_id:
        print("[错误] --task 是必填参数（--rollback 时除外）。")
        return 1

    spec_text = read_text(paths.spec)
    tasks_text = read_text(paths.tasks)
    task_block = find_task_block(tasks_text, task_id)

    files_str = parse_task_field(task_block, "目标文件")
    verify_cmd = parse_task_field(task_block, "验收")
    mode = resolve_mode(task_block, args.api)
    review_target = review_api_of(task_block)
    review_info = None

    snapshot_files(paths, task_id, files_str)

    iso = prepare_isolation(paths, task_id) if wants_isolation(task_block) else None
    run_paths = iso.paths if iso is not None else paths

    env_backend = (os.environ.get("WORKER_BACKEND") or "").strip()
    route_switch = (os.environ.get("HARNESS_ROUTE") or "auto").strip().lower()
    if args.adapter:
        adapter_name, routed_by = args.adapter, "cli"
    elif (parse_task_field(task_block, "执行器") or "").strip() == "dsh":
        adapter_name, routed_by = "dsh", "task-field"
    elif route_switch != "off":
        auto_name, routed_by = route_adapter(task_block)
        adapter_name = (auto_name or "").strip() or (env_backend or "mock")
        routed_by = routed_by if auto_name else "env"
    else:
        adapter_name, routed_by = (env_backend or "mock"), "env"
    print(f"[route] 执行器={adapter_name}（来源：{routed_by}）")
    if adapter_name not in ADAPTERS:
        print(f"[错误] 未知适配器：{adapter_name}（可选 {'/'.join(sorted(ADAPTER_REGISTRY))}）")
        return 1
    adapter_cls = ADAPTERS[adapter_name]
    adapter = adapter_cls(args.api)

    runs_dir = HARNESS_ROOT / "runs" / paths.root.name
    running_path = runs_dir / f"{task_id}_{stamp()}_running.json"
    running_tmp_path = running_path.with_name(running_path.name + ".tmp")
    try:
        runs_dir.mkdir(parents=True, exist_ok=True)
        running_record = {
            "task": task_id,
            "adapter": adapter.name,
            "mode": mode,
            "project": str(paths.root),
            "status": "running",
            "started_at": now_str(),
            "verify_cmd": verify_cmd,
            "api": None,
            "executor": adapter.name,
            "reviewer": None,
            "review": None,
            "isolation": None,
            "usage": None,
            "lane": None,
            "attempts": 0,
            "duration_ms": 0,
            "verify_rc": None,
            "events_path": None,
            "artifacts": None,
            "error_kind": None,
            "backoff_count": 0,
            "warmup_requests": 0,
            "warmup_tokens": 0,
            "routed_by": routed_by,
            "finished_at": None,
        }
        running_tmp_path.write_text(
            json.dumps(running_record, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        os.replace(running_tmp_path, running_path)
        last_output = ""
        ok = False
        t_start = time.time()
        attempts_used = 0
        verify_rc_last = None
        feedback = ""
        for attempt in range(1, MAX_RETRY + 1):
            attempts_used = attempt
            print(f"[run] 适配器：{adapter.name} | 模式：{mode} | 第 {attempt}/{MAX_RETRY} 次尝试")
            try:
                adapter_ok, summary = adapter.run(task_id, task_block, spec_text, run_paths, feedback)
            except HarnessError as exc:
                print(f"[错误] {exc}")
                return 1
            print(f"[执行器返回] {summary}")
            last_output = summary

            if not adapter_ok:
                feedback = f"上一次执行失败：{summary}"
                print(f"[run] 第 {attempt} 次执行器返回失败")
                continue

            if not verify_cmd:
                feedback = "任务未声明验收命令，无法通过门禁；请检查 TASKS.md。"
                print("[verify] 任务未声明验收命令，按失败处理（门禁要求每条任务必须有验收）")
                continue

            rc, out = run_verify(verify_cmd, run_paths.root)
            verify_rc_last = rc
            last_output += "\n[校验输出]\n" + out
            if rc != 0:
                deadline_fb = out.strip()
                feedback = (
                    f"验收命令 `{verify_cmd}` 退出码 {rc}，输出如下；请针对报错修复，直到验收通过：\n{deadline_fb}"
                )
                print(f"[verify] 第 {attempt} 次校验未通过，退出码 {rc}（失败输出将回灌给下一次尝试）")
                continue

            if review_target:
                print(f"[review] 验收通过，交给评审AI「{review_target}」复审（执行者与评审者相互独立）")
                r_ok, r_verdict, r_usage, r_api = run_review(review_target, task_id, task_block, spec_text, run_paths, out)
                review_info = {"api": r_api or review_target, "verdict": r_verdict, "usage": r_usage}
                last_output += f"\n[评审 {review_info['api']}] {r_verdict}"
                print(f"[review] 评审裁决（{review_info['api']}）：{r_verdict}")
                if r_ok:
                    ok = True
                    break
                feedback = f"评审AI「{review_info['api']}」未通过：{r_verdict}。请按评审意见修复交付物后重新交付。"
                print("[review] 评审未通过，原因将回灌给执行AI 重跑")
                continue

            ok = True
            break

        iso_info = None
        fail_note = ""
        if iso is not None:
            iso_info = finalize_isolation(iso, task_block, task_id, ok)
            if ok and not iso_info.get("merged"):
                ok = False
                fail_note = f"隔离区验收通过但自动合并失败（{iso_info.get('note', '原因见日志')}），分支 {iso_info['branch']} 已保留"
                print("[isolate] 未能合并回主分支，任务按未完成处理（不勾选 [x]）")

        if ok:
            tick_task(paths, task_id)
            append_progress(paths, task_id, True, files_str or "", last_output, "调度器自动勾选 [x]")
            status = "pass"
        else:
            append_progress(paths, task_id, False, files_str or "", last_output, fail_note or f"连续 {MAX_RETRY} 次未通过（验收/评审），等待思考AI 处理")
            status = "fail"

        record_path = runs_dir / f"{task_id}_{stamp()}.json"
        record_path.write_text(
            json.dumps(
                {
                    "task": task_id,
                    "adapter": adapter.name,
                    "mode": mode,
                    "api": getattr(adapter, "last_api", None),
                    "executor": getattr(adapter, "last_api", None) or adapter.name,
                    "reviewer": (review_info or {}).get("api"),
                    "review": review_info,
                    "isolation": iso_info,
                    "project": str(paths.root),
                    "status": status,
                    "usage": getattr(adapter, "last_usage", None),
                    "lane": getattr(adapter, "last_lane", None),
                    "attempts": attempts_used,
                    "duration_ms": int((time.time() - t_start) * 1000),
                    "verify_cmd": verify_cmd,
                    "verify_rc": verify_rc_last,
                    "events_path": getattr(adapter, "last_events_path", None),
                    "artifacts": collect_artifacts(run_paths, files_str),
                    "error_kind": getattr(adapter, "last_error_kind", None),
                    "backoff_count": getattr(adapter, "last_backoff_count", 0),
                    "warmup_requests": getattr(adapter, "last_warmup_requests", 0),
                    "warmup_tokens": getattr(adapter, "last_warmup_tokens", 0),
                    "routed_by": routed_by,
                    "finished_at": now_str(),
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )

        print(f"[完成] 任务 {task_id} {'通过' if ok else '失败'}，记录已写入 {record_path}")
        return 0 if ok else 1
    finally:
        try:
            running_path.unlink()
        except FileNotFoundError:
            pass
        try:
            running_tmp_path.unlink()
        except FileNotFoundError:
            pass


if __name__ == "__main__":
    sys.exit(main())