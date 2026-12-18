import json
from pathlib import Path

ev = Path(r"D:\My File\Cursor Project\Project Managing\Harness AI\runs\labcompare\T01_20261219_020057.events.jsonl")
turns = 0
if ev.exists():
    for line in ev.read_text(encoding="utf-8").splitlines():
        if '"turn.completed"' in line:
            turns += 1
print("turns:", turns)
