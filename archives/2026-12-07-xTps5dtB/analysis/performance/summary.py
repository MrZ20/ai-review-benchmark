from collections import Counter
from statistics import mean, median, quantiles, correlation
import json
from pathlib import Path
d=json.loads((Path(__file__).parent/"counters.json").read_text())
n={r["pr"]:r for r in d["new"]};o={r["pr"]:r for r in d["previous"]}
def total(k):
 return round(sum(k['times'].values()),1)
def count(stages,fn):
 return sum((Counter(fn(st)) for st in stages),Counter())
def stat(values):
 return [round(fn(values),1) for fn in (min, median, lambda x:quantiles(x,n=10,method="inclusive")[8],max)]
print("wall / stagesum min med P90 max", stat([r["wall"] for r in n.values()]), stat([total(r) for r in n.values()]))
print("wall sum/total/overhead",sum(r["wall"] for r in n.values()),sum(total(r) for r in n.values()))
for stage in next(iter(n.values()))["times"]:
 vals=[r["times"][stage] for r in n.values()]
 print(stage, round(sum(vals),1),stat(vals))
print("modes, groups, statuses",Counter(r["mode"] for r in n.values()),Counter(r["groups"] for r in n.values()),Counter(r["status"] for r in n.values()))
print("group bucket median wall")
for k in sorted(set(r["groups"] for r in n.values())):
 rs=[r for r in n.values() if r['groups']==k];print(k,len(rs),median(r['wall'] for r in rs))
print("slowest",[(k,n[k]["times"],n[k]["groups"],n[k]["paths"],n[k]["patch_bytes"],[(x["label"],x["duration_seconds"],x["steps"],sum(x["tools"].values())) for x in sorted(n[k]["stages"]["lead"]["sessions"],key=lambda x:x["duration_seconds"] or 0,reverse=True)[:3]]) for k in sorted(n,key=lambda k:-n[k]["wall"])[:7]])
print("coverage,gaps,missing",Counter(r["coverage_complete"] for r in n.values()),Counter(r["requires_human"] for r in n.values()), Counter(r["evidence_gaps"] for r in n.values()), [(k,r["missing"]) for k,r in n.items() if r["missing"]], sum(r["notes"] for r in n.values()),sum(r["groups"] for r in n.values()), [(k,st,p["missing"]) for k,r in n.items() for st,p in r["stages"].items() if p["missing"]])
for st in ("preprocessor","lead","reporter"):
 stages=[r["stages"][st] for r in n.values() if st in r["stages"]];sessions=[s for v in stages for s in v["sessions"]]
 print(st, len(stages),"sessions",len(sessions),"missing/zero thinking",sum(1 for s in sessions if not s["thinking_messages"]),"child",sum(s["child"] for s in sessions),"end",count(sessions,lambda x:x["ends"]),"model",count(sessions,lambda x:x["models"]),"model patch",Counter((str(v["patch"]["model"]),v["patch"]["reasoningEffort"]) for v in stages),"events",count(stages,lambda v:v["events"]).get("thinking"),"tool errors",count(sessions,lambda x:x["tool_errors"]),"usage",count(sessions,lambda x:x["usage"]),"tools",count(sessions,lambda x:x["tools"]),"step sum",sum(s["steps"] for s in sessions),"ready",Counter(v["final"] for v in stages))
print("notes",count(n.values(),lambda r:r["note_stats"]), "issues", count(n.values(),lambda r:r["findings"]), "anchor",count(n.values(),lambda r:r["anchor"]))
print("attempt failures", json.dumps(d["unsuccessful"],indent=1))
fresh=[n[k] for k in o];prev=[o[k] for k in o]
for label, rows in [("old15",prev),("new15",fresh)]:
 print(label,"wall med/sum",median(r["wall"] for r in rows),sum(r["wall"] for r in rows),"stage med/sum",median(total(r) for r in rows),round(sum(total(r) for r in rows),1),"stages",count(rows,lambda x:x["times"]),"groups",sum(r["groups"] for r in rows),"finding",count(rows,lambda x:x["findings"]))
for k,r in o.items():
 a=n[k];g=d["older_reference"][str(k)]["expected_gate"]
 print(k, round(r["wall"]/60,2), round(a["wall"]/60,2),r["groups"],a["groups"],r["status"],a["status"],g, r["s"]["base"]==a["s"]["base"] and r["s"]["head"]==a["s"]["head"] and r["s"]["upstream"]==a["s"]["upstream"],r["findings"],a["findings"])
