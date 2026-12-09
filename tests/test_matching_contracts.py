"""Location identity and bound human adjudication, without model/network calls.

The archive regressions below are judgments supplied by the test's human pair
decisions. They must never become PR-specific rules in the automated matcher.
"""
from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from pathlib import Path

import pytest

import bench.scorer as scorer
from bench.schema import BenchmarkCase, GroundTruthFinding, load_case


DATASET = Path(__file__).resolve().parents[1] / "dataset" / "cases"
DIFF = "diff --git a/caller.py b/caller.py\n--- a/caller.py\n+++ b/caller.py\n@@ -1 +1 @@\n-old\n+new\n"


def ground_truth(gt_id="GT-1", **changes):
    values = dict(
        gt_id=gt_id, path="companion.py", line_range=[50, 52], severity="MUST-FIX", rule="general",
        category="correctness", summary="The resource handle leaks memory after allocation.",
        expected_fix="Release the resource handle after use.", statically_decidable=True,
        static_decidability_reason="The producer allocates the handle and the consumer never releases it.",
        evidence_ref="fixture",
    )
    values.update(changes)
    return GroundTruthFinding(**values)


def benchmark_case(*gts):
    return BenchmarkCase(
        case_id="pr-fixture", pr_number=99999, pr_title="Fixture", pr_url="fixture", source_type="review_caught",
        primary_domain="ci", expected_domains=["ci"], base_sha="a" * 40, head_sha="b" * 40,
        expected_verdict="blocked", ground_truth_findings=list(gts),
    )


def prediction(gt, **changes):
    values = dict(path=gt.path, line=gt.line_range[0] if gt.line_range else None,
                  severity=gt.severity, rule=gt.rule, body=f"{gt.summary} {gt.expected_fix}")
    values.update(changes)
    return values


def run(case, predictions):
    return {
        "case_id": case.case_id,
        "provenance": {"run_id": f"{case.case_id}:run1:fixture", "run_fingerprint": "batch-fixture"},
        "round1": {
            "parsed": {"findings": predictions, "coverage_complete": True},
            "final_state": {"coverage_complete": True, "status": "blocked", "findings": [
                {**p, "id": f"F{i + 1:03d}", "status": "open"} for i, p in enumerate(predictions)
            ]},
        },
    }


def score(case, predictions, overrides=None, **kwargs):
    return scorer.score_case(case, run(case, predictions), Path("unused"), {"general"},
                             human_overrides=overrides, diff_text=DIFF, **kwargs)


def adjudication(case, predictions, *, pairs=(), classifications=None):
    return {
        "format_version": 2, "run_fingerprint": "batch-fixture",
        "runs": {f"{case.case_id}:run1:fixture": {
            "pairs": [dict(gt_id=gid, pred_index=pi, match=label, reason=reason,
                           finding_sha256=scorer._finding_sha256(predictions[pi])) for gid, pi, label, reason in pairs],
            "predictions": {str(pi): dict(classification=label, reason="Human reviewed the concrete defect.",
                                         finding_sha256=scorer._finding_sha256(predictions[pi]))
                            for pi, label in (classifications or {}).items()},
        }},
    }


@pytest.mark.parametrize("field", ["defect_locations", "evidence_locations"])
def test_cross_file_location_evidence_preserves_display_anchor(field):
    gt = ground_truth()
    pred = prediction(gt, path="caller.py", line=1, **{field: [{"path": gt.path, "line_range": [50, 51]}]})
    result = score(benchmark_case(gt), [pred])
    assessment = result["layer2"]["pred_assessments"][0]
    assert result["layer1"]["inline_valid"] == 1
    assert assessment["display_anchor"] == {"path": "caller.py", "line": 1}
    assert assessment["matched_gt"] == "GT-1"
    assert assessment["candidate_basis"] == field
    assert assessment["provisional"] is True
    assert assessment["semantic_confirmed"] is False
    assert assessment["match_confidence"] == "lexical-only"


def test_explicit_defect_location_supersedes_an_accidental_same_display_path():
    gt = ground_truth()
    pred = prediction(gt, defect_locations=[{"path": "different_defect.py", "line": 50}])
    assert scorer._heuristic_match(gt, pred)[0] == "NONE"
    # A shared rule with unrelated prose cannot open any cross-file route.
    pred.update(path="caller.py", body="Please improve the comments.", rule="L2#example")
    gt.rule = "L2#example"
    assert scorer._heuristic_match(gt, pred)[0] == "NONE"
    assert scorer._candidate_basis(gt, pred, semantic=True) is None


def test_structured_only_prediction_uses_display_for_inline_and_defect_for_match():
    gt = ground_truth()
    pred = prediction(gt, display_anchor={"path": "caller.py", "line": 1},
                      defect_locations=[{"path": gt.path, "line": 51}])
    pred.pop("path")
    pred.pop("line")
    result = score(benchmark_case(gt), [pred])
    assert result["layer1"]["inline_valid"] == 1
    assert result["layer2"]["gt_matched"] == 1


def test_missing_artifact_requires_its_explicit_path_and_absence_language():
    gt = ground_truth(path="release_notes/fragments/99999.yaml", line_range=None, severity="SHOULD-FIX",
                      rule="L2-rn#fragment-required", category="release_note",
                      summary="The user-facing performance change omits a release note fragment.",
                      expected_fix="Add the required release note fragment for the performance change.")
    pred = prediction(gt, path="caller.py", line=1,
                      body=f"The user-facing performance change is missing `{gt.path}`. Add the required release note fragment.")
    assert scorer._heuristic_match(gt, pred)[0] == "EXACT"
    assert scorer._candidate_basis(gt, pred) == "body_missing_artifact"
    for body in (
        "The user-facing performance change is missing a release note fragment.",
        pred["body"].replace("99999.yaml", "99998.yaml"),
        pred["body"].replace("99999.yaml", "99999.yaml.bak"),
        f"The release note fragment `{gt.path}` describes performance.",
    ):
        assert scorer._heuristic_match(gt, {**pred, "body": body})[0] == "NONE"


def test_llm_candidate_does_not_hard_filter_a_different_display_file(monkeypatch):
    gt = ground_truth()
    pred = prediction(gt, path="caller.py", line=1)
    requests = []

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def read(self):
            return json.dumps({"choices": [{"message": {"content": json.dumps({
                "match": "EXACT", "reason": "The caller exposes the same unreleased companion handle.",
            })}}]}).encode()

    def fake_urlopen(request, **_):
        requests.append(json.loads(request.data))
        return Response()

    monkeypatch.setattr(scorer.urllib.request, "urlopen", fake_urlopen)
    result = score(benchmark_case(gt), [pred], matcher="llm-judge",
                   judge_cfg={"api_url": "https://judge.invalid/v1", "model": "fixture"})
    assert len(requests) == 1
    prompt = requests[0]["messages"][0]["content"]
    assert "Display anchor (publication only): caller.py:1" in prompt
    assert "Shared files, rules, words, or consequences alone" in prompt
    finding = result["layer2"]["pred_assessments"][0]
    assert finding["matched_gt"] == gt.gt_id
    assert finding["match_provenance"] == "llm-judge"
    assert finding["semantic_confirmed"] is False
    assert finding["adjudication_status"] == "model_judged"


def test_injected_empty_diff_never_falls_back_to_repository(monkeypatch):
    monkeypatch.setattr(scorer, "unified_diff", lambda *_: pytest.fail("archive diff must be used"))
    gt = ground_truth()
    result = scorer.score_case(benchmark_case(gt), run(benchmark_case(gt), [prediction(gt)]),
                               Path("unused"), {"general"}, diff_text="")
    assert result["layer1"]["inline_valid"] == 0


def test_structured_location_changes_invalidate_hash_but_legacy_hash_is_stable():
    pred = prediction(ground_truth())
    original = hashlib.sha256(json.dumps(tuple(pred.get(k) for k in ("path", "line", "severity", "rule", "body")),
                                        ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()
    assert scorer._finding_sha256(pred) == original
    structured = {**pred, "defect_locations": [{"path": "one.py"}]}
    changed = {**pred, "defect_locations": [{"path": "two.py"}]}
    assert scorer._finding_sha256(structured) != scorer._finding_sha256(changed)
    assert scorer._finding_signature(structured) != scorer._finding_signature(changed)


def test_prediction_adjudication_can_overturn_an_existing_tp():
    gt = ground_truth()
    case, preds = benchmark_case(gt), [prediction(gt)]
    assert score(case, preds)["layer2"]["gt_matched"] == 1
    overrides = adjudication(case, preds, classifications={0: "FP"})
    result = score(case, preds, overrides)
    assert result["layer2"]["gt_matched"] == 0
    assessment = result["layer2"]["pred_assessments"][0]
    assert assessment["classification"] == "FP"
    assert assessment["provisional"] is False
    assert assessment["matched_gt"] is None
    assert assessment["semantic_confirmed"] is False


def test_rejecting_one_pair_does_not_adjudicate_the_prediction_as_false():
    gt = ground_truth()
    case, preds = benchmark_case(gt), [prediction(gt)]
    overrides = adjudication(case, preds, pairs=[(gt.gt_id, 0, "NONE", "A distinct trigger remains unadjudicated.")])
    result = score(case, preds, overrides)["layer2"]
    assert result["gt_matched"] == 0
    assert result["pred_assessments"][0]["provisional"] is True
    assert result["candidate_matches"][0]["match"] == "NONE"
    assert result["candidate_matches"][0]["selected"] is False
    assert result["candidate_matches"][0]["semantic_confirmed"] is False


def test_human_pair_is_fixed_before_automatic_maximum_matching():
    first, second = ground_truth(), ground_truth("GT-2")
    case, preds = benchmark_case(first, second), [prediction(first)]
    overrides = adjudication(case, preds, pairs=[("GT-2", 0, "PARTIAL", "Only the second trigger is described.")])
    result = score(case, preds, overrides)["layer2"]
    assert result["gt_matched"] == 1
    assert result["gt_exact"] == 0
    assert result["matched_details"][0]["gt_id"] == "GT-2"
    assert result["matched_details"][0]["semantic_confirmed"] is True
    assert result["pred_assessments"][0]["provisional"] is False


@pytest.mark.parametrize("change, message", [
    ("fingerprint", "different run_fingerprint"),
    ("missing_fingerprint", "requires run_fingerprint"),
    ("missing_hash", "require finding_sha256"),
    ("stale_hash", "finding fingerprint mismatch"),
    ("unknown_gt", "known gt_id"),
    ("unknown_pred", "out of range"),
    ("conflicting_pair", "conflicting accepted pair"),
])
def test_bound_pair_adjudication_rejects_stale_or_ambiguous_decisions(change, message):
    first, second = ground_truth(), ground_truth("GT-2")
    case, preds = benchmark_case(first, second), [prediction(first)]
    overrides = adjudication(case, preds, pairs=[("GT-1", 0, "EXACT", "Reviewed root cause and fix.")])
    pairs = overrides["runs"][f"{case.case_id}:run1:fixture"]["pairs"]
    if change == "fingerprint":
        overrides["run_fingerprint"] = "a-different-batch"
    elif change == "missing_fingerprint":
        del overrides["run_fingerprint"]
    elif change == "missing_hash":
        del pairs[0]["finding_sha256"]
    elif change == "stale_hash":
        preds[0]["defect_locations"] = [{"path": "different.py"}]
    elif change == "unknown_gt":
        pairs[0]["gt_id"] = "GT-unknown"
    elif change == "unknown_pred":
        pairs[0]["pred_index"] = 50
    elif change == "conflicting_pair":
        pairs.append({**pairs[0], "gt_id": "GT-2"})
    with pytest.raises(ValueError, match=message):
        score(case, preds, overrides)


def test_decisions_for_another_run_id_are_never_applied():
    gt = ground_truth()
    case, preds = benchmark_case(gt), [prediction(gt)]
    overrides = adjudication(case, preds, classifications={0: "FP"})
    overrides["runs"]["another-run-id"] = overrides["runs"].pop(f"{case.case_id}:run1:fixture")
    assert score(case, preds, overrides)["layer2"]["gt_matched"] == 1


def test_legacy_bonus_does_not_displace_newly_matched_gt():
    gt = ground_truth()
    case, preds = benchmark_case(gt), [prediction(gt)]
    result = score(case, preds, {case.case_id: {"0": "BONUS_TP"}})["layer2"]
    assert result["gt_matched"] == 1
    assert result["pred_assessments"][0]["match_provenance"] == "heuristic"


def test_natural_mapping_distinguishes_structured_findings_with_identical_prose():
    pred = prediction(ground_truth())
    pred.pop("path")
    pred.pop("line")
    first = {**pred, "defect_locations": [{"path": "one.py"}]}
    second = {**pred, "defect_locations": [{"path": "two.py"}]}
    r1 = {"final_state": {"findings": [{**second, "id": "F002"}, {**first, "id": "F001"}]}}
    assert scorer._natural_id_map(r1, {}, [first, second], {
        0: {"gt_id": "GT-1"}, 1: {"gt_id": "GT-2"},
    }) == {"F002": "GT-2", "F001": "GT-1"}


# Published findings from archive 23e1aa6f / 2026-12-08-2miWF5ud.
# Only test data carries PR identities; the matcher has no PR-specific rules.
ARCHIVE_FINDINGS = {22230: {'path': 'vllm_ascend/ops/fused_moe/routed_experts.py',
         'line': 736,
         'severity': 'MUST-FIX',
         'rule': 'general#logic-boundary',
         'body': 'The new fallback that sets `prepare_quant_type = QuantType.NONE` is additionally guarded '
                 'by `not self.moe_config.is_sequence_parallel` (line 736). When MoE sequence parallelism is '
                 'on, `prepare()` selects `_prepare_with_ep_group` (`prepare_finalize.py:456-457`), which '
                 'quantizes W8A8 and returns INT8 hidden_states plus a per-token scale '
                 '(`prepare_finalize.py:461-473`). That branch is still reached through `AllGatherCommImpl`, '
                 'so only this term excludes it. With the consumer conditions already present, a Llama4 '
                 'layer (`apply_router_weight_on_input=True`, '
                 '`is_sequence_parallel=use_sequence_parallel_moe`) then executes `hidden_states * '
                 'topk_weights.to(hidden_states.dtype)` on INT8 data (`token_dispatcher.py:397-402`), and a '
                 '`CustomRoutingRouter` whose routing function reads hidden_states (e.g. the '
                 '`gate(hidden_states)` path) receives INT8 activations. The float preservation the PR '
                 'claims for input-side weighting/custom routing is therefore incomplete and the EP/SP path '
                 'silently produces wrong numerics. The EP/SP quantization predates this PR, but the guard '
                 'added here is the place that should also cover it. Replace the two-line DP-only condition '
                 'so the fallback triggers whenever the selected prepare branch quantizes (PCP or SP), and '
                 'add an `is_sequence_parallel=True` UT permutation.'},
 22517: {'path': 'vllm_ascend/models/qwen4_exp/model.py',
         'line': 49,
         'severity': 'SHOULD-FIX',
         'rule': 'L2-rn#fragment-required',
         'body': 'release_notes/fragments/22517.yaml is absent at the head revision. The change is '
                 'user-facing: the PR title says performance, it replaces the Qwen4Exp HC execution path, '
                 'and it makes a new out-of-tree TextGatedResidual CANN package and Torch extension '
                 'mandatory (the first `mix` raises ModuleNotFoundError without them, hc_fused.py:106-108). '
                 'None of the no-fragment exemptions applies (this is not an internal refactor, test, CI or '
                 'build change). The branch previously carried a valid `category: performance` fragment with '
                 'the A3 128K/1K scenario, the roughly 4% median-latency result and the install instruction, '
                 'and the head commit deliberately deleted it; the repository policy requires the fragment '
                 'in the same PR for exactly this kind of change.'},
 23444: {'path': 'docs/source/user_guide/deployment_guide/using_volcano_kthena.md',
         'line': 386,
         'severity': 'SHOULD-FIX',
         'rule': 'L2-doc-quality#upstream-rule',
         'body': 'The added comment at lines 386-387 says kvConnector.type "Must match" MooncakeConnectorV1, '
                 '"otherwise the router and the serving Pods disagree on how KV cache is transferred", and '
                 'the table row at line 345 repeats that the type "must be consistent". That requirement is '
                 'wrong: in Kthena, mooncake is implemented as the shared NIXL connector '
                 '(NewMoonCakeConnector returns NIXLConnector{name: "mooncake"}), and the factory maps both '
                 'nixl and mooncake to it, so a router configured with type: nixl does not cause a transfer '
                 'mismatch. The guide also contradicts itself: the first ModelServer command at line 372 '
                 'applies the upstream manifest, which still sets type: nixl, so a reader who follows that '
                 'command is then told the type must be mooncake. This misleads readers into unnecessary '
                 'troubleshooting; it does not itself break the deployment.'}}


def test_alias_vs_heredoc_human_pair_corrects_matched_tp_and_exclusion():
    case = load_case(DATASET / "pr-23444.yaml")
    preds = [deepcopy(ARCHIVE_FINDINGS[23444])]
    # Same file/rule and shared connector words produced a false identity edge.
    assert scorer._heuristic_match(case.ground_truth_findings[1], preds[0])[0] == "EXACT"
    assert score(case, preds)["layer2"]["gt_matched"] == 1
    overrides = adjudication(case, preds, pairs=[
        ("GT-2", 0, "NONE", "The finding discusses connector aliases, not shell command substitution."),
        ("GT-1", 0, "EXACT", "This is the external alias-contract issue excluded from static evaluation."),
    ])
    result = score(case, preds, overrides)["layer2"]
    assert result["gt_matched"] == 0
    assert result["missed_gts"][0]["gt_id"] == "GT-2"
    assert result["pred_assessments"][0]["classification"] == "OUT_OF_SCOPE"
    assert result["pred_assessments"][0]["matched_gt"] == "GT-1"
    assert result["pred_assessments"][0]["semantic_confirmed"] is True


def test_release_note_vs_runtime_import_can_be_adjudicated_as_distinct():
    case = load_case(DATASET / "pr-22517.yaml")
    preds = [deepcopy(ARCHIVE_FINDINGS[22517])]
    assert scorer._heuristic_match(case.ground_truth_findings[0], preds[0])[0] == "PARTIAL"
    overrides = adjudication(case, preds, pairs=[
        ("GT-1", 0, "NONE", "The import exception is background justification for a missing release note."),
        ("GT-5", 0, "EXACT", "The actionable request is to restore the missing release note fragment."),
    ])
    result = score(case, preds, overrides)["layer2"]
    assert result["gt_matched"] == 1
    assert result["gt_must_fix_matched"] == 0
    assert result["pred_assessments"][0]["matched_gt"] == "GT-5"
    assert result["pred_assessments"][0]["blocking_valid"] is False
    assert any(p["gt_id"] == "GT-1" and p["match"] == "NONE" for p in result["pair_adjudications"])


def test_ep_sp_vs_router_type_rejected_edge_does_not_mark_extra_finding_false():
    case = load_case(DATASET / "pr-22230.yaml")
    preds = [deepcopy(ARCHIVE_FINDINGS[22230])]
    assert scorer._heuristic_match(case.ground_truth_findings[0], preds[0])[0] != "NONE"
    overrides = adjudication(case, preds, pairs=[
        ("GT-1", 0, "NONE", "Separate the EP/SP prepare-branch trigger from the model-router type guard."),
    ])
    result = score(case, preds, overrides)["layer2"]
    assert result["gt_matched"] == 0
    assert result["pred_assessments"][0]["provisional"] is True
    assert result["pred_assessments"][0]["matched_gt"] is None
    assert result["pred_assessments"][0]["semantic_confirmed"] is False
