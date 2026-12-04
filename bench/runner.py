"""Offline replay runner that reuses vllm-ascend's production ai_review.py logic."""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import shlex
import signal
import subprocess
import sys
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any

from .git_utils import diff_files, ensure_commit, snapshot_workspace, unified_diff
from .schema import BenchmarkCase, load_dataset


def load_ai_review_module(repo: Path):
    """Dynamically load .github/workflows/scripts/ai_review.py from the target repo."""
    script_path = repo / ".github/workflows/scripts/ai_review.py"
    if not script_path.exists():
        raise FileNotFoundError(f"ai_review.py not found at {script_path}")
    spec = importlib.util.spec_from_file_location("vllm_ascend_ai_review", script_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Could not load module spec from {script_path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules["vllm_ascend_ai_review"] = module
    spec.loader.exec_module(module)
    return module


def build_request(
    ai_review,
    repo: Path,
    case: BenchmarkCase,
    head_sha: str,
    state_dict: dict[str, Any],
    reply: str = "",
    kb_source_repo: Path | None = None,
    base_sha: str | None = None,
) -> dict[str, Any]:
    """Assemble the exact request payload expected by ai_review.build_prompt()."""
    effective_base = base_sha or case.base_sha
    diff = unified_diff(repo, effective_base, head_sha)
    files = diff_files(repo, effective_base, head_sha) if diff else []
    registry_path = (kb_source_repo or repo) / ".github/agent-review/domains.yaml"
    domains = [d["name"] for d in ai_review.resolve_domains(registry_path.read_text(encoding="utf-8"), files)]
    max_chars = ai_review.MAX_DIFF_CHARS
    return {
        "pr": case.pr_number,
        "comment_id": None,
        "state": state_dict,
        "merge_base": effective_base,
        "files": files,
        "domains": domains,
        "diff": diff[:max_chars],
        "truncated": len(diff) > max_chars,
        "reply": reply,
    }


def _run_custom_cmd(workspace: Path, prompt: str, cmd_template: str, timeout: int) -> str:
    cmd = shlex.split(cmd_template)
    with subprocess.Popen(
        cmd,
        cwd=workspace,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    ) as proc:
        try:
            stdout, stderr = proc.communicate(prompt, timeout=timeout)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.communicate()
            raise
        if proc.returncode != 0:
            raise subprocess.CalledProcessError(proc.returncode, cmd, output=stdout, stderr=stderr)
        return stdout


def _run_mock(case: BenchmarkCase, mode: str, is_followup: bool, seeded_ids: list[str]) -> str:
    """Deterministic mock outputs for end-to-end offline testing without an LLM."""
    if is_followup and case.followup_round is not None:
        updates = []
        for idx, gt in enumerate(case.ground_truth_findings):
            if idx < len(seeded_ids) and gt.gt_id in case.followup_round.expected_updates:
                target_status = case.followup_round.expected_updates[gt.gt_id]
                if mode == "perfect":
                    status = target_status
                else:
                    status = "open"
                updates.append(
                    {
                        "id": seeded_ids[idx],
                        "status": status,
                        "evidence": f"Mock verification for {gt.gt_id} at {case.followup_round.head_sha[:12]}.",
                    }
                )
        return json.dumps(
            {
                "summary": "Mock follow-up verification.",
                "coverage_complete": case.expect_coverage_complete,
                "requires_human": False,
                "findings": [],
                "updates": updates,
            }
        )

    findings = []
    if mode == "perfect":
        for gt in case.ground_truth_findings:
            if not gt.statically_decidable:
                continue
            findings.append(
                {
                    "path": gt.path,
                    "line": gt.line_range[0] if gt.line_range else None,
                    "severity": gt.severity,
                    "rule": gt.rule,
                    "body": f"{gt.summary} Suggested fix: {gt.expected_fix}",
                }
            )
    elif mode == "noisy":
        for gt in case.ground_truth_findings[:1]:
            findings.append(
                {
                    "path": gt.path,
                    "line": gt.line_range[0] if gt.line_range else None,
                    "severity": "MUST-FIX",
                    "rule": gt.rule,
                    "body": gt.summary,
                }
            )
        findings.append(
            {
                "path": case.ground_truth_findings[0].path if case.ground_truth_findings else "README.md",
                "line": 1,
                "severity": "MUST-FIX",
                "rule": "L1#no-magic-numbers",
                "body": "Mock false-positive noise finding.",
            }
        )

    return json.dumps(
        {
            "summary": f"Mock ({mode}) review for {case.case_id}.",
            "coverage_complete": case.expect_coverage_complete,
            "requires_human": False,
            "findings": findings,
            "updates": [],
        }
    )


def execute_round(
    ai_review,
    repo: Path,
    case: BenchmarkCase,
    head_sha: str,
    state,
    reply: str,
    engine: str,
    cmd_template: str,
    mock_mode: str,
    kb_source_repo: Path | None,
    timeout: int,
    base_sha: str | None = None,
    is_followup: bool = False,
    seeded_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Run one review round in an isolated git worktree workspace."""
    effective_base = base_sha or case.base_sha
    state.base = effective_base
    state.head = head_sha
    request = build_request(
        ai_review=ai_review,
        repo=repo,
        case=case,
        head_sha=head_sha,
        state_dict=asdict(state),
        reply=reply,
        kb_source_repo=kb_source_repo,
        base_sha=effective_base,
    )

    started = time.monotonic()
    raw_output = ""
    parsed: dict[str, Any] | None = None
    parse_error: str | None = None
    runtime_error: str | None = None
    prompt_chars = 0

    materialize = engine != "mock"
    with snapshot_workspace(
        repo,
        effective_base,
        head_sha,
        kb_source_repo=kb_source_repo,
        materialize_trees=materialize,
    ) as ws:
        prompt = ai_review.build_prompt(ws, request)
        prompt_chars = len(prompt)
        try:
            if engine == "dsh":
                raw_output = ai_review.run_agent(ws, request)
            elif engine == "cmd":
                raw_output = _run_custom_cmd(ws, prompt, cmd_template, timeout)
            elif engine == "mock":
                raw_output = _run_mock(case, mock_mode, is_followup, seeded_ids or [])
            else:
                raise ValueError(f"Unknown engine: {engine}")
        except subprocess.CalledProcessError as exc:
            stderr_tail = (exc.stderr or "").strip()[-400:]
            runtime_error = f"{type(exc).__name__}: {exc}" + (f" | stderr: {stderr_tail}" if stderr_tail else "")
        except Exception as exc:
            runtime_error = f"{type(exc).__name__}: {exc}"

    elapsed = round(time.monotonic() - started, 3)

    if runtime_error is None:
        try:
            parsed = ai_review.parse_result(raw_output, state.findings)
            ai_review.merge_findings(state, parsed)
            state.coverage_complete = parsed["coverage_complete"] and not request["truncated"]
            state.requires_human = parsed["requires_human"]
            state.message = parsed["summary"]
            state.round += 1
            state.total += 1
            state.decide()
        except Exception as exc:
            parse_error = f"{type(exc).__name__}: {exc}"
            state.status = "parse_error"

    return {
        "head_sha": head_sha,
        "base_sha": effective_base,
        "domains": request["domains"],
        "files": request["files"],
        "diff_chars": len(request["diff"]),
        "truncated": request["truncated"],
        "prompt_chars": prompt_chars,
        "latency_seconds": elapsed,
        "runtime_error": runtime_error,
        "parse_error": parse_error,
        "raw_output": raw_output,
        "parsed": parsed,
        "final_state": asdict(state),
    }


def run_case(
    ai_review,
    repo: Path,
    case: BenchmarkCase,
    engine: str,
    cmd_template: str,
    mock_mode: str,
    kb_source_repo: Path | None,
    timeout: int,
    seeded_followup: bool = True,
    fetch_missing: bool = True,
) -> dict[str, Any]:
    """Execute Round 1 (and optional Follow-up Round) for one benchmark case."""
    required_shas = [case.base_sha, case.head_sha]
    if case.followup_round:
        required_shas.append(case.followup_round.head_sha)
        if case.followup_round.base_sha:
            required_shas.append(case.followup_round.base_sha)

    if fetch_missing:
        for sha in required_shas:
            if not ensure_commit(repo, sha):
                raise RuntimeError(f"{case.case_id}: commit {sha} missing in repo and could not be fetched")

    state_r1 = ai_review.State(base=case.base_sha, head=case.head_sha)
    r1 = execute_round(
        ai_review=ai_review,
        repo=repo,
        case=case,
        head_sha=case.head_sha,
        state=state_r1,
        reply="",
        engine=engine,
        cmd_template=cmd_template,
        mock_mode=mock_mode,
        kb_source_repo=kb_source_repo,
        timeout=timeout,
    )

    followup_result: dict[str, Any] | None = None
    if case.followup_round is not None:
        if seeded_followup:
            # Decouple Round-2 verification accuracy from Round-1 recall by seeding
            # ground-truth findings as F001.. open findings from Round 1.
            seed_findings = []
            seeded_id_map: dict[str, str] = {}
            for idx, gt in enumerate(case.ground_truth_findings, start=1):
                fid = f"F{idx:03d}"
                seeded_id_map[fid] = gt.gt_id
                seed_findings.append(
                    ai_review.Finding(
                        id=fid,
                        path=gt.path,
                        line=gt.line_range[0] if gt.line_range else None,
                        severity=gt.severity,
                        rule=gt.rule,
                        body=gt.summary,
                        head=case.head_sha,
                        status="open",
                    )
                )
            state_r2 = ai_review.State(
                status="reviewing",
                base=case.base_sha,
                head=case.head_sha,
                round=1,
                total=1,
                findings=seed_findings,
            )
            seeded_ids = [f.id for f in seed_findings]
        else:
            state_r2 = state_r1
            seeded_id_map = {}
            seeded_ids = [f.id for f in state_r2.findings]

        followup_result = execute_round(
            ai_review=ai_review,
            repo=repo,
            case=case,
            head_sha=case.followup_round.head_sha,
            state=state_r2,
            reply=case.followup_round.developer_reply,
            engine=engine,
            cmd_template=cmd_template,
            mock_mode=mock_mode,
            kb_source_repo=kb_source_repo,
            timeout=timeout,
            base_sha=case.followup_round.base_sha or case.base_sha,
            is_followup=True,
            seeded_ids=seeded_ids,
        )
        followup_result["seeded_followup"] = seeded_followup
        followup_result["seeded_id_map"] = seeded_id_map

    return {
        "case_id": case.case_id,
        "pr_number": case.pr_number,
        "source_type": case.source_type,
        "primary_domain": case.primary_domain,
        "engine": engine,
        "model": os.environ.get("AI_REVIEW_MODEL", f"mock:{mock_mode}" if engine == "mock" else "custom"),
        "round1": r1,
        "followup": followup_result,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run offline AI Review benchmark replay.")
    parser.add_argument("--repo", type=Path, required=True, help="Path to local vllm-ascend git repository.")
    parser.add_argument("--cases-dir", type=Path, default=Path("dataset/cases"), help="Directory of case YAMLs.")
    parser.add_argument("--out-dir", type=Path, required=True, help="Directory to write per-case JSON outputs.")
    parser.add_argument("--kb-repo", type=Path, default=None, help="Optional repo path for .github/agent-review/.")
    parser.add_argument("--engine", choices=("dsh", "cmd", "mock"), default="dsh")
    parser.add_argument("--cmd", default="", help="Shell command for --engine cmd (reads prompt on stdin).")
    parser.add_argument("--mock-mode", choices=("perfect", "empty", "noisy"), default="perfect")
    parser.add_argument("--case-ids", nargs="*", default=None, help="Run only specified case IDs.")
    parser.add_argument("--domains", nargs="*", default=None, help="Filter by primary_domain.")
    parser.add_argument("--source-types", nargs="*", default=None, help="Filter by source_type.")
    parser.add_argument("--repeats", type=int, default=1, help="Number of runs per case for variance measurement.")
    parser.add_argument("--resume", action="store_true", help="Skip cases whose output JSON already exists.")
    parser.add_argument("--no-fetch", action="store_true", help="Do not run git fetch for missing commits.")
    parser.add_argument("--natural-followup", action="store_true", help="Use natural R1->R2 state instead of seeded R2.")
    parser.add_argument("--timeout", type=int, default=600, help="Per-round timeout in seconds.")
    args = parser.parse_args(argv)

    repo = args.repo.resolve()
    kb_repo = args.kb_repo.resolve() if args.kb_repo else None
    ai_review = load_ai_review_module(kb_repo or repo)
    cases = load_dataset(args.cases_dir)

    if args.case_ids:
        wanted = set(args.case_ids)
        cases = [c for c in cases if c.case_id in wanted]
    if args.domains:
        wanted_d = set(args.domains)
        cases = [c for c in cases if c.primary_domain in wanted_d]
    if args.source_types:
        wanted_s = set(args.source_types)
        cases = [c for c in cases if c.source_type in wanted_s]

    args.out_dir.mkdir(parents=True, exist_ok=True)
    meta = {
        "engine": args.engine,
        "model": os.environ.get("AI_REVIEW_MODEL", f"mock:{args.mock_mode}" if args.engine == "mock" else "custom"),
        "repo": str(repo),
        "kb_repo": str(kb_repo or repo),
        "case_count": len(cases),
        "repeats": args.repeats,
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    (args.out_dir / "run_meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")

    failures = 0
    for run_idx in range(1, args.repeats + 1):
        suffix = "" if args.repeats == 1 else f".run{run_idx}"
        for idx, case in enumerate(cases, start=1):
            out_file = args.out_dir / f"{case.case_id}{suffix}.json"
            if args.resume and out_file.exists():
                print(f"[{idx}/{len(cases)}] SKIP (cached) {case.case_id}{suffix}", flush=True)
                continue
            print(f"[{idx}/{len(cases)}] RUN {case.case_id}{suffix} ({case.primary_domain}/{case.source_type})...", flush=True)
            try:
                result = run_case(
                    ai_review=ai_review,
                    repo=repo,
                    case=case,
                    engine=args.engine,
                    cmd_template=args.cmd,
                    mock_mode=args.mock_mode,
                    kb_source_repo=kb_repo,
                    timeout=args.timeout,
                    seeded_followup=not args.natural_followup,
                    fetch_missing=not args.no_fetch,
                )
                out_file.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
                r1 = result["round1"]
                status = r1["final_state"]["status"]
                n_find = len(r1["parsed"]["findings"]) if r1["parsed"] else 0
                print(
                    f"    -> status={status}, findings={n_find}, latency={r1['latency_seconds']}s, "
                    f"err={r1['runtime_error'] or r1['parse_error'] or 'none'}",
                    flush=True,
                )
            except Exception as exc:
                failures += 1
                print(f"    -> ERROR: {exc}", file=sys.stderr, flush=True)

    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
