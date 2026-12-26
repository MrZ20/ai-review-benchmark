"""Small deterministic reviewer for the commit-format UT, with no benchmark imports."""

import json
import os
from pathlib import Path

import regex as re

request = json.loads(Path(os.environ["BENCH_INPUT"]).read_text())
if request["target_rule"] != "L1#commit-format":
    raise SystemExit("This example evaluates only L1#commit-format")

pr = request["pr"]
tags = re.findall(
    r"\[(BugFix|Performance|Test|CI|Feature|Doc|Misc|Community|Refactor|Revert)\]", pr["title"], re.I
)
problems = []
if len(tags) != 1:
    problems.append(
        ("PR title needs exactly one change-type tag", pr["title"], "Use one type and optional module tags.")
    )
for commit in pr["commits"]:
    subject = commit.splitlines()[0]
    if not re.match(r"^(feat|fix|perf|refactor|test|docs|chore)(\([^)]+\))?!?: .", subject):
        problems.append(
            ("Unsupported commit type", subject, "Use a Conventional Commits type allowed by the repository.")
        )
    if not re.search(r"^Signed-off-by: .+ <[^>]+>$", commit, re.M):
        problems.append(
            (
                "Missing DCO sign-off",
                f"No sign-off in {subject!r}.",
                "Sign off the commit using git commit -s.",
            )
        )

result = {"findings": [], "updates": []}
for i, (description, evidence, suggestion) in enumerate(problems, 1):
    result["findings"].append(
        {
            "id": f"F{i}",
            "path": request["paths"][0],
            "line": None,
            "rule": request["target_rule"],
            "severity": "MUST-FIX",
            "description": description,
            "evidence": evidence,
            "suggestion": suggestion,
        }
    )
Path(os.environ["BENCH_RESULT"]).write_text(json.dumps(result))
