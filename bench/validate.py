"""Cross-check the corpus and, optionally, local pinned Git objects."""

from __future__ import annotations

from collections import Counter

from .adjudication import LEVELS
from .bundle import Sources
from .corpus import Dataset, git, policy_hash


def check_e2e(db: Dataset, sources: Sources, *, verify_git=False):
    cases = db.cases("e2e")
    if not cases:
        raise ValueError("No historical PRs")
    summary = Counter()
    domains = Counter()
    rules = Counter()
    levels = Counter()
    for c in cases.values():
        uid = c["id"]
        summary["cases"] += 1
        domains[c["domain"]] += 1
        if not c["defects"]:
            summary["controls"] += 1
        if any(g["severity"] == "MUST-FIX" for g in c["defects"]):
            summary["blocking"] += 1
        if "followup" in c:
            summary["followups"] += 1
            updates = c["followup"]["updates"]
            if Counter(u["id"] for u in updates) != Counter(g["id"] for g in c["defects"]):
                raise ValueError(f"{uid}: incomplete follow-up annotations")
            for u in updates:
                if u["status"] not in {"open", "resolved"} or not u["reason"]:
                    raise ValueError(f"{uid}: missing follow-up evidence")
                summary[u["status"]] += 1
        seen = set()
        for snapshot in [c, c["followup"]] if "followup" in c else [c]:
            for issue in snapshot["defects"]:
                if issue["rule"] not in db.rules or issue["id"] in seen or issue["severity"] not in LEVELS:
                    raise ValueError(f"{uid}: unexpected defect ID, rule or severity {issue}")
                if not all(issue[k] for k in ("description", "evidence", "suggestion", "path")):
                    raise ValueError(f"{uid}: incomplete finding")
                seen.add(issue["id"])
                rules[issue["rule"]] += 1
                levels[issue["severity"]] += 1
            if verify_git:
                base, head = snapshot["base_sha"], snapshot["head_sha"]
                paths = (
                    git(sources.repo, "diff", "--name-only", "--find-renames", "-z", base, head)
                    .decode()
                    .strip("\0")
                    .split("\0")
                )
                if sorted(paths) != sorted(snapshot["paths"]):
                    raise ValueError(f"{uid}: snapshot paths no longer match")
                upstream = (
                    git(sources.repo, "show", f"{head}:.github/vllm-main-verified.commit").decode().strip()
                )
                if upstream != snapshot["upstream_sha"]:
                    raise ValueError(f"{uid}: wrong vLLM pin")
                git(sources.upstream, "cat-file", "-e", f"{upstream}^{{commit}}")
    return {**summary, "domains": domains, "severity": levels, "coverage": rules}


def validate(db: Dataset, suite: str, sources: Sources, *, verify_git=False, published=False):
    if policy_hash(db.kb) != db.lock["policy_hash"]:
        raise ValueError("Rule file contents and lock differ")
    out = {}
    if suite != "e2e":
        out["ut"] = db.check_ut(published=published)
        if verify_git:
            from scripts.check_ut import check

            check(sources.fixtures, db=db, source_repo=sources.repo)
    if suite != "ut":
        out["e2e"] = check_e2e(db, sources, verify_git=verify_git)
    return out
