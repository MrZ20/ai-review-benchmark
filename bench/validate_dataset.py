"""Zero-LLM integrity validator for the benchmark dataset.

Verifies every case YAML against the actual vllm-ascend git repository and
.github/agent-review/ knowledge base:
1. Schema validity & verdict consistency
2. base_sha, head_sha, and followup_round.head_sha exist in git
3. Non-empty diff and expected_domains matches ai_review.resolve_domains()
4. Every GT rule (and acceptable_rules) exists in .github/agent-review/ or is 'general'
5. Every GT path/line_range exists in head_sha and (when line_range is set) checks
   overlap with diff right-side lines
6. ai_review.build_prompt() renders cleanly on every case
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import asdict
from pathlib import Path

from .git_utils import (
    collect_valid_rule_ids,
    commit_exists,
    diff_files,
    ensure_commit,
    file_exists_at,
    file_line_count_at,
    parse_diff_right_lines,
    snapshot_workspace,
    unified_diff,
)
from .runner import build_request, load_ai_review_module
from .schema import BenchmarkCase, load_dataset


def validate_case(
    case: BenchmarkCase,
    repo: Path,
    ai_review,
    valid_rules: set[str],
    fetch_missing: bool = False,
    kb_source_repo: Path | None = None,
) -> tuple[list[str], list[str]]:
    """Return (errors, warnings) for one benchmark case."""
    errors = case.validate()
    warnings: list[str] = []

    if fetch_missing:
        for sha in [
            case.base_sha,
            case.head_sha,
            *(
                [case.followup_round.head_sha]
                + ([case.followup_round.base_sha] if case.followup_round.base_sha else [])
                if case.followup_round
                else []
            ),
        ]:
            ensure_commit(repo, sha)

    if not commit_exists(repo, case.base_sha):
        errors.append(f"base_sha {case.base_sha} not found in local git repo")
    if not commit_exists(repo, case.head_sha):
        errors.append(f"head_sha {case.head_sha} not found in local git repo")
    if case.followup_round:
        if not commit_exists(repo, case.followup_round.head_sha):
            errors.append(f"followup_round.head_sha {case.followup_round.head_sha} not found in local git repo")
        if case.followup_round.base_sha and not commit_exists(repo, case.followup_round.base_sha):
            errors.append(f"followup_round.base_sha {case.followup_round.base_sha} not found in local git repo")

    if errors:
        return errors, warnings

    diff_text = unified_diff(repo, case.base_sha, case.head_sha)
    if not diff_text.strip():
        errors.append("diff between base_sha and head_sha is empty")
        return errors, warnings

    files = diff_files(repo, case.base_sha, case.head_sha)
    registry_text = ((kb_source_repo or repo) / ".github/agent-review/domains.yaml").read_text(encoding="utf-8")
    actual_domains = [d["name"] for d in ai_review.resolve_domains(registry_text, files)]
    if sorted(actual_domains) != sorted(case.expected_domains):
        errors.append(
            f"expected_domains mismatch: yaml={sorted(case.expected_domains)} vs actual={sorted(actual_domains)}"
        )

    is_truncated = len(diff_text) > ai_review.MAX_DIFF_CHARS
    if is_truncated and case.expect_coverage_complete:
        errors.append(
            f"diff length ({len(diff_text)} chars) exceeds MAX_DIFF_CHARS ({ai_review.MAX_DIFF_CHARS}) "
            "but expect_coverage_complete is True"
        )
    if not is_truncated and not case.expect_coverage_complete:
        warnings.append(
            f"expect_coverage_complete is False although diff length ({len(diff_text)}) <= {ai_review.MAX_DIFF_CHARS}"
        )

    right_lines = parse_diff_right_lines(diff_text)

    for gt in case.ground_truth_findings:
        if gt.rule not in valid_rules:
            errors.append(f"{gt.gt_id}: unknown rule {gt.rule!r}")
        for alt in gt.acceptable_rules:
            if alt not in valid_rules:
                errors.append(f"{gt.gt_id}: unknown acceptable_rule {alt!r}")

        if gt.path:
            exists_head = file_exists_at(repo, case.head_sha, gt.path)
            exists_base = file_exists_at(repo, case.base_sha, gt.path)
            if not exists_head and not exists_base:
                # Allow PR-level missing file paths (e.g. release_notes/fragments/<PR>.yaml) when line_range is None
                if gt.line_range is not None:
                    errors.append(f"{gt.gt_id}: path {gt.path!r} does not exist at head_sha or base_sha")
                else:
                    warnings.append(f"{gt.gt_id}: file-level missing path {gt.path!r} (expected if missing artifact)")
            elif exists_head and gt.line_range is not None:
                n_lines = file_line_count_at(repo, case.head_sha, gt.path) or 0
                if gt.line_range[1] > n_lines:
                    errors.append(
                        f"{gt.gt_id}: line_range {gt.line_range} exceeds file line count {n_lines} in {gt.path}"
                    )
                hunk_lines = right_lines.get(gt.path, set())
                for label, anchor in [("line_range", gt.line_range), *(
                    (f"secondary_line_ranges[{idx}]", span) for idx, span in enumerate(gt.secondary_line_ranges)
                )]:
                    if anchor[1] > n_lines and label != "line_range":
                        errors.append(
                            f"{gt.gt_id}: {label} {anchor} exceeds file line count {n_lines} in {gt.path}"
                        )
                    span = set(range(anchor[0], anchor[1] + 1))
                    if not hunk_lines:
                        warnings.append(
                            f"{gt.gt_id}: {gt.path} is outside the PR diff; {label} is a cross-file evidence anchor"
                        )
                    elif not (span & hunk_lines):
                        warnings.append(
                            f"{gt.gt_id}: {label} {anchor} in {gt.path} does not overlap changed diff hunk lines"
                        )

    if case.followup_round:
        fu_base = case.followup_round.base_sha or case.base_sha
        fu_pr_diff = unified_diff(repo, fu_base, case.followup_round.head_sha)
        if not fu_pr_diff.strip():
            errors.append("followup_round diff between base_sha and head_sha is empty")
        if len(fu_pr_diff) > ai_review.MAX_DIFF_CHARS and case.followup_round.expected_verdict == "passed":
            errors.append(
                f"followup_round diff ({len(fu_pr_diff)} chars) exceeds MAX_DIFF_CHARS ({ai_review.MAX_DIFF_CHARS}) "
                "but expected_verdict is 'passed'"
            )
        fu_delta = unified_diff(repo, case.head_sha, case.followup_round.head_sha)
        if not fu_delta.strip() and any(v == "resolved" for v in case.followup_round.expected_updates.values()):
            warnings.append("followup_round has no diff vs Round 1 head_sha yet expects 'resolved' updates")

    # Verify ai_review.build_prompt renders cleanly
    state = ai_review.State(base=case.base_sha, head=case.head_sha)
    req = build_request(ai_review, repo, case, case.head_sha, asdict(state), kb_source_repo=kb_source_repo)
    with snapshot_workspace(repo, case.base_sha, case.head_sha, kb_source_repo=kb_source_repo, materialize_trees=False) as ws:
        prompt = ai_review.build_prompt(ws, req)
    if case.head_sha not in prompt or case.base_sha not in prompt:
        errors.append("ai_review.build_prompt() did not include expected commit SHAs")

    return errors, warnings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate benchmark dataset integrity against git repo.")
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--cases-dir", type=Path, default=Path("dataset/cases"))
    parser.add_argument("--kb-repo", type=Path, default=None, help="Trusted pinned review runtime and KB, as in bench.runner.")
    parser.add_argument("--fetch", action="store_true", help="Fetch missing historical commits from git remotes.")
    args = parser.parse_args(argv)

    repo = args.repo.resolve()
    kb_repo = args.kb_repo.resolve() if args.kb_repo else None
    try:
        ai_review = load_ai_review_module(kb_repo or repo)
        valid_rules = collect_valid_rule_ids(kb_repo or repo)
        cases = load_dataset(args.cases_dir)
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    if not cases:
        print(f"ERROR: no YAML cases found in {args.cases_dir}", file=sys.stderr)
        return 1

    seen_ids: set[str] = set()
    total_errors = 0
    total_warnings = 0

    for case in cases:
        if case.case_id in seen_ids:
            print(f"[FAIL] Duplicate case_id: {case.case_id}")
            total_errors += 1
            continue
        seen_ids.add(case.case_id)

        try:
            errs, warns = validate_case(case, repo, ai_review, valid_rules, fetch_missing=args.fetch, kb_source_repo=kb_repo)
        except Exception as exc:
            errs, warns = [f"validation failed: {type(exc).__name__}: {exc}"], []
        if errs:
            total_errors += len(errs)
            print(f"[FAIL] {case.case_id} (PR #{case.pr_number}):")
            for e in errs:
                print(f"       ERROR: {e}")
        if warns:
            total_warnings += len(warns)
            for w in warns:
                print(f"[WARN] {case.case_id}: {w}")

    print(
        f"\nValidated {len(cases)} cases: "
        f"{total_errors} error(s), {total_warnings} warning(s), {len(valid_rules)} valid KB rules."
    )
    return 1 if total_errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
