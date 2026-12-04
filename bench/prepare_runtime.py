"""Materialize and verify the explicitly pinned historical review runtime.

This does not check out or edit the target repository's working tree. It copies
only the trusted review script, knowledge base and AGENTS.md from a git archive.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import shutil
import subprocess
import tarfile
import tempfile
from pathlib import Path

import yaml

from .git_utils import commit_exists, ensure_commit


DEFAULT_LOCK = Path(__file__).resolve().parents[1] / "dataset/runtime.lock.yaml"


def verify_runtime(directory: Path, lock: dict) -> list[str]:
    errors = []
    for relative, expected in lock["files_sha256"].items():
        path = directory / relative
        if not path.is_file():
            errors.append(f"missing {relative}")
        elif hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            errors.append(f"content differs: {relative}")
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--runtime-dir", type=Path, required=True)
    parser.add_argument("--lock", type=Path, default=DEFAULT_LOCK)
    parser.add_argument("--fetch", action="store_true", help="Fetch the locked commit if absent.")
    args = parser.parse_args(argv)
    lock = yaml.safe_load(args.lock.read_text(encoding="utf-8"))
    repo = args.repo.resolve()
    destination = args.runtime_dir.resolve()
    if destination.exists():
        errors = verify_runtime(destination, lock)
        if errors:
            parser.error("Refusing to overwrite an existing runtime: " + "; ".join(errors))
        print(f"Verified existing runtime {lock['commit']} at {destination}")
        return 0
    if not commit_exists(repo, lock["commit"]):
        if not args.fetch or not ensure_commit(repo, lock["commit"], remote="origin"):
            parser.error(f"Locked commit {lock['commit']} unavailable; fetch it or use --fetch.")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="review-runtime-", dir=destination.parent) as temporary:
        staging = Path(temporary) / "runtime"
        staging.mkdir()
        archive = subprocess.check_output(
            ["git", "-C", str(repo), "archive", lock["commit"], *lock["archive_paths"]]
        )
        with tarfile.open(fileobj=io.BytesIO(archive), mode="r:") as stream:
            stream.extractall(staging, filter="data")
        errors = verify_runtime(staging, lock)
        if errors:
            parser.error("Locked archive failed hash verification: " + "; ".join(errors))
        shutil.move(str(staging), destination)
    print(f"Prepared runtime {lock['commit']} at {destination}")
    print("This is the historical 80,000-character contract, not current production HEAD.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
