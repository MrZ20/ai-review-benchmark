"""Frozen review policy and suite metadata. No dependency on a reviewer CLI."""

from __future__ import annotations

import ast
import fnmatch
import json
import subprocess
from collections import Counter
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

import regex as re
import yaml

ROOT = Path(__file__).resolve().parents[1]
DATASETS = ROOT / "datasets"
RULE = re.compile(r"^-\s+`([\w-]+#\w[\w-]*)` \[Default: ([A-Z-]+)\]", re.M)
CHECKLISTS = ("L0/*.md", "L1/*.md", "L2/*/checklist.md", "L2/*/lessons/*.md")


def dump(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True) + "\n")


def load(path: Path):
    return json.loads(path.read_text()) if path.suffix == ".json" else yaml.safe_load(path.read_text())


def digest(data) -> str:
    return sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def git(repo: Path, *args: str) -> bytes:
    return subprocess.check_output(["git", "-C", str(repo), *args])


@dataclass(frozen=True)
class Rule:
    id: str
    path: str
    default: str
    text: str

    @property
    def domain(self):
        parts = self.path.split("/")
        return parts[1] if parts[0] == "L2" else parts[0]


def catalog(kb: Path) -> dict[str, Rule]:
    """Take one bullet plus its continuation lines, never the adjacent rules."""
    result = {}
    for pattern in CHECKLISTS:
        for path in sorted(kb.glob(pattern)):
            text = path.read_text()
            for match in RULE.finditer(text):
                rid, default = match.groups()
                end = re.search(r"^(?:- |#|[^\s\-])", text[match.end() :].split("\n", 1)[-1], re.M)
                newline = text.find("\n", match.end())
                stop = newline + 1 + end.start() if end and newline != -1 else len(text)
                if rid in result:
                    raise ValueError(f"Duplicate checklist ID {rid}")
                result[rid] = Rule(
                    rid, path.relative_to(kb).as_posix(), default, text[match.start() : stop].strip()
                )
    return result


def domains(kb: Path, paths: list[str]) -> list[str]:
    return [
        row["name"]
        for row in load(kb / "domains.yaml")["domains"]
        if any(fnmatch.fnmatchcase(path, pattern) for pattern in row["paths"] for path in paths)
    ]


def snapshot(repo: Path, ref: str, target: Path) -> dict:
    """Copy the public knowledge base and record external pins without executing upstream code."""
    revision = git(repo, "rev-parse", f"{ref}^{{commit}}").decode().strip()
    prefix = ".github/agent-review/"
    target.mkdir(parents=True, exist_ok=False)
    for path in (
        git(repo, "ls-tree", "-rz", "--name-only", revision, "--", prefix).decode().strip("\0").split("\0")
    ):
        name = path.removeprefix(prefix)
        if name.startswith(("badges/", "prompts/")):
            continue
        dest = target / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(git(repo, "show", f"{revision}:{path}"))

    script = git(repo, "show", f"{revision}:.github/workflows/scripts/ai_review.py")
    config = {
        n.targets[0].id: ast.literal_eval(n.value)
        for n in ast.parse(script).body
        if isinstance(n, ast.Assign)
        and isinstance(n.targets[0], ast.Name)
        and n.targets[0].id in {"DOC_RULE_REVISION", "DOC_RULE_DIRS"}
    }
    lock = {
        "source_sha": revision,
        "skills_sha": config["DOC_RULE_REVISION"],
        "skill_dirs": config["DOC_RULE_DIRS"],
        "policy_hash": policy_hash(target),
    }
    dump(target / "lock.json", lock)
    return lock


def policy_hash(kb: Path) -> str:
    return digest(
        {
            str(p.relative_to(kb)): sha256(p.read_bytes()).hexdigest()
            for p in kb.rglob("*")
            if p.is_file() and p.name != "lock.json"
        }
    )


class Dataset:
    def __init__(self, root: Path):
        self.root = root
        self.config = load(root / "dataset.yaml")
        self.kb = root / "rules"
        self.lock = load(self.kb / "lock.json")
        self.rules = catalog(self.kb)

    def cases(self, suite: str) -> dict:
        cases = {}
        for path in sorted((self.root / suite).rglob("*.yaml")):
            item = load(path)
            rows = [{**c, "rule": item["rule"]} for c in item["cases"]] if suite == "ut" else [item]
            for row in rows:
                if row["id"] in cases:
                    raise ValueError(f"Duplicate case {row['id']}")
                cases[row["id"]] = row
        return cases

    def fingerprint(self, suite: str) -> str:
        if self.lock["policy_hash"] != policy_hash(self.kb):
            raise ValueError("Policy files differ from rules/lock.json")
        return digest([self.config, self.lock, self.cases(suite)])

    def coverage(self) -> dict:
        ut = self.cases("ut")
        by_rule = {rid: Counter() for rid in self.rules}
        for case in ut.values():
            by_rule[case["rule"]][case["kind"]] += 1
        return {rid: {"domain": self.rules[rid].domain, **counts} for rid, counts in by_rule.items()}

    def check_ut(self, *, published=False) -> dict:
        if self.lock["policy_hash"] != policy_hash(self.kb):
            raise ValueError("Policy files differ from rules/lock.json")
        cases = self.cases("ut")
        coverage = self.coverage()
        for rid, stats in coverage.items():
            if not stats.get("violation") or not stats.get("compliant"):
                raise ValueError(f"Missing test polarity for {rid}")
        if published:
            index = load(self.root / "ut/pulls.json")
            if cases.keys() != index.keys() or len(set(index.values())) != len(cases):
                raise ValueError("Need exactly one draft PR per UT case")
        return {
            "cases": len(cases),
            "rules": len(coverage),
            "kinds": Counter(c["kind"] for c in cases.values()),
            "coverage": coverage,
        }


def policy_delta(dataset: Dataset, candidate: Path) -> dict:
    """A proposed upgrade reports affected annotations. The frozen dataset stays unchanged."""
    old, new = dataset.rules, catalog(candidate)
    added, removed = new.keys() - old.keys(), old.keys() - new.keys()
    changed = {rid for rid in old.keys() & new.keys() if old[rid] != new[rid]}
    lock = load(candidate / "lock.json")
    skills = (
        lock["skills_sha"] != dataset.lock["skills_sha"] or lock["skill_dirs"] != dataset.lock["skill_dirs"]
    )
    if skills:
        changed.update(r.id for r in new.values() if r.domain in lock["skill_dirs"] and r.id in old)

    def shared(kb):
        # Compare prose outside the individual bullets too (exceptions, scope, etc.).
        docs = {}
        for pat in CHECKLISTS:
            for f in kb.glob(pat):
                text = f.read_text()
                docs[str(f.relative_to(kb))] = re.sub(
                    r"^- `[\w-]+#[\w-]+` \[Default:[^\n]*(?:\n[ \t]+[^\n]*)*", "", text, flags=re.M
                ).strip()
        return docs

    before, after = shared(dataset.kb), shared(candidate)
    context = {k for k in before.keys() | after.keys() if before.get(k) != after.get(k)}
    affected = removed | changed | {r.id for r in old.values() if r.path in context}
    if any(r.domain == "speculative-decoding-common" and r.id in affected for r in old.values()):
        affected.update(r.id for r in old.values() if r.domain in {"replay-ssm", "speculative-decoding"})
    routing = (dataset.kb / "domains.yaml").read_bytes() != (candidate / "domains.yaml").read_bytes()
    e2e = []
    for c in dataset.cases("e2e").values():
        snapshots = [c, c["followup"]] if "followup" in c else [c]
        candidates = {d for snapshot in snapshots for d in domains(candidate, snapshot["paths"])}
        candidates.update({"L0", "L1", "release-note"})
        if candidates.intersection({"replay-ssm", "speculative-decoding"}):
            candidates.add("speculative-decoding-common")
        if (
            routing
            or any(g["rule"] in affected for snapshot in snapshots for g in snapshot["defects"])
            or any(new[r].domain in candidates for r in (added | affected) if r in new)
        ):
            e2e.append(c["id"])
    return {
        "from": dataset.lock,
        "to": lock,
        "added": sorted(added),
        "removed": sorted(removed),
        "changed": sorted(changed),
        "scope_changed": sorted(context),
        "routing_changed": routing,
        "skills_changed": skills,
        "review_ut": sorted(c["id"] for c in dataset.cases("ut").values() if c["rule"] in affected),
        "review_e2e": sorted(e2e),
    }


def sync_rules(dataset: Dataset, repo: Path, ref: str, output: Path | None) -> dict:
    with TemporaryDirectory() as tmp:
        candidate = (output or Path(tmp)) / "rules"
        snapshot(repo, ref, candidate)
        delta = policy_delta(dataset, candidate)
        if output:
            dump(output / "impact.json", delta)
        return delta
