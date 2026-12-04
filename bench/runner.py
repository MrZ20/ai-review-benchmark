"""Offline replay runner that reuses vllm-ascend's production ai_review.py logic."""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import inspect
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

from .git_utils import collect_valid_rule_ids, diff_files, ensure_commit, git, snapshot_workspace, unified_diff
from .schema import BenchmarkCase, load_dataset

FINGERPRINT_VERSION = 1


def _json_sha256(value: Any) -> str:
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _text_sha256(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def dataset_sha256(cases_dir: Path) -> str:
    """Hash names and exact bytes of every case YAML, independent of checkout path."""
    return _json_sha256({p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(cases_dir.glob("*.yaml"))})


def knowledge_base_sha256(repo: Path) -> str:
    """Hash the complete trusted KB plus AGENTS.md copied into review workspaces."""
    kb = repo / ".github/agent-review"
    files = [p for p in sorted(kb.rglob("*")) if p.is_file()]
    agents = repo / "AGENTS.md"
    if agents.is_file():
        files.append(agents)
    return _json_sha256({p.relative_to(repo).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in files})


def build_run_provenance(cases_dir: Path, kb_repo: Path, mode_flags: dict[str, Any]) -> dict[str, Any]:
    """Describe inputs that can change execution semantics, without recording secrets."""
    script = kb_repo / ".github/workflows/scripts/ai_review.py"
    pipeline = {name: hashlib.sha256(Path(__file__).with_name(name).read_bytes()).hexdigest()
                for name in ("runner.py", "schema.py", "git_utils.py")}
    payload = {
        "fingerprint_version": FINGERPRINT_VERSION,
        "dataset_sha256": dataset_sha256(cases_dir),
        "ai_review_sha256": hashlib.sha256(script.read_bytes()).hexdigest(),
        "kb_sha256": knowledge_base_sha256(kb_repo),
        "pipeline_sha256": _json_sha256(pipeline),
        "python_version": sys.version.split()[0],
        "mode_flags": mode_flags,
    }
    return {**payload, "run_fingerprint": _json_sha256(payload)}


def build_case_provenance(
    repo: Path, case: BenchmarkCase, run_provenance: dict[str, Any], run_idx: int, max_diff_chars: int
) -> dict[str, Any]:
    """Pin actual commits and diffs as well as the case's labels and run settings."""
    snapshots = [(case.base_sha, case.head_sha)]
    if case.followup_round:
        snapshots.append((case.followup_round.base_sha or case.base_sha, case.followup_round.head_sha))
    inputs = []
    for base, head in snapshots:
        diff = unified_diff(repo, base, head)
        inputs.append({
            "base_sha": git(repo, "rev-parse", f"{base}^{{commit}}").stdout.strip(),
            "head_sha": git(repo, "rev-parse", f"{head}^{{commit}}").stdout.strip(),
            "full_diff_sha256": _text_sha256(diff),
            "diff_sha256": _text_sha256(diff[:max_diff_chars]),
        })
    fingerprint = _json_sha256({
        "run_fingerprint": run_provenance["run_fingerprint"],
        "case": case.to_dict(), "run_idx": run_idx, "snapshots": inputs,
    })
    return {
        **run_provenance,
        "case_fingerprint": fingerprint,
        "run_id": f"{case.case_id}:run{run_idx}:{fingerprint[:16]}",
        "run_idx": run_idx,
        "snapshots": inputs,
    }


def _round_failed(result: dict[str, Any]) -> bool:
    return bool(result.get("runtime_error") or result.get("parse_error") or result.get("parsed") is None)


def _result_failed(result: dict[str, Any]) -> bool:
    return _round_failed(result.get("round1") or {}) or bool(
        result.get("followup") and _round_failed(result["followup"])
    )


def validate_runtime_dependencies(kb_repo: Path, domains: list[str], engine: str) -> None:
    """Fail before a real review if its active checklist references missing rules.

    Custom KBs need not use this external rule pack. Mock replay only checks the
    benchmark plumbing, so it does not assert external standards are available.
    """
    if engine == "mock" or "doc-quality" not in domains:
        return
    domain_dir = kb_repo / ".github/agent-review/L2/doc-quality"
    checklist = domain_dir / "checklist.md"
    reference = "upstream/common/h2_registry.json"
    if not checklist.is_file() or reference not in checklist.read_text(encoding="utf-8"):
        return
    registry = domain_dir / reference
    if not registry.is_file():
        raise RuntimeError(
            f"Missing external doc-quality registry required by the active checklist: {registry}. "
            "Provision the rule pack pinned in dataset/runtime.lock.yaml before a real model replay. "
            "--engine mock checks plumbing only."
        )
    try:
        json.loads(registry.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Unreadable external doc-quality registry {registry}: {exc}") from exc


def _validate_case_runtime_dependencies(ai_review, repo: Path, case: BenchmarkCase, kb_repo: Path, engine: str) -> None:
    if engine == "mock":
        return
    snapshots = [(case.base_sha, case.head_sha)]
    if case.followup_round:
        snapshots.append((case.followup_round.base_sha or case.base_sha, case.followup_round.head_sha))
    registry_text = (kb_repo / ".github/agent-review/domains.yaml").read_text(encoding="utf-8")
    for base, head in snapshots:
        domains = [entry["name"] for entry in ai_review.resolve_domains(registry_text, diff_files(repo, base, head))]
        validate_runtime_dependencies(kb_repo, domains, engine)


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
    # Compile these exact bytes rather than using an mtime/size-keyed .pyc: a
    # same-size source edit within one clock tick must not run an older contract.
    exec(compile(script_path.read_bytes(), str(script_path), "exec"), module.__dict__)
    required = ("State", "Finding", "resolve_domains", "build_prompt", "run_agent", "parse_result", "merge_findings")
    missing = [name for name in required if not callable(getattr(module, name, None))]
    max_chars = getattr(module, "MAX_DIFF_CHARS", None)
    if type(max_chars) is not int or max_chars <= 0:
        missing.append("positive MAX_DIFF_CHARS")
    if not missing:
        try:
            inspect.signature(module.merge_findings).bind(None, None)
        except TypeError:
            missing.append("merge_findings(state, result)")
    if missing:
        raise RuntimeError(
            f"Unsupported ai_review.py API in {script_path}: required {', '.join(missing)}. "
            "Use the benchmark's pinned review runtime with --kb-repo."
        )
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
        "full_diff_sha256": _text_sha256(diff),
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
    scorable = [gt for gt in case.ground_truth_findings if gt.statically_decidable] if case.scoring_scope == "full" else []
    if is_followup and case.followup_round is not None:
        updates = []
        for idx, gt in enumerate(scorable):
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
        for gt in scorable:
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
        for gt in scorable[:1]:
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
                "path": scorable[0].path if scorable else "README.md",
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
    input_findings = [asdict(finding) for finding in state.findings]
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
    validate_runtime_dependencies(kb_source_repo or repo, request["domains"], engine)

    started = time.monotonic()
    raw_output = ""
    parsed: dict[str, Any] | None = None
    parse_error: str | None = None
    runtime_error: str | None = None
    prompt_chars = 0
    prompt_sha256: str | None = None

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
        prompt_sha256 = _text_sha256(prompt)
        try:
            if engine == "dsh":
                previous_timeout = getattr(ai_review, "ROUND_TIMEOUT_SECONDS", timeout)
                ai_review.ROUND_TIMEOUT_SECONDS = timeout
                try:
                    raw_output = ai_review.run_agent(ws, request)
                finally:
                    ai_review.ROUND_TIMEOUT_SECONDS = previous_timeout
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
    else:
        state.status = "runtime_error"

    return {
        "head_sha": head_sha,
        "base_sha": effective_base,
        "domains": request["domains"],
        "files": request["files"],
        "diff_chars": len(request["diff"]),
        "diff_sha256": _text_sha256(request["diff"]),
        "full_diff_sha256": request["full_diff_sha256"],
        "truncated": request["truncated"],
        "prompt_chars": prompt_chars,
        "prompt_sha256": prompt_sha256,
        "input_findings": input_findings,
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

    _validate_case_runtime_dependencies(ai_review, repo, case, kb_source_repo or repo, engine)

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
            scorable = [gt for gt in case.ground_truth_findings if gt.statically_decidable] if case.scoring_scope == "full" else []
            for idx, gt in enumerate(scorable, start=1):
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
        "scoring_scope": case.scoring_scope,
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
    parser.add_argument("--resume", action="store_true", help="Reuse successful outputs only when semantic input fingerprints match.")
    parser.add_argument("--no-fetch", action="store_true", help="Do not run git fetch for missing commits.")
    parser.add_argument("--natural-followup", action="store_true", help="Use natural R1->R2 state instead of seeded R2.")
    parser.add_argument("--timeout", type=int, default=600, help="Per-round timeout in seconds.")
    args = parser.parse_args(argv)

    if args.repeats < 1 or args.timeout < 1:
        parser.error("--repeats and --timeout must be positive")
    if args.engine == "cmd" and not args.cmd.strip():
        parser.error("--engine cmd requires --cmd")

    repo = args.repo.resolve()
    kb_repo = args.kb_repo.resolve() if args.kb_repo else None
    try:
        ai_review = load_ai_review_module(kb_repo or repo)
        cases = load_dataset(args.cases_dir)
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    if args.case_ids:
        wanted = set(args.case_ids)
        cases = [c for c in cases if c.case_id in wanted]
    if args.domains:
        wanted_d = set(args.domains)
        cases = [c for c in cases if c.primary_domain in wanted_d]
    if args.source_types:
        wanted_s = set(args.source_types)
        cases = [c for c in cases if c.source_type in wanted_s]

    if not cases:
        print("ERROR: no benchmark cases selected", file=sys.stderr)
        return 1
    errors = [f"{c.case_id}: {error}" for c in cases for error in c.validate()]
    if len({c.case_id for c in cases}) != len(cases):
        errors.append("duplicate case IDs")
    if errors:
        for error in errors:
            print(f"ERROR: {error}", file=sys.stderr)
        return 1

    model = f"mock:{args.mock_mode}" if args.engine == "mock" else os.environ.get("AI_REVIEW_MODEL", "custom")
    mode_flags = {
        "engine": args.engine,
        "model": model,
        "mock_mode": args.mock_mode,
        "cmd_sha256": _text_sha256(args.cmd),
        "seeded_followup": not args.natural_followup,
        "timeout": args.timeout,
        "max_diff_chars": ai_review.MAX_DIFF_CHARS,
        # The endpoint and harness command change execution but may contain
        # private information. Record their hashes, never credentials.
        "dsh_config_sha256": _json_sha256({key: os.environ.get(key, "")
            for key in ("AI_REVIEW_API", "AI_REVIEW_DSH_CMD")}) if args.engine == "dsh" else None,
    }
    try:
        run_provenance = build_run_provenance(args.cases_dir, kb_repo or repo, mode_flags)
        for case in cases:
            if not args.no_fetch:
                required = [case.base_sha, case.head_sha]
                if case.followup_round:
                    required += [case.followup_round.base_sha or case.base_sha, case.followup_round.head_sha]
                for sha in dict.fromkeys(required):
                    if not ensure_commit(repo, sha):
                        raise RuntimeError(f"{case.case_id}: commit {sha} missing in repo and could not be fetched")
            if args.engine != "mock":
                # Check both actual review inputs before making any model call;
                # primary_domain alone may omit documentation changed by a PR.
                _validate_case_runtime_dependencies(ai_review, repo, case, kb_repo or repo, args.engine)

        jobs = []
        for run_idx in range(1, args.repeats + 1):
            suffix = "" if args.repeats == 1 else f".run{run_idx}"
            for idx, case in enumerate(cases, start=1):
                output = args.out_dir / f"{case.case_id}{suffix}.json"
                provenance = build_case_provenance(repo, case, run_provenance, run_idx, ai_review.MAX_DIFF_CHARS)
                cached = False
                if args.resume and output.exists():
                    previous = json.loads(output.read_text(encoding="utf-8"))
                    if previous.get("provenance", {}).get("case_fingerprint") != provenance["case_fingerprint"]:
                        raise RuntimeError(
                            f"Refusing --resume for {output.name}: missing or mismatched semantic fingerprint. "
                            "Dataset, runtime, KB, modes, or snapshot inputs changed; use a new output directory."
                        )
                    cached = not _result_failed(previous)
                jobs.append((idx, case, suffix, output, provenance, cached))
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    args.out_dir.mkdir(parents=True, exist_ok=True)
    meta = {
        **run_provenance,
        "engine": args.engine,
        "model": model,
        "repo": str(repo),
        "kb_repo": str(kb_repo or repo),
        "valid_rules": sorted(collect_valid_rule_ids(kb_repo or repo)),
        "case_ids": [case.case_id for case in cases],
        "case_count": len(cases),
        "repeats": args.repeats,
        "fetch_missing": not args.no_fetch,
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    (args.out_dir / "run_meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")

    failures = 0
    for idx, case, suffix, out_file, provenance, cached in jobs:
        if cached:
            print(f"[{idx}/{len(cases)}] SKIP (verified cache) {case.case_id}{suffix}", flush=True)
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
                fetch_missing=False,
            )
            result["model"] = model
            result["provenance"] = provenance
            out_file.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
            if _result_failed(result):
                failures += 1
            for round_name in ("round1", "followup"):
                result_round = result.get(round_name)
                if result_round is None:
                    continue
                status = result_round["final_state"]["status"]
                n_find = len(result_round["parsed"]["findings"]) if result_round["parsed"] else 0
                print(
                    f"    -> {round_name}: status={status}, findings={n_find}, latency={result_round['latency_seconds']}s, "
                    f"err={result_round['runtime_error'] or result_round['parse_error'] or 'none'}",
                    flush=True,
                )
        except Exception as exc:
            failures += 1
            print(f"    -> ERROR: {exc}", file=sys.stderr, flush=True)

    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
