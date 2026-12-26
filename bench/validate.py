"""Cross-check the corpus and, optionally, local pinned Git objects."""

from __future__ import annotations

from collections import Counter

import regex as re

from .adjudication import LEVELS
from .bundle import Sources
from .corpus import Dataset, digest, domains, git, load, policy_hash


def check_e2e(db: Dataset, sources: Sources, *, verify_git=False):
    cases = db.cases("e2e")
    if not cases:
        raise ValueError("No historical PRs")
    summary = Counter()
    topics = Counter()
    matched = Counter()
    rules = Counter()
    levels = Counter()
    for c in cases.values():
        uid = c["id"]
        summary["cases"] += 1
        topics[c["domain"]] += 1
        matched.update(c["domains"])
        if not c["defects"]:
            summary["controls"] += 1
        if any(g["severity"] == "MUST-FIX" for g in c["defects"]):
            summary["blocking"] += 1
        if "followup" in c:
            summary["followups"] += 1
            followup = c["followup"]
            if followup["head_sha"] == c["head_sha"]:
                raise ValueError(f"{uid}: follow-up needs a different head")
            first_ids = {g["id"] for g in c["defects"]}
            for reply in followup.get("comments", []):
                if reply.get("finding_id") and reply["finding_id"] not in first_ids:
                    raise ValueError(f"{uid}: reply targets an unknown initial finding")
                summary["replies"] += 1
            summary["new_findings"] += len(followup["defects"])
            updates = followup["updates"]
            if Counter(u["id"] for u in updates) != Counter(g["id"] for g in c["defects"]):
                raise ValueError(f"{uid}: incomplete follow-up annotations")
            for u in updates:
                if u["status"] not in {"open", "resolved"} or not u["reason"]:
                    raise ValueError(f"{uid}: missing follow-up evidence")
                summary[u["status"]] += 1
        seen = set()
        for snapshot in [c, c["followup"]] if "followup" in c else [c]:
            if snapshot["domains"] != domains(db.kb, snapshot["paths"]):
                raise ValueError(f"{uid}: checklist routing changed")
            for issue in snapshot["defects"]:
                if issue["rule"] not in db.rules or issue["id"] in seen or issue["severity"] not in LEVELS:
                    raise ValueError(f"{uid}: unexpected defect ID, rule or severity {issue}")
                if not all(issue[k] for k in ("description", "evidence", "suggestion", "path")):
                    raise ValueError(f"{uid}: incomplete finding")
                if issue["path"] not in snapshot["paths"]:
                    raise ValueError(f"{uid}: anchor outside the PR for {issue['id']}")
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
                # In a zero-context diff every right-side hunk range is newly added.
                for issue in snapshot["defects"]:
                    if issue["line"] is None:
                        continue
                    patch = git(
                        sources.repo,
                        "diff",
                        "-U0",
                        "--no-color",
                        "--find-renames",
                        base,
                        head,
                        "--",
                        issue["path"],
                    )
                    hunks = re.findall(rb"^@@ -[0-9,]+ \+(\d+)(?:,(\d+))? @@", patch, re.M)
                    if not any(
                        int(start) <= issue["line"] < int(start) + int(length or 1) for start, length in hunks
                    ):
                        raise ValueError(f"{uid}: {issue['id']} must use an added line or a file anchor")
                upstream = (
                    git(sources.repo, "show", f"{head}:.github/vllm-main-verified.commit").decode().strip()
                )
                if upstream != snapshot["upstream_sha"]:
                    raise ValueError(f"{uid}: wrong vLLM pin")
                git(sources.upstream, "cat-file", "-e", f"{upstream}^{{commit}}")
                if release := snapshot.get("release_sha"):
                    git(sources.upstream, "cat-file", "-e", f"{release}^{{commit}}")
                if "repo_release_tag" in snapshot:
                    tag = (
                        git(sources.repo, "show", f"{head}:.github/vllm-release-tag.commit").decode().strip()
                    )
                    if tag != snapshot["repo_release_tag"]:
                        raise ValueError(f"{uid}: wrong vLLM release tag")
    return {**summary, "domains": topics, "routed_domains": matched, "severity": levels, "coverage": rules}


def check_release(db: Dataset):
    """Check the public selection ledger, three reviews, and frozen labels."""
    root = db.root.parents[1] / "audit" / ("v" + str(db.config["version"]).split(".")[0])
    release = load(root / "release.json")
    ledger = load(root / "selection.json")
    if release["selection_sha"] != digest(ledger):
        raise ValueError("Selection ledger changed")
    for suite in ("ut", "e2e"):
        if release[suite] != db.fingerprint(suite):
            raise ValueError(f"Released {suite} fingerprint differs from local data")
    cases = db.cases("e2e")
    counts = Counter()
    for row in ledger["candidates"]:
        counts[row["status"]] += 1
        if row["status"] == "screened_out":
            continue
        uid = f"pr-{row['pr']}"
        record = load(root / "cases" / (uid + ".json"))
        if digest(record) != row["audit"] or set(record["reviews"]) != set(ledger["reviewers"]):
            raise ValueError(f"{uid}: incomplete cleaning record")
        if row["status"] == "selected" and row["case"] != digest(cases.pop(uid)):
            raise ValueError(f"{uid}: released labels changed")
    if cases:
        raise ValueError(f"Cases missing from selection ledger: {sorted(cases)}")
    return counts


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
    if published and suite == "all":
        out["audit"] = check_release(db)
    return out
