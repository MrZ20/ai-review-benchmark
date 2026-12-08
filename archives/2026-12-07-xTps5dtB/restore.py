#!/usr/bin/env python3
"""Restore the frozen benchmark to a new directory using Python 3.12 or newer."""

import argparse
import hashlib
import json
import os
import tarfile
from pathlib import Path
from tempfile import TemporaryDirectory, TemporaryFile


def extract_package(archive_root, package, output):
    """Join and verify the compressed chunks before extracting their contents."""
    digest = hashlib.sha256()
    with TemporaryFile() as joined:
        for filename in package["files"]:
            with (archive_root / filename).open("rb") as part:
                while chunk := part.read(1024 * 1024):
                    digest.update(chunk)
                    joined.write(chunk)
        if digest.hexdigest() != package["sha256"]:
            raise ValueError(f"SHA-256 mismatch for {package['name']}")
        joined.seek(0)
        with tarfile.open(fileobj=joined, mode="r:gz") as tar:
            tar.extractall(output, filter="data")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path, help="new directory to create")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--pr", type=int, action="append", help="restore metadata and this PR's run (repeatable)")
    mode.add_argument("--portable", action="store_true", help="point the restored vLLM mirror to the bundled objects")
    args = parser.parse_args()
    destination = args.destination.absolute()
    if destination.exists() or destination.is_symlink():
        parser.error(f"destination already exists: {destination}")

    archive_root = Path(__file__).resolve().parent
    packages = json.loads((archive_root / "packages.json").read_text())
    if args.pr:
        requested = set(args.pr)
        recorded = {p["pr"] for p in packages if p["kind"] == "run"}
        if missing := requested - recorded:
            parser.error(f"no recorded run for PR(s): {', '.join(str(pr) for pr in sorted(missing))}")
        packages = [p for p in packages if p["kind"] == "metadata" or p["kind"] == "run" and p["pr"] in requested]

    # Extract beside the destination. A damaged or missing later chunk leaves no partial restore.
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".restore-", dir=destination.parent) as tmp:
        staged = Path(tmp) / "batch"
        staged.mkdir()
        for package in packages:
            output = staged / "offline-inputs" if package["kind"] == "portable" else staged
            extract_package(archive_root, package, output)

        if args.portable:
            objects = staged / "inputs/vllm.git/objects"
            portable_objects = staged / "offline-inputs/vllm.git/objects"
            (objects / "info/alternates").write_text(os.path.relpath(portable_objects, objects) + "\n")

        # Claim a new path exclusively before installing the complete tree.
        destination.mkdir()
        staged.replace(destination)
    print(f"Restored {len(packages)} packages to {destination}")


if __name__ == "__main__":
    main()
