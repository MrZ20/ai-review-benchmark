"""Hermetic regressions for replay provenance, follow-up seeding and failures."""

from __future__ import annotations

import hashlib
import json
import os
import py_compile
import subprocess
from pathlib import Path

import pytest

from bench import runner
from bench.schema import BenchmarkCase, FollowupRound, GroundTruthFinding, save_case
from bench.validate_dataset import main as validate_main, validate_case


FAKE_RUNTIME = '''\
from dataclasses import dataclass, field
import json
import yaml
MAX_DIFF_CHARS = 80000
ROUND_TIMEOUT_SECONDS = 600
@dataclass
class Finding:
    id: str
    path: str
    line: int | None
    severity: str
    rule: str
    body: str
    head: str = ""
    status: str = "open"
    evidence: str = ""
@dataclass
class State:
    status: str = "pending"
    base: str = ""
    head: str = ""
    round: int = 0
    total: int = 0
    findings: list = field(default_factory=list)
    coverage_complete: bool = True
    requires_human: bool = False
    message: str = ""
    def decide(self):
        self.status = "incomplete" if not self.coverage_complete else (
            "blocked" if any(f.severity == "MUST-FIX" and f.status == "open" for f in self.findings) else "passed"
        )
def resolve_domains(registry, files):
    return yaml.safe_load(registry)["domains"]
def build_prompt(workspace, request):
    rules = (workspace / ".github/agent-review/instructions.md").read_text()
    return rules + json.dumps(request, sort_keys=True)
def parse_result(output, findings):
    result = json.loads(output)
    for key in ("summary", "coverage_complete", "requires_human", "findings", "updates"):
        result[key]
    return result
def merge_findings(state, result):
    for update in result["updates"]:
        for finding in state.findings:
            if finding.id == update["id"]:
                finding.status = update["status"]
    for data in result["findings"]:
        state.findings.append(Finding(id=f"F{len(state.findings)+1:03d}", head=state.head, **data))
def run_agent(workspace, request):
    raise RuntimeError("fake runtime has no model service")
'''


@pytest.fixture()
def replay_fixture(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()

    def git(*args):
        return subprocess.check_output(["git", "-C", str(repo), *args], text=True).strip()

    git("init", "-q", "-b", "main")
    git("config", "user.name", "Benchmark regression")
    git("config", "user.email", "test@example.invalid")
    git("config", "commit.gpgsign", "false")
    path = repo / "model.py"
    path.write_text("def run(x):\n    return x\n")
    git("add", ".")
    git("commit", "-qm", "base")
    base = git("rev-parse", "HEAD")
    path.write_text("def run(x):\n    return x.item()\n")
    git("commit", "-qam", "bug")
    head = git("rev-parse", "HEAD")
    path.write_text("def run(x):\n    return x.sum()\n")
    git("commit", "-qam", "fix")
    fixed = git("rev-parse", "HEAD")

    # A separate, non-git KB checkout models the pinned runtime distribution.
    kb = tmp_path / "runtime"
    (kb / ".github/agent-review").mkdir(parents=True)
    (kb / ".github/agent-review/instructions.md").write_text("Review changed source.\n")
    (kb / ".github/agent-review/domains.yaml").write_text("domains:\n  - name: model-execution\n")
    script = kb / ".github/workflows/scripts/ai_review.py"
    script.parent.mkdir(parents=True)
    script.write_text(FAKE_RUNTIME)
    case = BenchmarkCase(
        case_id="pr-test", pr_number=1, pr_title="test", pr_url="https://example.invalid/1",
        source_type="review_caught", primary_domain="model-execution",
        expected_domains=["model-execution"], base_sha=base, head_sha=head,
        expected_verdict="blocked", ground_truth_findings=[make_gt("GT-1")],
        followup_round=FollowupRound(
            head_sha=fixed, developer_reply="Fixed the device synchronization.",
            expected_updates={"GT-1": "resolved"}, expected_verdict="passed",
        ),
    )
    cases = tmp_path / "cases"
    save_case(case, cases / "pr-test.yaml")
    return repo, kb, case, cases, tmp_path / "out"


def make_gt(gt_id, *, static=True, severity="MUST-FIX"):
    return GroundTruthFinding(
        gt_id=gt_id, path="model.py", line_range=[2, 2], severity=severity,
        rule="general", category="correctness", summary="Unwanted device synchronization.",
        expected_fix="Keep the value on device.", statically_decidable=static,
        static_decidability_reason="The call appears in the supplied source.", evidence_ref="fixture",
    )


def cli_args(fixture, *extra):
    repo, kb, _case, cases, out = fixture
    return ["--repo", str(repo), "--kb-repo", str(kb), "--cases-dir", str(cases),
            "--out-dir", str(out), "--engine", "mock", "--no-fetch", *extra]


def test_schema_distinguishes_protocol_controls_and_followup_statuses(replay_fixture):
    _repo, _kb, case, _cases, _out = replay_fixture
    case.followup_round.expected_updates = {}
    assert any("missing expected update" in error for error in case.validate())
    case.followup_round.expected_updates = {"GT-1": "open"}
    assert any("remain open" in error for error in case.validate())
    case.ground_truth_findings[0].statically_decidable = False
    case.expected_verdict = "passed"
    assert case.validate() == []  # An out-of-input historical finding cannot block.
    case.ground_truth_findings[0].statically_decidable = True
    case.scoring_scope = "protocol_only"
    assert any("protocol_only" in error for error in case.validate())
    case.scoring_scope = "full"
    case.source_type = "clean_control"
    case.ground_truth_findings[0].severity = "SHOULD-FIX"
    assert any("clean_control" in error for error in case.validate())
    case.source_type = "nonblocking_control"
    assert case.validate() == []


def test_seeded_mock_filters_external_gt_before_assigning_ids(replay_fixture):
    repo, kb, case, _cases, _out = replay_fixture
    case.ground_truth_findings.insert(0, make_gt("EXTERNAL", static=False))
    case.followup_round.expected_updates["EXTERNAL"] = "open"
    result = runner.run_case(runner.load_ai_review_module(kb), repo, case, "mock", "", "perfect", kb, 30, fetch_missing=False)
    followup = result["followup"]
    assert followup["seeded_id_map"] == {"F001": "GT-1"}
    assert [f["id"] for f in followup["input_findings"]] == ["F001"]
    assert followup["input_findings"][0]["status"] == "open"
    assert followup["parsed"]["updates"][0]["status"] == "resolved"
    assert followup["final_state"]["status"] == "passed"


def test_natural_followup_preserves_pre_execution_findings(replay_fixture):
    repo, kb, case, _cases, _out = replay_fixture
    result = runner.run_case(runner.load_ai_review_module(kb), repo, case, "mock", "", "perfect", kb, 30,
                             seeded_followup=False, fetch_missing=False)
    followup = result["followup"]
    assert followup["seeded_id_map"] == {}
    assert followup["input_findings"][0]["body"]
    assert followup["input_findings"][0]["status"] == "open"
    assert followup["final_state"]["findings"][0]["status"] == "resolved"


@pytest.mark.parametrize("failure_round", [1, 2])
@pytest.mark.parametrize("failure_type", ["runtime", "parse"])
def test_cli_returns_failure_for_errors_in_either_round(replay_fixture, monkeypatch, failure_round, failure_type):
    original = runner._run_mock
    calls = 0

    def faulty(*args):
        nonlocal calls
        calls += 1
        if calls == failure_round:
            if failure_type == "runtime":
                raise RuntimeError("simulated service failure")
            return "not valid JSON"
        return original(*args)

    monkeypatch.setattr(runner, "_run_mock", faulty)
    assert runner.main(cli_args(replay_fixture)) == 1
    result = json.loads((replay_fixture[-1] / "pr-test.json").read_text())
    affected = result["round1" if failure_round == 1 else "followup"]
    assert affected[f"{failure_type}_error"]


def test_replay_records_hashes_and_resumes_only_successful_matching_results(replay_fixture, monkeypatch, capsys):
    assert runner.main(cli_args(replay_fixture)) == 0
    repo, kb, _case, cases, out = replay_fixture
    result = json.loads((out / "pr-test.json").read_text())
    meta = json.loads((out / "run_meta.json").read_text())
    assert meta["dataset_sha256"] == runner.dataset_sha256(cases)
    assert meta["kb_sha256"] == runner.knowledge_base_sha256(kb)
    assert meta["valid_rules"] == ["general"]
    assert result["provenance"]["run_fingerprint"] == meta["run_fingerprint"]
    assert result["provenance"]["run_id"].startswith("pr-test:run1:")
    assert len(result["round1"]["prompt_sha256"]) == 64
    assert result["round1"]["diff_sha256"] == hashlib.sha256(
        runner.unified_diff(repo, result["round1"]["base_sha"], result["round1"]["head_sha"]).encode()
    ).hexdigest()
    monkeypatch.setattr(runner, "run_case", lambda **kwargs: pytest.fail("matching cache should be reused"))
    assert runner.main(cli_args(replay_fixture, "--resume")) == 0
    assert "verified cache" in capsys.readouterr().out


@pytest.mark.parametrize("changed", ["dataset", "kb", "runtime", "mode", "legacy"])
def test_resume_rejects_semantically_different_or_unfingerprinted_cache(replay_fixture, changed, capsys):
    assert runner.main(cli_args(replay_fixture)) == 0
    _repo, kb, _case, cases, out = replay_fixture
    meta_before = (out / "run_meta.json").read_bytes()
    extra = []
    if changed == "dataset":
        path = cases / "pr-test.yaml"
        path.write_text(path.read_text() + "\n# adjudication changed\n")
    elif changed == "kb":
        (kb / ".github/agent-review/extra.md").write_text("Additional review contract")
    elif changed == "runtime":
        path = kb / ".github/workflows/scripts/ai_review.py"
        path.write_text(path.read_text() + "\n# runtime revision\n")
    elif changed == "mode":
        extra = ["--natural-followup"]
    else:
        path = out / "pr-test.json"
        previous = json.loads(path.read_text())
        previous.pop("provenance")
        path.write_text(json.dumps(previous))
    assert runner.main(cli_args(replay_fixture, "--resume", *extra)) == 1
    assert "Refusing --resume" in capsys.readouterr().err
    assert (out / "run_meta.json").read_bytes() == meta_before


def test_resume_retries_failed_matching_cache(replay_fixture, monkeypatch):
    original = runner._run_mock
    monkeypatch.setattr(runner, "_run_mock", lambda *args: "invalid JSON")
    assert runner.main(cli_args(replay_fixture)) == 1
    monkeypatch.setattr(runner, "_run_mock", original)
    assert runner.main(cli_args(replay_fixture, "--resume")) == 0
    result = json.loads((replay_fixture[-1] / "pr-test.json").read_text())
    assert result["round1"]["parse_error"] is None


def test_validator_uses_external_kb_and_checks_secondary_anchors(replay_fixture):
    repo, kb, case, cases, _out = replay_fixture
    assert not (repo / ".github/agent-review").exists()
    assert validate_main(["--repo", str(repo), "--kb-repo", str(kb), "--cases-dir", str(cases)]) == 0
    case.ground_truth_findings[0].secondary_line_ranges = [[20, 21]]
    errors, _warnings = validate_case(case, repo, runner.load_ai_review_module(kb), {"general"}, kb_source_repo=kb)
    assert any("secondary_line_ranges[0]" in error and "exceeds" in error for error in errors)
    case.ground_truth_findings[0].secondary_line_ranges = [[True, 1]]
    assert any("secondary_line_ranges" in error for error in case.validate())


def test_unsupported_production_api_gives_actionable_error(replay_fixture):
    _repo, kb, _case, _cases, _out = replay_fixture
    script = kb / ".github/workflows/scripts/ai_review.py"
    script.write_text(FAKE_RUNTIME.replace("MAX_DIFF_CHARS = 80000", "NEW_INTERFACE = True"))
    with pytest.raises(RuntimeError, match="Unsupported ai_review.py API.*MAX_DIFF_CHARS"):
        runner.load_ai_review_module(kb)


def test_runtime_loading_ignores_stale_same_size_bytecode(replay_fixture):
    _repo, kb, _case, _cases, _out = replay_fixture
    script = kb / ".github/workflows/scripts/ai_review.py"
    original = script.stat()
    py_compile.compile(str(script), doraise=True)
    script.write_text(FAKE_RUNTIME.replace("MAX_DIFF_CHARS = 80000", "MAX_DIFF_CHARS = 70000"))
    os.utime(script, ns=(original.st_atime_ns, original.st_mtime_ns))
    assert runner.load_ai_review_module(kb).MAX_DIFF_CHARS == 70000


def test_real_replay_requires_only_external_rules_referenced_by_active_checklist(replay_fixture, monkeypatch, capsys):
    _repo, kb, case, cases, _out = replay_fixture
    case.expected_domains = ["doc-quality"]
    save_case(case, cases / "pr-test.yaml")
    (kb / ".github/agent-review/domains.yaml").write_text("domains:\n  - name: doc-quality\n")
    checklist = kb / ".github/agent-review/L2/doc-quality/checklist.md"
    checklist.parent.mkdir(parents=True)
    required_text = "Read upstream/common/h2_registry.json and its registered standards.\n"
    checklist.write_text(required_text)
    calls = []

    def fake_model(workspace, prompt, command, timeout):
        calls.append(prompt)
        return json.dumps({"summary": "Reviewed", "coverage_complete": True, "requires_human": False,
                           "findings": [], "updates": []})

    monkeypatch.setattr(runner, "_run_custom_cmd", fake_model)
    real_args = cli_args(replay_fixture, "--engine", "cmd", "--cmd", "unused-test-command")
    assert runner.main(real_args) == 1
    assert "Missing external doc-quality registry" in capsys.readouterr().err
    assert not calls  # Missing rules stop execution before any model request.

    # Mock does not assert completeness of externally provided rules.
    assert runner.main(cli_args(replay_fixture)) == 0
    # An unrelated active domain is unaffected by an unused checklist.
    runner.validate_runtime_dependencies(kb, ["ci"], "cmd")

    # A custom KB with local documentation rules does not need this pack.
    checklist.write_text("Review local documentation rules.\n")
    assert runner.main(real_args) == 0
    assert len(calls) == 2

    checklist.write_text(required_text)
    registry = checklist.parent / "upstream/common/h2_registry.json"
    registry.parent.mkdir(parents=True)
    registry.write_text('{"dimensions": []}')
    assert runner.main(real_args) == 0
    assert len(calls) == 4
    registry.write_text("corrupt JSON")
    assert runner.main(real_args) == 1
    assert len(calls) == 4
