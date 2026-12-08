"""Recompute the 15 paired R1s from a restored archive and the pinned benchmark checkout."""
import argparse
from collections import Counter
import json
from pathlib import Path
import subprocess
import sys

SCOPE = (
    "Paired R1s present in both the previous 15-PR batch and the current paused batch. "
    "Same annotations and official lexical matcher, each result freshly rescored; no unpaired "
    "or earlier manual labels. This comparison does not isolate code changes from "
    "nondeterminism or batch/runner differences."
)

def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def summarize(scores, scorer):
    """Keep the PR decisions and static findings metrics published in the paired report."""
    layers = scorer.aggregate_scores(scores)
    findings = layers["layer2_findings"]
    return {
        "PR": len(scores),
        "GT": sum(s["layer2"]["gt_total"] for s in scores),
        "gate_correct": sum(s["layer3"]["verdict_correct"] for s in scores),
        "gate": dict(Counter(s["layer3"]["actual_verdict"] for s in scores)),
        "expected_blocked_passed": sum(
            s["layer3"]["expected_verdict"] == "blocked" and s["layer3"]["actual_verdict"] == "passed"
            for s in scores
        ),
        **{k: findings[k] for k in (
            "total_predictions", "scored_predictions", "tp_exact", "tp_partial",
            "provisional_predictions", "overall_exact_precision", "overall_precision",
            "overall_recall", "must_fix_recall", "must_fix_exact_recall", "must_fix_precision",
        )},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("batch", type=Path, help="Restored batch root containing jobs, inputs and runs")
    parser.add_argument("dataset", type=Path, help="Clean ai-review-benchmark checkout at the archived commit")
    parser.add_argument("--verify", type=Path, help="Compare the recomputed metrics and all finding matches with this archived paired JSON")
    parser.add_argument("--output", type=Path, help="Save recomputed paired JSON (otherwise print a short summary)")
    args = parser.parse_args()
    batch = args.batch.resolve()
    dataset = args.dataset.resolve()
    prior = read(Path(__file__).with_name("previous-r1.json"))
    revision = subprocess.check_output(["git", "-C", dataset, "rev-parse", "HEAD"], text=True).strip()
    if revision != prior["dataset_commit"]:
        parser.error(f"Expected benchmark {prior['dataset_commit']}, got {revision}")
    subprocess.run(["git", "-C", dataset, "diff", "--exit-code", "HEAD", "--", "bench", "dataset"], check=True)
    sys.path.insert(0, str(dataset))
    from bench import scorer
    from bench.schema import load_dataset

    cases = {case.pr_number: case for case in load_dataset(dataset / "dataset/cases")}
    index = {row["pr"]: row for row in read(batch / "jobs/results-index.json")["rounds"] if row["round"] == "R1"}
    valid_rules = set(prior["registered_rules"])
    old_scores, new_scores, details = [], [], []
    for baseline in prior["cases"]:
        pr = baseline["pr"]
        case = cases[pr]
        row = index[pr]
        if row["status"] != "published":
            raise ValueError(f"PR {pr}: no published current R1")
        attempt = batch / row["source"]
        status = read(attempt / "status.json")
        if status["review_exit"] or status["redact_exit"]:
            raise ValueError(f"PR {pr}: current execution or redaction failed")
        art = attempt / "artifact"
        state = read(art / "state.json")
        result = read(art / "result.json")
        for record in (baseline, state):
            if (record["base"], record["head"]) != (case.base_sha, case.head_sha):
                raise ValueError(f"PR {pr}: wrong base/head for this pair")
        prev = {
            "parsed": {"findings": baseline["findings"], "coverage_complete": baseline["coverage_complete"]},
            "final_state": {"status": baseline["status"], "coverage_complete": baseline["coverage_complete"]},
        }
        curr = {"parsed": result, "final_state": state}
        old, new = [scorer.score_case(case, {"round1": r}, batch / "inputs/ascend.git", valid_rules,
                                      matcher="heuristic") for r in (prev, curr)]
        old_scores.append(old)
        new_scores.append(new)
        details.append({
            "pr": pr, "old_source": baseline["source"], "expected": case.expected_verdict,
            "old": old["layer3"]["actual_verdict"], "new": new["layer3"]["actual_verdict"],
            "old_matched": old["layer2"]["matched_details"], "new_matched": new["layer2"]["matched_details"],
        })
    computed = {"scope": SCOPE, "old": summarize(old_scores, scorer), "new": summarize(new_scores, scorer),
                "cases": details}
    if args.verify:
        expected = read(args.verify)
        sources = {p["pr"]: p["source"] for p in prior["cases"]}
        for entry in expected["cases"]:
            # Early reports recorded the absolute temporary extraction path of the same artifact.
            path, source = entry["old_source"], sources[entry["pr"]]
            if path == source or path.endswith("/" + source):
                entry["old_source"] = source
        if expected != computed:
            raise SystemExit("Mismatch in paired JSON. Use --output without --verify to inspect the recalculated values.")
        print(f"Verified {len(details)} paired R1s, both aggregates and every matched finding.")
    if args.output:
        args.output.write_text(json.dumps(computed, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if not args.verify and not args.output:
        print(json.dumps({k: computed[k] for k in ("old", "new")}, indent=2))


if __name__ == "__main__":
    main()
