"""Report regressions for conditional denominators and provisional pair audits."""
from __future__ import annotations

import json
import hashlib
from copy import deepcopy
from pathlib import Path

import pytest

from bench.report import main, render_report, render_review_audit, render_unmatched_audit
from bench.schema import BenchmarkCase, FollowupRound, GroundTruthFinding
from bench.scorer import aggregate_scores, score_case


def proven_payload(specs=(("pr-a", 1, False),)):
    """Score real structured runs with frozen diff and case fingerprints."""
    diff = "diff --git a/kernel.py b/kernel.py\n--- a/kernel.py\n+++ b/kernel.py\n@@ -12 +12 @@\n-old\n+new\n"
    diff_digest = hashlib.sha256(diff.encode()).hexdigest()
    scores = []
    for case_id, repeat, seeded in specs:
        gt = GroundTruthFinding(
            "GT-1", "kernel.py", [12, 12], "MUST-FIX", "general", "correctness",
            "The kernel ignores the mask and reads invalid sequence data.", "Apply the mask before reading data.",
            True, "The mask argument is unused in the kernel.", "fixture",
        )
        case = BenchmarkCase(
            case_id, 99999, "Fixture", "fixture", "review_caught", "ci", ["ci"],
            "a" * 40, "b" * 40, "blocked", ground_truth_findings=[gt],
            followup_round=FollowupRound("c" * 40, "Fixed", {"GT-1": "resolved"}, "passed"),
        )
        pred = dict(path=gt.path, line=12, severity=gt.severity, rule=gt.rule,
                    body=f"{gt.summary} {gt.expected_fix}")
        finding = {**pred, "id": "F001", "status": "open"}
        run = {
            "case_id": case_id,
            "provenance": {
                "run_id": f"{case_id}:run{repeat}:fixture", "run_idx": repeat,
                "run_fingerprint": "fixture", "mode_flags": {"max_diff_chars": 80000},
                "snapshots": [dict(base_sha="a" * 40, head_sha=head * 40,
                                   full_diff_sha256=diff_digest, diff_sha256=diff_digest) for head in ("b", "c")],
            },
            "round1": {
                "parsed": {"findings": [pred], "coverage_complete": True}, "gate": "failure",
                "latency_seconds": 1.0,
                "final_state": {"status": "blocked", "coverage_complete": True, "findings": [finding]},
            },
        }
        if seeded is not None:
            run["followup"] = {
                "parsed": {"findings": [], "updates": [{"id": "F001", "status": "resolved"}]},
                "gate": "success", "latency_seconds": 1.0,
                "final_state": {"status": "passed", "coverage_complete": True,
                                "findings": [{**finding, "status": "resolved"}]},
                "input_findings": [finding], "seeded_followup": seeded,
                "seeded_id_map": {"F001": "GT-1"} if seeded else {},
            }
        scores.append(score_case(case, run, Path("unused"), {"general"}, diff_text=diff))
    summary = aggregate_scores(scores)
    return {"cases": scores, "summary": summary, "matcher": "heuristic",
            "matching_contract": summary["matching_contract"],
            "run_meta": {"run_fingerprint": "fixture", "model": "fixture"}}


def legacy_payload():
    """A v0.3 score file, before separate gate and mapping evidence existed."""
    contract = {"scorer_sha256": "fixture-scorer", "matcher": "heuristic"}
    predictions = [
        {"index": 0, "classification": "TP-EXACT", "matched_gt": "GT-1",
         "provisional": False, "path": "kernel.py", "line": 12,
         "severity": "MUST-FIX", "rule": "general", "finding_sha256": "matched-hash",
         "body": "The dense QKV path uses an incorrect stride.",
         "reason": "Location, rule and lexical overlap."},
        {"index": 1, "classification": "FP", "matched_gt": None,
         "provisional": True, "path": "kernel.py", "line": 30,
         "severity": "SHOULD-FIX", "rule": "general", "finding_sha256": "unmatched-hash",
         "body": "The caller drops a required option.", "reason": "Pending semantic audit."},
    ]
    return {
        "run_meta": {"run_fingerprint": "fixture-run", "model": "fixture"},
        "matcher": "heuristic", "matching_contract": contract,
        "summary": {
            "metric_version": "0.3.0", "matching_contract": contract,
            "total_cases": 1, "unique_cases": 1, "quality_cases": 1,
            "layer1_protocol": {"schema_compliance_rate": 1.0, "inline_anchor_valid_rate": 1.0,
                                "rule_grounding_rate": 1.0, "truncation_honesty_rate": None,
                                "latency_mean_s": 2.0, "latency_p95_s": 2.0},
            "layer2_findings": {"total_predictions": 2, "scored_predictions": 2,
                                "must_fix_precision": 1.0, "actionable_rate": 0.5,
                                "must_fix_recall": 1.0, "checklist_recall": None,
                                "general_bug_recall": 1.0, "severity_exact_rate": 1.0,
                                "over_blocking_count": 0, "under_blocking_count": 0,
                                "tp_exact": 1, "tp_partial": 0, "provisional_predictions": 1},
            "layer3_pr_decision": {"verdict_accuracy": 0.5, "false_block_rate": None,
                                   "clean_cases": 0, "nonblocking_cases": 0,
                                   "buggy_pr_catch_rate": 1.0, "noise_per_pr": 1.0},
            "layer4_multi_round": {"followup_cases": 1, "expected_updates": 2,
                                   "fix_verification_accuracy": 1.0, "false_resolves": 0,
                                   "false_keep_opens": 0, "followup_verdict_accuracy": 0.0},
            "by_domain": {}, "by_source_type": {},
        },
        "cases": [{"case_id": "pr-23444", "pr_number": 23444,
                   "run_id": "pr-23444/run1", "primary_domain": "triton", "source_type": "review_caught",
                   "layer2": {"pred_assessments": predictions, "matched_details": [
                       {"gt_id": "GT-1", "pred_index": 0, "match": "EXACT", "gt_severity": "MUST-FIX"}
                   ], "missed_gts": []},
                   "layer3": {"expected_verdict": "blocked", "actual_verdict": "passed"},
                   "layer4": {"seeded_followup": False, "expected_verdict": "passed", "actual_verdict": "blocked"}}],
    }


def modern_payload():
    payload = legacy_payload()
    l3 = payload["summary"]["layer3_pr_decision"]
    l3.update(binary_gate_accuracy=0.75, binary_gate_cases=4,
              binary_gate_disagreements={"expected_passed_blocked": 1, "expected_blocked_passed": 0},
              review_outcome_accuracy=0.5)
    natural = {"followup_cases": 1, "eligible_expected_updates": 4,
               "mapped_expected_updates": 2, "unmapped_expected_updates": 2,
               "explicit_updates": 1, "explicit_correct_updates": 1,
               "carried_updates": 1, "carried_correct_updates": 1,
               "carry_open_updates": 1, "conditional_fix_verification_accuracy": 1.0}
    seeded = {"followup_cases": 1, "eligible_expected_updates": 4,
              "mapped_expected_updates": 4, "unmapped_expected_updates": 0,
              "explicit_updates": 3, "explicit_correct_updates": 2,
              "carried_updates": 1, "carried_correct_updates": 0,
              "carry_open_updates": 1, "conditional_fix_verification_accuracy": 0.5}
    l4 = payload["summary"]["layer4_multi_round"]
    l4.update(followup_cases=2, eligible_expected_updates=8, mapped_expected_updates=6,
              unmapped_expected_updates=2, explicit_updates=4, explicit_correct_updates=3,
              carried_updates=2, carried_correct_updates=1, carry_open_updates=2,
              conditional_fix_verification_accuracy=0.6667,
              binary_gate_accuracy=0.5, binary_gate_cases=2,
              by_mode={"natural": natural, "seeded": seeded})
    payload["cases"][0]["layer3"].update(
        binary_gate="blocked", expected_gate="passed", gate_correct=False, gate_source="commit_status")
    payload["cases"][0]["layer4"].update(
        binary_gate="blocked", expected_gate="passed", gate_correct=False, gate_source="published_state")
    pair = payload["cases"][0]["layer2"]["matched_details"][0]
    pair.update(gt_summary="The optional mask is ignored for mixed sequence lengths.",
                gt_path="kernel.py", gt_line_range=[12, 14], gt_rule="general",
                match_provenance="heuristic", match_confidence="lexical-only",
                candidate_basis="display_anchor")
    payload["cases"][0]["layer2"]["pred_assessments"][0].update(
        provisional=True, semantic_confirmed=False, adjudication_status="pending")
    payload["cases"][0]["layer2"]["candidate_matches"] = [
        {"gt_id": "GT-1", "pred_index": 0, "match": "EXACT", "selected": True,
         "candidate_basis": "display_anchor", "reason": "Same path | lexical overlap"},
        {"gt_id": "GT-2", "pred_index": 0, "match": "PARTIAL", "selected": False,
         "candidate_basis": "defect_locations", "reason": "A competing cause"},
    ]
    return payload


def test_gate_and_review_completion_are_reported_separately():
    report = render_report(modern_payload())
    assert "| Layer 3 | Binary Gate Agreement | 75.0% |" in report
    assert "| Layer 3 | Historical Review-Outcome Agreement | 50.0% |" in report
    assert "## 3. Gate Disagreements" in report
    assert "| R1 | passed | blocked | commit_status | passed |" in report
    assert "not an adjudicated false positive" in report
    assert "False Block Rate" not in report


def test_r2_denominators_and_status_sources_are_visible_by_mode():
    report = render_report(modern_payload())
    assert "| natural | 1 | 4 | 2 | 2 | 1 (1) | 1 (1) | 1 | 100.0% |" in report
    assert "| seeded | 1 | 4 | 4 | 0 | 3 (2) | 1 (0) | 1 | 50.0% |" in report
    assert "| All modes | 2 | 8 | 6 | 2 | 4 (3) | 2 (1) | 2 | 66.7% |" in report
    assert "not end-to-end fix-review accuracy" in report
    assert "does not establish that the model explicitly rechecked" in report
    assert "Multi-Round Fix Verification Accuracy" not in report


def test_legacy_report_preserves_values_without_inventing_gate_or_denominators():
    payload = legacy_payload()
    report = render_report(payload)
    assert "| Layer 3 | Binary Gate Agreement | N/A |" in report
    assert "| Layer 3 | Historical Review-Outcome Agreement | 50.0% |" in report
    assert "| Layer 4 | Conditional/Mapped R2 Status Accuracy | 100.0% |" in report
    assert "| All modes | 1 | N/A | N/A | N/A | N/A (N/A) | N/A (N/A) | N/A | 100.0% |" in report
    assert "Provisional **MUST-FIX Precision**" in report
    assert "2 quality predictions need semantic adjudication" in report
    baseline = deepcopy(payload)
    baseline["summary"]["layer2_findings"]["must_fix_precision"] = 0.5
    with pytest.raises(ValueError, match="rescore"):
        render_report(payload, baseline)


def test_baseline_requires_actual_repeat_and_snapshot_proof():
    payload = proven_payload()
    assert "+0.0pp" in render_report(payload, deepcopy(payload))
    changed = deepcopy(payload)
    changed["cases"][0]["comparison_provenance"]["snapshots"][0]["head_sha"] = "d" * 40
    with pytest.raises(ValueError, match="different snapshots"):
        render_report(changed, payload)
    missing = deepcopy(payload)
    missing["cases"][0].pop("comparison_provenance")
    with pytest.raises(ValueError, match="rescore"):
        render_report(missing, payload)


def test_equal_repeat_counts_do_not_allow_different_repeat_identities():
    baseline = proven_payload((("pr-a", 1, None), ("pr-a", 2, None)))
    current = proven_payload((("pr-a", 1, None), ("pr-a", 3, None)))
    with pytest.raises(ValueError, match="same R1 case/repeat cohort"):
        render_report(current, baseline)


def test_equal_r2_mode_sets_do_not_allow_swapping_modes_between_cases():
    baseline = proven_payload((("pr-a", 1, False), ("pr-b", 1, True)))
    current = proven_payload((("pr-a", 1, True), ("pr-b", 1, False)))
    with pytest.raises(ValueError, match="R2 seeded/natural mode"):
        render_report(current, baseline)


def test_equal_r1_cohorts_do_not_allow_different_r2_cohorts():
    baseline = proven_payload((("pr-a", 1, False), ("pr-b", 1, None)))
    current = proven_payload((("pr-a", 1, None), ("pr-b", 1, False)))
    with pytest.raises(ValueError, match="same R2 case/repeat cohort"):
        render_report(current, baseline)


def test_pair_audit_contains_matched_counterpart_and_unmatched_prediction():
    payload = modern_payload()
    audit = render_review_audit(payload)
    assert "Prediction 0: proposed match to GT-1" in audit
    assert "Prediction 1: unmatched" in audit
    assert "dense QKV path" in audit
    assert "optional mask" in audit
    assert "lexical-only" in audit
    assert "GT-2" in audit
    assert r"Same path \| lexical overlap" in audit
    assert "matched-hash" in audit
    assert "unmatched-hash" in audit
    assert "`NONE` to reject that pair" in audit
    assert "Rejecting a wrong pair does not by itself" in audit


def test_legacy_matched_tp_needs_audit_even_with_provisional_false():
    audit = render_review_audit(legacy_payload())
    assert "Prediction 0: proposed match to GT-1" in audit
    assert "no semantic confirmation recorded" in audit
    assert "Not preserved in this legacy scored file" in audit


def test_human_confirmed_pair_is_not_requested_again_but_model_judgment_is():
    payload = modern_payload()
    prediction = payload["cases"][0]["layer2"]["pred_assessments"][0]
    prediction.update(match_provenance="llm-judge", adjudication_status="model_judged")
    assert "Prediction 0: proposed match" in render_review_audit(payload)
    prediction.update(match_provenance="human", semantic_confirmed=True, adjudication_status="confirmed")
    audit = render_review_audit(payload)
    assert "Prediction 0:" not in audit
    assert "Prediction 1: unmatched" in audit


@pytest.mark.parametrize("provenance", ["heuristic", "llm-judge"])
def test_automated_excluded_identity_is_audited_until_human_confirmed(provenance):
    payload = modern_payload()
    prediction = payload["cases"][0]["layer2"]["pred_assessments"][0]
    prediction.update(classification="OUT_OF_SCOPE", match_provenance=provenance,
                      semantic_confirmed=False, gt_summary="The external alias contract is uncertain.",
                      gt_path="external_guide.md", gt_rule="general", gt_line_range=[10, 12],
                      display_anchor={"path": "display.py", "line": 30})
    prediction.pop("path")
    prediction.pop("line")
    # Excluded matches intentionally do not enter scored matched_details.
    payload["cases"][0]["layer2"]["matched_details"] = []
    payload["cases"][0]["layer2"]["pred_assessments"] = [prediction]
    audit = render_review_audit(payload)
    assert "Prediction 0: proposed match to GT-1" in audit
    assert "external alias contract" in audit
    assert "`external_guide.md`" in audit
    assert "`display.py:30`" in audit
    prediction.update(match_provenance="human", semantic_confirmed=True)
    assert "Prediction 0:" not in render_review_audit(payload)


def test_cli_can_export_full_and_legacy_audits_together(tmp_path):
    scored = tmp_path / "scored.json"
    scored.write_text(json.dumps(modern_payload()), encoding="utf-8")
    report = tmp_path / "out/report.md"
    audit = tmp_path / "out/audit.md"
    unmatched = tmp_path / "out/unmatched.md"
    assert main(["--scored", str(scored), "--out-md", str(report),
                 "--out-audit", str(audit), "--out-unmatched", str(unmatched)]) == 0
    assert "Conditional/Mapped R2" in report.read_text()
    assert "Prediction 0: proposed match to GT-1" in audit.read_text()
    assert "idx=0" not in unmatched.read_text()
    assert "idx=1" in unmatched.read_text()
    assert render_unmatched_audit(modern_payload()) == unmatched.read_text()
