#!/usr/bin/env python3
r"""工作区身份实验工具 —— 只改「测试对话」的归属，绝不碰历史数据。

背景
----
Cursor 把对话归属记在 workspaceId 上，而 workspaceId 是 workspaceStorage 的目录名，
由工作区路径算出来。于是「文件夹搬家 → 对话归属断开」。本工具验证一件事：

    把 A 工作区的对话改签到 B 工作区的 workspaceId 下，B 的侧边栏会不会出现它？

硬护栏（不是提醒，是拒绝执行）
----
1. 源对话所属路径、目标工作区路径，都必须落在 --sandbox 前缀下；默认
   `D:\My File\Cursor Project`，也就是绝不可能碰到 `D:\My File\Cursor` 的旧对话。
2. 默认 dry-run；必须显式 --apply 才写库。
3. --apply 会自动把 state.vscdb（含 -wal/-shm）备份到 Mr.PM/reports/wsid-backup-<时间>/。
4. 只改两处：composerHeaders.workspaceId 和 composerData.workspaceIdentifier。
   不动 inlineDiff / slashMenuItems / glass.tabs 等 UI 账本 —— 对「侧边栏是否出现」
   这个实验没有影响，动了只扩大风险面。

用法
----
  python wsid_probe.py list
  python wsid_probe.py rewrite --conv <会话id> --to <目标workspaceId>
  python wsid_probe.py rewrite --conv <会话id> --to <目标workspaceId> --apply
  python wsid_probe.py revert --backup <备份目录> --apply
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import unquote

USER_DIR = Path(os.environ.get("APPDATA", "")) / "Cursor" / "User"
STATE_DB = USER_DIR / "globalStorage" / "state.vscdb"
WORKSPACE_STORAGE = USER_DIR / "workspaceStorage"
REPORT_DIR = Path(__file__).resolve().parent / "reports"

DEFAULT_SANDBOX = r"D:\My File\Cursor Project"


def as_str(value) -> str:
    return value.decode("utf-8", "replace") if isinstance(value, (bytes, bytearray)) else str(value)


def connect(rw: bool) -> sqlite3.Connection:
    if not STATE_DB.is_file():
        raise SystemExit(f"找不到 {STATE_DB}")
    mode = "rw" if rw else "ro"
    con = sqlite3.connect(f"file:{STATE_DB.as_posix()}?mode={mode}", uri=True, timeout=10)
    con.execute("pragma busy_timeout=10000")
    con.row_factory = sqlite3.Row
    return con


def workspace_map() -> dict[str, dict]:
    """workspaceId -> {path, external}。"""
    out: dict[str, dict] = {}
    if not WORKSPACE_STORAGE.is_dir():
        return out
    for entry in WORKSPACE_STORAGE.iterdir():
        manifest = entry / "workspace.json"
        if not manifest.is_file():
            continue
        try:
            data = json.loads(manifest.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        external = data.get("folder") or data.get("workspace") or ""
        path = ""
        if isinstance(external, str) and external.startswith("file:"):
            path = unquote(external[5:]).lstrip("/").replace("/", "\\")
        out[entry.name] = {"path": path,
                           "external": external if isinstance(external, str) else ""}
    return out


def uri_obj(external: str, fs_path: str) -> dict:
    return {
        "$mid": 1,
        "fsPath": fs_path,
        "_sep": 1,
        "external": external,
        "path": "/" + fs_path.replace("\\", "/"),
        "scheme": "file",
    }


def conversations(con: sqlite3.Connection) -> list[dict]:
    rows = []
    for r in con.execute("select composerId, workspaceId, createdAt from composerHeaders "
                         "order by createdAt"):
        cid = r["composerId"]
        bubbles = con.execute("select count(*) from cursorDiskKV where key like ?",
                              (f"bubbleId:{cid}:%",)).fetchone()[0]
        has_data = con.execute("select count(*) from cursorDiskKV where key=?",
                               (f"composerData:{cid}",)).fetchone()[0]
        rows.append({"id": cid, "ws": r["workspaceId"], "created": r["createdAt"],
                     "bubbles": bubbles, "composerData": has_data})
    return rows


def cmd_list(args) -> int:
    ws_map = workspace_map()
    con = connect(rw=False)
    try:
        convs = conversations(con)
    finally:
        con.close()

    by_ws: dict[str, list[dict]] = {}
    for c in convs:
        by_ws.setdefault(c["ws"], []).append(c)

    print(f"库: {STATE_DB}")
    print(f"共 {len(ws_map)} 个工作区目录 / {len(convs)} 条对话\n")
    print(f"{'workspaceId':34} {'对话':4} 路径")
    print("-" * 104)
    for wid, meta in sorted(ws_map.items(), key=lambda kv: (kv[1]["path"] or "~")):
        print(f"{wid:34} {len(by_ws.get(wid, [])):<4} {meta['path'] or '(无路径)'}")
    for wid in [k for k in by_ws if k not in ws_map]:
        print(f"{wid:34} {len(by_ws[wid]):<4} (非目录工作区)")

    if args.conv:
        print("\n匹配的对话：")
        for c in convs:
            if not c["id"].startswith(args.conv):
                continue
            ts = (time.strftime("%m-%d %H:%M", time.localtime(c["created"] / 1000))
                  if c["created"] else "-")
            print(f"  {c['id'][:8]}  ws={c['ws']}  {ts}  "
                  f"bubbles={c['bubbles']}  composerData={c['composerData']}")
    return 0


def backup() -> Path:
    stamp = time.strftime("%Y%m%d-%H%M%S")
    dst = REPORT_DIR / f"wsid-backup-{stamp}"
    dst.mkdir(parents=True, exist_ok=True)
    for suf in ("", "-wal", "-shm"):
        src = Path(str(STATE_DB) + suf)
        if src.is_file():
            shutil.copy2(src, dst / src.name)
    return dst


def resolve_target(ws_map: dict, key: str) -> tuple[str, str]:
    for wid, meta in ws_map.items():
        if wid == key or wid.startswith(key):
            return wid, meta["path"]
    for wid, meta in ws_map.items():
        if meta["path"] and meta["path"].lower() == key.lower():
            return wid, meta["path"]
    raise SystemExit(f"找不到工作区：{key}（先运行 list 看看有哪些）")


def resolve_conv(con: sqlite3.Connection, key: str) -> sqlite3.Row:
    row = con.execute("select composerId, workspaceId from composerHeaders "
                      "where composerId=?", (key,)).fetchone()
    if row is not None:
        return row
    matches = [c for c in conversations(con) if c["id"].startswith(key)]
    if len(matches) != 1:
        raise SystemExit(f"拒绝：会话 {key} 不存在或有 {len(matches)} 个候选，请给完整 id")
    return con.execute("select composerId, workspaceId from composerHeaders "
                       "where composerId=?", (matches[0]["id"],)).fetchone()


def cmd_rewrite(args) -> int:
    sandbox = (args.sandbox or DEFAULT_SANDBOX).rstrip("\\").lower()
    ws_map = workspace_map()

    to_id, to_path = resolve_target(ws_map, args.to)
    if not to_path or not to_path.lower().startswith(sandbox):
        raise SystemExit(f"拒绝：目标工作区不在沙箱内\n  目标 {to_path or '(无路径)'}\n"
                         f"  沙箱 {sandbox}")

    con = connect(rw=False)
    plan: list[dict] = []
    try:
        for key in args.conv:
            row = resolve_conv(con, key)
            cid, from_id = row["composerId"], row["workspaceId"]
            from_path = ws_map.get(from_id, {}).get("path", "")
            if not from_path.lower().startswith(sandbox):
                raise SystemExit(f"拒绝：会话 {cid[:8]} 属于 {from_path or from_id}，"
                                 f"不在沙箱 {sandbox} 内。")
            raw = con.execute("select value from cursorDiskKV where key=?",
                              (f"composerData:{cid}",)).fetchone()
            if raw is None:
                raise SystemExit(f"拒绝：会话 {cid[:8]} 没有 composerData 行")
            data = json.loads(as_str(raw["value"]))
            head = con.execute("select value from composerHeaders where composerId=?",
                               (cid,)).fetchone()
            head_wi = None
            if head is not None:
                head_wi = (json.loads(as_str(head["value"])) or {}).get("workspaceIdentifier")
            plan.append({"cid": cid, "from_id": from_id, "from_path": from_path,
                         "old_wi": data.get("workspaceIdentifier"), "head_wi": head_wi})
    finally:
        con.close()

    print(f"目标工作区  {to_id}  {to_path}")
    print(f"沙箱        {sandbox}")
    print("-" * 74)
    for p in plan:
        print(f"  {p['cid'][:8]}  {p['from_id']} -> {to_id}")
        print(f"            路径 {p['from_path'] or '(未知)'} -> {to_path}")
        if p["old_wi"] is None:
            print("            composerData 里无 workspaceIdentifier"
                  "（新版只在 composerHeaders 记归属）")
        else:
            print("            旧 workspaceIdentifier = "
                  f"{json.dumps(p['old_wi'], ensure_ascii=False)}")
        if p["head_wi"] is None:
            print("            composerHeaders.head 里无 workspaceIdentifier")
        else:
            print("            composerHeaders.head 的 workspaceIdentifier = "
                  f"{json.dumps(p['head_wi'], ensure_ascii=False)[:120]}")
    print("-" * 74)

    if not args.apply:
        print("dry-run：什么都没写。加 --apply 才真正改。")
        return 0

    backup_dir = backup()
    print(f"已备份 state.vscdb -> {backup_dir}")

    con = connect(rw=True)
    try:
        con.execute("begin immediate")
        changed = 0
        head_fixed = 0
        for p in plan:
            raw = con.execute("select value from cursorDiskKV where key=?",
                              (f"composerData:{p['cid']}",)).fetchone()
            data = json.loads(as_str(raw["value"]))
            # 新版 Cursor 只在 composerHeaders 里记归属；老会话才在 composerData 里
            # 留了一份 workspaceIdentifier 冗余副本。没有就别凭空造一个。
            if data.get("workspaceIdentifier") is not None:
                data["workspaceIdentifier"] = {
                    "id": to_id,
                    "uri": uri_obj(ws_map[to_id]["external"], to_path),
                }
                con.execute("update cursorDiskKV set value=? where key=?",
                            (json.dumps(data, ensure_ascii=False, separators=(",", ":")),
                             f"composerData:{p['cid']}"))
            cur = con.execute("update composerHeaders set workspaceId=? where composerId=?",
                              (to_id, p["cid"]))
            changed += cur.rowcount

            # 关键：列改了还不够。历史列表同时看 head JSON 里的 workspaceIdentifier，
            # 两边不一致时对话在两个工作区里都不可见（实测踩过）。
            head = con.execute("select value from composerHeaders where composerId=?",
                               (p["cid"],)).fetchone()
            if head is not None:
                hj = json.loads(as_str(head["value"]))
                if hj.get("workspaceIdentifier") is not None:
                    hj["workspaceIdentifier"] = {
                        "id": to_id,
                        "uri": uri_obj(ws_map[to_id]["external"], to_path),
                    }
                    con.execute("update composerHeaders set value=? where composerId=?",
                                (json.dumps(hj, ensure_ascii=False, separators=(",", ":")),
                                 p["cid"]))
                    head_fixed += 1
        con.commit()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()

    plan_path = write_rollback_plan(plan, to_id, to_path, ws_map)
    print(f"已改签 {len(plan)} 条对话"
          f"（composerHeaders 列更新 {changed} 行，head JSON 修正 {head_fixed} 条）。")
    print(f"回滚计划已记录 -> {plan_path}")
    print("回滚方式一（Cursor 可开着，只撤本次改签）：")
    print(f"    python wsid_probe.py undo --plan \"{plan_path}\" "
          f"--sandbox \"{args.sandbox or DEFAULT_SANDBOX}\" --apply")
    print("回滚方式二（整库还原到改签前，需先完全退出 Cursor）：")
    print(f"    python wsid_probe.py revert --backup \"{backup_dir}\" --apply")
    print("\n下一步：到目标工作区那个窗口 Ctrl+Shift+P -> Reload Window，"
          "看历史列表里有没有出现这几条。")
    return 0


def write_rollback_plan(plan: list[dict], to_id: str, to_path: str,
                       ws_map: dict) -> Path:
    """把「每条对话原本属于谁」写成文件。撤回不能依赖人的记忆。"""
    stamp = time.strftime("%Y%m%d-%H%M%S")
    items = []
    for p in plan:
        src = p.get("head_wi") or p.get("old_wi") or {}
        sid = src.get("id") or p["from_id"]
        meta = ws_map.get(sid, {})
        suri = src.get("uri") or uri_obj(meta.get("external", ""),
                                         meta.get("path") or p["from_path"])
        items.append({
            "composerId": p["cid"],
            "from": {"id": sid, "uri": suri},
            "to": {"id": to_id, "uri": uri_obj(ws_map[to_id]["external"], to_path)},
        })
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    path = REPORT_DIR / f"wsid-rollback-{stamp}.json"
    path.write_text(json.dumps({"appliedAt": stamp, "items": items},
                               ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def cmd_undo(args) -> int:
    plan_file = Path(args.plan)
    if not plan_file.is_file():
        raise SystemExit(f"找不到回滚计划：{plan_file}")
    data = json.loads(plan_file.read_text(encoding="utf-8"))
    items = data.get("items") or []
    if not items:
        raise SystemExit("回滚计划是空的")
    sandbox = (args.sandbox or DEFAULT_SANDBOX).rstrip("\\").lower()

    print(f"回滚计划 {plan_file}（记录于 {data.get('appliedAt')}）共 {len(items)} 条")
    for it in items:
        dst = it["from"]
        print(f"  {it['composerId'][:8]}  {it['to']['id']} -> {dst['id']}  "
              f"{(dst.get('uri') or {}).get('fsPath')}")
    print(f"沙箱 {sandbox}")
    if not args.apply:
        print("dry-run：什么都没写。加 --apply 才真正回滚。")
        return 0

    bad = [it for it in items
           if not ((it["from"].get("uri") or {}).get("fsPath") or "").lower().startswith(sandbox)]
    if bad:
        raise SystemExit(f"拒绝：{len(bad)} 条的目标路径不在沙箱 {sandbox} 内")

    backup_dir = backup()
    print(f"已备份 state.vscdb -> {backup_dir}")
    con = connect(rw=True)
    try:
        con.execute("begin immediate")
        for it in items:
            cid, dst = it["composerId"], it["from"]
            con.execute("update composerHeaders set workspaceId=? where composerId=?",
                        (dst["id"], cid))
            head = con.execute("select value from composerHeaders where composerId=?",
                               (cid,)).fetchone()
            if head is not None:
                hj = json.loads(as_str(head["value"]))
                if hj.get("workspaceIdentifier") is not None:
                    hj["workspaceIdentifier"] = {"id": dst["id"], "uri": dst["uri"]}
                    con.execute("update composerHeaders set value=? where composerId=?",
                                (json.dumps(hj, ensure_ascii=False, separators=(",", ":")), cid))
            raw = con.execute("select value from cursorDiskKV where key=?",
                              (f"composerData:{cid}",)).fetchone()
            if raw is not None:
                cd = json.loads(as_str(raw["value"]))
                if cd.get("workspaceIdentifier") is not None:
                    cd["workspaceIdentifier"] = {"id": dst["id"], "uri": dst["uri"]}
                    con.execute("update cursorDiskKV set value=? where key=?",
                                (json.dumps(cd, ensure_ascii=False, separators=(",", ":")),
                                 f"composerData:{cid}"))
        con.commit()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()
    print(f"已回滚 {len(items)} 条对话。回各窗口 Reload Window 查看。")
    return 0


def cursor_running() -> bool:
    try:
        if os.name == "nt":
            out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq Cursor.exe", "/NH"],
                                 capture_output=True, text=True, timeout=20).stdout
            return "Cursor.exe" in out
        out = subprocess.run(["pgrep", "-f", "Cursor"], capture_output=True,
                             text=True, timeout=20).stdout
        return bool(out.strip())
    except (OSError, subprocess.SubprocessError):
        return False


def cmd_revert(args) -> int:
    src = Path(args.backup)
    if not src.is_dir() or not (src / STATE_DB.name).is_file():
        raise SystemExit(f"{src} 不像备份目录（缺 {STATE_DB.name}）")
    print(f"将从 {src} 还原到 {STATE_DB.parent}")
    for suf in ("", "-wal", "-shm"):
        p = Path(str(STATE_DB) + suf)
        print(f"  {p.name}: {'存在，将覆盖' if p.is_file() else '不存在，将新建'}")
    if not args.apply:
        print("dry-run：什么都没写。加 --apply 才真正还原。")
        return 0
    # 还原是整文件覆盖：Cursor 开着时覆盖，它的 WAL/内存状态会把覆盖结果再盖回去，
    # 表现就像「还原了但没生效」甚至「数据没了」。所以默认拒绝，不是等用户自己声明。
    if cursor_running() and not args.force:
        raise SystemExit("拒绝：检测到 Cursor 正在运行。\n"
                         "      请完全退出 Cursor（含托盘）后重跑；确实要强行覆盖加 --force。")
    for suf in ("", "-wal", "-shm"):
        p = Path(str(STATE_DB) + suf)
        if p.is_file():
            p.unlink()
        s = src / (STATE_DB.name + suf)
        if s.is_file():
            shutil.copy2(s, p)
    print("已还原。")
    return 0


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    p = argparse.ArgumentParser(description="工作区身份实验工具（默认只读）")
    sub = p.add_subparsers(dest="cmd", required=True)

    pl = sub.add_parser("list", help="列出工作区与对话")
    pl.add_argument("--conv", help="只看某个会话 id 前缀")
    pl.set_defaults(func=cmd_list)

    pr = sub.add_parser("rewrite", help="把测试对话改签到另一个 workspaceId")
    pr.add_argument("--conv", action="append", required=True, help="会话 id（可给前缀，可重复）")
    pr.add_argument("--to", required=True, help="目标 workspaceId / 前缀 / 路径")
    pr.add_argument("--sandbox", default=DEFAULT_SANDBOX, help="只允许操作这个前缀下的工作区")
    pr.add_argument("--apply", action="store_true", help="真正写库（默认 dry-run）")
    pr.set_defaults(func=cmd_rewrite)

    pu = sub.add_parser("undo", help="按回滚计划把改签的对话撤回原工作区")
    pu.add_argument("--plan", required=True, help="rewrite 时自动生成的 wsid-rollback-*.json")
    pu.add_argument("--sandbox", default=DEFAULT_SANDBOX, help="只允许撤回到这个前缀下")
    pu.add_argument("--apply", action="store_true")
    pu.set_defaults(func=cmd_undo)

    pv = sub.add_parser("revert", help="从备份还原 state.vscdb")
    pv.add_argument("--backup", required=True)
    pv.add_argument("--apply", action="store_true")
    pv.add_argument("--force", action="store_true",
                    help="Cursor 正在运行也强行覆盖（不推荐，可能被 Cursor 盖回去）")
    pv.set_defaults(func=cmd_revert)

    args = p.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())