"""Unit tests for the AI Review benchmark toolkit (runs on CPU without LLM calls)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from bench.git_utils import collect_valid_rule_ids, parse_diff_right_lines, snapshot_workspace
from bench.report import render_report, render_unmatched_audit
from bench.runner import build_case_provenance, load_ai_review_module, run_case
from bench.schema import (
    BenchmarkCase,
    FollowupRound,
    GroundTruthFinding,
    KnownFalsePositive,
    load_case,
    save_case,
)
from bench.scorer import aggregate_scores, score_case
from bench.validate_dataset import validate_case

VLLM_ASCEND_REPO = Path(os.environ.get("VLLM_ASCEND_REPO", "/Users/user/work/MrZ20/vllm-ascend"))


@pytest.fixture()
def mini_repo(tmp_path: Path):
    """Create a minimal git repo with .github/agent-review and ai_review.py copied from vllm-ascend."""
    repo = tmp_path / "repo"
    repo.mkdir()

    def git(*args: str) -> str:
        return subprocess.check_output(["git", "-C", str(repo), *args], text=True).strip()

    git("init", "-q", "-b", "main")
    git("config", "user.name", "Bench Test")
    git("config", "user.email", "bench@test.invalid")
    git("config", "commit.gpgsign", "false")

    shutil.copytree(VLLM_ASCEND_REPO / ".github/agent-review", repo / ".github/agent-review")
    if (VLLM_ASCEND_REPO / "AGENTS.md").is_file():
        shutil.copy2(VLLM_ASCEND_REPO / "AGENTS.md", repo / "AGENTS.md")
    (repo / ".github/workflows/scripts").mkdir(parents=True)
    shutil.copy2(VLLM_ASCEND_REPO / ".github/workflows/scripts/ai_review.py", repo / ".github/workflows/scripts/ai_review.py")

    (repo / "vllm_ascend/worker/v2").mkdir(parents=True)
    (repo / "vllm_ascend/worker/v2/model_runner.py").write_text(
        "def run_step(x):\n    return x\n",
        encoding="utf-8",
    )
    git("add", ".")
    git("commit", "-qm", "base")
    base_sha = git("rev-parse", "HEAD")

    (repo / "vllm_ascend/worker/v2/model_runner.py").write_text(
        "def run_step(x):\n    val = x.item()\n    return val\n",
        encoding="utf-8",
    )
    git("add", ".")
    git("commit", "-qm", "buggy-head")
    buggy_sha = git("rev-parse", "HEAD")

    (repo / "vllm_ascend/worker/v2/model_runner.py").write_text(
        "def run_step(x):\n    return x.sum()\n",
        encoding="utf-8",
    )
    git("add", ".")
    git("commit", "-qm", "fixed-head")
    fixed_sha = git("rev-parse", "HEAD")

    return repo, base_sha, buggy_sha, fixed_sha


def _sample_case(base_sha: str, buggy_sha: str, fixed_sha: str) -> BenchmarkCase:
    return BenchmarkCase(
        case_id="pr-99999",
        pr_number=99999,
        pr_title="[BugFix] Sample hot path item sync",
        pr_url="https://github.com/vllm-project/vllm-ascend/pull/99999",
        source_type="review_caught",
        primary_domain="model-execution",
        expected_domains=["model-execution"],
        base_sha=base_sha,
        head_sha=buggy_sha,
        expected_verdict="blocked",
        expect_coverage_complete=True,
        ground_truth_findings=[
            GroundTruthFinding(
                gt_id="GT-1",
                path="vllm_ascend/worker/v2/model_runner.py",
                line_range=[2, 2],
                severity="MUST-FIX",
                rule="L1#no-item-sync",
                category="npu_hot_path",
                summary="Calling x.item() inside run_step forces NPU-to-CPU synchronization in hot path.",
                expected_fix="Keep computation on device using tensor operations instead of .item().",
                statically_decidable=True,
                static_decidability_reason="Direct .item() call inside model runner step is visible from diff.",
                evidence_ref="unit-test-fixture",
            )
        ],
        known_false_positives=[
            KnownFalsePositive(
                path="vllm_ascend/worker/v2/model_runner.py",
                rule="L1#no-magic-numbers",
                description="No numeric constants in diff",
                evidence_ref="unit-test-fixture",
            )
        ],
        followup_round=FollowupRound(
            head_sha=fixed_sha,
            developer_reply="/ai-review Replaced .item() with device-side x.sum().",
            expected_updates={"GT-1": "resolved"},
            expected_verdict="passed",
        ),
    )


def test_schema_roundtrip_and_validation(tmp_path: Path):
    case = _sample_case("a" * 40, "b" * 40, "c" * 40)
    assert case.validate() == []

    p = tmp_path / "pr-99999.yaml"
    save_case(case, p)
    loaded = load_case(p)
    assert loaded == case

    # Verdict mismatch caught
    loaded.expected_verdict = "passed"
    errs = loaded.validate()
    assert any("MUST-FIX" in e for e in errs)


def test_parse_diff_right_lines():
    diff = (
        "diff --git a/foo.py b/foo.py\n"
        "--- a/foo.py\n"
        "+++ b/foo.py\n"
        "@@ -10,3 +10,4 @@\n"
        " ctx1\n"
        "-old\n"
        "+new1\n"
        "+new2\n"
        " ctx2\n"
    )
    lines = parse_diff_right_lines(diff)
    assert lines["foo.py"] == {10, 11, 12, 13}


def test_end_to_end_mock_perfect_and_noisy(mini_repo):
    repo, base_sha, buggy_sha, fixed_sha = mini_repo
    ai_review = load_ai_review_module(repo)
    valid_rules = collect_valid_rule_ids(repo)
    case = _sample_case(base_sha, buggy_sha, fixed_sha)

    # Validate dataset case against repo
    errs, _warns = validate_case(case, repo, ai_review, valid_rules)
    assert errs == []

    # Perfect mock run
    run_perfect = run_case(
        ai_review=ai_review,
        repo=repo,
        case=case,
        engine="mock",
        cmd_template="",
        mock_mode="perfect",
        kb_source_repo=repo,
        timeout=60,
        fetch_missing=False,
    )
    run_perfect["provenance"] = build_case_provenance(
        repo, case, {"run_fingerprint": "perfect-fixture", "mode_flags": {"max_diff_chars": 80000}}, 1, 80000,
    )
    sc_perfect = score_case(case, run_perfect, repo, valid_rules, matcher="heuristic")
    agg_perfect = aggregate_scores([sc_perfect])

    assert agg_perfect["layer1_protocol"]["schema_compliance_rate"] == 1.0
    assert agg_perfect["layer1_protocol"]["inline_anchor_valid_rate"] == 1.0
    assert agg_perfect["layer2_findings"]["must_fix_precision"] == 1.0
    assert agg_perfect["layer2_findings"]["must_fix_recall"] == 1.0
    assert agg_perfect["layer3_pr_decision"]["verdict_accuracy"] == 1.0
    assert agg_perfect["layer4_multi_round"]["fix_verification_accuracy"] == 1.0

    # Noisy mock run (1 TP + 1 known FP)
    run_noisy = run_case(
        ai_review=ai_review,
        repo=repo,
        case=case,
        engine="mock",
        cmd_template="",
        mock_mode="noisy",
        kb_source_repo=repo,
        timeout=60,
        fetch_missing=False,
    )
    run_noisy["provenance"] = build_case_provenance(
        repo, case, {"run_fingerprint": "noisy-fixture", "mode_flags": {"max_diff_chars": 80000}}, 1, 80000,
    )
    sc_noisy = score_case(case, run_noisy, repo, valid_rules, matcher="heuristic")
    agg_noisy = aggregate_scores([sc_noisy])
    assert agg_noisy["layer2_findings"]["must_fix_precision"] == 0.5
    assert agg_noisy["layer2_findings"]["fp"] == 1
    assert agg_noisy["layer4_multi_round"]["false_keep_opens"] == 1

    # Report rendering + A/B diff + unmatched audit
    scored_perfect = {"run_meta": {"model": "mock:perfect", "engine": "mock"}, "matcher": "heuristic", "summary": agg_perfect, "cases": [sc_perfect]}
    scored_noisy = {"run_meta": {"model": "mock:noisy", "engine": "mock"}, "matcher": "heuristic", "summary": agg_noisy, "cases": [sc_noisy]}

    md = render_report(scored_perfect, baseline=scored_noisy)
    assert "MUST-FIX Precision" in md
    assert "+50.0pp" in md
    audit = render_unmatched_audit(scored_noisy)
    assert "pr-99999" in audit
    assert "Matched known_false_positives" in audit


def test_snapshot_workspace_materializes_trees_without_mutating_git(mini_repo):
    repo, base_sha, buggy_sha, _fixed_sha = mini_repo
    worktrees_dir = repo / ".git/worktrees"
    assert not worktrees_dir.exists()

    with snapshot_workspace(repo, base_sha, buggy_sha, materialize_trees=True) as ws:
        assert (ws / ".github/agent-review/instructions.md").is_file()
        assert (ws / "base/vllm_ascend/worker/v2/model_runner.py").read_text(encoding="utf-8") == (
            "def run_step(x):\n    return x\n"
        )
        assert "x.item()" in (ws / "head/vllm_ascend/worker/v2/model_runner.py").read_text(encoding="utf-8")
        assert not worktrees_dir.exists()
        ws_path = ws

    assert not ws_path.exists()
