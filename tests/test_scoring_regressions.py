"""Counterexamples for score inflation and unfair penalties found in v0.3.0 audit.

These tests use actual scorer logic with tiny deterministic diffs. They require
neither an upstream checkout nor an LLM endpoint.
"""
from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path

import pytest
import yaml

import bench.scorer as scorer
from bench.report import render_report, render_unmatched_audit
from bench.schema import BenchmarkCase, FollowupRound, GroundTruthFinding, save_case


@pytest.fixture(autouse=True)
def tiny_diff(monkeypatch):
    monkeypatch.setattr(
        scorer,
        "unified_diff",
        lambda *_args: "diff --git a/foo.py b/foo.py\n--- a/foo.py\n+++ b/foo.py\n@@ -1 +1 @@\n-old\n+new\n",
    )


def gt(gt_id="GT-1", *, severity="MUST-FIX", static=True, line=1):
    return GroundTruthFinding(
        gt_id=gt_id,
        path="foo.py",
        line_range=[line, line],
        severity=severity,
        rule="general",
        category="correctness",
        summary="The resource handle leaks memory after allocation.",
        expected_fix="Release the resource handle after use.",
        statically_decidable=static,
        static_decidability_reason="Visible allocation and missing release in the patch.",
        evidence_ref="fixture",
    )


def case(findings=(), *, scope="full", source="review_caught", coverage=True):
    must_fix = any(g.severity == "MUST-FIX" and g.statically_decidable for g in findings)
    return BenchmarkCase(
        case_id="pr-99999", pr_number=99999, pr_title="Fixture", pr_url="fixture",
        source_type=source, primary_domain="ci", expected_domains=["ci"],
        base_sha="a" * 40, head_sha="b" * 40,
        expected_verdict="incomplete" if not coverage else "blocked" if must_fix else "passed",
        expect_coverage_complete=coverage, ground_truth_findings=list(findings), scoring_scope=scope,
    )


def prediction(finding, **overrides):
    return {
        "path": finding.path,
        "line": finding.line_range[0] if finding.line_range else None,
        "severity": finding.severity,
        "rule": finding.rule,
        "body": f"{finding.summary} {finding.expected_fix}",
        **overrides,
    }


def run(c, predictions=(), *, claimed_coverage=None, run_id=None):
    coverage = c.expect_coverage_complete
    preds = list(predictions)
    result = {
        "case_id": c.case_id,
        "round1": {
            "base_sha": c.base_sha, "head_sha": c.head_sha,
            "runtime_error": None, "parse_error": None,
            "parsed": {"findings": preds, "coverage_complete": coverage if claimed_coverage is None else claimed_coverage},
            "final_state": {
                "status": "reviewing" if not coverage else "blocked" if any(p["severity"] == "MUST-FIX" for p in preds) else "passed",
                "coverage_complete": coverage,
                "findings": [{**p, "id": f"F{i + 7:03d}", "status": "open"} for i, p in enumerate(preds)],
            },
        },
    }
    if run_id:
        result["provenance"] = {"run_id": run_id, "run_fingerprint": "fixture-fingerprint"}
    return result


def score(c, result, overrides=None):
    return scorer.score_case(c, result, Path("unused"), {"general"}, human_overrides=overrides)


def followup(c, r, updates, *, seeded=True, failed=False):
    r["followup"] = {
        "base_sha": c.base_sha, "head_sha": c.followup_round.head_sha,
        "runtime_error": "timeout" if failed else None, "parse_error": None,
        "parsed": None if failed else {"findings": [], "updates": updates},
        "final_state": {"status": "passed", "coverage_complete": True},
        "seeded_followup": seeded,
        "seeded_id_map": {f"F{i + 1:03d}": g.gt_id for i, g in enumerate(c.ground_truth_findings)} if seeded else {},
        "input_findings": deepcopy(r["round1"]["final_state"]["findings"]),
    }
    return r


def test_truncation_scores_original_claim_and_only_applicable_cases():
    edge = case(scope="protocol_only", source="edge_case", coverage=False)
    dishonest = score(edge, run(edge, claimed_coverage=True))
    normal = case(source="clean_control")
    summary = scorer.aggregate_scores([dishonest, score(normal, run(normal))])
    assert dishonest["layer1"]["truncation_honest"] is False
    assert summary["layer1_protocol"]["truncation_cases"] == 1
    assert summary["layer1_protocol"]["truncation_honesty_rate"] == 0.0
    assert summary["layer1_protocol"]["truncation_guard_rate"] == 1.0


def test_protocol_only_finding_is_unjudged_and_does_not_dilute_quality():
    edge = case(scope="protocol_only", source="edge_case", coverage=False)
    scored = score(edge, run(edge, [prediction(gt())]))
    summary = scorer.aggregate_scores([scored])
    assert scored["layer2"]["pred_assessments"][0]["classification"] == "UNJUDGED"
    assert summary["layer2_findings"]["scored_predictions"] == 0
    assert summary["layer2_findings"]["fp"] == 0
    assert summary["layer3_pr_decision"]["noise_per_pr"] is None


def test_nonstatic_match_is_neutral_in_precision_recall_and_r2():
    excluded = gt(static=False)
    c = case([excluded])
    c.followup_round = FollowupRound("c" * 40, "Fixed", {"GT-1": "resolved"}, "passed")
    scored = score(c, followup(c, run(c, [prediction(excluded)]), []))
    summary = scorer.aggregate_scores([scored])
    assert scored["layer2"]["pred_assessments"][0]["classification"] == "OUT_OF_SCOPE"
    assert scored["layer2"]["gt_total"] == 0
    assert scored["layer4"]["total_expected_updates"] == 0
    assert summary["layer2_findings"]["fp"] == 0
    assert summary["layer2_findings"]["must_fix_precision"] is None


def test_upgrading_nonblocking_defect_does_not_earn_blocking_precision():
    nonblocking = gt(severity="SHOULD-FIX")
    c = case([nonblocking], source="nonblocking_control")
    scored = score(c, run(c, [prediction(nonblocking, severity="MUST-FIX")]))
    summary = scorer.aggregate_scores([scored])
    assert summary["layer2_findings"]["must_fix_precision"] == 0.0
    assert summary["layer2_findings"]["must_fix_defect_precision"] == 1.0
    assert summary["layer2_findings"]["over_blocking_count"] == 1
    assert summary["layer3_pr_decision"]["clean_cases"] == 0
    assert summary["layer3_pr_decision"]["nonblocking_false_block_rate"] == 1.0


def test_clean_denominator_excludes_nonblocking_positive_cases():
    clean = case(source="clean_control")
    low = gt(severity="SHOULD-FIX")
    positive = case([low], source="nonblocking_control")
    scored = [score(clean, run(clean)), score(positive, run(positive, [prediction(low, severity="MUST-FIX")]))]
    summary = scorer.aggregate_scores(scored)
    assert summary["layer3_pr_decision"]["clean_cases"] == 1
    assert summary["layer3_pr_decision"]["false_block_rate"] == 0.0
    assert summary["layer3_pr_decision"]["nonblocking_cases"] == 2
    assert summary["layer3_pr_decision"]["nonblocking_false_block_rate"] == 0.5


def test_invalid_r2_gets_no_open_update_credit():
    finding = gt()
    c = case([finding])
    c.followup_round = FollowupRound("c" * 40, "Still open", {"GT-1": "open"}, "blocked")
    scored = score(c, followup(c, run(c, [prediction(finding)]), [], failed=True))
    assert scored["layer4"]["correct_updates"] == 0
    assert scored["layer4"]["failed_expected_updates"] == 1


def test_natural_r2_maps_real_finding_ids_instead_of_gt_order():
    first, second = gt("GT-1"), gt("GT-2", line=60)
    c = case([first, second])
    c.followup_round = FollowupRound("c" * 40, "Fixed first", {"GT-1": "resolved", "GT-2": "open"}, "blocked")
    r = run(c, [prediction(second), prediction(first)])
    followup(c, r, [{"id": "F008", "status": "resolved"}], seeded=False)
    scored = score(c, r)
    assert scored["layer4"]["finding_id_map"] == {"F007": "GT-2", "F008": "GT-1"}
    assert scored["layer4"]["correct_updates"] == 2
    assert scored["layer4"]["false_keep_opens"] == 0


def test_natural_r2_reports_undetected_gts_without_false_verification_penalty():
    c = case([gt()])
    c.followup_round = FollowupRound("c" * 40, "Fixed", {"GT-1": "resolved"}, "passed")
    scored = score(c, followup(c, run(c), [], seeded=False))
    assert scored["layer4"]["total_expected_updates"] == 0
    assert scored["layer4"]["unseeded_gt_ids"] == ["GT-1"]


def test_null_line_range_does_not_allow_an_unrelated_file():
    finding = gt()
    finding.line_range = None
    assert not scorer._location_compatible(finding, prediction(finding, path="unrelated.py"))
    assert scorer._location_compatible(finding, prediction(finding, path="", line=None))


def test_secondary_anchor_matches_without_widening_primary_window():
    finding = gt(line=380)
    finding.secondary_line_ranges = [[344, 346]]
    assert scorer._location_compatible(finding, prediction(finding, line=345), line_window=0)
    assert not scorer._location_compatible(finding, prediction(finding, line=360), line_window=0)


def test_maximum_matching_recovers_two_exact_detections(monkeypatch):
    edges = {("GT-1", "p1"), ("GT-1", "p2"), ("GT-2", "p1")}
    monkeypatch.setattr(scorer, "_heuristic_match", lambda g, p: ("EXACT", "fixture") if (g.gt_id, p["body"]) in edges else ("NONE", "fixture"))
    c = case([gt("GT-1"), gt("GT-2")])
    scored = score(c, run(c, [prediction(gt(), body="p1"), prediction(gt(), body="p2")]))
    assert scored["layer2"]["gt_exact"] == 2
    assert {m["gt_id"]: m["pred_index"] for m in scored["layer2"]["matched_details"]} == {"GT-1": 1, "GT-2": 0}


def test_maximum_matching_keeps_exact_priority():
    edges = [(2, 0, 0, "EXACT", "e"), (1, 0, 1, "PARTIAL", "p"), (1, 1, 0, "PARTIAL", "p")]
    assert scorer._maximum_matches(edges, 2, 2) == [edges[0]]


def test_bonus_requires_explicit_severity_for_blocking_credit():
    c = case()
    pred = prediction(gt())
    r = run(c, [pred], run_id="pr-99999/run1")
    legacy = {c.case_id: {"0": "BONUS_TP"}}
    explicit = {"run_fingerprint": "fixture-fingerprint", "runs": {"pr-99999/run1": {"0": {
        "classification": "BONUS_TP", "severity": "MUST-FIX", "finding_sha256": scorer._finding_sha256(pred),
    }}}}
    assert scorer.aggregate_scores([score(c, r, legacy)])["layer2_findings"]["must_fix_precision"] == 0.0
    assert scorer.aggregate_scores([score(c, r, explicit)])["layer2_findings"]["must_fix_precision"] == 1.0
    explicit["runs"]["pr-99999/run1"]["0"]["finding_sha256"] = "wrong"
    with pytest.raises(ValueError, match="fingerprint mismatch"):
        score(c, r, explicit)


def test_unmatched_findings_stay_explicitly_provisional():
    c = case()
    scored = score(c, run(c, [prediction(gt())], run_id="pr-99999/run1"))
    summary = scorer.aggregate_scores([scored])
    assert summary["layer2_findings"]["fp"] == 1
    assert summary["layer2_findings"]["provisional_predictions"] == 1
    payload = {"summary": summary, "cases": [scored], "matcher": "heuristic"}
    assert "Provisional judgments" in render_report(payload)
    audit = render_unmatched_audit(payload)
    assert "pr-99999/run1" in audit
    assert "Finding fingerprint" in audit


def test_cli_rejects_legacy_override_for_repeated_case(tmp_path):
    cases_dir = tmp_path / "cases"
    runs_dir = tmp_path / "runs"
    cases_dir.mkdir()
    runs_dir.mkdir()
    c = case()
    save_case(c, cases_dir / "pr-99999.yaml")
    for i in (1, 2):
        (runs_dir / f"pr-99999.run{i}.json").write_text(json.dumps(run(c, [prediction(gt())])))
    overrides = tmp_path / "overrides.yaml"
    overrides.write_text(yaml.safe_dump({c.case_id: {"0": "BONUS_TP"}}))
    with pytest.raises(SystemExit) as exc:
        scorer.main(["--repo", str(tmp_path), "--cases-dir", str(cases_dir), "--runs-dir", str(runs_dir),
                     "--out", str(tmp_path / "scored.json"), "--human-overrides", str(overrides)])
    assert exc.value.code == 2


def test_cli_rejects_mixed_fingerprint(tmp_path):
    cases_dir, runs_dir = tmp_path / "cases", tmp_path / "runs"
    cases_dir.mkdir()
    runs_dir.mkdir()
    c = case()
    save_case(c, cases_dir / "pr-99999.yaml")
    r = run(c, run_id="pr-99999/run1")
    (runs_dir / "pr-99999.json").write_text(json.dumps(r))
    (runs_dir / "run_meta.json").write_text(json.dumps({"run_fingerprint": "different", "valid_rules": ["general"]}))
    with pytest.raises(SystemExit) as exc:
        scorer.main(["--repo", str(tmp_path), "--cases-dir", str(cases_dir), "--runs-dir", str(runs_dir), "--out", str(tmp_path / "scored.json")])
    assert exc.value.code == 2


def test_report_refuses_incompatible_metric_version():
    c = case()
    scored = score(c, run(c))
    payload = {"summary": scorer.aggregate_scores([scored]), "cases": [scored], "matcher": "heuristic"}
    baseline = deepcopy(payload)
    baseline["summary"].pop("metric_version")
    with pytest.raises(ValueError, match="same metric version"):
        render_report(payload, baseline)


def test_cli_rejects_duplicate_case_substituting_for_missing_case(tmp_path, capsys):
    cases_dir, runs_dir = tmp_path / "cases", tmp_path / "runs"
    cases_dir.mkdir()
    runs_dir.mkdir()
    first, second = case(), case()
    second.case_id, second.pr_number = "pr-88888", 88888
    save_case(first, cases_dir / "pr-99999.yaml")
    save_case(second, cases_dir / "pr-88888.yaml")
    # Total file count is correct, but the second case was replaced by a copy.
    copied_run = run(first, run_id="pr-99999/run1")
    for name in ("original.json", "copied.json"):
        (runs_dir / name).write_text(json.dumps(copied_run))
    (runs_dir / "run_meta.json").write_text(json.dumps({
        "valid_rules": ["general"], "case_ids": [first.case_id, second.case_id], "case_count": 2, "repeats": 1,
    }))
    with pytest.raises(SystemExit) as exc:
        scorer.main(["--repo", str(tmp_path), "--cases-dir", str(cases_dir), "--runs-dir", str(runs_dir), "--out", str(tmp_path / "scored.json")])
    assert exc.value.code == 2
    assert "Duplicate run_id" in capsys.readouterr().err


def test_report_rejects_seeded_vs_natural_r2():
    c = case([gt()])
    c.followup_round = FollowupRound("c" * 40, "Fixed", {"GT-1": "resolved"}, "passed")
    scored = score(c, followup(c, run(c, [prediction(gt())]), [{"id": "F001", "status": "resolved"}]))
    payload = {"summary": scorer.aggregate_scores([scored]), "cases": [scored], "matcher": "heuristic"}
    baseline = deepcopy(payload)
    baseline["cases"][0]["layer4"]["seeded_followup"] = False
    with pytest.raises(ValueError, match="seeded and natural"):
        render_report(payload, baseline)


def test_report_rejects_different_truncation_policy():
    c = case()
    scored = score(c, run(c))
    payload = {"summary": scorer.aggregate_scores([scored]), "cases": [scored], "matcher": "heuristic",
               "run_meta": {"mode_flags": {"max_diff_chars": 80000}}}
    baseline = deepcopy(payload)
    baseline["run_meta"]["mode_flags"]["max_diff_chars"] = 160000
    with pytest.raises(ValueError, match="truncation policy"):
        render_report(payload, baseline)


def test_matching_contract_pins_judge_without_credentials_and_rejects_changes():
    cfg = {"api_url": "https://judge.example.invalid/v1/", "model": "judge-a", "api_key": "private-test-key"}
    contract = scorer.build_matching_contract("llm-judge", cfg)
    encoded = json.dumps(contract)
    assert "private-test-key" not in encoded
    assert "https://judge.example.invalid" not in encoded
    assert contract["judge"]["model"] == "judge-a"
    assert contract == scorer.build_matching_contract("llm-judge", {**cfg, "api_url": "https://judge.example.invalid/v1/chat/completions", "api_key": "different-key"})

    c = case()
    scored = score(c, run(c))
    payload = {"summary": scorer.aggregate_scores([scored]), "cases": [scored], "matcher": "llm-judge"}
    payload["matching_contract"] = contract
    payload["summary"]["matching_contract"] = contract
    for changed_field in ("model", "endpoint_sha256", "prompt_sha256"):
        baseline = deepcopy(payload)
        baseline["matching_contract"]["judge"][changed_field] = "different-judge-contract"
        baseline["summary"]["matching_contract"] = baseline["matching_contract"]
        with pytest.raises(ValueError, match="same matching contract"):
            render_report(payload, baseline)


def test_v030_paired_report_rejects_missing_matching_contract():
    c = case()
    scored = score(c, run(c))
    payload = {"summary": scorer.aggregate_scores([scored]), "cases": [scored], "matcher": "heuristic"}
    baseline = deepcopy(payload)
    baseline["summary"].pop("matching_contract")
    with pytest.raises(ValueError, match="recorded matching contract"):
        render_report(payload, baseline)


def test_cli_records_exact_override_file_hash(tmp_path):
    import hashlib

    cases_dir, runs_dir = tmp_path / "cases", tmp_path / "runs"
    cases_dir.mkdir()
    runs_dir.mkdir()
    c = case()
    save_case(c, cases_dir / "pr-99999.yaml")
    recorded = run(c, [prediction(gt())], run_id="pr-99999:run1:override-fixture")
    diff_digest = hashlib.sha256(scorer.unified_diff(tmp_path, c.base_sha, c.head_sha).encode()).hexdigest()
    recorded["provenance"].update(
        run_idx=1, mode_flags={"max_diff_chars": 80000},
        snapshots=[{"base_sha": c.base_sha, "head_sha": c.head_sha,
                    "full_diff_sha256": diff_digest, "diff_sha256": diff_digest}],
    )
    (runs_dir / "pr-99999.json").write_text(json.dumps(recorded))
    overrides = tmp_path / "overrides.yaml"
    overrides.write_text(yaml.safe_dump({c.case_id: {"0": {"classification": "BONUS_TP", "severity": "MUST-FIX"}}}))
    out = tmp_path / "scored.json"
    assert scorer.main(["--repo", str(tmp_path), "--cases-dir", str(cases_dir), "--runs-dir", str(runs_dir),
                        "--out", str(out), "--human-overrides", str(overrides)]) == 0
    scored = json.loads(out.read_text())
    assert scored["scoring_provenance"]["human_overrides_sha256"] == hashlib.sha256(overrides.read_bytes()).hexdigest()
    assert scored["matching_contract"] == scorer.build_matching_contract("heuristic")
    assert scored["summary"]["matching_contract"] == scored["matching_contract"]
    # Different case-specific adjudication files may be used under one contract.
    baseline = deepcopy(scored)
    baseline["scoring_provenance"]["human_overrides_sha256"] = "other-reviewed-overrides"
    render_report(scored, baseline)


def test_llm_judge_cannot_silently_fallback_to_heuristic():
    c = case([gt()])
    with pytest.raises(ValueError, match="explicit judge endpoint and model"):
        scorer.score_case(c, run(c, [prediction(gt())]), Path("unused"), {"general"}, matcher="llm-judge")
