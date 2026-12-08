"""Score completed, locally published R1s and natural R2s with the frozen official heuristic."""
from argparse import ArgumentParser
from collections import Counter
from datetime import datetime
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory


def read(path):
    return json.loads(path.read_text())


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def git(repo, *args):
    return subprocess.check_output(['git', '-C', str(repo), *args], text=True).strip()


def select_round(batch, pr, label, index):
    """Prefer the host publication receipt when copying only desensitized compact results."""
    if index is not None:
        row = index[pr, label]
        if row['status'] != 'published':
            return row['status'], None
        return 'published', batch / row['source']
    root = batch / 'runs' / str(pr) / label
    outcome = 'pending'
    for attempt in sorted(root.glob('attempt-*'), key=lambda p: int(p.name.split('-')[-1])):
        status_path = attempt / 'status.json'
        if not status_path.exists():
            outcome = 'started'
            continue
        status = read(status_path)
        if status['review_exit'] or status['redact_exit']:
            outcome = 'unsuccessful'
            continue
        if (attempt / 'artifact/publication/summary.json').is_file():
            return 'published', attempt
        outcome = 'missing_publication'
    return outcome, None


def publication(attempt, base, head):
    """Forward the native reporter body and finding IDs unchanged."""
    art = attempt / 'artifact'
    status = read(attempt / 'status.json')
    if status['review_exit'] or status['redact_exit']:
        raise ValueError(f'Failed execution or redaction: {attempt}')
    state = read(art / 'state.json')
    result = read(art / 'result.json')
    if (state['base'], state['head']) != (base, head):
        raise ValueError(f'Frozen PR snapshot mismatch: {attempt}')
    elapsed = (datetime.fromisoformat(status['ended_at']) - datetime.fromisoformat(status['started_at'])).total_seconds()
    return dict(parsed=result, final_state=state, latency_seconds=elapsed, truncated=False)


def main():
    ap = ArgumentParser(description=__doc__)
    ap.add_argument('batch', type=Path)
    ap.add_argument('dataset', type=Path)
    ap.add_argument('--git-repo', type=Path, help='Frozen Ascend bare repo, normally batch/inputs/ascend.git')
    ap.add_argument('--code-archive', type=Path, help='Frozen KB archive, normally batch/code.tar.gz')
    ap.add_argument('--out', type=Path, required=True, help='Write JSON with per-PR, per-finding and aggregate scores')
    args = ap.parse_args()
    root, ds = args.batch.resolve(), args.dataset.resolve()
    sys.path.insert(0, str(ds))
    from bench import git_utils, scorer
    from bench.schema import load_dataset
    repo = args.git_repo or root / 'inputs/ascend.git'
    archive = args.code_archive or root / 'code.tar.gz'
    experiment = read(root / 'experiment.json')
    if digest(archive) != experiment['code_archive_sha256'] or git(ds, 'rev-parse', 'HEAD') != experiment['dataset_commit']:
        raise ValueError('Supplied archive or dataset does not match this batch')
    cases = load_dataset(ds / 'dataset/cases')
    with TemporaryDirectory() as kb:
        with tarfile.open(archive) as tar:
            tar.extractall(kb, members=[m for m in tar if m.isfile() and m.name.startswith('.github/agent-review/') and m.name.endswith('.md')], filter='data')
        valid_rules = git_utils.collect_valid_rule_ids(Path(kb))
    index_file = root / 'jobs/results-index.json'
    index = {(r['pr'],r['round']): r for r in read(index_file)['rounds']} if index_file.exists() else None
    records, scores, matrix = [], [], Counter()
    for case in cases:
        rounds = [('R1', case.base_sha, case.head_sha)]
        if case.followup_round:
            rounds.append(('R2', case.followup_round.base_sha or case.base_sha, case.followup_round.head_sha))
        run = {}
        for label,base,head in rounds:
            status, attempt = select_round(root, case.pr_number, label, index)
            row = {'pr':case.pr_number, 'round':label, 'scoring_scope':case.scoring_scope, 'status':status}
            records.append(row)
            if not attempt:
                continue
            row['attempt'] = str(attempt.relative_to(root))
            observed = publication(attempt, base, head)
            if label == 'R1':
                run['round1'] = observed
            else:
                prev = read(attempt / 'artifact/previous-state.json')
                first = run['round1']['final_state']
                if (prev['base'], prev['head']) != (first['base'], first['head']):
                    raise ValueError(f'R2 does not continue successful R1: {attempt}')
                observed.update(input_findings=prev['findings'], seeded_followup=False)
                run['followup'] = observed
        if 'round1' in run:
            s = scorer.score_case(case, run, repo, valid_rules, matcher='heuristic')
            scores.append(s)
            matrix[case.expected_verdict,s['layer3']['actual_verdict']] += 1
    eligible = [s for s in scores if s['scoring_scope'] == 'full']
    raw = scorer.aggregate_scores(scores)
    static = raw['layer2_findings']
    gt = sum(s['layer2']['gt_total'] for s in eligible)
    verdict = lambda s: s['layer3']['verdict_correct']
    mf_preds = sum(p['severity']=='MUST-FIX' and p['classification'] not in ('OUT_OF_SCOPE','UNJUDGED') for s in eligible for p in s['layer2']['pred_assessments'])
    summary = {
        'round_outcomes':{label:dict(Counter(r['status'] for r in records if r['round']==label)) for label in ['R1','R2']},
        'verdict_matrix_expected_to_actual':{f'{a}->{b}':count for (a,b),count in sorted(matrix.items())},
        'verdict_correct':sum(map(verdict,scores)), 'verdict_scored':len(scores),
        'full_scope_verdict_correct':sum(map(verdict,eligible)), 'full_scope_cases':len(eligible),
        'protocol_only':[{**s['layer3'],'pr':s['pr_number'],'unjudged_findings':len(s['layer2']['pred_assessments'])} for s in scores if s['scoring_scope']=='protocol_only'],
        'static_gt':gt,'scored_predictions':static['scored_predictions'],'exact':static['tp_exact'],'partial_only':static['tp_partial'],
        'exact_precision':static['overall_exact_precision'],'exact_recall':static['tp_exact']/gt if gt else None,
        'exact_or_partial_precision':static['overall_precision'],'exact_or_partial_recall':static['overall_recall'],
        'provisional_unmatched_predictions':static['provisional_predictions'],
        'must_fix_eligible_predictions':mf_preds,'must_fix_gt':sum(s['layer2']['gt_must_fix_total'] for s in eligible),
        'must_fix_gt_exact':sum(s['layer2']['gt_must_fix_exact'] for s in eligible),
        'must_fix_gt_exact_or_partial':sum(s['layer2']['gt_must_fix_matched'] for s in eligible),
        'full_scope_gate_mismatches':[s['pr_number'] for s in eligible if not verdict(s)]
    }
    constraints = [
        'Only successful published + redacted attempts count. Unfinished and protocol-only denominators are explicit.',
        'Official heuristic applied unchanged to reporter body, path, line, severity and rule. EXACT/PARTIAL indicate lexical-location matches, not semantic confirmation. No model or manual override used.',
        'Unmatched findings stay provisional until individual adjudication. Historical analysis-final manual labels for other code were not reused.',
        'Historical cutoff was 80k, whereas this orchestrator reads the full diff and computes coverage from unfinished work. Historical truncation honesty/guard and raw schema compliance are not comparable; only observed coverage, gate and protocol-only verdict reported.',
        'Official inline-location calculation compares base directly with head, which can differ from the replay merge-base...head diff. Raw latency is wall clock of the complete attempt including setup/publication.',
        'Natural followup uses immutable prior-state finding IDs from the real R1, with no GT seeding. Missing R2 is unmeasured, not an incorrect fix check.'
    ]
    doc = {'dataset_commit':experiment['dataset_commit'],'code_sha256':digest(archive),'constraints':constraints,'summary':summary,'rounds':records,'official_raw_aggregate':raw,'official_case_scores':scores}
    args.out.write_text(json.dumps(doc,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(summary,ensure_ascii=False))


if __name__ == '__main__':
    main()
