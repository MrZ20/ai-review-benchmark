"""Data schema and YAML I/O for the vLLM Ascend AI Review benchmark."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import yaml

SEVERITIES = ("MUST-FIX", "SHOULD-FIX", "NIT")
SOURCE_TYPES = (
    "review_caught",
    "escaped_bug",
    "clean_control",
    "gray_release",
    "edge_case",
)
EXPECTED_VERDICTS = ("passed", "blocked", "incomplete")
PRIMARY_DOMAINS = (
    "model-execution",
    "speculative-decoding",
    "patch",
    "ci",
    "doc-quality",
    "release-note",
    "ops",
    "distributed",
    "quantization",
    "models",
    "core",
)
DEFECT_CATEGORIES = (
    "correctness",
    "override_contract",
    "npu_hot_path",
    "config",
    "patch_governance",
    "ci_security",
    "spec_decode",
    "doc_quality",
    "release_note",
    "code_style",
    "testing_coverage",
    "multi_round_state",
)


@dataclass
class GroundTruthFinding:
    """A single evidence-backed, statically decidable defect in a PR snapshot."""

    gt_id: str
    path: str
    line_range: list[int] | None
    severity: str
    rule: str
    category: str
    summary: str
    expected_fix: str
    statically_decidable: bool
    static_decidability_reason: str
    evidence_ref: str
    acceptable_rules: list[str] = field(default_factory=list)

    def validate(self) -> list[str]:
        errors: list[str] = []
        if not self.gt_id.strip():
            errors.append("gt_id must be non-empty")
        if self.severity not in SEVERITIES:
            errors.append(f"{self.gt_id}: invalid severity {self.severity!r}")
        if self.category not in DEFECT_CATEGORIES:
            errors.append(f"{self.gt_id}: invalid category {self.category!r}")
        if not self.rule.strip():
            errors.append(f"{self.gt_id}: rule must be non-empty")
        if self.line_range is not None:
            if (
                not isinstance(self.line_range, list)
                or len(self.line_range) != 2
                or not all(isinstance(x, int) and x > 0 for x in self.line_range)
                or self.line_range[0] > self.line_range[1]
            ):
                errors.append(f"{self.gt_id}: line_range must be [start, end] with 1 <= start <= end")
        if not self.summary.strip():
            errors.append(f"{self.gt_id}: summary must be non-empty")
        if not self.evidence_ref.strip():
            errors.append(f"{self.gt_id}: evidence_ref must be non-empty")
        if self.statically_decidable and not self.static_decidability_reason.strip():
            errors.append(f"{self.gt_id}: static_decidability_reason required")
        return errors


@dataclass
class KnownFalsePositive:
    """A documented non-issue pattern (e.g. from gray-release waivers) that should not be flagged."""

    path: str
    rule: str
    description: str
    evidence_ref: str


@dataclass
class FollowupRound:
    """Second-round snapshot for testing multi-round finding verification and convergence."""

    head_sha: str
    developer_reply: str
    expected_updates: dict[str, str]
    expected_verdict: str
    base_sha: str | None = None
    notes: str = ""

    def validate(self, gt_ids: set[str]) -> list[str]:
        errors: list[str] = []
        if not self.head_sha.strip():
            errors.append("followup_round.head_sha must be non-empty")
        if self.expected_verdict not in EXPECTED_VERDICTS:
            errors.append(f"followup_round: invalid expected_verdict {self.expected_verdict!r}")
        for gt_id, status in self.expected_updates.items():
            if gt_id not in gt_ids:
                errors.append(f"followup_round: unknown gt_id {gt_id!r}")
            if status not in ("resolved", "open"):
                errors.append(f"followup_round: invalid update status {status!r} for {gt_id}")
        return errors


@dataclass
class BenchmarkCase:
    """One PR snapshot benchmark item."""

    case_id: str
    pr_number: int
    pr_title: str
    pr_url: str
    source_type: str
    primary_domain: str
    expected_domains: list[str]
    base_sha: str
    head_sha: str
    expected_verdict: str
    expect_coverage_complete: bool = True
    ground_truth_findings: list[GroundTruthFinding] = field(default_factory=list)
    known_false_positives: list[KnownFalsePositive] = field(default_factory=list)
    followup_round: FollowupRound | None = None
    annotation_notes: str = ""

    def validate(self) -> list[str]:
        errors: list[str] = []
        if not self.case_id.strip():
            errors.append("case_id must be non-empty")
        if self.source_type not in SOURCE_TYPES:
            errors.append(f"invalid source_type {self.source_type!r}")
        if self.primary_domain not in PRIMARY_DOMAINS:
            errors.append(f"invalid primary_domain {self.primary_domain!r}")
        if self.expected_verdict not in EXPECTED_VERDICTS:
            errors.append(f"invalid expected_verdict {self.expected_verdict!r}")
        if len(self.base_sha) < 7 or len(self.head_sha) < 7:
            errors.append("base_sha and head_sha must be valid git SHAs")

        gt_ids: set[str] = set()
        for gt in self.ground_truth_findings:
            if gt.gt_id in gt_ids:
                errors.append(f"duplicate gt_id {gt.gt_id!r}")
            gt_ids.add(gt.gt_id)
            errors.extend(gt.validate())

        has_must_fix = any(gt.severity == "MUST-FIX" and gt.statically_decidable for gt in self.ground_truth_findings)
        if self.expect_coverage_complete:
            if has_must_fix and self.expected_verdict == "passed":
                errors.append("expected_verdict is 'passed' but MUST-FIX ground truth findings exist")
            if not has_must_fix and self.expected_verdict == "blocked":
                errors.append("expected_verdict is 'blocked' but no MUST-FIX ground truth finding exists")
        else:
            if self.expected_verdict == "passed":
                errors.append("truncated/incomplete review cannot have expected_verdict='passed'")

        if self.followup_round is not None:
            errors.extend(self.followup_round.validate(gt_ids))
        return errors

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> BenchmarkCase:
        gts = [GroundTruthFinding(**g) for g in data.get("ground_truth_findings", [])]
        fps = [KnownFalsePositive(**f) for f in data.get("known_false_positives", [])]
        fu = FollowupRound(**data["followup_round"]) if data.get("followup_round") else None
        payload = {
            **data,
            "ground_truth_findings": gts,
            "known_false_positives": fps,
            "followup_round": fu,
        }
        return cls(**payload)


def load_case(path: Path) -> BenchmarkCase:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return BenchmarkCase.from_dict(data)


def save_case(case: BenchmarkCase, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        yaml.safe_dump(case.to_dict(), sort_keys=False, allow_unicode=True, width=100),
        encoding="utf-8",
    )


def load_dataset(cases_dir: Path) -> list[BenchmarkCase]:
    return [load_case(p) for p in sorted(cases_dir.glob("*.yaml"))]
