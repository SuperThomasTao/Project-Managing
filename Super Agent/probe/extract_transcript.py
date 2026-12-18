import json
from pathlib import Path

root = Path(r"D:\My File\Cursor Project\Project Managing")
runs_all = root / "Harness AI" / "runs"
runs_lab = runs_all / "labduo"
outdir = root / "Super Agent" / "probe" / "labduo"

for tag, tid in (("doubao-lite", "T01"), ("doubao-turbo", "T02")):
    evs = [p for p in runs_all.rglob(f"{tid}_*.events.jsonl")]
    if not evs:
        print(f"[skip] {tid} no events")
        continue
    ev = max(evs, key=lambda p: p.stat().st_mtime)
    recs = [p for p in sorted(runs_lab.glob(f"{tid}_*.json")) if ".events." not in p.name]
    rec = json.loads(recs[-1].read_text(encoding="utf-8")) if recs else {}
    u = rec.get("usage") or {}
    art = rec.get("artifacts") or {}
    out = [
        f"# 对话记录 · {tid} · lane={tag}\n",
        f"- 事件文件：`{ev.relative_to(root).as_posix()}`",
        f"- 模型：{rec.get('model')} · lane：{rec.get('lane')} · 执行器：{rec.get('adapter')}",
        f"- usage：input {u.get('input_tokens')} / cached {u.get('cached_input_tokens')} / output {u.get('output_tokens')}",
        f"- 验收退出码：{rec.get('verify_rc')} · 尝试：{rec.get('attempts')} · 预热请求：{rec.get('warmup_requests')}",
        f"- 产物：`{art.get('path')}` sha256={art.get('sha256')}\n",
    ]
    for raw in ev.read_text(encoding="utf-8", errors="replace").splitlines():
        raw = raw.strip()
        if not raw:
            continue
        try:
            e = json.loads(raw)
        except json.JSONDecodeError:
            continue
        t = e.get("type")
        item = e.get("item") or {}
        it = item.get("type")
        if t == "item.completed" and it == "agent_message":
            out.append(f"\n## 豆包最终回复\n{item.get('text', '').strip()}\n")
        elif t == "item.completed" and it == "reasoning":
            txt = (item.get("text") or "").strip()
            if txt:
                out.append(f"\n<details><summary>思考片段</summary>\n\n{txt[:500]}\n\n</details>\n")
        elif t == "item.started" and it == "command_execution":
            out.append(f"\n```powershell\n{item.get('command', '')}\n```\n")
        elif t == "item.completed" and it == "command_execution":
            o = (item.get("aggregated_output") or "").strip()
            if o:
                out.append(f"<<< 输出\n{o[:900]}\n>>>\n")
    dest = outdir / f"transcript-{tid}.md"
    dest.write_text("\n".join(out), encoding="utf-8")
    print(f"[ok] {dest.name} {dest.stat().st_size} B <- {ev.relative_to(root).as_posix()}")
