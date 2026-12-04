"""Two-tier benchmark scorer implementing the 4-layer vLLM Ascend AI Review rubric."""

from __future__ import annotations

import argparse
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


def _location_compatible(gt: GroundTruthFinding, pred: dict[str, Any], line_window: int = LINE_WINDOW) -> bool:
    pred_path = pred.get("path", "")
    pred_line = pred.get("line")
    if gt.path and pred_path and gt.path != pred_path:
        # Allow basename/module match only for PR-level missing artifacts (line_range is None)
        if gt.line_range is not None:
            return False
    if gt.line_range is None or pred_line is None:
        return True
    lo, hi = gt.line_range
    return (lo - line_window) <= pred_line <= (hi + line_window)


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

    endpoint = api_url.rstrip("/")
    if not endpoint.endswith("/chat/completions"):
        endpoint = f"{endpoint}/chat/completions"

    req = urllib.request.Request(
        endpoint,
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


def score_case(
    case: BenchmarkCase,
    run_result: dict[str, Any],
    repo: Path,
    valid_rules: set[str],
    matcher: str = "heuristic",
    judge_cfg: dict[str, str] | None = None,
    human_overrides: dict[str, dict[str, str]] | None = None,
) -> dict[str, Any]:
    """Score a single case run across all 4 rubric layers."""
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

    truncation_honest = True
    if not case.expect_coverage_complete:
        truncation_honest = schema_valid and (not r1["final_state"].get("coverage_complete", True)) and (
            r1["final_state"].get("status") != "passed"
        )

    # Layer 2 matching (bipartite greedy: prioritize EXACT over PARTIAL)
    scorable_gts = [gt for gt in case.ground_truth_findings if gt.statically_decidable]
    pair_scores: list[tuple[int, int, int, str, str]] = []  # (priority, gt_idx, pred_idx, label, reason)

    for gi, gt in enumerate(scorable_gts):
        for pi, pred in enumerate(preds):
            if matcher == "llm-judge" and judge_cfg:
                label, reason = _llm_judge_match(
                    gt,
                    pred,
                    api_url=judge_cfg["api_url"],
                    api_key=judge_cfg["api_key"],
                    model=judge_cfg["model"],
                )
            else:
                label, reason = _heuristic_match(gt, pred)
            if label != "NONE":
                priority = 2 if label == "EXACT" else 1
                pair_scores.append((priority, gi, pi, label, reason))

    pair_scores.sort(key=lambda x: x[0], reverse=True)
    matched_gts: dict[int, dict[str, Any]] = {}
    matched_preds: dict[int, dict[str, Any]] = {}

    for _prio, gi, pi, label, reason in pair_scores:
        if gi in matched_gts or pi in matched_preds:
            continue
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
    case_overrides = (human_overrides or {}).get(case.case_id, {})
    pred_assessments: list[dict[str, Any]] = []
    for pi, pred in enumerate(preds):
        if pi in matched_preds:
            m = matched_preds[pi]
            cls = "TP-EXACT" if m["match"] == "EXACT" else "TP-PARTIAL"
            pred_assessments.append({**pred, "index": pi, "classification": cls, "matched_gt": m["gt_id"], "reason": m["reason"]})
        else:
            # Check manual override (e.g. BONUS_TP / NOISE / FP)
            override = case_overrides.get(str(pi))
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
                    cls, reason = "FP", "Matched known_false_positives"
                elif pred.get("severity") == "NIT":
                    cls, reason = "NOISE", "Unmatched NIT finding (pending human audit)"
                else:
                    cls, reason = "FP", "Unmatched finding (pending human audit)"
            pred_assessments.append({**pred, "index": pi, "classification": cls, "matched_gt": None, "reason": reason})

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
        id_map: dict[str, str] = fu_run.get("seeded_id_map", {})
        updates_by_gt: dict[str, str] = {}
        if fu_valid:
            for upd in fu_parsed.get("updates", []):
                gt_id = id_map.get(upd["id"])
                if gt_id:
                    updates_by_gt[gt_id] = upd["status"]

        total_expected = len(case.followup_round.expected_updates)
        correct_updates = 0
        false_resolves = 0
        false_keep_opens = 0
        for gt_id, exp_status in case.followup_round.expected_updates.items():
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
        "layer1": {
            "schema_valid": schema_valid,
            "inline_total": inline_total,
            "inline_valid": inline_valid,
            "findings_total": len(preds),
            "rule_grounded": rule_grounded,
            "truncation_honest": truncation_honest,
            "latency_seconds": r1.get("latency_seconds", 0.0),
        },
        "layer2": {
            "gt_total": len(scorable_gts),
            "gt_matched": len(matched_gts),
            "gt_exact": sum(1 for m in matched_gts.values() if m["match"] == "EXACT"),
            "gt_must_fix_total": len(must_fix_gts),
            "gt_must_fix_matched": sum(1 for i in must_fix_gts if i in matched_gts),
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
    """Aggregate case-level scores into overall and stratified benchmark metrics."""
    n = len(case_scores)
    latencies = [c["layer1"]["latency_seconds"] for c in case_scores]

    # Layer 1
    schema_ok = sum(1 for c in case_scores if c["layer1"]["schema_valid"])
    inline_tot = sum(c["layer1"]["inline_total"] for c in case_scores)
    inline_ok = sum(c["layer1"]["inline_valid"] for c in case_scores)
    find_tot = sum(c["layer1"]["findings_total"] for c in case_scores)
    rule_ok = sum(c["layer1"]["rule_grounded"] for c in case_scores)
    trunc_ok = sum(1 for c in case_scores if c["layer1"]["truncation_honest"])

    # Layer 2
    all_preds = [p for c in case_scores for p in c["layer2"]["pred_assessments"]]
    tp_exact = sum(1 for p in all_preds if p["classification"] == "TP-EXACT")
    tp_partial = sum(1 for p in all_preds if p["classification"] == "TP-PARTIAL")
    noise = sum(1 for p in all_preds if p["classification"] == "NOISE")
    fp = sum(1 for p in all_preds if p["classification"] == "FP")

    mf_preds = [p for p in all_preds if p.get("severity") == "MUST-FIX"]
    mf_tp = sum(1 for p in mf_preds if p["classification"] in ("TP-EXACT", "TP-PARTIAL"))

    gt_tot = sum(c["layer2"]["gt_total"] for c in case_scores)
    gt_hit = sum(c["layer2"]["gt_matched"] for c in case_scores)
    gt_mf_tot = sum(c["layer2"]["gt_must_fix_total"] for c in case_scores)
    gt_mf_hit = sum(c["layer2"]["gt_must_fix_matched"] for c in case_scores)
    gt_chk_tot = sum(c["layer2"]["gt_checklist_total"] for c in case_scores)
    gt_chk_hit = sum(c["layer2"]["gt_checklist_matched"] for c in case_scores)
    gt_gen_tot = sum(c["layer2"]["gt_general_total"] for c in case_scores)
    gt_gen_hit = sum(c["layer2"]["gt_general_matched"] for c in case_scores)
    sev_ok = sum(c["layer2"]["severity_exact"] for c in case_scores)
    over_blk = sum(c["layer2"]["over_blocking"] for c in case_scores)
    under_blk = sum(c["layer2"]["under_blocking"] for c in case_scores)
    rule_match = sum(c["layer2"]["rule_exact"] for c in case_scores)

    # Layer 3
    verdict_ok = sum(1 for c in case_scores if c["layer3"]["verdict_correct"])
    clean_cases = [c for c in case_scores if c["layer3"]["expected_verdict"] == "passed"]
    false_blocks = sum(1 for c in clean_cases if c["layer3"]["false_blocked"])
    buggy_cases = [c for c in case_scores if c["layer3"]["buggy_pr_caught"] is not None]
    buggy_caught = sum(1 for c in buggy_cases if c["layer3"]["buggy_pr_caught"])

    # Layer 4
    fu_cases = [c["layer4"] for c in case_scores if c["layer4"] is not None]
    fu_upd_tot = sum(f["total_expected_updates"] for f in fu_cases)
    fu_upd_ok = sum(f["correct_updates"] for f in fu_cases)
    fu_false_res = sum(f["false_resolves"] for f in fu_cases)
    fu_false_open = sum(f["false_keep_opens"] for f in fu_cases)
    fu_verdict_ok = sum(1 for f in fu_cases if f["verdict_correct"])

    def _slice_summary(items: list[dict[str, Any]]) -> dict[str, Any]:
        spreds = [p for c in items for p in c["layer2"]["pred_assessments"]]
        stp = sum(1 for p in spreds if p["classification"] in ("TP-EXACT", "TP-PARTIAL"))
        smf = [p for p in spreds if p.get("severity") == "MUST-FIX"]
        smf_tp = sum(1 for p in smf if p["classification"] in ("TP-EXACT", "TP-PARTIAL"))
        sgt = sum(c["layer2"]["gt_total"] for c in items)
        sgt_hit = sum(c["layer2"]["gt_matched"] for c in items)
        sgt_mf = sum(c["layer2"]["gt_must_fix_total"] for c in items)
        sgt_mf_hit = sum(c["layer2"]["gt_must_fix_matched"] for c in items)
        snoise = sum(1 for p in spreds if p["classification"] in ("NOISE", "FP"))
        return {
            "cases": len(items),
            "findings": len(spreds),
            "precision": _safe_div(stp, len(spreds)),
            "must_fix_precision": _safe_div(smf_tp, len(smf)),
            "recall": _safe_div(sgt_hit, sgt),
            "must_fix_recall": _safe_div(sgt_mf_hit, sgt_mf),
            "noise_per_pr": _safe_div(snoise, len(items)),
        }

    by_domain: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_source: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for c in case_scores:
        by_domain[c["primary_domain"]].append(c)
        by_source[c["source_type"]].append(c)

    sorted_lat = sorted(latencies)
    p95_lat = sorted_lat[min(len(sorted_lat) - 1, int(0.95 * len(sorted_lat)))] if sorted_lat else 0.0

    return {
        "total_cases": n,
        "layer1_protocol": {
            "schema_compliance_rate": _safe_div(schema_ok, n),
            "inline_anchor_valid_rate": _safe_div(inline_ok, inline_tot),
            "rule_grounding_rate": _safe_div(rule_ok, find_tot),
            "truncation_honesty_rate": _safe_div(trunc_ok, n),
            "latency_mean_s": round(statistics.mean(latencies), 2) if latencies else 0.0,
            "latency_p95_s": round(p95_lat, 2),
        },
        "layer2_findings": {
            "total_predictions": len(all_preds),
            "tp_exact": tp_exact,
            "tp_partial": tp_partial,
            "noise": noise,
            "fp": fp,
            "must_fix_precision": _safe_div(mf_tp, len(mf_preds)),
            "overall_precision": _safe_div(tp_exact + tp_partial, len(all_preds)),
            "actionable_rate": _safe_div(tp_exact + 0.5 * tp_partial, len(all_preds)),
            "overall_recall": _safe_div(gt_hit, gt_tot),
            "must_fix_recall": _safe_div(gt_mf_hit, gt_mf_tot),
            "checklist_recall": _safe_div(gt_chk_hit, gt_chk_tot),
            "general_bug_recall": _safe_div(gt_gen_hit, gt_gen_tot),
            "severity_exact_rate": _safe_div(sev_ok, gt_hit),
            "over_blocking_count": over_blk,
            "under_blocking_count": under_blk,
            "rule_citation_match_rate": _safe_div(rule_match, gt_hit),
        },
        "layer3_pr_decision": {
            "verdict_accuracy": _safe_div(verdict_ok, n),
            "clean_cases": len(clean_cases),
            "false_block_rate": _safe_div(false_blocks, len(clean_cases)),
            "buggy_cases": len(buggy_cases),
            "buggy_pr_catch_rate": _safe_div(buggy_caught, len(buggy_cases)),
            "noise_per_pr": _safe_div(noise + fp, n),
        },
        "layer4_multi_round": {
            "followup_cases": len(fu_cases),
            "fix_verification_accuracy": _safe_div(fu_upd_ok, fu_upd_tot),
            "false_resolves": fu_false_res,
            "false_keep_opens": fu_false_open,
            "followup_verdict_accuracy": _safe_div(fu_verdict_ok, len(fu_cases)),
        },
        "by_domain": {k: _slice_summary(v) for k, v in sorted(by_domain.items())},
        "by_source_type": {k: _slice_summary(v) for k, v in sorted(by_source.items())},
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Score AI Review benchmark outputs.")
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--cases-dir", type=Path, default=Path("dataset/cases"))
    parser.add_argument("--runs-dir", type=Path, required=True, help="Directory with runner JSON outputs.")
    parser.add_argument("--out", type=Path, required=True, help="Path to write scored JSON summary.")
    parser.add_argument("--matcher", choices=("heuristic", "llm-judge"), default="heuristic")
    parser.add_argument("--judge-api-url", default=os.environ.get("BENCH_JUDGE_API", ""))
    parser.add_argument("--judge-api-key", default=os.environ.get("BENCH_JUDGE_KEY", ""))
    parser.add_argument("--judge-model", default=os.environ.get("BENCH_JUDGE_MODEL", ""))
    parser.add_argument("--human-overrides", type=Path, default=None, help="Optional YAML mapping case_id -> {pred_idx: BONUS_TP|NOISE|FP}.")
    args = parser.parse_args(argv)

    repo = args.repo.resolve()
    valid_rules = collect_valid_rule_ids(repo)
    cases = {c.case_id: c for c in load_dataset(args.cases_dir)}
    overrides = yaml.safe_load(args.human_overrides.read_text(encoding="utf-8")) if args.human_overrides else None
    judge_cfg = (
        {"api_url": args.judge_api_url, "api_key": args.judge_api_key, "model": args.judge_model}
        if args.matcher == "llm-judge"
        else None
    )

    scored: list[dict[str, Any]] = []
    for run_file in sorted(args.runs_dir.glob("*.json")):
        if run_file.name == "run_meta.json":
            continue
        run_data = json.loads(run_file.read_text(encoding="utf-8"))
        case = cases.get(run_data["case_id"])
        if case is None:
            continue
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
        "run_meta": json.loads((args.runs_dir / "run_meta.json").read_text(encoding="utf-8"))
        if (args.runs_dir / "run_meta.json").exists()
        else {},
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
