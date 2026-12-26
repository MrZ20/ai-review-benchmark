"""Run the fixed benchmark in two waves. Each child owns exactly one PR attempt."""
import fcntl
import json
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

from serial_queue import MAX_ATTEMPTS, POLL_SECONDS, RETRY_SECONDS, attempt_outcome, detect_quota, now, read_json, stop_container, write_json

batch = Path(sys.argv[1]).resolve()
jobs = batch / "jobs"
limit = 3
lock = (jobs / "queue.lock").open("a")
fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
latch = jobs / "daily-quota.json"
if latch.exists():
    sys.exit(0)
rows = [dict(p, status="pending", attempt=0) for p in read_json(jobs / "plan.json")]
state = dict(status="running", started_at=now(), concurrency=limit, jobs=rows)
active = {}
retry_after = {}

def save():
    state.update(updated_at=now(), counts=dict(Counter(r["status"] for r in rows)))
    write_json(jobs / "state.json", state)

def record(row, event, **extra):
    item = dict(at=now(), pr=row["pr"], round=row["round"], attempt=row["attempt"], event=event, **extra)
    with (jobs / "events.jsonl").open("a") as f:
        print(json.dumps(item), file=f)
    print(json.dumps(item), flush=True)

def attempt_dir(row):
    return batch / "runs" / str(row["pr"]) / row["round"]

def launch(index):
    row = rows[index]
    row.update(status="running", attempt=row["attempt"] + 1)
    n = row["attempt"]
    log = jobs / "launchers" / f"{row['pr']}-{row['round']}-a{n}.log"
    with log.open("ab") as stream:
        proc = subprocess.Popen(["bash", str(batch / "harness/run-attempt.sh"), str(batch), str(row["pr"]), row["round"], str(n)], stdout=stream, stderr=subprocess.STDOUT, pass_fds=(lock.fileno(),))
    active[index] = (proc, {}, attempt_dir(row) / f"attempt-{n}")
    record(row, "start")

def finish(index, outcome):
    row = rows[index]
    if outcome["success"]:
        row.update(status="success", successful_attempt=row["attempt"])
    elif row["attempt"] >= MAX_ATTEMPTS:
        row["status"] = "failed"
    else:
        row["status"] = "pending"
        retry_after[index] = time.monotonic() + RETRY_SECONDS * 2 ** (row["attempt"] - 1)
    record(row, "attempt_result", **outcome)

# Recover completed work if the server rebooted. A quota stop remains latched.
for row in rows:
    for path in sorted(attempt_dir(row).glob("attempt-*"), key=lambda p: int(p.name.split("-")[-1])):
        row["attempt"] = int(path.name.split("-")[-1])
        outcome = attempt_outcome(path)
        if outcome["success"]:
            row.update(status="success", successful_attempt=row["attempt"])
            break
        if evidence := detect_quota(path / "artifact", {}, True):
            write_json(latch, dict(at=now(), pr=row["pr"], round=row["round"], **evidence))
            row["status"] = state["status"] = "daily_quota"
            save()
            sys.exit(0)
        if row["attempt"] >= MAX_ATTEMPTS:
            row["status"] = "failed"
save()
first = {r["pr"]: r for r in rows if r["round"] == "R1"}
for wave in ("R1", "R2"):
    indexes = [i for i, r in enumerate(rows) if r["round"] == wave]
    for i in indexes:
        if wave == "R2" and first[rows[i]["pr"]]["status"] != "success":
            rows[i].update(status="blocked", reason="R1 has no successful attempt")
    while any(rows[i]["status"] in ("pending", "running") for i in indexes):
        changed = False
        for i, (proc, positions, path) in list(active.items()):
            done = proc.poll() is not None
            evidence = detect_quota(path / "artifact", positions, done)
            if evidence:
                culprit = rows[i]
                write_json(latch, dict(at=now(), pr=culprit["pr"], round=wave, attempt=culprit["attempt"], **evidence))
                state["status"] = "daily_quota"
                record(culprit, "daily_quota", evidence=evidence)
                for j, (other, _, folder) in active.items():
                    if other.poll() is None:
                        stop_container(batch, rows[j], rows[j]["attempt"])
                    outcome = attempt_outcome(folder, other.wait())
                    if folder.is_dir():
                        write_json(folder / "queue-outcome.json", outcome)
                    rows[j]["status"] = "daily_quota" if j == i else ("success" if outcome["success"] else "stopped")
                save()
                sys.exit(0)
            if done:
                outcome = attempt_outcome(path, proc.returncode)
                if path.is_dir():
                    write_json(path / "queue-outcome.json", outcome)
                finish(i, outcome)
                del active[i]
                changed = True
        for i in indexes:
            if len(active) == limit:
                break
            if rows[i]["status"] == "pending" and time.monotonic() >= retry_after.get(i, 0):
                launch(i)
                changed = True
        if changed:
            save()
        time.sleep(POLL_SECONDS)
state["status"] = "complete" if all(r["status"] == "success" for r in rows) else "incomplete"
save()
