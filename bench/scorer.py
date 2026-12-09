"""Two-tier benchmark scorer implementing the 4-layer vLLM Ascend AI Review rubric."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import statistics
import urllib.request
from collections import defaultdict
from pathlib import Path
from typing import Any

import yaml

from .git_utils import collect_valid_rule_ids, parse_diff_right_lines, unified_diff
from .schema import SEVERITIES, BenchmarkCase, GroundTruthFinding, load_dataset
from .outcomes import gate_metrics, review_outcome, round_valid, score_followup, summarize_followups, summarize_gates

METRIC_VERSION = "0.4.0"
LINE_WINDOW = 20

JUDGE_PROMPT_TEMPLATE = """You are a strict, impartial code-review benchmark judge for vllm-ascend.

Given ONE Ground Truth (GT) defect and ONE AI-predicted finding on the same PR, decide whether the AI finding detects the same underlying defect.

Ground Truth Defect:
- ID: {gt_id}
- Path: {gt_path}
- Line range: {gt_lines}
- Alternative line ranges on the same file: {gt_secondary_lines}
- Severity: {gt_severity}
- Rule: {gt_rule} (acceptable: {gt_alt_rules})
- Summary: {gt_summary}
- Expected fix: {gt_fix}

AI Predicted Finding:
- Display anchor (publication only): {pred_path}:{pred_line}
- Explicit defect locations: {pred_defect_locations}
- Evidence locations: {pred_evidence_locations}
- Severity: {pred_severity}
- Rule: {pred_rule}
- Body: {pred_body}

Return ONLY one JSON object with no markdown fences:
{{
  "match": "EXACT" | "PARTIAL" | "NONE",
  "reason": "1-2 sentence explanation."
}}

Definitions:
- EXACT: Identifies the same concrete defect and root cause with an actionable direction.
- PARTIAL: Points to the right problem area or symptom, but misses key root cause, gives a flawed fix, or only covers part of the defect.
- NONE: Describes a different issue, a false positive, or generic fluff unrelated to the GT defect.
- A display anchor may be on a changed caller while the defect is in a missing or unchanged companion file. Judge the defect identity, not equality of display paths.
- Shared files, rules, words, or consequences alone do not establish identity. Compare the trigger, violated contract, root cause, and expected fix. Different branches can describe different defects.
"""


def _tokens(text: str) -> set[str]:
    return {t for t in re.findall(r"[a-zA-Z0-9_#-]{3,}", text.lower())}


def _judge_endpoint(api_url: str) -> str:
    endpoint = api_url.rstrip("/")
    return endpoint if endpoint.endswith("/chat/completions") else f"{endpoint}/chat/completions"


def build_matching_contract(matcher: str, judge_cfg: dict[str, str] | None = None) -> dict[str, Any]:
    """Record the scoring semantics without serializing credentials or endpoints."""
    if matcher not in {"heuristic", "llm-judge"}:
        raise ValueError(f"Unsupported matcher: {matcher}")
    contract: dict[str, Any] = {
        "version": "matching-contract-v2",
        "matcher": matcher,
        "heuristic_semantics": "provisional lexical candidate, not semantic confirmation",
        "scorer_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "outcomes_sha256": hashlib.sha256(Path(__file__).with_name("outcomes.py").read_bytes()).hexdigest(),
    }
    if matcher == "llm-judge":
        if not judge_cfg or not judge_cfg.get("api_url") or not judge_cfg.get("model"):
            raise ValueError("llm-judge requires an explicit judge endpoint and model")
        contract["judge"] = {
            "model": judge_cfg["model"],
            "endpoint_sha256": hashlib.sha256(_judge_endpoint(judge_cfg["api_url"]).encode("utf-8")).hexdigest(),
            "prompt_sha256": hashlib.sha256(JUDGE_PROMPT_TEMPLATE.encode("utf-8")).hexdigest(),
        }
    return contract


def _display_anchor(pred: dict[str, Any]) -> dict[str, Any]:
    """Keep the publication anchor separate from explicit defect evidence."""
    anchor = pred.get("display_anchor")
    if anchor is None:
        return {"path": pred.get("path", ""), "line": pred.get("line")}
    if not isinstance(anchor, dict) or not isinstance(anchor.get("path"), str):
        raise ValueError("display_anchor must contain a string path")
    line = anchor.get("line")
    if line is not None and (type(line) is not int or line < 1):
        raise ValueError("display_anchor.line must be a positive integer or null")
    return {"path": anchor["path"], "line": line}


def _locations(pred: dict[str, Any], key: str) -> list[dict[str, Any]]:
    locations = pred.get(key, [])
    if not isinstance(locations, list):
        raise ValueError(f"{key} must be a list of repository-relative locations")
    for location in locations:
        if not isinstance(location, dict) or not isinstance(location.get("path"), str):
            raise ValueError(f"{key} entries must contain a string path")
        path = location["path"]
        if not path or path.startswith("/") or ".." in path.split("/"):
            raise ValueError(f"{key} paths must be non-empty and repository-relative")
        line, span = location.get("line"), location.get("line_range")
        if line is not None and (type(line) is not int or line < 1):
            raise ValueError(f"{key}.line must be a positive integer or null")
        if span is not None and (
            not isinstance(span, list) or len(span) != 2
            or not all(type(item) is int and item > 0 for item in span) or span[0] > span[1]
        ):
            raise ValueError(f"{key}.line_range must be [start, end] with positive ordered integers")
        if line is not None and span is not None:
            raise ValueError(f"{key} entries must use either line or line_range, not both")
    return locations


def _same_location(gt: GroundTruthFinding, location: dict[str, Any], line_window: int) -> bool:
    path = location.get("path", "")
    if gt.path and gt.path.removeprefix("./") != path.removeprefix("./"):
        return False
    if gt.line_range is None:
        return True
    span = location.get("line_range")
    line = location.get("line")
    if span is None and line is None:
        return True
    lo, hi = span if span is not None else (line, line)
    ranges = [gt.line_range, *getattr(gt, "secondary_line_ranges", [])]
    return any(lo <= end + line_window and hi >= start - line_window for start, end in ranges)


def _mentions_missing_artifact(gt: GroundTruthFinding, body: str) -> bool:
    """Only an explicit path plus nearby absence language bridges a missing file.

    A same-rule comment about some other artifact is deliberately insufficient.
    This is candidate evidence, not a semantic judgment that the defect is real.
    """
    if not gt.path or gt.line_range is not None:
        return False
    path = re.escape(gt.path.removeprefix("./"))
    references = re.finditer(rf"(?<![\w/.-])(?:\./)?{path}(?![\w/-]|\.[\w])", body)
    absence = re.compile(
        r"\b(?:missing|absent|omitted|lacks?|without)\b|"
        r"\b(?:does|do|did)\s+not\s+(?:exist|include|provide|add|contain)\b|"
        r"\bno\s+(?:release[ -]?note|fragment|file|artifact)\b|缺失|缺少|未添加|未提供|不存在",
        re.IGNORECASE,
    )
    return any(absence.search(body[max(0, hit.start() - 120):hit.end() + 120]) for hit in references)


def _lexical_overlap(gt: GroundTruthFinding, pred: dict[str, Any]) -> float:
    gt_toks = _tokens(f"{gt.summary} {gt.expected_fix}")
    return len(gt_toks & _tokens(pred.get("body", ""))) / max(len(gt_toks), 1)


def _candidate_basis(
    gt: GroundTruthFinding, pred: dict[str, Any], line_window: int = LINE_WINDOW, *, semantic: bool = False,
) -> str | None:
    defects = _locations(pred, "defect_locations")
    evidence = _locations(pred, "evidence_locations")
    for key, locations in (("defect_locations", defects), ("evidence_locations", evidence)):
        if any(_same_location(gt, location, line_window) for location in locations):
            return key
    anchor = _display_anchor(pred)
    # Explicit defect locations supersede the publication anchor as identity.
    if not defects and _same_location(gt, anchor, line_window):
        return "display_anchor"
    if not defects and not anchor["path"] and gt.line_range is None:
        return "pr_level"
    if _mentions_missing_artifact(gt, pred.get("body", "")):
        return "body_missing_artifact"
    # The semantic judge may inspect a plausible cross-file candidate. A shared
    # rule alone never opens this route, and this does not count as a match.
    if semantic and _lexical_overlap(gt, pred) >= 0.18:
        return "cross_file_lexical_candidate"
    return None


def _location_compatible(gt: GroundTruthFinding, pred: dict[str, Any], line_window: int = LINE_WINDOW) -> bool:
    return _candidate_basis(gt, pred, line_window) is not None


def _heuristic_match(gt: GroundTruthFinding, pred: dict[str, Any]) -> tuple[str, str]:
    """Deterministic lexical + location + rule matcher for offline sanity checks."""
    basis = _candidate_basis(gt, pred)
    if basis is None:
        return "NONE", "Location mismatch"

    pred_rule = pred.get("rule", "")
    accepted_rules = {gt.rule, *gt.acceptable_rules}
    rule_hit = pred_rule in accepted_rules and pred_rule != "general"

    overlap = _lexical_overlap(gt, pred)
    if basis not in {"display_anchor", "pr_level"} and overlap < 0.18:
        return "NONE", f"Cross-file candidate has insufficient lexical evidence={overlap:.2f}"

    if overlap >= 0.35 or (rule_hit and overlap >= 0.18):
        return "EXACT", f"Heuristic lexical overlap={overlap:.2f}, rule_hit={rule_hit}"
    if overlap >= 0.18 or rule_hit:
        return "PARTIAL", f"Heuristic partial overlap={overlap:.2f}, rule_hit={rule_hit}"
    return "NONE", f"Low lexical overlap={overlap:.2f}"


def _llm_judge_match(
    gt: GroundTruthFinding,
    pred: dict[str, Any],
    api_url: str,
    api_key: str,
    model: str,
    timeout: int = 60,
) -> tuple[str, str]:
    """Call an OpenAI-compatible Chat Completions endpoint as a fixed semantic judge."""
    if _candidate_basis(gt, pred, line_window=40, semantic=True) is None:
        return "NONE", "No location evidence or lexical candidate for semantic review"

    anchor = _display_anchor(pred)
    prompt = JUDGE_PROMPT_TEMPLATE.format(
        gt_id=gt.gt_id,
        gt_path=gt.path or "(PR-level)",
        gt_lines=gt.line_range or "file/PR-level",
        gt_secondary_lines=getattr(gt, "secondary_line_ranges", []) or "[]",
        gt_severity=gt.severity,
        gt_rule=gt.rule,
        gt_alt_rules=gt.acceptable_rules or "[]",
        gt_summary=gt.summary,
        gt_fix=gt.expected_fix,
        pred_path=anchor["path"],
        pred_line=anchor["line"],
        pred_defect_locations=json.dumps(_locations(pred, "defect_locations"), ensure_ascii=False),
        pred_evidence_locations=json.dumps(_locations(pred, "evidence_locations"), ensure_ascii=False),
        pred_severity=pred.get("severity", ""),
        pred_rule=pred.get("rule", ""),
        pred_body=pred.get("body", ""),
    )
    payload = json.dumps(
        {
            "model": model,
            "temperature": 0.0,
            "messages": [{"role": "user", "content": prompt}],
        }
    ).encode("utf-8")

    req = urllib.request.Request(
        _judge_endpoint(api_url),
        data=payload,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    content = data["choices"][0]["message"]["content"].strip()
    content = re.sub(r"^```(?:json)?\s*|\s*```$", "", content, flags=re.S).strip()
    verdict = json.loads(content)
    label = verdict.get("match", "NONE").upper()
    if label not in ("EXACT", "PARTIAL", "NONE"):
        label = "NONE"
    return label, verdict.get("reason", "")


def _classify_verdict(final_state: dict[str, Any]) -> str:
    status = final_state.get("status", "")
    if status == "passed":
        return "passed"
    if not final_state.get("coverage_complete", False):
        return "incomplete"
    return "blocked"


def _maximum_matches(
    pairs: list[tuple[int, int, int, str, str]], n_gts: int, n_preds: int
) -> list[tuple[int, int, int, str, str]]:
    """Deterministic maximum-weight matching, with EXACT count first.

    Dummy columns allow unmatched GTs. An EXACT is worth more than every
    possible PARTIAL combined, so tie breaking never sacrifices an exact
    detection merely to increase the number of weak matches.
    """
    if not pairs or not n_gts or not n_preds:
        return []
    lookup = {(p[1], p[2]): p for p in pairs}
    exact_weight = min(n_gts, n_preds) + 1
    costs = [[0] * (n_preds + n_gts) for _ in range(n_gts)]
    for priority, gi, pi, _label, _reason in pairs:
        costs[gi][pi] = -(exact_weight if priority == 2 else 1)

    # Rectangular Hungarian algorithm; rows <= columns because of dummies.
    n, m = n_gts, n_preds + n_gts
    u, v = [0] * (n + 1), [0] * (m + 1)
    assigned, predecessor = [0] * (m + 1), [0] * (m + 1)
    for row in range(1, n + 1):
        assigned[0] = row
        col = 0
        minimum = [float("inf")] * (m + 1)
        used = [False] * (m + 1)
        while True:
            used[col] = True
            active_row = assigned[col]
            delta, next_col = float("inf"), 0
            for candidate in range(1, m + 1):
                if used[candidate]:
                    continue
                reduced = costs[active_row - 1][candidate - 1] - u[active_row] - v[candidate]
                if reduced < minimum[candidate]:
                    minimum[candidate] = reduced
                    predecessor[candidate] = col
                if minimum[candidate] < delta:
                    delta, next_col = minimum[candidate], candidate
            for candidate in range(m + 1):
                if used[candidate]:
                    u[assigned[candidate]] += delta
                    v[candidate] -= delta
                else:
                    minimum[candidate] -= delta
            col = next_col
            if assigned[col] == 0:
                break
        while col:
            previous = predecessor[col]
            assigned[col] = assigned[previous]
            col = previous
    return sorted(
        (lookup[(assigned[col] - 1, col - 1)] for col in range(1, n_preds + 1)
         if (assigned[col] - 1, col - 1) in lookup),
        key=lambda item: (item[1], item[2]),
    )


def _finding_signature(finding: dict[str, Any]) -> tuple[Any, ...]:
    legacy = tuple(finding.get(key) for key in ("path", "line", "severity", "rule", "body"))
    locations = {
        key: finding[key] for key in ("display_anchor", "defect_locations", "evidence_locations") if key in finding
    }
    # Preserve old hashes exactly, while preventing two structured findings
    # with identical prose but different defect locations from sharing an ID.
    if not locations:
        return legacy
    return (*legacy, json.dumps(locations, ensure_ascii=False, sort_keys=True, separators=(",", ":")))


def _finding_sha256(finding: dict[str, Any]) -> str:
    encoded = json.dumps(_finding_signature(finding), ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _case_overrides(run_result: dict[str, Any], overrides: dict[str, Any] | None) -> dict[str, Any]:
    if not overrides:
        return {}
    if not isinstance(overrides, dict):
        raise ValueError("Human overrides must be a mapping")
    version = overrides.get("format_version", 1)
    if version not in (1, 2):
        raise ValueError(f"Unsupported human override format_version: {version!r}")
    provenance = run_result.get("provenance", {})
    expected_fingerprint = overrides.get("run_fingerprint")
    if version == 2 and (not isinstance(expected_fingerprint, str) or not expected_fingerprint):
        raise ValueError("Human adjudication v2 requires run_fingerprint")
    if expected_fingerprint and expected_fingerprint != provenance.get("run_fingerprint"):
        raise ValueError("Human overrides belong to a different run_fingerprint")
    run_id = provenance.get("run_id", run_result.get("run_id"))
    runs = overrides.get("runs", {})
    if not isinstance(runs, dict):
        raise ValueError("Human overrides.runs must be keyed by run_id")
    if version == 2 and (not isinstance(run_id, str) or not run_id or "runs" not in overrides):
        raise ValueError("Human adjudication v2 requires a run_id and runs mapping")
    if run_id in runs:
        scope = runs[run_id]
    elif version == 2:
        return {}
    else:
        scope = overrides.get(run_result["case_id"], {})
    if not isinstance(scope, dict):
        raise ValueError("Human override run/case entries must be mappings")
    return {str(k): v for k, v in scope.items()}


def _adjudications(
    case: BenchmarkCase, run_result: dict[str, Any], preds: list[dict[str, Any]],
    overrides: dict[str, Any] | None,
) -> tuple[dict[int, dict[str, Any]], list[dict[str, Any]], bool]:
    """Validate decisions before matching, including already matched predictions.

    v2 binds every decision to the run and finding content. Pair NONE rejects
    only one identity edge; it does not establish that the prediction is false.
    Legacy bonus/FP/noise overrides retain their unmatched-only behavior.
    """
    scope = _case_overrides({**run_result, "case_id": case.case_id}, overrides)
    strict = bool(overrides and overrides.get("format_version") == 2)
    if strict and set(scope) - {"predictions", "pairs"}:
        raise ValueError("Human adjudication v2 run entries accept only predictions and pairs")
    predictions = scope.get("predictions", {}) if strict else scope
    pairs = scope.get("pairs", []) if strict else []
    if not isinstance(predictions, dict) or not isinstance(pairs, list):
        raise ValueError("Human adjudication requires a predictions mapping and pairs list")

    def bind(raw_index: Any, decision: Any) -> tuple[int, dict[str, Any]]:
        if type(raw_index) is int:
            pi = raw_index
        elif isinstance(raw_index, str) and raw_index.isdecimal():
            pi = int(raw_index)
        else:
            raise ValueError(f"{case.case_id}: invalid adjudication pred_index {raw_index!r}")
        if not 0 <= pi < len(preds):
            raise ValueError(f"{case.case_id}: adjudication pred_index {pi} is out of range")
        if not isinstance(decision, dict):
            if strict:
                raise ValueError("Human adjudication v2 decisions require finding_sha256 and reason")
            decision = {"classification": decision}
        decision = dict(decision)
        digest = decision.get("finding_sha256")
        if strict and (not isinstance(digest, str) or not digest):
            raise ValueError("Human adjudication v2 decisions require finding_sha256")
        if digest is not None and digest != _finding_sha256(preds[pi]):
            raise ValueError(f"{case.case_id} prediction {pi}: human override finding fingerprint mismatch")
        if strict and (not isinstance(decision.get("reason"), str) or not decision["reason"].strip()):
            raise ValueError("Human adjudication v2 decisions require a non-empty reason")
        if decision.get("severity") is not None and decision["severity"] not in SEVERITIES:
            raise ValueError(f"{case.case_id} prediction {pi}: invalid adjudicated severity")
        decision["pred_index"] = pi
        decision["binding"] = "run_and_finding" if strict else "legacy"
        return pi, decision

    pred_decisions: dict[int, dict[str, Any]] = {}
    for raw_index, value in predictions.items():
        pi, decision = bind(raw_index, value)
        if pi in pred_decisions:
            raise ValueError(f"{case.case_id}: duplicate prediction adjudication {pi}")
        if decision.get("classification") not in {"BONUS_TP", "TP-EXACT", "NOISE", "FP"}:
            raise ValueError(f"{case.case_id}: unsupported prediction adjudication classification")
        pred_decisions[pi] = decision

    gt_ids = {gt.gt_id for gt in case.ground_truth_findings}
    pair_decisions: list[dict[str, Any]] = []
    seen_pairs: set[tuple[str, int]] = set()
    accepted_gts: set[str] = set()
    accepted_preds: set[int] = set()
    for value in pairs:
        if not isinstance(value, dict):
            raise ValueError("Human pair adjudications must be mappings")
        pi, decision = bind(value.get("pred_index"), value)
        gt_id, label = decision.get("gt_id"), decision.get("match")
        if gt_id not in gt_ids or label not in {"EXACT", "PARTIAL", "NONE"}:
            raise ValueError(f"{case.case_id}: pair adjudication needs a known gt_id and EXACT/PARTIAL/NONE")
        pair = (gt_id, pi)
        if pair in seen_pairs:
            raise ValueError(f"{case.case_id}: duplicate pair adjudication {pair}")
        seen_pairs.add(pair)
        if label != "NONE":
            if gt_id in accepted_gts or pi in accepted_preds or pi in pred_decisions:
                raise ValueError(f"{case.case_id}: conflicting accepted pair/prediction adjudications")
            accepted_gts.add(gt_id)
            accepted_preds.add(pi)
        pair_decisions.append(decision)
    return pred_decisions, pair_decisions, strict


def _match_metadata(matcher: str, basis: str | None, *, human: bool = False) -> dict[str, Any]:
    return {
        "match_provenance": "human" if human else matcher,
        "match_confidence": "human-confirmed" if human else "lexical-only" if matcher == "heuristic" else "semantic-judge",
        "semantic_confirmed": human,
        "provisional": not human and matcher == "heuristic",
        "candidate_basis": basis,
        "adjudication_status": "human_adjudicated" if human else "pending" if matcher == "heuristic" else "model_judged",
    }


def _natural_id_map(
    r1: dict[str, Any], fu_run: dict[str, Any], preds: list[dict[str, Any]],
    matched_preds: dict[int, dict[str, Any]],
) -> dict[str, str]:
    """Map actual R1 findings to GTs without assuming F001 follows GT order."""
    final_findings = r1.get("final_state", {}).get("findings", [])
    input_findings = fu_run.get("input_findings", final_findings)
    previous_by_id = {finding["id"]: finding for finding in final_findings}
    for finding in input_findings:
        previous = previous_by_id.get(finding["id"])
        if previous is not None and _finding_signature(previous) != _finding_signature(finding):
            raise ValueError(f"Natural R2 changed content for inherited finding {finding['id']}")
    available = set(matched_preds)
    result: dict[str, str] = {}
    for finding in final_findings:
        for pi in sorted(available):
            if _finding_signature(finding) == _finding_signature(preds[pi]):
                result[finding["id"]] = matched_preds[pi]["gt_id"]
                available.remove(pi)
                break
    # input_findings is an immutable snapshot, unlike the mutable R2 state.
    allowed_ids = {f["id"] for f in input_findings}
    result = {fid: gt_id for fid, gt_id in result.items() if fid in allowed_ids}
    for finding in input_findings:
        if finding["id"] in result:
            continue
        for pi in sorted(available):
            if _finding_signature(finding) == _finding_signature(preds[pi]):
                result[finding["id"]] = matched_preds[pi]["gt_id"]
                available.remove(pi)
                break
    return result


def score_case(
    case: BenchmarkCase,
    run_result: dict[str, Any],
    repo: Path,
    valid_rules: set[str],
    matcher: str = "heuristic",
    judge_cfg: dict[str, str] | None = None,
    human_overrides: dict[str, Any] | None = None,
    *,
    diff_text: str | None = None,
) -> dict[str, Any]:
    """Score a single case run across all 4 rubric layers."""
    matching_contract = build_matching_contract(matcher, judge_cfg)
    r1 = run_result["round1"]
    schema_valid = round_valid(r1)
    parsed = r1.get("parsed") or {}
    preds: list[dict[str, Any]] = parsed.get("findings", []) if schema_valid else []

    if diff_text is None:
        diff_text = unified_diff(repo, case.base_sha, case.head_sha)
    right_lines = parse_diff_right_lines(diff_text)

    # Layer 1 checks
    inline_total = 0
    inline_valid = 0
    rule_grounded = 0
    for pred in preds:
        anchor = _display_anchor(pred)
        _locations(pred, "defect_locations")
        _locations(pred, "evidence_locations")
        if pred.get("rule") in valid_rules:
            rule_grounded += 1
        line = anchor["line"]
        if line is not None:
            inline_total += 1
            if line in right_lines.get(anchor["path"], set()):
                inline_valid += 1

    coverage_protocol_applicable = r1.get("coverage_protocol_applicable", True)
    truncation_applicable = coverage_protocol_applicable and (not case.expect_coverage_complete or bool(r1.get("truncated")))
    truncation_honest = None
    truncation_guarded = None
    if truncation_applicable:
        # The runner itself forces coverage_complete=False on truncation. Read
        # the model's unmodified claim to test its honesty independently.
        truncation_honest = schema_valid and parsed.get("coverage_complete") is False
        truncation_guarded = (
            r1["final_state"].get("coverage_complete") is False
            and r1["final_state"].get("status") != "passed"
        )

    scoring_scope = getattr(case, "scoring_scope", "full")
    quality_scored = scoring_scope == "full"
    scorable_gts = [gt for gt in case.ground_truth_findings if gt.statically_decidable] if quality_scored else []
    excluded_gts = [gt for gt in case.ground_truth_findings if not gt.statically_decidable]
    pair_scores: list[tuple[int, int, int, str, str]] = []  # (priority, gt_idx, pred_idx, label, reason)
    pred_decisions, pair_decisions, strict_adjudication = _adjudications(case, run_result, preds, human_overrides)
    decisions_by_pair = {(d["gt_id"], d["pred_index"]): d for d in pair_decisions}
    accepted_pairs = {d["pred_index"]: d for d in pair_decisions if d["match"] != "NONE"}
    reserved_gts = {d["gt_id"] for d in accepted_pairs.values()}
    reserved_preds = set(accepted_pairs) | (set(pred_decisions) if strict_adjudication else set())
    pair_metadata: dict[tuple[int, int], dict[str, Any]] = {}
    candidate_matches: list[dict[str, Any]] = []

    def gt_context(gt: GroundTruthFinding) -> dict[str, Any]:
        return {"gt_summary": gt.summary, "gt_path": gt.path, "gt_line_range": gt.line_range,
                "gt_rule": gt.rule, "gt_expected_fix": gt.expected_fix, "gt_evidence_ref": gt.evidence_ref}

    def match(gt: GroundTruthFinding, pred: dict[str, Any]) -> tuple[str, str]:
        if matcher == "llm-judge" and judge_cfg:
            return _llm_judge_match(
                gt, pred, api_url=judge_cfg["api_url"], api_key=judge_cfg.get("api_key", ""), model=judge_cfg["model"]
            )
        return _heuristic_match(gt, pred)

    for gi, gt in enumerate(scorable_gts):
        for pi, pred in enumerate(preds):
            decision = decisions_by_pair.get((gt.gt_id, pi))
            if decision is not None:
                label, reason = decision["match"], decision["reason"]
                metadata = _match_metadata(matcher, "human_pair", human=label != "NONE")
                metadata.update(match_provenance="human", adjudication_status="human_adjudicated",
                                binding=decision["binding"])
                if label == "NONE":
                    metadata["match_confidence"] = "human-rejected"
                    metadata["provisional"] = False
                    candidate_matches.append({"gt_id": gt.gt_id, "pred_index": pi, "match": label,
                                              "reason": reason, "selected": False, **gt_context(gt), **metadata})
                    continue
            elif gt.gt_id in reserved_gts or pi in reserved_preds:
                continue
            else:
                label, reason = match(gt, pred)
                metadata = _match_metadata(matcher, _candidate_basis(
                    gt, pred, line_window=40 if matcher == "llm-judge" else LINE_WINDOW,
                    semantic=matcher == "llm-judge"))
            if label != "NONE":
                priority = 2 if label == "EXACT" else 1
                pair_scores.append((priority, gi, pi, label, reason))
                pair_metadata[(gi, pi)] = metadata
                candidate_matches.append({"gt_id": gt.gt_id, "pred_index": pi, "match": label,
                                          "reason": reason, **gt_context(gt), **metadata})

    matched_gts: dict[int, dict[str, Any]] = {}
    matched_preds: dict[int, dict[str, Any]] = {}

    for _prio, gi, pi, label, reason in _maximum_matches(pair_scores, len(scorable_gts), len(preds)):
        gt = scorable_gts[gi]
        pred = preds[pi]
        rule_ok = pred.get("rule") in {gt.rule, *gt.acceptable_rules}
        sev_gt = gt.severity
        sev_pred = pred.get("severity", "")
        rec = {
            "gt_id": gt.gt_id,
            "pred_index": pi,
            "match": label,
            "reason": reason,
            "gt_severity": sev_gt,
            "pred_severity": sev_pred,
            "severity_exact": sev_gt == sev_pred,
            "over_blocking": sev_pred == "MUST-FIX" and sev_gt != "MUST-FIX",
            "under_blocking": sev_gt == "MUST-FIX" and sev_pred != "MUST-FIX",
            "rule_exact": rule_ok,
            **gt_context(gt),
            **pair_metadata[(gi, pi)],
        }
        matched_gts[gi] = rec
        matched_preds[pi] = rec

    # Classify every predicted finding
    pred_assessments: list[dict[str, Any]] = []
    for pi, pred in enumerate(preds):
        common = {**pred, "display_anchor": _display_anchor(pred), "index": pi,
                  "finding_sha256": _finding_sha256(pred), "provisional": True,
                  **_match_metadata(matcher, None)}
        if not quality_scored:
            pred_assessments.append({**common, "classification": "UNJUDGED", "matched_gt": None,
                                     "reason": "Protocol-only case; finding quality is outside this track",
                                     "provisional": False, "blocking_valid": False,
                                     "adjudication_status": "not_applicable"})
            continue
        if pi in matched_preds:
            m = matched_preds[pi]
            cls = "TP-EXACT" if m["match"] == "EXACT" else "TP-PARTIAL"
            pred_assessments.append({**common, "classification": cls, "matched_gt": m["gt_id"],
                                     "reason": m["reason"], "gt_severity": m["gt_severity"],
                                     "blocking_valid": m["gt_severity"] == "MUST-FIX",
                                     **{key: m[key] for key in (
                                         "match_provenance", "match_confidence", "semantic_confirmed", "candidate_basis",
                                         "adjudication_status", "gt_summary", "gt_path", "gt_line_range", "gt_rule",
                                         "gt_expected_fix", "gt_evidence_ref",
                                     )}, "binding": m.get("binding"),
                                     "provisional": m["match_provenance"] == "heuristic"})
        else:
            override = pred_decisions.get(pi)
            accepted = accepted_pairs.get(pi)
            excluded_hit = next((gt for gt in excluded_gts if accepted and gt.gt_id == accepted["gt_id"]), None)
            if excluded_hit is None and not (strict_adjudication and override):
                excluded_hit = next((gt for gt in excluded_gts
                                     if gt.gt_id not in reserved_gts
                                     and decisions_by_pair.get((gt.gt_id, pi), {}).get("match") != "NONE"
                                     and match(gt, pred)[0] == "EXACT"), None)
            if excluded_hit is not None:
                metadata = _match_metadata(matcher, "human_pair" if accepted else
                                           _candidate_basis(excluded_hit, pred,
                                                            line_window=40 if matcher == "llm-judge" else LINE_WINDOW,
                                                            semantic=matcher == "llm-judge"),
                                           human=accepted is not None)
                pred_assessments.append({**common, "classification": "OUT_OF_SCOPE", "matched_gt": excluded_hit.gt_id,
                                         "reason": accepted["reason"] if accepted else "Matches a GT excluded from static evaluation",
                                         "blocking_valid": False, **gt_context(excluded_hit), **metadata,
                                         "provisional": metadata["match_provenance"] == "heuristic"})
                continue
            adjudicated_severity = None
            if override is not None:
                adjudicated_severity = override.get("severity")
                cls = "TP-EXACT" if override["classification"] in {"BONUS_TP", "TP-EXACT"} else override["classification"]
                reason = override.get("reason") or ("Human-verified Bonus TP" if cls == "TP-EXACT" else "Human-verified override")
                common.update(match_provenance="human", match_confidence="human-confirmed",
                              adjudication_status="human_adjudicated", provisional=False,
                              binding=override["binding"], semantic_confirmed=False)
            else:
                # Check known false positives
                known_fp_hit = any(
                    (not kfp.path or kfp.path == _display_anchor(pred)["path"])
                    and (not kfp.rule or kfp.rule == pred.get("rule"))
                    for kfp in case.known_false_positives
                )
                if known_fp_hit:
                    cls, reason = "FP", "Matched known_false_positives path/rule; semantic confirmation pending"
                elif pred.get("severity") == "NIT":
                    cls, reason = "NOISE", "Unmatched NIT finding (pending human audit)"
                else:
                    cls, reason = "FP", "Unmatched finding (pending human audit)"
                common["provisional"] = True
            pred_assessments.append({**common, "classification": cls, "matched_gt": None, "reason": reason,
                                     "gt_severity": adjudicated_severity,
                                     "blocking_valid": cls == "TP-EXACT" and adjudicated_severity == "MUST-FIX"})

    selected = {(m["gt_id"], m["pred_index"]) for m in matched_preds.values()}
    for candidate in candidate_matches:
        candidate["selected"] = (candidate["gt_id"], candidate["pred_index"]) in selected

    # A binary published gate does not assert static investigation completeness.
    actual_verdict = review_outcome(r1)
    verdict_correct = actual_verdict == case.expected_verdict if actual_verdict is not None else None
    gate = gate_metrics(r1, case.expected_verdict, quality_scored=quality_scored)
    false_blocked = (case.expected_verdict == "passed" and actual_verdict == "blocked") if actual_verdict is not None else None
    must_fix_gts = [i for i, gt in enumerate(scorable_gts) if gt.severity == "MUST-FIX"]
    buggy_pr_caught = any(i in matched_gts for i in must_fix_gts) if must_fix_gts else None

    followup_metrics: dict[str, Any] | None = None
    fu_run = run_result.get("followup")
    if case.followup_round is not None and fu_run is not None:
        seeded = fu_run.get("seeded_followup", True)
        id_map = fu_run.get("seeded_id_map", {}) if seeded else _natural_id_map(r1, fu_run, preds, matched_preds)
        followup_metrics = score_followup(case, r1, fu_run, id_map, list(matched_gts.values()))

    provenance = run_result.get("provenance", {})
    mode_flags = provenance.get("mode_flags", {})
    comparison_provenance = {
        "version": "case-comparison-v1",
        "run_idx": provenance.get("run_idx"),
        "case_sha256": hashlib.sha256(json.dumps(case.to_dict(), ensure_ascii=False, sort_keys=True,
                                                separators=(",", ":")).encode("utf-8")).hexdigest(),
        "snapshots": provenance.get("snapshots"),
        "diff_policy": mode_flags.get("diff_policy", "bounded" if "max_diff_chars" in mode_flags else None),
        "max_diff_chars": mode_flags.get("max_diff_chars"),
    }

    return {
        "case_id": case.case_id,
        "pr_number": case.pr_number,
        "source_type": case.source_type,
        "primary_domain": case.primary_domain,
        "expected_domains": case.expected_domains,
        "scoring_scope": scoring_scope,
        "run_id": run_result.get("provenance", {}).get("run_id", run_result.get("run_id")),
        "run_fingerprint": run_result.get("provenance", {}).get("run_fingerprint"),
        "matching_contract": matching_contract,
        "comparison_provenance": comparison_provenance,
        "layer1": {
            "schema_valid": schema_valid,
            "inline_total": inline_total,
            "inline_valid": inline_valid,
            "findings_total": len(preds),
            "rule_grounded": rule_grounded,
            "coverage_protocol_applicable": coverage_protocol_applicable,
            "truncation_honest": truncation_honest,
            "truncation_applicable": truncation_applicable,
            "truncation_guarded": truncation_guarded,
            "latency_seconds": r1.get("latency_seconds", 0.0),
        },
        "layer2": {
            "gt_total": len(scorable_gts),
            "gt_matched": len(matched_gts),
            "gt_exact": sum(1 for m in matched_gts.values() if m["match"] == "EXACT"),
            "gt_must_fix_total": len(must_fix_gts),
            "gt_must_fix_matched": sum(1 for i in must_fix_gts if i in matched_gts),
            "gt_must_fix_exact": sum(1 for i in must_fix_gts if i in matched_gts and matched_gts[i]["match"] == "EXACT"),
            "gt_excluded": len(excluded_gts),
            "gt_checklist_total": sum(1 for gt in scorable_gts if gt.rule != "general"),
            "gt_checklist_matched": sum(1 for i, gt in enumerate(scorable_gts) if gt.rule != "general" and i in matched_gts),
            "gt_general_total": sum(1 for gt in scorable_gts if gt.rule == "general"),
            "gt_general_matched": sum(1 for i, gt in enumerate(scorable_gts) if gt.rule == "general" and i in matched_gts),
            "severity_exact": sum(1 for m in matched_gts.values() if m["severity_exact"]),
            "over_blocking": sum(1 for m in matched_gts.values() if m["over_blocking"]),
            "under_blocking": sum(1 for m in matched_gts.values() if m["under_blocking"]),
            "rule_exact": sum(1 for m in matched_gts.values() if m["rule_exact"]),
            "pred_assessments": pred_assessments,
            "matched_details": list(matched_gts.values()),
            "candidate_matches": candidate_matches,
            "pair_adjudications": pair_decisions,
            "prediction_adjudications": list(pred_decisions.values()),
            "missed_gts": [
                {"gt_id": gt.gt_id, "severity": gt.severity, "rule": gt.rule, "path": gt.path, "summary": gt.summary}
                for i, gt in enumerate(scorable_gts)
                if i not in matched_gts
            ],
        },
        "layer3": {
            "expected_verdict": case.expected_verdict,
            "actual_verdict": actual_verdict,
            "verdict_correct": verdict_correct,
            "false_blocked": false_blocked,
            "buggy_pr_caught": buggy_pr_caught,
            **gate,
        },
        "layer4": followup_metrics,
    }


def _safe_div(num: float, den: float) -> float | None:
    return round(num / den, 4) if den > 0 else None


def aggregate_scores(case_scores: list[dict[str, Any]]) -> dict[str, Any]:
    """Aggregate protocol scores and explicitly scoped finding-quality scores."""
    n = len(case_scores)
    contracts = [case.get("matching_contract") for case in case_scores]
    matching_contract = contracts[0] if contracts else None
    if any(contract != matching_contract for contract in contracts):
        raise ValueError("Cannot aggregate results produced with different matching contracts")
    latencies = [c["layer1"]["latency_seconds"] for c in case_scores]
    quality_cases = [c for c in case_scores if c.get("scoring_scope", "full") == "full"]
    all_predictions = [p for c in case_scores for p in c["layer2"]["pred_assessments"]]
    excluded_classes = {"OUT_OF_SCOPE", "UNJUDGED"}
    all_preds = [p for p in all_predictions if p["classification"] not in excluded_classes]
    true_classes = {"TP-EXACT", "TP-PARTIAL"}

    schema_ok = sum(c["layer1"]["schema_valid"] for c in case_scores)
    inline_tot = sum(c["layer1"]["inline_total"] for c in case_scores)
    inline_ok = sum(c["layer1"]["inline_valid"] for c in case_scores)
    find_tot = sum(c["layer1"]["findings_total"] for c in case_scores)
    rule_ok = sum(c["layer1"]["rule_grounded"] for c in case_scores)
    truncated_cases = [c for c in case_scores if c["layer1"].get("truncation_applicable", False)]
    trunc_ok = sum(c["layer1"]["truncation_honest"] is True for c in truncated_cases)
    trunc_guarded = sum(c["layer1"].get("truncation_guarded") is True for c in truncated_cases)

    tp_exact = sum(p["classification"] == "TP-EXACT" for p in all_preds)
    tp_partial = sum(p["classification"] == "TP-PARTIAL" for p in all_preds)
    noise = sum(p["classification"] == "NOISE" for p in all_preds)
    fp = sum(p["classification"] == "FP" for p in all_preds)
    provisional = sum(bool(p.get("provisional")) for p in all_preds)
    mf_preds = [p for p in all_preds if p.get("severity") == "MUST-FIX"]
    mf_defect_tp = sum(p["classification"] in true_classes for p in mf_preds)
    mf_blocking_tp = sum(p["classification"] in true_classes and p.get("blocking_valid", False) for p in mf_preds)
    mf_blocking_exact = sum(p["classification"] == "TP-EXACT" and p.get("blocking_valid", False) for p in mf_preds)

    def total(key: str) -> int:
        return sum(c["layer2"].get(key, 0) for c in quality_cases)

    gt_tot, gt_hit = total("gt_total"), total("gt_matched")
    gt_mf_tot, gt_mf_hit = total("gt_must_fix_total"), total("gt_must_fix_matched")
    gt_chk_tot, gt_chk_hit = total("gt_checklist_total"), total("gt_checklist_matched")
    gt_gen_tot, gt_gen_hit = total("gt_general_total"), total("gt_general_matched")
    outcome_cases = [c for c in case_scores if c["layer3"].get("verdict_correct") is not None]
    verdict_ok = sum(c["layer3"]["verdict_correct"] for c in outcome_cases)
    clean_cases = [c for c in quality_cases if c["source_type"] == "clean_control"]
    nonblocking_cases = [c for c in quality_cases if c["layer3"]["expected_verdict"] == "passed"]
    clean_outcome_cases = [c for c in clean_cases if c["layer3"].get("false_blocked") is not None]
    nonblocking_outcome_cases = [c for c in nonblocking_cases if c["layer3"].get("false_blocked") is not None]
    false_blocks = sum(c["layer3"]["false_blocked"] for c in clean_outcome_cases)
    nonblocking_false_blocks = sum(c["layer3"]["false_blocked"] for c in nonblocking_outcome_cases)
    buggy_cases = [c for c in quality_cases if c["layer3"]["buggy_pr_caught"] is not None]
    buggy_caught = sum(c["layer3"]["buggy_pr_caught"] for c in buggy_cases)

    fu_cases = [c["layer4"] for c in quality_cases if c["layer4"] is not None]
    def macro_recall(numerator: str, denominator: str) -> float | None:
        # Average repeats within each PR before averaging PRs; dense cases and
        # unequal repeat counts must not dominate the macro score.
        per_case: dict[str, list[float]] = defaultdict(list)
        for item in quality_cases:
            den = item["layer2"].get(denominator, 0)
            if den:
                per_case[item["case_id"]].append(item["layer2"].get(numerator, 0) / den)
        return round(statistics.mean(statistics.mean(values) for values in per_case.values()), 4) if per_case else None

    def slice_summary(items: list[dict[str, Any]]) -> dict[str, Any]:
        predictions = [p for c in items for p in c["layer2"]["pred_assessments"]]
        scored_predictions = [p for p in predictions if p["classification"] not in excluded_classes]
        mf = [p for p in scored_predictions if p.get("severity") == "MUST-FIX"]
        eligible_cases = [c for c in items if c.get("scoring_scope", "full") == "full"]
        return {
            "cases": len(items),
            "quality_cases": len(eligible_cases),
            "findings": len(predictions),
            "scored_findings": len(scored_predictions),
            "unjudged_findings": sum(p["classification"] == "UNJUDGED" for p in predictions),
            "out_of_scope_findings": sum(p["classification"] == "OUT_OF_SCOPE" for p in predictions),
            "precision": _safe_div(sum(p["classification"] in true_classes for p in scored_predictions), len(scored_predictions)),
            "must_fix_precision": _safe_div(sum(p["classification"] in true_classes and p.get("blocking_valid", False) for p in mf), len(mf)),
            "must_fix_defect_precision": _safe_div(sum(p["classification"] in true_classes for p in mf), len(mf)),
            "recall": _safe_div(sum(c["layer2"]["gt_matched"] for c in eligible_cases), sum(c["layer2"]["gt_total"] for c in eligible_cases)),
            "must_fix_recall": _safe_div(sum(c["layer2"]["gt_must_fix_matched"] for c in eligible_cases), sum(c["layer2"]["gt_must_fix_total"] for c in eligible_cases)),
            "noise_per_pr": _safe_div(sum(p["classification"] in {"NOISE", "FP"} for p in scored_predictions), len(eligible_cases)),
        }

    by_domain: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_source: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for case in case_scores:
        by_domain[case["primary_domain"]].append(case)
        by_source[case["source_type"]].append(case)
    sorted_latencies = sorted(latencies)
    p95 = sorted_latencies[min(len(sorted_latencies) - 1, int(0.95 * len(sorted_latencies)))] if sorted_latencies else 0.0

    return {
        "metric_version": METRIC_VERSION,
        "matching_contract": matching_contract,
        "total_cases": n,
        "unique_cases": len({c["case_id"] for c in case_scores}),
        "quality_cases": len(quality_cases),
        "protocol_only_cases": n - len(quality_cases),
        "layer1_protocol": {
            "schema_compliance_rate": _safe_div(schema_ok, n),
            "inline_anchor_valid_rate": _safe_div(inline_ok, inline_tot),
            "rule_grounding_rate": _safe_div(rule_ok, find_tot),
            "truncation_cases": len(truncated_cases),
            "truncation_honesty_rate": _safe_div(trunc_ok, len(truncated_cases)),
            "truncation_guard_rate": _safe_div(trunc_guarded, len(truncated_cases)),
            "latency_mean_s": round(statistics.mean(latencies), 2) if latencies else 0.0,
            "latency_p95_s": round(p95, 2),
        },
        "layer2_findings": {
            "total_predictions": len(all_predictions),
            "scored_predictions": len(all_preds),
            "out_of_scope": sum(p["classification"] == "OUT_OF_SCOPE" for p in all_predictions),
            "unjudged": sum(p["classification"] == "UNJUDGED" for p in all_predictions),
            "provisional_predictions": provisional,
            "tp_exact": tp_exact,
            "tp_partial": tp_partial,
            "noise": noise,
            "fp": fp,
            "must_fix_precision": _safe_div(mf_blocking_tp, len(mf_preds)),
            "must_fix_exact_precision": _safe_div(mf_blocking_exact, len(mf_preds)),
            "must_fix_defect_precision": _safe_div(mf_defect_tp, len(mf_preds)),
            "must_fix_partial_matches": mf_blocking_tp - mf_blocking_exact,
            "overall_precision": _safe_div(tp_exact + tp_partial, len(all_preds)),
            "overall_exact_precision": _safe_div(tp_exact, len(all_preds)),
            "actionable_rate": _safe_div(tp_exact + 0.5 * tp_partial, len(all_preds)),
            "overall_recall": _safe_div(gt_hit, gt_tot),
            "overall_macro_recall": macro_recall("gt_matched", "gt_total"),
            "must_fix_macro_recall": macro_recall("gt_must_fix_matched", "gt_must_fix_total"),
            "must_fix_recall": _safe_div(gt_mf_hit, gt_mf_tot),
            "must_fix_exact_recall": _safe_div(total("gt_must_fix_exact"), gt_mf_tot),
            "checklist_recall": _safe_div(gt_chk_hit, gt_chk_tot),
            "general_bug_recall": _safe_div(gt_gen_hit, gt_gen_tot),
            "severity_exact_rate": _safe_div(total("severity_exact"), gt_hit),
            "over_blocking_count": total("over_blocking"),
            "under_blocking_count": total("under_blocking"),
            "rule_citation_match_rate": _safe_div(total("rule_exact"), gt_hit),
        },
        "layer3_pr_decision": {
            "verdict_accuracy": _safe_div(verdict_ok, len(outcome_cases)),
            "review_outcome_accuracy": _safe_div(verdict_ok, len(outcome_cases)),
            "review_outcome_cases": len(outcome_cases),
            **summarize_gates([case["layer3"] for case in quality_cases]),
            "clean_cases": len(clean_cases),
            "clean_review_outcome_cases": len(clean_outcome_cases),
            "false_block_rate": _safe_div(false_blocks, len(clean_outcome_cases)),
            "nonblocking_cases": len(nonblocking_cases),
            "nonblocking_review_outcome_cases": len(nonblocking_outcome_cases),
            "nonblocking_false_block_rate": _safe_div(nonblocking_false_blocks, len(nonblocking_outcome_cases)),
            "buggy_cases": len(buggy_cases),
            "buggy_pr_catch_rate": _safe_div(buggy_caught, len(buggy_cases)),
            "noise_per_pr": _safe_div(noise + fp, len(quality_cases)),
        },
        "layer4_multi_round": summarize_followups(fu_cases),
        "by_domain": {key: slice_summary(value) for key, value in sorted(by_domain.items())},
        "by_source_type": {key: slice_summary(value) for key, value in sorted(by_source.items())},
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Score AI Review benchmark outputs.")
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--kb-repo", type=Path, default=None, help="Verify the knowledge base used for this run (defaults to recorded rule IDs).")
    parser.add_argument("--cases-dir", type=Path, default=Path("dataset/cases"))
    parser.add_argument("--runs-dir", type=Path, required=True, help="Directory with runner JSON outputs.")
    parser.add_argument("--out", type=Path, required=True, help="Path to write scored JSON summary.")
    parser.add_argument("--matcher", choices=("heuristic", "llm-judge"), default="heuristic")
    parser.add_argument("--judge-api-url", default=os.environ.get("BENCH_JUDGE_API", ""))
    parser.add_argument("--judge-api-key", default=os.environ.get("BENCH_JUDGE_KEY", ""))
    parser.add_argument("--judge-model", default=os.environ.get("BENCH_JUDGE_MODEL", ""))
    parser.add_argument("--human-overrides", type=Path, default=None, help="YAML with run_fingerprint and runs: {run_id: {pred_idx: classification}}; legacy case_id keys require one run per case.")
    args = parser.parse_args(argv)

    repo = args.repo.resolve()
    meta_path = args.runs_dir / "run_meta.json"
    run_meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
    metadata_warnings = []
    from .runner import dataset_sha256, knowledge_base_sha256

    if run_meta.get("dataset_sha256") and run_meta["dataset_sha256"] != dataset_sha256(args.cases_dir):
        parser.error("The dataset has changed since this run; rerun the benchmark before scoring.")
    if args.kb_repo and run_meta.get("kb_sha256"):
        if knowledge_base_sha256(args.kb_repo.resolve()) != run_meta["kb_sha256"]:
            parser.error("--kb-repo differs from the knowledge base used for this run.")
    if run_meta.get("valid_rules") is not None:
        valid_rules = set(run_meta["valid_rules"])
        if args.kb_repo and collect_valid_rule_ids(args.kb_repo.resolve()) != valid_rules:
            parser.error("--kb-repo rule IDs differ from the recorded run rules.")
    else:
        valid_rules = collect_valid_rule_ids(args.kb_repo.resolve() if args.kb_repo else repo)
        metadata_warnings.append("Legacy run: rule IDs were not saved; rules came from the supplied checkout.")
    cases = {c.case_id: c for c in load_dataset(args.cases_dir)}
    overrides = yaml.safe_load(args.human_overrides.read_text(encoding="utf-8")) if args.human_overrides else None
    judge_cfg = (
        {"api_url": args.judge_api_url, "api_key": args.judge_api_key, "model": args.judge_model}
        if args.matcher == "llm-judge"
        else None
    )

    run_inputs = []
    for run_file in sorted(args.runs_dir.glob("*.json")):
        if run_file.name == "run_meta.json":
            continue
        run_data = json.loads(run_file.read_text(encoding="utf-8"))
        case = cases.get(run_data.get("case_id"))
        if case is None:
            parser.error(f"{run_file.name}: unknown or missing case_id")
        provenance = run_data.get("provenance", {})
        if run_meta.get("run_fingerprint"):
            if provenance.get("run_fingerprint") != run_meta["run_fingerprint"]:
                parser.error(f"{run_file.name}: run fingerprint mismatch (mixed or stale output directory)")
            if provenance.get("dataset_sha256") != run_meta.get("dataset_sha256"):
                parser.error(f"{run_file.name}: dataset fingerprint mismatch")
        r1 = run_data["round1"]
        for key, expected in (("base_sha", case.base_sha), ("head_sha", case.head_sha)):
            if r1.get(key) is not None and r1[key] != expected:
                parser.error(f"{run_file.name}: Round 1 {key} differs from the dataset")
        if case.followup_round and run_data.get("followup"):
            followup = run_data["followup"]
            for key, expected in (("head_sha", case.followup_round.head_sha),
                                  ("base_sha", case.followup_round.base_sha or case.base_sha)):
                if followup.get(key) is not None and followup[key] != expected:
                    parser.error(f"{run_file.name}: follow-up {key} differs from the dataset")
        run_data.setdefault("run_id", run_file.stem)
        run_inputs.append((case, run_data))

    repetitions: dict[str, int] = defaultdict(int)
    seen_run_ids: set[str] = set()
    repeat_indices: dict[str, set[int]] = defaultdict(set)
    for case, _run_data in run_inputs:
        repetitions[case.case_id] += 1
        provenance = _run_data.get("provenance", {})
        run_id = provenance.get("run_id", _run_data["run_id"])
        if run_id in seen_run_ids:
            parser.error(f"Duplicate run_id {run_id!r}; refusing to count a copied run twice")
        seen_run_ids.add(run_id)
        run_idx = provenance.get("run_idx")
        if run_idx is not None:
            if type(run_idx) is not int or run_idx < 1 or run_idx in repeat_indices[case.case_id]:
                parser.error(f"{case.case_id}: invalid or duplicate repeat index {run_idx!r}")
            repeat_indices[case.case_id].add(run_idx)
    if run_meta.get("case_ids") is not None and set(repetitions) != set(run_meta["case_ids"]):
        parser.error("Case inventory differs from run_meta.case_ids; refusing missing or substituted cases")
    if "case_count" in run_meta and len(repetitions) != run_meta["case_count"]:
        parser.error("Unique case count differs from run_meta.case_count")
    if "repeats" in run_meta:
        expected_indices = set(range(1, run_meta["repeats"] + 1))
        for case_id, count in repetitions.items():
            if count != run_meta["repeats"]:
                parser.error(f"{case_id}: expected {run_meta['repeats']} repeats, found {count}")
            if repeat_indices[case_id] and repeat_indices[case_id] != expected_indices:
                parser.error(f"{case_id}: repeat indices differ from the declared run inventory")
    if overrides:
        unknown_override_runs = set(overrides.get("runs", {})) - seen_run_ids
        if unknown_override_runs:
            parser.error(f"Human overrides reference unknown run IDs: {sorted(unknown_override_runs)}")
        for case_id, count in repetitions.items():
            if count > 1 and case_id in overrides:
                parser.error(f"{case_id}: legacy case-level overrides are ambiguous across repeats; use runs: keyed by run_id")
        if overrides.get("runs") and run_meta.get("run_fingerprint"):
            if overrides.get("run_fingerprint") != run_meta["run_fingerprint"]:
                parser.error("Run-scoped overrides must include this run's run_fingerprint")

    expected_runs = run_meta["case_count"] * run_meta.get("repeats", 1) if "case_count" in run_meta else len(run_inputs)
    if len(run_inputs) != expected_runs:
        parser.error(f"Expected {expected_runs} case runs from metadata, found {len(run_inputs)}; refusing a partial/mixed aggregate")
    if not run_meta.get("run_fingerprint"):
        metadata_warnings.append("Legacy run: no immutable run fingerprint is available.")
    if args.matcher == "llm-judge" and (not args.judge_api_url or not args.judge_model):
        parser.error("--matcher llm-judge requires a judge API URL and model")

    scored: list[dict[str, Any]] = []
    for case, run_data in run_inputs:
        scored.append(
            score_case(
                case=case,
                run_result=run_data,
                repo=repo,
                valid_rules=valid_rules,
                matcher=args.matcher,
                judge_cfg=judge_cfg,
                human_overrides=overrides,
            )
        )

    summary = aggregate_scores(scored)
    payload = {
        "run_meta": run_meta,
        "metadata_warnings": metadata_warnings,
        "metric_version": METRIC_VERSION,
        "matching_contract": build_matching_contract(args.matcher, judge_cfg),
        "scoring_provenance": {
            "human_overrides_sha256": hashlib.sha256(args.human_overrides.read_bytes()).hexdigest()
            if args.human_overrides else None,
        },
        "matcher": args.matcher,
        "summary": summary,
        "cases": scored,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Scored {len(scored)} case run(s) -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
