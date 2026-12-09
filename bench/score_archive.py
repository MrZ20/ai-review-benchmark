"""Score published archive-v1 rounds offline, without executing archived code.

The archive supplies the scoring patch and the published runtime artifacts. It
does not prove which complete files or tool responses the model inspected.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import tarfile
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml

from .runner import dataset_sha256
from .schema import BenchmarkCase, load_dataset
from .scorer import METRIC_VERSION, aggregate_scores, build_matching_contract, score_case

ARCHIVE_VERSION = "archive-v1"


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _digest(value: Any) -> str:
    return _sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8"))


def _object(value: Any, label: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError(f"{label} must be an object")
    return value


def _json(data: bytes, label: str) -> dict[str, Any]:
    return _object(json.loads(data), label)


def _read_package(path: Path, prefix: str) -> dict[str, bytes]:
    """Read only exact, ordinary members; never extract or follow tar links."""
    required = {"context/manifest.json", "context/pr/raw.diff"}
    wanted = required | {"previous-state.json", "result.json", "state.json"}
    names = {f"{prefix}/artifact/{name}": name for name in wanted}
    found: dict[str, bytes] = {}
    if not path.is_file():
        raise ValueError(f"Missing archive package: {path.name}")
    with tarfile.open(path, "r:gz") as bundle:
        for member in bundle:
            name = names.get(member.name)
            if name is None:
                continue
            if name in found:
                raise ValueError(f"{path.name}: duplicate tar member {member.name}")
            if not member.isfile():
                raise ValueError(f"{path.name}: tar member must be a regular file: {member.name}")
            source = bundle.extractfile(member)
            if source is None:
                raise ValueError(f"{path.name}: unreadable tar member {member.name}")
            with source:
                found[name] = source.read()
    missing = required - found.keys()
    if missing:
        raise ValueError(f"{path.name}: missing exact tar member(s): {sorted(missing)}")
    return found


def _findings(state: dict[str, Any], label: str) -> list[dict[str, Any]]:
    findings = state.get("findings")
    if not isinstance(findings, list) or any(not isinstance(f, dict) for f in findings):
        raise ValueError(f"{label}.findings must be a list of objects")
    ids = [f.get("id") for f in findings]
    if any(not isinstance(fid, str) or not fid.strip() for fid in ids) or len(set(ids)) != len(ids):
        raise ValueError(f"{label}: duplicate or missing finding IDs")
    return findings


def _rules(manifest: dict[str, Any]) -> set[str]:
    index = _object(manifest.get("knowledge_base"), "manifest.knowledge_base").get("rule_index")
    if not isinstance(index, list):
        raise ValueError("manifest.knowledge_base.rule_index must be a list")
    rules = {"general"}  # The benchmark's canonical general-rule fallback.
    for entry in index:
        values = _object(entry, "rule_index entry").get("rules")
        if not isinstance(values, list) or any(not isinstance(rule, str) or not rule for rule in values):
            raise ValueError("rule_index entry.rules must be a list of rule IDs")
        rules.update(values)
    return rules


def _adapt_round(
    archive_dir: Path, case: BenchmarkCase, row: dict[str, Any], round_name: str,
) -> dict[str, Any]:
    label = f"{case.case_id}/{round_name}"
    status = _object(row.get("status"), f"{label}.status")
    attempt = status.get("attempt")
    if type(attempt) is not int or attempt < 1:
        raise ValueError(f"{label}: attempt must be a positive integer")
    for key, expected in (("pr", case.pr_number), ("round", round_name)):
        if key in status and status[key] != expected:
            raise ValueError(f"{label}: status.{key} contradicts the round identity")
    expected_base, expected_head = case.base_sha, case.head_sha
    if round_name == "R2":
        assert case.followup_round is not None
        expected_base = case.followup_round.base_sha or case.base_sha
        expected_head = case.followup_round.head_sha
    if (row.get("base"), row.get("reviewed")) != (expected_base, expected_head):
        raise ValueError(f"{label}: base/head differs from the dataset")

    gate, labels = row.get("gate"), row.get("labels")
    if gate not in {"success", "failure", "passed", "blocked"}:
        raise ValueError(f"{label}: invalid recorded gate {gate!r}")
    if not isinstance(labels, list) or any(not isinstance(item, str) for item in labels):
        raise ValueError(f"{label}: labels must be a list of strings")
    if ("ai-review-passed" in labels) != (gate in {"success", "passed"}):
        raise ValueError(f"{label}: gate contradicts the ai-review-passed label")

    relative = f"packages/run/pr-{case.pr_number}-{round_name}-attempt-{attempt}.tar.gz"
    prefix = f"runs/{case.pr_number}/{round_name}/attempt-{attempt}"
    members = _read_package(archive_dir / relative, prefix)
    manifest = _json(members["context/manifest.json"], f"{label} manifest")
    review = _object(manifest.get("review"), "manifest.review")
    if (review.get("pr_number"), review.get("round")) != (case.pr_number, 1 if round_name == "R1" else 2):
        raise ValueError(f"{label}: manifest review identity differs from the archive")
    snapshots = _object(manifest.get("snapshots"), "manifest.snapshots")
    current = _object(snapshots.get("current"), "manifest.snapshots.current")
    for key, expected in (("repo_base", expected_base), ("pr_base", expected_base), ("pr_head", expected_head)):
        if current.get(key) != expected:
            raise ValueError(f"{label}: manifest {key} differs from the dataset base/head")
    for key in ("repo_base", "pr_base", "pr_head", "upstream"):
        value = current.get(key)
        if not isinstance(value, str) or len(value) not in (40, 64) or any(c not in "0123456789abcdef" for c in value):
            raise ValueError(f"{label}: manifest {key} must record a full commit SHA")
    if "sha_info" in row:
        for key, value in _object(row["sha_info"], f"{label}.sha_info").items():
            if key in current and current[key] != value:
                raise ValueError(f"{label}: manifest {key} contradicts results.sha_info")

    parsed = row.get("result")
    if parsed is not None:
        _object(parsed, f"{label}.result")
        if not isinstance(parsed.get("findings"), list) or any(not isinstance(f, dict) for f in parsed["findings"]):
            raise ValueError(f"{label}.result.findings must be a list of objects")
    state = _object(row.get("state"), f"{label}.state")
    if state.get("head") is not None and state["head"] != expected_head:
        raise ValueError(f"{label}: state.head contradicts the reviewed head")
    if "findings" in state:
        _findings(state, f"{label}.state")
    # If the package also carries these artifacts, the summary must be faithful.
    for member, value in (("result.json", parsed), ("state.json", state)):
        if member in members and json.loads(members[member]) != value:
            raise ValueError(f"{label}: packaged {member} contradicts results.json")
    try:
        latency = (datetime.fromisoformat(status["ended_at"]) - datetime.fromisoformat(status["started_at"])).total_seconds()
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"{label}: invalid or missing start/end timestamps") from exc
    if latency < 0:
        raise ValueError(f"{label}: negative round latency")
    exit_code = status.get("review_exit")
    if exit_code is not None and type(exit_code) is not int:
        raise ValueError(f"{label}: review_exit must be an integer")
    runtime_error = row.get("runtime_error")
    if exit_code:
        runtime_error = runtime_error or f"Archived review_exit={exit_code}"
    raw_diff = members["context/pr/raw.diff"]
    adapted = {
        "base_sha": expected_base, "head_sha": expected_head,
        "parsed": parsed, "final_state": state, "gate": gate,
        "runtime_error": runtime_error, "parse_error": row.get("parse_error"),
        "latency_seconds": latency, "seeded_followup": False,
        "coverage_protocol_applicable": False,
    }
    return {
        "round": adapted, "diff_text": raw_diff.decode("utf-8"), "valid_rules": _rules(manifest),
        "previous_state": _json(members["previous-state.json"], f"{label} previous state") if "previous-state.json" in members else None,
        "snapshot": {
            "base_sha": current["repo_base"], "head_sha": current["pr_head"],
            "upstream_sha": current["upstream"],
            "full_diff_sha256": _sha256(raw_diff), "diff_sha256": _sha256(raw_diff),
        },
        "source": {
            "package": relative, "attempt": attempt,
            "artifact_sha256": {name: _sha256(data) for name, data in sorted(members.items())},
            "valid_rules": sorted(_rules(manifest)), "latency_seconds": latency,
            "runtime_error": runtime_error, "parse_error": row.get("parse_error"),
        },
    }


def score_archive(
    archive_dir: Path, cases_dir: Path, *, case_ids: list[str] | None = None,
    human_overrides: Path | None = None,
) -> dict[str, Any]:
    """Validate one archived R1/R2 per case and return a normal scored payload."""
    results_bytes = (archive_dir / "analysis/results.json").read_bytes()
    results = _json(results_bytes, "results.json")
    rows = results.get("rounds")
    if not isinstance(rows, list):
        raise ValueError("results.json.rounds must be a list")
    cases = load_dataset(cases_dir)
    if not cases:
        raise ValueError("The dataset contains no cases")
    by_case, by_pr = {}, {}
    for case in cases:
        if case.case_id in by_case or case.pr_number in by_pr:
            raise ValueError("archive-v1 requires unique dataset case IDs and PR numbers")
        if errors := case.validate():
            raise ValueError(f"{case.case_id}: invalid dataset case: {'; '.join(errors)}")
        by_case[case.case_id], by_pr[case.pr_number] = case, case
    selected = sorted(by_case) if case_ids is None else sorted(case_ids)
    if not selected or len(selected) != len(set(selected)) or set(selected) - by_case.keys():
        raise ValueError("--case-ids must name unique, known dataset cases")
    by_round: dict[tuple[int, str], dict[str, Any]] = {}
    for value in rows:
        row = _object(value, "archive round")
        pr, round_name = row.get("pr"), row.get("round")
        if type(pr) is not int or pr not in by_pr:
            raise ValueError(f"Archive references unknown case/PR {pr!r}")
        if row.get("case_id", by_pr[pr].case_id) != by_pr[pr].case_id:
            raise ValueError(f"PR {pr}: archive case_id contradicts the dataset")
        if round_name not in {"R1", "R2"}:
            raise ValueError(f"PR {pr}: unknown archive round {round_name!r}")
        key = (pr, round_name)
        if key in by_round:
            raise ValueError(f"Duplicate archive round {key}; attempts are not independent repeats")
        by_round[key] = row

    prepared: dict[str, dict[str, Any]] = {}
    for case_id in selected:
        case = by_case[case_id]
        needed = ["R1", "R2"] if case.followup_round else ["R1"]
        if not case.followup_round and (case.pr_number, "R2") in by_round:
            raise ValueError(f"{case_id}: unexpected R2 not declared in the dataset")
        prepared[case_id] = {}
        for round_name in needed:
            row = by_round.get((case.pr_number, round_name))
            if row is None:
                raise ValueError(f"{case_id}: missing required {round_name}; use --case-ids for an explicit subset")
            prepared[case_id][round_name] = _adapt_round(archive_dir, case, row, round_name)
        if "R2" in prepared[case_id]:
            first, followup = prepared[case_id]["R1"], prepared[case_id]["R2"]
            inherited = _findings(first["round"]["final_state"], f"{case_id}/R1.state")
            previous = followup["previous_state"]
            inputs = _findings(previous, f"{case_id}/R2.previous-state") if previous is not None else inherited
            if {f["id"] for f in inputs} != {f["id"] for f in inherited}:
                raise ValueError(f"{case_id}: R2 previous-state IDs differ from the actual R1 state")
            if previous is not None and previous.get("head") is not None and previous["head"] != case.head_sha:
                raise ValueError(f"{case_id}: R2 previous-state head differs from R1")
            followup["round"]["input_findings"] = inputs
            followup["source"]["input_findings_source"] = "packaged_previous_state" if previous is not None else "archived_r1_state"

    experiment = archive_dir / "metadata/experiment.json"
    experiment_bytes = experiment.read_bytes() if experiment.is_file() else None
    if experiment_bytes is not None:
        _json(experiment_bytes, "experiment.json")
    source = {
        "format_version": ARCHIVE_VERSION,
        "results_sha256": _sha256(results_bytes),
        "experiment_sha256": _sha256(experiment_bytes) if experiment_bytes is not None else None,
        "dataset_sha256": dataset_sha256(cases_dir), "case_ids": selected,
        "scoring_inputs_sha256": _digest({cid: {name: item["source"] for name, item in rounds.items()}
                                           for cid, rounds in prepared.items()}),
    }
    mode_flags = {"seeded_followup": False, "diff_policy": "archived_raw", "max_diff_chars": None}
    run_meta = {
        **source, "run_fingerprint": _digest(source), "mode_flags": mode_flags,
        "engine": ARCHIVE_VERSION, "case_count": len(selected), "repeats": 1,
    }
    inputs = []
    for case_id, rounds in prepared.items():
        case = by_case[case_id]
        snapshots = [item["snapshot"] for item in rounds.values()]
        fingerprint = _digest({"run_fingerprint": run_meta["run_fingerprint"], "case": case.to_dict(),
                               "run_idx": 1, "snapshots": snapshots})
        run = {
            "case_id": case_id, "round1": rounds["R1"]["round"],
            "provenance": {**run_meta, "case_fingerprint": fingerprint, "snapshots": snapshots,
                           "run_idx": 1, "run_id": f"{case_id}:run1:{fingerprint[:16]}"},
        }
        if "R2" in rounds:
            run["followup"] = rounds["R2"]["round"]
        inputs.append((case, run, rounds))

    override_bytes = human_overrides.read_bytes() if human_overrides is not None else None
    overrides = yaml.safe_load(override_bytes) if override_bytes is not None else None
    if overrides is not None:
        _object(overrides, "Human overrides")
        override_runs = _object(overrides.get("runs", {}), "Human overrides.runs")
        unknown = override_runs.keys() - {run["provenance"]["run_id"] for _, run, _ in inputs}
        if unknown:
            raise ValueError(f"Human overrides reference unknown run IDs: {sorted(unknown)}")
        if override_runs and overrides.get("run_fingerprint") != run_meta["run_fingerprint"]:
            raise ValueError("Run-scoped overrides require this archive's run_fingerprint")
    scored = []
    for case, run, rounds in inputs:
        item = score_case(case, run, archive_dir, rounds["R1"]["valid_rules"],
                          human_overrides=overrides, diff_text=rounds["R1"]["diff_text"])
        item["archive_provenance"] = {name: value["source"] for name, value in rounds.items()}
        scored.append(item)
    return {
        "run_meta": run_meta, "batch": results.get("batch"), "metric_version": METRIC_VERSION,
        "metadata_warnings": ["Archive provenance certifies scoring patches and manifests, not complete model tool context or independent retries."],
        "matching_contract": build_matching_contract("heuristic"), "matcher": "heuristic",
        "scoring_provenance": {"human_overrides_sha256": _sha256(override_bytes) if override_bytes is not None else None},
        "summary": aggregate_scores(scored), "cases": scored,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive-dir", required=True, type=Path)
    parser.add_argument("--cases-dir", type=Path, default=Path("dataset/cases"))
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--case-ids", nargs="+", help="Explicit dataset subset; otherwise every dataset case and required R2 must be present.")
    parser.add_argument("--human-overrides", type=Path)
    args = parser.parse_args(argv)
    try:
        payload = score_archive(args.archive_dir, args.cases_dir, case_ids=args.case_ids, human_overrides=args.human_overrides)
    except (OSError, ValueError, tarfile.TarError, yaml.YAMLError) as exc:
        parser.error(str(exc))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Scored {len(payload['cases'])} archived case(s) -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
