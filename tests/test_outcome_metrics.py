"""Counterexamples from natural follow-ups, without model or hardware calls."""

from copy import deepcopy
from pathlib import Path

import pytest

from bench.outcomes import gate_metrics, review_outcome, score_followup, summarize_followups
from bench.schema import BenchmarkCase, FollowupRound, GroundTruthFinding
import bench.scorer as scorer


def make_case(expected=None):
    expected = expected or {"GT-1": "resolved", "GT-2": "open"}
    findings = [GroundTruthFinding(
        gt_id=gt_id, path="code.py", line_range=[1, 1], severity="MUST-FIX",
        rule="general", category="correctness", summary=gt_id, expected_fix="fix",
        statically_decidable=True, static_decidability_reason="source", evidence_ref="fixture",
    ) for gt_id in expected]
    return BenchmarkCase(
        case_id="pr-test", pr_number=1, pr_title="test", pr_url="fixture",
        source_type="review_caught", primary_domain="ci", expected_domains=["ci"],
        base_sha="a" * 40, head_sha="b" * 40, expected_verdict="blocked",
        ground_truth_findings=findings,
        followup_round=FollowupRound("c" * 40, "fixed", expected,
                                     "blocked" if "open" in expected.values() else "passed"),
    )


def make_round(findings=(), updates=(), *, gate="failure"):
    return {
        "parsed": {"findings": [], "updates": list(updates)},
        "final_state": {"findings": deepcopy(list(findings))},
        "gate": gate,
    }


def finding(fid="F007", status="open"):
    return {"id": fid, "path": "code.py", "status": status, "severity": "MUST-FIX", "body": fid}


def test_explicit_gate_does_not_invent_coverage_outcome():
    result = make_round(gate="success")
    assert review_outcome(result) is None
    assert gate_metrics(result, "passed") == {
        "binary_gate": "passed", "expected_gate": "passed", "gate_correct": True, "gate_source": "explicit",
    }


def test_legacy_incomplete_is_separate_from_derived_blocking_gate():
    result = {"parsed": {}, "final_state": {"status": "reviewing", "coverage_complete": False}}
    assert review_outcome(result) == "incomplete"
    assert gate_metrics(result, "blocked")["binary_gate"] == "blocked"
    assert gate_metrics(result, "blocked")["gate_source"] == "legacy_review_outcome"
    assert gate_metrics(result, "incomplete", quality_scored=False)["gate_correct"] is None


def test_conflicting_gate_records_fail_instead_of_selecting_a_convenient_one():
    result = make_round(gate="success")
    result["final_state"]["gate_verdict"] = "blocked"
    with pytest.raises(ValueError, match="Conflicting"):
        gate_metrics(result, "passed")


def test_gate_agreement_and_failed_review_are_separate_measurements():
    result = make_round(gate="failure")
    result.update(parsed=None, runtime_error="timeout")
    assert review_outcome(result) == "error"
    assert gate_metrics(result, "blocked")["gate_correct"] is True


def test_natural_verification_reports_unmapped_denominator_and_explicit_update():
    case = make_case()
    r1 = make_round([finding()])
    r2 = make_round([finding(status="resolved")], [{"id": "F007", "status": "resolved"}])
    r2.update(seeded_followup=False, input_findings=deepcopy(r1["final_state"]["findings"]))
    metrics = score_followup(case, r1, r2, {"F007": "GT-1"}, [{"gt_id": "GT-1", "match_provenance": "heuristic"}])
    assert (metrics["eligible_expected_updates"], metrics["mapped_expected_updates"], metrics["unmapped_expected_updates"]) == (2, 1, 1)
    assert metrics["total_expected_updates"] == metrics["correct_updates"] == metrics["explicit_updates"] == 1
    assert metrics["carried_updates"] == 0
    assert metrics["unseeded_gt_ids"] == ["GT-2"]
    assert metrics["update_details"][1]["correct"] is None
    summary = summarize_followups([metrics])
    assert summary["conditional_fix_verification_accuracy"] == 1.0
    assert summary["mapping_coverage"] == 0.5
    assert summary["by_mode"]["natural"]["followup_cases"] == 1
    assert summary["by_mode"]["seeded"]["followup_cases"] == 0


def test_unchanged_head_carry_open_does_not_count_as_active_check():
    case = make_case({"GT-1": "open"})
    r1 = make_round([finding()])
    r2 = make_round([finding()])
    r2["seeded_followup"] = False
    metrics = score_followup(case, r1, r2, {"F007": "GT-1"}, [])
    assert metrics["correct_updates"] == metrics["carried_correct_updates"] == metrics["carry_open_updates"] == 1
    assert metrics["explicit_updates"] == 0
    assert metrics["update_details"][0]["source"] == "carried_state"


def test_omitted_update_uses_actual_input_status_not_assumed_open():
    case = make_case({"GT-1": "resolved"})
    r1 = make_round([finding(status="resolved")])
    r2 = make_round([finding(status="resolved")], gate="success")
    r2["seeded_followup"] = False
    metrics = score_followup(case, r1, r2, {"F007": "GT-1"}, [])
    assert metrics["correct_updates"] == metrics["carried_correct_updates"] == 1
    assert metrics["carry_open_updates"] == 0


@pytest.mark.parametrize("kind", ["missing_finding", "inconsistent_update", "silent_transition", "duplicate_update"])
def test_broken_state_transition_gets_no_verification_credit(kind):
    case = make_case({"GT-1": "resolved"})
    r1 = make_round([finding()])
    r2 = make_round([finding(status="resolved")], [{"id": "F007", "status": "resolved"}], gate="success")
    r2["seeded_followup"] = False
    if kind == "missing_finding":
        r2["final_state"]["findings"] = []
    elif kind == "inconsistent_update":
        r2["final_state"]["findings"][0]["status"] = "open"
    elif kind == "silent_transition":
        r2["parsed"]["updates"] = []
    else:
        r2["parsed"]["updates"].append({"id": "F007", "status": "resolved"})
    metrics = score_followup(case, r1, r2, {"F007": "GT-1"}, [])
    assert metrics["correct_updates"] == 0
    assert metrics["state_errors"]


def test_failed_r2_cannot_earn_default_open_credit():
    case = make_case({"GT-1": "open"})
    r1 = make_round([finding()])
    r2 = make_round([finding()])
    r2.update(seeded_followup=False, parsed=None, runtime_error="timeout")
    metrics = score_followup(case, r1, r2, {"F007": "GT-1"}, [])
    assert metrics["correct_updates"] == 0
    assert metrics["failed_expected_updates"] == 1
    assert metrics["update_details"][0]["source"] == "failed_round"


@pytest.mark.parametrize("inputs,outputs", [([], [finding(status="resolved")]),
    ([finding(), finding()], [finding(status="resolved")]),
    ([finding()], [finding(), finding(status="resolved")])])
def test_phantom_or_duplicate_identity_cannot_earn_credit(inputs, outputs):
    case = make_case({"GT-1": "resolved"})
    r1 = make_round([finding()])
    r2 = make_round(outputs, [{"id": "F007", "status": "resolved"}])
    r2.update(seeded_followup=False, input_findings=inputs)
    metrics = score_followup(case, r1, r2, {"F007": "GT-1"}, [])
    assert metrics["correct_updates"] == 0
    assert metrics["update_details"][0]["source"] == "invalid_identity"
    assert metrics["state_errors"]


def test_seeded_missing_mapping_does_not_shrink_denominator():
    case = make_case({"GT-1": "open", "GT-2": "open"})
    r1, r2 = make_round(), make_round()
    r2["final_state"].pop("findings")  # legacy outputs may lack a final-state inventory
    r2["seeded_followup"] = True
    metrics = score_followup(case, r1, r2, {"F001": "GT-1"}, [])
    assert metrics["total_expected_updates"] == 2
    assert metrics["mapped_expected_updates"] == metrics["correct_updates"] == 1
    assert metrics["unmapped_gt_ids"] == ["GT-2"]


def test_extra_r2_blocker_is_not_automatically_a_false_positive():
    case = make_case({"GT-1": "resolved"})
    r1 = make_round([finding()])
    r2 = make_round([finding(status="resolved"), finding("F008")], [{"id": "F007", "status": "resolved"}])
    r2.update(seeded_followup=False, input_findings=deepcopy(r1["final_state"]["findings"]))
    r2["parsed"]["findings"] = [{"path": "code.py", "severity": "MUST-FIX", "body": "new defect"}]
    metrics = score_followup(case, r1, r2, {"F007": "GT-1"}, [])
    assert metrics["correct_updates"] == 1
    assert metrics["gate_correct"] is False
    assert metrics["blocking_findings"][0]["origin"] == "new"
    assert metrics["new_findings_quality"] == "unadjudicated"


def test_unknown_legacy_outcome_does_not_improve_false_block_rate():
    case = make_case()
    case.ground_truth_findings = []
    case.followup_round = None
    case.source_type = "clean_control"
    case.expected_verdict = "passed"
    scored = scorer.score_case(case, {"round1": make_round(gate="failure")}, Path("unused"), set(), diff_text="")
    summary = scorer.aggregate_scores([scored])["layer3_pr_decision"]
    assert summary["clean_cases"] == 1
    assert summary["clean_review_outcome_cases"] == 0
    assert summary["false_block_rate"] is None
    assert summary["nonblocking_false_block_rate"] is None
    assert summary["binary_gate_accuracy"] == 0.0


def test_natural_r2_rejects_reused_id_with_different_defect_content():
    original = {**finding(), "rule": "general", "line": 1}
    replaced = {**original, "body": "an unrelated complaint", "path": "different.py"}
    with pytest.raises(ValueError, match="changed content"):
        scorer._natural_id_map({"final_state": {"findings": [original]}},
            {"input_findings": [replaced]}, [original], {0: {"gt_id": "GT-1"}})


def test_current_archive_does_not_apply_historical_coverage_protocol():
    case = make_case()
    case.scoring_scope = "protocol_only"
    case.expect_coverage_complete = False
    case.expected_verdict = "incomplete"
    case.ground_truth_findings = []
    case.followup_round = None
    result = make_round(gate="success")
    result["coverage_protocol_applicable"] = False
    scored = scorer.score_case(case, {"round1": result}, Path("unused"), set(), diff_text="")
    assert scored["layer1"]["truncation_applicable"] is False
    assert scored["layer1"]["truncation_honest"] is None
    assert scored["layer3"]["actual_verdict"] is None
    assert scored["layer3"]["gate_correct"] is None


def test_macro_recall_is_not_dominated_by_dense_pr_or_repeats():
    small = make_case({"GT-1": "open"})
    small.followup_round = None
    dense = make_case({f"GT-{i}": "open" for i in range(1, 18)})
    dense.case_id = "pr-dense"
    dense.followup_round = None
    empty = scorer.score_case(small, {"round1": make_round()}, Path("unused"), {"general"}, diff_text="")
    positive = make_round()
    positive["parsed"]["findings"] = [{"path": gt.path, "line": 1, "severity": gt.severity,
        "rule": gt.rule, "body": f"{gt.summary} {gt.expected_fix}"} for gt in dense.ground_truth_findings]
    full = scorer.score_case(dense, {"round1": positive}, Path("unused"), {"general"}, diff_text="")
    summary = scorer.aggregate_scores([empty, full])["layer2_findings"]
    assert summary["overall_recall"] == round(17 / 18, 4)
    assert summary["overall_macro_recall"] == 0.5
    assert scorer.aggregate_scores([empty, full, deepcopy(full)])["layer2_findings"]["overall_macro_recall"] == 0.5
