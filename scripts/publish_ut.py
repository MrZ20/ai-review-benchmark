"""Publish or verify the synthetic PRs in the dedicated benchmark repository."""

import argparse
import json
import subprocess
import time
from collections import deque
from datetime import datetime

import yaml

from .build_ut import BRANCH, DATA

HOST = "MrZ20/ai-review-benchmark"
INDEX = DATA / "ut/pulls.json"
# Leave room under GitHub's general limit of 500 content creations per hour
# for other activity on this account. Only one creation can be in flight.
HOURLY_BUDGET = 480


def existing():
    data = subprocess.check_output(
        [
            "gh",
            "api",
            "--paginate",
            f"repos/{HOST}/pulls?base={BRANCH}&state=all&per_page=100",
            "--jq",
            ".[] | {number, branch:.head.ref, sha:.head.sha, base:.base.sha, state, draft, merged_at, created_at}",
        ]
    )
    return {p["branch"]: p for p in map(json.loads, data.splitlines())}


def created_at(pr):
    return datetime.fromisoformat(pr["created_at"].replace("Z", "+00:00")).timestamp()


def wait_for_slot(recent):
    now = time.time()
    while recent and recent[0] <= now - 3600:
        recent.popleft()
    if len(recent) >= HOURLY_BUDGET:
        delay = recent[-HOURLY_BUDGET] + 3601 - now
        print(f"Waiting {delay:.1f}s for the next hourly slot.", flush=True)
        time.sleep(delay)


def run(publish, limit):
    base = yaml.safe_load((DATA / "dataset.yaml").read_text())["ut"]["base_sha"]
    remote = existing()
    pulls = {}
    todo = []
    for path in sorted((DATA / "ut").rglob("*.yaml")):
        for case in yaml.safe_load(path.read_text())["cases"]:
            uid = case["id"]
            branch = "case/" + uid
            if branch in remote:
                pr = remote[branch]
                if pr["base"] != base or pr["sha"] != case["head_sha"] or pr["merged_at"] or not pr["draft"]:
                    raise ValueError(f"PR #{pr['number']} no longer matches {uid}")
                pulls[uid] = pr["number"]
            else:
                todo.append(case)
    print("Verified", len(pulls), "existing PRs.", len(todo), "unpublished.")
    if not publish:
        if todo:
            raise SystemExit(1)
        if json.loads(INDEX.read_text()) != pulls:
            raise ValueError("Local PR index differs from remote")
        return
    INDEX.write_text(json.dumps(pulls, indent=2, sort_keys=True) + "\n")
    recent = deque(sorted(created_at(pr) for pr in remote.values()))
    for case in todo[:limit]:
        wait_for_slot(recent)
        uid = case["id"]
        description = case["body"] or case["title"].split("] ")[-1]
        body = description + "\n\n---\nSynthetic review fixture for this repository. Keep unmerged."
        data = dict(title=case["title"], body=body, head="case/" + uid, base=BRANCH, draft=True)
        response = subprocess.check_output(
            ["gh", "api", f"repos/{HOST}/pulls", "--input", "-"], input=json.dumps(data).encode()
        )
        pr = json.loads(response)
        if pr["head"]["sha"] != case["head_sha"] or pr["base"]["sha"] != base:
            raise ValueError(f"Unexpected snapshot at {pr['html_url']}")
        pulls[uid] = pr["number"]
        INDEX.write_text(json.dumps(pulls, indent=2, sort_keys=True) + "\n")
        print(len(pulls), uid, pr["html_url"], flush=True)
        recent.append(created_at(pr))
        time.sleep(1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--publish", action="store_true", help="Create draft PRs for pushed case refs")
    parser.add_argument("--limit", type=int)
    args = parser.parse_args()
    run(args.publish, args.limit)
