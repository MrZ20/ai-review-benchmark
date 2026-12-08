"""Read-only collection of session counters and timing, omitting prompt and message text."""
from collections import Counter
from datetime import datetime
from pathlib import Path
import json
import re
from itertools import chain

base=Path("/root/ai-review-local/benchmark-all.xTps5dtB")
old_base=Path("/root/ai-review-local/benchmark15.UDk0Ux4Z")
def load(path): return json.loads(path.read_text())
def duration(s):
    return (datetime.fromisoformat(s["ended_at"].replace("Z","+00:00"))-datetime.fromisoformat(s["started_at"].replace("Z","+00:00"))).total_seconds()
def stat(artifact):
    run=artifact.parent
    s=load(run/"status.json"); m=load(artifact/"metrics.json"); manifest=load(artifact/"context/manifest.json")
    result=load(artifact/"result.json");state=load(artifact/"state.json");plan=load(artifact/"preprocessor/plan.json"); raw=artifact/"context/pr/raw.diff"
    notes=[load(x) for x in (artifact/"lead").glob("reviewer-*.json")]
    gr=plan["groups"]; files=manifest["code"]["pr"]["changed_files"]
    data=dict(pr=manifest["review"]["pr_number"],wall=duration(s),groups=m["groups"],mode=m["mode"],times=m["duration_seconds"],
        status=state["status"],coverage_complete=state["coverage_complete"],requires_human=state["requires_human"],findings=dict(Counter(f["severity"] for f in result["findings"])),
        paths=len(files),scope_paths=[len(g["paths"]) for g in gr],patch_bytes=raw.stat().st_size,
        evidence_gaps=len(manifest.get("context_gaps",[])),
        domains=sorted({d for entry in files for d in entry["domains"]}),notes=len(notes),
        note_stats=dict(Counter({k:sum(len(n.get(k,[])) for n in notes) for k in ["candidates","handoffs","runtime_gaps","unfinished"]})),
        root_notes=len(list((artifact/"publication").glob("*-root.json"))),
        publication=(artifact/"publication/summary.json").is_file(),github=load(run/"github-state.json")["statuses"][-1:],
        anchor=dict(Counter(f.get("anchor_kind") for f in state["findings"])),s=manifest["snapshots"]["current"],
        missing=[p for p in ["result.json","state.json","metrics.json","context/manifest.json","context/interactions.json","preprocessor/plan.json","publication/summary.json", "reporter/result.json"] if not (artifact/p).is_file()],stages={})
    for stage in ("preprocessor","lead","reporter"):
        p=artifact/stage
        if not p.is_dir():continue
        ev=Counter(); final=None
        for line in (p/"events.jsonl").open():
            rec=json.loads(line);ev[rec["type"]]+=1
            if rec["type"]=="final": final=rec["reason"]["kind"]
        patches=load(p/"patch.yml")
        patch=next(a["config"] for a in patches if a["id"]=="agent-default-model")
        sessions=[]
        for session in p.rglob("session.v4.jsonl"):
            turns=Counter();usage=Counter();models=Counter(); tools=Counter(); tool_errors=Counter(); names={}; msg_sources=Counter()
            reasons=Counter(); start=None; end=None; is_child=None; steps=thinking=0; dlabel=None; first_time=None; last_time=None
            for line in session.open():
                rec=json.loads(line); kind=rec["type"]; d=rec.get("data",{})
                if kind=="session":
                    is_child=bool(rec.get("parentSession")); start=rec.get("createdAt")
                if kind=="subagent/descriptor": dlabel=d.get("label")
                if kind=="request/context":models[d["model"]]+=1
                if kind=="turn/start" and first_time is None:first_time=rec["time"]
                if kind=="assistant/message":
                    usage.update({k:v for k,v in (d.get("usage") or {}).items() if isinstance(v,(int,float))})
                    thinking+=any(x["type"]=="reasoning" for x in d["message"]["content"] if isinstance(x,dict))
                    sources=d["message"].get("source")
                    if isinstance(sources,dict) and sources.get("model"):msg_sources[sources["model"]]+=1
                if kind=="step/start": steps+=1
                if kind=="tool/call":tools[d["name"]]+=1; names[d["callId"]]=d["name"]
                if kind=="tool/result" and d.get("message",{}).get("isError"):
                    cid=d["message"].get("toolCallId");tool_errors[names.get(cid,"unknown")]+=1
                if kind=="turn/end":
                    reasons[d["reason"].get("kind")]+=1;last_time=rec["time"]
                end=rec.get("time",end)
            sessions.append(dict(child=is_child,label=dlabel,usage=dict(usage),models=dict(models),source_models=dict(msg_sources),tools=dict(tools),tool_errors=dict(tool_errors),
                                 steps=steps,thinking_messages=thinking,ends=dict(reasons),start_ms=first_time,end_ms=last_time,duration_seconds=round((last_time-first_time)/1000,1) if last_time and first_time else None))
        data["stages"][stage]=dict(final=final,events=dict(ev),patch=patch,sessions=sessions,missing=[f for f in ("prompt.md","patch.yml","answer.txt","events.jsonl","stderr.log") if not (p/f).is_file()])
    return data
new_idx=load(base/"jobs/results-index.json")
old_selection=load(old_base/"analysis-final.json")["cases"]
res=dict(new=[],previous=[],older_reference={},unsuccessful=[])
for rd in new_idx["rounds"]:
    if rd["status"]=="published":res["new"].append(stat(base/rd["source"]/"artifact"))
for old_row in old_selection:
    r=stat(old_base/old_row["artifact"])
    res["previous"].append(r)
    res["older_reference"][str(r["pr"])]={k:old_row[k] for k in ("expected_gate","observed_gate","matched_source","gold")}
for run in sorted(base.glob("runs/*/R1/attempt-*")):
    s=load(run/"status.json") if (run/"status.json").exists() else {}
    outcome=load(run/"queue-outcome.json") if (run/"queue-outcome.json").exists() else {}
    if s.get("review_exit")!=0 or s.get("redact_exit")!=0 or not (run/"artifact/result.json").exists():
        log=(run/"artifact/review.log").read_text() if (run/"artifact/review.log").exists() else ""
        errs=[line[:320] for line in log.splitlines() if re.search(r'^(\w+Error|TimeoutError|Exception|KeyboardInterrupt):',line)]
        stages=[(st,[f.name for f in (run/"artifact"/st).glob("*.jsonl")],(run/"artifact"/st/"answer.txt").exists()) for st in ["preprocessor","lead","reporter"] if (run/"artifact"/st).is_dir()]
        res["unsuccessful"].append(dict(path=str(run.relative_to(base)),status=s,outcome=outcome,exception=errs[-1:], stages=stages))
print(json.dumps(res))
