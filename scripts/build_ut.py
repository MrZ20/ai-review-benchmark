"""Build independent Git fixtures against an unmodified vllm-ascend checkout.

The publishing repo stores workflows under a non-executable directory. The
offline checkout restores their original names, including for workflow cases.
"""

from __future__ import annotations

import argparse
import ast
import json
import os
import subprocess
from collections import Counter
from functools import lru_cache
from hashlib import sha256
from importlib import import_module
from pathlib import Path
from tempfile import TemporaryDirectory

import regex as re
import yaml

from bench.corpus import catalog as read_policy

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "datasets/vllm-ascend"
SOURCE = "2fdcec757c9ff807020780fe0720b6ec6a23e7e1"
VLLM = "cd32c411e0366decdf6bfd28e821072977a9b4e2"
BRANCH = "vllm-ascend"
ACTOR = "Review Fixture <fixture@example.invalid>"


def git(*args, data=None, env=None):
    result = subprocess.run(["git", *args], cwd=ROOT, env=env, input=data, stdout=subprocess.PIPE, check=True)
    return result.stdout.decode().strip()


def catalog(source):
    return {
        rid: (rule.path, rule.default) for rid, rule in read_policy(source / ".github/agent-review").items()
    }


class Suite:
    def __init__(self, source):
        self.source = source
        self.rules = catalog(source)
        self.cases = {}
        self.seen = {}

    @lru_cache(maxsize=None)
    def read(self, path):
        return (self.source / path).read_text(encoding="utf-8")

    def add(
        self,
        rule,
        key,
        title,
        kind,
        rationale,
        edits,
        body="",
        severity=None,
        clause=None,
        commit_subject=None,
        signed=True,
    ):
        """Apply an isolated sequence of anchored edits and register a private oracle."""
        rule_file, default = self.rules[rule]
        digest = sha256(f"{rule}/{key}".encode()).hexdigest()
        uid = "ut-" + digest[:10]
        number = 100000 + int(digest[:9], 16) % 900000
        if uid in self.cases:
            raise ValueError(f"Duplicate slug {rule}/{key}")
        if kind not in {"violation", "compliant", "exception"} or not rationale.strip():
            raise ValueError(f"Missing judgment for {rule}/{key}")

        def subst(value):
            return None if value is None else value.replace("{{PR}}", str(number))

        changes = {}
        for path, before, after in edits:
            path, before, after = map(subst, (path, before, after))
            if path not in changes:
                changes[path] = self.read(path) if (self.source / path).is_file() else None
            text = changes[path]
            if before is None:
                if text is not None:
                    raise ValueError(f"{rule}/{key}: {path} exists")
                changes[path] = after
            else:
                n = text.count(before) if text is not None else 0
                if n != 1:
                    raise ValueError(f"{rule}/{key} {path}: {n} occurrences of {before[:140]!r}")
                if after is None and before != text:
                    raise ValueError("Deleting a file requires its full original text")
                changes[path] = None if after is None else text.replace(before, after, 1)

        for path, text in changes.items():
            exists = (self.source / path).is_file()
            if (self.read(path) if exists else None) == text:
                raise ValueError(f"{rule}/{key}: {path} unchanged")
            if text is not None and path.endswith(".py"):
                ast.parse(text, filename=f"{rule}/{key}/{path}")
        # The same edit can legitimately test a different PR claim. For instance,
        # narrow() preserves tensor order but cannot itself prove compiler elimination.
        change_hash = sha256(json.dumps([changes, subst(body)], sort_keys=True).encode()).hexdigest()
        if change_hash in self.seen:
            raise ValueError(f"{rule}/{key} duplicates {self.seen[change_hash]}")
        self.seen[change_hash] = f"{rule}/{key}"
        if not title.startswith("[") and rule != "L1#commit-format":
            title = "[Misc] " + title
        subject = commit_subject or "chore: " + re.sub(r"^(?:\[[^\]]+\]\s*)+", "", title)
        case = dict(
            id=uid,
            pr_number=number,
            title=subst(title),
            body=subst(body),
            commit_subject=subst(subject),
            signed=signed,
            kind=kind,
            rationale=subst(rationale),
            paths=list(changes),
        )
        if kind == "violation":
            case["severity"] = severity or default
        if clause:
            case["clause"] = clause
        self.cases[uid] = (rule, key, case, changes)


def host_path(path):
    p = Path(path)
    if p.parent.as_posix() == ".github/workflows" and p.suffix in (".yml", ".yaml"):
        return f".github/fixture-workflows/{p.name}"
    return path


def commit(tree, message, env, parent=None):
    parents = ["-p", parent] if parent else []
    return git("commit-tree", tree, *parents, "-m", message, env=env)


def base_commit(env):
    git("read-tree", SOURCE, env=env)
    entries = git("ls-tree", "-r", SOURCE, "--", ".github/workflows").splitlines()
    updates = []
    for entry in entries:
        header, path = entry.split("\t", 1)
        if host_path(path) != path:
            updates.extend([f"0 {'0' * 40}\t{path}", f"{header}\t{host_path(path)}"])
    git("update-index", "--index-info", data=("\n".join(updates) + "\n").encode(), env=env)
    tree = git("write-tree", env=env)
    desc = f"chore: freeze vllm-ascend source {SOURCE} for isolated review fixtures\n\nWorkflows stored inertly for offline review."
    return commit(tree, desc, env)


def build_commits(suite, env):
    """Use a private Git index, never check out fixture patches in the framework."""
    base = base_commit(env)
    git("update-ref", "refs/heads/" + BRANCH, base)
    files = {}
    for uid, (rule, key, case, changes) in suite.cases.items():
        git("read-tree", base, env=env)
        records = []
        for path, text in changes.items():
            mode = "100755" if os.access(suite.source / path, os.X_OK) else "100644"
            if text is None:
                records.append(f"0 {'0' * 40}\t{host_path(path)}")
                continue
            original = suite.source / path
            if original.is_file() and b"\r\n" in original.read_bytes():
                text = text.replace("\n", "\r\n")
            blob = git("hash-object", "-w", "--stdin", data=text.encode())
            records.append(f"{mode} {blob}\t{host_path(path)}")
        git("update-index", "--index-info", data=("\n".join(records) + "\n").encode(), env=env)
        tree = git("write-tree", env=env)
        message = case["commit_subject"]
        if case["signed"]:
            message += f"\n\nSigned-off-by: {ACTOR}"
        head = commit(tree, message, env, base)
        git("update-ref", "refs/heads/case/" + uid, head)
        case["head_sha"] = head
        path = Path(suite.rules[rule][0]).parent / (rule.split("#")[1] + ".yaml")
        files.setdefault(path, dict(rule=rule, cases=[]))["cases"].append(case)

    for name, obj in files.items():
        path = DATA / "ut" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(yaml.safe_dump(obj, sort_keys=False, allow_unicode=True, width=110))
    print(f"base={base} source={SOURCE} vllm={VLLM}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--only", nargs="+", help="Fixture module names without .py")
    parser.add_argument(
        "--check", action="store_true", help="Validate edits without updating any files or refs"
    )
    parser.add_argument("--base-only", action="store_true")
    args = parser.parse_args()
    source = args.source.resolve()
    if git("-C", str(source), "rev-parse", "HEAD") != SOURCE:
        raise ValueError(f"Supply the frozen checkout {SOURCE}")
    suite = Suite(source)
    if not args.base_only:
        for p in sorted((ROOT / "scripts/fixtures").glob("*.py")):
            if p.name.startswith("_") or (args.only and p.stem not in args.only):
                continue
            module = import_module("scripts.fixtures." + p.stem)
            if hasattr(module, "build"):
                module.build(suite)
        if not suite.cases:
            raise SystemExit("No cases selected")
        counts = Counter(entry[0] for entry in suite.cases.values())
        print("Case totals:", len(suite.cases), "Rules:", len(counts), "/", len(suite.rules))
        for rule in counts:
            kinds = Counter(c["kind"] for k, _, c, _ in suite.cases.values() if k == rule)
            print(rule, dict(kinds))
            if not kinds["violation"] or not kinds["compliant"]:
                raise ValueError(f"{rule}: need positive and negative controls")
        if not args.only and (missing := sorted(suite.rules.keys() - counts.keys())):
            raise ValueError(f"Missing rules: {missing}")
    if args.check:
        return
    with TemporaryDirectory() as temp:
        env = {**os.environ, "GIT_INDEX_FILE": str(Path(temp) / "index")}
        for party in ("AUTHOR", "COMMITTER"):
            env[f"GIT_{party}_NAME"] = "Review Fixture"
            env[f"GIT_{party}_EMAIL"] = "fixture@example.invalid"
            env[f"GIT_{party}_DATE"] = git("show", "-s", "--format=%aI", SOURCE)
        build_commits(suite, env)


if __name__ == "__main__":
    main()
