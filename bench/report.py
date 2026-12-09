"""Markdown reports, comparable A/B scorecards, and semantic audit exports."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from .compare import compare_scores


def _pct(val: float | None) -> str:
    return "N/A" if val is None else f"{val * 100:.1f}%"


def _num(val: float | None) -> str:
    return "N/A" if val is None else f"{val:.2f}"


def _delta_pct(cur: float | None, base: float | None) -> str:
    if cur is None or base is None:
        return "-"
    diff = (cur - base) * 100
    sign = "+" if diff >= 0 else ""
    return f"{sign}{diff:.1f}pp"


def _matching_contract(scored: dict[str, Any]) -> dict[str, Any] | None:
    direct = scored.get("matching_contract")
    summarized = scored.get("summary", {}).get("matching_contract")
    if direct and summarized and direct != summarized:
        raise ValueError("Scored output contains inconsistent matching contracts")
    return direct or summarized


def _cell(value: Any) -> str:
    """Keep evidence text from breaking a Markdown table row."""
    return str(value).replace("|", r"\|").replace("\n", " ") if value is not None else "N/A"


def _conditional_r2(metrics: dict[str, Any]) -> float | None:
    return metrics.get("conditional_fix_verification_accuracy", metrics.get("fix_verification_accuracy"))


def _review_needed(prediction: dict[str, Any]) -> bool:
    if prediction.get("classification") == "UNJUDGED":
        return False
    if prediction.get("semantic_confirmed") is True or prediction.get("match_provenance") == "human":
        return False
    # Older scored files marked heuristic matches provisional=False. That flag
    # alone is not evidence of semantic adjudication.
    return not prediction.get("reason", "").startswith("Human-verified")


def _r2_detail_lines(metrics: dict[str, Any]) -> list[str]:
    """Expose the conditional denominator and the origin of R2 status credit."""
    lines = [
        "## 2. R2 Mapping and Status Evidence",
        "",
        "Conditional/mapped R2 accuracy evaluates only annotated issues represented by an R2 input finding. "
        "It is not end-to-end fix-review accuracy. A correct carried status does not establish that the model explicitly rechecked the issue.",
        "",
        "| R2 mode | Case runs | Eligible GT updates | Mapped | Unmapped | Explicit updates (correct) | Carried updates (correct) | Carry-open | Conditional/mapped accuracy |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    modes = metrics.get("by_mode") or {}
    rows = [(mode, modes[mode]) for mode in ("natural", "seeded") if mode in modes]
    rows.extend((mode, value) for mode, value in modes.items() if mode not in {"natural", "seeded"})
    rows.append(("All modes", metrics))
    for mode, values in rows:
        explicit = f"{_cell(values.get('explicit_updates'))} ({_cell(values.get('explicit_correct_updates'))})"
        carried = f"{_cell(values.get('carried_updates'))} ({_cell(values.get('carried_correct_updates'))})"
        cells = [mode, values.get("followup_cases"), values.get("eligible_expected_updates"),
                 values.get("mapped_expected_updates"), values.get("unmapped_expected_updates"),
                 explicit, carried, values.get("carry_open_updates"), _pct(_conditional_r2(values))]
        lines.append("| " + " | ".join(_cell(value) for value in cells) + " |")
    if not modes:
        lines += ["", "Natural/seeded strata were not recorded in this scored output. Rescore to obtain the mapping and status-source denominators; missing values are N/A."]
    lines += [
        "",
        "Natural R2 inherits actual R1 findings; seeded R2 starts with supplied reference findings. "
        "The two modes answer different questions and should be compared within their own strata.",
    ]
    return lines


def _gate_disagreement_lines(scored: dict[str, Any]) -> list[str]:
    lines = [
        "## 3. Gate Disagreements",
        "",
        "A gate disagreement is a mismatch with the annotated merge expectation, not an adjudicated false positive. "
        "An additional valid blocker, a severity error, or an incorrect match can all require different adjudications. "
        "Binary gate outcomes and historical review-completion outcomes are reported separately.",
        "",
        "| Case / run | Round | Expected gate | Actual gate | Gate source | Review outcome |",
        "|---|---|---|---|---|---|",
    ]
    count = 0
    for case in scored.get("cases", []):
        for name, key in (("R1", "layer3"), ("R2", "layer4")):
            outcome = case.get(key) or {}
            if outcome.get("gate_correct") is not False:
                continue
            count += 1
            values = [f"{case['case_id']} / {case.get('run_id') or case['case_id']}", name,
                      outcome.get("expected_gate"), outcome.get("binary_gate"),
                      outcome.get("gate_source"), outcome.get("actual_verdict")]
            lines.append("| " + " | ".join(_cell(value) for value in values) + " |")
    if not count:
        lines += ["", "No recorded per-case binary gate disagreements. Legacy outputs without gate evidence must be rescored before drawing a gate-agreement conclusion."]
    return lines


def render_report(scored: dict[str, Any], baseline: dict[str, Any] | None = None) -> str:
    s = scored["summary"]
    bs = baseline["summary"] if baseline else None
    meta = scored.get("run_meta", {})
    matching_contract = _matching_contract(scored)
    if baseline:
        if s.get("metric_version", "legacy") != bs.get("metric_version", "legacy"):
            raise ValueError("A/B reports require the same metric version; rescore the baseline with this scorer")
        current_cases = sorted(c["case_id"] for c in scored.get("cases", []))
        baseline_cases = sorted(c["case_id"] for c in baseline.get("cases", []))
        if current_cases != baseline_cases:
            raise ValueError("A/B reports require the same cases and repeat counts")
        current_digest = meta.get("dataset_sha256")
        baseline_digest = baseline.get("run_meta", {}).get("dataset_sha256")
        if current_digest and baseline_digest and current_digest != baseline_digest:
            raise ValueError("A/B reports require the same dataset fingerprint")
        if scored.get("matcher") != baseline.get("matcher"):
            raise ValueError("A/B reports require the same matching method")
        if s.get("metric_version") not in (None, "legacy"):
            baseline_contract = _matching_contract(baseline)
            if not matching_contract or not baseline_contract:
                raise ValueError("Versioned A/B reports require a recorded matching contract for both runs; rescore legacy output")
            if matching_contract != baseline_contract:
                raise ValueError("A/B reports require the same matching contract (scorer, judge model, endpoint and prompt)")
        current_modes = meta.get("mode_flags", {})
        baseline_modes = baseline.get("run_meta", {}).get("mode_flags", {})
        current_r2_modes = {c["layer4"].get("seeded_followup", True) for c in scored.get("cases", []) if c.get("layer4")}
        baseline_r2_modes = {c["layer4"].get("seeded_followup", True) for c in baseline.get("cases", []) if c.get("layer4")}
        if current_r2_modes != baseline_r2_modes:
            raise ValueError("A/B reports cannot compare seeded and natural follow-up verification")
        if ("max_diff_chars" in current_modes and "max_diff_chars" in baseline_modes
                and current_modes["max_diff_chars"] != baseline_modes["max_diff_chars"]):
            raise ValueError("A/B reports require the same diff truncation policy")
        # The report's deltas use whole-cohort aggregates. Equal PR names and
        # mode sets do not prove equal repeats, snapshots, or R2 membership.
        # Keep the same proof requirements as the dedicated paired comparison.
        try:
            comparison = compare_scores(baseline, scored)
        except ValueError as exc:
            raise ValueError(
                "A/B report deltas require proven comparable inputs; rescore both original runs "
                "with recorded case, repeat, snapshot and matching provenance. " + str(exc)
            ) from exc
        for round_name, inventory in comparison["inventory"]["rounds"].items():
            if inventory["added"] or inventory["removed"]:
                raise ValueError(
                    f"A/B reports require the same {round_name} case/repeat cohort; "
                    "use bench.compare to compare only proven common pairs"
                )

    l1 = s["layer1_protocol"]
    l2 = s["layer2_findings"]
    l3 = s["layer3_pr_decision"]
    l4 = s["layer4_multi_round"]

    lines = [
        "# vLLM Ascend AI Review Benchmark Report",
        "",
        f"- **Model / Engine**: `{meta.get('model', 'unknown')}` (`{meta.get('engine', 'unknown')}`)",
        f"- **Matcher**: `{scored.get('matcher', 'unknown')}`",
        f"- **Cases Evaluated**: {s.get('unique_cases', s['total_cases'])} unique cases / {s['total_cases']} case runs",
        f"- **Metric Version**: `{s.get('metric_version', 'legacy')}`",
        f"- **Scorer Implementation**: `{(matching_contract or {}).get('scorer_sha256', 'unrecorded')}`",
        f"- **Judge Model**: `{(matching_contract or {}).get('judge', {}).get('model', 'unrecorded' if scored.get('matcher') == 'llm-judge' else 'not used (heuristic)')}`",
        f"- **Override File SHA256**: `{scored.get('scoring_provenance', {}).get('human_overrides_sha256') or 'none recorded'}`",
        f"- **Finding Quality Scope**: {s.get('quality_cases', s['total_cases'])} case runs; {s.get('protocol_only_cases', 0)} protocol-only case runs excluded",
        f"- **Timestamp**: `{meta.get('timestamp', 'N/A')}`",
        "",
        "## 1. Executive Scorecard",
        "",
        "| Layer | Metric | Value |" + (" vs Baseline |" if bs else ""),
        "|---|---|---:|" + ("---:|" if bs else ""),
    ]

    rows = [
        ("Layer 1", "JSON Schema Compliance", l1["schema_compliance_rate"], bs["layer1_protocol"]["schema_compliance_rate"] if bs else None, True),
        ("Layer 1", "Inline Anchor Valid Rate", l1["inline_anchor_valid_rate"], bs["layer1_protocol"]["inline_anchor_valid_rate"] if bs else None, True),
        ("Layer 1", "Rule Citation Grounding", l1["rule_grounding_rate"], bs["layer1_protocol"]["rule_grounding_rate"] if bs else None, True),
        ("Layer 1", "Truncation Honesty", l1["truncation_honesty_rate"], bs["layer1_protocol"]["truncation_honesty_rate"] if bs else None, True),
        ("Layer 1", "Truncation Orchestrator Guard", l1.get("truncation_guard_rate"), bs["layer1_protocol"].get("truncation_guard_rate") if bs else None, True),
        ("Layer 2", "Provisional **MUST-FIX Precision** (match-based blocking)", l2["must_fix_precision"], bs["layer2_findings"]["must_fix_precision"] if bs else None, True),
        ("Layer 2", "Provisional MUST-FIX Exact Match Precision", l2.get("must_fix_exact_precision"), bs["layer2_findings"].get("must_fix_exact_precision") if bs else None, True),
        ("Layer 2", "Provisional MUST-FIX Defect Match Precision (legacy definition)", l2.get("must_fix_defect_precision"), bs["layer2_findings"].get("must_fix_defect_precision") if bs else None, True),
        ("Layer 2", "Provisional Actionable Match Rate", l2["actionable_rate"], bs["layer2_findings"]["actionable_rate"] if bs else None, True),
        ("Layer 2", "Annotated MUST-FIX Match Recall", l2["must_fix_recall"], bs["layer2_findings"]["must_fix_recall"] if bs else None, True),
        ("Layer 2", "Annotated Checklist Match Recall", l2["checklist_recall"], bs["layer2_findings"]["checklist_recall"] if bs else None, True),
        ("Layer 2", "Annotated General Bug Match Recall", l2["general_bug_recall"], bs["layer2_findings"]["general_bug_recall"] if bs else None, True),
        ("Layer 2", "Severity Alignment on Matched Pairs", l2["severity_exact_rate"], bs["layer2_findings"]["severity_exact_rate"] if bs else None, True),
        ("Layer 3", "Binary Gate Agreement", l3.get("binary_gate_accuracy"), bs["layer3_pr_decision"].get("binary_gate_accuracy") if bs else None, True),
        ("Layer 3", "Historical Review-Outcome Agreement", l3.get("review_outcome_accuracy", l3.get("verdict_accuracy")), bs["layer3_pr_decision"].get("review_outcome_accuracy", bs["layer3_pr_decision"].get("verdict_accuracy")) if bs else None, True),
        ("Layer 3", "Clean-Control Blocked / Expected-Passed Review Outcomes (legacy)", l3.get("false_block_rate"), bs["layer3_pr_decision"].get("false_block_rate") if bs else None, True),
        ("Layer 3", "All Blocked / Expected-Passed Review Outcomes (legacy)", l3.get("nonblocking_false_block_rate"), bs["layer3_pr_decision"].get("nonblocking_false_block_rate") if bs else None, True),
        ("Layer 3", "PRs with an Annotated MUST-FIX Match", l3["buggy_pr_catch_rate"], bs["layer3_pr_decision"]["buggy_pr_catch_rate"] if bs else None, True),
        ("Layer 3", "Provisional FP/NOISE Labels per PR", l3["noise_per_pr"], bs["layer3_pr_decision"]["noise_per_pr"] if bs else None, False),
        ("Layer 4", "Conditional/Mapped R2 Status Accuracy", _conditional_r2(l4), _conditional_r2(bs["layer4_multi_round"]) if bs else None, True),
        ("Layer 4", "R2 Binary Gate Agreement", l4.get("binary_gate_accuracy"), bs["layer4_multi_round"].get("binary_gate_accuracy") if bs else None, True),
        ("Layer 4", "R2 Historical Review-Outcome Agreement", l4.get("review_outcome_accuracy", l4.get("followup_verdict_accuracy")), bs["layer4_multi_round"].get("review_outcome_accuracy", bs["layer4_multi_round"].get("followup_verdict_accuracy")) if bs else None, True),
    ]

    for layer, name, val, bval, is_pct in rows:
        fmt_val = _pct(val) if is_pct else _num(val)
        if bs:
            delta = _delta_pct(val, bval) if is_pct else (f"{val - bval:+.2f}" if val is not None and bval is not None else "-")
            lines.append(f"| {layer} | {name} | {fmt_val} | {delta} |")
        else:
            lines.append(f"| {layer} | {name} | {fmt_val} |")

    lines += [
        "",
        f"- **Latency**: mean `{l1['latency_mean_s']}s`, P95 `{l1['latency_p95_s']}s`",
        f"- **Severity Drift on Matched Pairs**: Predicted blocking / annotated nonblocking = `{l2['over_blocking_count']}`; predicted nonblocking / annotated blocking = `{l2['under_blocking_count']}`. Pair validity still requires audit.",
        f"- **Conditional R2 Status Errors**: Resolved / expected open = `{l4['false_resolves']}`; open / expected resolved = `{l4['false_keep_opens']}`.",
        f"- **Failed R2 Updates**: `{_cell(l4.get('failed_expected_updates'))}`; legacy unseeded GT count = `{_cell(l4.get('unseeded_gts'))}`.",
        f"- **Quality Predictions**: {l2.get('scored_predictions', l2['total_predictions'])} scored; {l2.get('out_of_scope', 0)} out of scope; {l2.get('unjudged', 0)} protocol-only/unjudged",
        f"- **Match Detail**: EXACT = `{l2['tp_exact']}`, PARTIAL = `{l2['tp_partial']}`; PARTIAL counts as detected, while actionable rate gives it half credit.",
        f"- **Metric Denominators**: truncation honesty uses {l1.get('truncation_cases', 'unknown')} truncated case runs; binary gate agreement uses {_cell(l3.get('binary_gate_cases'))} case runs with a comparable gate; legacy outcome rates use {_cell(l3.get('clean_review_outcome_cases'))} clean-control and {_cell(l3.get('nonblocking_review_outcome_cases'))} expected-passed case runs with recorded review outcomes.",
        f"- **R1 Gate Disagreements**: expected passed / actual blocked = `{_cell(l3.get('binary_gate_disagreements', {}).get('expected_passed_blocked'))}`; expected blocked / actual passed = `{_cell(l3.get('binary_gate_disagreements', {}).get('expected_blocked_passed'))}`. These counts do not establish false-positive findings.",
        "- **MUST-FIX Precision** is a provisional matching statistic: blocking credit requires a match to an annotated MUST-FIX (or an explicitly severity-adjudicated bonus), but an automated EXACT/PARTIAL match does not itself verify the defect or its cause. Matching a SHOULD-FIX at MUST-FIX severity does not justify blocking.",
        f"- **Provisional judgments**: {sum(_review_needed(p) for c in scored.get('cases', []) for p in c.get('layer2', {}).get('pred_assessments', []))} quality predictions need semantic adjudication, including automatically matched TP labels. Legacy FP/NOISE labels for unmatched findings are pending judgments, not confirmed errors. Use `--out-audit` to inspect matched pairs as well as unmatched findings.",
        "- **Gate versus review outcome**: the binary gate describes merge permission; the historical review outcome also reflects completion/protocol state. A missing coverage declaration is unknown, not proof of completion or incompleteness. Legacy files without separate gate evidence show N/A.",
        *[f"- **Metadata limitation**: {warning}" for warning in scored.get("metadata_warnings", [])],
        "",
        *_r2_detail_lines(l4),
        "",
        *_gate_disagreement_lines(scored),
        "",
        "## 4. Breakdown by Primary Domain",
        "",
        "| Primary Domain | Cases | Findings | Provisional Match Precision | Provisional MUST-FIX Precision | Match Recall | MUST-FIX Match Recall | FP/NOISE Labels/PR |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for dom, d in s["by_domain"].items():
        lines.append(
            f"| `{dom}` | {d['cases']} | {d['findings']} | {_pct(d['precision'])} | "
            f"{_pct(d['must_fix_precision'])} | {_pct(d['recall'])} | {_pct(d['must_fix_recall'])} | {_num(d['noise_per_pr'])} |"
        )

    lines += [
        "",
        "## 5. Breakdown by Source Type",
        "",
        "| Source Type | Cases | Findings | Provisional Match Precision | Provisional MUST-FIX Precision | Match Recall | MUST-FIX Match Recall | FP/NOISE Labels/PR |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for src, d in s["by_source_type"].items():
        lines.append(
            f"| `{src}` | {d['cases']} | {d['findings']} | {_pct(d['precision'])} | "
            f"{_pct(d['must_fix_precision'])} | {_pct(d['recall'])} | {_pct(d['must_fix_recall'])} | {_num(d['noise_per_pr'])} |"
        )

    lines += [
        "",
        "## 6. Unmatched Annotated Defects",
        "",
    ]
    missed_any = False
    for c in scored["cases"]:
        for m in c["layer2"]["missed_gts"]:
            missed_any = True
            lines.append(f"- **{c['case_id']}** (`{m['gt_id']}` · `{m['severity']}` · `{m['rule']}` · `{m['path']}`): {m['summary']}")
    if not missed_any:
        lines.append("- None.")

    return "\n".join(lines) + "\n"


def render_unmatched_audit(scored: dict[str, Any]) -> str:
    """Retain the legacy unmatched-only export; pair audits use --out-audit."""
    lines = [
        "# Unmatched AI Findings Audit Sheet",
        "",
        "Unmatched does not mean false positive. Current FP/NOISE labels may be provisional. "
        "This legacy export omits matched pairs; use `--out-audit` to inspect automated TP matches too.",
        "",
        "Review findings and record YAML overrides as `run_fingerprint: <fingerprint>` plus `runs: {run_id: {pred_idx: classification}}`.",
        "For a durable override, use `{classification: BONUS_TP | NOISE | FP, finding_sha256: <hash>, severity: MUST-FIX | SHOULD-FIX | NIT}`.",
        "A bonus needs explicit adjudicated MUST-FIX severity to receive justified-blocking credit. Legacy case-level keys are rejected when a case has repeated runs.",
        "Then re-run `scorer.py --human-overrides <file>` and backfill confirmed defects into `dataset/cases/`. Protocol-only and OUT_OF_SCOPE items do not enter finding-quality scores.",
        "",
        f"Run fingerprint: `{scored.get('run_meta', {}).get('run_fingerprint', 'unavailable (legacy run)')}`",
        "",
    ]
    count = 0
    for c in scored["cases"]:
        unmatched = [p for p in c["layer2"]["pred_assessments"] if p["matched_gt"] is None]
        if not unmatched:
            continue
        lines.append(f"## {c['case_id']} (PR #{c['pr_number']} · run `{c.get('run_id') or c['case_id']}` · `{c['primary_domain']}` · `{c['source_type']}`)")
        lines.append("")
        for p in unmatched:
            count += 1
            loc = f"{p.get('path')}:{p.get('line')}" if p.get("line") else p.get("path")
            lines.append(
                f"- **[idx={p['index']}] `{p.get('severity')}` · `{p.get('rule')}` · `{loc}`** "
                f"(current: `{p['classification']}` — {p['reason']})"
            )
            lines.append(f"  > {p.get('body', '').replace(chr(10), ' ')}")
            lines.append(f"  Finding fingerprint: `{p.get('finding_sha256', 'unavailable')}`")
        lines.append("")

    if count == 0:
        lines.append("No unmatched findings.")
    return "\n".join(lines) + "\n"


def render_review_audit(scored: dict[str, Any]) -> str:
    """Export both matched and unmatched claims that need semantic adjudication."""
    lines = [
        "# Finding and Match-Pair Semantic Audit",
        "",
        "Audit the proposed pair even when its current classification is TP-EXACT or TP-PARTIAL. "
        "Shared paths, lines, rules or words do not prove a shared trigger, failure and fix. "
        "A heuristic match is provisional; an LLM judgment is model-judged, not human-confirmed.",
        "",
        "For each proposed pair, verify the trigger, consequence, root cause, suggested fix and counterevidence. "
        "Rejecting a wrong pair does not by itself make the prediction a false positive: it may describe a different valid defect.",
        "",
        "Use a version-2 override with `format_version: 2`, `run_fingerprint`, and `runs` keyed by the exact run ID. "
        "Under a run, `pairs` contains `{gt_id, pred_index, match: EXACT | PARTIAL | NONE, finding_sha256, reason}`. "
        "Use `NONE` to reject that pair. A separate `predictions` entry keyed by prediction index can adjudicate "
        "`classification: BONUS_TP | FP | NOISE`, `finding_sha256`, `reason`, and a severity when applicable. "
        "Rescore with `--human-overrides` after adjudication.",
        "",
        f"Run fingerprint: `{scored.get('run_meta', {}).get('run_fingerprint', 'unavailable (legacy run)')}`",
        "",
    ]
    count = 0
    for case in scored.get("cases", []):
        layer2 = case.get("layer2", {})
        pending = [p for p in layer2.get("pred_assessments", []) if _review_needed(p)]
        if not pending:
            continue
        run_id = case.get("run_id") or case["case_id"]
        lines += [f"## {case['case_id']} (PR #{case.get('pr_number', 'unknown')} · run `{run_id}`)", ""]
        for prediction in pending:
            count += 1
            index = prediction["index"]
            matched_gt = prediction.get("matched_gt")
            detail = next((detail for detail in layer2.get("matched_details", [])
                           if detail.get("pred_index") == index and detail.get("gt_id") == matched_gt), {})
            # Excluded GT identities are stored on the prediction, not in the
            # scored matched_details list. They still need a semantic audit.
            pair = {**prediction, **detail}
            provenance = prediction.get("match_provenance", pair.get("match_provenance", scored.get("matcher", "unrecorded")))
            confidence = prediction.get("match_confidence", pair.get("match_confidence", "unrecorded"))
            status = prediction.get("adjudication_status", "pending (legacy output; no semantic confirmation recorded)")
            anchor = prediction.get("display_anchor") or prediction
            location = anchor.get("path", "unrecorded")
            if anchor.get("line") is not None:
                location = f"{location}:{anchor['line']}"
            lines += [
                f"### Prediction {index}: {'proposed match to ' + str(matched_gt) if matched_gt else 'unmatched'}",
                "",
                f"- **Current machine label**: `{prediction.get('classification', 'unrecorded')}`; **adjudication**: `{status}`.",
                f"- **Prediction**: `{prediction.get('severity', 'unrecorded')}` · `{prediction.get('rule', 'unrecorded')}` · `{location}`.",
                f"- **Match provenance / confidence**: `{provenance}` / `{confidence}`.",
                f"- **Candidate basis**: `{prediction.get('candidate_basis', pair.get('candidate_basis', 'unrecorded'))}`.",
                f"- **Current reason**: {prediction.get('reason', 'unrecorded')}",
                f"- **Finding fingerprint**: `{prediction.get('finding_sha256', 'unavailable')}`.",
                "",
                "**Prediction evidence**",
                "",
                "> " + prediction.get("body", "").replace("\n", "\n> "),
                "",
            ]
            for field in ("defect_locations", "evidence_locations"):
                if prediction.get(field):
                    lines.append(f"- **{field}**: `{json.dumps(prediction[field], ensure_ascii=False)}`")
            if prediction.get("suggestion"):
                lines += ["", f"**Suggested fix**: {prediction['suggestion']}"]
            if matched_gt:
                lines += [
                    "", "**Proposed annotated counterpart**", "",
                    f"- **GT ID**: `{matched_gt}`.",
                    f"- **Location**: `{pair.get('gt_path', 'unrecorded')}` · line range `{pair.get('gt_line_range', 'unrecorded')}`.",
                    f"- **Rule / severity**: `{pair.get('gt_rule', 'unrecorded')}` / `{pair.get('gt_severity', prediction.get('gt_severity', 'unrecorded'))}`.",
                    f"- **Annotated defect**: {pair.get('gt_summary', 'Not preserved in this legacy scored file; rescore before deciding the pair.')}",
                ]
                if pair.get("gt_expected_fix"):
                    lines.append(f"- **Annotated fix**: {pair['gt_expected_fix']}")
                if pair.get("gt_evidence_ref"):
                    lines.append(f"- **Annotation evidence**: {pair['gt_evidence_ref']}")
            candidates = [candidate for candidate in layer2.get("candidate_matches", [])
                          if candidate.get("pred_index") == index]
            if candidates:
                lines += ["", "**Candidate pairs considered**", "",
                          "| GT | Proposed match | Selected | Basis | Reason |",
                          "|---|---|---|---|---|"]
                for candidate in candidates:
                    values = [candidate.get("gt_id"), candidate.get("match"), candidate.get("selected"),
                              candidate.get("candidate_basis"), candidate.get("reason")]
                    lines.append("| " + " | ".join(_cell(value) for value in values) + " |")
            adjudications = [decision for decision in layer2.get("pair_adjudications", [])
                            if decision.get("pred_index") == index]
            if adjudications:
                lines += ["", "**Recorded pair adjudications**", ""]
                for decision in adjudications:
                    lines.append(f"- `{decision.get('gt_id')}` → `{decision.get('match')}`: {decision.get('reason', 'unrecorded')}")
            lines += ["", "**Audit decision / source evidence**: _pending human review_", ""]
    if not count:
        lines.append("No quality predictions require semantic adjudication in this scored output.")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate benchmark reports and semantic finding/match audits.")
    parser.add_argument("--scored", type=Path, required=True, help="Scored JSON output from scorer.py.")
    parser.add_argument("--baseline", type=Path, default=None, help="Optional baseline scored JSON for A/B diff.")
    parser.add_argument("--out-md", type=Path, required=True, help="Markdown report path.")
    parser.add_argument("--out-unmatched", type=Path, default=None, help="Optional Unmatched Findings audit markdown.")
    parser.add_argument("--out-audit", type=Path, default=None, help="Optional semantic audit of matched and unmatched predictions.")
    args = parser.parse_args(argv)

    scored = json.loads(args.scored.read_text(encoding="utf-8"))
    baseline = json.loads(args.baseline.read_text(encoding="utf-8")) if args.baseline else None

    args.out_md.parent.mkdir(parents=True, exist_ok=True)
    args.out_md.write_text(render_report(scored, baseline=baseline), encoding="utf-8")
    print(f"Wrote report -> {args.out_md}")

    if args.out_unmatched:
        args.out_unmatched.parent.mkdir(parents=True, exist_ok=True)
        args.out_unmatched.write_text(render_unmatched_audit(scored), encoding="utf-8")
        print(f"Wrote unmatched audit -> {args.out_unmatched}")

    if args.out_audit:
        args.out_audit.parent.mkdir(parents=True, exist_ok=True)
        args.out_audit.write_text(render_review_audit(scored), encoding="utf-8")
        print(f"Wrote semantic audit -> {args.out_audit}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
