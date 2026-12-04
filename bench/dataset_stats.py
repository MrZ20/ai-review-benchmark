"""Derive manifest counts from case YAMLs; never maintain release totals by hand."""
from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path

import yaml

from .runner import dataset_sha256
from .schema import load_dataset


def summarize(cases_dir: Path) -> dict:
    cases = load_dataset(cases_dir)
    all_gts = [gt for case in cases for gt in case.ground_truth_findings]
    scored_gts = [gt for case in cases if case.scoring_scope == "full"
                  for gt in case.ground_truth_findings if gt.statically_decidable]
    followups = [case for case in cases if case.followup_round is not None]

    def counts(values):
        return dict(sorted(Counter(values).items()))

    return {
        "total_cases": len(cases),
        "total_ground_truth_findings": len(all_gts),
        "static_scoring_ground_truth_findings": len(scored_gts),
        "historical_nonstatic_findings": sum(not gt.statically_decidable for gt in all_gts),
        "checklist_rule_findings": sum(gt.rule != "general" for gt in all_gts),
        "general_correctness_findings": sum(gt.rule == "general" for gt in all_gts),
        "static_checklist_rule_findings": sum(gt.rule != "general" for gt in scored_gts),
        "static_general_correctness_findings": sum(gt.rule == "general" for gt in scored_gts),
        "followup_round_cases": len(followups),
        "static_followup_updates": sum(
            gt.statically_decidable for case in followups if case.scoring_scope == "full"
            for gt in case.ground_truth_findings
        ),
        "known_false_positive_traps": sum(len(case.known_false_positives) for case in cases),
        "counts_by_source_type": counts(case.source_type for case in cases),
        "counts_by_primary_domain": counts(case.primary_domain for case in cases),
        "counts_by_scoring_scope": counts(case.scoring_scope for case in cases),
        "counts_by_expected_verdict": counts(case.expected_verdict for case in cases),
        "followup_counts_by_expected_verdict": counts(case.followup_round.expected_verdict for case in followups),
        "counts_by_severity": counts(gt.severity for gt in all_gts),
        "static_counts_by_severity": counts(gt.severity for gt in scored_gts),
        "counts_by_category": counts(gt.category for gt in all_gts),
        "case_ids": [case.case_id for case in cases],
        "cases_sha256": dataset_sha256(cases_dir),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases-dir", type=Path, default=Path("dataset/cases"))
    parser.add_argument("--manifest", type=Path, default=Path("dataset/manifest.yaml"))
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--write", action="store_true", help="Update derived fields, preserving release metadata.")
    mode.add_argument("--check", action="store_true", help="Fail if the manifest disagrees with actual cases.")
    args = parser.parse_args(argv)
    stats = summarize(args.cases_dir)
    if not args.write and not args.check:
        print(yaml.safe_dump(stats, sort_keys=False, allow_unicode=True), end="")
        return 0
    manifest = yaml.safe_load(args.manifest.read_text(encoding="utf-8"))
    if args.write:
        manifest.update(stats)
        args.manifest.write_text(yaml.safe_dump(manifest, sort_keys=False, allow_unicode=True, width=100), encoding="utf-8")
        print(f"Updated {args.manifest}: {len(stats['case_ids'])} cases, {stats['total_ground_truth_findings']} stored GTs.")
        return 0
    mismatches = [key for key, value in stats.items() if manifest.get(key) != value]
    if mismatches:
        print("Manifest differs from case YAMLs: " + ", ".join(mismatches))
        return 1
    print(f"Manifest agrees with {len(stats['case_ids'])} cases and exact case-file hashes.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
