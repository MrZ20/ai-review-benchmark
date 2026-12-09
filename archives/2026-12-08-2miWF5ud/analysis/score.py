import sys,json,tarfile
from pathlib import Path
from unittest.mock import patch
from datetime import datetime
bench=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(bench))
from bench import scorer
from bench.schema import load_dataset

folder=Path(__file__).parent
run=json.loads((folder/'results.json').read_text())
by={(row['pr'],row['round']):row for row in run['rounds']}
cases=load_dataset(bench/'dataset/cases')
def archived_context(pr, filename):
    path=folder.parent/'packages/run'/f'pr-{pr}-R1-attempt-1.tar.gz'
    with tarfile.open(path,'r:gz') as bundle:
        return bundle.extractfile(f'runs/{pr}/R1/attempt-1/artifact/context/{filename}').read().decode(errors='replace')
manifest=json.loads(archived_context(16012,'manifest.json'))
rules={'general'}|{r for f in manifest['knowledge_base']['rule_index'] for r in f['rules']}
def actual(row):
    assert row['gate'] in ('success','failure')
    assert ('ai-review-passed' in row['labels'])==(row['gate']=='success')
    return 'passed' if row['gate']=='success' else 'blocked'
def adapter(row):
    return {'parsed':row['result'],'final_state':{**row['state'],'gate_verdict':actual(row)},'seeded_followup':False,'latency_seconds':int(durations(row))}
def durations(row):
    return (datetime.fromisoformat(row['status']['ended_at'])-datetime.fromisoformat(row['status']['started_at'])).total_seconds()
out=[]
for c in cases:
    first=by[c.pr_number,'R1']
    assert (c.base_sha,c.head_sha)==(first['base'],first['reviewed'])
    adapted={'case_id':c.case_id,'round1':adapter(first)}
    if c.followup_round:
        follow=by[c.pr_number,'R2']
        assert (c.followup_round.base_sha or c.base_sha,c.followup_round.head_sha)==(follow['base'],follow['reviewed'])
        adapted['followup']=adapter(follow)
    raw=archived_context(c.pr_number,'pr/raw.diff')
    with patch.object(scorer,'unified_diff',return_value=raw),patch.object(scorer,'_classify_verdict',side_effect=lambda s:s['gate_verdict']):
        out.append(scorer.score_case(c,adapted,folder,rules))
out.sort(key=lambda c:c['pr_number'])
(folder/'scored.json').write_text(json.dumps({'batch':run['batch'],'method':'Dataset v0.3.0 heuristic matcher; actual verdict from published label and commit status; archived PR patches; natural follow-ups. No manual unmatched classification.','cases':out},ensure_ascii=False,indent=2))
