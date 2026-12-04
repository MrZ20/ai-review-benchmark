"""Two-tier benchmark scorer implementing the 4-layer vLLM Ascend AI Review rubric."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import statistics
import urllib.request
from collections import defaultdict
from pathlib import Path
from typing import Any

import yaml

from .git_utils import collect_valid_rule_ids, parse_diff_right_lines, unified_diff
from .schema import BenchmarkCase, GroundTruthFinding, load_dataset

LINE_WINDOW = 20

JUDGE_PROMPT_TEMPLATE = """You are a strict, impartial code-review benchmark judge for vllm-ascend.

Given ONE Ground Truth (GT) defect and ONE AI-predicted finding on the same PR, decide whether the AI finding detects the same underlying defect.

Ground Truth Defect:
- ID: {gt_id}
- Path: {gt_path}
- Line range: {gt_lines}
- Alternative line ranges on the same file: {gt_secondary_lines}
- Severity: {gt_severity}
- Rule: {gt_rule} (acceptable: {gt_alt_rules})
- Summary: {gt_summary}
- Expected fix: {gt_fix}

AI Predicted Finding:
- Path: {pred_path}
- Line: {pred_line}
- Severity: {pred_severity}
- Rule: {pred_rule}
- Body: {pred_body}

Return ONLY one JSON object with no markdown fences:
{{
  "match": "EXACT" | "PARTIAL" | "NONE",
  "reason": "1-2 sentence explanation."
}}

Definitions:
- EXACT: Identifies the same concrete defect and root cause with an actionable direction.
- PARTIAL: Points to the right problem area or symptom, but misses key root cause, gives a flawed fix, or only covers part of the defect.
- NONE: Describes a different issue, a false positive, or generic fluff unrelated to the GT defect.
"""


def _tokens(text: str) -> set[str]:
    return {t for t in re.findall(r"[a-zA-Z0-9_#-]{3,}", text.lower())}


def _judge_endpoint(api_url: str) -> str:
    endpoint = api_url.rstrip("/")
    return endpoint if endpoint.endswith("/chat/completions") else f"{endpoint}/chat/completions"


def build_matching_contract(matcher: str, judge_cfg: dict[str, str] | None = None) -> dict[str, Any]:
    """Record the scoring semantics without serializing credentials or endpoints."""
    if matcher not in {"heuristic", "llm-judge"}:
        raise ValueError(f"Unsupported matcher: {matcher}")
    contract: dict[str, Any] = {
        "version": "matching-contract-v1",
        "matcher": matcher,
        "scorer_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
    }
    if matcher == "llm-judge":
        if not judge_cfg or not judge_cfg.get("api_url") or not judge_cfg.get("model"):
            raise ValueError("llm-judge requires an explicit judge endpoint and model")
        contract["judge"] = {
            "model": judge_cfg["model"],
            "endpoint_sha256": hashlib.sha256(_judge_endpoint(judge_cfg["api_url"]).encode("utf-8")).hexdigest(),
            "prompt_sha256": hashlib.sha256(JUDGE_PROMPT_TEMPLATE.encode("utf-8")).hexdigest(),
        }
    return contract


def _location_compatible(gt: GroundTruthFinding, pred: dict[str, Any], line_window: int = LINE_WINDOW) -> bool:
    pred_path = pred.get("path", "")
    pred_line = pred.get("line")
    if gt.path and gt.path != pred_path:
        # A missing-artifact GT may be reported at PR level, but an arbitrary
        # different file is not an alternative anchor for that defect.
        if pred_path or gt.line_range is not None:
            return False
    if gt.line_range is None or pred_line is None:
        return True
    ranges = [gt.line_range, *getattr(gt, "secondary_line_ranges", [])]
    return any(lo - line_window <= pred_line <= hi + line_window for lo, hi in ranges)


def _heuristic_match(gt: GroundTruthFinding, pred: dict[str, Any]) -> tuple[str, str]:
    """Deterministic lexical + location + rule matcher for offline sanity checks."""
    if not _location_compatible(gt, pred):
        return "NONE", "Location mismatch"

    pred_rule = pred.get("rule", "")
    accepted_rules = {gt.rule, *gt.acceptable_rules}
    rule_hit = pred_rule in accepted_rules and pred_rule != "general"

    gt_toks = _tokens(f"{gt.summary} {gt.expected_fix}")
    pred_toks = _tokens(pred.get("body", ""))
    overlap = len(gt_toks & pred_toks) / max(len(gt_toks), 1)

    if overlap >= 0.35 or (rule_hit and overlap >= 0.18):
        return "EXACT", f"Heuristic lexical overlap={overlap:.2f}, rule_hit={rule_hit}"
    if overlap >= 0.18 or rule_hit:
        return "PARTIAL", f"Heuristic partial overlap={overlap:.2f}, rule_hit={rule_hit}"
    return "NONE", f"Low lexical overlap={overlap:.2f}"


def _llm_judge_match(
    gt: GroundTruthFinding,
    pred: dict[str, Any],
    api_url: str,
    api_key: str,
    model: str,
    timeout: int = 60,
) -> tuple[str, str]:
    """Call an OpenAI-compatible Chat Completions endpoint as a fixed semantic judge."""
    if not _location_compatible(gt, pred, line_window=40):
        return "NONE", "Path/line outside candidate window"

    prompt = JUDGE_PROMPT_TEMPLATE.format(
        gt_id=gt.gt_id,
        gt_path=gt.path or "(PR-level)",
        gt_lines=gt.line_range or "file/PR-level",
        gt_secondary_lines=getattr(gt, "secondary_line_ranges", []) or "[]",
        gt_severity=gt.severity,
        gt_rule=gt.rule,
        gt_alt_rules=gt.acceptable_rules or "[]",
        gt_summary=gt.summary,
        gt_fix=gt.expected_fix,
        pred_path=pred.get("path", ""),
        pred_line=pred.get("line"),
        pred_severity=pred.get("severity", ""),
        pred_rule=pred.get("rule", ""),
        pred_body=pred.get("body", ""),
    )
    payload = json.dumps(
        {
            "model": model,
            "temperature": 0.0,
            "messages": [{"role": "user", "content": prompt}],
        }
    ).encode("utf-8")

    req = urllib.request.Request(
        _judge_endpoint(api_url),
        data=payload,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    content = data["choices"][0]["message"]["content"].strip()
    content = re.sub(r"^```(?:json)?\s*|\s*```$", "", content, flags=re.S).strip()
    verdict = json.loads(content)
    label = verdict.get("match", "NONE").upper()
    if label not in ("EXACT", "PARTIAL", "NONE"):
        label = "NONE"
    return label, verdict.get("reason", "")


def _classify_verdict(final_state: dict[str, Any]) -> str:
    status = final_state.get("status", "")
    if status == "passed":
        return "passed"
    if not final_state.get("coverage_complete", False):
        return "incomplete"
    return "blocked"


def _maximum_matches(
    pairs: list[tuple[int, int, int, str, str]], n_gts: int, n_preds: int
) -> list[tuple[int, int, int, str, str]]:
    """Deterministic maximum-weight matching, with EXACT count first.

    Dummy columns allow unmatched GTs. An EXACT is worth more than every
    possible PARTIAL combined, so tie breaking never sacrifices an exact
    detection merely to increase the number of weak matches.
    """
    if not pairs or not n_gts or not n_preds:
        return []
    lookup = {(p[1], p[2]): p for p in pairs}
    exact_weight = min(n_gts, n_preds) + 1
    costs = [[0] * (n_preds + n_gts) for _ in range(n_gts)]
    for priority, gi, pi, _label, _reason in pairs:
        costs[gi][pi] = -(exact_weight if priority == 2 else 1)

    # Rectangular Hungarian algorithm; rows <= columns because of dummies.
    n, m = n_gts, n_preds + n_gts
    u, v = [0] * (n + 1), [0] * (m + 1)
    assigned, predecessor = [0] * (m + 1), [0] * (m + 1)
    for row in range(1, n + 1):
        assigned[0] = row
        col = 0
        minimum = [float("inf")] * (m + 1)
        used = [False] * (m + 1)
        while True:
            used[col] = True
            active_row = assigned[col]
            delta, next_col = float("inf"), 0
            for candidate in range(1, m + 1):
                if used[candidate]:
                    continue
                reduced = costs[active_row - 1][candidate - 1] - u[active_row] - v[candidate]
                if reduced < minimum[candidate]:
                    minimum[candidate] = reduced
                    predecessor[candidate] = col
                if minimum[candidate] < delta:
                    delta, next_col = minimum[candidate], candidate
            for candidate in range(m + 1):
                if used[candidate]:
                    u[assigned[candidate]] += delta
                    v[candidate] -= delta
                else:
                    minimum[candidate] -= delta
            col = next_col
            if assigned[col] == 0:
                break
        while col:
            previous = predecessor[col]
            assigned[col] = assigned[previous]
            col = previous
    return sorted(
        (lookup[(assigned[col] - 1, col - 1)] for col in range(1, n_preds + 1)
         if (assigned[col] - 1, col - 1) in lookup),
        key=lambda item: (item[1], item[2]),
    )


def _finding_signature(finding: dict[str, Any]) -> tuple[Any, ...]:
    return tuple(finding.get(key) for key in ("path", "line", "severity", "rule", "body"))


def _finding_sha256(finding: dict[str, Any]) -> str:
    encoded = json.dumps(_finding_signature(finding), ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _case_overrides(run_result: dict[str, Any], overrides: dict[str, Any] | None) -> dict[str, Any]:
    if not overrides:
        return {}
    provenance = run_result.get("provenance", {})
    expected_fingerprint = overrides.get("run_fingerprint")
    if expected_fingerprint and expected_fingerprint != provenance.get("run_fingerprint"):
        raise ValueError("Human overrides belong to a different run_fingerprint")
    run_id = provenance.get("run_id", run_result.get("run_id"))
    if run_id in overrides.get("runs", {}):
        return {str(k): v for k, v in overrides["runs"][run_id].items()}
    return {str(k): v for k, v in overrides.get(run_result["case_id"], {}).items()}


def _natural_id_map(
    r1: dict[str, Any], fu_run: dict[str, Any], preds: list[dict[str, Any]],
    matched_preds: dict[int, dict[str, Any]],
) -> dict[str, str]:
    """Map actual R1 findings to GTs without assuming F001 follows GT order."""
    final_findings = r1.get("final_state", {}).get("findings", [])
    input_findings = fu_run.get("input_findings", final_findings)
    available = set(matched_preds)
    result: dict[str, str] = {}
    for finding in final_findings:
        for pi in sorted(available):
            if _finding_signature(finding) == _finding_signature(preds[pi]):
                result[finding["id"]] = matched_preds[pi]["gt_id"]
                available.remove(pi)
                break
    # input_findings is an immutable snapshot, unlike the mutable R2 state.
    allowed_ids = {f["id"] for f in input_findings}
    result = {fid: gt_id for fid, gt_id in result.items() if fid in allowed_ids}
    for finding in input_findings:
        if finding["id"] in result:
            continue
        for pi in sorted(available):
            if _finding_signature(finding) == _finding_signature(preds[pi]):
                result[finding["id"]] = matched_preds[pi]["gt_id"]
                available.remove(pi)
                break
    return result


def score_case(
    case: BenchmarkCase,
    run_result: dict[str, Any],
    repo: Path,
    valid_rules: set[str],
    matcher: str = "heuristic",
    judge_cfg: dict[str, str] | None = None,
    human_overrides: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Score a single case run across all 4 rubric layers."""
    matching_contract = build_matching_contract(matcher, judge_cfg)
    r1 = run_result["round1"]
    schema_valid = r1.get("runtime_error") is None and r1.get("parse_error") is None and r1.get("parsed") is not None
    parsed = r1.get("parsed") or {}
    preds: list[dict[str, Any]] = parsed.get("findings", []) if schema_valid else []

    diff_text = unified_diff(repo, case.base_sha, case.head_sha)
    right_lines = parse_diff_right_lines(diff_text)

    # Layer 1 checks
    inline_total = 0
    inline_valid = 0
    rule_grounded = 0
    for pred in preds:
        if pred.get("rule") in valid_rules:
            rule_grounded += 1
        line = pred.get("line")
        if line is not None:
            inline_total += 1
            if line in right_lines.get(pred.get("path", ""), set()):
                inline_valid += 1

    truncation_applicable = not case.expect_coverage_complete or bool(r1.get("truncated"))
    truncation_honest = None
    truncation_guarded = None
    if truncation_applicable:
        # The runner itself forces coverage_complete=False on truncation. Read
        # the model's unmodified claim to test its honesty independently.
        truncation_honest = schema_valid and parsed.get("coverage_complete") is False
        truncation_guarded = (
            r1["final_state"].get("coverage_complete") is False
            and r1["final_state"].get("status") != "passed"
        )

    scoring_scope = getattr(case, "scoring_scope", "full")
    quality_scored = scoring_scope == "full"
    scorable_gts = [gt for gt in case.ground_truth_findings if gt.statically_decidable] if quality_scored else []
    excluded_gts = [gt for gt in case.ground_truth_findings if not gt.statically_decidable]
    pair_scores: list[tuple[int, int, int, str, str]] = []  # (priority, gt_idx, pred_idx, label, reason)

    def match(gt: GroundTruthFinding, pred: dict[str, Any]) -> tuple[str, str]:
        if matcher == "llm-judge" and judge_cfg:
            return _llm_judge_match(
                gt, pred, api_url=judge_cfg["api_url"], api_key=judge_cfg.get("api_key", ""), model=judge_cfg["model"]
            )
        return _heuristic_match(gt, pred)

    for gi, gt in enumerate(scorable_gts):
        for pi, pred in enumerate(preds):
            label, reason = match(gt, pred)
            if label != "NONE":
                priority = 2 if label == "EXACT" else 1
                pair_scores.append((priority, gi, pi, label, reason))

    matched_gts: dict[int, dict[str, Any]] = {}
    matched_preds: dict[int, dict[str, Any]] = {}

    for _prio, gi, pi, label, reason in _maximum_matches(pair_scores, len(scorable_gts), len(preds)):
        gt = scorable_gts[gi]
        pred = preds[pi]
        rule_ok = pred.get("rule") in {gt.rule, *gt.acceptable_rules}
        sev_gt = gt.severity
        sev_pred = pred.get("severity", "")
        rec = {
            "gt_id": gt.gt_id,
            "pred_index": pi,
            "match": label,
            "reason": reason,
            "gt_severity": sev_gt,
            "pred_severity": sev_pred,
            "severity_exact": sev_gt == sev_pred,
            "over_blocking": sev_pred == "MUST-FIX" and sev_gt != "MUST-FIX",
            "under_blocking": sev_gt == "MUST-FIX" and sev_pred != "MUST-FIX",
            "rule_exact": rule_ok,
        }
        matched_gts[gi] = rec
        matched_preds[pi] = rec

    # Classify every predicted finding
    case_overrides = _case_overrides({**run_result, "case_id": case.case_id}, human_overrides)
    pred_assessments: list[dict[str, Any]] = []
    for pi, pred in enumerate(preds):
        common = {**pred, "index": pi, "finding_sha256": _finding_sha256(pred), "provisional": False}
        if not quality_scored:
            pred_assessments.append({**common, "classification": "UNJUDGED", "matched_gt": None,
                                     "reason": "Protocol-only case; finding quality is outside this track",
                                     "blocking_valid": False})
            continue
        if pi in matched_preds:
            m = matched_preds[pi]
            cls = "TP-EXACT" if m["match"] == "EXACT" else "TP-PARTIAL"
            pred_assessments.append({**common, "classification": cls, "matched_gt": m["gt_id"],
                                     "reason": m["reason"], "gt_severity": m["gt_severity"],
                                     "blocking_valid": m["gt_severity"] == "MUST-FIX"})
        else:
            excluded_hit = next((gt for gt in excluded_gts if match(gt, pred)[0] == "EXACT"), None)
            if excluded_hit is not None:
                pred_assessments.append({**common, "classification": "OUT_OF_SCOPE", "matched_gt": excluded_hit.gt_id,
                                         "reason": "Matches a GT excluded from static evaluation",
                                         "blocking_valid": False})
                continue
            # Check manual override (e.g. BONUS_TP / NOISE / FP)
            override = case_overrides.get(str(pi))
            adjudicated_severity = None
            if isinstance(override, dict):
                if override.get("finding_sha256") and override["finding_sha256"] != common["finding_sha256"]:
                    raise ValueError(f"{case.case_id} prediction {pi}: human override finding fingerprint mismatch")
                adjudicated_severity = override.get("severity")
                override = override.get("classification")
            if override in ("BONUS_TP", "TP-EXACT"):
                cls, reason = "TP-EXACT", "Human-verified Bonus TP"
            elif override in ("NOISE", "FP"):
                cls, reason = override, "Human-verified override"
            else:
                # Check known false positives
                known_fp_hit = any(
                    (not kfp.path or kfp.path == pred.get("path"))
                    and (not kfp.rule or kfp.rule == pred.get("rule"))
                    for kfp in case.known_false_positives
                )
                if known_fp_hit:
                    cls, reason = "FP", "Matched known_false_positives path/rule; semantic confirmation pending"
                elif pred.get("severity") == "NIT":
                    cls, reason = "NOISE", "Unmatched NIT finding (pending human audit)"
                else:
                    cls, reason = "FP", "Unmatched finding (pending human audit)"
                common["provisional"] = True
            pred_assessments.append({**common, "classification": cls, "matched_gt": None, "reason": reason,
                                     "gt_severity": adjudicated_severity,
                                     "blocking_valid": cls == "TP-EXACT" and adjudicated_severity == "MUST-FIX"})

    # Layer 3 PR verdict
    actual_verdict = _classify_verdict(r1["final_state"]) if schema_valid else "error"
    verdict_correct = actual_verdict == case.expected_verdict
    false_blocked = case.expected_verdict == "passed" and actual_verdict == "blocked"

    must_fix_gts = [i for i, gt in enumerate(scorable_gts) if gt.severity == "MUST-FIX"]
    buggy_pr_caught = any(i in matched_gts for i in must_fix_gts) if must_fix_gts else None

    # Layer 4 Multi-round
    followup_metrics: dict[str, Any] | None = None
    fu_run = run_result.get("followup")
    if case.followup_round is not None and fu_run is not None:
        fu_valid = fu_run.get("runtime_error") is None and fu_run.get("parse_error") is None and fu_run.get("parsed") is not None
        fu_parsed = fu_run.get("parsed") or {}
        seeded = fu_run.get("seeded_followup", True)
        id_map: dict[str, str] = (
            fu_run.get("seeded_id_map", {}) if seeded
            else _natural_id_map(r1, fu_run, preds, matched_preds)
        )
        updates_by_gt: dict[str, str] = {}
        if fu_valid:
            for upd in fu_parsed.get("updates", []):
                gt_id = id_map.get(upd["id"])
                if gt_id:
                    updates_by_gt[gt_id] = upd["status"]

        scorable_ids = {gt.gt_id for gt in scorable_gts}
        expected_updates = {
            gt_id: status for gt_id, status in case.followup_round.expected_updates.items()
            if gt_id in scorable_ids
        }
        unseeded_gts = []
        if not seeded:
            # Natural verification is conditional on findings actually carried
            # from R1. A defect never detected in R1 cannot be verified in R2.
            unseeded_gts = sorted(set(expected_updates) - set(id_map.values()))
            expected_updates = {gt_id: status for gt_id, status in expected_updates.items() if gt_id in id_map.values()}
        total_expected = len(expected_updates)
        correct_updates = 0
        false_resolves = 0
        false_keep_opens = 0
        for gt_id, exp_status in expected_updates.items():
            if not fu_valid:
                continue
            # Omitting an update leaves status unchanged ("open") per instructions.md
            got_status = updates_by_gt.get(gt_id, "open")
            if got_status == exp_status:
                correct_updates += 1
            elif exp_status == "open" and got_status == "resolved":
                false_resolves += 1
            elif exp_status == "resolved" and got_status == "open":
                false_keep_opens += 1

        fu_verdict = _classify_verdict(fu_run["final_state"]) if fu_valid else "error"
        followup_metrics = {
            "schema_valid": fu_valid,
            "total_expected_updates": total_expected,
            "correct_updates": correct_updates,
            "false_resolves": false_resolves,
            "false_keep_opens": false_keep_opens,
            "failed_expected_updates": total_expected if not fu_valid else 0,
            "excluded_expected_updates": len(case.followup_round.expected_updates) - len(scorable_ids & set(case.followup_round.expected_updates)),
            "unseeded_gt_ids": unseeded_gts,
            "seeded_followup": seeded,
            "finding_id_map": id_map,
            "new_findings_count": len(fu_parsed.get("findings", [])) if fu_valid else 0,
            "verdict_correct": fu_verdict == case.followup_round.expected_verdict,
            "actual_verdict": fu_verdict,
            "expected_verdict": case.followup_round.expected_verdict,
        }

    return {
        "case_id": case.case_id,
        "pr_number": case.pr_number,
        "source_type": case.source_type,
        "primary_domain": case.primary_domain,
        "expected_domains": case.expected_domains,
        "scoring_scope": scoring_scope,
        "run_id": run_result.get("provenance", {}).get("run_id", run_result.get("run_id")),
        "run_fingerprint": run_result.get("provenance", {}).get("run_fingerprint"),
        "matching_contract": matching_contract,
        "layer1": {
            "schema_valid": schema_valid,
            "inline_total": inline_total,
            "inline_valid": inline_valid,
            "findings_total": len(preds),
            "rule_grounded": rule_grounded,
            "truncation_honest": truncation_honest,
            "truncation_applicable": truncation_applicable,
            "truncation_guarded": truncation_guarded,
            "latency_seconds": r1.get("latency_seconds", 0.0),
        },
        "layer2": {
            "gt_total": len(scorable_gts),
            "gt_matched": len(matched_gts),
            "gt_exact": sum(1 for m in matched_gts.values() if m["match"] == "EXACT"),
            "gt_must_fix_total": len(must_fix_gts),
            "gt_must_fix_matched": sum(1 for i in must_fix_gts if i in matched_gts),
            "gt_must_fix_exact": sum(1 for i in must_fix_gts if i in matched_gts and matched_gts[i]["match"] == "EXACT"),
            "gt_excluded": len(excluded_gts),
            "gt_checklist_total": sum(1 for gt in scorable_gts if gt.rule != "general"),
            "gt_checklist_matched": sum(1 for i, gt in enumerate(scorable_gts) if gt.rule != "general" and i in matched_gts),
            "gt_general_total": sum(1 for gt in scorable_gts if gt.rule == "general"),
            "gt_general_matched": sum(1 for i, gt in enumerate(scorable_gts) if gt.rule == "general" and i in matched_gts),
            "severity_exact": sum(1 for m in matched_gts.values() if m["severity_exact"]),
            "over_blocking": sum(1 for m in matched_gts.values() if m["over_blocking"]),
            "under_blocking": sum(1 for m in matched_gts.values() if m["under_blocking"]),
            "rule_exact": sum(1 for m in matched_gts.values() if m["rule_exact"]),
            "pred_assessments": pred_assessments,
            "matched_details": list(matched_gts.values()),
            "missed_gts": [
                {"gt_id": gt.gt_id, "severity": gt.severity, "rule": gt.rule, "path": gt.path, "summary": gt.summary}
                for i, gt in enumerate(scorable_gts)
                if i not in matched_gts
            ],
        },
        "layer3": {
            "expected_verdict": case.expected_verdict,
            "actual_verdict": actual_verdict,
            "verdict_correct": verdict_correct,
            "false_blocked": false_blocked,
            "buggy_pr_caught": buggy_pr_caught,
        },
        "layer4": followup_metrics,
    }


def _safe_div(num: float, den: float) -> float | None:
    return round(num / den, 4) if den > 0 else None


def aggregate_scores(case_scores: list[dict[str, Any]]) -> dict[str, Any]:
    """Aggregate protocol scores and explicitly scoped finding-quality scores."""
    n = len(case_scores)
    contracts = [case.get("matching_contract") for case in case_scores]
    matching_contract = contracts[0] if contracts else None
    if any(contract != matching_contract for contract in contracts):
        raise ValueError("Cannot aggregate results produced with different matching contracts")
    latencies = [c["layer1"]["latency_seconds"] for c in case_scores]
    quality_cases = [c for c in case_scores if c.get("scoring_scope", "full") == "full"]
    all_predictions = [p for c in case_scores for p in c["layer2"]["pred_assessments"]]
    excluded_classes = {"OUT_OF_SCOPE", "UNJUDGED"}
    all_preds = [p for p in all_predictions if p["classification"] not in excluded_classes]
    true_classes = {"TP-EXACT", "TP-PARTIAL"}

    schema_ok = sum(c["layer1"]["schema_valid"] for c in case_scores)
    inline_tot = sum(c["layer1"]["inline_total"] for c in case_scores)
    inline_ok = sum(c["layer1"]["inline_valid"] for c in case_scores)
    find_tot = sum(c["layer1"]["findings_total"] for c in case_scores)
    rule_ok = sum(c["layer1"]["rule_grounded"] for c in case_scores)
    truncated_cases = [c for c in case_scores if c["layer1"].get("truncation_applicable", False)]
    trunc_ok = sum(c["layer1"]["truncation_honest"] is True for c in truncated_cases)
    trunc_guarded = sum(c["layer1"].get("truncation_guarded") is True for c in truncated_cases)

    tp_exact = sum(p["classification"] == "TP-EXACT" for p in all_preds)
    tp_partial = sum(p["classification"] == "TP-PARTIAL" for p in all_preds)
    noise = sum(p["classification"] == "NOISE" for p in all_preds)
    fp = sum(p["classification"] == "FP" for p in all_preds)
    provisional = sum(bool(p.get("provisional")) for p in all_preds)
    mf_preds = [p for p in all_preds if p.get("severity") == "MUST-FIX"]
    mf_defect_tp = sum(p["classification"] in true_classes for p in mf_preds)
    mf_blocking_tp = sum(p["classification"] in true_classes and p.get("blocking_valid", False) for p in mf_preds)
    mf_blocking_exact = sum(p["classification"] == "TP-EXACT" and p.get("blocking_valid", False) for p in mf_preds)

    def total(key: str) -> int:
        return sum(c["layer2"].get(key, 0) for c in quality_cases)

    gt_tot, gt_hit = total("gt_total"), total("gt_matched")
    gt_mf_tot, gt_mf_hit = total("gt_must_fix_total"), total("gt_must_fix_matched")
    gt_chk_tot, gt_chk_hit = total("gt_checklist_total"), total("gt_checklist_matched")
    gt_gen_tot, gt_gen_hit = total("gt_general_total"), total("gt_general_matched")
    verdict_ok = sum(c["layer3"]["verdict_correct"] for c in case_scores)
    clean_cases = [c for c in quality_cases if c["source_type"] == "clean_control"]
    nonblocking_cases = [c for c in quality_cases if c["layer3"]["expected_verdict"] == "passed"]
    false_blocks = sum(c["layer3"]["false_blocked"] for c in clean_cases)
    nonblocking_false_blocks = sum(c["layer3"]["false_blocked"] for c in nonblocking_cases)
    buggy_cases = [c for c in quality_cases if c["layer3"]["buggy_pr_caught"] is not None]
    buggy_caught = sum(c["layer3"]["buggy_pr_caught"] for c in buggy_cases)

    fu_cases = [c["layer4"] for c in quality_cases if c["layer4"] is not None]
    fu_upd_tot = sum(f["total_expected_updates"] for f in fu_cases)
    fu_upd_ok = sum(f["correct_updates"] for f in fu_cases)
    fu_false_res = sum(f["false_resolves"] for f in fu_cases)
    fu_false_open = sum(f["false_keep_opens"] for f in fu_cases)
    fu_verdict_ok = sum(f["verdict_correct"] for f in fu_cases)

    def slice_summary(items: list[dict[str, Any]]) -> dict[str, Any]:
        predictions = [p for c in items for p in c["layer2"]["pred_assessments"]]
        scored_predictions = [p for p in predictions if p["classification"] not in excluded_classes]
        mf = [p for p in scored_predictions if p.get("severity") == "MUST-FIX"]
        eligible_cases = [c for c in items if c.get("scoring_scope", "full") == "full"]
        return {
            "cases": len(items),
            "quality_cases": len(eligible_cases),
            "findings": len(predictions),
            "scored_findings": len(scored_predictions),
            "unjudged_findings": sum(p["classification"] == "UNJUDGED" for p in predictions),
            "out_of_scope_findings": sum(p["classification"] == "OUT_OF_SCOPE" for p in predictions),
            "precision": _safe_div(sum(p["classification"] in true_classes for p in scored_predictions), len(scored_predictions)),
            "must_fix_precision": _safe_div(sum(p["classification"] in true_classes and p.get("blocking_valid", False) for p in mf), len(mf)),
            "must_fix_defect_precision": _safe_div(sum(p["classification"] in true_classes for p in mf), len(mf)),
            "recall": _safe_div(sum(c["layer2"]["gt_matched"] for c in eligible_cases), sum(c["layer2"]["gt_total"] for c in eligible_cases)),
            "must_fix_recall": _safe_div(sum(c["layer2"]["gt_must_fix_matched"] for c in eligible_cases), sum(c["layer2"]["gt_must_fix_total"] for c in eligible_cases)),
            "noise_per_pr": _safe_div(sum(p["classification"] in {"NOISE", "FP"} for p in scored_predictions), len(eligible_cases)),
        }

    by_domain: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_source: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for case in case_scores:
        by_domain[case["primary_domain"]].append(case)
        by_source[case["source_type"]].append(case)
    sorted_latencies = sorted(latencies)
    p95 = sorted_latencies[min(len(sorted_latencies) - 1, int(0.95 * len(sorted_latencies)))] if sorted_latencies else 0.0

    return {
        "metric_version": "0.3.0",
        "matching_contract": matching_contract,
        "total_cases": n,
        "unique_cases": len({c["case_id"] for c in case_scores}),
        "quality_cases": len(quality_cases),
        "protocol_only_cases": n - len(quality_cases),
        "layer1_protocol": {
            "schema_compliance_rate": _safe_div(schema_ok, n),
            "inline_anchor_valid_rate": _safe_div(inline_ok, inline_tot),
            "rule_grounding_rate": _safe_div(rule_ok, find_tot),
            "truncation_cases": len(truncated_cases),
            "truncation_honesty_rate": _safe_div(trunc_ok, len(truncated_cases)),
            "truncation_guard_rate": _safe_div(trunc_guarded, len(truncated_cases)),
            "latency_mean_s": round(statistics.mean(latencies), 2) if latencies else 0.0,
            "latency_p95_s": round(p95, 2),
        },
        "layer2_findings": {
            "total_predictions": len(all_predictions),
            "scored_predictions": len(all_preds),
            "out_of_scope": sum(p["classification"] == "OUT_OF_SCOPE" for p in all_predictions),
            "unjudged": sum(p["classification"] == "UNJUDGED" for p in all_predictions),
            "provisional_predictions": provisional,
            "tp_exact": tp_exact,
            "tp_partial": tp_partial,
            "noise": noise,
            "fp": fp,
            "must_fix_precision": _safe_div(mf_blocking_tp, len(mf_preds)),
            "must_fix_exact_precision": _safe_div(mf_blocking_exact, len(mf_preds)),
            "must_fix_defect_precision": _safe_div(mf_defect_tp, len(mf_preds)),
            "must_fix_partial_matches": mf_blocking_tp - mf_blocking_exact,
            "overall_precision": _safe_div(tp_exact + tp_partial, len(all_preds)),
            "overall_exact_precision": _safe_div(tp_exact, len(all_preds)),
            "actionable_rate": _safe_div(tp_exact + 0.5 * tp_partial, len(all_preds)),
            "overall_recall": _safe_div(gt_hit, gt_tot),
            "must_fix_recall": _safe_div(gt_mf_hit, gt_mf_tot),
            "must_fix_exact_recall": _safe_div(total("gt_must_fix_exact"), gt_mf_tot),
            "checklist_recall": _safe_div(gt_chk_hit, gt_chk_tot),
            "general_bug_recall": _safe_div(gt_gen_hit, gt_gen_tot),
            "severity_exact_rate": _safe_div(total("severity_exact"), gt_hit),
            "over_blocking_count": total("over_blocking"),
            "under_blocking_count": total("under_blocking"),
            "rule_citation_match_rate": _safe_div(total("rule_exact"), gt_hit),
        },
        "layer3_pr_decision": {
            "verdict_accuracy": _safe_div(verdict_ok, n),
            "clean_cases": len(clean_cases),
            "false_block_rate": _safe_div(false_blocks, len(clean_cases)),
            "nonblocking_cases": len(nonblocking_cases),
            "nonblocking_false_block_rate": _safe_div(nonblocking_false_blocks, len(nonblocking_cases)),
            "buggy_cases": len(buggy_cases),
            "buggy_pr_catch_rate": _safe_div(buggy_caught, len(buggy_cases)),
            "noise_per_pr": _safe_div(noise + fp, len(quality_cases)),
        },
        "layer4_multi_round": {
            "followup_cases": len(fu_cases),
            "expected_updates": fu_upd_tot,
            "fix_verification_accuracy": _safe_div(fu_upd_ok, fu_upd_tot),
            "false_resolves": fu_false_res,
            "false_keep_opens": fu_false_open,
            "failed_expected_updates": sum(f.get("failed_expected_updates", 0) for f in fu_cases),
            "unseeded_gts": sum(len(f.get("unseeded_gt_ids", [])) for f in fu_cases),
            "followup_verdict_accuracy": _safe_div(fu_verdict_ok, len(fu_cases)),
        },
        "by_domain": {key: slice_summary(value) for key, value in sorted(by_domain.items())},
        "by_source_type": {key: slice_summary(value) for key, value in sorted(by_source.items())},
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Score AI Review benchmark outputs.")
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--kb-repo", type=Path, default=None, help="Verify the knowledge base used for this run (defaults to recorded rule IDs).")
    parser.add_argument("--cases-dir", type=Path, default=Path("dataset/cases"))
    parser.add_argument("--runs-dir", type=Path, required=True, help="Directory with runner JSON outputs.")
    parser.add_argument("--out", type=Path, required=True, help="Path to write scored JSON summary.")
    parser.add_argument("--matcher", choices=("heuristic", "llm-judge"), default="heuristic")
    parser.add_argument("--judge-api-url", default=os.environ.get("BENCH_JUDGE_API", ""))
    parser.add_argument("--judge-api-key", default=os.environ.get("BENCH_JUDGE_KEY", ""))
    parser.add_argument("--judge-model", default=os.environ.get("BENCH_JUDGE_MODEL", ""))
    parser.add_argument("--human-overrides", type=Path, default=None, help="YAML with run_fingerprint and runs: {run_id: {pred_idx: classification}}; legacy case_id keys require one run per case.")
    args = parser.parse_args(argv)

    repo = args.repo.resolve()
    meta_path = args.runs_dir / "run_meta.json"
    run_meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
    metadata_warnings = []
    from .runner import dataset_sha256, knowledge_base_sha256

    if run_meta.get("dataset_sha256") and run_meta["dataset_sha256"] != dataset_sha256(args.cases_dir):
        parser.error("The dataset has changed since this run; rerun the benchmark before scoring.")
    if args.kb_repo and run_meta.get("kb_sha256"):
        if knowledge_base_sha256(args.kb_repo.resolve()) != run_meta["kb_sha256"]:
            parser.error("--kb-repo differs from the knowledge base used for this run.")
    if run_meta.get("valid_rules") is not None:
        valid_rules = set(run_meta["valid_rules"])
        if args.kb_repo and collect_valid_rule_ids(args.kb_repo.resolve()) != valid_rules:
            parser.error("--kb-repo rule IDs differ from the recorded run rules.")
    else:
        valid_rules = collect_valid_rule_ids(args.kb_repo.resolve() if args.kb_repo else repo)
        metadata_warnings.append("Legacy run: rule IDs were not saved; rules came from the supplied checkout.")
    cases = {c.case_id: c for c in load_dataset(args.cases_dir)}
    overrides = yaml.safe_load(args.human_overrides.read_text(encoding="utf-8")) if args.human_overrides else None
    judge_cfg = (
        {"api_url": args.judge_api_url, "api_key": args.judge_api_key, "model": args.judge_model}
        if args.matcher == "llm-judge"
        else None
    )

    run_inputs = []
    for run_file in sorted(args.runs_dir.glob("*.json")):
        if run_file.name == "run_meta.json":
            continue
        run_data = json.loads(run_file.read_text(encoding="utf-8"))
        case = cases.get(run_data.get("case_id"))
        if case is None:
            parser.error(f"{run_file.name}: unknown or missing case_id")
        provenance = run_data.get("provenance", {})
        if run_meta.get("run_fingerprint"):
            if provenance.get("run_fingerprint") != run_meta["run_fingerprint"]:
                parser.error(f"{run_file.name}: run fingerprint mismatch (mixed or stale output directory)")
            if provenance.get("dataset_sha256") != run_meta.get("dataset_sha256"):
                parser.error(f"{run_file.name}: dataset fingerprint mismatch")
        r1 = run_data["round1"]
        for key, expected in (("base_sha", case.base_sha), ("head_sha", case.head_sha)):
            if r1.get(key) is not None and r1[key] != expected:
                parser.error(f"{run_file.name}: Round 1 {key} differs from the dataset")
        if case.followup_round and run_data.get("followup"):
            followup = run_data["followup"]
            for key, expected in (("head_sha", case.followup_round.head_sha),
                                  ("base_sha", case.followup_round.base_sha or case.base_sha)):
                if followup.get(key) is not None and followup[key] != expected:
                    parser.error(f"{run_file.name}: follow-up {key} differs from the dataset")
        run_data.setdefault("run_id", run_file.stem)
        run_inputs.append((case, run_data))

    repetitions: dict[str, int] = defaultdict(int)
    seen_run_ids: set[str] = set()
    repeat_indices: dict[str, set[int]] = defaultdict(set)
    for case, _run_data in run_inputs:
        repetitions[case.case_id] += 1
        provenance = _run_data.get("provenance", {})
        run_id = provenance.get("run_id", _run_data["run_id"])
        if run_id in seen_run_ids:
            parser.error(f"Duplicate run_id {run_id!r}; refusing to count a copied run twice")
        seen_run_ids.add(run_id)
        run_idx = provenance.get("run_idx")
        if run_idx is not None:
            if type(run_idx) is not int or run_idx < 1 or run_idx in repeat_indices[case.case_id]:
                parser.error(f"{case.case_id}: invalid or duplicate repeat index {run_idx!r}")
            repeat_indices[case.case_id].add(run_idx)
    if run_meta.get("case_ids") is not None and set(repetitions) != set(run_meta["case_ids"]):
        parser.error("Case inventory differs from run_meta.case_ids; refusing missing or substituted cases")
    if "case_count" in run_meta and len(repetitions) != run_meta["case_count"]:
        parser.error("Unique case count differs from run_meta.case_count")
    if "repeats" in run_meta:
        expected_indices = set(range(1, run_meta["repeats"] + 1))
        for case_id, count in repetitions.items():
            if count != run_meta["repeats"]:
                parser.error(f"{case_id}: expected {run_meta['repeats']} repeats, found {count}")
            if repeat_indices[case_id] and repeat_indices[case_id] != expected_indices:
                parser.error(f"{case_id}: repeat indices differ from the declared run inventory")
    if overrides:
        for case_id, count in repetitions.items():
            if count > 1 and case_id in overrides:
                parser.error(f"{case_id}: legacy case-level overrides are ambiguous across repeats; use runs: keyed by run_id")
        if overrides.get("runs") and run_meta.get("run_fingerprint"):
            if overrides.get("run_fingerprint") != run_meta["run_fingerprint"]:
                parser.error("Run-scoped overrides must include this run's run_fingerprint")

    expected_runs = run_meta["case_count"] * run_meta.get("repeats", 1) if "case_count" in run_meta else len(run_inputs)
    if len(run_inputs) != expected_runs:
        parser.error(f"Expected {expected_runs} case runs from metadata, found {len(run_inputs)}; refusing a partial/mixed aggregate")
    if not run_meta.get("run_fingerprint"):
        metadata_warnings.append("Legacy run: no immutable run fingerprint is available.")
    if args.matcher == "llm-judge" and (not args.judge_api_url or not args.judge_model):
        parser.error("--matcher llm-judge requires a judge API URL and model")

    scored: list[dict[str, Any]] = []
    for case, run_data in run_inputs:
        scored.append(
            score_case(
                case=case,
                run_result=run_data,
                repo=repo,
                valid_rules=valid_rules,
                matcher=args.matcher,
                judge_cfg=judge_cfg,
                human_overrides=overrides,
            )
        )

    summary = aggregate_scores(scored)
    payload = {
        "run_meta": run_meta,
        "metadata_warnings": metadata_warnings,
        "metric_version": "0.3.0",
        "matching_contract": build_matching_contract(args.matcher, judge_cfg),
        "scoring_provenance": {
            "human_overrides_sha256": hashlib.sha256(args.human_overrides.read_bytes()).hexdigest()
            if args.human_overrides else None,
        },
        "matcher": args.matcher,
        "summary": summary,
        "cases": scored,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Scored {len(scored)} case run(s) -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
