# Unmatched AI Findings Audit Sheet (Bonus-TP vs FP Triage)

Review findings and record YAML overrides as `run_fingerprint: <fingerprint>` plus `runs: {run_id: {pred_idx: classification}}`.
For a durable override, use `{classification: BONUS_TP | NOISE | FP, finding_sha256: <hash>, severity: MUST-FIX | SHOULD-FIX | NIT}`.
A bonus needs explicit adjudicated MUST-FIX severity to receive justified-blocking credit. Legacy case-level keys are rejected when a case has repeated runs.
Then re-run `scorer.py --human-overrides <file>` and backfill confirmed defects into `dataset/cases/`. Protocol-only and OUT_OF_SCOPE items do not enter finding-quality scores.

Run fingerprint: `4cf4920d884fd15d41380dc58e9a2805aebbba3f81d254d3d9eeade16b4afb15`

No unmatched findings.
