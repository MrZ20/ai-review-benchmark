"""Single-PR benchmark queue. Each attempt is owned and archived by run-attempt.sh."""

import argparse
from datetime import datetime, timezone
import fcntl
import json
from pathlib import Path
import re
import subprocess
import sys
import time


POLL_SECONDS = 2
RETRY_SECONDS = 60
MAX_ATTEMPTS = 3


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def write_json(path, value):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")
    tmp.replace(path)


def read_json(path):
    return json.loads(path.read_text())


def is_daily_limit(failure):
    """Only classify a provider failure carrying both an exhausted limit and a daily window."""
    if isinstance(failure, dict):
        parts = [failure.get(k) for k in ("code", "message", "type", "period", "interval", "window")]
        reason = " ".join(str(p) for p in parts if p is not None)
        nested = failure.get("error")
        if isinstance(nested, dict) and is_daily_limit(nested):
            return True
    else:
        reason = str(failure)
    reason = re.sub(r"([a-z])([A-Z])", r"\1 \2", reason).replace("_", " ").replace("-", " ").lower()
    day = re.search(r"\b(daily|per day|a day|this day|today|for the day|rpd|tpd|day(?:'s)? (?:budget|cap|limit|quota))\b|"
                    r"\b24\s*(?:h|hrs?|hours?)\b|每日|每天|当日|单日|当天|今日|日配额|日限额|日额度|日调用|日用量|"
                    r"日请求|日令牌|日上限", reason)
    exhausted = re.search(r"exceed|exhaust|reached|deplet|used up|used (?:all|100\s*%)|insufficient|no (?:more )?(?:quota|requests?|tokens?) (?:left|remaining)|"
                          r"too many|quota.?limit|超出|超过|耗尽|用尽|用完|达到|已达|超限|触发|不足|已满", reason)
    return bool(day and exhausted)


def error_fields(event):
    """Extract only headless/DSH provider failure fields. Model text and tool output are not errors."""
    kind = event.get("type")
    if kind == "error":
        yield event.get("message") or event.get("error")
    if kind == "final":
        reason = event.get("reason") or {}
        if reason.get("kind") == "error":
            yield reason.get("error")
    data = event.get("data") or {}
    if kind == "turn/end":
        reason = data.get("reason", {})
        if reason.get("kind") == "error":
            yield reason.get("error")
    if kind == "llm/retry":
        yield data.get("failure")
    if kind == "assistant/attempt":
        for record in data["stream"]:
            chunk = record.get("chunk") or {}
            reason = chunk.get("reason") or {}
            if chunk.get("type") == "finish" and reason.get("kind") == "error":
                yield reason.get("failure")


def detect_quota(artifact, positions, finished):
    """Tail typed events from the primary and native child sessions without printing event content."""
    paths = list(artifact.glob("*/events.jsonl"))
    paths.extend(artifact.glob("*/sessions/**/session.v4.jsonl"))
    for path in paths:
        with path.open("rb") as stream:
            stream.seek(positions.get(path, 0))
            while line := stream.readline():
                if not finished and not line.endswith(b"\n"):
                    break
                positions[path] = stream.tell()
                # Most bytes describe prompts, reasoning and tool results.
                if not any(k in line for k in (b'"error"', b'"llm/retry"', b'"assistant/attempt"')):
                    continue
                try:
                    event = json.loads(line)
                except (ValueError, UnicodeDecodeError):
                    # An interrupted final write is archived verbatim by the harness.
                    continue
                if any(is_daily_limit(field) for field in error_fields(event) if field):
                    return {"source": str(path.relative_to(artifact)), "event": event["type"],
                            "seq": event.get("seq"), "byte_end": stream.tell()}
    return None


def stop_container(batch, row, number):
    name = f"{batch.name}-pr-{row['pr']}-{row['round']}-a{number}"
    # Signal only the benchmark container. The supervising shell must finish redaction and write status.json.
    subprocess.run(["docker", "stop", "--time", "5", name], stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL, check=False)


def main(batch, retry_failed):
    jobs = batch / "jobs"
    plan = read_json(jobs / "plan.json")
    lock = (jobs / "queue.lock").open("a")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print("A queue or its active harness still owns this batch", flush=True)
        return 3

    latch = jobs / "daily-quota.json"
    state_path = jobs / "state.json"
    if latch.exists():
        old = read_json(state_path) if state_path.exists() else {}
        old.update(status="daily_quota", updated_at=now(), quota=read_json(latch))
        write_json(state_path, old)
        return 0

    rows = [{"pr": int(p["pr"]), "round": p["round"], "status": "pending"} for p in plan]
    state = {"status": "running", "started_at": now(), "concurrency": 1, "jobs": rows}

    def save():
        state["updated_at"] = now()
        state["counts"] = {s: sum(row["status"] == s for row in rows)
                           for s in ("pending", "running", "success", "failed", "blocked", "daily_quota")}
        write_json(state_path, state)

    def event(row, status, **extra):
        item = {"at": now(), "pr": row["pr"], "round": row["round"], "event": status, **extra}
        with (jobs / "events.jsonl").open("a") as log:
            print(json.dumps(item, ensure_ascii=False), file=log)
        print(json.dumps(item, ensure_ascii=False), flush=True)

    def quota_stop(row, number, evidence):
        item = {"at": now(), "pr": row["pr"], "round": row["round"], "attempt": number, **evidence}
        write_json(latch, item)
        state.update(status="daily_quota", quota=item)
        row.update(status="daily_quota", attempt=number)
        save()
        event(row, "daily_quota", attempt=number, evidence=evidence)

    # Restore completed work before launching anything. Recover quota even after a crash before journaling it.
    for row in rows:
        root = batch / "runs" / str(row["pr"]) / row["round"]
        attempts = sorted(root.glob("attempt-*"), key=lambda p: int(p.name.split("-")[-1]))
        row["attempt"] = max((int(p.name.split("-")[-1]) for p in attempts), default=0)
        for path in attempts:
            number = int(path.name.split("-")[-1])
            stamp = path / "queue-outcome.json"
            if stamp.exists():
                outcome = read_json(stamp)
            else:
                evidence = detect_quota(path / "artifact", {}, True)
                if evidence:
                    quota_stop(row, number, evidence)
                    return 0
                outcome = attempt_outcome(path)
                write_json(stamp, outcome)
            if outcome["success"]:
                row.update(status="success", successful_attempt=number)
                break
        row["max_attempt"] = row["attempt"] + MAX_ATTEMPTS if retry_failed else MAX_ATTEMPTS
    save()

    for row in rows:
        if row["status"] == "success":
            continue
        if row["round"] == "R2" and not any(p["pr"] == row["pr"] and p["round"] == "R1"
                                           and p["status"] == "success" for p in rows):
            row.update(status="blocked", reason="R1 has no successful attempt")
            save()
            continue
        while row["attempt"] < row["max_attempt"]:
            number = row["attempt"] + 1
            path = batch / "runs" / str(row["pr"]) / row["round"] / f"attempt-{number}"
            row.update(status="running", attempt=number)
            event(row, "start", attempt=number)
            save()
            output = jobs / "launchers"
            output.mkdir(exist_ok=True)
            with (output / f"{row['pr']}-{row['round']}-a{number}.log").open("ab") as log:
                process = subprocess.Popen(["bash", str(batch / "harness/run-attempt.sh"), str(batch),
                                            str(row["pr"]), row["round"], str(number)], stdout=log,
                                           stderr=subprocess.STDOUT, pass_fds=(lock.fileno(),))
                positions = {}
                while True:
                    done = process.poll() is not None
                    evidence = detect_quota(path / "artifact", positions, done)
                    if evidence:
                        quota_stop(row, number, evidence)
                        if not done:
                            stop_container(batch, row, number)
                        process.wait()
                        return 0
                    if done:
                        break
                    time.sleep(POLL_SECONDS)
            outcome = attempt_outcome(path, process.returncode)
            if path.is_dir():
                write_json(path / "queue-outcome.json", outcome)
            event(row, "attempt_result", attempt=number, **outcome)
            if outcome["success"]:
                row.update(status="success", successful_attempt=number)
                break
            row.update(status="failed")
            save()
            if number < row["max_attempt"]:
                time.sleep(RETRY_SECONDS * 2 ** min(number - 1, 3))
        if row["status"] != "success":
            row["status"] = "failed"
        save()

    state["status"] = "complete" if all(p["status"] == "success" for p in rows) else "incomplete"
    save()
    return 0 if state["status"] == "complete" else 1


def attempt_outcome(path, returncode=None):
    result = {"success": False, "returncode": returncode}
    status = path / "status.json"
    if not status.exists():
        return {**result, "reason": "missing status.json"}
    try:
        data = read_json(status)
    except ValueError:
        return {**result, "reason": "incomplete status.json"}
    result.update(review_exit=data.get("review_exit"), redact_exit=data.get("redact_exit"))
    result["success"] = (returncode in (0, None) and result["review_exit"] == 0
                         and result["redact_exit"] == 0 and (path / "artifact/result.json").is_file()
                         and (path / "artifact/state.json").is_file()
                         and (path / "artifact/publication/summary.json").is_file()
                         and (path / "github-state.json").is_file())
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("batch", type=Path)
    parser.add_argument("--retry-failed", action="store_true",
                        help="After resolving a failure, give incomplete jobs a new set of attempts.")
    args = parser.parse_args()
    sys.exit(main(args.batch.resolve(), args.retry_failed))
