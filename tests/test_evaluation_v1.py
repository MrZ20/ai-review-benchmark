"""Counterexamples for semantic matching, targeted tests, and incremental review."""

import shutil
from types import SimpleNamespace

import pytest

from bench.adjudication import adjudicate, audit_template, classify_ut, judge_input, validate_result
from bench.bundle import seed_history, target_text
from bench.corpus import DATASETS, RULE, Dataset, dump, load, policy_delta
from bench.evaluate import compare, evaluate
from bench.metrics import defect_scores, distribution, followup_metrics, followup_score, ut_metrics
from bench.replay import select_cases


def test_followup_only_domain_and_rule_select_the_whole_pair():
    subject = case()
    subject["followup"].update(domains=["ci"], defects=[dict(finding("g3"), rule="L2-ci#e2e-needs-npu")])
    db = SimpleNamespace(cases=lambda suite: {subject["id"]: subject})
    assert select_cases(db, "e2e", domain="ci", rule="L2-ci#e2e-needs-npu") == [subject]


def finding(fid="f1"):
    return {
        "id": fid,
        "path": "a.py",
        "line": 10,
        "description": "An invalid index is used at equality",
        "severity": "MUST-FIX",
        "rule": "general#logic-boundary",
        "evidence": "a.py:10 uses >",
        "suggestion": "Use >= instead.",
    }


def case():
    return {
        "id": "pr-10",
        "pr_number": 10,
        "title": "[BugFix] Clamp head index",
        "domain": "ops",
        "domains": ["ops"],
        "paths": ["a.py"],
        "defects": [finding("g1"), finding("g2")],
        "followup": {
            "updates": [
                {"id": "g1", "status": "resolved", "reason": "Now uses >="},
                {"id": "g2", "status": "open", "reason": "Another unchecked caller."},
            ],
            "paths": ["a.py"],
            "defects": [],
            "comments": [],
        },
    }


def test_reporting_an_unrelated_issue_at_the_expected_line_is_pending():
    p = finding()
    p["description"] = "The docstring incorrectly describes a limit"
    q = judge_input("e2e", case(), "r1", {"findings": [p]}, {})
    assert adjudicate(q)[0]["verdict"] == "PENDING"
    review = audit_template(q)
    review["decisions"][0].update(verdict="FALSE_POSITIVE", reason="Docstring matches the implementation.")
    assert adjudicate(q, human=review)[0]["verdict"] == "FALSE_POSITIVE"
    p["line"] = 20
    with pytest.raises(ValueError, match="Stale"):
        adjudicate(q, human=review)


def test_cross_file_match_deduplicates_and_human_overrides_model():
    predictions = [finding("a"), finding("b"), finding("c")]
    predictions[1]["path"] = "other.py"
    q = judge_input("e2e", case(), "r1", {"findings": predictions}, {})
    model = audit_template(q)
    for d in model["decisions"]:
        d.update(verdict="EXACT", gold="g1", reason="Same trigger and correction in caller.")
    manual = audit_template(q)
    manual["decisions"][0].update(verdict="NOISE", reason="Naming preference only.")
    manual["decisions"][1].update(verdict="EXACT", gold="g1", reason="This is the actual downstream failure.")
    rows = {row["id"]: row["verdict"] for row in adjudicate(q, model, manual)}
    assert rows == {"a": "NOISE", "b": "EXACT", "c": "DUPLICATE"}


def test_unknowns_never_become_false_positives_and_novel_issues_do_not_raise_recall():
    data = {
        "expected": case()["defects"],
        "judgments": [
            {"verdict": "EXACT", "expected_severity": "MUST-FIX"},
            {"verdict": "PENDING"},
            {"verdict": "OUT_OF_SCOPE"},
            {"verdict": "NEW_VALID"},
            {"verdict": "NOISE"},
            {"verdict": "PARTIAL"},
        ],
    }
    stats = defect_scores([data])
    assert stats["precision"] == stats["recall"] == stats["must_fix_recall"] == 0.5
    assert stats["pending"] == 1


def test_ut_single_rule_and_exception_handling():
    good = {"kind": "exception"}
    assert classify_ut(good, [{"verdict": "NEW_VALID", "target": False}]) == "TN"
    assert classify_ut(good, [{"verdict": "NEW_VALID", "target": True}]) == "RECHECK"
    assert classify_ut(good, [{"verdict": "FALSE_POSITIVE", "target": True}]) == "FP"
    assert classify_ut(good, [{"verdict": "PENDING"}]) == "PENDING"
    assert classify_ut({"kind": "violation"}, [{"verdict": "PARTIAL"}]) == "FN"
    records = [{"rule": "a", "kind": "violation", "domain": "l", "outcome": "TP"}] * 4 + [
        {"rule": "a", "kind": "compliant", "domain": "l", "outcome": "TN"},
        {"rule": "b", "kind": "violation", "domain": "l", "outcome": "FN"},
        {"rule": "b", "kind": "exception", "domain": "l", "outcome": "FP"},
    ]
    stats = ut_metrics(records)
    assert stats["macro_balanced_accuracy"] == 0.5
    assert stats["balanced_accuracy"] == 0.65
    assert stats["exception_fpr"] == 1


def test_followup_distinguishes_carry_missed_mapping_and_wrong_close():
    mapping = [{"verdict": "EXACT", "gold": "g1", "id": "f1"}]
    a = followup_score(case(), "natural", {"updates": []}, mapping)
    assert a["carried"] == 1 and a["unmapped"] == 1 and not a["correct"]
    b = followup_score(
        case(),
        "seeded",
        {"updates": [{"id": "g1", "status": "resolved"}, {"id": "g2", "status": "resolved"}]},
        [],
    )
    assert b["correct"] == 1 and b["false_close"] == 1
    s = followup_metrics([{"followup": a}, {"followup": b}])
    assert s["mapped_accuracy"] == 1 / 3
    assert s["explicit_accuracy"] == 1 / 2 and s["end_to_end"] == 1 / 4
    assert "updates" not in seed_history(case())


def test_fixture_document_and_catalog(tmp_path):
    db = Dataset(DATASETS / "vllm-ascend")
    assert len(db.rules) == 169
    assert db.check_ut()["cases"] == 885
    for rid in db.rules:
        assert [m[0] for m in RULE.findall(target_text(db, rid))] == [rid]
    kb = tmp_path / "rules"
    shutil.copytree(db.kb, kb)
    assert not policy_delta(db, kb)["review_ut"]
    p = kb / "L1/checklist.md"
    p.write_text(p.read_text().replace("Imports at the top", "Top level imports at the top", 1))
    d = policy_delta(db, kb)
    assert d["changed"] == ["L1#top-level-imports"]
    assert set(d["review_ut"]) == {
        c["id"] for c in db.cases("ut").values() if c["rule"] == "L1#top-level-imports"
    }


def test_external_run_and_pairwise_comparison(tmp_path):
    root = tmp_path / "ds"
    root.mkdir()
    rules = DATASETS / "vllm-ascend" / "rules"
    shutil.copytree(rules, root / "rules")
    dump(root / "dataset.yaml", {"version": "v1"})
    dump(root / "e2e/pr-10.yaml", case())
    db = Dataset(root)
    run = tmp_path / "third-party"
    dump(run / "pr-10/r1/result.json", {"findings": [finding()], "updates": [], "seconds": 2.5})
    dump(
        run / "pr-10/natural/result.json",
        {"findings": [], "updates": [{"id": "f1", "status": "resolved", "reason": "Guard fixed."}]},
    )
    one = evaluate(db, run, tmp_path / "first", suite="e2e")
    assert one["provisional"]
    assert one["metrics"]["natural"]["rechecks"]["counts"]["unmapped"] == 2
    audit = load(tmp_path / "first/audit.json")
    audit["pr-10/r1"]["decisions"][0].update(
        verdict="EXACT", gold="g1", reason="The guard now includes equality."
    )
    dump(tmp_path / "reviewed.json", audit)
    two = evaluate(db, run, tmp_path / "second", suite="e2e", human=tmp_path / "reviewed.json")
    assert two["metrics"]["natural"]["rechecks"]["end_to_end"] == 0.5
    assert not two["provisional"]
    assert compare(one, two)["delta"]["recall"] == 0.5
    two["run"]["corpus"] = "other"
    with pytest.raises(ValueError, match="corpus"):
        compare(one, two)


def test_invalid_outputs_and_missing_usage():
    with pytest.raises(ValueError, match="Repeated"):
        validate_result({"findings": [finding(), finding()]})
    assert distribution([None, 2, 3, 4, 5]) == {"n": 4, "p50": 3, "p90": 5, "p95": 5}
    assert distribution([])["p95"] is None


def test_human_can_reset_model_to_pending():
    q = judge_input("e2e", case(), "r1", {"findings": [finding()]}, {})
    model, human = audit_template(q), audit_template(q)
    model["decisions"][0].update(verdict="EXACT", gold="g1", reason="Same issue.")
    assert adjudicate(q, model, human)[0]["verdict"] == "EXACT"
    human["decisions"][0].update(verdict="PENDING")
    assert adjudicate(q, model, human)[0]["verdict"] == "PENDING"


def test_duplicate_new_target_still_requires_ut_recheck():
    c = {"id": "ut", "kind": "compliant", "rule": "r", "rationale": "Compliant."}
    q = judge_input("ut", c, "r1", {"findings": [finding("a"), finding("b")]}, {})
    review = audit_template(q)
    for decision, target in zip(review["decisions"], [False, True]):
        decision.update(
            verdict="NEW_VALID",
            rule="r",
            root_cause="same",
            severity="NIT",
            reason="Verified.",
            target=target,
        )
    assert classify_ut(c, adjudicate(q, human=review)) == "RECHECK"


def test_must_fix_severity_recall_is_separate():
    stats = defect_scores(
        [
            {
                "expected": [{"severity": "MUST-FIX"}],
                "judgments": [{"verdict": "EXACT", "expected_severity": "MUST-FIX", "severity_ok": False}],
            }
        ]
    )
    assert stats["must_fix_recall"] == 1
    assert stats["must_fix_severity_recall"] == 0


def test_changed_frozen_policy_is_rejected(tmp_path):
    root = tmp_path / "ds"
    root.mkdir()
    shutil.copytree(DATASETS / "vllm-ascend" / "rules", root / "rules")
    dump(root / "dataset.yaml", {"version": "v1"})
    db = Dataset(root)
    db.fingerprint("e2e")
    page = root / "rules/L1/checklist.md"
    page.write_text(page.read_text() + "\nchanged\n")
    with pytest.raises(ValueError, match="Policy files differ"):
        db.fingerprint("e2e")


def test_new_valid_and_pending_gate_and_clean_metrics(tmp_path):
    root = tmp_path / "ds"
    root.mkdir()
    shutil.copytree(DATASETS / "vllm-ascend" / "rules", root / "rules")
    dump(root / "dataset.yaml", {"version": "v1"})
    clean = case()
    clean["defects"] = []
    dump(root / "e2e/pr-10.yaml", clean)
    db = Dataset(root)
    run = tmp_path / "run"
    pred = finding()
    pred["severity"] = "MUST-FIX"
    dump(run / "pr-10/r1/result.json", {"findings": [pred]})
    first = evaluate(db, run, tmp_path / "pending", suite="e2e")
    assert first["metrics"]["gate"]["unknown"] == 1
    assert first["metrics"]["clean_pending"] == 1
    audit = load(tmp_path / "pending/audit.json")
    audit["pr-10/r1"]["decisions"][0].update(
        verdict="NEW_VALID", rule="r", root_cause="new", severity="MUST-FIX", reason="Verified."
    )
    dump(tmp_path / "human.json", audit)
    reviewed = evaluate(db, run, tmp_path / "reviewed", suite="e2e", human=tmp_path / "human.json")
    metrics = reviewed["metrics"]
    assert metrics["gate"]["accuracy"] == 1
    assert metrics["gold_gate"]["counts"] == {"passed/blocked": 1}
    assert metrics["gold_clean_count"] == metrics["clean_new_valid"] == 1
    assert metrics["clean_count"] == 0


def test_import_natural_without_first_is_unavailable(tmp_path):
    root = tmp_path / "ds"
    root.mkdir()
    shutil.copytree(DATASETS / "vllm-ascend" / "rules", root / "rules")
    dump(root / "dataset.yaml", {"version": "v1"})
    dump(root / "e2e/pr-10.yaml", case())
    run = tmp_path / "run"
    dump(run / "pr-10/natural/result.json", {"findings": [finding()]})
    report = evaluate(Dataset(root), run, tmp_path / "out", suite="e2e")
    assert report["provisional"]
    assert report["records"][0]["status"] == "unavailable"
    counts = report["metrics"]["natural"]["rechecks"]["counts"]
    assert counts["unavailable"] == 2 and counts["unmapped"] == 0


def test_score_excludes_commit_format_by_confirmed_rule():
    from bench.metrics import without_commit_format

    metadata = {"id": "g1", "rule": "L1#commit-format", "severity": "MUST-FIX"}
    actual = finding("g2")
    records = [
        {
            "expected": [metadata, actual],
            "judgments": [
                {"verdict": "EXACT", "gold": "g1", "prediction": finding()},
                {"verdict": "NEW_VALID", "rule": "L1#commit-format", "prediction": finding("f2")},
                {"verdict": "FALSE_POSITIVE", "prediction": finding("f3")},
            ],
        }
    ]
    scores = without_commit_format(records)
    assert scores["gold"] == 1
    assert scores["confirmed"] == scores["new_valid"] == 0
    assert scores["precision"] == scores["recall"] == 0


def test_regrade_requires_same_inputs_and_seeded_history(tmp_path):
    from bench.evaluate import find_inputs
    from bench.replay import input_fingerprint

    root = tmp_path / "ds"
    shutil.copytree(DATASETS / "vllm-ascend" / "rules", root / "rules")
    dump(root / "dataset.yaml", {"version": "1.0.0"})
    c = case()
    path = root / "e2e/pr-10.yaml"
    dump(path, c)
    db = Dataset(root)
    for lane in ["seeded", "natural"]:
        selection = {c["id"]: ["r1", lane]}
        manifest = {
            "suite": "e2e",
            "dataset": "ds",
            "selection": selection,
            "version": "1.0.0",
            "corpus": db.fingerprint("e2e"),
            "inputs": input_fingerprint(db, "e2e", [c], selection),
        }
        dump(tmp_path / lane / "run.json", manifest)
    c["followup"]["updates"][0]["status"] = "open"
    dump(path, c)
    with pytest.raises(ValueError, match="Dataset or rules"):
        find_inputs(db, tmp_path / "seeded", "e2e")
    assert find_inputs(db, tmp_path / "seeded", "e2e", regrade=True)["regraded_from"]["version"] == "1.0.0"
    c["defects"][0]["description"] = "Corrected finding"
    dump(path, c)
    assert find_inputs(db, tmp_path / "natural", "e2e", regrade=True)["corpus"] == db.fingerprint("e2e")
    with pytest.raises(ValueError, match="Review inputs changed"):
        find_inputs(db, tmp_path / "seeded", "e2e", regrade=True)
    c["title"] = "Different input"
    dump(path, c)
    with pytest.raises(ValueError, match="Review inputs changed"):
        find_inputs(db, tmp_path / "natural", "e2e", regrade=True)


def test_external_import_counts_failed_status_without_result(tmp_path):
    root = tmp_path / "ds"
    shutil.copytree(DATASETS / "vllm-ascend" / "rules", root / "rules")
    dump(root / "dataset.yaml", {"version": "v1"})
    dump(root / "e2e/pr-10.yaml", case())
    dump(root / "e2e/pr-11.yaml", dict(case(), id="pr-11", pr_number=11))
    run = tmp_path / "run"
    dump(run / "pr-10/r1/result.json", {"findings": []})
    dump(run / "pr-10/r1/status.json", {"status": "completed"})
    dump(run / "pr-11/r1/status.json", {"status": "failed"})
    report = evaluate(Dataset(root), run, tmp_path / "out", suite="e2e")
    assert report["operations"]["runs"] == 2
    assert report["operations"]["completion"] == 0.5
    assert report["provisional"]


def test_standalone_rule_links_and_scope(tmp_path, monkeypatch):
    from bench.bundle import prepare_policy

    db = Dataset(DATASETS / "vllm-ascend")

    def checkout(repo, revision, dest):
        dest.mkdir(parents=True)
        (dest / "common").mkdir()
        (dest / "common/h2_registry.json").write_text("{}")

    monkeypatch.setattr("bench.bundle.checkout", checkout)
    dest = tmp_path / "rules"
    prepare_policy(
        db, {"domains": ["doc-quality"], "target_rule": "L2-doc-quality#upstream-rule"}, dest, tmp_path
    )
    assert (dest / "upstream/common/h2_registry.json").is_file()
    assert "msgstr" in (dest / "target.md").read_text()
    for rid, rule in db.rules.items():
        text = target_text(db, rid)
        if rule.domain == "rl":
            assert "in `checked`" not in text and "../../L0" not in text
        if rule.domain in ("triton", "tilelang"):
            assert "(../head/docs/" in text and "../../../../docs/" not in text


def test_published_dataset_audit_has_three_independent_reviews():
    from bench.validate import check_release

    db = Dataset(DATASETS / "vllm-ascend")
    counts = check_release(db)
    assert counts == {"selected": 100, "reserve": 44, "screened_out": 106}
    assert sum("followup" in c for c in db.cases("e2e").values()) == 50
