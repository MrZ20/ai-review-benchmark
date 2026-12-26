"""Evaluate native runs or neutral JSON from an external reviewer."""

from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory

from .adjudication import (
    adjudicate,
    audit_template,
    classify_ut,
    command_judge,
    judge_input,
    oracle,
    validate_result,
)
from .bundle import Sources, prepare
from .corpus import Dataset, digest, dump, load
from .metrics import e2e_metrics, followup_score, operational, quality, ut_metrics
from .replay import input_fingerprint, natural_history


def find_inputs(db: Dataset, root: Path, suite: str | None, *, regrade=False):
    if (root / "run.json").is_file():
        manifest = load(root / "run.json")
        if suite and suite != manifest["suite"]:
            raise ValueError("Suite does not match run.json")
        if manifest["dataset"] != db.root.name:
            raise ValueError("Dataset does not match run.json")
        current = db.fingerprint(manifest["suite"])
        if current != manifest["corpus"]:
            if not regrade:
                raise ValueError("Dataset or rules changed. Evaluate against the frozen run version.")
            selection = manifest["selection"]
            cases = db.cases(manifest["suite"])
            inputs = input_fingerprint(db, manifest["suite"], [cases[uid] for uid in selection], selection)
            if inputs != manifest["inputs"]:
                raise ValueError("Review inputs changed. Run the selected reviews again.")
            manifest["regraded_from"] = {"version": manifest["version"], "corpus": manifest["corpus"]}
            manifest.update(version=db.config["version"], corpus=current)
        return manifest

    if regrade:
        raise ValueError("Regrading requires the original run.json")
    if not suite:
        raise ValueError("Specify --suite ut or --suite e2e when importing external results")
    selected = {}
    # External runners may have a status but no result for a failed task.
    folders = {
        path.parent
        for name in ("result.json", "status.json")
        for pattern in (f"*/{name}", f"*/*/{name}")
        for path in root.glob(pattern)
    }
    for folder in sorted(folders):
        if folder.parent == root:
            selected[folder.name] = ["r1"]
        elif folder.name in {"r1", "seeded", "natural"}:
            selected.setdefault(folder.parent.name, []).append(folder.name)
    if not selected:
        raise ValueError("No result.json or status.json files found under the supplied directory")
    return {
        "suite": suite,
        "dataset": db.root.name,
        "version": db.config["version"],
        "adapter": "import",
        "selection": selected,
        "corpus": db.fingerprint(suite),
        "policy": db.lock,
    }


def enrich(rows, expected):
    by_id = {g["id"]: g for g in expected}
    for row in rows:
        if row["verdict"] != "EXACT":
            continue
        issue = by_id[row["gold"]]
        pred = row["prediction"]
        row["expected_severity"] = issue["severity"]
        row["severity_ok"] = pred["severity"] == issue["severity"]
        if pred.get("rule"):
            row["rule_ok"] = pred["rule"] == issue["rule"]


def markdown(report):
    m = report["metrics"]
    run = report["run"]
    ops = report["operations"]

    def show(v):
        return "—" if v is None else f"{100 * v:.2f}%"

    lines = [
        f"# {run['dataset']} · {run['suite'].upper()} · {run['adapter']}",
        "",
        f"Dataset {run['version']} · policy `{run['policy']['source_sha'][:12]}`",
        "",
        f"{ops['runs']} runs · {show(ops['completion'])} completed",
        "",
        "Review seconds (nearest-rank percentiles)",
        "",
        "| Recorded | P50 | P90 | P95 |",
        "|---:|---:|---:|---:|",
        "| "
        + " | ".join(
            str(round(ops["seconds"][k], 3)) if ops["seconds"][k] is not None else "—"
            for k in ("n", "p50", "p90", "p95")
        )
        + " |",
        "",
    ]
    if report["provisional"]:
        lines += [
            "**Provisional.** Some reviews failed, require adjudication or need a fixture correction. "
            "Pending findings have no credit and are excluded from precision.",
            "",
        ]
    if run["suite"] == "ut":
        lines += [
            f"Macro balanced accuracy {show(m['macro_balanced_accuracy'])} over "
            f"{m['rules_scored_both_polarities']} of {m['rules_selected']} selected rules.",
            "",
            "| Rule | TP | FN | TN | FP | Sensitivity | Specificity | Exception FPR | Decided |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
        for rule, s in m["by_rule"].items():
            vals = [str(s["counts"].get(k, 0)) for k in ("TP", "FN", "TN", "FP")]
            vals += [show(s[k]) for k in ("sensitivity", "specificity", "exception_fpr", "decided")]
            lines.append("| `" + rule + "` | " + " | ".join(vals) + " |")
    else:
        lines += [
            "| Initial reviews | PRs | Expected | Matched | New valid | Pending | Precision | Recall | F1 | MUST-FIX found | MUST-FIX labeled |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
        for key, s in [
            ("All", m["micro"]),
            ("Excluding commit format", m["without_commit_format"]),
            *m["by_domain"].items(),
        ]:
            vals = [str(s[k]) for k in ("cases", "gold", "confirmed", "new_valid", "pending")]
            vals += [
                show(s[k])
                for k in ("precision", "recall", "f1", "must_fix_recall", "must_fix_severity_recall")
            ]
            lines.append(f"| {key} | " + " | ".join(vals) + " |")
        lines += [
            "",
            f"Clean PR false alarms {show(m['clean_alarm_rate'])} · false blocks "
            f"{show(m['gate']['false_block'])} · false passes {show(m['gate']['false_pass'])} "
            f"· unknown gates {m['gate']['unknown']}.",
            "",
            "| Follow-up | Eligible | Mapped | Explicit | Correct | Carried | End-to-end |",
            "|---|---:|---:|---:|---:|---:|---:|",
        ]
        for lane in ("seeded", "natural"):
            if lane not in m:
                continue
            s = m[lane]["rechecks"]
            vals = [
                str(s["counts"].get(k, 0)) for k in ("eligible", "mapped", "explicit", "correct", "carried")
            ]
            lines.append(f"| {lane} | " + " | ".join(vals) + f" | {show(s['end_to_end'])} |")
    lines.extend(
        [
            "",
            "See `report.json` for per-review evidence and metrics. Review new and unresolved "
            "claims in `triage.json` before adding any to the next dataset version.",
            "",
        ]
    )
    return "\n".join(lines)


def evaluate(
    db: Dataset,
    results: Path,
    output: Path,
    *,
    suite=None,
    human=None,
    judge=None,
    sources: Sources | None = None,
    model_records=None,
    regrade=False,
):
    run = find_inputs(db, results, suite, regrade=regrade)
    suite = run["suite"]
    cases = db.cases(suite)
    records, queue = [], []
    review_sheet, models = {}, {}
    human = load(human) if human else {}
    previous = load(model_records) if model_records else {}
    output.mkdir(parents=True, exist_ok=True)
    for uid, lanes in run["selection"].items():
        case = cases[uid]
        first_rows = []
        first_result = None
        if len(lanes) != len(set(lanes)) or not set(lanes) <= {"r1", "seeded", "natural"}:
            raise ValueError(f"Duplicate or invalid review lane in {uid}")
        for lane in sorted(lanes, key=lambda x: x != "r1"):
            key = f"{uid}/{lane}"
            path = results / key
            if lane == "r1" and not path.exists():
                path = results / uid
            status = (
                load(path / "status.json")
                if (path / "status.json").exists()
                else {"status": "completed" if (path / "result.json").exists() else "missing"}
            )
            row = {"id": uid, "lane": lane, **status, "judgments": [], "expected": oracle(suite, case, lane)}
            records.append(row)
            if suite == "ut":
                row.update(
                    rule=case["rule"],
                    domain=db.rules[case["rule"]].domain,
                    kind=case["kind"],
                    clause=case.get("clause"),
                    rule_clause=f"{case['rule']}@{case.get('clause')}",
                    outcome=status["status"].upper(),
                )
            else:
                row.update(domain=case["domain"], domains=case["domains"])
            if status["status"] != "completed":
                if lane != "r1":
                    row["followup"] = {
                        "eligible": len(case["followup"]["updates"]),
                        "unavailable": len(case["followup"]["updates"]),
                    }
                continue
            if lane == "natural" and first_result is None:
                row.update(status="unavailable", reason="First review did not complete")
                row["followup"] = {
                    "eligible": len(case["followup"]["updates"]),
                    "unavailable": len(case["followup"]["updates"]),
                }
                continue
            result = load(path / "result.json")
            validate_result(result)
            if "result_hash" in status and status["result_hash"] != digest(result):
                raise ValueError(f"{key}: result file changed after the run")
            row.update(
                usage=result.get("usage", {}),
                diagnostics=result.get("diagnostics", {}),
                seconds=status.get("seconds", result.get("seconds")),
                updates=result.get("updates", []),
            )
            request = judge_input(suite, case, lane, result, db.lock)
            if result["findings"]:
                review_sheet[key] = audit_template(request)
                if key in previous:
                    models[key] = previous[key]
                elif judge:
                    with TemporaryDirectory(prefix="judge-") as tmp:
                        history = natural_history(case, first_result) if lane == "natural" else None
                        prepare(
                            db,
                            suite,
                            case,
                            sources,
                            Path(tmp),
                            round_no=1 if lane == "r1" else 2,
                            history=history,
                        )
                        models[key] = command_judge(judge, request, Path(tmp), output / "judges" / key)
            judgments = adjudicate(request, models.get(key), human.get(key))
            enrich(judgments, row["expected"])
            row["judgments"] = judgments
            for j in judgments:
                if j["verdict"] in {"PENDING", "NEW_VALID", "PARTIAL"}:
                    queue.append({"task": key, **j})
            if suite == "ut":
                row["outcome"] = classify_ut(case, judgments)
            elif lane == "r1":
                first_rows, first_result = judgments, result
                row["gold_gate"] = (
                    "blocked" if any(g["severity"] == "MUST-FIX" for g in row["expected"]) else "passed"
                )
                if row["gold_gate"] == "blocked" or any(
                    j["verdict"] == "NEW_VALID" and j["severity"] == "MUST-FIX" for j in judgments
                ):
                    row["expected_gate"] = "blocked"
                elif any(j["verdict"] == "PENDING" for j in judgments):
                    row["expected_gate"] = "unknown"
                else:
                    row["expected_gate"] = "passed"
                row["gate"] = result.get(
                    "gate",
                    "blocked" if any(f["severity"] == "MUST-FIX" for f in result["findings"]) else "passed",
                )
                row["gate_source"] = "observed" if "gate" in result else "inferred_from_findings"
            else:
                row["followup"] = followup_score(case, lane, result, first_rows)
    unknown = (human.keys() | previous.keys()) - review_sheet.keys()
    if unknown:
        raise ValueError(f"Unknown adjudication tasks: {sorted(unknown)}")
    metrics = ut_metrics(records) if suite == "ut" else e2e_metrics(records)
    if suite == "ut":
        metrics["quality"] = quality(records)
    report = {
        "run": run,
        "operations": operational(records),
        "metrics": metrics,
        "records": records,
        "provisional": any(r["status"] != "completed" or r.get("outcome") == "RECHECK" for r in records)
        or any(r["verdict"] == "PENDING" for r in queue),
    }
    dump(output / "audit.json", review_sheet)
    dump(output / "model.json", models)
    dump(output / "triage.json", queue)
    dump(output / "report.json", report)
    (output / "report.md").write_text(markdown(report))
    return report


def compare(left, right):
    """Compare the identical task list and policy, with missing runs kept visible."""
    for k in ("suite", "corpus", "selection"):
        if left["run"][k] != right["run"][k]:
            raise ValueError(f"Cannot compare different {k}")

    def score(r):
        m = r["metrics"]
        if r["run"]["suite"] == "ut":
            return {
                k: m[k]
                for k in ("macro_balanced_accuracy", "sensitivity", "specificity", "exception_fpr", "decided")
            }
        flat = {
            k: m["micro"][k]
            for k in (
                "precision",
                "recall",
                "f1",
                "must_fix_recall",
                "must_fix_severity_recall",
                "pending",
                "new_valid",
            )
        }
        for key in ("precision", "recall", "f1"):
            flat["without_commit_format_" + key] = m["without_commit_format"][key]
        for lane in ("natural", "seeded"):
            if lane in m:
                flat[lane] = m[lane]["rechecks"]["end_to_end"]
        return flat

    def numbers(r):
        ops = r["operations"]
        return {
            **score(r),
            "completion": ops["completion"],
            "p50": ops["seconds"]["p50"],
            "p95": ops["seconds"]["p95"],
            "tokens_p50": ops["tokens"]["p50"],
        }

    a, b = numbers(left), numbers(right)
    new_defects = sorted(
        {
            row["id"] + "/" + row["lane"]
            for report in (left, right)
            for row in report["records"]
            if any(d["verdict"] == "NEW_VALID" for d in row["judgments"])
        }
    )
    return {
        "provisional": left["provisional"] or right["provisional"] or bool(new_defects),
        "review_for_shared_gold": new_defects,
        "left": a,
        "right": b,
        "delta": {k: b[k] - a[k] if a[k] is not None and b[k] is not None else None for k in a},
    }
