"""Git snapshot helpers, unified diff parser, and knowledge-base rule loader."""

from __future__ import annotations

import contextlib
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
from collections.abc import Iterator
from pathlib import Path

HUNK_RE = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")
RULE_ID_RE = re.compile(r"^-\s+`([\w-]+#\w[\w-]*)`", re.M)


def git(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        check=check,
    )


def commit_exists(repo: Path, sha: str) -> bool:
    res = git(repo, "cat-file", "-e", f"{sha}^{{commit}}", check=False)
    return res.returncode == 0


def ensure_commit(repo: Path, sha: str, remote: str = "upstream") -> bool:
    """Return True if commit exists locally or after fetching from remote."""
    if commit_exists(repo, sha):
        return True
    res = git(repo, "fetch", "--no-tags", remote, sha, check=False)
    if res.returncode == 0 and commit_exists(repo, sha):
        return True
    if remote != "origin":
        res = git(repo, "fetch", "--no-tags", "origin", sha, check=False)
        if res.returncode == 0 and commit_exists(repo, sha):
            return True
    return False


def diff_files(repo: Path, base_sha: str, head_sha: str) -> list[str]:
    out = git(repo, "diff", "--name-only", "-z", base_sha, head_sha).stdout
    return out.rstrip("\0").split("\0") if out else []


def unified_diff(repo: Path, base_sha: str, head_sha: str) -> str:
    return git(repo, "diff", "--no-ext-diff", "--no-textconv", base_sha, head_sha).stdout


def file_exists_at(repo: Path, sha: str, rel_path: str) -> bool:
    res = git(repo, "cat-file", "-e", f"{sha}:{rel_path}", check=False)
    return res.returncode == 0


def file_line_count_at(repo: Path, sha: str, rel_path: str) -> int | None:
    res = git(repo, "show", f"{sha}:{rel_path}", check=False)
    if res.returncode != 0:
        return None
    return len(res.stdout.splitlines())


def parse_diff_right_lines(diff_text: str) -> dict[str, set[int]]:
    """Parse unified diff and return valid 1-based RIGHT-side line numbers per file.

    GitHub inline review comments on side=RIGHT require the line to appear inside a
    diff hunk (either context line or added '+' line).
    """
    valid: dict[str, set[int]] = {}
    current_file: str | None = None
    right_line = 0
    in_hunk = False

    for line in diff_text.splitlines():
        if line.startswith("diff --git "):
            current_file = None
            in_hunk = False
            continue
        if line.startswith("+++ "):
            target = line[4:].strip()
            if target == "/dev/null":
                current_file = None
            else:
                current_file = target[2:] if target.startswith("b/") else target
                valid.setdefault(current_file, set())
            in_hunk = False
            continue
        if line.startswith("@@ "):
            m = HUNK_RE.match(line)
            if m and current_file is not None:
                right_line = int(m.group(1))
                in_hunk = True
            continue
        if not in_hunk or current_file is None:
            continue
        if line.startswith("+"):
            valid[current_file].add(right_line)
            right_line += 1
        elif line.startswith("-"):
            continue
        elif line.startswith("\\"):
            continue
        else:
            valid[current_file].add(right_line)
            right_line += 1

    return valid


def collect_valid_rule_ids(repo: Path) -> set[str]:
    """Load all registered L1/L2 checklist rule IDs from .github/agent-review/."""
    kb = repo / ".github/agent-review"
    rules: set[str] = {"general"}
    if not kb.exists():
        return rules
    for md in sorted(kb.rglob("*.md")):
        if md.name in ("instructions.md", "README.md", "prompt_template.md"):
            continue
        rules.update(RULE_ID_RE.findall(md.read_text(encoding="utf-8")))
    return rules


def _pick_temp_root() -> str | None:
    """Choose a writable temp root (prefers AI_REVIEW_BENCH_TMPDIR, then /tmp)."""
    env_dir = os.environ.get("AI_REVIEW_BENCH_TMPDIR")
    if env_dir:
        Path(env_dir).mkdir(parents=True, exist_ok=True)
        return env_dir
    tmp = Path("/tmp")
    if tmp.is_dir() and os.access(tmp, os.W_OK):
        return str(tmp)
    return None


def _extract_commit_tree(repo: Path, sha: str, dest: Path) -> None:
    """Materialize a read-only snapshot of commit `sha` into `dest` via `git archive`.

    Unlike `git worktree add`, `git archive` never mutates `<repo>/.git/worktrees/`,
    works on read-only repository mounts, and leaves zero dangling worktree metadata
    if a benchmark process is killed mid-run.
    """
    dest.mkdir(parents=True, exist_ok=True)
    proc = subprocess.Popen(
        ["git", "-C", str(repo), "archive", "--format=tar", sha],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    assert proc.stdout is not None and proc.stderr is not None
    try:
        with tarfile.open(fileobj=proc.stdout, mode="r|") as tf:
            if hasattr(tarfile, "tar_filter"):
                tf.extractall(dest, filter="tar")
            else:
                tf.extractall(dest)
    finally:
        proc.stdout.close()
        stderr = proc.stderr.read().decode("utf-8", errors="replace")
        proc.stderr.close()
        rc = proc.wait()
    if rc != 0:
        raise RuntimeError(f"git archive failed for {sha}: {stderr.strip()}")


@contextlib.contextmanager
def snapshot_workspace(
    repo: Path,
    base_sha: str,
    head_sha: str,
    kb_source_repo: Path | None = None,
    materialize_trees: bool = True,
) -> Iterator[Path]:
    """Create an isolated temporary review workspace mirroring ai_review.yml layout:

    <workspace>/
      .github/agent-review/   (copied from kb_source_repo or repo HEAD)
      AGENTS.md               (copied if present, matching trusted checkout)
      base/                   (commit snapshot at base_sha)
      head/                   (commit snapshot at head_sha)
    """
    src_root = kb_source_repo or repo
    kb_src = src_root / ".github/agent-review"
    tmp_dir = Path(tempfile.mkdtemp(prefix="ai-review-bench-", dir=_pick_temp_root()))
    base_dir = tmp_dir / "base"
    head_dir = tmp_dir / "head"
    try:
        shutil.copytree(kb_src, tmp_dir / ".github/agent-review")
        agents_md = src_root / "AGENTS.md"
        if agents_md.is_file():
            shutil.copy2(agents_md, tmp_dir / "AGENTS.md")
        if materialize_trees:
            _extract_commit_tree(repo, base_sha, base_dir)
            _extract_commit_tree(repo, head_sha, head_dir)
        else:
            base_dir.mkdir(parents=True, exist_ok=True)
            head_dir.mkdir(parents=True, exist_ok=True)
        yield tmp_dir
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
