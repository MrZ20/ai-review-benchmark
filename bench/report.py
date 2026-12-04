"""Markdown report generator, A/B comparator, and Bonus-TP audit exporter."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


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
        if s.get("metric_version") == "0.3.0":
            baseline_contract = _matching_contract(baseline)
            if not matching_contract or not baseline_contract:
                raise ValueError("v0.3.0 A/B reports require a recorded matching contract for both runs; rescore legacy output")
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
        ("Layer 2", "**MUST-FIX Precision** (Justified Blocking)", l2["must_fix_precision"], bs["layer2_findings"]["must_fix_precision"] if bs else None, True),
        ("Layer 2", "MUST-FIX Exact Precision", l2.get("must_fix_exact_precision"), bs["layer2_findings"].get("must_fix_exact_precision") if bs else None, True),
        ("Layer 2", "MUST-FIX Defect Precision (Legacy Definition)", l2.get("must_fix_defect_precision"), bs["layer2_findings"].get("must_fix_defect_precision") if bs else None, True),
        ("Layer 2", "Overall Actionable Rate", l2["actionable_rate"], bs["layer2_findings"]["actionable_rate"] if bs else None, True),
        ("Layer 2", "MUST-FIX Recall", l2["must_fix_recall"], bs["layer2_findings"]["must_fix_recall"] if bs else None, True),
        ("Layer 2", "Checklist Rule Recall", l2["checklist_recall"], bs["layer2_findings"]["checklist_recall"] if bs else None, True),
        ("Layer 2", "General Bug Recall", l2["general_bug_recall"], bs["layer2_findings"]["general_bug_recall"] if bs else None, True),
        ("Layer 2", "Severity Exact Alignment", l2["severity_exact_rate"], bs["layer2_findings"]["severity_exact_rate"] if bs else None, True),
        ("Layer 3", "PR Verdict Accuracy", l3["verdict_accuracy"], bs["layer3_pr_decision"]["verdict_accuracy"] if bs else None, True),
        ("Layer 3", "**Clean PR False Block Rate** (Lower is better)", l3["false_block_rate"], bs["layer3_pr_decision"]["false_block_rate"] if bs else None, True),
        ("Layer 3", "All Nonblocking PR False Block Rate", l3.get("nonblocking_false_block_rate"), bs["layer3_pr_decision"].get("nonblocking_false_block_rate") if bs else None, True),
        ("Layer 3", "Buggy PR Catch Rate", l3["buggy_pr_catch_rate"], bs["layer3_pr_decision"]["buggy_pr_catch_rate"] if bs else None, True),
        ("Layer 3", "Noise per PR (Lower is better)", l3["noise_per_pr"], bs["layer3_pr_decision"]["noise_per_pr"] if bs else None, False),
        ("Layer 4", "Multi-Round Fix Verification Accuracy", l4["fix_verification_accuracy"], bs["layer4_multi_round"]["fix_verification_accuracy"] if bs else None, True),
        ("Layer 4", "Multi-Round Verdict Accuracy", l4["followup_verdict_accuracy"], bs["layer4_multi_round"]["followup_verdict_accuracy"] if bs else None, True),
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
        f"- **Severity Drift**: Over-blocking = `{l2['over_blocking_count']}`, Under-blocking = `{l2['under_blocking_count']}`",
        f"- **Multi-Round Errors**: False resolves = `{l4['false_resolves']}`, False keep-opens = `{l4['false_keep_opens']}`",
        f"- **Failed R2 Updates**: `{l4.get('failed_expected_updates', 0)}`; unseeded GTs in natural R2 = `{l4.get('unseeded_gts', 0)}`",
        f"- **Quality Predictions**: {l2.get('scored_predictions', l2['total_predictions'])} scored; {l2.get('out_of_scope', 0)} out of scope; {l2.get('unjudged', 0)} protocol-only/unjudged",
        f"- **Match Detail**: EXACT = `{l2['tp_exact']}`, PARTIAL = `{l2['tp_partial']}`; PARTIAL counts as detected, while actionable rate gives it half credit.",
        f"- **Metric Denominators**: truncation honesty uses {l1.get('truncation_cases', 'unknown')} truncated case runs; clean false-block uses {l3['clean_cases']} clean-control case runs; nonblocking false-block uses {l3.get('nonblocking_cases', 'unknown')} expected-passed case runs.",
        "- **MUST-FIX Precision** requires a true MUST-FIX GT (or an explicitly severity-adjudicated bonus). Detecting a real SHOULD-FIX at MUST-FIX severity does not justify blocking. The legacy defect-validity measure is reported separately.",
        f"- **Provisional judgments**: `{l2.get('provisional_predictions', 0)}` unmatched/path-rule-only judgments remain subject to semantic audit. They are conservatively counted as FP/NOISE; these precision and noise metrics are provisional until that audit is complete.",
        *[f"- **Metadata limitation**: {warning}" for warning in scored.get("metadata_warnings", [])],
        "",
        "## 2. Breakdown by Primary Domain",
        "",
        "| Primary Domain | Cases | Findings | Precision | MUST-FIX Precision | Recall | MUST-FIX Recall | Noise/PR |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for dom, d in s["by_domain"].items():
        lines.append(
            f"| `{dom}` | {d['cases']} | {d['findings']} | {_pct(d['precision'])} | "
            f"{_pct(d['must_fix_precision'])} | {_pct(d['recall'])} | {_pct(d['must_fix_recall'])} | {_num(d['noise_per_pr'])} |"
        )

    lines += [
        "",
        "## 3. Breakdown by Source Type",
        "",
        "| Source Type | Cases | Findings | Precision | MUST-FIX Precision | Recall | MUST-FIX Recall | Noise/PR |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for src, d in s["by_source_type"].items():
        lines.append(
            f"| `{src}` | {d['cases']} | {d['findings']} | {_pct(d['precision'])} | "
            f"{_pct(d['must_fix_precision'])} | {_pct(d['recall'])} | {_pct(d['must_fix_recall'])} | {_num(d['noise_per_pr'])} |"
        )

    lines += [
        "",
        "## 4. Missed Ground-Truth Defects",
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
    """Export all unmatched AI findings for human Bonus-TP vs FP triage."""
    lines = [
        "# Unmatched AI Findings Audit Sheet (Bonus-TP vs FP Triage)",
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate Markdown benchmark report and Bonus-TP audit sheet.")
    parser.add_argument("--scored", type=Path, required=True, help="Scored JSON output from scorer.py.")
    parser.add_argument("--baseline", type=Path, default=None, help="Optional baseline scored JSON for A/B diff.")
    parser.add_argument("--out-md", type=Path, required=True, help="Markdown report path.")
    parser.add_argument("--out-unmatched", type=Path, default=None, help="Optional Unmatched Findings audit markdown.")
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

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
