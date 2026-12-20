#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
P1-4 思考AI 双轨：用 API 模型按 Harness 任务块格式起草 TASKS 草稿（不直接改 TASKS.md）。

用法:
    python draft_tasks.py --req <需求文件> [--project <项目根>] [--api doubao-turbo]
    python draft_tasks.py --text "需求描述" [--project <项目根>]
    python draft_tasks.py --check <草稿文件>    # 只校验格式，不调 API

产物默认写到 <项目>/docs/harness/TASKS.draft.md（带 HTML 注释头标注来源），
由思考AI/人工确认后再手工并入 TASKS.md —— 本脚本绝不直接改 TASKS.md。
"""

from __future__ import annotations

import argparse
import datetime as dt
import sys
from pathlib import Path
from typing import Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_worker as rw

DEFAULT_API = "doubao-turbo"

FORMAT_SPEC = """【任务块格式规范（必须严格遵守）】
- 每条任务以 `- [ ] Txx - 一句话标题` 开头（Txx 从 T01 开始递增，同一文件内 ID 唯一；不要用 [x]）
- 任务行下每行一个字段 `字段：值`（缩进两格）：
  - `交付物：`（API 文本执行器落盘路径，相对项目根，如 deliverable/xxx.md）或 `目标文件：`（CLI 执行器允许改动的文件，多个用、分隔）
  - `步骤：`（具体，一条任务内可完成）
  - `验收：`（必填！一条按退出码判断的命令，必须能在 Windows cmd 下运行，如 findstr /C:"标记" 路径）
  - 可选字段：`执行器：<API名>`、`评审：<API名>`、`隔离：on`、`正例：`、`反例：`、`技能：<名>`
- 原子任务：一条任务只做一件事；任务与任务之间空一行"""


def build_prompt(req_text: str, spec_text: str) -> list:
    system = (
        "你是思考AI（brain）的任务起草助手。根据需求与 SPEC 起草 Harness TASKS.md 的任务清单草稿。"
        "只输出 Markdown 正文，不要任何解释或客套话，不使用代码块包裹整体。"
    )
    spec_shards = rw.shard(spec_text, rw.LIMIT_SPEC, "SPEC（起草上下文）")
    user = f"【需求】\n{req_text.strip()}\n\n【项目 SPEC（节选）】\n{spec_shards[0] if spec_shards else '（无）'}\n\n{FORMAT_SPEC}\n\n" \
           "【额外要求】\n- 所有任务必须有 `验收：` 字段\n- 信息不足时保持最小可行，不要编造出处与数据\n\n直接输出任务清单草稿："
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    for s in spec_shards[1:]:
        messages.append({"role": "user", "content": s})
    return messages


def call_api(messages: list, api_name: str) -> Tuple[str, str, Optional[dict]]:
    """按注册表链调用（默认思考开）。返回 (正文, 实际API名, usage)。"""
    reg = rw.ApiRegistry.load()
    chain = reg.resolve_chain(api_name)
    adapter = rw.HttpApiAdapter()
    errors = []
    for entry in chain:
        try:
            key = entry.resolve_key()
        except rw.HarnessError as exc:
            errors.append(f"[{entry.name}] {exc}")
            continue
        payload = {"model": entry.model, "messages": messages}
        if entry.thinking in ("disabled", "enabled", "auto"):
            payload["thinking"] = {"type": entry.thinking}
        if entry.max_tokens is not None:
            payload["max_tokens"] = entry.max_tokens
        ok, data = adapter._post(entry, key, payload)
        if not ok:
            errors.append(f"[{entry.name}] {data}")
            continue
        msg = ((data.get("choices") or [{}])[0].get("message")) or {}
        content = str(msg.get("content") or "").strip()
        if not content:
            errors.append(f"[{entry.name}] 返回空内容")
            continue
        return content, entry.name, data.get("usage")
    raise SystemExit("起草失败（API 兜底链全部失败）：\n" + "\n".join(errors))


def check_draft(text: str) -> Tuple[bool, list]:
    """按 Harness 解析规则校验草稿：任务行可解析、有验收、有产物/目标声明。"""
    report = []
    ok = True
    tasks = rw.pending_task_blocks(text)
    if not tasks:
        return False, ["✗ 没有解析到任何未完成任务行（需形如 `- [ ] T01 - 标题`）"]
    if re_marked_done(text):
        report.append("⚠ 草稿中出现 [x] 任务行：草稿应为全部 [ ]")
        ok = False
    for tid, block in tasks:
        verify = rw.parse_task_field(block, "验收")
        has_out = rw.parse_task_field(block, "交付物") or rw.parse_task_field(block, "目标文件")
        line = f"- {tid}："
        if verify:
            line += f"验收=✓"
        else:
            line += "验收=✗（缺失，门禁会判失败）"
            ok = False
        line += f"  产物声明={'✓' if has_out else '✗（建议补 交付物/目标文件）'}"
        for f in ("执行器", "评审", "隔离"):
            v = rw.parse_task_field(block, f)
            if v:
                line += f"  {f}={v}"
        report.append(line)
    return ok, report


def re_marked_done(text: str) -> bool:
    return any(rw.TASK_LINE_RE.match(ln) and rw.TASK_LINE_RE.match(ln).group(1) == "x" for ln in text.splitlines())


def main() -> int:
    ap = argparse.ArgumentParser(description="P1-4：API 起草 Harness TASKS 任务清单草稿（不改 TASKS.md）")
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--req", metavar="需求文件", help="需求文本文件（utf-8）")
    src.add_argument("--text", metavar="需求描述", help="直接内联需求文本")
    src.add_argument("--check", metavar="草稿文件", help="只校验已有草稿格式，不调 API")
    ap.add_argument("--project", default=".", help="项目根目录（读取 SPEC；草稿默认落 docs/harness/）")
    ap.add_argument("--api", default=DEFAULT_API, help=f"起草用 API（默认 {DEFAULT_API}）")
    ap.add_argument("--out", default=None, help="草稿输出路径（默认 <项目>/docs/harness/TASKS.draft.md）")
    args = ap.parse_args()

    rw.load_env(rw.HARNESS_ROOT / ".env")

    if args.check:
        p = Path(args.check)
        if not p.exists():
            print(f"[错误] 草稿文件不存在：{p}")
            return 1
        ok, report = check_draft(p.read_text(encoding="utf-8"))
        print(f"[check] {p}")
        print("\n".join(report))
        print(f"[check] 结果：{'通过' if ok else '未通过'}")
        return 0 if ok else 2

    req_text = Path(args.req).read_text(encoding="utf-8") if args.req else args.text
    if not (req_text or "").strip():
        print("[错误] 需求为空。")
        return 1

    project = Path(args.project).resolve()
    spec_path = project / "docs" / "harness" / "SPEC.md"
    spec_text = spec_path.read_text(encoding="utf-8") if spec_path.exists() else ""

    messages = build_prompt(req_text, spec_text)
    print(f"[draft] 调用「{args.api}」起草任务清单（思考按该 API 配置）…")
    content, api_used, usage = call_api(messages, args.api)
    content = rw.HttpApiAdapter._strip_fence(content)

    header = (
        f"<!-- 由 draft_tasks.py 生成于 {dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}；"
        f"起草API={api_used}；需求来源={'文件 ' + args.req if args.req else '内联文本'}。确认后手工并入 TASKS.md，本文件不生效。 -->\n\n"
    )
    draft = header + content.strip() + "\n"

    out = Path(args.out) if args.out else project / "docs" / "harness" / "TASKS.draft.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(draft, encoding="utf-8")
    print(f"[draft] 草稿已写入 {out}")
    print(f"[draft] usage={usage}")

    ok, report = check_draft(draft)
    print("[draft] 格式自检：")
    print("\n".join(report))
    if not ok:
        print("[draft] 自检未通过：请修改草稿或重跑；草稿仍保留供参考。")
        return 2
    print("[draft] 自检通过。请审阅后把任务块并入 TASKS.md（本脚本不会动 TASKS.md）。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
