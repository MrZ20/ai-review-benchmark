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


def render_report(scored: dict[str, Any], baseline: dict[str, Any] | None = None) -> str:
    s = scored["summary"]
    bs = baseline["summary"] if baseline else None
    meta = scored.get("run_meta", {})

    l1 = s["layer1_protocol"]
    l2 = s["layer2_findings"]
    l3 = s["layer3_pr_decision"]
    l4 = s["layer4_multi_round"]

    lines = [
        "# vLLM Ascend AI Review Benchmark Report",
        "",
        f"- **Model / Engine**: `{meta.get('model', 'unknown')}` (`{meta.get('engine', 'unknown')}`)",
        f"- **Matcher**: `{scored.get('matcher', 'unknown')}`",
        f"- **Cases Evaluated**: {s['total_cases']}",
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
        ("Layer 2", "**MUST-FIX Precision** (North Star)", l2["must_fix_precision"], bs["layer2_findings"]["must_fix_precision"] if bs else None, True),
        ("Layer 2", "Overall Actionable Rate", l2["actionable_rate"], bs["layer2_findings"]["actionable_rate"] if bs else None, True),
        ("Layer 2", "MUST-FIX Recall", l2["must_fix_recall"], bs["layer2_findings"]["must_fix_recall"] if bs else None, True),
        ("Layer 2", "Checklist Rule Recall", l2["checklist_recall"], bs["layer2_findings"]["checklist_recall"] if bs else None, True),
        ("Layer 2", "General Bug Recall", l2["general_bug_recall"], bs["layer2_findings"]["general_bug_recall"] if bs else None, True),
        ("Layer 2", "Severity Exact Alignment", l2["severity_exact_rate"], bs["layer2_findings"]["severity_exact_rate"] if bs else None, True),
        ("Layer 3", "PR Verdict Accuracy", l3["verdict_accuracy"], bs["layer3_pr_decision"]["verdict_accuracy"] if bs else None, True),
        ("Layer 3", "**Clean PR False Block Rate** (Lower is better)", l3["false_block_rate"], bs["layer3_pr_decision"]["false_block_rate"] if bs else None, True),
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
        "Review each finding below and record overrides in a YAML file (`case_id: {pred_idx: BONUS_TP | NOISE | FP}`),",
        "then re-run `scorer.py --human-overrides <file>` to update Precision and backfill confirmed Bonus TPs into `dataset/cases/`.",
        "",
    ]
    count = 0
    for c in scored["cases"]:
        unmatched = [p for p in c["layer2"]["pred_assessments"] if p["matched_gt"] is None]
        if not unmatched:
            continue
        lines.append(f"## {c['case_id']} (PR #{c['pr_number']} · `{c['primary_domain']}` · `{c['source_type']}`)")
        lines.append("")
        for p in unmatched:
            count += 1
            loc = f"{p.get('path')}:{p.get('line')}" if p.get("line") else p.get("path")
            lines.append(
                f"- **[idx={p['index']}] `{p.get('severity')}` · `{p.get('rule')}` · `{loc}`** "
                f"(current: `{p['classification']}` — {p['reason']})"
            )
            lines.append(f"  > {p.get('body', '').replace(chr(10), ' ')}")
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
