"""Exercise the CLI process boundary without sending a request to a model."""

import json
import shlex
import subprocess
import sys

import pytest

from bench.adjudication import validate_result
from bench.corpus import dump, load
from bench.engines import execute

FINDING = {
    "id": "F001",
    "path": "core.py",
    "line": 5,
    "description": "Missing upper bound",
    "evidence": "The last entry is addressed past the end of the list.",
    "suggestion": None,
    "severity": "SHOULD-FIX",
    "rule": "L1#example",
}


@pytest.fixture
def case(tmp_path, monkeypatch):
    for name in ("DEEPSEEK_API_KEY", "AI_REVIEW_API", "AI_REVIEW_KEY", "AI_REVIEW_MODEL"):
        monkeypatch.delenv(name, raising=False)
    bundle = tmp_path / "review bundle"
    output = tmp_path / "run outputs"
    dump(
        bundle / "input.json",
        {
            "id": "ut-a",
            "suite": "ut",
            "round": 1,
            "target_rule": "L1#example",
            "clause": "1.1",
            "paths": ["core.py"],
            "pr": {"title": "Untrusted PR text"},
        },
    )
    dump(bundle / "history.json", {"findings": [], "comments": []})
    (bundle / "diff.patch").write_text("diff --git a/core.py b/core.py\n")
    # No real CLI can be selected even when the machine has a reviewer installed.
    monkeypatch.setenv("PATH", str(tmp_path))
    return bundle, output


def cli(root, name, script):
    exe = root / name
    exe.write_text(
        f"#!{sys.executable}\nimport json, os, sys\nfrom pathlib import Path\n"
        "args = sys.argv[1:]\n"
        "assert Path('input.json').is_file()\n"
        "def opt(name): return args[args.index(name) + 1]\n"
        "def emit(**item): print(json.dumps(item))\n" + script,
        encoding="utf-8",
    )
    exe.chmod(0o755)
    return exe


def test_codex_reads_stdin_and_uses_the_last_message(case, tmp_path):
    bundle, output = case
    cli(
        tmp_path,
        "codex",
        """
assert args[0] == 'exec' and args[-1] == '-'
assert opt('--model') == 'example-model' and opt('--sandbox') == 'read-only'
assert '--ephemeral' in args and '--skip-git-repo-check' in args and '--json' in args
schema = json.loads(Path(opt('--output-schema')).read_text())
assert set(schema['required']) == {'findings', 'updates'}
assert schema['properties']['findings']['items']['additionalProperties'] is False
prompt = sys.stdin.read()
assert 'rules/target.md' in prompt and 'clause' in prompt and 'input.json' in prompt
assert 'Untrusted PR text' not in prompt and 'previous.diff' not in prompt
emit(type='item.completed', item={'text': 'Intermediate progress'})
emit(type='turn.completed', usage={'input_tokens': 101, 'cached_input_tokens': 80, 'output_tokens': 10})
print('native diagnostics', file=sys.stderr)
"""
        + f"Path(opt('--output-last-message')).write_text(json.dumps(dict(findings=[{FINDING!r}], updates=[])))\n",
    )
    execute("codex", bundle, output, model="example-model")
    result = load(output / "result.json")
    validate_result(result)
    assert result["findings"] == [FINDING]
    assert result["usage"] == {
        "input": 21,
        "output": 10,
        "cache_read": 80,
        "cache_write": 0,
        "total": 111,
        "complete": True,
    }
    assert "native diagnostics" in (output / "codex/stderr.log").read_text()
    assert "Intermediate progress" in (output / "codex/events.jsonl").read_text()


def test_dsh_gateway_rechecks_prior_ids_and_aggregates_steps(case, tmp_path, monkeypatch):
    bundle, output = case
    dump(bundle / "input.json", {"target_rule": None, "round": 2, "suite": "e2e"})
    dump(bundle / "history.json", {"findings": [FINDING], "comments": []})
    monkeypatch.setenv("AI_REVIEW_API", "https://example.invalid/v1")
    monkeypatch.setenv("AI_REVIEW_KEY", "simulated-gateway-credential")
    monkeypatch.setenv("AI_REVIEW_MODEL", "fallback")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "unused-official-credential")
    cli(
        tmp_path,
        "dsh",
        """
assert opt('--permission-mode') == 'read-only' and opt('--approval-policy') == 'never'
assert opt('--profile') == 'headless' and args[-2:] == ['--json', '-']
prompt = sys.stdin.read()
assert 'history.json' in prompt and 'changes.diff' in prompt and 'previous.diff' in prompt
assert 'rules/L0' in prompt and 'rules/target.md' not in prompt
patch = {p['id']: p for p in json.loads(Path(opt('--patch')).read_text())}
assert patch['agent-default-model']['config']['model'] == 'override'
gateway = patch['llm-pi-ai']['config']['providers']['ai-review-gateway']
assert gateway['baseURL'] == 'https://example.invalid/v1'
assert os.environ[gateway['apiKeyEnv']] == 'simulated-gateway-credential'
assert os.environ['DEEPSEEK_API_KEY'] != 'unused-official-credential'
assert patch['tool-subagent']['disabled'] and patch['tool-web']['disabled']
emit(type='session', sessionId='seeded')
emit(type='status', phase='step_end', usage=dict(inputTokens=10, outputTokens=3,
                                                cacheReadTokens=9, cacheWriteTokens=4, totalTokens=26))
emit(type='status', phase='step_end', usage=dict(inputTokens=7, outputTokens=5, totalTokens=12))
prior = json.loads(Path('history.json').read_text())['findings'][0]
update = dict(id=prior['id'], status='resolved', reason='The head checks the upper bound.')
emit(type='final', reason={'kind':'completed'}, text=json.dumps(dict(findings=[], updates=[update])))
""",
    )
    execute("dsh", bundle, output, model="override")
    result = load(output / "result.json")
    validate_result(result)
    assert result["updates"][0]["id"] == FINDING["id"]
    assert result["usage"] == {
        "input": 17,
        "output": 8,
        "cache_read": 9,
        "cache_write": 4,
        "total": 38,
        "complete": True,
    }
    assert "simulated-gateway-credential" not in (output / "dsh/patch.yml").read_text()


def test_dsh_official_profile_leaves_missing_usage_unknown(case, tmp_path, monkeypatch):
    bundle, output = case
    monkeypatch.setenv("DEEPSEEK_API_KEY", "simulated-official-credential")
    cli(
        tmp_path,
        "dsh",
        """
patch = {p['id']: p for p in json.loads(Path(opt('--patch')).read_text())}
assert 'llm-pi-ai' not in patch
assert patch['agent-default-model']['config'] == dict(provider='deepseek-official', model='deepseek-flash')
assert os.environ['DEEPSEEK_API_KEY'] == 'simulated-official-credential'
emit(type='status', phase='step_end')
emit(type='final', reason={'kind':'completed'}, text=json.dumps(dict(findings=[], updates=[])))
""",
    )
    execute("dsh", bundle, output, model="deepseek-flash")
    assert load(output / "result.json")["usage"] == {"complete": False}


@pytest.mark.parametrize(
    "event, message",
    [
        ({"type": "session"}, "Missing terminal"),
        ({"type": "final", "reason": {"kind": "max_steps"}, "text": "{}"}, "max_steps"),
    ],
)
def test_dsh_rejects_incomplete_turn_even_on_zero_exit(case, tmp_path, monkeypatch, event, message):
    bundle, output = case
    monkeypatch.setenv("DEEPSEEK_API_KEY", "fake-key-for-local-test")
    cli(tmp_path, "dsh", f"print({json.dumps(event)!r})\n")
    with pytest.raises(RuntimeError, match=message):
        execute("dsh", bundle, output)
    assert not (output / "result.json").exists()
    assert (output / "dsh/events.jsonl").is_file()


def test_custom_command_uses_absolute_files_and_quoted_arguments(case, tmp_path):
    bundle, output = case
    exe = cli(
        tmp_path,
        "review tool",
        """
assert args == ['argument with spaces', '$HOME']
assert os.environ['BENCH_MODEL'] == 'custom-model'
src, dest = [Path(os.environ[k]) for k in ('BENCH_INPUT','BENCH_RESULT')]
assert src.is_absolute() and src.parent == Path.cwd() and dest.is_absolute()
print('agent progress')
dest.write_text(json.dumps(dict(findings=[], updates=[], diagnostics=json.loads(src.read_text())['id'])))
""",
    )
    execute(
        "custom",
        bundle,
        output,
        model="custom-model",
        command=shlex.join([str(exe), "argument with spaces", "$HOME"]),
    )
    assert load(output / "result.json") == {"findings": [], "updates": [], "diagnostics": "ut-a"}
    assert (output / "custom/stdout.log").read_text().strip() == "agent progress"


def test_failed_custom_process_does_not_publish_partial_answer(case, tmp_path):
    bundle, output = case
    exe = cli(
        tmp_path,
        "review",
        """
Path(os.environ['BENCH_RESULT']).write_text('{}')
print('unavailable endpoint', file=sys.stderr)
sys.exit(7)
""",
    )
    with pytest.raises(subprocess.CalledProcessError) as exc:
        execute("custom", bundle, output, command=shlex.quote(str(exe)))
    assert exc.value.returncode == 7
    assert not (output / "result.json").exists()
    assert "unavailable endpoint" in (output / "custom/stderr.log").read_text()


def test_dsh_scrubs_gateway_credentials_even_on_failure(case, tmp_path, monkeypatch):
    bundle, output = case
    monkeypatch.setenv("AI_REVIEW_API", "https://example.invalid/v1")
    monkeypatch.setenv("AI_REVIEW_KEY", "simulated-gateway-credential")
    monkeypatch.setenv("AI_REVIEW_MODEL", "configured-model")
    cli(
        tmp_path,
        "dsh",
        """
patch = {p['id']: p for p in json.loads(Path(opt('--patch')).read_text())}
assert patch['agent-default-model']['config']['model'] == 'configured-model'
emit(type='error', message=os.environ['AI_REVIEW_KEY'])
print('provider rejected key', os.environ['AI_REVIEW_KEY'], file=sys.stderr)
print('request failed', file=sys.stderr)
sys.exit(1)
""",
    )
    with pytest.raises(subprocess.CalledProcessError):
        execute("dsh", bundle, output)
    logs = output / "dsh"
    assert "simulated-gateway-credential" not in (logs / "stderr.log").read_text()
    assert "request failed" in (logs / "stderr.log").read_text()
    assert "simulated-gateway-credential" not in (logs / "events.jsonl").read_text()
    assert not (output / "result.json").exists()


def test_codex_failed_turn_rejects_a_written_answer(case, tmp_path):
    bundle, output = case
    cli(
        tmp_path,
        "codex",
        """
Path(opt('--output-last-message')).write_text(json.dumps(dict(findings=[], updates=[])))
emit(type='turn.failed', error={'message':'rate limit'})
""",
    )
    with pytest.raises(RuntimeError, match="Codex turn failed"):
        execute("codex", bundle, output)
    assert not (output / "result.json").exists()
    assert "rate limit" in (output / "codex/events.jsonl").read_text()
