"""Keep published gates, investigation outcomes and conditional R2 evidence separate."""

from __future__ import annotations

from collections import Counter
from typing import Any

from .schema import BenchmarkCase


def round_valid(result: dict[str, Any]) -> bool:
    return not result.get("runtime_error") and not result.get("parse_error") and result.get("parsed") is not None


def review_outcome(result: dict[str, Any]) -> str | None:
    """Read the historical three-state contract; absence is not incompleteness."""
    if not round_valid(result):
        return "error"
    state = result.get("final_state", {})
    if state.get("status") == "passed":
        return "passed"
    if "coverage_complete" in state:
        return "blocked" if state["coverage_complete"] else "incomplete"
    if state.get("status") in {"blocked", "incomplete"}:
        return state["status"]
    # Current production results intentionally omit coverage_complete/status.
    return None


def gate_metrics(result: dict[str, Any], expected: str, *, quality_scored: bool = True) -> dict[str, Any]:
    """Prefer a recorded binary gate; make the legacy inference explicit."""
    normalized = {"success": "passed", "failure": "blocked", "passed": "passed", "blocked": "blocked"}
    values = []
    for record in (result, result.get("final_state", {})):
        for key in ("gate", "gate_verdict", "binary_gate"):
            if record.get(key) is not None:
                value = record[key]
                if not isinstance(value, str) or value not in normalized:
                    raise ValueError(f"Invalid recorded {key}: {value!r}")
                values.append(normalized[value])
    if len(set(values)) > 1:
        raise ValueError("Conflicting recorded binary gates")
    outcome = review_outcome(result)
    actual = values[0] if values else None
    source = "explicit" if values else "unavailable"
    if not values and outcome in {"passed", "blocked", "incomplete"}:
        actual = "passed" if outcome == "passed" else "blocked"
        source = "legacy_review_outcome"
    expected_gate = expected if quality_scored and expected in {"passed", "blocked"} else None
    # This is agreement of the recorded gate, not evidence of a valid review.
    # Execution/parse failures remain separate in schema_valid and R2 credit.
    correct = actual == expected_gate if actual is not None and expected_gate else None
    return {
        "binary_gate": actual,
        "expected_gate": expected_gate,
        "gate_correct": correct,
        "gate_source": source,
    }


def summarize_gates(layers: list[dict[str, Any]]) -> dict[str, Any]:
    comparable = [layer for layer in layers if layer.get("gate_correct") is not None]
    disagreements = {
        "expected_passed_blocked": sum(layer.get("expected_gate") == "passed" and layer.get("binary_gate") == "blocked" for layer in comparable),
        "expected_blocked_passed": sum(layer.get("expected_gate") == "blocked" and layer.get("binary_gate") == "passed" for layer in comparable),
    }
    return {
        "binary_gate_cases": len(comparable),
        "binary_gate_accuracy": _ratio(sum(layer["gate_correct"] for layer in comparable), len(comparable)),
        "binary_gate_disagreements": disagreements,
        "binary_gate_unavailable_cases": sum(layer.get("expected_gate") is not None and layer.get("binary_gate") is None for layer in layers),
        "binary_gate_sources": {source: sum(layer.get("gate_source") == source for layer in layers)
                                for source in ("explicit", "legacy_review_outcome", "unavailable")},
    }


def score_followup(
    case: BenchmarkCase,
    r1: dict[str, Any],
    followup: dict[str, Any],
    id_map: dict[str, str],
    matched_details: list[dict[str, Any]],
) -> dict[str, Any]:
    """Audit actual identities and distinguish active checks from inherited state.

    Natural R2 remains conditional on R1 matches. Unmapped GTs never earn
    verification credit. Seeded R2 keeps its full eligible denominator even if
    a malformed input mapping drops a GT. Final state, when supplied, is checked
    against updates rather than silently assuming all omitted IDs stay open.
    """
    assert case.followup_round is not None
    valid = round_valid(followup)
    parsed = followup.get("parsed") or {}
    seeded = followup.get("seeded_followup", True)
    scorable = {gt.gt_id for gt in case.ground_truth_findings if gt.statically_decidable} if case.scoring_scope == "full" else set()
    eligible = {gt_id: status for gt_id, status in case.followup_round.expected_updates.items() if gt_id in scorable}
    relevant_map = {fid: gt_id for fid, gt_id in id_map.items() if gt_id in eligible}
    if len(set(relevant_map.values())) != len(relevant_map):
        raise ValueError("R2 maps multiple finding IDs to the same ground-truth defect")
    inverse = {gt_id: fid for fid, gt_id in relevant_map.items()}
    unmapped = sorted(set(eligible) - set(inverse))
    expected_updates = eligible if seeded else {gt_id: status for gt_id, status in eligible.items() if gt_id in inverse}

    if "input_findings" in followup:
        inputs = followup["input_findings"]
    elif seeded:
        # The historical seeded contract initializes the declared IDs as open.
        # An explicitly recorded input inventory, even [], always takes priority.
        inputs = [{"id": fid, "status": "open"} for fid in id_map]
    else:
        inputs = r1.get("final_state", {}).get("findings", [])
    before = {finding["id"]: finding for finding in inputs if finding.get("id")}
    input_counts = Counter(finding.get("id") for finding in inputs)
    state = followup.get("final_state", {})
    state_available = isinstance(state.get("findings"), list)
    after = {finding["id"]: finding for finding in state.get("findings", []) if finding.get("id")}
    output_counts = Counter(finding.get("id") for finding in state.get("findings", []))
    errors: list[str] = []
    if len(before) != len(inputs):
        errors.append("Duplicate or missing finding IDs in R2 input")
    if state_available and len(after) != len(state["findings"]):
        errors.append("Duplicate or missing finding IDs in R2 final state")
    updates: dict[str, dict[str, Any]] = {}
    duplicate_updates: set[str] = set()
    for update in parsed.get("updates", []) if valid else []:
        fid = update.get("id")
        if fid in updates:
            duplicate_updates.add(fid)
        if fid not in before and fid not in relevant_map:
            errors.append(f"Update refers to unknown finding {fid!r}")
        updates[fid] = update

    match_by_gt = {detail["gt_id"]: detail for detail in matched_details}
    details = []
    for gt_id, expected in eligible.items():
        fid = inverse.get(gt_id)
        actual = None
        source = "unmapped"
        if not valid and gt_id in expected_updates:
            source = "failed_round"
        elif fid is not None:
            if input_counts[fid] != 1 or output_counts[fid] > 1:
                source = "invalid_identity"
                errors.append(f"Finding {fid} lacks a unique recorded R2 input/output identity")
            elif fid in duplicate_updates:
                source = "invalid_update"
                errors.append(f"Multiple updates for {fid}")
            elif state_available and fid not in after:
                source = "missing_finding"
                errors.append(f"Inherited finding {fid} is missing from R2 state")
            elif fid in updates:
                actual, source = updates[fid].get("status"), "explicit_update"
                if state_available and after[fid].get("status") != actual:
                    errors.append(f"Update/final-state disagreement for {fid}")
                    actual, source = None, "invalid_update"
            else:
                initial = before.get(fid, {}).get("status", "open" if seeded else None)
                actual = after[fid].get("status") if state_available else initial
                source = "carried_state"
                if state_available and actual != initial:
                    errors.append(f"Finding {fid} changed status without an explicit update")
                    actual, source = None, "invalid_update"
            if actual not in {None, "open", "resolved", "waived"}:
                errors.append(f"Invalid finding status for {fid}: {actual!r}")
                actual, source = None, "invalid_update"
        match = match_by_gt.get(gt_id, {})
        details.append({
            "gt_id": gt_id, "finding_id": fid,
            "expected_status": expected, "actual_status": actual, "source": source,
            "correct": actual == expected if gt_id in expected_updates else None,
            "mapping_provenance": "seeded" if seeded else match.get("match_provenance", "legacy_match"),
            "mapping_semantic_confirmed": True if seeded else match.get("semantic_confirmed", False),
        })

    counted = [detail for detail in details if detail["gt_id"] in expected_updates]
    explicit = [detail for detail in counted if detail["source"] == "explicit_update"]
    carried = [detail for detail in counted if detail["source"] == "carried_state"]
    blockers = []
    for fid, finding in after.items():
        if finding.get("severity") == "MUST-FIX" and finding.get("status") == "open":
            blockers.append({
                "finding_id": fid, "origin": "inherited" if fid in before else "new",
                "matched_gt_id": relevant_map.get(fid), "title": finding.get("title"),
                "path": finding.get("path"),
            })
    gate = gate_metrics(followup, case.followup_round.expected_verdict, quality_scored=case.scoring_scope == "full")
    outcome = review_outcome(followup)
    return {
        "schema_valid": valid,
        "eligible_expected_updates": len(eligible),
        "mapped_expected_updates": len(inverse),
        "unmapped_expected_updates": len(unmapped),
        "total_expected_updates": len(expected_updates),
        "correct_updates": sum(detail["correct"] for detail in counted),
        "false_resolves": sum(detail["expected_status"] == "open" and detail["actual_status"] == "resolved" for detail in counted),
        "false_keep_opens": sum(detail["expected_status"] == "resolved" and detail["actual_status"] == "open" for detail in counted),
        "failed_expected_updates": len(expected_updates) if not valid else 0,
        "excluded_expected_updates": len(case.followup_round.expected_updates) - len(eligible),
        "unseeded_gt_ids": unmapped if not seeded else [],
        "unmapped_gt_ids": unmapped,
        "explicit_updates": len(explicit),
        "explicit_correct_updates": sum(detail["correct"] for detail in explicit),
        "carried_updates": len(carried),
        "carried_correct_updates": sum(detail["correct"] for detail in carried),
        "carry_open_updates": sum(detail["actual_status"] == "open" for detail in carried),
        "update_details": details,
        "seeded_followup": seeded,
        "finding_id_map": id_map,
        "new_findings_count": len(parsed.get("findings", [])) if valid else 0,
        "new_findings_quality": "unadjudicated",
        "blocking_findings": blockers,
        "state_audit_available": state_available,
        "state_errors": errors,
        "verdict_correct": outcome == case.followup_round.expected_verdict if outcome is not None else None,
        "actual_verdict": outcome,
        "expected_verdict": case.followup_round.expected_verdict,
        "latency_seconds": followup.get("latency_seconds"),
        **gate,
    }


def _ratio(numerator: float, denominator: float) -> float | None:
    return round(numerator / denominator, 4) if denominator else None


def summarize_followups(followups: list[dict[str, Any]], *, split_modes: bool = True) -> dict[str, Any]:
    expected = sum(item["total_expected_updates"] for item in followups)
    correct = sum(item["correct_updates"] for item in followups)
    review_outcomes = [item for item in followups if item.get("verdict_correct") is not None]
    eligible = sum(item.get("eligible_expected_updates", item["total_expected_updates"] + len(item.get("unseeded_gt_ids", []))) for item in followups)
    unmapped = sum(item.get("unmapped_expected_updates", len(item.get("unseeded_gt_ids", []))) for item in followups)
    summary = {
        "followup_cases": len(followups),
        "expected_updates": expected,
        "eligible_expected_updates": eligible,
        "mapped_expected_updates": sum(item.get("mapped_expected_updates", item["total_expected_updates"]) for item in followups),
        "unmapped_expected_updates": unmapped,
        "mapping_coverage": _ratio(eligible - unmapped, eligible),
        "fix_verification_accuracy": _ratio(correct, expected),  # compatibility alias
        "conditional_fix_verification_accuracy": _ratio(correct, expected),
        "false_resolves": sum(item["false_resolves"] for item in followups),
        "false_keep_opens": sum(item["false_keep_opens"] for item in followups),
        "failed_expected_updates": sum(item.get("failed_expected_updates", 0) for item in followups),
        "unseeded_gts": sum(len(item.get("unseeded_gt_ids", [])) for item in followups),
        "followup_verdict_accuracy": _ratio(sum(item["verdict_correct"] for item in review_outcomes), len(review_outcomes)),
        "review_outcome_cases": len(review_outcomes),
        "new_findings_count": sum(item.get("new_findings_count", 0) for item in followups),
        "state_error_cases": sum(bool(item.get("state_errors")) for item in followups),
        **summarize_gates(followups),
    }
    for key in ("explicit_updates", "explicit_correct_updates", "carried_updates", "carried_correct_updates", "carry_open_updates"):
        summary[key] = sum(item[key] for item in followups) if all(key in item for item in followups) else None
    if split_modes:
        summary["by_mode"] = {
            name: summarize_followups([item for item in followups if item.get("seeded_followup", True) == seeded], split_modes=False)
            for name, seeded in (("natural", False), ("seeded", True))
        }
    return summary
