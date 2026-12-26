"""Verify the complete rule-to-example mapping, source tree and frozen Git evidence."""

import subprocess
from collections import Counter
from pathlib import Path

from bench.corpus import Dataset

from .build_ut import DATA, ROOT, host_path


def check(fixtures: Path = ROOT, *, db: Dataset | None = None, source_repo: Path | None = None) -> dict:
    dataset = db or Dataset(DATA)
    base = dataset.config["ut"]["base_sha"]
    source = dataset.config["ut"]["source_sha"]
    summary = dataset.check_ut()
    cases = dataset.cases("ut")
    commits = {c["head_sha"]: c for c in cases.values()}
    if len(commits) != len(cases):
        raise ValueError("Two fixtures share a head commit")

    def git(*args, stdin=None, repo=fixtures):
        return subprocess.check_output(
            ["git", "-C", str(repo), "-c", "core.quotepath=false", *args], input=stdin
        ).decode()

    # The only difference on the hosting branch is the location of workflow YAML.
    def contents(rev, repo):
        result = {}
        for record in git("ls-tree", "-r", "-z", rev, repo=repo).split("\0")[:-1]:
            meta, path = record.split("\t", 1)
            result[host_path(path)] = meta
        return result

    if contents(source, source_repo or fixtures) != contents(base, fixtures):
        raise ValueError("Fixture base drifts from production")
    stream = ("\n".join(commits) + "\n").encode()
    rows = git("diff-tree", "-r", "--stdin", "--no-renames", "--name-only", stdin=stream)
    paths = {}
    for line in rows.splitlines():
        if line in commits:
            current = line
            paths[current] = set()
        else:
            paths[current].add(line)

    logs = git("log", "--no-walk", "--stdin", "--format=%H%x00%P%x00%B%x1e", stdin=stream)
    for row in logs.strip().strip("\x1e").split("\x1e"):
        sha, parent, message = row.strip().split("\0", 2)
        c = commits[sha]
        if parent != base or set(map(host_path, c["paths"])) != paths[sha]:
            raise ValueError(f"{c['id']}: paths or parent changed")
        if message.splitlines()[0] != c["commit_subject"] or ("Signed-off-by:" in message) != c["signed"]:
            raise ValueError(f"{c['id']}: commit metadata differs from the annotation")
    summary["layers"] = Counter(dataset.rules[c["rule"]].path.split("/")[0] for c in cases.values())
    return summary


if __name__ == "__main__":
    data = check()
    del data["coverage"]
    print(data)
