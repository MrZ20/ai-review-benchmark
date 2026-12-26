"""Replay a benchmark follow-up on the state published by this run's first round."""
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

first, inputs, records, replay_pull = map(Path, sys.argv[1:])
attempts = sorted(first.glob("attempt-*"), key=lambda p: int(p.name.split("-")[-1]), reverse=True)
for attempt in attempts:
    status = json.loads((attempt / "status.json").read_text())
    if status["review_exit"] == status["redact_exit"] == 0:
        break
else:
    sys.exit("R2 needs a successful R1 from this batch")
state = json.loads((attempt / "github-state.json").read_text())
pull = json.loads((inputs / "pull.json").read_text())
developer_reply = (inputs / "reply.txt").read_text().strip()
# Fixtures provide a single PR-wide message and no review-thread anchor.
# Keep its exact text available in the PR description, including when R1 found zero issues.
if developer_reply:
    pull["body"] = (pull["body"] or "") + "\n\n### Developer follow-up\n\n" + developer_reply
replay_pull.write_text(json.dumps(pull, ensure_ascii=False))
now = datetime.now(timezone.utc).isoformat()
actor = {"id": 2, "login": "MrZ20", "type": "User"}
number = pull["number"]
comment_id = max([99] + [c["id"] for c in state["issue"]]) + 1
command = {"body": "/ai-review", "id": comment_id, "user": actor, "created_at": now, "updated_at": now,
           "html_url": f"https://local.invalid/pull/{number}#issuecomment-{comment_id}"}
state["issue"].append(command)
(records / "github-state.json").write_text(json.dumps(state, ensure_ascii=False))
event = {"action": "created", "issue": {"number": number, "pull_request": {"url": f"https://local.invalid/pulls/{number}"}},
         "comment": command, "sender": actor}
(records / "event.json").write_text(json.dumps(event))
(records / "followup-source.json").write_text(json.dumps({"r1_attempt": attempt.name, "developer_reply": developer_reply,
    "placement": "PR description (unanchored fixture); separate /ai-review trigger"}, ensure_ascii=False))
