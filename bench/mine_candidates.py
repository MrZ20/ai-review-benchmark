"""Candidate PR miner for expanding the vLLM Ascend AI Review benchmark.

Combines local git history (Reverts, Regression BugFixes, Clean Controls) with
GitHub GraphQL queries (human review threads + pre-fix commits, gray-release
ai-review telemetry) to emit a triaged candidate JSON for annotation.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import yaml

from .git_utils import diff_files, git, unified_diff

BOT_LOGINS = {
    "github-actions",
    "gemini-code-assist",
    "vllm-ascend-bot",
    "dependabot",
    "pre-commit-ci",
    "codecov",
    "ascend-ci-bot",
    "mergify",
    "copilot-pull-request-reviewer",
    "Copilot",
}


def is_bot(login: str | None) -> bool:
    if not login:
        return True
    low = login.lower()
    return login in BOT_LOGINS or low.endswith("[bot]") or low.endswith("-bot")


def resolve_domains(domains_cfg: list[dict[str, Any]], files: list[str]) -> list[str]:
    import fnmatch

    return [d["name"] for d in domains_cfg if any(fnmatch.fnmatch(f, p) for f in files for p in d["paths"])]


def mine_local_git(repo: Path, lookback_commits: int = 800) -> dict[str, Any]:
    """Scan local git history for Reverts, Regression BugFixes, and Recent PRs."""
    domains_cfg = yaml.safe_load((repo / ".github/agent-review/domains.yaml").read_text(encoding="utf-8"))["domains"]
    log_raw = git(repo, "log", "-n", str(lookback_commits), "--format=%H\t%cs\t%s").stdout

    commits = []
    pr_to_commit: dict[int, dict[str, Any]] = {}
    for line in log_raw.splitlines():
        sha, date, subject = line.split("\t", 2)
        m = re.search(r"\(#(\d+)\)\s*$", subject)
        pr_num = int(m.group(1)) if m else None
        rec = {"sha": sha, "date": date, "subject": subject, "pr": pr_num}
        commits.append(rec)
        if pr_num:
            pr_to_commit[pr_num] = rec

    reverts = []
    regression_fixes = []
    for c in commits:
        body = git(repo, "show", "-s", "--format=%B", c["sha"]).stdout
        nums = [int(x) for x in re.findall(r"#(\d+)", body)]
        ref_prs = [n for n in nums if n != c["pr"] and n in pr_to_commit]
        if not ref_prs:
            continue
        orig = pr_to_commit[ref_prs[0]]
        parent = git(repo, "rev-parse", f"{orig['sha']}^", check=False).stdout.strip()
        if not parent:
            continue
        files = diff_files(repo, parent, orig["sha"])
        diff_chars = len(unified_diff(repo, parent, orig["sha"]))
        entry = {
            "orig_pr": orig["pr"],
            "orig_base": parent,
            "orig_sha": orig["sha"],
            "orig_subject": orig["subject"],
            "followup_pr": c["pr"],
            "followup_sha": c["sha"],
            "followup_subject": c["subject"],
            "domains": resolve_domains(domains_cfg, files),
            "files": files,
            "diff_chars": diff_chars,
        }
        if re.search(r"\brevert\b", c["subject"], re.I):
            reverts.append(entry)
        elif re.search(r"\[bugfix\]|\[fix\]|\bfix\b", c["subject"], re.I):
            regression_fixes.append(entry)

    return {"reverts": reverts, "regression_fixes": regression_fixes}


def search_gray_release_prs(owner_repo: str) -> list[int]:
    """Query GitHub search API for PRs that have run ai-review."""
    found: set[int] = set()
    for q in (
        f"repo:{owner_repo} is:pr label:ai-review",
        f"repo:{owner_repo} is:pr label:ai-review-passed",
        f'repo:{owner_repo} is:pr "ai-review-orchestrator:v2"',
        f'repo:{owner_repo} is:pr "/ai-review-waive"',
    ):
        res = subprocess.run(
            ["gh", "api", "search/issues", "-X", "GET", "-f", f"q={q}", "-f", "per_page=50"],
            capture_output=True,
            text=True,
        )
        if res.returncode == 0 and res.stdout.strip():
            for item in json.loads(res.stdout).get("items", []):
                found.add(int(item["number"]))
        time.sleep(0.3)
    return sorted(found)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Mine historical PR candidates for the AI Review benchmark.")
    parser.add_argument("--repo", type=Path, required=True, help="Local vllm-ascend git repository.")
    parser.add_argument("--owner-repo", default="vllm-project/vllm-ascend")
    parser.add_argument("--lookback", type=int, default=800, help="Number of recent commits to scan locally.")
    parser.add_argument("--with-github", action="store_true", help="Also query GitHub via gh CLI for gray-release PRs.")
    parser.add_argument("--out", type=Path, required=True, help="Output JSON path.")
    args = parser.parse_args(argv)

    result = mine_local_git(args.repo.resolve(), lookback_commits=args.lookback)
    if args.with_github:
        result["gray_release_prs"] = search_gray_release_prs(args.owner_repo)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print(
        f"Mined {len(result['reverts'])} reverts, {len(result['regression_fixes'])} regression fixes"
        + (f", {len(result.get('gray_release_prs', []))} gray-release PRs" if args.with_github else "")
        + f" -> {args.out}",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
