"""Build disposable review inputs. Only the evaluator opens annotation files."""

from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

from .corpus import ROOT, RULE, Dataset, domains, dump, git


@dataclass
class Sources:
    repo: Path | None = None
    upstream: Path | None = None
    skills: Path | None = None
    fixtures: Path = ROOT


def checkout(repo: Path, revision: str, dest: Path) -> None:
    """Export an exact tree, without .git, working-tree edits, or later commits."""
    dest.mkdir(parents=True)
    with TemporaryDirectory() as tmp:
        env = {**os.environ, "GIT_INDEX_FILE": str(Path(tmp) / "index"), "GIT_WORK_TREE": str(dest.resolve())}
        subprocess.run(["git", "read-tree", revision], cwd=repo, env=env, check=True)
        subprocess.run(
            ["git", "checkout-index", "-a", "--prefix", str(dest.resolve()) + "/"],
            cwd=repo,
            env=env,
            check=True,
        )


def target_text(db: Dataset, rid: str) -> str:
    rule = db.rules[rid]
    page = (db.kb / rule.path).read_text()
    intro = page[: RULE.search(page).start()].split("\n## ")[0].strip()
    # Domain workflow links require several other checks in an ordinary PR.
    # A single-rule task has only the referenced bullet and its exclusions.
    if rule.domain in {"replay-ssm", "speculative-decoding", "speculative-decoding-common"}:
        intro = page.splitlines()[0]
    if rule.domain == "rl":
        # The full rollout workflow also delegates to L0/L1 and writes a
        # separate coverage record. Neither is part of a single-rule task.
        intro = intro.split("\n\nUse [L0]")[0] + (
            "\n\nTrace the rollout to its consumer. Cite the decisive call order, state or assertion "
            "in the finding evidence. Distinguish pre-existing behavior from the PR's changes."
        )
    if rule.domain == "doc-quality":
        return page
    parts = [intro, rule.text]
    if "## Evidence bar & Do Not Report" in page:
        parts.append(page[page.index("## Evidence bar & Do Not Report") :].strip())
    return "\n\n".join(parts).replace("../../../../docs/", "../head/docs/") + "\n"


def prepare_policy(db: Dataset, info: dict, dest: Path, skills: Path | None):
    active = set(info["domains"])
    if target := info["target_rule"]:
        dest.mkdir()
        text = target_text(db, target)
        (dest / "target.md").write_text(text)
    else:
        shutil.copytree(db.kb, dest)
        # These guides were linked relative to .github/agent-review in the source tree.
        for checklist in (dest / "L2").glob("*/checklist.md"):
            text = checklist.read_text()
            if "../../../../docs/" in text:
                checklist.write_text(text.replace("../../../../docs/", "../../../head/docs/"))
    for domain in active.intersection(db.lock["skill_dirs"]):
        if not skills:
            raise ValueError(
                f"{domain} requires --skills <doc-quality repository> at {db.lock['skills_sha']}"
            )
        prefix = db.lock["skill_dirs"][domain]
        revision = f"{db.lock['skills_sha']}:{prefix}"
        # Relative upstream/ references are resolved from the active checklist.
        location = dest if target else dest / "L2" / domain
        checkout(skills, revision, location / "upstream")


def diff(repo, base, head, fixture=False, paths=()):
    data = git(
        repo,
        "diff",
        "--binary",
        "--no-color",
        "--no-ext-diff",
        "--no-textconv",
        "--find-renames",
        base,
        head,
        "--",
        *paths,
    )
    if fixture:
        data = data.replace(b".github/fixture-workflows/", b".github/workflows/")
    return data


def seed_history(case: dict) -> dict:
    """Project the first review only. Exclude all fix outcomes and hidden annotations."""
    findings = []
    for defect in case["defects"]:
        findings.append(
            {
                k: defect.get(k)
                for k in ("id", "path", "line", "description", "evidence", "suggestion", "severity", "rule")
            }
        )
    return {"findings": findings, "comments": case["followup"].get("comments", [])}


def prepare(
    db: Dataset, suite: str, case: dict, sources: Sources, dest: Path, *, round_no=1, history=None
) -> dict:
    """Prepare a standalone task with no benchmark keys, expected verdicts, or fix commits."""
    ut = suite == "ut"
    repo = sources.fixtures if ut else sources.repo
    if not repo or not sources.upstream:
        raise ValueError("Supply --upstream for both suites and --repo for E2E")
    snapshot = case if round_no == 1 else case["followup"]
    base = db.config["ut"]["base_sha"] if ut else snapshot["base_sha"]
    head = snapshot["head_sha"]
    upstream = db.config["ut"]["upstream_sha"] if ut else snapshot["upstream_sha"]
    paths = snapshot["paths"]
    title = snapshot.get("title", case["title"])
    body = snapshot.get("body", case.get("body", ""))
    if "commit_metadata" in snapshot:
        # The curated list is independent of local shallow boundaries. Preserve
        # the subject and DCO signal without publishing author email addresses.
        commits = [
            c["subject"] + ("\n\nSigned-off-by: Contributor <review@example.invalid>" if c["signed"] else "")
            for c in snapshot["commit_metadata"]
        ]
    else:
        commits = snapshot.get("commits") or git(
            repo, "log", "--no-merges", "--format=%B%x00", f"{base}..{head}"
        ).decode().strip("\0\n").split("\0\n")
    # UT keys are generated from fixture names, some of which encode polarity.
    # Keep those keys in the runner. Only a PR-specific fragment needs its original number.
    number = case["pr_number"]
    if ut and f"release_notes/fragments/{number}.yaml" not in paths:
        number = 100000 + int(head[:8], 16) % 900000
    info = {
        "id": f"review-{head[:12]}" if ut else case["id"],
        "suite": suite,
        "round": round_no,
        "pr": {"number": number, "title": title, "body": body, "commits": commits},
        "target_rule": case["rule"] if ut else None,
        "clause": case.get("clause"),
        "base_sha": base,
        "head_sha": head,
        "upstream_sha": upstream,
        "paths": paths,
        "domains": [db.rules[case["rule"]].domain] if ut else domains(db.kb, paths),
        "policy_sha": db.lock["source_sha"],
        "skills_sha": db.lock["skills_sha"],
    }
    if "commit_metadata" in snapshot:
        info["pr"]["commit_oids"] = [c["sha"] for c in snapshot["commit_metadata"]]
    dest.mkdir(parents=True, exist_ok=True)
    if round_no == 2:
        info["previous_pr"] = {"title": case["title"], "body": case.get("body", "")}
        info.update({f"previous_{k}": case[k] for k in ("head_sha", "base_sha", "upstream_sha")})
        if history is None:
            history = seed_history(case)
        (dest / "previous.diff").write_bytes(diff(repo, case["base_sha"], case["head_sha"]))
        touched = sorted(set(case["paths"]) | set(paths))
        (dest / "changes.diff").write_bytes(diff(repo, case["head_sha"], head, paths=touched))
        if case["base_sha"] != base:
            (dest / "base.diff").write_bytes(diff(repo, case["base_sha"], base, paths=touched))
    prepare_policy(db, info, dest / "rules", sources.skills)
    (dest / "diff.patch").write_bytes(diff(repo, base, head, ut))
    for name, revision in (("base", base), ("head", head)):
        root = dest / name
        checkout(repo, revision, root)
        if ut:
            if not any(path.startswith(".github/agent-review/") for path in paths):
                shutil.rmtree(root / ".github/agent-review")
            # These workflows must remain inert on GitHub, including in PRs about CI.
            inert = root / ".github/fixture-workflows"
            shutil.copytree(inert, root / ".github/workflows", dirs_exist_ok=True)
            shutil.rmtree(inert)
    checkout(sources.upstream, upstream, dest / "vllm")
    if release := snapshot.get("release_sha"):
        info["release_sha"] = release
        for label in ("release_tag", "repo_release_tag", "release_basis"):
            if label in snapshot:
                info[label] = snapshot[label]
        checkout(sources.upstream, release, dest / "vllm-release")
    dump(dest / "input.json", info)
    dump(dest / "history.json", history or {"findings": [], "comments": []})
    return info
