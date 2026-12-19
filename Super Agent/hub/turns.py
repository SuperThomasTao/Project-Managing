from __future__ import annotations

import json
from pathlib import Path
from typing import Any

DEFAULT_LIMIT = 500
REASONING_LIMIT = 2000
FALLBACK_LINE_LIMIT = 200


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    try:
        return json.dumps(value, ensure_ascii=False)
    except (TypeError, ValueError):
        return str(value)


def _exit_code(value: Any) -> int | None:
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    return None


def _append_item(turns: list[dict[str, Any]], item: dict[str, Any], raw_line: str) -> None:
    item_type = item.get("type")

    if item_type == "agent_message":
        turns.append({
            "role": "assistant",
            "text": _text(item.get("text")),
            "exit_code": None,
        })
        return

    if item_type == "reasoning":
        text = _text(item.get("text"))
        turns.append({
            "role": "reasoning",
            "text": text[:REASONING_LIMIT],
            "exit_code": None,
        })
        return

    if item_type == "command_execution":
        command = item.get("command")
        text = _text(command) if command not in (None, "") else raw_line[:FALLBACK_LINE_LIMIT]
        turns.append({
            "role": "tool",
            "text": text,
            "exit_code": _exit_code(item.get("exit_code")),
        })
        return

    if item_type == "error":
        turns.append({
            "role": "tool",
            "text": _text(item.get("message")),
            "exit_code": None,
        })


def load_turns(run_record: dict[str, Any], limit: int = DEFAULT_LIMIT) -> dict[str, Any]:
    record = run_record if isinstance(run_record, dict) else {}
    events_path = record.get("events_path")
    path = Path(str(events_path)) if events_path not in (None, "") else None

    result: dict[str, Any] = {
        "task": record.get("task"),
        "project": record.get("project"),
        "events_path": events_path,
        "exists": bool(path is not None and path.is_file()),
        "turns": [],
        "unknown_count": 0,
        "usage": None,
    }

    if path is None or not path.is_file():
        return result

    try:
        keep_limit = int(limit)
    except (TypeError, ValueError):
        keep_limit = DEFAULT_LIMIT

    turns: list[dict[str, Any]] = []
    unknown_count = 0
    usage = None

    try:
        with path.open("r", encoding="utf-8", errors="replace") as handle:
            for raw_line in handle:
                line = raw_line.strip()
                try:
                    event = json.loads(line)
                except (json.JSONDecodeError, TypeError, ValueError):
                    unknown_count += 1
                    continue

                if not isinstance(event, dict):
                    unknown_count += 1
                    continue

                event_type = event.get("type")
                if event_type == "turn.completed":
                    if "usage" in event:
                        usage = event.get("usage")
                    continue

                if event_type != "item.completed":
                    continue

                item = event.get("item")
                if not isinstance(item, dict):
                    unknown_count += 1
                    continue

                try:
                    _append_item(turns, item, line)
                except Exception:
                    unknown_count += 1
    except OSError:
        result["unknown_count"] = unknown_count
        result["usage"] = usage
        return result

    if keep_limit > 0 and len(turns) > keep_limit:
        turns = turns[-keep_limit:]
    elif keep_limit <= 0:
        turns = []

    result["turns"] = turns
    result["unknown_count"] = unknown_count
    result["usage"] = usage
    return result