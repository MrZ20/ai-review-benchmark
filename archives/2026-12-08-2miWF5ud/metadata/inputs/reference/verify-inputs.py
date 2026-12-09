import hashlib, json, subprocess as sp, sys
from pathlib import Path
root=Path(sys.argv[1]); asc=root/'ascend.git'; up=root/'vllm.git'; doc=root/'doc-quality.git'
def git(repo,*args): return sp.check_output(['git','-C',str(repo),*args],text=True).strip()
def digest(data): return hashlib.sha256(data).hexdigest()
manifest=json.loads((root/'manifest.json').read_text()); ids=[int(x) for x in (root/'ids.txt').read_text().splitlines()]
assert len(set(ids))==len(ids)==49
assert list(c['pr'] for c in manifest['cases'])==ids
assert manifest['dataset_commit']=='79326ad67ec59fb45d81b0651d03c294b431d688'
assert git(doc,'rev-parse','refs/heads/rules')=='9b97d74bb8b35746de34f752973ea834478f532f'
scopes={}; round2=0; pins=set()
for c in manifest['cases']:
    pr=c['pr']; scopes[c['scoring_scope']]=scopes.get(c['scoring_scope'],0)+1
    assert digest((root/'reference'/f'pr-{pr}.yaml').read_bytes())==c['case_sha256']
    for suff,rec in [('',c),('-r2',c.get('followup'))]:
        if rec is None: continue
        if suff: round2+=1
        folder=root/'pr'/str(pr)
        expected={'pull.json','upstream.sha'}
        if suff: folder=folder/'r2'; expected.add('reply.txt')
        assert {p.name for p in folder.iterdir() if p.is_file()}==expected
        p=json.loads((folder/'pull.json').read_text())
        assert p['user']=={'login':'replay-author'} and p['body']=='' and p['number']==pr and p['title']==c['title']
        for label in ('base','head'):
            assert rec[label]==p[label]['sha']==git(asc,'rev-parse',f'refs/heads/{label}-{pr}{suff}')
        assert rec['merge_base']==git(asc,'merge-base',rec['base'],rec['head'])
        assert rec['changed_files']==git(asc,'diff','--name-only',rec['merge_base'],rec['head']).splitlines()
        upstream=(folder/'upstream.sha').read_text().strip()
        assert upstream==git(asc,'show',rec['head']+':.github/vllm-main-verified.commit')==rec['upstream']
        pins.add(upstream)
    if 'followup' in c and len(sys.argv)>2:
        r=c['followup']; joint=git(asc,'merge-base','--octopus',c['base'],c['head'],r['base'],r['head'])
        assert joint,pr
assert round2==26 and len(pins)==3 and scopes=={'full':47,'protocol_only':2}
for sha in pins: assert git(up,'cat-file','-t',sha+':vllm')=='tree'
print(f'{len(ids)} initial + {round2} follow-ups, {len(pins)} exact upstream trees, {scopes}, rules pin, annotations hashes, real merge bases, diffs, neutral replay fixtures verified')
if len(sys.argv)>2:
    evidence=json.loads((root/'reference/cross-round-ancestry.json').read_text())
    assert len(evidence)==26
    for c in evidence: assert git(asc,'merge-base','--octopus',*c['tips'])==c['common_ancestor'],c['pr']
    print('All 26 cross-round common ancestors match the original full-history object database.')
