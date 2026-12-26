"""Run each frozen review in its own checkout and keep only the replay evidence."""

from __future__ import annotations

import shutil
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from .adjudication import validate_result
from .bundle import Sources, prepare, seed_history
from .corpus import Dataset, digest, dump, git, load


def select_cases(db: Dataset, suite: str, *, ids=None, rule=None, domain=None, clause=None):
    cases = db.cases(suite)
    if ids and (unknown := set(ids) - cases.keys()):
        raise ValueError(f"Unknown {suite} cases: {sorted(unknown)}")
    selected = []
    for c in cases.values():
        if ids and c["id"] not in ids:
            continue
        if suite == "ut":
            if rule and rule != c["rule"]:
                continue
            if domain and db.rules[c["rule"]].domain != domain:
                continue
            if clause and clause != c.get("clause"):
                continue
        else:
            if clause:
                raise ValueError("Single-clause review only applies to UT")
            related = {c["domain"], *c["domains"], *c.get("followup", {}).get("domains", [])}
            if domain and domain not in related:
                continue
            if rule and not any(
                d["rule"] == rule for d in c["defects"] + c.get("followup", {}).get("defects", [])
            ):
                continue
        selected.append(c)
    if not selected:
        raise ValueError("No matching cases")
    return selected


def lanes(case, mode):
    if mode == "first" or "followup" not in case:
        return ["r1"]
    return ["r1", "seeded", "natural"] if mode == "both" else ["r1", mode]


def keep_inputs(bundle: Path, output: Path):
    for name in ("input.json", "history.json", "diff.patch", "previous.diff", "changes.diff", "base.diff"):
        if (bundle / name).exists():
            shutil.copyfile(bundle / name, output / name)


def natural_history(case, first: dict) -> dict:
    """History from the engine's own first review. Never seed a missed issue here."""
    history = {"findings": first["findings"], "comments": []}
    # A reply to a historical thread needs a confirmed mapping to the live ID.
    # For natural reviews only PR-wide instructions have a stable target.
    history["comments"] = [c for c in case["followup"].get("comments", []) if not c.get("finding_id")]
    return history


def input_fingerprint(db, suite, cases, selection):
    """Regrade only when the reviewer's evidence, policy and history are identical."""
    tasks = {}
    for case in cases:
        uid = case["id"]
        visible = {
            k: v for k, v in case.items() if k not in {"defects", "followup", "kind", "rationale", "severity"}
        }
        lanes_for_case = selection[uid]
        if "seeded" in lanes_for_case or "natural" in lanes_for_case:
            visible["followup"] = {
                k: v for k, v in case["followup"].items() if k not in {"updates", "defects", "comments"}
            }
            if "seeded" in lanes_for_case:
                visible["history"] = seed_history(case)
            else:
                visible["comments"] = natural_history(case, {"findings": []})["comments"]
        tasks[uid] = visible
    return digest([db.lock, db.config.get("ut") if suite == "ut" else None, tasks])


def run(
    db: Dataset,
    suite: str,
    cases: list[dict],
    sources: Sources,
    output: Path,
    *,
    adapter: str,
    model: str | None = None,
    command: str | None = None,
    runtime: Path | None = None,
    mode="first",
) -> dict:
    if suite == "ut" and (adapter == "ascend" or mode != "first"):
        raise ValueError("UT uses single-rule adapters and a single round")
    if adapter == "ascend" and not runtime:
        raise ValueError("Provide the trusted Ascend checkout with --runtime")
    if adapter == "custom" and not command:
        raise ValueError("Provide --command to run a custom reviewer")
    output = output.resolve()
    output.mkdir(parents=True)
    manifest = {
        "dataset": db.root.name,
        "version": db.config["version"],
        "suite": suite,
        "corpus": db.fingerprint(suite),
        "policy": db.lock,
        "adapter": adapter,
        "model": model,
        "created": datetime.now(timezone.utc).isoformat(),
        "selection": {case["id"]: lanes(case, mode) for case in cases},
    }
    manifest["inputs"] = input_fingerprint(db, suite, cases, manifest["selection"])
    if runtime:
        manifest["runtime"] = git(runtime, "rev-parse", "HEAD").decode().strip()
        if adapter == "ascend":
            from .ascend import freeze_runtime

            frozen_runtime = output / "runtime"
            manifest["runtime_content"] = freeze_runtime(runtime, frozen_runtime)
            runtime = frozen_runtime
    if command:
        manifest["command_hash"] = digest(command)
    dump(output / "run.json", manifest)

    counts = {"completed": 0, "failed": 0, "skipped": 0}
    for case in cases:
        first = None
        for lane in manifest["selection"][case["id"]]:
            destination = output / case["id"] / lane
            destination.parent.mkdir(exist_ok=True)
            if lane == "natural" and first is None:
                counts["skipped"] += 1
                dump(
                    destination / "status.json",
                    {"status": "skipped", "reason": "First review did not complete"},
                )
                continue
            print(f"{case['id']}/{lane}", flush=True)
            # Command arguments and output filenames should not expose fixture keys.
            task = output / "in-progress"
            task.mkdir()
            start = time.monotonic()
            review_start = None
            try:
                with TemporaryDirectory(prefix="review-") as temp:
                    bundle = Path(temp)
                    history = natural_history(case, first) if lane == "natural" else None
                    prepare(
                        db, suite, case, sources, bundle, round_no=1 if lane == "r1" else 2, history=history
                    )
                    keep_inputs(bundle, task)
                    review_start = time.monotonic()
                    if adapter == "ascend":
                        from . import ascend

                        ascend.execute(bundle, task, runtime=runtime, repo=sources.repo, model=model)
                    else:
                        from . import engines

                        engines.execute(adapter, bundle, task, model=model, command=command)
                    result = load(task / "result.json")
                    validate_result(result)
                    end = time.monotonic()
                    if lane == "r1":
                        first = result
                status = {
                    "status": "completed",
                    "seconds": end - review_start,
                    "prepare_seconds": review_start - start,
                    "result_hash": digest(result),
                }
            except Exception:
                # One failed engine call must not truncate a multi-PR experiment.
                (task / "error.log").write_text(traceback.format_exc())
                status = {
                    "status": "failed",
                    "elapsed": time.monotonic() - start,
                    "phase": "review" if review_start else "prepare",
                }
            dump(task / "status.json", status)
            task.rename(destination)
            counts[status["status"]] += 1
    dump(output / "summary.json", counts)
    return counts
