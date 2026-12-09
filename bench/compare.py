"""Compare only proven common case repeats, without weakening full A/B reports.

Run IDs contain experiment fingerprints, so they are audited for uniqueness but
never used to guess correspondence. Pairing uses recorded (case_id, run_idx).
Legacy scores can be inventoried with --allow-unverified; quality and latency
deltas stay suppressed until both inputs are rescored with comparable provenance.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import statistics
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

PairKey = tuple[str, int | None]


def _index(payload: dict[str, Any], label: str) -> dict[PairKey, dict[str, Any]]:
    if not isinstance(payload, dict):
        raise ValueError(f"{label}: expected a scored JSON object")
    cases = payload.get("cases")
    if not isinstance(cases, list):
        raise ValueError(f"{label}: expected a scored JSON object with a cases array")
    indexed: dict[PairKey, dict[str, Any]] = {}
    run_ids: set[str] = set()
    for case in cases:
        if not isinstance(case, dict) or not isinstance(case.get("case_id"), str) or not case["case_id"]:
            raise ValueError(f"{label}: each case needs a nonempty case_id")
        provenance = case.get("comparison_provenance") or {}
        if not isinstance(provenance, dict):
            raise ValueError(f"{label}/{case['case_id']}: malformed comparison_provenance")
        repeat = provenance.get("run_idx")
        if repeat is not None and (type(repeat) is not int or repeat < 1):
            raise ValueError(f"{label}/{case['case_id']}: invalid run_idx {repeat!r}")
        key = (case["case_id"], repeat)
        if key in indexed:
            raise ValueError(f"{label}: duplicate or ambiguous case/repeat {key!r}")
        run_id = case.get("run_id")
        if run_id is not None:
            if not isinstance(run_id, str) or not run_id:
                raise ValueError(f"{label}: invalid run_id")
            if run_id in run_ids:
                raise ValueError(f"{label}: duplicate run_id {run_id!r}")
            run_ids.add(run_id)
        indexed[key] = case
    definitions: dict[str, str] = {}
    for (case_id, _), case in indexed.items():
        definition = (case.get("comparison_provenance") or {}).get("case_sha256")
        if definition:
            if case_id in definitions and definitions[case_id] != definition:
                raise ValueError(f"{label}/{case_id}: inconsistent case/GT definition across repeats")
            definitions[case_id] = definition
    return indexed


def _keys(keys: set[PairKey]) -> list[dict[str, Any]]:
    return [{"case_id": case, "run_idx": repeat}
            for case, repeat in sorted(keys, key=lambda k: (k[0], k[1] or 0))]


def _partition(left: set[PairKey], right: set[PairKey]) -> dict[str, Any]:
    return {"common": _keys(left & right), "added": _keys(right - left), "removed": _keys(left - right)}


def _digest(value: Any, lengths: tuple[int, ...] = (64,)) -> bool:
    return isinstance(value, str) and len(value) in lengths and re.fullmatch(r"[0-9a-f]+", value) is not None


def _contract(payload: dict[str, Any], field: str, issues: list[str], label: str) -> Any:
    direct = payload.get(field)
    summary = payload.get("summary", {})
    if not isinstance(summary, dict):
        raise ValueError(f"{label}: malformed score summary")
    summarized = summary.get(field)
    if direct is not None and summarized is not None and direct != summarized:
        issues.append(f"{label}: inconsistent top-level and summary {field}")
    return direct if direct is not None else summarized


def _proof_issues(case: dict[str, Any], label: str) -> list[str]:
    proof = case.get("comparison_provenance") or {}
    issues = []
    if proof.get("version") != "case-comparison-v1":
        return [f"{label}: missing supported comparison_provenance; rescore the original run"]
    if type(proof.get("run_idx")) is not int or proof["run_idx"] < 1:
        issues.append(f"{label}: missing recorded repeat identity (run_idx)")
    if not _digest(proof.get("case_sha256")):
        issues.append(f"{label}: missing case/GT definition fingerprint")
    policy, limit = proof.get("diff_policy"), proof.get("max_diff_chars")
    if policy == "bounded":
        if type(limit) is not int or limit < 1:
            issues.append(f"{label}: missing recorded diff truncation policy")
    elif policy == "archived_raw":
        if "max_diff_chars" not in proof or limit is not None:
            issues.append(f"{label}: archived_raw requires explicit max_diff_chars=null")
    else:
        issues.append(f"{label}: missing or unsupported diff_policy")
    snapshots = proof.get("snapshots")
    needed = 2 if case.get("layer4") is not None else 1
    if not isinstance(snapshots, list) or len(snapshots) < needed:
        issues.append(f"{label}: missing actual snapshot/diff provenance")
    else:
        for snapshot in snapshots:
            if not isinstance(snapshot, dict) or any(
                not _digest(snapshot.get(key), (40, 64) if key.endswith("_sha") else (64,))
                for key in ("base_sha", "head_sha", "full_diff_sha256", "diff_sha256")
            ):
                issues.append(f"{label}: incomplete actual snapshot/diff provenance")
                break
    return issues


def _number(value: Any) -> bool:
    return type(value) in (float, int) and math.isfinite(value) and value >= 0


def _quantile(values: list[float], q: float) -> float | None:
    if not values:
        return None
    values = sorted(values)
    pos = (len(values) - 1) * q
    lo = int(pos)
    hi = min(lo + 1, len(values) - 1)
    return values[lo] + (values[hi] - values[lo]) * (pos - lo)


def _distribution(values: list[float], *, seconds: bool = False) -> dict[str, Any]:
    result = {"n": len(values), "p50": _quantile(values, 0.5), "p90": _quantile(values, 0.9)}
    if seconds:
        result["sum_case_run_seconds"] = sum(values) if values else None
    return result


def _latency(left: list[dict[str, Any]], right: list[dict[str, Any]], round_name: str) -> dict[str, Any]:
    field = "layer1" if round_name == "R1" else "layer4"
    pairs = [(a[field].get("latency_seconds"), b[field].get("latency_seconds")) for a, b in zip(left, right)]
    measured = [(a, b) for a, b in pairs if _number(a) and _number(b)]
    ratios = [b / a for a, b in measured if a > 0]
    return {
        "total_common_pairs": len(pairs),
        "paired_measurements": len(measured),
        "missing_or_invalid_pairs": len(pairs) - len(measured),
        "baseline": _distribution([a for a, _ in measured], seconds=True),
        "current": _distribution([b for _, b in measured], seconds=True),
        "current_over_baseline_ratio": _distribution(ratios),
        "ratio_undefined_zero_baselines": sum(a == 0 for a, _ in measured),
        "current_minus_baseline_seconds": _distribution([b - a for a, b in measured]),
        "note": "Sums are case-run durations, not elapsed batch wall time; ratios use paired measurements only.",
    }


def _recall(cases: list[dict[str, Any]]) -> dict[str, Any]:
    quality = [c for c in cases if c.get("scoring_scope") == "full"]
    result = {}
    for name, numerator, denominator in (
        ("overall", "gt_matched", "gt_total"),
        ("exact", "gt_exact", "gt_total"),
        ("must_fix", "gt_must_fix_matched", "gt_must_fix_total"),
    ):
        per_pr: dict[str, list[float]] = defaultdict(list)
        matched = total = eligible_runs = 0
        for case in quality:
            hits, count = case["layer2"].get(numerator), case["layer2"].get(denominator)
            if type(hits) is not int or type(count) is not int or not 0 <= hits <= count:
                raise ValueError(f"{case['case_id']}: invalid {numerator}/{denominator} counts")
            matched += hits
            total += count
            if count:
                eligible_runs += 1
                per_pr[case["case_id"]].append(hits / count)
        result[name] = {
            "matched": matched, "total": total,
            "micro": matched / total if total else None,
            "macro": statistics.mean(statistics.mean(v) for v in per_pr.values()) if per_pr else None,
            "macro_eligible_cases": len(per_pr), "eligible_case_runs": eligible_runs,
        }
    return result


def _gates(cases: list[dict[str, Any]], field: str) -> dict[str, Any]:
    rows = [c[field] for c in cases]
    eligible = [r for r in rows if r.get("expected_gate") in {"passed", "blocked"}]
    unknown = sum(r.get("binary_gate") not in {"passed", "blocked"} for r in eligible)
    correct = sum(r.get("binary_gate") == r["expected_gate"] for r in eligible)
    for row in eligible:
        actual = row.get("binary_gate")
        expected_correct = actual == row["expected_gate"] if actual in {"passed", "blocked"} else None
        if row.get("gate_correct") != expected_correct:
            raise ValueError("Inconsistent binary_gate, expected_gate and gate_correct in scored input")
    return {
        "case_runs": len(rows), "eligible_case_runs": len(eligible),
        "excluded_expected_gate": len(rows) - len(eligible),
        "unknown_gate": unknown, "correct": correct,
        "accuracy": correct / len(eligible) if eligible and not unknown else None,
        "source_counts": dict(Counter(r.get("gate_source") or "unavailable" for r in rows)),
    }


def _delta(current: Any, baseline: Any) -> float | None:
    return current - baseline if current is not None and baseline is not None else None


def compare_scores(
    baseline: dict[str, Any], current: dict[str, Any], *, allow_unverified: bool = False,
) -> dict[str, Any]:
    """Compare proven common repeats; added/removed runs never enter deltas."""
    left, right = _index(baseline, "baseline"), _index(current, "current")
    common = set(left) & set(right)
    case_ids_left, case_ids_right = {k[0] for k in left}, {k[0] for k in right}
    r2_left = {k for k, c in left.items() if c.get("layer4") is not None}
    r2_right = {k for k, c in right.items() if c.get("layer4") is not None}
    inventory = {
        "case_ids": {"common": sorted(case_ids_left & case_ids_right),
                     "added": sorted(case_ids_right - case_ids_left), "removed": sorted(case_ids_left - case_ids_right)},
        "case_runs": _partition(set(left), set(right)),
        "rounds": {"R1": _partition(set(left), set(right)), "R2": _partition(r2_left, r2_right)},
    }
    issues: list[str] = []
    metric_left = _contract(baseline, "metric_version", issues, "baseline")
    metric_right = _contract(current, "metric_version", issues, "current")
    if not metric_left or metric_left != metric_right:
        issues.append("Missing or different metric versions; rescore both inputs with one scorer")
    contracts = [_contract(p, "matching_contract", issues, label)
                 for p, label in ((baseline, "baseline"), (current, "current"))]
    for contract, label in zip(contracts, ("baseline", "current")):
        if (not isinstance(contract, dict) or not contract.get("version")
                or contract.get("matcher") not in {"heuristic", "llm-judge"}
                or not _digest(contract.get("scorer_sha256"))):
            issues.append(f"{label}: missing recorded matching contract")
        elif contract.get("matcher") != {"baseline": baseline, "current": current}[label].get("matcher"):
            issues.append(f"{label}: matching method disagrees with recorded matching contract")
        elif contract["matcher"] == "llm-judge":
            judge = contract.get("judge") or {}
            if (not isinstance(judge, dict) or not judge.get("model")
                    or any(not _digest(judge.get(k)) for k in ("endpoint_sha256", "prompt_sha256"))):
                issues.append(f"{label}: missing judge model, endpoint or prompt identity")
    if contracts[0] != contracts[1]:
        issues.append("Different matching contracts (scorer/judge/matching policy)")
    if not common:
        issues.append("No common case/repeat pairs")
    for key in sorted(set(left) | set(right), key=lambda k: (k[0], k[1] or 0)):
        if key[0] in case_ids_left & case_ids_right and key[1] is None:
            issues.append(f"{key[0]}: missing repeat identity; a single legacy run is not assumed to be repeat 1")
    for key in sorted(common, key=lambda k: (k[0], k[1] or 0)):
        a, b = left[key], right[key]
        for case, label, contract in ((a, "baseline", contracts[0]), (b, "current", contracts[1])):
            issues.extend(_proof_issues(case, f"{label}/{key[0]}/repeat{key[1]}"))
            if contract is not None and case.get("matching_contract") != contract:
                issues.append(f"{label}/{key[0]}: case matching contract missing or inconsistent")
            for layer in ("layer1", "layer2", "layer3"):
                if not isinstance(case.get(layer), dict):
                    issues.append(f"{label}/{key[0]}: missing or malformed {layer}")
            if case.get("layer4") is not None and not isinstance(case["layer4"], dict):
                issues.append(f"{label}/{key[0]}: malformed layer4")
        pa, pb = a.get("comparison_provenance") or {}, b.get("comparison_provenance") or {}
        for field in ("case_sha256", "diff_policy", "max_diff_chars"):
            if pa.get(field) != pb.get(field):
                issues.append(f"{key[0]}/repeat{key[1]}: different {field}")
        # A newly executed R2 changes coverage, not the common R1 inputs.
        # Validate each side's executed rounds above, then compare only the
        # snapshots belonging to rounds that actually have a paired result.
        snapshots_a, snapshots_b = pa.get("snapshots"), pb.get("snapshots")
        paired_rounds = (0, 1) if key in r2_left & r2_right else (0,)
        for round_index in paired_rounds:
            if (isinstance(snapshots_a, list) and isinstance(snapshots_b, list)
                    and len(snapshots_a) > round_index and len(snapshots_b) > round_index
                    and snapshots_a[round_index] != snapshots_b[round_index]):
                issues.append(f"{key[0]}/repeat{key[1]}: different snapshots for R{round_index + 1}")
        if a.get("scoring_scope") not in {"full", "protocol_only"} or a.get("scoring_scope") != b.get("scoring_scope"):
            issues.append(f"{key[0]}: missing or different scoring scope")
        for field in ("layer3", "layer4"):
            if isinstance(a.get(field), dict) and isinstance(b.get(field), dict):
                if a[field].get("expected_gate") != b[field].get("expected_gate"):
                    issues.append(f"{key[0]}: different {field} expected gates")
        if isinstance(a.get("layer2"), dict) and isinstance(b.get("layer2"), dict):
            for field in ("gt_total", "gt_must_fix_total"):
                if a["layer2"].get(field) != b["layer2"].get(field):
                    issues.append(f"{key[0]}: different {field} denominators despite shared case provenance")
        if key in r2_left & r2_right and all(isinstance(c.get("layer4"), dict) for c in (a, b)):
            modes = [c["layer4"].get("seeded_followup") for c in (a, b)]
            if any(type(mode) is not bool for mode in modes) or modes[0] != modes[1]:
                issues.append(f"{key[0]}: missing or different R2 seeded/natural mode")
    issues = list(dict.fromkeys(issues))
    result: dict[str, Any] = {
        "comparison_version": "paired-comparison-v1", "status": "unverified" if issues else "verified",
        "inventory": inventory, "comparability_issues": issues,
        "quality": None, "latency": None,
        "execution_context": {label: {k: payload.get("run_meta", {}).get(k) for k in ("engine", "model", "mode_flags")}
                              for label, payload in (("baseline", baseline), ("current", current))},
        "batch_wall_seconds": {label: payload.get("run_meta", {}).get("batch_wall_seconds")
                               for label, payload in (("baseline", baseline), ("current", current))},
        "notes": ["Only common case/repeat pairs contribute to deltas; added/removed runs are inventory only.",
                  "Recall macro-averages repeat means within each PR, then PRs; zero-GT and protocol-only cases are excluded.",
                  "Different models, prompts, KBs or concurrency are experiment variables, not proof of causation.",
                  "Batch wall time is shown only if explicitly recorded; never inferred by adding per-run latencies.",
                  "archived_raw pins the scoring patch, not every tool output or context the review model consumed."],
    }
    if issues:
        if not allow_unverified:
            details = "\n- ".join(issues[:12])
            if len(issues) > 12:
                details += f"\n... {len(issues) - 12} further issues (see inventory-only output)."
            raise ValueError("Cannot verify paired comparison:\n- " + details +
                             "\nUse --allow-unverified for inventory only; it does not enable quality deltas.")
        return result
    ordered = sorted(common)
    common_left, common_right = [left[k] for k in ordered], [right[k] for k in ordered]
    recall_a, recall_b = _recall(common_left), _recall(common_right)
    result["quality"] = {
        "recall_r1": {"baseline": recall_a, "current": recall_b,
                      "delta": {name: {metric: _delta(recall_b[name][metric], recall_a[name][metric])
                                       for metric in ("micro", "macro")} for name in recall_a}},
        "gates": {},
    }
    result["latency"] = {}
    for round_name, keys, field in (("R1", common, "layer3"), ("R2", r2_left & r2_right, "layer4")):
        aa, bb = [left[k] for k in sorted(keys)], [right[k] for k in sorted(keys)]
        ga, gb = _gates(aa, field), _gates(bb, field)
        result["quality"]["gates"][round_name] = {"baseline": ga, "current": gb,
                                                   "accuracy_delta": _delta(gb["accuracy"], ga["accuracy"])}
        result["latency"][round_name] = _latency(aa, bb, round_name)
    return result


def render_comparison(result: dict[str, Any]) -> str:
    """Render the scoped comparison, including why legacy inputs cannot compare."""
    def fmt(value: Any) -> str:
        return "N/A" if value is None else f"{value:.4f}"

    lines = ["# Common-sample paired comparison", "", f"Status: **{result['status']}**", "",
             "| Inventory | Common | Added | Removed |", "|---|---:|---:|---:|"]
    for label, inventory in [("Unique PRs", result["inventory"]["case_ids"]),
                             *[(round_name + " case repeats", inv) for round_name, inv in result["inventory"]["rounds"].items()]]:
        lines.append(f"| {label} | {len(inventory['common'])} | {len(inventory['added'])} | {len(inventory['removed'])} |")
    for name in ("added", "removed"):
        ids = result["inventory"]["case_ids"][name]
        lines += ["", f"{name.title()} PRs: " + (", ".join(ids) if ids else "none")]
    if result["comparability_issues"]:
        lines += ["", "Quality and latency deltas are suppressed:", ""]
        lines += [f"- {issue}" for issue in result["comparability_issues"]]
    else:
        lines += ["", "## Common-pair recall", "", "Values are fractions; delta is current minus baseline.", "",
                  "| Recall | Average | Baseline | Current | Delta |", "|---|---|---:|---:|---:|"]
        recall = result["quality"]["recall_r1"]
        for name in recall["baseline"]:
            for metric in ("micro", "macro"):
                lines.append(f"| {name} | {metric} | {fmt(recall['baseline'][name][metric])} | {fmt(recall['current'][name][metric])} | {fmt(recall['delta'][name][metric])} |")
        lines += ["", "## Binary gates by round", "", "Unknown gate outcomes suppress accuracy; cases without binary expectations are excluded.", "",
                  "| Round | Baseline correct / eligible | Current correct / eligible | Accuracy delta |", "|---|---:|---:|---:|"]
        for rd, gates in result["quality"]["gates"].items():
            a, b = gates["baseline"], gates["current"]
            lines.append(f"| {rd} | {a['correct']} / {a['eligible_case_runs']} (unknown {a['unknown_gate']}) | {b['correct']} / {b['eligible_case_runs']} (unknown {b['unknown_gate']}) | {fmt(gates['accuracy_delta'])} |")
        lines += ["", "## Paired latency", "", "P50/P90 use linear interpolation. Ratios are computed per pair before taking quantiles.", "",
                  "| Round | Measured pairs | Baseline P50 / P90 seconds | Current P50 / P90 seconds | Ratio P50 / P90 |", "|---|---:|---:|---:|---:|"]
        for rd, latency in result["latency"].items():
            a, b, ratio = latency["baseline"], latency["current"], latency["current_over_baseline_ratio"]
            lines.append(f"| {rd} | {latency['paired_measurements']} / {latency['total_common_pairs']} | {fmt(a['p50'])} / {fmt(a['p90'])} | {fmt(b['p50'])} / {fmt(b['p90'])} | {fmt(ratio['p50'])} / {fmt(ratio['p90'])} |")
    lines += ["", "## Interpretation", ""] + [f"- {note}" for note in result["notes"]]
    lines += ["", "Execution context and explicitly recorded batch wall time:", "", "```json",
              json.dumps({k: result[k] for k in ("execution_context", "batch_wall_seconds")}, indent=2), "```", ""]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", required=True, type=Path)
    parser.add_argument("--current", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--out-md", type=Path)
    parser.add_argument("--allow-unverified", action="store_true", help="Write inventory and reasons only if provenance cannot be verified.")
    args = parser.parse_args(argv)
    try:
        baseline = json.loads(args.baseline.read_text(encoding="utf-8"))
        current = json.loads(args.current.read_text(encoding="utf-8"))
        result = compare_scores(baseline, current, allow_unverified=args.allow_unverified)
    except (OSError, ValueError, TypeError) as exc:
        parser.error(str(exc))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if args.out_md:
        args.out_md.parent.mkdir(parents=True, exist_ok=True)
        args.out_md.write_text(render_comparison(result), encoding="utf-8")
    print(f"Paired comparison ({result['status']}) -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
