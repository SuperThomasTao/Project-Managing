#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""store.py — Hub 的数据源抽象（S3）。

只做两件事：把本地文件读成结构化对象；给上层一个可替换的接口，方便 S6 换成对象存储。
零依赖，只用标准库。
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).resolve().parent.parent            # Super Agent/
HARNESS = ROOT.parent / "Harness AI"
RUNS = HARNESS / "runs"
PROJECTS_JSON = HARNESS / "config" / "projects.json"
SUPER_AGENT = ROOT

TASK_LINE_RE = re.compile(r"^-\s*\[([ x])\]\s*(T\d+)\b(.*)$")
FIELD_RE = re.compile(r"^\s*([^\s:：]+)\s*[:：]\s*(.*)$")


def _read(path: Path, limit: Optional[int] = None) -> str:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    return text[:limit] if limit else text


class FileStore:
    """本地文件存储。换成对象存储时，只要实现同名方法。"""

    name = "file"

    # ---- 运行审计 ----
    def load_runs(self) -> list:
        out = []
        if not RUNS.exists():
            return out
        for proj_dir in sorted(RUNS.iterdir()):
            if not proj_dir.is_dir():
                continue
            for f in sorted(proj_dir.glob("*.json")):
                if f.name.startswith("batch_"):
                    continue  # 批次汇总不是单任务 run，不混入 runs
                try:
                    rec = json.loads(_read(f))
                except (json.JSONDecodeError, OSError):
                    continue
                if not isinstance(rec, dict):
                    continue
                rec["_project"] = proj_dir.name
                rec["_file"] = f.name
                rec["_mtime"] = f.stat().st_mtime
                out.append(rec)
        out.sort(key=lambda r: r.get("_mtime", 0), reverse=True)
        return out

    # ---- 项目 ----
    def project_paths(self) -> dict:
        """别名 -> 绝对路径。来源：projects.json + runs 目录反推。"""
        found = {}
        if PROJECTS_JSON.exists():
            try:
                data = json.loads(_read(PROJECTS_JSON))
            except json.JSONDecodeError:
                data = {}
            for item in data if isinstance(data, list) else data.get("projects", []):
                if not isinstance(item, dict):
                    continue
                alias = str(item.get("alias") or "").strip()
                rel = str(item.get("path") or "").strip()
                if not alias or not rel:
                    continue
                p = Path(rel)
                if not p.is_absolute():
                    p = (HARNESS / rel).resolve()
                found[alias] = p
        seen = {p.resolve() for p in found.values()}
        for proj_dir in (RUNS.iterdir() if RUNS.exists() else []):
            if not proj_dir.is_dir() or proj_dir.name in found:
                continue
            for cand in HARNESS.glob(f"lab/{proj_dir.name}"):
                resolved = cand.resolve()
                if resolved in seen:
                    break
                found[proj_dir.name] = resolved
                seen.add(resolved)
                break
        for rec in self.load_runs():
            raw = str(rec.get("project") or "").strip()
            if not raw:
                continue
            p = Path(raw)
            if not p.is_absolute() or not p.exists():
                continue
            if p.name in found or p.resolve() in seen:
                continue
            found[p.name] = p.resolve()
            seen.add(p.resolve())
        return found

    # ---- 任务三件套 ----
    def load_tasks(self, project_path: Path) -> list:
        tasks_file = project_path / "docs" / "harness" / "TASKS.md"
        text = _read(tasks_file)
        if not text:
            return []
        tasks = []
        current = None
        for raw in text.splitlines():
            m = TASK_LINE_RE.match(raw.strip())
            if m:
                if current:
                    tasks.append(current)
                done, tid, title = m.group(1) == "x", m.group(2), m.group(3).strip(" -—")
                current = {"task": tid, "title": title, "checked": done, "fields": {}}
                continue
            if current is None:
                continue
            fm = FIELD_RE.match(raw)
            if fm:
                current["fields"][fm.group(1).strip()] = fm.group(2).strip()
        if current:
            tasks.append(current)
        for t in tasks:
            t["acceptance"] = t["fields"].get("验收") or t["fields"].get("验收命令")
            t["target_files"] = t["fields"].get("目标文件")
        return tasks

    # ---- git diff（D2）----
    def git_diff(self, project_path: Path, rel: str, limit: int = 20000) -> dict:
        """返回某文件相对 HEAD 的 unified diff。未跟踪文件按"整份新增"呈现。"""
        root = project_path.resolve()
        p = (root / rel).resolve()
        try:
            relposix = p.relative_to(root).as_posix()
        except ValueError:
            return {"path": rel, "kind": "invalid", "diff": "路径越界，已拒绝"}
        if not p.is_file():
            return {"path": rel, "kind": "missing", "diff": "文件不存在"}

        def run(args: list) -> tuple:
            try:
                r = subprocess.run(["git", "-C", str(root), *args],
                                   capture_output=True, text=True,
                                   encoding="utf-8", errors="replace")
                return r.returncode, (r.stdout or "") + (r.stderr or "")
            except FileNotFoundError:
                return 127, "未找到 git 命令"

        rc, out = run(["diff", "HEAD", "--", relposix])
        if rc == 0 and out.strip():
            return {"path": relposix, "kind": "diff", "diff": out[:limit]}
        if rc not in (0, 1):
            return {"path": relposix, "kind": "error", "diff": out[:limit]}

        rc2, _ = run(["ls-files", "--error-unmatch", "--", relposix])
        content = _read(p, limit)
        if rc2 != 0:
            body = "\n".join("+" + line for line in content.splitlines())
            return {"path": relposix, "kind": "new", "diff": f"--- /dev/null\n+++ b/{relposix}\n{body}"}
        return {"path": relposix, "kind": "same", "diff": "与 HEAD 一致，无改动"}

    # ---- 交付物 ----
    def read_text_file(self, project_path: Path, rel: str, limit: int = 4000) -> str:
        p = (project_path / rel).resolve()
        try:
            p.relative_to(project_path.resolve())
        except ValueError:
            return ""
        if not p.is_file():
            return ""
        return _read(p, limit)


def build_snapshot(store: FileStore) -> dict:
    """把 runs + 三件套归一成任务视图。状态派生规则见 PMO/契约与验收.md。"""
    runs = store.load_runs()
    latest_by_task = {}
    in_flight = set()
    for rec in runs:
        key = (rec.get("_project"), rec.get("task"))
        if key not in latest_by_task:
            latest_by_task[key] = rec
        ev = rec.get("events_path")
        if not rec.get("status") and ev:
            in_flight.add(key)

    projects = store.project_paths()
    views = []
    for alias, path in sorted(projects.items()):
        tasks = store.load_tasks(path)
        if not tasks:
            continue
        for t in tasks:
            key = (path.name, t["task"])
            rec = latest_by_task.get(key)
            if t["checked"] or (rec and rec.get("status") == "pass"):
                state = "交付"
            elif rec and rec.get("status") == "fail":
                state = "打回"
            elif rec and rec.get("status") == "queued":
                state = "进行"
            elif key in in_flight:
                state = "进行"
            elif rec and rec.get("verify_rc") == 0 and rec.get("status") != "pass":
                state = "验收"
            else:
                state = "待派"
            usage = (rec or {}).get("usage") or {}
            views.append({
                "project": alias,
                "project_dir": path.name,
                "task": t["task"],
                "title": t["title"],
                "state": state,
                "lane": (rec or {}).get("lane"),
                "executor": (rec or {}).get("executor"),
                "attempts": (rec or {}).get("attempts"),
                "duration_ms": (rec or {}).get("duration_ms"),
                "verify_rc": (rec or {}).get("verify_rc"),
                "error_kind": (rec or {}).get("error_kind"),
                "backoff_count": (rec or {}).get("backoff_count"),
                "input_tokens": usage.get("input_tokens"),
                "cached_tokens": usage.get("cached_input_tokens"),
                "output_tokens": usage.get("output_tokens"),
                "artifacts": (rec or {}).get("artifacts") or [],
                "finished_at": (rec or {}).get("finished_at"),
                "acceptance": t.get("acceptance"),
            })
    return {"generated_at": _now(), "tasks": views, "runs_total": len(runs)}


def build_deliverables(store: FileStore) -> dict:
    snap = build_snapshot(store)
    projects = store.project_paths()
    items = []
    for v in snap["tasks"]:
        path = projects.get(v["project"])
        if not path:
            continue
        for art in v["artifacts"]:
            preview = store.read_text_file(path, art.get("path", ""), 2000)
            items.append({
                "project": v["project"],
                "task": v["task"],
                "path": art.get("path"),
                "bytes": art.get("bytes"),
                "sha256": art.get("sha256"),
                "preview": preview,
            })
    return {"generated_at": _now(), "items": items}


def _now() -> str:
    from datetime import datetime
    return datetime.now().astimezone().isoformat(timespec="seconds")
