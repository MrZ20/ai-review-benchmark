"""Acquire pinned public snapshots without changing branches or refs.

Targets may be existing Git repositories or new paths, initialized as bare
repositories. Local repositories are consulted before the public GitHub
remote. External skills remain a separately prepared authenticated checkout at
``sources.skills``; this module never accesses or fetches it.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import regex as re

from .bundle import Sources
from .corpus import ROOT, Dataset

_SHA = re.compile(r"^[0-9a-fA-F]{40}$")
_REPOSITORY = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


def _git(repo: Path, *args: str, data=None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        text=True,
        input=data,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_NO_LAZY_FETCH": "1"},
    )


def _is_repository(path: Path) -> bool:
    """Do not mistake an ordinary subdirectory of a repository for its root."""
    if not path.is_dir():
        return False
    bare = _git(path, "rev-parse", "--is-bare-repository")
    if bare.returncode:
        return False
    if bare.stdout.strip() == "true":
        root = _git(path, "rev-parse", "--absolute-git-dir")
    else:
        root = _git(path, "rev-parse", "--show-toplevel")
    return root.returncode == 0 and Path(root.stdout.strip()).resolve() == path.resolve()


def _ensure_target(path: Path) -> bool:
    created = not path.exists()
    if created:
        path.parent.mkdir(parents=True, exist_ok=True)
        result = subprocess.run(["git", "init", "--bare", "-q", str(path)], capture_output=True, text=True)
        if result.returncode:
            raise RuntimeError(f"Cannot initialize bare repository {path}: {result.stderr.strip()}")
    if not _is_repository(path):
        raise ValueError(f"Snapshot target is not a Git repository: {path}")
    return created


def _present(repo: Path, revisions: list[str]) -> list[str]:
    """Inspect every requested commit in a single Git process."""
    if not revisions:
        return []
    result = _git(repo, "cat-file", "--batch-check=%(objecttype)", data="\n".join(revisions) + "\n")
    result.check_returncode()
    return [sha for sha, kind in zip(revisions, result.stdout.splitlines(), strict=True) if kind == "commit"]


def _remote_url(repository: str) -> str:
    if not _REPOSITORY.fullmatch(repository):
        raise ValueError(f"Expected a public GitHub owner/repository name: {repository!r}")
    return f"https://github.com/{repository}.git"


def _revisions(values: list[str]) -> list[str]:
    for sha in values:
        if not isinstance(sha, str) or not _SHA.fullmatch(sha):
            raise ValueError(f"Expected a full 40-character commit SHA, got {sha!r}")
    return list(dict.fromkeys(sha.lower() for sha in values))


def _acquire(
    target: Path, revisions: list[str], repository: str, local_repos: list[Path | None], *, depth: int = 1
) -> dict:
    revisions = _revisions(revisions)
    created = _ensure_target(target)
    # Never add shallow boundaries to an existing user repository: doing so can
    # truncate history visible from its existing branches.
    shallow_cache = created or (
        _git(target, "rev-parse", "--is-bare-repository").stdout.strip() == "true"
        and _git(target, "rev-parse", "--is-shallow-repository").stdout.strip() == "true"
    )
    depth_args = [f"--depth={depth}"] if shallow_cache else []
    present = _present(target, revisions)
    missing = [sha for sha in revisions if sha not in present]
    local, remote = [], []
    candidates = list(dict.fromkeys(path.resolve() for path in local_repos if path and path.exists()))
    candidates = [path for path in candidates if path != target.resolve() and _is_repository(path)]
    # Probe the object database and transfer missing revisions in batches.
    for candidate in candidates:
        available = _present(candidate, missing)
        if available:
            result = _git(
                target, "fetch", "--no-tags", "--no-write-fetch-head", *depth_args, str(candidate), *available
            )
            result.check_returncode()
            local.extend(available)
            missing = [sha for sha in missing if sha not in available]
    if missing:
        url = _remote_url(repository)
        for offset in range(0, len(missing), 64):
            chunk = missing[offset : offset + 64]
            result = _git(target, "fetch", "--no-tags", "--no-write-fetch-head", *depth_args, url, *chunk)
            if result.returncode:
                raise RuntimeError(f"Cannot fetch {repository}: {result.stderr.strip()}")
            remote.extend(chunk)
    return {
        "path": str(target),
        "requested": revisions,
        "already_present": present,
        "fetched_local": local,
        "fetched_remote": remote,
    }


def fetch(db: Dataset, suite: str, cases: list[dict], sources: Sources) -> dict:
    """Fetch only the snapshots required by selected UT or E2E cases.

    This function does not fetch the separately authenticated skills repo.
    New bare targets fetch exact snapshots. E2E subjects and sign-off flags
    are frozen with the dataset. Existing worktrees are never made shallow.
    Raises on missing targets or unavailable revisions instead of silently
    preparing incomplete review inputs.
    """
    if suite not in ("ut", "e2e"):
        raise ValueError(f"Unknown suite: {suite}")
    if sources.upstream is None:
        raise ValueError("Supply an upstream repository path")
    local_repos = [ROOT, sources.fixtures, sources.repo, sources.upstream]
    if suite == "ut":
        ut = db.config["ut"]
        targets = {
            "fixtures": _acquire(
                sources.fixtures,
                [ut["base_sha"], *(case["head_sha"] for case in cases)],
                ut["repository"],
                local_repos,
                depth=2,  # The UT validator checks each direct parent against the fixture base.
            ),
            "upstream": _acquire(sources.upstream, [ut["upstream_sha"]], db.config["upstream"], local_repos),
        }
        if sources.repo is not None:
            # --git also compares the inert fixture base with the original tree.
            targets["repo"] = _acquire(sources.repo, [ut["source_sha"]], db.config["repository"], local_repos)
    else:
        if sources.repo is None:
            raise ValueError("Supply a source repository path for E2E")
        source_shas, upstream_shas = [], []
        for case in cases:
            for snapshot in (case, case.get("followup")):
                if snapshot:
                    source_shas.extend((snapshot["base_sha"], snapshot["head_sha"]))
                    upstream_shas.append(snapshot["upstream_sha"])
                    if snapshot.get("release_sha"):
                        upstream_shas.append(snapshot["release_sha"])
        targets = {
            "repo": _acquire(sources.repo, source_shas, db.config["repository"], local_repos),
            "upstream": _acquire(sources.upstream, upstream_shas, db.config["upstream"], local_repos),
        }
    return {"suite": suite, "targets": targets}
