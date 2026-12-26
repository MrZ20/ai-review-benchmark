"""Replay vllm-ascend's trusted three-stage reviewer against an offline E2E bundle.

The pinned workflow image supplies git, difft 0.72.0, regex, PyYAML, tree-sitter
0.24.0, tree-sitter-python 0.23.6, Node >=24.9 and @deepseek-ai/dsh 0.2.2-rc.5.
Its default search uses serena-agent 2.1.0 and pyright 1.1.403. Set
AI_REVIEW_CODE_SEARCH=none to omit those two services. A live model run needs
AI_REVIEW_API, AI_REVIEW_KEY and AI_REVIEW_MODEL (or the model argument).
Only the model gateway is needed online. GitHub and GitCode are never contacted.
"""

from __future__ import annotations

import importlib.util
import os
import shutil
from contextlib import redirect_stderr, redirect_stdout
from hashlib import sha256
from pathlib import Path

from .bundle import checkout
from .corpus import digest, dump, load


def freeze_runtime(runtime: Path, dest: Path) -> dict:
    """Freeze and fingerprint the files actually used by the trusted workflow."""
    files = [runtime / "AGENTS.md", runtime / ".github/workflows/scripts/ai_review.py"]
    files.extend(p for p in (runtime / ".github/agent-review/prompts").rglob("*") if p.is_file())
    hashes = {}
    for source in sorted(files):
        relative = source.relative_to(runtime)
        target = dest / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        data = source.read_bytes()
        target.write_bytes(data)
        hashes[relative.as_posix()] = sha256(data).hexdigest()
    return {"sha256": digest(hashes), "files": hashes}


def _runtime(runtime: Path, bundle: Path, model: str | None):
    # The workflow embeds __file__ in agent validation commands. Keep that path
    # inside the disposable workspace, away from the evaluator and Git history.
    script = bundle / "ai_review.py"
    shutil.copyfile(runtime / ".github/workflows/scripts/ai_review.py", script)
    spec = importlib.util.spec_from_file_location("_ascend_review", script)
    review = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(review)

    if model:
        run = review.run_agent

        def run_agent(*args, **kwargs):
            kwargs["model_override"] = model
            return run(*args, **kwargs)

        review.run_agent = run_agent
    return review


def _snapshot(review, repo: Path, info: dict, *, previous=False) -> dict:
    prefix = "previous_" if previous else ""
    head, base = info[prefix + "head_sha"], info[prefix + "base_sha"]
    pr = info[prefix + "pr"]
    return {
        "pr_base": base,
        "repo_base": base,
        "pr_head": head,
        "head_tree": review.git(repo, "rev-parse", f"{head}^{{tree}}").strip(),
        "upstream": info[prefix + "upstream_sha"],
        "pr_text": sha256(f"{pr['title']}\n{pr['body'] or ''}".encode()).hexdigest(),
        "knowledge_base_revision": info["policy_sha"],
        "doc_rule_revision": info["skills_sha"],
    }


def _interactions(review, info: dict, history: dict, previous: dict | None) -> dict:
    state = review.empty_state()
    state["round_total"] = info["round"] - 1
    if previous:
        state["last_review"] = {"snapshot": previous}
    for finding in history["findings"]:
        state["findings"].append(
            dict(
                finding,
                status="open",
                title=finding["description"],
                body=finding["evidence"],
                comment_id=finding["id"],
                created_round=1,
                head=info["previous_head_sha"],
            )
        )
    # Feed the workflow its ordinary GitHub thread shape. Synthetic comment IDs
    # are strings, so keep the supplied order even when they run past C9.
    threads = [
        {
            "id": i,
            "in_reply_to_id": comment["finding_id"],
            "body": comment["body"],
            "user": {"type": "User", "login": comment["author"], "id": i},
            "html_url": "#" + comment["id"],
            "created_at": None,
        }
        for i, comment in enumerate(history["comments"], 1)
        if comment.get("finding_id")
    ]
    focus = [c for c in history["comments"] if not c.get("finding_id")]
    note = None
    if focus:
        note = {
            "actor": focus[0]["author"],
            "url": "#" + focus[0]["id"],
            "body": "\n\n".join(f"@{c['author']}: {c['body']}" for c in focus),
        }
    interactions = review.collect_interactions(state, threads, bot_id=0, operator_note=note)
    for finding in interactions["findings"]:
        for item in finding["thread"]:
            item["id"] = history["comments"][item["id"] - 1]["id"]
            item["key"] = "review:" + item["id"]
    return interactions


def _context(review, bundle: Path, data: Path, repo: Path, runtime: Path, info: dict):
    """Replace the online snapshot collector. Retain the workflow's diff and scope logic."""
    kb = bundle / "rules"
    shutil.copytree(runtime / ".github/agent-review/prompts", kb / "prompts", dirs_exist_ok=True)
    shutil.copyfile(runtime / "AGENTS.md", kb / "context/AGENTS.md")
    registry = load(kb / "domains.yaml")["domains"]
    if "release_sha" in info:
        release = bundle / "sources/head/vllm-release"
        release.parent.mkdir(parents=True, exist_ok=True)
        (bundle / "vllm-release").rename(release)
        with (kb / "prompts/common_rules.md").open("a") as prompt:
            prompt.write(
                "\nCompatibility release: inspect `vllm-release/` when checking supported versions.\n"
            )
    current = _snapshot(review, repo, info)
    previous = _snapshot(review, repo, info, previous=True) if info["round"] == 2 else None
    interactions = _interactions(review, info, load(bundle / "history.json"), previous)
    dump(data / "interactions.json", interactions)

    sources = bundle / "sources"
    repository = {
        "sources_root": str(sources),
        "head_root": str(sources / "head"),
        "last_worktree": None,
        "last_upstream_path": None,
        "release_upstream_path": str(sources / "head/vllm-release") if "release_sha" in info else None,
    }
    gaps = []
    for name in ("head", "base", "last") if previous else ("head", "base"):
        folder = sources / name
        folder.mkdir(parents=True, exist_ok=True)
        ascend, upstream = folder / "vllm-ascend", folder / "vllm"
        if name == "last":
            checkout(repo, previous["pr_head"], ascend)
        else:
            # Keep the actual files inside the search workspace for Serena and
            # Pyright. Both trees are temporary exports without Git metadata.
            (bundle / name).rename(ascend)
        repository[name + "_worktree"] = str(ascend)
        key = "upstream_path" if name == "head" else name + "_upstream_path"
        if name == "head":
            # Preserve relative guide links in the standalone checklists.
            (bundle / "head").symlink_to(ascend, target_is_directory=True)
            (bundle / "vllm").rename(upstream)
            repository[key] = str(upstream)
        elif name == "last" and previous["upstream"] != current["upstream"]:
            gaps.append("The previous round used another upstream revision. Its vLLM tree is unavailable.")
        else:
            upstream.symlink_to(sources / "head/vllm", target_is_directory=True)
            repository[key] = str(upstream)

    def artifacts(name, base):
        return review.diff_artifacts(repo, data, name, base, current["pr_head"], registry, gaps)

    pr = artifacts("pr", current["pr_base"])
    pin = "vllm-main-verified.commit"
    base_pin = review.read_upstream_pin(repo, current["pr_base"], pin)
    if base_pin and base_pin != review.read_upstream_pin(repo, current["pr_head"], pin):
        pr["stats"]["upstream_pin_changed"] = True
        (sources / "base/vllm").unlink()
        repository["base_upstream_path"] = None
        gaps.append("The PR changes the upstream pin. Only the head vLLM snapshot is available.")
    code = {"pr": pr, "round": None, "baseline": None}
    comparison = {"strategy": "initial", "exact_round_delta_available": False}
    changed = None
    if previous:
        for key in ("repo_base", "pr_base", "pr_head", "head_tree", "pr_text", "upstream"):
            comparison[key + "_changed"] = current[key] != previous[key]
        if comparison["pr_base_changed"]:
            comparison["strategy"] = "baseline_changed"
            code["baseline"], changed = review.compare_rebased_pr(
                repo, data, previous, current, pr["changed_files"]
            )
        else:
            comparison["strategy"] = "direct" if comparison["head_tree_changed"] else "unchanged"
            comparison["exact_round_delta_available"] = True
            code["round"] = artifacts("round", previous["pr_head"])
            changed = code["round"]["changed_files"]

    pr_info = info["pr"]
    manifest = {
        "review": {
            "pr_number": pr_info["number"],
            "title": pr_info["title"],
            "description": pr_info["body"],
            "round": info["round"],
            "commits": pr_info["commits"],
            "commit_oids": pr_info.get("commit_oids", []),
        },
        "repository": repository,
        "snapshots": {"current": current, "previous": previous, "release": info.get("release_sha")},
        "comparison": comparison,
        "compatibility": {
            k: info[k] for k in ("release_tag", "repo_release_tag", "release_basis") if k in info
        },
        "code": code,
        "required_paths": review.required_review_paths(pr["changed_files"], changed),
        "knowledge_base": {
            "path": str(kb),
            "architecture": "context/architecture.md",
            "matched_domains": sorted({d for f in pr["changed_files"] for d in f["domains"]}),
            "rule_index": review.index_checklists(kb),
        },
        "interaction": {
            "path": "interactions.json",
            "required_finding_ids": interactions["required_finding_ids"],
            "pending_comment_keys": [
                c["key"] for f in interactions["findings"] for c in f["pending_comments"]
            ],
        },
        "context_gaps": gaps,
    }
    dump(data / "manifest.json", manifest)
    return manifest, interactions


def _normalize(result: dict, metrics: dict, interactions: dict) -> dict:
    findings = []
    used = {f["id"] for f in interactions["findings"]}
    serial = len(used)
    for item in result["findings"]:
        serial += 1
        while f"F{serial:03d}" in used:
            serial += 1
        findings.append(
            {
                "id": f"F{serial:03d}",
                "description": item["title"],
                "evidence": item["body"],
                **{k: item[k] for k in ("path", "line", "suggestion", "severity", "rule")},
            }
        )
    return {
        "findings": findings,
        "updates": [
            {"id": u["id"], "status": u["status"], "reason": u["evidence"]} for u in result["updates"]
        ],
        "usage": metrics["tokens"],
        "diagnostics": {"mode": metrics["mode"], "groups": metrics["groups"], "summary": result["summary"]},
    }


def execute(bundle: Path, output: Path, *, runtime: Path, repo: Path, model: str | None = None) -> None:
    """Review one isolated E2E round without running authorization or publication."""
    bundle = bundle.resolve()
    info = load(bundle / "input.json")
    if info["suite"] != "e2e":
        raise ValueError("The Ascend workflow needs an E2E bundle with the full rule catalog.")
    review = _runtime(runtime, bundle, model)
    run = bundle / "review"
    run.mkdir()
    output.mkdir(parents=True, exist_ok=True)
    logs = output / "ascend"

    # Scope acknowledgement is the only GitHub side effect in run_stages.
    def record_feedback(*args, focus):
        dump(run / "scope-reply.json", {"focus": focus})

    review.command_feedback = record_feedback
    try:
        with (run / "review.log").open("w") as log, redirect_stdout(log), redirect_stderr(log):
            manifest, interactions = _context(review, bundle, run / "data", repo, runtime, info)
            review.run_stages(None, None, info["head_sha"], "", manifest, interactions, run)
    finally:
        review.redact_artifact(run, os.getenv("AI_REVIEW_KEY", "").encode())
        shutil.move(run, logs)
    result = _normalize(load(logs / "result.json"), load(logs / "metrics.json"), interactions)
    dump(output / "result.json", result)
