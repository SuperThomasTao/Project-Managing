#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""store.py — Hub 的数据源抽象（S3）。

只做两件事：把本地文件读成结构化对象；给上层一个可替换的接口，方便 S6 换成对象存储。
零依赖，只用标准库。
"""

from __future__ import annotations

from abc import ABC, abstractmethod
import json
import re
import subprocess
from datetime import datetime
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


class StorageBackend(ABC):
    """存储后端抽象基类：方法签名与 FileStore 的 public 接口保持一致。

    切换存储实现（例如未来的对象存储）时只需实现本接口，
    build_snapshot/build_deliverables 等上层聚合与调度代码无需改动。
    """

    @property
    @abstractmethod
    def name(self) -> str:
        ...

    @abstractmethod
    def load_runs(self) -> list:
        ...

    @abstractmethod
    def load_batches(self, project: Optional[str] = None, limit: Optional[int] = 50) -> list:
        ...

    @abstractmethod
    def project_paths(self) -> dict:
        ...

    @abstractmethod
    def load_tasks(self, project_path: Path) -> list:
        ...

    @abstractmethod
    def read_text_file(self, project_path: Path, rel: str, limit: int = 4000) -> str:
        ...

    @abstractmethod
    def git_diff(self, project_path: Path, rel: str, limit: int = 20000) -> dict:
        ...


class FileStore(StorageBackend):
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

    # ---- 批次汇总 ----
    def load_batches(self, project: Optional[str] = None, limit: Optional[int] = 50) -> list:
        out = []
        if not RUNS.exists():
            return out
        runs_root = RUNS.resolve()
        if project:
            resolved_dir = (RUNS / project).resolve()
            if resolved_dir.parent != runs_root or not resolved_dir.is_dir():
                return out
            proj_dirs = [resolved_dir]
        else:
            proj_dirs = sorted(path for path in RUNS.iterdir() if path.is_dir())
        for proj_dir in proj_dirs:
            if not proj_dir.is_dir():
                continue
            for batch_file in sorted(proj_dir.glob("batch_*.json")):
                try:
                    mtime = batch_file.stat().st_mtime
                    raw = json.loads(_read(batch_file))
                except (OSError, json.JSONDecodeError):
                    continue
                if not isinstance(raw, dict):
                    raw = {}
                out.append((mtime, self._normalize_batch(proj_dir.name, batch_file, raw)))
        out.sort(key=lambda item: item[0], reverse=True)
        batches = [rec for _, rec in out]
        if limit is not None:
            try:
                limit_value = max(0, int(limit))
            except (TypeError, ValueError):
                limit_value = 50
            batches = batches[:limit_value]
        return batches

    @staticmethod
    def _first_present(raw: dict, keys: tuple):
        for key in keys:
            if key in raw and raw[key] is not None and raw[key] != "":
                return raw[key]
        return None

    @staticmethod
    def _batch_count(raw: dict, tasks: list, kind: str) -> Optional[int]:
        keys = (
            ("pass_count", "passed_count", "passed", "pass", "ok_count", "success_count", "succeeded")
            if kind == "pass" else
            ("fail_count", "failed_count", "failed", "fail", "error_count", "errors")
        )
        containers = [raw]
        for key in ("summary", "stats", "counts"):
            value = raw.get(key)
            if isinstance(value, dict):
                containers.append(value)
        for container in containers:
            for key in keys:
                value = container.get(key)
                if isinstance(value, bool):
                    continue
                if isinstance(value, (int, float)):
                    return int(value)
                if isinstance(value, str) and value.strip().isdigit():
                    return int(value.strip())
        wanted = {
            "pass": {"pass", "passed", "ok", "success", "succeeded"},
            "fail": {"fail", "failed", "error", "errored"},
        }[kind]
        return sum(1 for task in tasks if str(task.get("status") or "").lower() in wanted)

    @classmethod
    def _normalize_batch(cls, project: str, batch_file: Path, raw: dict) -> dict:
        raw_tasks = None
        for key in ("results", "tasks", "items"):
            candidate = raw.get(key)
            if isinstance(candidate, list):
                raw_tasks = candidate
                break
            if raw_tasks is None and isinstance(candidate, dict):
                raw_tasks = list(candidate.values())
        tasks = []
        for item in raw_tasks or []:
            if not isinstance(item, dict):
                tasks.append({"task": str(item), "status": None, "lane": None})
                continue
            task_id = cls._first_present(item, ("task", "task_id", "id", "name"))
            status = cls._first_present(item, ("status", "state", "result"))
            lane = cls._first_present(item, ("lane", "worker", "channel"))
            tasks.append({
                "task": str(task_id) if task_id is not None else None,
                "status": str(status).lower() if status is not None else None,
                "lane": lane,
            })

        lanes = raw.get("lanes")
        if not isinstance(lanes, list):
            lanes = []
        if not lanes:
            lanes = sorted({task["lane"] for task in tasks if task.get("lane") is not None})

        generated_at = cls._first_present(raw, (
            "generated_at", "finished_at", "completed_at", "created_at", "started_at", "time", "timestamp",
        ))
        if isinstance(generated_at, (int, float)) and not isinstance(generated_at, bool):
            timestamp = float(generated_at)
            if timestamp > 10_000_000_000:
                timestamp /= 1000.0
            try:
                generated_at = datetime.fromtimestamp(timestamp).astimezone().isoformat(timespec="seconds")
            except (OverflowError, OSError, ValueError):
                generated_at = str(generated_at)

        workers = cls._first_present(raw, ("workers", "worker_count", "concurrency", "parallel"))
        if isinstance(workers, str) and workers.strip().isdigit():
            workers = int(workers.strip())
        batch_id = cls._first_present(raw, ("batch_id", "batch", "id", "run_id"))
        if batch_id is None:
            batch_id = batch_file.stem[6:] if batch_file.stem.startswith("batch_") else batch_file.stem

        return {
            "project": project,
            "file": batch_file.name,
            "batch_id": str(batch_id),
            "generated_at": generated_at if generated_at is not None else None,
            "adapter": cls._first_present(raw, ("adapter", "executor", "engine", "runner")),
            "workers": workers,
            "lanes": lanes,
            "tasks": tasks,
            "pass_count": cls._batch_count(raw, tasks, "pass"),
            "fail_count": cls._batch_count(raw, tasks, "fail"),
            "raw_path": str(batch_file.resolve()),
        }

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


class MemoryStore(StorageBackend):
    """内存快照存储：启动时用 FileStore 一次性读入 runs/projects，任务按需缓存。

    非生产实现，目的是证明“换实现不改上层”。
    read_text_file 与 git_diff 依赖实时文件/git，仍直接委托 FileStore。
    """

    name = "memory"

    def __init__(self, delegate: Optional[FileStore] = None):
        self._fs = delegate or FileStore()
        self._runs = self._fs.load_runs()
        self._batches = self._fs.load_batches(limit=None)
        self._projects = self._fs.project_paths()
        self._tasks_cache: dict = {}

    def load_runs(self) -> list:
        # 返回浅拷贝，避免调用方 pop("_mtime") 等操作污染启动快照。
        return [dict(rec) for rec in self._runs]

    def load_batches(self, project: Optional[str] = None, limit: Optional[int] = 50) -> list:
        rows = []
        for rec in self._batches:
            if project and rec.get("project") != project:
                continue
            rows.append({
                **rec,
                "lanes": list(rec.get("lanes") or []),
                "tasks": [dict(task) for task in rec.get("tasks") or []],
            })
        if limit is not None:
            try:
                limit_value = max(0, int(limit))
            except (TypeError, ValueError):
                limit_value = 50
            rows = rows[:limit_value]
        return rows

    def project_paths(self) -> dict:
        return dict(self._projects)

    def load_tasks(self, project_path: Path) -> list:
        key = str(project_path)
        if key not in self._tasks_cache:
            self._tasks_cache[key] = self._fs.load_tasks(project_path)
        return self._tasks_cache[key]

    def read_text_file(self, project_path: Path, rel: str, limit: int = 4000) -> str:
        return self._fs.read_text_file(project_path, rel, limit)

    def git_diff(self, project_path: Path, rel: str, limit: int = 20000) -> dict:
        # diff 依赖本机 git 命令与工作区文件，内存快照不复制仓库内容，直接委托 FileStore。
        return self._fs.git_diff(project_path, rel, limit)


def create_storage(kind: str) -> StorageBackend:
    """按名字创建存储后端：file=本地文件（默认），memory=启动内存快照。"""
    normalized = (kind or "file").strip().lower()
    if normalized == "file":
        return FileStore()
    if normalized == "memory":
        return MemoryStore()
    raise ValueError(f"未知存储实现：{kind}（可选 file/memory）")


def build_snapshot(store: StorageBackend) -> dict:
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
            if rec and rec.get("status") == "running":
                state = "进行"
            elif t["checked"] or (rec and rec.get("status") == "pass"):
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


def build_deliverables(store: StorageBackend) -> dict:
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
