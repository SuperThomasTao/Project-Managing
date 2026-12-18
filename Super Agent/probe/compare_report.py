import json
from pathlib import Path

runs = Path(r"D:\My File\Cursor Project\Project Managing\Harness AI\runs\labcompare")
files = sorted(runs.glob("T01_*.json")) if runs.exists() else []
print("run files:", len(files))
for f in files:
    r = json.loads(f.read_text(encoding="utf-8"))
    u = r.get("usage") or {}
    print(f.name, "| adapter=", r.get("adapter"), "| status=", r.get("status"),
          "| rc=", r.get("verify_rc"), "|", json.dumps(u, ensure_ascii=False))
