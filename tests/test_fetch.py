"""Snapshot acquisition uses local Git repositories; no network is required."""

from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

import bench.fetch as acquisition
from bench.bundle import Sources, checkout


def git(repo: Path, *args: str) -> str:
    return subprocess.check_output(["git", "-C", str(repo), *args], text=True).strip()


def make_repo(path: Path, prefix: str) -> list[str]:
    path.mkdir()
    git(path, "init", "-q")
    git(path, "config", "user.name", "Test")
    git(path, "config", "user.email", "test@example.invalid")
    git(path, "config", "commit.gpgsign", "false")
    revisions = []
    for index in range(4):
        (path / "content.txt").write_text(f"{prefix} {index}\n")
        git(path, "add", "content.txt")
        git(path, "commit", "-qm", f"revision {index}")
        revisions.append(git(path, "rev-parse", "HEAD"))
    return revisions


def test_ut_fetches_from_local_checkout_and_reuses_snapshots(tmp_path, monkeypatch):
    original = tmp_path / "original"
    base, head, upstream, ignored = make_repo(original, "ut")
    db = SimpleNamespace(
        config={
            "repository": "owner/source",
            "ut": {
                "source_sha": ignored,
                "repository": "MrZ20/ai-review-benchmark",
                "base_sha": base,
                "upstream_sha": upstream,
            },
            "upstream": "vllm-project/vllm",
        }
    )
    sources = Sources(repo=original, fixtures=tmp_path / "fixtures", upstream=tmp_path / "upstream")
    monkeypatch.setattr(acquisition, "_remote_url", lambda _: pytest.fail("unexpected network access"))
    result = acquisition.fetch(db, "ut", [{"head_sha": head}], sources)
    assert result["targets"]["repo"]["already_present"] == [ignored]
    assert result["targets"]["fixtures"]["fetched_local"] == [base, head]
    assert result["targets"]["upstream"]["fetched_local"] == [upstream]
    assert git(sources.fixtures, "rev-parse", "--is-bare-repository") == "true"
    assert git(sources.fixtures, "show", f"{head}:content.txt") == "ut 1"
    assert git(sources.fixtures, "for-each-ref") == ""
    assert not (sources.fixtures / "FETCH_HEAD").exists()
    assert not acquisition._present(sources.fixtures, [ignored])

    checkout(sources.fixtures, head, tmp_path / "materialized")
    assert (tmp_path / "materialized/content.txt").read_text() == "ut 1\n"
    sources.repo = None
    again = acquisition.fetch(db, "ut", [{"head_sha": head}], sources)
    assert again["targets"]["fixtures"]["already_present"] == [base, head]
    assert again["targets"]["upstream"]["already_present"] == [upstream]
    assert again["targets"]["fixtures"]["fetched_remote"] == []


def test_e2e_fetches_both_rounds_and_release_without_changing_existing_refs(tmp_path, monkeypatch):
    source_origin, upstream_origin = tmp_path / "source-origin", tmp_path / "upstream-origin"
    base, head, follow_base, follow_head = make_repo(source_origin, "source")
    upstream, follow_upstream, release, _ = make_repo(upstream_origin, "upstream")
    existing = tmp_path / "existing"
    make_repo(existing, "existing")
    original_head = git(existing, "rev-parse", "HEAD")
    original_refs = git(existing, "show-ref")
    (existing / "content.txt").write_text("uncommitted user change\n")
    db = SimpleNamespace(config={"repository": "owner/source", "upstream": "owner/upstream"})
    sources = Sources(repo=existing, upstream=tmp_path / "new-upstream", skills=tmp_path / "private")
    urls = {"owner/source": str(source_origin), "owner/upstream": str(upstream_origin)}
    monkeypatch.setattr(acquisition, "_remote_url", urls.__getitem__)
    case = {
        "base_sha": base,
        "head_sha": head,
        "upstream_sha": upstream,
        "release_sha": release,
        "followup": {"base_sha": follow_base, "head_sha": follow_head, "upstream_sha": follow_upstream},
    }
    result = acquisition.fetch(db, "e2e", [case], sources)
    assert result["targets"]["repo"]["fetched_remote"] == [base, head, follow_base, follow_head]
    assert result["targets"]["upstream"]["fetched_remote"] == [upstream, release, follow_upstream]
    assert git(existing, "rev-parse", "HEAD") == original_head
    assert git(existing, "show-ref") == original_refs
    assert (existing / "content.txt").read_text() == "uncommitted user change\n"
    assert not (existing / ".git" / "FETCH_HEAD").exists()
    assert not sources.skills.exists()
    assert git(sources.upstream, "show", f"{release}:content.txt") == "upstream 2"


def test_existing_nonrepo_directory_and_invalid_revision_fail(tmp_path):
    target = tmp_path / "not-a-repository"
    target.mkdir()
    with pytest.raises(ValueError, match="not a Git repository"):
        acquisition._acquire(target, ["0" * 40], "owner/repo", [])
    with pytest.raises(ValueError, match="full 40-character"):
        acquisition._revisions(["main"])
