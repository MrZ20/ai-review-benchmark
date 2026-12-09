"""Archive scoring uses recorded artifacts, with no checkout or model calls."""

from __future__ import annotations

import io
import json
import shutil
import tarfile
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from bench.report import render_report, render_review_audit
from bench.schema import BenchmarkCase, FollowupRound, GroundTruthFinding, save_case
from bench.score_archive import main, score_archive


def _case(pr: int, followup: bool = True) -> BenchmarkCase:
    finding = GroundTruthFinding(
        gt_id="GT-1", path=f"foo{pr}.py", line_range=[1, 1], severity="MUST-FIX",
        rule=f"rule-{pr}#resource", category="correctness",
        summary="The allocated resource handle leaks memory after use.",
        expected_fix="Release the allocated resource handle after use.",
        statically_decidable=True, static_decidability_reason="Allocation has no matching release.",
        evidence_ref="offline-fixture",
    )
    return BenchmarkCase(
        case_id=f"pr-{pr}", pr_number=pr, pr_title="Fixture", pr_url="fixture",
        source_type="review_caught", primary_domain="ci", expected_domains=["ci"],
        base_sha="a" * 40, head_sha="b" * 40, expected_verdict="blocked",
        ground_truth_findings=[finding],
        followup_round=FollowupRound("c" * 40, "Fixed", {"GT-1": "resolved"}, "passed") if followup else None,
    )


def _package_path(fixture, row):
    attempt = row["status"]["attempt"]
    return fixture.root / f"packages/run/pr-{row['pr']}-{row['round']}-attempt-{attempt}.tar.gz"


def _write(fixture):
    analysis = fixture.root / "analysis"
    analysis.mkdir(parents=True, exist_ok=True)
    (analysis / "results.json").write_text(json.dumps({"rounds": fixture.rows}), encoding="utf-8")
    for row in fixture.rows:
        key = (row["pr"], row["round"])
        if key not in fixture.members:
            continue
        path = _package_path(fixture, row)
        path.parent.mkdir(parents=True, exist_ok=True)
        prefix = f"runs/{row['pr']}/{row['round']}/attempt-{row['status']['attempt']}/artifact/"
        with tarfile.open(path, "w:gz") as bundle:
            for name, data in fixture.members[key].items():
                member = tarfile.TarInfo(prefix + name)
                member.size = len(data)
                bundle.addfile(member, io.BytesIO(data))


def _make_archive(tmp_path, count=1, previous=True):
    fixture = SimpleNamespace(root=tmp_path / "archive", cases_dir=tmp_path / "cases", rows=[], members={})
    fixture.cases = [_case(100 + i, followup=i == 0) for i in range(count)]
    for case in fixture.cases:
        save_case(case, fixture.cases_dir / f"{case.case_id}.yaml")
        gt = case.ground_truth_findings[0]
        pred = {"path": gt.path, "line": 1, "severity": gt.severity, "rule": gt.rule,
                "title": gt.summary, "body": gt.summary + " " + gt.expected_fix}
        first_state = {"head": case.head_sha, "findings": [{**pred, "id": "F007", "status": "open"}]}
        for name in (["R1", "R2"] if case.followup_round else ["R1"]):
            head = case.head_sha if name == "R1" else case.followup_round.head_sha
            parsed = {"summary": "Fixture", "findings": [pred] if name == "R1" else [],
                      "updates": [] if name == "R1" else [{"id": "F007", "status": "resolved"}]}
            state = deepcopy(first_state)
            state["head"] = head
            if name == "R2":
                state["findings"][0]["status"] = "resolved"
            row = {
                "pr": case.pr_number, "round": name, "base": case.base_sha, "reviewed": head,
                "result": parsed, "state": state, "gate": "failure" if name == "R1" else "success",
                "labels": ["ai-review"] if name == "R1" else ["ai-review", "ai-review-passed"],
                "status": {"pr": case.pr_number, "round": name, "attempt": 2 if name == "R1" else 3,
                           "review_exit": 0, "started_at": "2026-12-08T10:00:00Z", "ended_at": "2026-12-08T10:00:02.500Z"},
            }
            manifest = {
                "review": {"pr_number": case.pr_number, "round": 1 if name == "R1" else 2},
                "snapshots": {"current": {"repo_base": case.base_sha, "pr_base": case.base_sha, "pr_head": head, "upstream": "d" * 40}},
                "knowledge_base": {"rule_index": [{"path": "L1/checklist.md", "rules": [gt.rule]}]},
            }
            members = {
                "context/manifest.json": json.dumps(manifest).encode(),
                "context/pr/raw.diff": f"diff --git a/{gt.path} b/{gt.path}\n--- a/{gt.path}\n+++ b/{gt.path}\n@@ -1 +1 @@\n-old\n+new\n".encode(),
                "result.json": json.dumps(parsed).encode(), "state.json": json.dumps(state).encode(),
            }
            if name == "R2" and previous:
                members["previous-state.json"] = json.dumps(first_state).encode()
            fixture.members[(case.pr_number, name)] = members
            fixture.rows.append(row)
    _write(fixture)
    return fixture


def _score(fixture, **kwargs):
    return score_archive(fixture.root, fixture.cases_dir, **kwargs)


def test_cli_scores_real_state_and_renders_report_and_audit(tmp_path):
    fixture = _make_archive(tmp_path)
    output = tmp_path / "scored.json"
    assert main(["--archive-dir", str(fixture.root), "--cases-dir", str(fixture.cases_dir), "--out", str(output)]) == 0
    scored = json.loads(output.read_text())
    case = scored["cases"][0]
    assert scored["metric_version"] == "0.4.0"
    assert case["layer1"]["coverage_protocol_applicable"] is False
    assert case["layer1"]["truncation_applicable"] is False
    assert case["layer1"]["latency_seconds"] == 2.5
    assert case["layer3"]["binary_gate"] == "blocked"
    assert case["layer3"]["actual_verdict"] is None  # A gate does not create coverage/status.
    assert case["layer4"]["finding_id_map"] == {"F007": "GT-1"}
    assert case["layer4"]["explicit_correct_updates"] == 1
    assert case["layer4"]["seeded_followup"] is False
    assert case["layer4"]["actual_verdict"] is None
    assert case["archive_provenance"]["R2"]["input_findings_source"] == "packaged_previous_state"
    assert case["comparison_provenance"]["run_idx"] == 1
    assert case["archive_provenance"]["R1"]["attempt"] == 2
    assert case["comparison_provenance"]["diff_policy"] == "archived_raw"
    assert case["comparison_provenance"]["max_diff_chars"] is None
    assert len(case["comparison_provenance"]["snapshots"]) == 2
    assert case["comparison_provenance"]["snapshots"][0]["upstream_sha"] == "d" * 40
    assert scored["summary"]["layer4_multi_round"]["by_mode"]["natural"]["mapped_expected_updates"] == 1
    assert "conditional" in render_report(scored).lower()
    assert "GT-1" in render_review_audit(scored)


def test_r2_falls_back_only_to_actual_r1_state(tmp_path):
    fixture = _make_archive(tmp_path, previous=False)
    scored = _score(fixture)["cases"][0]
    assert scored["archive_provenance"]["R2"]["input_findings_source"] == "archived_r1_state"
    assert scored["layer4"]["finding_id_map"] == {"F007": "GT-1"}
    assert scored["layer4"]["correct_updates"] == 1


def test_rule_grounding_uses_each_cases_own_manifest(tmp_path):
    fixture = _make_archive(tmp_path, count=2)
    members = fixture.members[(101, "R1")]
    manifest = json.loads(members["context/manifest.json"])
    manifest["knowledge_base"]["rule_index"][0]["rules"] = ["different-rule"]
    members["context/manifest.json"] = json.dumps(manifest).encode()
    _write(fixture)
    cases = _score(fixture)["cases"]
    assert [case["layer1"]["rule_grounded"] for case in cases] == [1, 0]


@pytest.mark.parametrize("failure", ["duplicate", "unknown", "missing-r1", "missing-r2", "base", "head", "gate-label", "missing-package"])
def test_refuses_partial_mixed_or_contradictory_rounds(tmp_path, failure):
    fixture = _make_archive(tmp_path)
    match = failure
    if failure == "duplicate":
        fixture.rows.append(deepcopy(fixture.rows[0])); match = "Duplicate archive round"
    elif failure == "unknown":
        fixture.rows.append({"pr": 999, "round": "R1"}); match = "unknown case/PR"
    elif failure.startswith("missing-r"):
        name = failure[-2:].upper()
        fixture.rows = [row for row in fixture.rows if row["round"] != name]
        match = f"missing required {name}"
    elif failure in {"base", "head"}:
        fixture.rows[0]["base" if failure == "base" else "reviewed"] = "e" * 40
        match = "base/head differs"
    elif failure == "gate-label":
        fixture.rows[0]["labels"].append("ai-review-passed"); match = "gate contradicts"
    _write(fixture)
    if failure == "missing-package":
        _package_path(fixture, fixture.rows[0]).unlink(); match = "Missing archive package"
    with pytest.raises(ValueError, match=match):
        _score(fixture)


def test_subset_must_be_explicit_and_still_requires_its_followup(tmp_path):
    fixture = _make_archive(tmp_path, count=2)
    fixture.rows = [row for row in fixture.rows if row["pr"] == 100]
    _write(fixture)
    with pytest.raises(ValueError, match="missing required R1"):
        _score(fixture)
    subset = _score(fixture, case_ids=["pr-100"])
    assert subset["run_meta"]["case_ids"] == ["pr-100"]
    fixture.rows.pop()
    _write(fixture)
    with pytest.raises(ValueError, match="missing required R2"):
        _score(fixture, case_ids=["pr-100"])


@pytest.mark.parametrize("failure", ["manifest-head", "previous-ids", "duplicate-ids", "result-copy", "exact-member"])
def test_refuses_inconsistent_or_ambiguous_artifacts(tmp_path, failure):
    fixture = _make_archive(tmp_path)
    first, second = fixture.members[(100, "R1")], fixture.members[(100, "R2")]
    if failure == "manifest-head":
        manifest = json.loads(first["context/manifest.json"])
        manifest["snapshots"]["current"]["pr_head"] = "f" * 40
        first["context/manifest.json"] = json.dumps(manifest).encode()
        match = "manifest pr_head"
    elif failure in {"previous-ids", "duplicate-ids"}:
        previous = json.loads(second["previous-state.json"])
        if failure == "previous-ids":
            previous["findings"][0]["id"] = "F999"; match = "previous-state IDs differ"
        else:
            previous["findings"].append(deepcopy(previous["findings"][0])); match = "duplicate or missing finding IDs"
        second["previous-state.json"] = json.dumps(previous).encode()
    elif failure == "result-copy":
        first["result.json"] = b'{"findings": []}'; match = "packaged result.json contradicts"
    else:
        first["../context/pr/raw.diff"] = first.pop("context/pr/raw.diff"); match = "missing exact tar member"
    _write(fixture)
    with pytest.raises(ValueError, match=match):
        _score(fixture)


@pytest.mark.parametrize("kind", ["symlink", "hardlink", "duplicate"])
def test_tar_reader_never_follows_links_or_accepts_duplicate_members(tmp_path, kind):
    fixture = _make_archive(tmp_path)
    row = fixture.rows[0]
    prefix = "runs/100/R1/attempt-2/artifact/"
    with tarfile.open(_package_path(fixture, row), "w:gz") as bundle:
        for name, data in fixture.members[(100, "R1")].items():
            member = tarfile.TarInfo(prefix + name)
            if name == "context/pr/raw.diff" and kind != "duplicate":
                member.type = tarfile.SYMTYPE if kind == "symlink" else tarfile.LNKTYPE
                member.linkname = str(tmp_path / "outside")
                bundle.addfile(member)
            else:
                member.size = len(data)
                bundle.addfile(member, io.BytesIO(data))
                if name == "context/pr/raw.diff" and kind == "duplicate":
                    bundle.addfile(member, io.BytesIO(data))
    with pytest.raises(ValueError, match="regular file" if kind != "duplicate" else "duplicate tar member"):
        _score(fixture)
    assert not (tmp_path / "outside").exists()


def test_runtime_failure_is_not_overwritten_by_published_gate(tmp_path):
    fixture = _make_archive(tmp_path)
    fixture.rows[1]["status"]["review_exit"] = 1
    _write(fixture)
    scored = _score(fixture)["cases"][0]
    assert scored["layer4"]["schema_valid"] is False
    assert scored["layer4"]["correct_updates"] == 0
    assert scored["layer4"]["binary_gate"] == "passed"
    assert scored["layer4"]["actual_verdict"] == "error"


def test_fingerprint_is_relocatable_and_binds_bytes_dataset_subset_and_context(tmp_path):
    fixture = _make_archive(tmp_path / "first", count=2)
    original = _score(fixture)["run_meta"]["run_fingerprint"]
    relocated = tmp_path / "relocated"
    shutil.copytree(fixture.root, relocated)
    assert score_archive(relocated, fixture.cases_dir)["run_meta"]["run_fingerprint"] == original
    result_path = relocated / "analysis/results.json"
    result_path.write_bytes(result_path.read_bytes() + b"\n")
    assert score_archive(relocated, fixture.cases_dir)["run_meta"]["run_fingerprint"] != original
    assert _score(fixture, case_ids=["pr-100"])["run_meta"]["run_fingerprint"] != original
    fixture.members[(100, "R1")]["context/pr/raw.diff"] += b"\n"
    _write(fixture)
    changed_patch = _score(fixture)["run_meta"]["run_fingerprint"]
    assert changed_patch != original
    experiment = fixture.root / "metadata/experiment.json"
    experiment.parent.mkdir()
    experiment.write_text('{"runtime": "fixture"}')
    assert _score(fixture)["run_meta"]["run_fingerprint"] != changed_patch
    case_path = fixture.cases_dir / "pr-100.yaml"
    before = _score(fixture)["run_meta"]["run_fingerprint"]
    case_path.write_text(case_path.read_text() + "\n")
    assert _score(fixture)["run_meta"]["run_fingerprint"] != before


def test_human_pair_override_revises_provisional_match_and_is_run_bound(tmp_path):
    fixture = _make_archive(tmp_path)
    original = _score(fixture)
    case = original["cases"][0]
    assessment = case["layer2"]["pred_assessments"][0]
    assert assessment["provisional"] is True
    overrides = {
        "format_version": 2, "run_fingerprint": original["run_meta"]["run_fingerprint"],
        "runs": {case["run_id"]: {"pairs": [{"gt_id": "GT-1", "pred_index": 0, "match": "NONE",
                                               "finding_sha256": assessment["finding_sha256"], "reason": "Different root cause."}]}},
    }
    path = tmp_path / "overrides.yaml"
    path.write_text(yaml.safe_dump(overrides))
    revised = _score(fixture, human_overrides=path)
    assert revised["cases"][0]["layer2"]["gt_matched"] == 0
    assert revised["cases"][0]["layer4"]["mapped_expected_updates"] == 0
    assert revised["scoring_provenance"]["human_overrides_sha256"]
    overrides["runs"] = {"stale-run": next(iter(overrides["runs"].values()))}
    path.write_text(yaml.safe_dump(overrides))
    with pytest.raises(ValueError, match="unknown run IDs"):
        _score(fixture, human_overrides=path)
