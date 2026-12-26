"""Keep rule decisions, defect recall, triage workload, and execution reliability separate."""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from statistics import mean


def ratio(n, d):
    return n / d if d else None


def average(values):
    known = [v for v in values if v is not None]
    return mean(known) if known else None


def distribution(values):
    xs = sorted(v for v in values if v is not None)
    return {
        "n": len(xs),
        **{f"p{p}": xs[math.ceil(p / 100 * len(xs)) - 1] if xs else None for p in (50, 90, 95)},
    }


def operational(records):
    results = [r for r in records if r["status"] == "completed"]
    totals = [r.get("usage", {}) for r in results]
    return {
        "runs": len(records),
        "status": Counter(r["status"] for r in records),
        "completion": ratio(len(results), len(records)),
        "seconds": distribution(r.get("seconds") for r in results),
        "prepare_seconds": distribution(r.get("prepare_seconds") for r in results),
        "tokens": distribution(u.get("total") for u in totals if u.get("complete", True)),
        "cost_usd": distribution(u.get("cost_usd") for u in totals),
        "recorded_total_tokens": sum(
            u["total"] for u in totals if u.get("total") is not None and u.get("complete", True)
        ),
        "cost_recorded_usd": sum(u["cost_usd"] for u in totals if u.get("cost_usd") is not None),
    }


def ut_summary(records):
    counts = Counter(r["outcome"] for r in records)
    exception = Counter(r["outcome"] for r in records if r["kind"] == "exception")
    recall = ratio(counts["TP"], counts["TP"] + counts["FN"])
    specific = ratio(counts["TN"], counts["TN"] + counts["FP"])
    return {
        "counts": counts,
        "sensitivity": recall,
        "specificity": specific,
        "exception_fpr": ratio(exception["FP"], exception["FP"] + exception["TN"]),
        "balanced_accuracy": (recall + specific) / 2 if recall is not None and specific is not None else None,
        "decided": ratio(sum(counts[k] for k in ("TP", "TN", "FP", "FN")), len(records)),
    }


def grouped(records, key, summarize):
    groups = defaultdict(list)
    for r in records:
        groups[r[key]].append(r)
    return {label: summarize(items) for label, items in sorted(groups.items())}


def ut_metrics(records):
    rules = grouped(records, "rule", ut_summary)
    clause_records = [r for r in records if r.get("clause")]
    return {
        **ut_summary(records),
        "by_rule": rules,
        "by_domain": grouped(records, "domain", ut_summary),
        "by_clause": grouped(clause_records, "rule_clause", ut_summary),
        "macro_balanced_accuracy": average(row["balanced_accuracy"] for row in rules.values()),
        "rules_scored_both_polarities": sum(row["balanced_accuracy"] is not None for row in rules.values()),
        "rules_selected": len(rules),
    }


def followup_score(case, lane, result, first_rows):
    updates = {row["id"]: row["status"] for row in result.get("updates", [])}
    expected = {u["id"]: u["status"] for u in case["followup"]["updates"]}
    mapping = (
        {gid: gid for gid in expected}
        if lane == "seeded"
        else {row["gold"]: row["id"] for row in first_rows if row["verdict"] == "EXACT"}
    )
    counts = Counter(eligible=len(expected))
    for gid, target in expected.items():
        if gid not in mapping:
            counts["unmapped"] += 1
            continue
        counts["mapped"] += 1
        status = updates.get(mapping[gid])
        if status is None:
            counts["carried"] += 1
            continue
        counts["explicit"] += 1
        if status == target:
            counts["correct"] += 1
        elif target == "open":
            counts["false_close"] += 1
        else:
            counts["false_keep"] += 1
    counts["extra_updates"] = len(set(updates) - set(mapping.values()))
    return counts


def followup_metrics(records):
    counts = Counter()
    for record in records:
        counts.update(record["followup"])
    return {
        "counts": counts,
        "mapping_coverage": ratio(counts["mapped"], counts["eligible"]),
        "explicit_accuracy": ratio(counts["correct"], counts["explicit"]),
        "mapped_accuracy": ratio(counts["correct"], counts["mapped"]),
        "end_to_end": ratio(counts["correct"], counts["eligible"]),
    }


def quality(records):
    rows = [row for r in records for row in r["judgments"]]
    matches = [row for row in rows if row["verdict"] == "EXACT"]
    return {
        "verdicts": Counter(row["verdict"] for row in rows),
        "source": Counter(row["source"] for row in rows),
        "adjudicated": ratio(sum(r["verdict"] != "PENDING" for r in rows), len(rows)),
        **{
            key: {
                "rate": average(r.get(key) for r in matches),
                "n": sum(r.get(key) is not None for r in matches),
            }
            for key in ("evidence_ok", "suggestion_ok", "anchor_ok", "severity_ok", "rule_ok")
        },
    }


def defect_scores(records):
    # Pending and out-of-scope rows do not become false positives. Recall with
    # pending rows is a confirmed lower bound; no partial credit in strict F1.
    counts = Counter(row["verdict"] for r in records for row in r["judgments"])
    total = sum(len(r["expected"]) for r in records)
    musts = sum(g["severity"] == "MUST-FIX" for r in records for g in r["expected"])
    matched_musts = sum(
        row.get("expected_severity") == "MUST-FIX"
        for r in records
        for row in r["judgments"]
        if row["verdict"] == "EXACT"
    )
    known = counts["EXACT"]
    valid = known + counts["NEW_VALID"]
    judged = sum(counts.values()) - counts["PENDING"] - counts["OUT_OF_SCOPE"]
    p = ratio(valid, judged)
    recall = ratio(known, total)
    return {
        "cases": len(records),
        "gold": total,
        "confirmed": known,
        "new_valid": counts["NEW_VALID"],
        "pending": counts["PENDING"],
        "precision": p,
        "recall": recall,
        "f1": (2 * p * recall / (p + recall) if p + recall else 0.0)
        if p is not None and recall is not None
        else None,
        "must_fix_recall": ratio(matched_musts, musts),
        "must_fix_severity_recall": ratio(
            sum(
                row.get("expected_severity") == "MUST-FIX" and row.get("severity_ok") is True
                for r in records
                for row in r["judgments"]
                if row["verdict"] == "EXACT"
            ),
            musts,
        ),
        "must_fix_expected": musts,
        "noise_per_pr": ratio(counts["NOISE"], len(records)),
        "duplicates_per_pr": ratio(counts["DUPLICATE"], len(records)),
    }


def without_commit_format(records):
    """Separate review of the change from title, subject and DCO checks."""
    results = []
    for record in records:
        expected = {g["id"]: g["rule"] for g in record["expected"]}
        judgments = []
        for row in record["judgments"]:
            # Use the judged rule first, even if the reviewer named another rule.
            rule = expected.get(row.get("gold")) or row.get("rule") or row["prediction"].get("rule")
            if rule != "L1#commit-format":
                judgments.append(row)
        results.append(
            {
                "expected": [g for g in record["expected"] if g["rule"] != "L1#commit-format"],
                "judgments": judgments,
            }
        )
    return defect_scores(results)


def e2e_metrics(records):
    first = [r for r in records if r["lane"] == "r1"]
    active = [r for r in first if r["status"] == "completed"]
    per_pr = [defect_scores([r]) for r in active]
    gates = Counter((r["expected_gate"], r["gate"]) for r in active)
    allowed = gates["passed", "passed"] + gates["passed", "blocked"]
    blocked = gates["blocked", "passed"] + gates["blocked", "blocked"]
    gold_clean = [r for r in active if not r["expected"]]
    clean = [
        r for r in gold_clean if not any(j["verdict"] in {"NEW_VALID", "PENDING"} for j in r["judgments"])
    ]
    by_rule = defaultdict(Counter)
    for r in active:
        matched = {row["gold"] for row in r["judgments"] if row["verdict"] == "EXACT"}
        for g in r["expected"]:
            by_rule[g["rule"]]["expected"] += 1
            by_rule[g["rule"]]["matched"] += int(g["id"] in matched)
    result = {
        "micro": defect_scores(active),
        "without_commit_format": without_commit_format(active),
        "macro": {key: average(row[key] for row in per_pr) for key in ("precision", "recall", "f1")},
        "quality": quality(active),
        "by_domain": grouped(active, "domain", defect_scores),
        "by_rule": dict(by_rule),
        "gold_clean_count": len(gold_clean),
        "clean_count": len(clean),
        "clean_pending": sum(any(j["verdict"] == "PENDING" for j in r["judgments"]) for r in gold_clean),
        "clean_new_valid": sum(any(j["verdict"] == "NEW_VALID" for j in r["judgments"]) for r in gold_clean),
        "clean_alarm_rate": ratio(
            sum(any(j["verdict"] in {"NOISE", "FALSE_POSITIVE"} for j in r["judgments"]) for r in clean),
            len(clean),
        ),
        "gold_gate": {
            "counts": dict(Counter(f"{r['gold_gate']}/{r['gate']}" for r in active)),
        },
        "gate": {
            "n": allowed + blocked,
            "unknown": len(active) - allowed - blocked,
            "accuracy": ratio(gates["passed", "passed"] + gates["blocked", "blocked"], allowed + blocked),
            "false_block": ratio(gates["passed", "blocked"], allowed),
            "false_pass": ratio(gates["blocked", "passed"], blocked),
        },
    }
    for lane in ("seeded", "natural"):
        subset = [r for r in records if r["lane"] == lane]
        if subset:
            good = [r for r in subset if r["status"] == "completed"]
            result[lane] = {
                "operations": operational(subset),
                "rechecks": followup_metrics(subset),
                "new_findings": defect_scores(good),
                "quality": quality(good),
            }
    return result
