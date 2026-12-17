#!/usr/bin/env python3
r"""Mr.PM —— 项目长期管理器（MVP：复制 + 改名 + 引用失效扫描）。

本文件只做三件事：解析命令行、驱动引擎、把引擎的结果渲染成给人看的文本。
所有文件操作都在引擎进程里完成（见 engine.py 顶部的协议说明）。

用法
----
  python mrpm.py ping
  python mrpm.py selftest
  python mrpm.py copy   --src "D:\path\to\old" --dst "D:\path\to\new"
  python mrpm.py scan   --old "D:\path\to\old" --new "D:\path\to\new" --root "<扫描根目录>"
  python mrpm.py move   --src "D:\path\to\old" --dst "D:\path\to\renamed" --old "D:\path\to\older"
  python mrpm.py experiment --src "D:\path\to\old" --dst "D:\path\to\new"

  experiment = copy + scan + 出报告，一条命令跑完这个实验。
  move       = 改名/移动一个项目 + 校验内容一字未变 + 扫新位置的失效路径。
  serve      = 起本地服务，用浏览器界面看项目库和报告（原型阶段只读）。
  trash      = 清理 reports 下的备份目录，每类只留最近几份（默认各留 1 份）。
  scan 的 --old 可以给多次：改名后经常不止一个旧地址同时失效。
  reports/ 只保留最新一份（研发阶段），想多留几份：set MRPM_KEEP_REPORTS=5

换引擎（为将来 C/C++ 重写留的口子）
-----------------------------------
  set MRPM_ENGINE_EXE=D:\\path\\to\\mrpm-engine.exe
  新程序只要在 stdin/stdout 上说同一套 NDJSON 协议，本文件无需任何修改。
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ENGINE_PY = os.path.join(HERE, "engine.py")
REPORT_DIR = os.path.join(HERE, "reports")

# 报告只留最新：研发阶段不想翻一堆历史。发布锁版本后再改这个策略。
# 想临时多留几份：set MRPM_KEEP_REPORTS=5
REPORT_PREFIXES = ("scan-", "experiment-", "copy-", "move-", "merge-", "delete-")
REPORT_KEEP = 1

BAR = "=" * 74
THIN = "-" * 74


# ---------------------------------------------------------------------------
# 引擎桥
# ---------------------------------------------------------------------------
def engine_cmd() -> list[str]:
    exe = os.environ.get("MRPM_ENGINE_EXE")
    if exe:
        return [exe]
    return [sys.executable, "-u", ENGINE_PY]


def call_engine(requests: list[dict], quiet_progress: bool = False) -> dict:
    """跑一次引擎进程，返回 {"events": {...op -> result}, "ok": bool, "errors": [...]}。"""
    cmd = engine_cmd()
    proc = subprocess.Popen(
        cmd,
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=None,
        text=True, encoding="utf-8", errors="replace", bufsize=1,
    )
    payload = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in requests)
    out, _ = proc.communicate(payload, timeout=1800)

    collected: dict[str, object] = {}
    errors: list[str] = []
    ok = True
    showing_progress = False

    def clear_progress() -> None:
        nonlocal showing_progress
        if showing_progress and not quiet_progress:
            sys.stdout.write("\r" + " " * 64 + "\r")
            sys.stdout.flush()
        showing_progress = False

    for line in out.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        kind = ev.get("event")
        if kind == "log":
            clear_progress()
            mark = {"info": "·", "warn": "!", "error": "×"}.get(ev.get("level", "info"), "·")
            print(f"  {mark} {ev.get('msg', '')}")
        elif kind == "progress":
            if not quiet_progress:
                total = ev.get("total") or 0
                done = ev.get("done") or 0
                frac = f" {done}/{total}" if total else f" {done}"
                sys.stdout.write(f"\r    {ev.get('label', '')}{frac}      ")
                sys.stdout.flush()
                showing_progress = True
        elif kind == "error":
            clear_progress()
            errors.append(f"{ev.get('code')}: {ev.get('msg')}")
            print(f"  × 引擎报错 [{ev.get('code')}] {ev.get('msg')}")
        elif kind == "done":
            clear_progress()
            ok = bool(ev.get("ok"))
        else:
            clear_progress()
            collected[kind] = ev.get("result")
    clear_progress()
    return {"events": collected, "ok": ok, "errors": errors}


# ---------------------------------------------------------------------------
# 渲染小工具
# ---------------------------------------------------------------------------
def human(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.1f} {unit}" if unit != "B" else f"{n} B"
        n /= 1024.0
    return f"{n:.1f} GB"


SEV_CN = {"high": "高", "medium": "中", "low": "低"}

# 标签的显示名：一条命中要能一眼看出「坏的是哪层东西 / 什么跑不动 / 谁来修」
SCOPE_CN = {"project-file": "项目内文件", "python-env": "Python 环境"}
BREAKS_CN = {
    "python-runtime": "Python 起不来",
    "tool-runtime": "pip 等工具不可用",
    "task-runtime": "具体任务跑不通",
    "none": "无运行影响",
}
OWNER_CN = {
    "path-fix": "路径修复·本清单",
    "env-config": "环境配置·另一功能",
}



def render_copy(res: dict) -> None:
    print()
    print(BAR)
    print(" 复  制")
    print(BAR)
    print(f"  源    {res['src']}")
    print(f"  目标  {res['dst']}")
    print(THIN)
    print(f"  已复制   {res['files']} 个文件 / {human(res['bytes'])} / {res['elapsed_s']}s")
    if res["errors"]:
        print(f"  错误     {len(res['errors'])} 处")
        for e in res["errors"][:10]:
            print(f"    - {e}")

    print(THIN)
    b, a = res["src_before"], res["src_after"]
    print("  原件完整性（复制前 / 复制后各取一次内容指纹）")
    print(f"    复制前  {b['files']} 文件 / {human(b['bytes'])} / sha256 {b['digest'][:24]}…")
    print(f"    复制后  {a['files']} 文件 / {human(a['bytes'])} / sha256 {a['digest'][:24]}…")
    print(f"    原件未改动：{'通过' if res['src_unchanged'] else '失败 —— 源目录被修改了！'}")
    print(f"    副本与原件的指纹一致：{'通过' if res['dst_verified'] else '失败'}")
    for m in res.get("mismatches", []):
        print(f"      ! {m}")


def render_move(res: dict) -> None:
    print()
    print(BAR)
    print(" 改  名 / 移  动")
    print(BAR)
    print(f"  原名  {res['src']}")
    print(f"  新名  {res['dst']}")
    print(THIN)
    if not res.get("ok", True):
        print(f"  移动失败，一个文件都没动：")
        for e in res.get("errors", []):
            print(f"    - {e}")
        return
    how = "同卷 rename（瞬间完成）" if res.get("same_volume") else "跨卷 拷贝 + 删源"
    print(f"  完成  {res['files']} 个文件 / {human(res['bytes'])} / {res['elapsed_s']}s　方式 {how}")
    if res.get("created_parent"):
        print("  附带  新位置的上级目录原本不存在，已创建")
    b, a = res["src_before"], res["src_after"]
    print(THIN)
    print("  内容完整性（移动前 / 移动后各取一次内容指纹）")
    print(f"    移动前  {b['files']} 文件 / {human(b['bytes'])} / sha256 {b['digest'][:24]}…")
    print(f"    移动后  {a['files']} 文件 / {human(a['bytes'])} / sha256 {a['digest'][:24]}…")
    print(f"    内容一字未变：{'通过' if res['verified'] else '失败 —— 内容对不上！'}")
    print(f"    原位置已清空：{'通过' if res['src_removed'] else '失败 —— 原目录还在！'}")
    for m in res.get("mismatches", []):
        print(f"      ! {m}")


def loc(f: dict) -> str:
    return f"{f['rel_path']}:{f['line']}" if f["line"] else f["rel_path"]


def tag_line(f: dict) -> str:
    return (f"[{OWNER_CN.get(f['owner'], f['owner'])}]"
            f"[{SCOPE_CN.get(f['scope'], f['scope'])}]"
            f"[后果:{BREAKS_CN.get(f['breaks'], f['breaks'])}]")


def render_one(f: dict) -> None:
    print()
    print(f"  {f['id']}  [{SEV_CN.get(f['severity'], f['severity'])}]  {tag_line(f)}  {loc(f)}")
    print(f"     旧  {f['old_text']}")
    print(f"     新  {f['new_text']}")
    if f["line_text"]:
        print(f"     原文  {f['line_text']}")
    if f["note"]:
        print(f"     说明  {f['note']}")
    if f.get("breaks_note"):
        print(f"     后果  {f['breaks_note']}")
    print(f"     类型  {f['category']}　"
          f"处理  {'可自动替换' if f['auto_fixable'] else '需人工（不建议机械替换）'}"
          f"　写法 {f['variant']}　编码 {f['encoding']}")


def render_scan(res: dict) -> None:
    s = res["summary"]
    print()
    print(BAR)
    print(" 引用失效扫描")
    print(BAR)
    print(f"  扫描根  {res['root']}")
    old_roots = res.get("old_roots") or [res["old_root"]]
    if len(old_roots) == 1:
        print(f"  旧地址  {old_roots[0]}")
    else:
        print("  旧地址  " + f"（{len(old_roots)} 个，都指向这里）")
        for r in old_roots:
            print(f"          {r}")
    print(f"  新地址  {res['new_root']}")
    print(THIN)
    print(f"  扫描 {res['files_scanned']} 个文件 / {human(res['bytes_scanned'])}"
          f" / {res['elapsed_s']}s（跳过 {res['files_skipped']} 个不可读）")
    print("  排除目录: " + (", ".join(res["excluded_dirs"]) or "（无）"))
    if res.get("venv_pruned"):
        print("  另有剪枝: .venv/Lib、.venv/include（解释器本体与 site-packages，非项目代码）")
    print(THIN)

    if s["total"] == 0:
        print("  没有发现任何指向旧地址的引用。")
        return

    sev_order = ["high", "medium", "low"]
    sev_line = "  ".join(f"[{SEV_CN.get(k, k)}] {v} 处"
                         for k, v in sorted(s["by_severity"].items(),
                                            key=lambda kv: sev_order.index(kv[0])
                                            if kv[0] in sev_order else 9))
    print(f"  合计 {s['total']} 处命中，涉及 {s['files_with_hits']} 个文件")
    print(f"  列出 {s['shown']} 处　{sev_line}　"
          f"可自动修 {s['auto_fixable']} ／ 需人工 {s['manual']}")
    print("  全部命中按类型: " + "  ".join(f"{k}={v}" for k, v in
                                     sorted(s["by_category"].items(), key=lambda kv: -kv[1])))
    if res.get("only") in ("project", "env"):
        print(f"  本次只看: {SCOPE_CN['project-file'] if res['only'] == 'project' else SCOPE_CN['python-env']}"
              f"（合计仍是全部命中数）")
    print(THIN)
    print("  分层: " + ("  ".join(f"{SCOPE_CN.get(k, k)} {v} 处"
                                 for k, v in s["by_scope"].items()) or "（无）"))
    print("  后果: " + ("  ".join(f"{BREAKS_CN.get(k, k)} {v} 处"
                                 for k, v in s["by_breaks"].items()) or "（无）"))
    print(f"  归属: 本清单（路径修复）{s['path_fix_items']} 处　"
          f"环境配置功能（仅登记）{s['env_config_items']} 处")
    print(THIN)

    if not res["findings"]:
        print("  代码/配置里没有命中。文档命中见下方折叠说明或报告。")
        return

    project = [f for f in res["findings"] if f["owner"] == "path-fix"]
    env = [f for f in res["findings"] if f["owner"] == "env-config"]

    if project:
        print()
        print("  A. 项目内文件失效 —— 本清单负责")
        for f in project:
            render_one(f)

    if env:
        print()
        print(THIN)
        print("  B. Python 环境失效 —— 归属「语言环境配置」功能，本清单只登记、不在这里修")
        print("     （venv 不可搬移，正解是删掉重建；由环境配置功能统一处理）")
        for f in env:
            render_one(f)

    if res.get("docs_folded"):
        print()
        print(THIN)
        print(f"  另有 {len(res['docs_folded'])} 处命中在文档里（不影响运行，已折叠）：")
        agg: dict[str, int] = {}
        for f in res["docs_folded"]:
            agg[f["rel_path"]] = agg.get(f["rel_path"], 0) + 1
        for path, n in sorted(agg.items(), key=lambda kv: -kv[1]):
            print(f"    {n:3d} 处  {path}")
        print("  要逐条列出：加 --with-docs")


# ---------------------------------------------------------------------------
# 报告（给 AI 修的 markdown + 机器读的 json）
# ---------------------------------------------------------------------------
def keep_count() -> int:
    try:
        return max(1, int(os.environ.get("MRPM_KEEP_REPORTS", REPORT_KEEP)))
    except ValueError:
        return REPORT_KEEP


def report_stamp(stem: str) -> str:
    """从文件名里取出 `YYYYMMDD-HHMMSS`，用它排序而不是文件 mtime。

    mtime 会被复制/解压改掉，文件名里的时间戳才是这份报告真正的生成时刻。
    """
    parts = stem.split("-", 2)
    if len(parts) < 3:
        return stem
    return (parts[1] + parts[2]).replace("_", "")


def prune_reports(keep: list[str]) -> list[str]:
    """只保留本次刚写出的报告，其余同名族的旧报告删掉（新→旧按时间，留 keep 份）。"""
    if not os.path.isdir(REPORT_DIR):
        return []
    keep_set = {os.path.normcase(os.path.abspath(p)) for p in keep}
    prunable: list[str] = []
    for name in os.listdir(REPORT_DIR):
        path = os.path.join(REPORT_DIR, name)
        if not os.path.isfile(path) or not name.startswith(REPORT_PREFIXES):
            continue
        if os.path.normcase(os.path.abspath(path)) in keep_set:
            continue
        prunable.append(path)

    # 同一次运行写出的 md/json/-copy.json 属同一份报告，按「标签+时间戳」分组后整体保留/删除
    groups: dict[str, list[str]] = {}
    for path in prunable:
        stem = os.path.splitext(os.path.basename(path))[0]
        for suffix in ("-copy", "-move"):
            if stem.endswith(suffix):
                stem = stem[: -len(suffix)]
                break
        groups.setdefault(stem, []).append(path)

    budget = keep_count() - 1          # 本次已占掉 1 份
    ordered = sorted(groups.items(), key=lambda kv: report_stamp(kv[0]), reverse=True)
    removed: list[str] = []
    for _, paths in ordered[budget:]:
        for path in paths:
            try:
                os.remove(path)
                removed.append(os.path.basename(path))
            except OSError as exc:
                print(f"  ! 旧报告删不掉 {os.path.basename(path)}: {exc}")
    return removed


def append_history(tag: str, payload: dict, written: list[str]) -> None:
    """往 reports/history.log 追加一行流水。

    报告只留一份，但「哪次搬了谁、验没验过」这种事必须留得住 ——
    这个文件不匹配 REPORT_PREFIXES，永远不会被清理。
    """
    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    report = ", ".join(os.path.basename(p) for p in written) or "-"
    move = payload.get("move")
    scan = payload.get("scan")
    copy = payload.get("copy")
    merge = payload.get("merge")
    if move:
        line = (f"{stamp}\tmove\t{move['src']} -> {move['dst']}\t"
                f"files={move['files']}\tbytes={move['bytes']}\t"
                f"verified={move['verified']}\tsrc_removed={move['src_removed']}\t"
                f"report={report}")
    elif copy:
        line = (f"{stamp}\tcopy\t{copy['src']} -> {copy['dst']}\t"
                f"files={copy['files']}\tsrc_unchanged={copy['src_unchanged']}\t"
                f"dst_verified={copy['dst_verified']}\treport={report}")
    elif merge:
        line = (f"{stamp}\tmerge\tmode={merge['mode']}\tdst={merge['dst']}\t"
                f"moved={merge.get('moved', 0)}\tverified={merge.get('verified')}\t"
                f"conflicts={len(merge.get('conflicts') or [])}\treport={report}")
    elif scan:
        s = scan["summary"]
        roots = " | ".join(scan.get("old_roots") or [scan["old_root"]])
        line = (f"{stamp}\tscan\told={roots}\tnew={scan['new_root']}\t"
                f"hits={s['total']}\tpath_fix={s['path_fix_items']}\t"
                f"env={s['env_config_items']}\treport={report}")
    else:
        return
    try:
        os.makedirs(REPORT_DIR, exist_ok=True)
        with open(os.path.join(REPORT_DIR, "history.log"), "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except OSError as exc:
        print(f"  ! 流水写不进去: {exc}")


def move_summary_md(move: dict) -> str:
    """移动/改名报告的门面：先说「这次搬了什么、验没验过」，再附失效路径清单。"""
    out = [
        "# 移动 / 改名报告",
        "",
        f"- 生成时间：{time.strftime('%Y-%m-%d %H:%M:%S')}",
        f"- 原位置：`{move.get('src', '')}`",
        f"- 新位置：`{move.get('dst', '')}`",
        f"- 文件 / 体积：{move.get('files', 0)} 个 / {move.get('bytes', 0):,} 字节",
        f"- 方式：{'同卷 rename（瞬间完成，不复制任何字节）' if move.get('same_volume') else '跨卷拷贝后删源（慢，过程中占双倍空间）'}",
        f"- 内容校验：{'通过 —— 新位置指纹与移动前逐字节一致' if move.get('verified') else '**未通过**'}",
        f"- 原位置已消失：{'是' if move.get('src_removed') else '否'}",
        f"- 耗时：{move.get('elapsed_s', 0)}s",
        "",
    ]
    if move.get("mismatches"):
        out += ["## 校验不一致", ""] + [f"- {m}" for m in move["mismatches"]] + [""]
    if move.get("errors"):
        out += ["## 执行报错", ""] + [f"- {e}" for e in move["errors"]] + [""]
    out += [
        "## 校验口径",
        "",
        "- 搬之前对整棵树取 sha256 指纹（每个文件的相对路径 + 大小 + 内容），搬完在新位置再取一次，两次必须完全相同。",
        "- 少一个文件、改一个字节、多一个文件，都会让校验失败并写在这份报告里。",
        "",
        "---",
        "",
    ]
    return "\n".join(out)


def merge_report_md(res: dict) -> str:
    mode_cn = ("归并容器：把项目整个收进一个新目录" if res.get("mode") == "container"
               else "目录合并：把源的内容并进目标目录")
    plan = res.get("plan") or []
    moves = [p for p in plan if p.get("action") == "move"]
    dedupes = [p for p in plan if p.get("action") == "dedupe"]
    conflicts = res.get("conflicts") or []
    skipped = res.get("skipped") or []
    changes = res.get("path_changes") or []
    out = [
        "# 合并报告",
        "",
        f"- 生成时间：{time.strftime('%Y-%m-%d %H:%M:%S')}",
        f"- 方式：{mode_cn}",
        f"- 目标：`{res.get('dst', '')}`",
    ]
    for c in changes:
        out.append(f"- 路径变化：`{c['old']}` → `{c['new']}`")
    out += [
        f"- 已执行：{'是' if res.get('applied') else '否（只出了计划）'}",
        f"- 搬动 {res.get('moved', 0)} 项；去重删除 {len(dedupes)} 项；"
        f"冲突 {len(conflicts)} 项；跳过 {len(skipped)} 项",
        f"- 校验：{'通过（源里每个文件都在目标里）' if res.get('verified') else '未通过或未执行'}",
        "",
        "## 变更清单",
        "",
    ]
    if moves:
        for p in moves[:100]:
            out.append(f"- `{p['src']}` → `{p['dst']}`")
        if len(moves) > 100:
            out.append(f"- …还有 {len(moves) - 100} 项（完整清单见同名 .json）")
    else:
        out.append("（无）")

    if dedupes:
        out += ["", "## 内容相同、已删除源里的副本", ""]
        out += [f"- `{p['src']}`" for p in dedupes[:50]]
        if len(dedupes) > 50:
            out.append(f"- …还有 {len(dedupes) - 50} 项")

    if conflicts:
        out += ["", "## 冲突（目标已存在且内容不同）", ""]
        out += [f"- `{c['src']}` vs `{c['dst']}`（{c['why']}）" for c in conflicts[:50]]

    left = res.get("left_in_src") or []
    if left:
        out += ["", "## 仍留在源里的文件（预期：被跳过的那些）", ""]
        out += [f"- `{i['src']}` / `{i['rel']}`" for i in left]

    missing = res.get("missing") or []
    if missing:
        out += ["", "## 目标里找不到的文件（这是坏消息，请先看这里）", ""]
        out += [f"- `{m}`" for m in missing]

    out += ["", "## 说明", "",
            "- 合并后源目录会留下空壳；删不删由人决定，工具不自动删。",
            "- 校验口径：源里的每个文件，要么内容能在目标里找到，要么还在原位没动。",
            ""]
    return "\n".join(out)


def write_reports(tag: str, payload: dict, prune: bool = True) -> list[str]:
    os.makedirs(REPORT_DIR, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    base = os.path.join(REPORT_DIR, f"{tag}-{stamp}")

    scan = payload.get("scan")
    written = []
    move = payload.get("move")
    if scan or move:
        if scan:
            with open(base + ".json", "w", encoding="utf-8") as fh:
                json.dump(scan, fh, ensure_ascii=False, indent=2)
            written.append(base + ".json")
        md = (move_summary_md(move) if move else "") + (buglist_md(scan) if scan else "")
        with open(base + ".md", "w", encoding="utf-8") as fh:
            fh.write(md)
        written.append(base + ".md")

    copy = payload.get("copy")
    if copy:
        with open(base + "-copy.json", "w", encoding="utf-8") as fh:
            json.dump(copy, fh, ensure_ascii=False, indent=2)
        written.append(base + "-copy.json")

    if move:
        with open(base + "-move.json", "w", encoding="utf-8") as fh:
            json.dump(move, fh, ensure_ascii=False, indent=2)
        written.append(base + "-move.json")

    merge = payload.get("merge")
    if merge:
        with open(base + "-merge.json", "w", encoding="utf-8") as fh:
            json.dump(merge, fh, ensure_ascii=False, indent=2)
        written.append(base + "-merge.json")
        with open(base + "-merge.md", "w", encoding="utf-8") as fh:
            fh.write(merge_report_md(merge))
        written.append(base + "-merge.md")

    if prune:
        for old in prune_reports(written):
            print(f"  已清理旧报告  {old}")
    append_history(tag, payload, written)
    return written


def buglist_md(scan: dict) -> str:
    s = scan["summary"]
    by_scope_txt = "　".join(f"{SCOPE_CN.get(k, k)} {v} 处" for k, v in s["by_scope"].items()) or "（无）"
    by_breaks_txt = "　".join(f"{BREAKS_CN.get(k, k)} {v} 处" for k, v in s["by_breaks"].items()) or "（无）"
    only = scan.get("only", "all")
    only_txt = {
        "project": SCOPE_CN["project-file"],
        "env": SCOPE_CN["python-env"],
    }.get(only, "全部")
    old_roots = scan.get("old_roots") or [scan["old_root"]]
    out = [
        f"# 路径失效修复清单",
        "",
        f"- 生成时间：{time.strftime('%Y-%m-%d %H:%M:%S')}",
        f"- 新地址（正确）：`{scan['new_root']}`",
        f"- 扫描根：`{scan['root']}`",
    ]
    if len(old_roots) == 1:
        out.append(f"- 旧地址（已失效）：`{old_roots[0]}`")
    else:
        out.append(f"- 旧地址（已失效，{len(old_roots)} 个，都指向新地址）：")
        out += [f"  {i}. `{r}`" for i, r in enumerate(old_roots, 1)]
    out += [
        f"- 命中：{s['total']} 处（列出 {s['shown']} 处；文档命中 {s['folded_docs']} 处见附录），"
        f"涉及 {s['files_with_hits']} 个文件；可自动修 {s['auto_fixable']}，需人工 {s['manual']}",
        f"- 分层：{by_scope_txt}",
        f"- 后果：{by_breaks_txt}",
        f"- 归属：本清单（路径修复）{s['path_fix_items']} 处　"
        f"环境配置功能（仅登记，不在本清单修）{s['env_config_items']} 处",
        f"- 本次只看：{only_txt}",
        "",
        "## 标签说明",
        "",
        "每条命中带两个标签，回答「坏的是哪一层」和「什么跑不动」。",
        "",
        "| 分层 scope | 含义 |",
        "|---|---|",
        "| `project-file` | 项目内的文件失效：代码/配置/文档里写死了旧路径 |",
        "| `python-env` | Python 环境失效：`.venv` 里的元数据与命令入口写死了旧路径 |",
        "",
        "| 后果 breaks | 含义 |",
        "|---|---|",
        "| `python-runtime` | Python 本体起不来（激活后 `python`/`pip` 仍指向不存在的旧目录） |",
        "| `tool-runtime` | 环境工具入口不可用（`pip.exe` 等内嵌旧解释器路径），`python.exe` 本体仍可跑 |",
        "| `task-runtime` | 解释器能跑，但具体工作代码跑不通（例如生成 PPT 的那个脚本） |",
        "| `none` | 只是记录/文本，无运行影响 |",
        "",
        "| 归属 owner | 谁来修 |",
        "|---|---|",
        "| `path-fix` | 本清单：机械替换旧片段 → 新片段 |",
        "| `env-config` | 「语言环境配置」功能：venv 不可搬移，删掉重建，本清单只登记 |",
        "",
        "## 全局约定",
        "",
        f"- 每条命中的 `现状 → 期望` 都是按它自己所属的那个旧地址算出来的，"
        f"**逐条替换，不要跨条套用**。",
        f"- 旧片段一律替换成 `{scan['new_root']}` + 原本跟在旧地址后面的子路径。",
        "- 标注「需人工」的项请自行判断，机械替换可能更糟。",
        "- 归属 `env-config` 的项**不要**在本清单里改，交给环境配置功能处理。",
        "- 改完后的验证方式：重新运行同一扫描命令，应 0 命中。",
        "",
    ]

    project = [f for f in scan["findings"] if f["owner"] == "path-fix"]
    env = [f for f in scan["findings"] if f["owner"] == "env-config"]

    def block(items: list[dict]) -> list[str]:
        lines: list[str] = []
        for f in items:
            tag = "自动可修" if f["auto_fixable"] else "需人工"
            where = f"{f['rel_path']}:{f['line']}" if f["line"] else f["rel_path"]
            lines += [
                f"### {f['id']} [{SEV_CN.get(f['severity'], f['severity'])}] [{tag}] "
                f"`{f['scope']}` · `{f['breaks']}` · `{f['owner']}` `{where}`",
                "",
                f"- 现状：`{f['old_text']}`",
                f"- 期望：`{f['new_text']}`",
            ]
            if f["line_text"]:
                lines.append(f"- 上下文：`{f['line_text']}`")
            if f["note"]:
                lines.append(f"- 说明：{f['note']}")
            if f.get("breaks_note"):
                lines.append(f"- 后果：{f['breaks_note']}")
            lines += [f"- 类型：`{f['category']}`", ""]
        return lines

    out += ["## A. 项目内文件失效（本清单负责）", ""]
    out += block(project) if project else ["（无）", ""]

    if env:
        out += [
            "## B. Python 环境失效（归属「语言环境配置」功能，本清单仅登记）",
            "",
            "> 这些不是「换个字符串」能修好的：`.venv` 本身不可搬移。正解是删除后重建"
            "（`python -m venv .venv` + 重装依赖），由环境配置功能统一处理。"
            "本节保留是为了让路径清单不漏项，不代表要在这里动手。",
            "",
        ]
        out += block(env)

    if scan.get("docs_folded"):
        out += ["## 附录：文档中的命中（不影响程序运行）", ""]
        for f in scan["docs_folded"]:
            where = f"{f['rel_path']}:{f['line']}" if f["line"] else f["rel_path"]
            out.append(f"- `{where}`　`{f['old_text']}` → `{f['new_text']}`")
        out.append("")
    return "\n".join(out)


# ---------------------------------------------------------------------------
# 命令
# ---------------------------------------------------------------------------
def cmd_ping(_args) -> int:
    res = call_engine([{"op": "ping"}])
    print("引擎:", res["events"].get("ping"))
    return 0 if res["ok"] else 1


def cmd_selftest(_args) -> int:
    res = call_engine([{"op": "selftest"}])
    data = res["events"].get("selftest") or {}
    print()
    print(BAR)
    print(" 匹配器自检（路径边界：不能把 D:\\...\\Cursor Project 误判成 D:\\...\\Cursor）")
    print(BAR)
    for c in data.get("cases", []):
        ok = "通过" if c["pass"] else "失败"
        print(f"  [{ok}] {c['why']}")
        print(f"         {c['input']}   期望 {c['expect']} / 实际 {c['got']}")
    print(THIN)
    print(f"  总判定：{'全部通过' if data.get('all_pass') else '存在失败项'}")
    return 0 if data.get("all_pass") else 1


def cmd_copy(args) -> int:
    print()
    print(f"引擎: {' '.join(engine_cmd())}")
    res = call_engine([{"op": "copy", "src": args.src, "dst": args.dst,
                        "force": args.force}])
    if "copy" in res["events"]:
        render_copy(res["events"]["copy"])
        write_reports("copy", {"copy": res["events"]["copy"]})
    return 0 if res["ok"] else 1


def cmd_scan(args) -> int:
    print()
    print(f"引擎: {' '.join(engine_cmd())}")
    old_roots = list(args.old or [])
    if not old_roots:
        print("  × 至少给一个 --old")
        return 1
    req = {"op": "scan", "old_roots": old_roots, "new_root": args.new,
           "root": args.root or args.new,
           "only": getattr(args, "only", "all"),
           "doc_mode": "list" if args.with_docs else "fold"}
    if args.exclude:
        req["exclude"] = args.exclude
    if args.doc_dir:
        req["doc_dirs"] = args.doc_dir
    res = call_engine([req])
    if "scan" in res["events"]:
        render_scan(res["events"]["scan"])
        files = write_reports("scan", {"scan": res["events"]["scan"]})
        print()
        print(THIN)
        for p in files:
            print(f"  报告已写入  {p}")
    return 0 if res["ok"] else 1


def cmd_experiment(args) -> int:
    t0 = time.time()
    print(BAR)
    print(" Mr.PM 实验：只读复制项目 → 扫描副本里失效的旧路径")
    print(BAR)
    print(f"  原件    {args.src}   （全程只读，不允许任何改动）")
    print(f"  副本    {args.dst}")
    print(f"  引擎    {' '.join(engine_cmd())}")
    print(f"  数据目录 {os.environ.get('APPDATA', '')}\\Cursor")

    reqs = [
        {"op": "copy", "src": args.src, "dst": args.dst, "force": args.force},
        {"op": "scan", "old_root": args.src, "new_root": args.dst, "root": args.dst,
         "doc_mode": "list" if args.with_docs else "fold"},
    ]
    res = call_engine(reqs)
    copy = res["events"].get("copy")
    scan = res["events"].get("scan")

    if copy:
        render_copy(copy)
    if scan:
        render_scan(scan)

    written = write_reports("experiment", {"copy": copy, "scan": scan})
    print()
    print(BAR)
    print(" 结论")
    print(BAR)
    if copy:
        verdict = "原件一个字节都没动" if copy["src_unchanged"] else "原件被改动了（异常）"
        print(f"  原件完整性      {verdict}")
        print(f"  副本一致性      {'与原件逐字节一致' if copy['dst_verified'] else '不一致'}")
        print(f"  复制            {copy['files']} 个文件 / {human(copy['bytes'])}")
    if scan:
        s = scan["summary"]
        print(f"  失效引用        {s['total']} 处 / {s['files_with_hits']} 个文件"
              f"（可自动修 {s['auto_fixable']}，需人工 {s['manual']}）")
        print(f"    归属          本清单（路径修复）{s['path_fix_items']} 处　"
              f"环境配置功能（仅登记）{s['env_config_items']} 处")
        if s["by_breaks"]:
            print("    后果          " + "　".join(
                f"{BREAKS_CN.get(k, k)} {v}" for k, v in s["by_breaks"].items()))
        if s["by_category"]:
            for k, v in sorted(s["by_category"].items(), key=lambda kv: -kv[1]):
                print(f"    - {k}: {v}")
    for p in written:
        print(f"  报告            {p}")
    print(f"  总耗时          {round(time.time() - t0, 2)}s")
    print(BAR)
    return 0 if res["ok"] else 1


def cmd_move(args) -> int:
    """改名/移动：先搬，再用「所有旧地址」扫一遍新位置，出报告。"""
    t0 = time.time()
    print(BAR)
    print(" Mr.PM 改名 / 移动：搬目录 → 校验内容一字未变 → 扫失效路径")
    print(BAR)
    print(f"  原名    {args.src}")
    print(f"  新名    {args.dst}")
    old_roots = [args.src] + list(args.old or [])
    for i, r in enumerate(old_roots, 1):
        print(f"  旧地址{i}  {r}")
    print(f"  引擎    {' '.join(engine_cmd())}")

    if args.dry_run:
        res = call_engine([{"op": "ping"}], quiet_progress=True)
        exists = os.path.isdir(args.src)
        busy = os.path.exists(args.dst)
        print(THIN)
        print(f"  [dry-run] 源目录{'存在' if exists else '不存在！！'}")
        print(f"  [dry-run] 目标{'已存在（不会覆盖）' if busy else '不存在（可写）'}")
        print("  [dry-run] 未移动任何东西、未扫描。去掉 --dry-run 即真的搬。")
        return 0 if exists and not busy and res["ok"] else 1

    move_req = {"op": "move", "src": args.src, "dst": args.dst,
                "create_parents": True}
    scan_req = {"op": "scan", "old_roots": old_roots, "new_root": args.dst,
                "root": args.dst,
                "only": getattr(args, "only", "all"),
                "doc_mode": "list" if args.with_docs else "fold"}
    res = call_engine([move_req, scan_req])

    move = res["events"].get("move")
    scan = res["events"].get("scan")
    if move:
        render_move(move)
    if not (move and move.get("ok")):
        print()
        print(BAR)
        print(" 结论：改名失败，项目还停在原处。路径扫描已跳过。")
        print(BAR)
        return 1
    if scan:
        render_scan(scan)

    written = write_reports("move", {"move": move, "scan": scan})
    print()
    print(BAR)
    print(" 结论")
    print(BAR)
    print(f"  改名            {move['src']}  →  {move['dst']}")
    print(f"  内容完整性      {'通过（一字未变）' if move['verified'] else '失败'}")
    print(f"  原位置清空      {'通过' if move['src_removed'] else '失败'}")
    if scan:
        s = scan["summary"]
        print(f"  失效引用        {s['total']} 处 / {s['files_with_hits']} 个文件"
              f"（可自动修 {s['auto_fixable']}，需人工 {s['manual']}）")
        print(f"    归属          本清单（路径修复）{s['path_fix_items']} 处　"
              f"环境配置功能（仅登记）{s['env_config_items']} 处")
        if s["by_breaks"]:
            print("    后果          " + "　".join(
                f"{BREAKS_CN.get(k, k)} {v}" for k, v in s["by_breaks"].items()))
    for p in written:
        print(f"  报告            {p}")
    print(f"  总耗时          {round(time.time() - t0, 2)}s")
    print(THIN)
    print("  提醒：目录改名后 Cursor 会把它当成新工作区（会话历史按路径归档），")
    print("        旧对话仍留在旧路径名下，需要时用 tools/cursor_chats.py 导出。")
    print(BAR)
    return 0 if res["ok"] else 1


def render_residue_plan(plan: dict, title: str) -> None:
    print(BAR)
    print(f" Mr.PM {title}")
    print(BAR)
    print(f"  项目路径        {plan['project']}")
    if plan["exists"]:
        print(f"  文件夹          {plan['folder']['files']} 文件 / {human(plan['folder']['bytes'])}")
    else:
        print("  文件夹          已不存在（只剩 Cursor 里的残留）")

    convs = plan["conversations"]
    print(f"  对话            {len(convs)} 条")
    for c in convs:
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime((c.get("updated") or 0) / 1000)) \
            if isinstance(c.get("updated"), (int, float)) and c["updated"] > 1e11 \
            else str(c.get("updated") or "-")
        via = "按 workspaceId" if c.get("via") == "composerHeaders" else "按 composerData 里的路径"
        print(f"   · {c['id'][:8]}  {c['bubbles']} 条消息  {when}  （{via} 认出来的）")

    db = plan["db"]
    print(f"  数据库          cursorDiskKV {len(db['cursorDiskKV'])} 键"
          f"　ItemTable {len(db['ItemTable'])} 键"
          f"　搜索索引 {len(db['search'])} 条")
    dirs = [d for d in plan["disk"] if d["kind"] == "dir"]
    logs = [d for d in plan["disk"] if d["kind"] == "file"]
    if dirs:
        print(f"  残留目录        {len(dirs)} 处 / {human(sum(d['bytes'] for d in dirs))}")
        for d in dirs:
            print(f"   · {d['path']}")
            print(f"     {d['files']} 文件　{d['why']}")
    if logs:
        print(f"  残留日志        {len(logs)} 个文件 / {human(sum(d['bytes'] for d in logs))}"
              f"（Cursor 自己会轮转，删不删都行）")

    if plan["shared"]:
        print(f"  共享键（不动）  {len(plan['shared'])} 个 —— 里面混着别的项目的记录")
        for s in plan["shared"]:
            print(f"   · {s['where']}")

    refs = plan["references"]
    if refs:
        print(f"  外部引用        {len(refs)} 处 —— 删掉后这些引用会失效")
        for r in refs[:15]:
            print(f"   · {r['file']}:{r['line']}  {r['literal']}")
        if len(refs) > 15:
            print(f"   · …还有 {len(refs) - 15} 处")
    for w in plan.get("warnings") or []:
        print(f"  注意            {w}")


def cmd_residue(args) -> int:
    print(BAR)
    print(" Mr.PM 残留清点（只读，不动任何东西）")
    print(BAR)
    res = call_engine([{"op": "residue", "project": args.path,
                        "search_root": args.search_root}], quiet_progress=True)
    plan = res["events"].get("residue")
    if not plan:
        return 1
    render_residue_plan(plan, "残留清点")
    print(THIN)
    print("  这只是清点。真要删用：mrpm.py delete --path \"...\"")
    print(BAR)
    return 0


def check_cursor_running_names() -> list[str]:
    """Cursor 是否开着。开着就提醒：数据库被占用，删完可能被写回来。"""
    try:
        out = subprocess.run(["tasklist", "/fo", "csv", "/nh"],
                             capture_output=True, text=True, timeout=20).stdout
    except Exception:
        return []
    names = []
    for line in out.splitlines():
        if line.lower().startswith('"cursor'):
            names.append(line.split(",")[0].strip('"'))
    return sorted(set(names))


def _ask(prompt: str, expect: str) -> bool:
    try:
        got = input(prompt).strip()
    except EOFError:
        return False
    return got == expect


def cmd_delete(args) -> int:
    t0 = time.time()
    project = os.path.abspath(args.path)
    print(BAR)
    print(" Mr.PM 删除项目：删文件夹 + 清掉 Cursor 里的对话和缓存")
    print(BAR)

    res = call_engine([{"op": "residue", "project": project,
                        "search_root": args.search_root}], quiet_progress=True)
    plan = res["events"].get("residue")
    if not plan:
        return 1
    render_residue_plan(plan, "删除计划")

    print(THIN)
    print("  即将执行的动作")
    print(f"   1. 备份数据库与工作区目录到 {os.path.join(REPORT_DIR, 'trash-<时间戳>')}")
    print(f"   2. 删掉上列的 {len(plan['db']['cursorDiskKV'])} + {len(plan['db']['ItemTable'])} 个数据库键、"
          f"{len(plan['db']['search'])} 条搜索索引")
    print(f"   3. 删掉 {len([d for d in plan['disk'] if d['kind'] == 'dir'])} 个残留目录")
    if plan["exists"]:
        how = "直接永久删除" if args.no_recycle else "移入回收站（可以还原）"
        print(f"   4. 项目文件夹：{how}")
    print(f"   5. 复查，确认没有残留")
    print(THIN)
    print("  删之前请想一想：")
    print("   · 这个项目里有没有你要留的东西？建议先拆分/合并到别的项目里，再删。")
    print("   · 这次只动这一个项目，别的项目一个字节都不碰。")
    if plan["shared"]:
        print("   · 上面那几个「共享键」不会动，里面混着别的项目的记录。")
    if args.dry_run:
        print(THIN)
        print("  [dry-run] 什么都没删。去掉 --dry-run 才会真删。")
        print(BAR)
        return 0
    if not plan["exists"] and not plan["conversations"] and not plan["disk"]:
        print(THIN)
        print(" 结论：没有可删的东西（路径不存在，也没查到残留）。")
        print(BAR)
        return 0

    name = os.path.basename(project.rstrip("\\/"))
    print(THIN)
    print("  双重确认（两次都要输对）：")
    print(f"   第 1 次：输入项目文件夹名  {name}")
    if not _ask("   > ", name):
        print("  已取消，一个字节都没动。")
        return 1
    word = "删除"
    print(f"   第 2 次：输入「{word}」两个字，表示你确认上面的清单")
    if not _ask("   > ", word):
        print("  已取消，一个字节都没动。")
        return 1

    running = [n for n in check_cursor_running_names() if n]
    if running:
        print(THIN)
        print(f"  提醒：Cursor 还开着（{', '.join(sorted(set(running)))}）。")
        print("        数据库正被它占用，可能出现「删完又被写回来」。")
        print("        最稳的做法：先关掉 Cursor 再删。这里先继续，删完会复查。")

    print(THIN)
    res = call_engine([{
        "op": "delete",
        "project": project,
        "plan_fingerprint": plan["fingerprint"],
        "apply": True,
        "recycle_bin": not args.no_recycle,
        "allow_referenced": bool(args.allow_referenced),
        "search_root": args.search_root,
        "backup_root": REPORT_DIR,
        "pending_file": os.path.join(REPORT_DIR, "pending-cleanup.json"),
        "tool_root": os.path.dirname(os.path.abspath(__file__)),
    }], quiet_progress=True)
    out = res["events"].get("delete")
    if not out:
        return 1

    print()
    print(BAR)
    print(" 执行结果")
    print(BAR)
    for step in out.get("steps") or []:
        print(f"  完成  {step}")
    for err in out.get("errors") or []:
        print(f"  失败  {err}")
    lo = out.get("leftovers") or {}
    print(THIN)
    print("  复查")
    print(f"   对话剩 {lo.get('conversations', '?')} 条　"
          f"cursorDiskKV 剩 {lo.get('cursorDiskKV', '?')} 键　"
          f"ItemTable 剩 {lo.get('ItemTable', '?')} 键　"
          f"搜索索引剩 {lo.get('search', '?')} 条")
    print(f"   项目文件夹{'还在' if lo.get('folder_exists') else '已不存在'}　"
          f"残留目录剩 {len(lo.get('disk_dirs') or [])} 个")
    for d in lo.get("disk_dirs") or []:
        print(f"     · {d}")
    if out.get("backup_dir"):
        print(f"  备份            {out['backup_dir']}")
        print("                  删错了就把里面的 state.vscdb / workspaceStorage / projects")
        print("                  覆盖回 %APPDATA%\\Cursor\\User\\ 对应位置（命令行参数有说明）")
    print(f"  总耗时          {round(time.time() - t0, 2)}s")
    print(BAR)
    ok = not out.get("errors") and not lo.get("conversations") and not lo.get("folder_exists")
    return 0 if ok else 1


def render_merge(res: dict, srcs: list[str], dst: str, dry: bool) -> None:
    mode_cn = "归并容器（把项目收进一个新目录）" if res["mode"] == "container" \
        else "目录合并（把源的内容并进目标）"
    print(f"  合并方式        {mode_cn}")
    for s in srcs:
        print(f"  源              {s}")
    print(f"  目标            {dst}")

    moves = [p for p in res["plan"] if p["action"] == "move"]
    dedupes = [p for p in res["plan"] if p["action"] == "dedupe"]
    print(f"  将移动          {len(moves)} 项")
    for p in moves[:20]:
        print(f"   · {p['src']}")
        print(f"     → {p['dst']}")
    if len(moves) > 20:
        print(f"   · …还有 {len(moves) - 20} 项")
    if dedupes:
        print(f"  重复（内容相同） {len(dedupes)} 项 —— 目标里已有一模一样的文件，源里的删掉")
        for p in dedupes[:10]:
            print(f"   · {p['src']}")
    if res["conflicts"]:
        print(f"  冲突            {len(res['conflicts'])} 项 —— 目标里已有同名但内容不同")
        for c in res["conflicts"][:20]:
            print(f"   · {c['src']}")
            print(f"     vs {c['dst']}（{c['why']}）")


def cmd_merge(args) -> int:
    t0 = time.time()
    srcs = [os.path.abspath(s) for s in args.src]
    dst = os.path.abspath(args.dst)
    print(BAR)
    print(" Mr.PM 合并：搬内容 → 校验一个文件都没丢 → 扫失效路径")
    print(BAR)

    req = {"op": "merge", "mode": args.mode, "srcs": srcs, "dst": dst,
           "deep": bool(args.deep), "on_conflict": args.on_conflict,
           "apply": not args.dry_run}
    res = call_engine([req], quiet_progress=True)
    merge = res["events"].get("merge")
    if not merge:
        return 1
    render_merge(merge, srcs, dst, args.dry_run)

    if merge["conflicts"] and args.on_conflict == "abort":
        print()
        print(BAR)
        print(" 结论：有冲突，一个文件都没动。")
        print("       想「相同的跳过、不同的也跳过继续搬」就加 --on-conflict skip")
        print(BAR)
        return 1
    if args.dry_run:
        print(THIN)
        print("  [dry-run] 什么都没搬。去掉 --dry-run 才会真搬。")
        print(BAR)
        return 0

    print()
    print(BAR)
    print(" 执行结果")
    print(BAR)
    print(f"  已移动          {merge.get('moved', 0)} 项")
    print(f"  已跳过重复      {len(merge.get('skipped') or [])} 项")
    print(f"  目标现在        {merge['dst_after']['files']} 文件 / {human(merge['dst_after']['bytes'])}")
    print(f"  内容完整性      {'通过（源里的每个文件要么在目标里，要么还在原位）' if merge['verified'] else '失败'}")
    for m in merge.get("missing") or []:
        print(f"   · 找不到 {m['rel']}（源 {m['src']}）")
    for m in merge.get("left_in_src") or []:
        print(f"   · 留在原位 {m['rel']}（{m['why']}）")
    for e in merge.get("errors") or []:
        print(f"   · 失败 {e}")
    for s in merge.get("src_after") or []:
        if not s["exists"]:
            print(f"  源现在          {s['src']}  已整体移走，原位置不存在")
        else:
            print(f"  源现在          {s['src']}  剩 {s['files']} 文件"
                  f"{'（已空，可再删）' if s['files'] == 0 else ''}")

    if not args.no_scan and merge["verified"]:
        scans = []
        for s in srcs:
            new_root = os.path.join(dst, os.path.basename(s)) if args.mode == "container" else dst
            scans.append({"op": "scan", "old_roots": [s], "new_root": new_root,
                          "root": new_root, "only": args.only,
                          "doc_mode": "list" if args.with_docs else "fold"})
        res2 = call_engine(scans)
        all_scan = res2["events"].get("scan")
        if all_scan:
            render_scan(all_scan)
        written = write_reports("merge", {"merge": merge, "scan": all_scan})
    else:
        written = write_reports("merge", {"merge": merge})

    print()
    print(BAR)
    print(" 结论")
    print(BAR)
    print(f"  合并            {'、'.join(os.path.basename(s) for s in srcs)}  →  {dst}")
    print(f"  内容完整性      {'通过' if merge['verified'] else '失败'}")
    for p in written:
        print(f"  报告            {p}")
    print(f"  总耗时          {round(time.time() - t0, 2)}s")
    print(THIN)
    print("  提醒：合并/改名后 Cursor 会把新路径当新工作区，旧对话仍挂在旧路径名下。")
    print("        这一步「假装看不见」，等之后再做对话迁移。")
    if args.mode == "into":
        print("        源目录只剩空壳，确认没问题后可以用 delete 清掉。")
    print(BAR)
    return 0 if merge["verified"] and not merge.get("errors") else 1


def cmd_cleanup(args) -> int:
    print(BAR)
    print(" Mr.PM 清理被占用的残留")
    print(BAR)
    print(f"  待删清单  {args.pending_file}")
    if args.only_project:
        print(f"  只处理    {args.only_project}")
        print("            （清单里别的项目的项不动）")
    req = {"op": "cleanup", "pending_file": args.pending_file,
           "only_project": args.only_project, "apply": not args.dry_run}
    res = call_engine([req], quiet_progress=True)
    out = res["events"].get("cleanup")
    if not out:
        return 1

    if out.get("dry_run"):
        names = out.get("would_remove") or []
        print(f"  清单命中  {out['selected']} 项" +
              (f"，跳过别人的 {out['out_of_scope']} 项" if out["out_of_scope"] else ""))
        for p in names:
            print(f"  将删除  {p}")
        print(THIN)
        print("  [dry-run] 什么都没删。去掉 --dry-run 才会真删。")
        print(BAR)
        return 0

    for p in out.get("removed") or []:
        print(f"  完成  {p}")
    for item in out.get("still_locked") or []:
        print(f"  仍被占用  {item['path']}")
    for e in out.get("errors") or []:
        print(f"  失败  {e}")
    print(THIN)
    print(f"  清单命中  {out['selected']} 项" +
          (f"，跳过别人的 {out['out_of_scope']} 项" if out["out_of_scope"] else ""))
    print(f"  清掉      {len(out.get('removed') or [])} 项")
    print(f"  仍被占用  {len(out.get('still_locked') or [])} 项")
    print(f"  清单里还剩 {out.get('remaining', 0)} 项")
    print(BAR)
    return 0 if (out.get("remaining", 0) == 0 and not out.get("errors")) else 1


def cmd_trash(args) -> int:
    print(BAR)
    print(" Mr.PM 备份目录清理" if not args.dry_run else " Mr.PM 备份目录清理（dry-run）")
    print(BAR)
    if args.include_backups:
        print("  范围      两类：trash-*（删项目的回滚备份）+ wsid-backup-*（工作区身份备份）")
    else:
        print("  范围      只碰 trash-*（删项目的回滚备份）；wsid-backup-* 不在内")
    print(f"  每类保留  最近 {args.keep} 份")
    if args.reports_dir != REPORT_DIR:
        print(f"  报告目录  {args.reports_dir}")

    req = {"op": "trash", "reports_dir": args.reports_dir,
           "keep": args.keep, "include_backups": args.include_backups,
           "apply": not args.dry_run}
    res = call_engine([req], quiet_progress=True)
    out = res["events"].get("trash")
    if not out:
        return 1

    print(THIN)
    if not out["kept"] and not out["doomed"]:
        print("  没有可清的备份目录（只认名字里带时间戳的 Trash）")
        print(BAR)
        return 0

    print(f"  现在共     {len(out['kept']) + len(out['doomed'])} 份 / {human(out['total_bytes'])}")
    for g in out["kept"]:
        print(f"  保留       {g['name']}  {human(g['bytes'])}  {g['files']} 文件")
    if not out["doomed"]:
        print(THIN)
        print("  已经是最新一份了，没什么好删的。")
        print(BAR)
        return 0

    for g in out["doomed"]:
        mark = "已删除   " if g["name"] in set(out["removed"]) else "将删除   "
        print(f"  {mark}{g['name']}  {human(g['bytes'])}  {g['files']} 文件")
    for e in out["errors"]:
        print(f"  失败     {e}")

    print(THIN)
    if out["dry_run"]:
        print(f"  可回收     {human(out['reclaim_bytes'])}")
        print("  [dry-run] 什么都没删。去掉 --dry-run 才会真删。")
    else:
        print(f"  回收       {human(out['reclaim_bytes'])}，"
              f"现在剩 {human(out.get('total_bytes_now', out['kept_bytes']))}")
        if out["errors"]:
            print(f"  有 {len(out['errors'])} 项没删掉（可能被占用）")
    print(BAR)
    return 0 if not out["errors"] else 1


def cmd_logo(args) -> int:
    """把 logo/ 里的原始图裁成界面要用的两份资源（透明字标 + 方形图标）。

    原图是白底、四周大片留白的方形图，直接用会把字缩得看不见，
    所以在中间裁出墨迹框。改 logo 或想换尺寸时跑一次这个命令即可。
    """
    try:
        from PIL import Image
    except ImportError:
        print("  需要 Pillow：pip install pillow")
        return 1

    src = args.src or os.path.join(HERE, "logo", "极简手写风 Mr.PM 标志.png")
    if not os.path.isfile(src):
        print(f"  找不到 logo：{src}")
        return 1
    out_dir = os.path.join(HERE, "webui", "assets")
    os.makedirs(out_dir, exist_ok=True)

    img = Image.open(src).convert("RGB")
    gray = img.convert("L")
    width, height = gray.size
    px = gray.load()
    threshold = 200

    min_x, max_x, min_y, max_y = width, -1, height, -1
    for y in range(height):
        for x in range(width):
            if px[x, y] < threshold:
                min_x = min(min_x, x); max_x = max(max_x, x)
                min_y = min(min_y, y); max_y = max(max_y, y)
    if max_x < 0:
        print("  图上找不到墨迹（全白？）")
        return 1
    box = (min_x, min_y, max_x + 1, max_y + 1)
    print(f"  墨迹范围  {box}  比例 {(max_x - min_x + 1) / (max_y - min_y + 1):.2f}")

    word = img.crop(box)
    alpha = word.convert("L").point(lambda v: max(0, min(255, int((255 - v) * 1.10))))
    word = Image.new("RGBA", word.size, (23, 23, 23, 0))
    word.putalpha(alpha)
    word = word.resize((round(word.width * args.height / word.height), args.height),
                       Image.LANCZOS)
    word_path = os.path.join(out_dir, "logo-wordmark.png")
    word.save(word_path, optimize=True)
    print(f"  字标      {word.size[0]}x{word.size[1]} → {word_path}")

    # 图标取第一个字形簇（就是 "M"），居中放到白底方块里当 favicon
    cols = [0] * width
    for y in range(min_y, max_y + 1):
        for x in range(min_x, max_x + 1):
            if px[x, y] < threshold:
                cols[x] += 1
    starts = [x for x in range(min_x, max_x + 1) if cols[x] and (x == min_x or not cols[x - 1])]
    ends = [x for x in range(min_x, max_x + 1) if cols[x] and (x == max_x or not cols[x + 1])]
    glyph_right = ends[0] if ends else max_x
    glyph = img.crop((min_x, min_y, glyph_right + 1, max_y + 1))
    glyph = glyph.convert("L").point(lambda v: 0 if v < threshold else 255).convert("L")

    size = args.icon_size
    icon = Image.new("RGB", (size, size), (255, 255, 255))
    k = 0.80 * size / glyph.height
    glyph = glyph.resize((round(glyph.width * k), round(glyph.height * k)), Image.LANCZOS)
    icon.paste(glyph, ((size - glyph.width) // 2, (size - glyph.height) // 2))
    icon_path = os.path.join(out_dir, "logo-icon.png")
    icon.save(icon_path, optimize=True)
    print(f"  图标      {size}x{size} → {icon_path}")
    print(f"  字形簇    {len(starts)} 个，图标取第一簇 x={min_x}..{glyph_right}")
    return 0


def cmd_serve(args) -> int:
    sys.path.insert(0, HERE)
    import serve
    return serve.run(args.host, args.port, args.root, args.open)


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    p = argparse.ArgumentParser(prog="mrpm", description="Mr.PM 项目管理器 (MVP)")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("ping", help="检查引擎连通").set_defaults(func=cmd_ping)
    sub.add_parser("selftest", help="自检路径匹配器").set_defaults(func=cmd_selftest)

    pc = sub.add_parser("copy", help="只读复制一个项目")
    pc.add_argument("--src", required=True)
    pc.add_argument("--dst", required=True)
    pc.add_argument("--force", action="store_true", help="允许覆盖非空目标")
    pc.set_defaults(func=cmd_copy)

    ps = sub.add_parser("scan", help="扫描旧路径残留")
    ps.add_argument("--old", required=True, action="append",
                    help="旧项目根目录（可重复，改名后往往不止一个）")
    ps.add_argument("--new", required=True, help="新的项目根目录")
    ps.add_argument("--root", default=None, help="扫描范围，默认等于 --new")
    ps.add_argument("--exclude", action="append", help="额外/指定排除的目录名")
    ps.add_argument("--doc-dir", action="append", help="额外的文档目录名（归为 doc）")
    ps.add_argument("--with-docs", action="store_true",
                    help="逐条列出文档里的命中（默认折叠，因为它们不影响运行）")
    ps.add_argument("--only", choices=["all", "project", "env"], default="all",
                    help="只看某一层：project=项目内文件，env=Python 环境")
    ps.set_defaults(func=cmd_scan)

    pe = sub.add_parser("experiment", help="复制 + 扫描 + 出报告")
    pe.add_argument("--src", required=True)
    pe.add_argument("--dst", required=True)
    pe.add_argument("--force", action="store_true")
    pe.add_argument("--with-docs", action="store_true")
    pe.set_defaults(func=cmd_experiment)

    pm = sub.add_parser("move", help="改名/移动一个项目，然后扫新位置的失效路径")
    pm.add_argument("--src", required=True, help="现在的目录")
    pm.add_argument("--dst", required=True, help="新的名字/位置")
    pm.add_argument("--old", action="append",
                    help="额外要扫的旧地址（可重复）；--src 会自动算一个")
    pm.add_argument("--only", choices=["all", "project", "env"], default="all")
    pm.add_argument("--with-docs", action="store_true")
    pm.add_argument("--dry-run", action="store_true", help="只看行不行，不动任何东西")
    pm.set_defaults(func=cmd_move)

    pg = sub.add_parser("merge", help="合并两个项目（归并容器 / 目录合并）")
    pg.add_argument("--mode", choices=["into", "container"], default="into",
                    help="into=把源的内容并进目标目录；container=把源收进一个新目录")
    pg.add_argument("--src", required=True, action="append", help="源项目（可重复）")
    pg.add_argument("--dst", required=True, help="目标目录")
    pg.add_argument("--deep", action="store_true", help="目录合并时递归并到子目录里")
    pg.add_argument("--on-conflict", choices=["abort", "skip"], default="abort",
                    help="碰到同名不同内容：abort=直接放弃；skip=跳过那一项继续")
    pg.add_argument("--only", choices=["all", "project", "env"], default="all")
    pg.add_argument("--with-docs", action="store_true")
    pg.add_argument("--no-scan", action="store_true", help="合并后不扫失效路径")
    pg.add_argument("--dry-run", action="store_true", help="只出计划，不搬任何东西")
    pg.set_defaults(func=cmd_merge)

    pr = sub.add_parser("residue", help="只读清点一个项目在 Cursor 里的残留")
    pr.add_argument("--path", required=True, help="项目文件夹")
    pr.add_argument("--search-root", default=None,
                    help="顺便检查这个目录下别的项目有没有引用它")
    pr.set_defaults(func=cmd_residue)

    pd = sub.add_parser("delete", help="删项目 + 清掉它在 Cursor 里的对话和缓存")
    pd.add_argument("--path", required=True, help="项目文件夹")
    pd.add_argument("--search-root", default=None,
                    help="删除前检查这个目录下别的项目有没有引用它")
    pd.add_argument("--no-recycle", action="store_true",
                    help="不先进回收站，直接永久删除（不推荐）")
    pd.add_argument("--allow-referenced", action="store_true",
                    help="别处引用了它也要删（默认会被拦下）")
    pd.add_argument("--dry-run", action="store_true", help="只出计划，什么都不删")
    pd.set_defaults(func=cmd_delete)

    pc = sub.add_parser("cleanup", help="重试被 Cursor 占用、上次删不掉的残留")
    pc.add_argument("--pending-file", default=os.path.join(REPORT_DIR, "pending-cleanup.json"),
                    help="待删清单（默认 reports/pending-cleanup.json）")
    pc.add_argument("--only-project", default=None,
                    help="只清这个项目名下的项，清单里别的项目不动")
    pc.add_argument("--dry-run", action="store_true", help="只看会删什么，不删")
    pc.set_defaults(func=cmd_cleanup)

    pt = sub.add_parser("trash", help="清理 reports 下的备份目录，每类只留最近几份")
    pt.add_argument("--keep", type=int, default=1, help="每类保留几份（默认 1）")
    pt.add_argument("--include-backups", action="store_true",
                    help="连 wsid-backup-* 一起管（默认只碰 trash-*）")
    pt.add_argument("--reports-dir", default=REPORT_DIR,
                    help="报告目录（默认 Mr.PM/reports）")
    pt.add_argument("--dry-run", action="store_true", help="只看会删什么，不删")
    pt.set_defaults(func=cmd_trash)

    pl = sub.add_parser("logo", help="从 logo/ 原图生成网页字标和 favicon")
    pl.add_argument("--src", default=None, help="原始 logo 图片（默认 logo/极简手写风 Mr.PM 标志.png）")
    pl.add_argument("--height", type=int, default=240, help="字标高度（默认 240px）")
    pl.add_argument("--icon-size", type=int, default=192, help="图标边长（默认 192px）")
    pl.set_defaults(func=cmd_logo)

    pv = sub.add_parser("serve", help="起本地服务，用浏览器界面操作（原型阶段只读）")
    pv.add_argument("--host", default="127.0.0.1")
    pv.add_argument("--port", type=int, default=8765)
    pv.add_argument("--root", default=None, help="受管项目的根目录（默认上一级）")
    pv.add_argument("--open", action="store_true", help="启动后自动打开浏览器")
    pv.set_defaults(func=cmd_serve)

    args = p.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
