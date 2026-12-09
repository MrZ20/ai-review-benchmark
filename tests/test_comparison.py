"""Guard common-sample comparisons against cohort, identity and provenance bias."""

from __future__ import annotations

from copy import deepcopy
import hashlib
import json

import pytest

from bench.compare import compare_scores, main, render_comparison
from bench.report import render_report


CONTRACT = {"version": "matching-contract-v1", "matcher": "heuristic", "scorer_sha256": "a" * 64}


def case(case_id="pr-common", *, repeat=1, hits=1, total=2, latency=10.0, followup=False, scope="full"):
    snapshots = [
        {"base_sha": "1" * 40, "head_sha": "2" * 40, "full_diff_sha256": "3" * 64, "diff_sha256": "4" * 64},
        {"base_sha": "1" * 40, "head_sha": "5" * 40, "full_diff_sha256": "6" * 64, "diff_sha256": "7" * 64},
    ]
    gate = {"binary_gate": "passed", "expected_gate": "passed", "gate_correct": True, "gate_source": "explicit"}
    return {
        "case_id": case_id, "run_id": f"{case_id}:run{repeat}:experiment-a", "scoring_scope": scope,
        "matching_contract": deepcopy(CONTRACT),
        "comparison_provenance": {
            "version": "case-comparison-v1", "run_idx": repeat,
            "case_sha256": hashlib.sha256(f"{case_id}:GT={total}".encode()).hexdigest(),
            "snapshots": snapshots[:2 if followup else 1], "diff_policy": "bounded", "max_diff_chars": 80000,
        },
        "layer1": {"latency_seconds": latency},
        "layer2": {"gt_total": total, "gt_matched": hits, "gt_exact": hits,
                   "gt_must_fix_total": total, "gt_must_fix_matched": hits},
        "layer3": deepcopy(gate),
        "layer4": {**gate, "seeded_followup": False, "latency_seconds": 5.0} if followup else None,
    }


def payload(*cases):
    return {
        "cases": list(cases), "metric_version": "0.3.0", "matcher": "heuristic",
        "matching_contract": deepcopy(CONTRACT),
        "summary": {"metric_version": "0.3.0", "matching_contract": deepcopy(CONTRACT)},
        "run_meta": {"model": "model-a", "engine": "cmd", "mode_flags": {"max_diff_chars": 80000}},
    }


def test_added_dense_case_cannot_create_a_paired_recall_improvement():
    old = payload(case())
    new = payload(case(), case("pr-added-17-gt", hits=17, total=17))
    result = compare_scores(old, new)
    assert result["status"] == "verified"
    assert result["inventory"]["case_ids"] == {"common": ["pr-common"], "added": ["pr-added-17-gt"], "removed": []}
    recall = result["quality"]["recall_r1"]
    assert recall["baseline"]["overall"]["micro"] == 0.5
    assert recall["current"]["overall"]["total"] == 2
    assert recall["delta"]["overall"] == {"micro": 0.0, "macro": 0.0}
    # The full-cohort A/B API must remain strict.
    with pytest.raises(ValueError, match="same cases and repeat counts"):
        render_report(new, old)


def test_removed_cases_and_repeats_are_listed_and_never_in_delta():
    old = payload(case("pr-a"), case("pr-a", repeat=2), case("pr-removed"))
    new = payload(case("pr-a", repeat=2), case("pr-added"))
    result = compare_scores(old, new)
    assert result["inventory"]["case_ids"]["removed"] == ["pr-removed"]
    assert result["inventory"]["case_runs"]["common"] == [{"case_id": "pr-a", "run_idx": 2}]
    assert result["quality"]["recall_r1"]["current"]["overall"]["total"] == 2
    assert {r["case_id"] for r in result["inventory"]["case_runs"]["removed"]} == {"pr-a", "pr-removed"}


def test_repeats_pair_by_recorded_index_not_order_or_experiment_run_id():
    old = payload(case(repeat=1, latency=10), case(repeat=2, latency=100))
    new = payload(case(repeat=2, latency=50), case(repeat=1, latency=20))
    for c in new["cases"]:
        c["run_id"] = c["run_id"].replace("experiment-a", "experiment-b")
    result = compare_scores(old, new)
    latency = result["latency"]["R1"]
    # Pair ratios are 2.0 and 0.5, not the ratio of cohort medians (35/55).
    assert latency["current_over_baseline_ratio"]["p50"] == 1.25
    assert latency["current_over_baseline_ratio"]["p90"] == pytest.approx(1.85)
    assert latency["baseline"]["p90"] == 91.0


@pytest.mark.parametrize("allow", [False, True])
def test_duplicate_case_repeat_is_always_rejected(allow):
    old = payload(case(), case())
    old["cases"][1]["run_id"] = "another-run-id"
    with pytest.raises(ValueError, match="duplicate or ambiguous"):
        compare_scores(old, payload(case()), allow_unverified=allow)


def test_copied_run_id_across_different_cases_is_rejected():
    old = payload(case("pr-a"), case("pr-b"))
    old["cases"][1]["run_id"] = old["cases"][0]["run_id"]
    with pytest.raises(ValueError, match="duplicate run_id"):
        compare_scores(old, deepcopy(old), allow_unverified=True)


def test_repeats_cannot_hide_different_case_definitions_under_one_pr_id():
    old = payload(case(repeat=1), case(repeat=2, total=17))
    with pytest.raises(ValueError, match="inconsistent case/GT definition across repeats"):
        compare_scores(old, deepcopy(old))


def test_a_single_legacy_run_is_not_assumed_to_be_repeat_one():
    old = payload(case())
    old["cases"][0].pop("comparison_provenance")
    new = payload(case())
    with pytest.raises(ValueError, match="missing repeat identity"):
        compare_scores(old, new)
    result = compare_scores(old, new, allow_unverified=True)
    assert result["status"] == "unverified"
    assert result["inventory"]["case_ids"]["common"] == ["pr-common"]
    assert result["quality"] is None and result["latency"] is None
    assert "deltas are suppressed" in render_comparison(result)


@pytest.mark.parametrize("field,change", [
    ("case_sha256", "b" * 64),
    ("max_diff_chars", 100000),
    ("snapshots", [{"base_sha": "f" * 40, "head_sha": "2" * 40,
                    "full_diff_sha256": "3" * 64, "diff_sha256": "4" * 64}]),
])
def test_changed_gt_snapshot_or_diff_policy_refuses_quality_delta(field, change):
    old, new = payload(case()), payload(case())
    new["cases"][0]["comparison_provenance"][field] = change
    with pytest.raises(ValueError, match=field):
        compare_scores(old, new)
    result = compare_scores(old, new, allow_unverified=True)
    assert result["quality"] is None


@pytest.mark.parametrize("field", ["case_sha256", "snapshots", "max_diff_chars"])
def test_equal_but_missing_proof_does_not_count_as_comparable(field):
    old = payload(case())
    old["cases"][0]["comparison_provenance"].pop(field)
    with pytest.raises(ValueError, match="Cannot verify"):
        compare_scores(old, deepcopy(old))


def test_different_matching_contracts_cannot_be_compared():
    old, new = payload(case()), payload(case())
    altered = {**CONTRACT, "scorer_sha256": "b" * 64}
    new["matching_contract"] = new["summary"]["matching_contract"] = altered
    new["cases"][0]["matching_contract"] = altered
    with pytest.raises(ValueError, match="Different matching contracts"):
        compare_scores(old, new)


def test_missing_or_contradictory_metric_contract_is_rejected():
    old = payload(case())
    for p in (old,):
        p.pop("matching_contract")
        p["summary"].pop("matching_contract")
        p["cases"][0].pop("matching_contract")
    with pytest.raises(ValueError, match="missing recorded matching contract"):
        compare_scores(old, deepcopy(old))
    old, new = payload(case()), payload(case())
    new["summary"]["metric_version"] = "new-semantics"
    with pytest.raises(ValueError, match="inconsistent.*metric_version"):
        compare_scores(old, new)


def test_archived_raw_policy_compares_exact_patches_without_inventing_a_truncation_limit():
    archived = payload(case())
    archived["cases"][0]["comparison_provenance"].update(diff_policy="archived_raw", max_diff_chars=None)
    result = compare_scores(archived, deepcopy(archived))
    assert result["status"] == "verified"
    assert any("not every tool output" in note for note in result["notes"])
    with pytest.raises(ValueError, match="different diff_policy"):
        compare_scores(payload(case()), archived)
    archived["cases"][0]["comparison_provenance"].pop("max_diff_chars")
    with pytest.raises(ValueError, match="explicit max_diff_chars=null"):
        compare_scores(archived, deepcopy(archived))


def test_judge_identity_is_required_even_if_both_inputs_omit_it():
    data = payload(case())
    incomplete = {**CONTRACT, "matcher": "llm-judge"}
    data["matcher"] = "llm-judge"
    data["matching_contract"] = data["summary"]["matching_contract"] = incomplete
    data["cases"][0]["matching_contract"] = incomplete
    with pytest.raises(ValueError, match="missing judge model"):
        compare_scores(data, deepcopy(data))


def test_equal_provenance_does_not_override_contradictory_gt_denominators():
    old, new = payload(case()), payload(case())
    new["cases"][0]["layer2"]["gt_total"] = 17
    with pytest.raises(ValueError, match="different gt_total denominators"):
        compare_scores(old, new)


def test_r2_is_paired_separately_from_r1_and_new_followups_are_inventory_only():
    old = payload(case("pr-a"), case("pr-b", followup=True))
    new = payload(case("pr-a", followup=True), case("pr-b", followup=True))
    old["cases"][1]["layer4"].update(binary_gate="blocked", gate_correct=False)
    result = compare_scores(old, new)
    assert result["inventory"]["rounds"]["R2"]["added"] == [{"case_id": "pr-a", "run_idx": 1}]
    assert result["quality"]["gates"]["R1"]["baseline"]["case_runs"] == 2
    assert result["quality"]["gates"]["R2"]["baseline"]["case_runs"] == 1
    assert result["quality"]["gates"]["R2"]["accuracy_delta"] == 1.0
    assert result["latency"]["R2"]["total_common_pairs"] == 1


@pytest.mark.parametrize("removed", [False, True])
def test_unpaired_r2_snapshot_does_not_invalidate_the_common_r1(removed):
    r1_only = payload(case(hits=1))
    both_rounds = payload(case(hits=2, followup=True))
    assert len(r1_only["cases"][0]["comparison_provenance"]["snapshots"]) == 1
    assert len(both_rounds["cases"][0]["comparison_provenance"]["snapshots"]) == 2
    old, new = (both_rounds, r1_only) if removed else (r1_only, both_rounds)
    result = compare_scores(old, new)
    assert result["status"] == "verified"
    assert result["quality"]["recall_r1"]["delta"]["overall"]["micro"] == (-0.5 if removed else 0.5)
    inventory = result["inventory"]["rounds"]["R2"]
    assert inventory["removed" if removed else "added"] == [{"case_id": "pr-common", "run_idx": 1}]
    assert inventory["common"] == []
    assert result["quality"]["gates"]["R2"]["accuracy_delta"] is None
    assert result["latency"]["R1"]["total_common_pairs"] == 1
    assert result["latency"]["R2"]["total_common_pairs"] == 0


def test_executed_unpaired_r2_still_requires_its_own_snapshot_proof():
    old, new = payload(case()), payload(case(followup=True))
    new["cases"][0]["comparison_provenance"]["snapshots"].pop()
    with pytest.raises(ValueError, match="missing actual snapshot/diff provenance"):
        compare_scores(old, new)


@pytest.mark.parametrize("round_index", [0, 1])
def test_common_round_snapshot_changes_are_rejected(round_index):
    old, new = payload(case(followup=True)), payload(case(followup=True))
    new["cases"][0]["comparison_provenance"]["snapshots"][round_index]["diff_sha256"] = "f" * 64
    with pytest.raises(ValueError, match=f"different snapshots for R{round_index + 1}"):
        compare_scores(old, new)


@pytest.mark.parametrize("mode", [True, None])
def test_seeded_and_natural_or_unrecorded_r2_modes_do_not_mix(mode):
    old, new = payload(case(followup=True)), payload(case(followup=True))
    new["cases"][0]["layer4"]["seeded_followup"] = mode
    with pytest.raises(ValueError, match="R2 seeded/natural mode"):
        compare_scores(old, new)


def test_macro_recall_weights_prs_equally_not_rows_and_excludes_zero_gt_and_protocol():
    data = payload(case("pr-a", repeat=1, hits=0), case("pr-a", repeat=2, hits=2),
                   case("pr-b", hits=1, total=1), case("pr-clean", hits=0, total=0),
                   case("pr-protocol", hits=100, total=100, scope="protocol_only"))
    result = compare_scores(data, deepcopy(data))
    recall = result["quality"]["recall_r1"]["baseline"]["overall"]
    assert recall["micro"] == 3 / 5
    assert recall["macro"] == 0.75  # PR-a mean 0.5, PR-b mean 1.0.
    assert recall["macro_eligible_cases"] == 2
    assert recall["eligible_case_runs"] == 3


def test_unknown_gate_is_not_silently_removed_to_raise_accuracy():
    old, new = payload(case()), payload(case())
    old["cases"][0]["layer3"].update(binary_gate=None, gate_correct=None, gate_source="unavailable")
    gates = compare_scores(old, new)["quality"]["gates"]["R1"]
    assert gates["baseline"]["eligible_case_runs"] == 1
    assert gates["baseline"]["unknown_gate"] == 1
    assert gates["baseline"]["accuracy"] is None
    assert gates["accuracy_delta"] is None


def test_gate_accuracy_does_not_trust_contradictory_precomputed_boolean():
    old, new = payload(case()), payload(case())
    new["cases"][0]["layer3"]["gate_correct"] = False
    with pytest.raises(ValueError, match="Inconsistent binary_gate"):
        compare_scores(old, new)


def test_latency_missingness_zero_baselines_and_batch_wall_are_explicit():
    old = payload(case("pr-a", latency=10), case("pr-b", latency=100),
                  case("pr-zero", latency=0), case("pr-missing", latency=None))
    new = payload(case("pr-a", latency=20), case("pr-b", latency=50),
                  case("pr-zero", latency=10), case("pr-missing", latency=40))
    new["run_meta"]["batch_wall_seconds"] = 60
    result = compare_scores(old, new)
    latency = result["latency"]["R1"]
    assert latency["paired_measurements"] == 3
    assert latency["missing_or_invalid_pairs"] == 1
    assert latency["baseline"]["sum_case_run_seconds"] == 110
    assert latency["current"]["sum_case_run_seconds"] == 80
    assert latency["ratio_undefined_zero_baselines"] == 1
    assert latency["current_over_baseline_ratio"]["n"] == 2
    assert result["batch_wall_seconds"] == {"baseline": None, "current": 60}


def test_cli_writes_verified_json_and_markdown(tmp_path):
    old, new = tmp_path / "old.json", tmp_path / "new.json"
    old.write_text(json.dumps(payload(case())))
    new.write_text(json.dumps(payload(case(hits=2), case("pr-added"))))
    output, markdown = tmp_path / "comparison.json", tmp_path / "comparison.md"
    assert main(["--baseline", str(old), "--current", str(new), "--out", str(output), "--out-md", str(markdown)]) == 0
    result = json.loads(output.read_text())
    assert result["quality"]["recall_r1"]["delta"]["overall"]["micro"] == 0.5
    assert "Added PRs: pr-added" in markdown.read_text()
    assert "Binary gates by round" in markdown.read_text()


def test_cli_legacy_input_requires_explicit_inventory_only_mode(tmp_path):
    legacy = payload(case())
    legacy["cases"][0].pop("comparison_provenance")
    input_path, output = tmp_path / "legacy.json", tmp_path / "out.json"
    input_path.write_text(json.dumps(legacy))
    args = ["--baseline", str(input_path), "--current", str(input_path), "--out", str(output)]
    with pytest.raises(SystemExit) as err:
        main(args)
    assert err.value.code == 2 and not output.exists()
    assert main(args + ["--allow-unverified"]) == 0
    assert json.loads(output.read_text())["quality"] is None
