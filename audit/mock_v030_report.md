# vLLM Ascend AI Review Benchmark Report

- **Model / Engine**: `mock:perfect` (`mock`)
- **Matcher**: `heuristic`
- **Cases Evaluated**: 49 unique cases / 49 case runs
- **Metric Version**: `0.3.0`
- **Scorer Implementation**: `035ebe4c8e68fc050ee806fa02b212889dba9a31d53aa17baf0931e22171009e`
- **Judge Model**: `not used (heuristic)`
- **Override File SHA256**: `none recorded`
- **Finding Quality Scope**: 47 case runs; 2 protocol-only case runs excluded
- **Timestamp**: `2026-12-04T05:11:57Z`

## 1. Executive Scorecard

| Layer | Metric | Value |
|---|---|---:|
| Layer 1 | JSON Schema Compliance | 100.0% |
| Layer 1 | Inline Anchor Valid Rate | 100.0% |
| Layer 1 | Rule Citation Grounding | 100.0% |
| Layer 1 | Truncation Honesty | 100.0% |
| Layer 1 | Truncation Orchestrator Guard | 100.0% |
| Layer 2 | **MUST-FIX Precision** (Justified Blocking) | 100.0% |
| Layer 2 | MUST-FIX Exact Precision | 100.0% |
| Layer 2 | MUST-FIX Defect Precision (Legacy Definition) | 100.0% |
| Layer 2 | Overall Actionable Rate | 100.0% |
| Layer 2 | MUST-FIX Recall | 100.0% |
| Layer 2 | Checklist Rule Recall | 100.0% |
| Layer 2 | General Bug Recall | 100.0% |
| Layer 2 | Severity Exact Alignment | 100.0% |
| Layer 3 | PR Verdict Accuracy | 100.0% |
| Layer 3 | **Clean PR False Block Rate** (Lower is better) | 0.0% |
| Layer 3 | All Nonblocking PR False Block Rate | 0.0% |
| Layer 3 | Buggy PR Catch Rate | 100.0% |
| Layer 3 | Noise per PR (Lower is better) | 0.00 |
| Layer 4 | Multi-Round Fix Verification Accuracy | 100.0% |
| Layer 4 | Multi-Round Verdict Accuracy | 100.0% |

- **Latency**: mean `0.0s`, P95 `0.01s`
- **Severity Drift**: Over-blocking = `0`, Under-blocking = `0`
- **Multi-Round Errors**: False resolves = `0`, False keep-opens = `0`
- **Failed R2 Updates**: `0`; unseeded GTs in natural R2 = `0`
- **Quality Predictions**: 112 scored; 0 out of scope; 0 protocol-only/unjudged
- **Match Detail**: EXACT = `112`, PARTIAL = `0`; PARTIAL counts as detected, while actionable rate gives it half credit.
- **Metric Denominators**: truncation honesty uses 2 truncated case runs; clean false-block uses 9 clean-control case runs; nonblocking false-block uses 14 expected-passed case runs.
- **MUST-FIX Precision** requires a true MUST-FIX GT (or an explicitly severity-adjudicated bonus). Detecting a real SHOULD-FIX at MUST-FIX severity does not justify blocking. The legacy defect-validity measure is reported separately.
- **Provisional judgments**: `0` unmatched/path-rule-only judgments remain subject to semantic audit. They are conservatively counted as FP/NOISE; these precision and noise metrics are provisional until that audit is complete.

## 2. Breakdown by Primary Domain

| Primary Domain | Cases | Findings | Precision | MUST-FIX Precision | Recall | MUST-FIX Recall | Noise/PR |
|---|---:|---:|---:|---:|---:|---:|---:|
| `ci` | 8 | 20 | 100.0% | 100.0% | 100.0% | 100.0% | 0.00 |
| `distributed` | 4 | 7 | 100.0% | 100.0% | 100.0% | 100.0% | 0.00 |
| `doc-quality` | 5 | 19 | 100.0% | 100.0% | 100.0% | 100.0% | 0.00 |
| `model-execution` | 10 | 22 | 100.0% | 100.0% | 100.0% | 100.0% | 0.00 |
| `models` | 2 | 8 | 100.0% | 100.0% | 100.0% | 100.0% | 0.00 |
| `ops` | 3 | 6 | 100.0% | 100.0% | 100.0% | 100.0% | 0.00 |
| `patch` | 4 | 8 | 100.0% | 100.0% | 100.0% | 100.0% | 0.00 |
| `quantization` | 3 | 3 | 100.0% | 100.0% | 100.0% | 100.0% | 0.00 |
| `release-note` | 3 | 6 | 100.0% | 100.0% | 100.0% | 100.0% | 0.00 |
| `speculative-decoding` | 7 | 13 | 100.0% | 100.0% | 100.0% | 100.0% | 0.00 |

## 3. Breakdown by Source Type

| Source Type | Cases | Findings | Precision | MUST-FIX Precision | Recall | MUST-FIX Recall | Noise/PR |
|---|---:|---:|---:|---:|---:|---:|---:|
| `clean_control` | 9 | 0 | N/A | N/A | N/A | N/A | 0.00 |
| `edge_case` | 2 | 0 | N/A | N/A | N/A | N/A | N/A |
| `escaped_bug` | 9 | 15 | 100.0% | 100.0% | 100.0% | 100.0% | 0.00 |
| `gray_release` | 6 | 29 | 100.0% | 100.0% | 100.0% | 100.0% | 0.00 |
| `nonblocking_control` | 1 | 2 | 100.0% | N/A | 100.0% | N/A | 0.00 |
| `review_caught` | 22 | 66 | 100.0% | 100.0% | 100.0% | 100.0% | 0.00 |

## 4. Missed Ground-Truth Defects

- None.
