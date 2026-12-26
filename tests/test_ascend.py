"""Exercise the production planner, reviewers, reporter and validators without a model."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from bench.ascend import execute
from bench.bundle import Sources, prepare
from bench.corpus import DATASETS, ROOT, Dataset, dump, git, load
from bench.replay import run

PIN = "2fdcec757c9ff807020780fe0720b6ec6a23e7e1"


@pytest.fixture
def runtime(tmp_path):
    # Load only the trusted, immutable workflow. Local runs can point to a
    # separate checkout when the UT branch's history was not fetched.
    repo = Path(os.getenv("ASCEND_TEST_RUNTIME", ROOT))
    if subprocess.run(
        ["git", "-C", repo, "cat-file", "-e", PIN], check=False, stderr=subprocess.DEVNULL
    ).returncode:
        pytest.skip(
            "Fetch the frozen fixture branch or set ASCEND_TEST_RUNTIME to a checkout containing the pin"
        )
    runtime = tmp_path / "runtime"
    for path in (
        "AGENTS.md",
        ".github/workflows/scripts/ai_review.py",
        *(
            ".github/agent-review/prompts/" + name + ".md"
            for name in ("common_rules", "preprocessor", "lead", "reviewer", "reporter")
        ),
    ):
        (runtime / path).parent.mkdir(parents=True, exist_ok=True)
        (runtime / path).write_bytes(git(repo, "show", f"{PIN}:{path}"))
    return runtime


@pytest.fixture
def task(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q")

    def commit(value):
        (repo / "settings.txt").write_text(value + "\n")
        git(repo, "add", "settings.txt")
        git(
            repo,
            "-c",
            "user.name=Tester",
            "-c",
            "user.email=fixture@example.invalid",
            "-c",
            "commit.gpgSign=false",
            "commit",
            "-qm",
            "Change limit",
        )
        return git(repo, "rev-parse", "HEAD").decode().strip()

    base, head, fix = commit("10"), commit("-1"), commit("20")
    case = {
        "id": "offline",
        "title": "Adjust queue limit",
        "pr_number": 8,
        "paths": ["settings.txt"],
        "head_sha": head,
        "base_sha": base,
        "upstream_sha": base,
        "followup": {"head_sha": fix, "base_sha": base, "upstream_sha": base, "paths": ["settings.txt"]},
        "defects": [{"id": "secret expected answer"}],
    }
    return repo, case


# The CLI double receives the real workflow prompts and writes the three
# deliverables. The pinned implementation handles every validation and metric.
FAKE_DSH = r"""
import json, os, sys
from pathlib import Path

stage = Path.home()
read = lambda p: json.loads(p.read_text())
write = lambda p, obj: (stage / p).write_text(json.dumps(obj))
prompt = sys.stdin.read()
assert "secret expected answer" not in prompt
assert (Path.cwd() / "vllm-ascend/settings.txt").exists()
assert (Path.cwd() / "vllm/settings.txt").exists()
assert "GH_TOKEN" not in os.environ
assert not (Path.cwd() / "vllm-ascend/.git").exists()
print(os.environ["AI_REVIEW_KEY"], file=sys.stderr)
data = stage.parents[1] / "data"
manifest = read(data / "manifest.json")
if manifest["repository"].get("release_upstream_path"):
    assert (Path.cwd() / "vllm-release/settings.txt").read_text() == "10\n"
    assert "inspect `vllm-release/`" in (stage / "patch.yml").read_text()
r2 = manifest["review"]["round"] == 2
keys = manifest["interaction"]["pending_comment_keys"]
if stage.name == "preprocessor":
    group = dict(scope="limits", reason="changed limit", paths=["settings.txt"],
                 rules=["L0/general.md"], open_ended=True, finding_ids=["F001"] if r2 else [], comment_keys=keys)
    groups = [group]
    if manifest["review"]["title"] == "Check limits and policy":
        rule = next(e["path"] for e in manifest["knowledge_base"]["rule_index"] if e["path"].startswith("L1/"))
        groups.append(dict(group, scope="policy", open_ended=False, rules=[rule]))
    write("plan.json", dict(pr_intent="change limits", round_context="compare values", groups=groups,
                            focus_reply="Verified the queue limit"))
elif stage.name == "lead":
    note = dict(group_id="G1", handoffs=[], candidates=[], rechecks=[], feedback=[])
    if r2:
        assert (Path.cwd().parent / "last/vllm-ascend/settings.txt").read_text() == "-1\n"
        note["rechecks"] = [dict(id="F001", status="resolved", evidence="Value is now positive")]
        note["feedback"] = [dict(id=k, evidence="Fixed") for k in keys]
    else:
        note["candidates"] = [dict(id="C1", path="settings.txt", line=1, evidence="Negative limit")]
    write("reviewer-1.json", note)
    if read(stage / "lead.json")["mode"] == "coordinated":
        assert (stage / "reviewer-2.md").exists()
        write("reviewer-2.json", dict(note, group_id="G2", candidates=[]))
elif stage.name == "reporter":
    result = dict(summary="Reviewed", findings=[], updates=[], responses=[])
    if r2:
        result["updates"] = [dict(id="F001", status="resolved", evidence="Limit raised to 20")]
        result["responses"] = [dict(finding_id="F001", comment_key=k, body="Confirmed fixed") for k in keys]
    else:
        line = 17 if manifest["review"]["title"] == "Wrong anchor" else 1
        result["findings"] = [dict(title="Invalid limit", body="Negative value", path="settings.txt",
                                   line=line, severity="MUST-FIX", rule="general", source="G1/C1",
                                   suggestion="Set a positive limit")]
    write("result.json", result)
else:
    raise AssertionError(stage)
print(json.dumps(dict(type="status", phase="step_start", step=1)))
print(json.dumps(dict(type="status", phase="step_end", step=1, usage=dict(inputTokens=7, outputTokens=3, totalTokens=10))))
print(json.dumps(dict(type="final", reason=dict(kind="completed"), text="Done")))
"""


@pytest.fixture
def cli(tmp_path, monkeypatch):
    for name, body in {
        "dsh": FAKE_DSH,
        "difft": "print('Structural view')",
        "gh": "raise AssertionError('Unexpected GitHub operation')",
    }.items():
        program = tmp_path / name
        program.write_text(f"#!{sys.executable}\n" + body)
        program.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("AI_REVIEW_API", "https://gateway.invalid")
    monkeypatch.setenv("AI_REVIEW_KEY", "sensitive-local-test-key")
    monkeypatch.setenv("AI_REVIEW_CODE_SEARCH", "none")
    monkeypatch.setenv("GH_TOKEN", "do not pass to reviewers")


def test_two_rounds(tmp_path, runtime, task, cli):
    repo, case = task
    db = Dataset(DATASETS / "vllm-ascend")
    sources = Sources(repo=repo, upstream=repo)
    history = None
    for number in (1, 2):
        bundle, out = tmp_path / f"bundle{number}", tmp_path / f"out{number}"
        prepare(db, "e2e", case, sources, bundle, round_no=number, history=history)
        execute(bundle, out, runtime=runtime, repo=repo, model="fixture-model")
        logs = out / "ascend"
        result = load(out / "result.json")
        assert result["usage"]["total"] == 30 and result["usage"]["complete"]
        assert result["diagnostics"]["mode"] == "direct"
        for stage in ("preprocessor", "lead", "reporter"):
            path = logs / "agents" / stage
            assert "fixture-model" in (path / "patch.yml").read_text()
            assert "sensitive-local-test-key" not in (path / "stderr.log").read_text()
            assert "secret expected answer" not in (path / "prompt.md").read_text()
            assert (path / "events.jsonl").is_file()
        assert not (logs / "data/knowledge_base").exists()
        if number == 1:
            assert result["findings"] == [
                {
                    "id": "F001",
                    "description": "Invalid limit",
                    "evidence": "Negative value",
                    "path": "settings.txt",
                    "line": 1,
                    "rule": "general",
                    "severity": "MUST-FIX",
                    "suggestion": "Set a positive limit",
                }
            ]
            history = {
                "findings": result["findings"],
                "comments": [
                    {"id": "C1", "finding_id": "F001", "body": "Is 20 enough?", "author": "contributor"}
                ],
            }
        else:
            assert result["updates"] == [{"id": "F001", "status": "resolved", "reason": "Limit raised to 20"}]
            assert load(logs / "result.json")["responses"][0]["comment_key"] == "review:C1"
            assert load(logs / "data/manifest.json")["comparison"]["strategy"] == "direct"
            assert (logs / "data/round/raw.diff").read_bytes() == (bundle / "changes.diff").read_bytes()
    assert git(repo, "status", "--porcelain") == b""


def test_invalid_reporter_anchor_preserves_logs(tmp_path, runtime, task, cli):
    repo, case = task
    case["title"] = "Wrong anchor"
    bundle, out = tmp_path / "bundle", tmp_path / "out"
    prepare(Dataset(DATASETS / "vllm-ascend"), "e2e", case, Sources(repo, repo), bundle)
    with pytest.raises(ValueError, match="not a changed RIGHT line"):
        execute(bundle, out, runtime=runtime, repo=repo, model="fixture-model")
    assert (out / "ascend/agents/reporter/result.json").is_file()
    assert not (out / "result.json").exists()


def test_ascend_needs_full_policy(tmp_path):
    dump(tmp_path / "input.json", {"suite": "ut"})
    with pytest.raises(ValueError, match="E2E"):
        execute(tmp_path, tmp_path, runtime=tmp_path, repo=tmp_path)


def test_unchanged_followup_reuses_coverage(tmp_path, runtime, task, cli):
    repo, case = task
    case["followup"]["head_sha"] = case["head_sha"]
    bundle, out = tmp_path / "same", tmp_path / "out"
    prepare(
        Dataset(DATASETS / "vllm-ascend"),
        "e2e",
        case,
        Sources(repo, repo),
        bundle,
        round_no=2,
        history={"findings": [], "comments": []},
    )
    execute(bundle, out, runtime=runtime, repo=repo)
    result = load(out / "result.json")
    assert result["findings"] == result["updates"] == []
    assert result["diagnostics"]["mode"] == "empty"
    assert result["usage"]["total"] == 0
    assert not (out / "ascend/agents/preprocessor/events.jsonl").exists()


def test_rebased_followup_marks_unavailable_previous_upstream(tmp_path, runtime, task, cli):
    repo, case = task
    case["followup"].update(base_sha=case["head_sha"], upstream_sha=case["head_sha"], title="Update limit")
    history = {
        "findings": [
            {
                "id": "F001",
                "path": "settings.txt",
                "line": 1,
                "description": "Invalid limit",
                "evidence": "Value is negative",
                "suggestion": "Set a positive limit",
                "severity": "MUST-FIX",
                "rule": "general",
            }
        ],
        "comments": [],
    }
    bundle, out = tmp_path / "rebased", tmp_path / "out"
    prepare(
        Dataset(DATASETS / "vllm-ascend"),
        "e2e",
        case,
        Sources(repo, repo),
        bundle,
        round_no=2,
        history=history,
    )
    execute(bundle, out, runtime=runtime, repo=repo, model="fixture-model")
    data = out / "ascend/data"
    manifest = load(data / "manifest.json")
    assert manifest["comparison"]["strategy"] == "baseline_changed"
    assert manifest["comparison"]["pr_text_changed"]
    assert manifest["repository"]["last_upstream_path"] is None
    assert manifest["context_gaps"] and not (bundle / "sources/last/vllm").exists()
    assert (data / "baseline/previous_pr.diff").read_bytes() == (bundle / "previous.diff").read_bytes()


def test_general_focus_with_coordinated_reviewers(tmp_path, runtime, task, cli):
    repo, case = task
    case["title"] = "Check limits and policy"
    bundle, out = tmp_path / "multiple", tmp_path / "out"
    history = {"findings": [], "comments": [{"id": "C7", "body": "Recheck the limit", "author": "operator"}]}
    prepare(Dataset(DATASETS / "vllm-ascend"), "e2e", case, Sources(repo, repo), bundle, history=history)
    execute(bundle, out, runtime=runtime, repo=repo, model="fixture-model")
    logs = out / "ascend"
    result = load(out / "result.json")
    assert result["diagnostics"]["mode"] == "coordinated"
    assert result["diagnostics"]["groups"] == 2
    assert "Recheck the limit" in (logs / "agents/preprocessor/prompt.md").read_text()
    assert load(logs / "scope-reply.json") == {"focus": "Verified the queue limit"}
    assert (logs / "agents/lead/reviewer-2.json").exists()


def test_compatibility_release_in_workspace_and_manifest(tmp_path, runtime, task, cli):
    repo, case = task
    case["release_sha"] = case["base_sha"]
    bundle, out = tmp_path / "bundle", tmp_path / "out"
    prepare(Dataset(DATASETS / "vllm-ascend"), "e2e", case, Sources(repo, repo), bundle)
    execute(bundle, out, runtime=runtime, repo=repo, model="fixture-model")
    manifest = load(out / "ascend/data/manifest.json")
    assert manifest["snapshots"]["release"] == case["release_sha"]
    assert Path(manifest["repository"]["release_upstream_path"]) == bundle / "sources/head/vllm-release"
    assert (bundle / "sources/head/vllm-release/settings.txt").read_text() == "10\n"


def test_run_freezes_dirty_runtime_once(tmp_path, monkeypatch):
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    git(runtime, "init", "-q")
    paths = [
        "AGENTS.md",
        ".github/workflows/scripts/ai_review.py",
        ".github/agent-review/prompts/common_rules.md",
    ]
    for name in paths:
        path = runtime / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("committed")
    git(runtime, "add", ".")
    git(
        runtime,
        "-c",
        "user.name=Tester",
        "-c",
        "user.email=test@example.invalid",
        "-c",
        "commit.gpgSign=false",
        "commit",
        "-qm",
        "Runtime",
    )
    head = git(runtime, "rev-parse", "HEAD").decode().strip()
    (runtime / paths[1]).write_text("dirty script")
    (runtime / paths[2]).write_text("dirty prompt")
    seen = []

    def prepare_stub(db, suite, case, sources, bundle, **kwargs):
        pass

    def execute_stub(bundle, output, *, runtime, repo, model):
        seen.append([(runtime / name).read_text() for name in paths])
        (tmp_path / "runtime" / paths[1]).write_text("changed after run started")
        dump(output / "result.json", {"findings": []})

    class DB:
        root = Path("dataset")
        config = {"version": "v1"}
        lock = {}

        def fingerprint(self, suite):
            return "fingerprint"

    monkeypatch.setattr("bench.replay.prepare", prepare_stub)
    monkeypatch.setattr("bench.ascend.execute", execute_stub)
    out = tmp_path / "run"
    run(DB(), "e2e", [{"id": "one"}, {"id": "two"}], Sources(), out, adapter="ascend", runtime=runtime)
    manifest = load(out / "run.json")
    assert manifest["runtime"] == head
    assert set(manifest["runtime_content"]["files"]) == set(paths)
    assert len(manifest["runtime_content"]["sha256"]) == 64
    assert seen == [["committed", "dirty script", "dirty prompt"]] * 2
