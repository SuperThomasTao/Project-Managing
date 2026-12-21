"""End-to-end smoke test for sa-hub (run from repo root: python "Super Agent Two/tools/sa2_hub_smoke.py").

Starts the hub on a scratch port, checks auth + core endpoints, then opens an SSE
stream, nudges one run file's mtime (no content change) to trigger the watcher,
and verifies board.changed / task.update arrive and that Last-Event-ID replays.
"""
import json
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

SA2 = Path(__file__).resolve().parent.parent
EXE = SA2 / "target" / "debug" / "sa-hub.exe"
DATA = SA2 / "data"
PORT = 18771
TOKEN = "t0k-smoke"
BASE = f"http://127.0.0.1:{PORT}"


def get(path, token=True):
    req = urllib.request.Request(BASE + path)
    if token:
        req.add_header("Authorization", f"Bearer {TOKEN}")
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode("utf-8"))


def wait_up():
    for _ in range(100):
        try:
            with urllib.request.urlopen(BASE + "/api/health", timeout=2) as r:
                if r.status == 200:
                    return json.loads(r.read().decode("utf-8"))
        except Exception:
            time.sleep(0.2)
    raise RuntimeError("hub did not come up")


def read_sse(path, last_event_id, out, stop_after=8.0, max_events=50):
    """Read SSE lines until stop_after seconds elapse or max_events parsed."""
    req = urllib.request.Request(BASE + path)
    req.add_header("Authorization", f"Bearer {TOKEN}")
    req.add_header("Accept", "text/event-stream")
    if last_event_id is not None:
        req.add_header("Last-Event-ID", str(last_event_id))
    deadline = time.time() + stop_after
    cur_id, cur_data = None, []
    try:
        with urllib.request.urlopen(req, timeout=stop_after + 5) as r:
            while time.time() < deadline and len(out) < max_events:
                raw = r.readline()
                if not raw:
                    break
                line = raw.decode("utf-8").rstrip("\r\n")
                if line.startswith("id:"):
                    cur_id = line[3:].strip()
                elif line.startswith("data:"):
                    cur_data.append(line[5:].lstrip())
                elif line == "":
                    if cur_data:
                        out.append((cur_id, json.loads("\n".join(cur_data))))
                    cur_id, cur_data = None, []
    except (socket.timeout, TimeoutError):
        pass


def main():
    if not EXE.exists():
        raise SystemExit(f"missing {EXE}; run cargo build -p sa-hub first")
    proc = subprocess.Popen(
        [str(EXE), "--port", str(PORT), "--token", TOKEN, "--data-root", str(DATA),
         "--bridge-url", "http://127.0.0.1:1"],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        health = wait_up()
        print("health:", json.dumps(health, ensure_ascii=False))
        assert health["ok"] is True and health["token"] is True, health

        st, _ = get("/api/tasks", token=False)
        print("no-token /api/tasks ->", st)
        assert st == 401

        st, snap = get("/api/tasks")
        print("tasks ->", st, "runs_total:", snap["runs_total"], "tasks:", len(snap["tasks"]))
        assert st == 200 and snap["runs_total"] == 32 and len(snap["tasks"]) == 20

        for path, key, n in [("/api/runs?limit=5", "runs", 5), ("/api/batches?limit=3", "batches", 3)]:
            st, body = get(path)
            print(path, "->", st, len(body[key]))
            assert st == 200 and len(body[key]) == n

        st, turns = get("/api/turns?project=stage1-sample&task=T02")
        print("turns ->", st, "exists:", turns.get("exists"), "turns:", len(turns.get("turns", [])))
        assert st == 200 and "exists" in turns

        st, diff = get("/api/diff?project=stage1-sample&path=../x")
        print("diff ../x ->", st, diff.get("kind"))
        assert st == 200 and diff["kind"] == "invalid"

        # SSE: live event from watcher after an mtime nudge on one run file
        events = []
        t = threading.Thread(target=read_sse, args=("/api/events?token=" + TOKEN, 0, events), daemon=True)
        t.start()
        time.sleep(1.2)
        target = next((DATA / "runs" / "stage1-sample").glob("*.json"))
        now = time.time() + 5
        os.utime(target, (now, now))
        t.join(timeout=12)
        kinds = [e[1].get("type") for e in events]
        print("sse live events:", len(events), kinds[:6])
        assert any(k == "board.changed" for k in kinds), kinds
        assert any(k == "task.update" for k in kinds), kinds
        first_seq = int(events[0][0])

        # Replay: reconnect with Last-Event-ID = first_seq must skip it
        replay = []
        read_sse("/api/events?token=" + TOKEN, first_seq, replay, stop_after=2.0, max_events=5)
        ids = [int(e[0]) for e in replay]
        print("replay after", first_seq, "->", ids[:5])
        assert ids and all(i > first_seq for i in ids), ids

        print("SMOKE OK")
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


if __name__ == "__main__":
    sys.exit(main())
