#!/usr/bin/env python3
"""Writes ../PROGRESS.md from the live state, so the written record never goes stale.
Run by a loop next to the master. It only reads state and writes that one file."""
import datetime, glob, json, os
H = os.path.dirname(os.path.abspath(__file__)); D = os.path.dirname(H)
def J(p, d):
    try: return json.load(open(p))
    except Exception: return d
plan = J(f"{H}/plan.json", {"tasks": []})["tasks"] + J(f"{H}/fixes.json", [])
state = J(f"{H}/state.json", {}); dec = J(f"{H}/decisions.json", {}); integ = J(f"{H}/integ.json", {})
o = []; w = o.append
w("# Robinhood build: live progress\n")
w(f"Generated {datetime.datetime.now():%Y-%m-%d %H:%M} by `orchestration/progress.py` from the live state. Do not edit by hand.\n")
cnt = {}
for t in plan: cnt[state.get(t['id'], {}).get('state', 'pending')] = cnt.get(state.get(t['id'], {}).get('state', 'pending'), 0) + 1
w("## Summary\n"); w("| State | Tasks |\n|---|---|")
for k, v in sorted(cnt.items()): w(f"| {k} | {v} |")
w(f"\nLast green integration build (build AND real-ClickHouse job): `{integ.get('green_sha','none')[:10]}`. Build in progress: {integ.get('building')}.\n")
w("## Every task\n"); w("| Task | Phase | Title | State | Tries | Pull request | Waits for |\n|---|---|---|---|---|---|---|")
for t in plan:
    s = state.get(t['id'], {}); pr = (s.get('report') or {}).get('pr') or ''
    waits = [d for d in t['deps'] if state.get(d, {}).get('state') != 'done'] + [g for g in t['gates'] if not str(dec.get(g, '')).strip()]
    w(f"| {t['id']} | {t['phase']} | {t['title']} | {s.get('state','pending')} | {s.get('attempts',0)} | {pr} | {', '.join(waits)} |")
w("\n## Decisions\n"); w("| Key | Answer |\n|---|---|")
for k, v in dec.items():
    if k != "_how": w(f"| {k} | {str(v) or '**OPEN**'} |")
w("\n## Open items reported by the agents\n")
w("Collected from every status file, so nothing an agent left undone is lost. Each needs a task or a decision.\n")
for kind, title in (("not_done", "Not done (in the brief, not finished)"), ("follow_ups", "Follow-ups"), ("found", "Defects found outside the task's scope")):
    w(f"### {title}\n"); w("| Task | Item |\n|---|---|")
    for f in sorted(glob.glob(f"{H}/status/*.json")):
        r = J(f, {})
        for x in r.get(kind) or []:
            w(f"| {r.get('task', os.path.basename(f)[:-5])} | {' '.join(str(x).split()).replace('|', '/')} |")
    w("")
tri = J(f"{H}/triage.json", None)
if tri:
    w("## Triage of open items\n")
    w(f"From `orchestration/triage.json` (checked against commit `{str(tri.get('checked_commit',''))[:10]}`). Full text: `review/TRIAGE-open-items.md`.\n")
    names = {1: "Already fixed", 2: "Requires a new task", 3: "Requires the owner's decision", 4: "Accepted as is"}
    w("| Category | Items |\n|---|---|")
    for c in (1, 2, 3, 4): w(f"| {names[c]} | {sum(1 for x in tri.get('items', []) if x.get('category') == c)} |")
    w("\n### Proposed new tasks\n"); w("| Id | Severity | Title | Depends on | In the plan |\n|---|---|---|---|---|")
    ids = {t['id'] for t in plan}
    for t in tri.get("proposed_tasks", []):
        w(f"| {t.get('id')} | {t.get('severity','')} | {t.get('title')} | {', '.join(t.get('deps', []))} | {'yes' if t.get('id') in ids else '**NO**'} |")
    w("\n### Decisions needed\n"); w("| Id | Question | Recommendation |\n|---|---|---|")
    for q in tri.get("decisions_needed", []): w(f"| {q.get('id')} | {q.get('question')} | {q.get('recommendation','')} |")
    w("")
w("## Blocked or failed\n"); w("| Task | State | Problem |\n|---|---|---|")
for t in plan:
    s = state.get(t['id'], {})
    if s.get('state') in ('blocked', 'failed', 'needs_review'): w(f"| {t['id']} | {s['state']} | {str(s.get('problem',''))[:300]} |")
w("\n## Reports\n")
for f in sorted(glob.glob(f"{D}/review/*.md")): w(f"- `review/{os.path.basename(f)}`")
w("\n## Where things are\n\n- Briefs: `orchestration/briefs/`. Agent status: `orchestration/status/`. Master log: `orchestration/logs/master.log`.\n- Plan source: `orchestration/build_briefs.py`. Decisions: `orchestration/decisions.json`.")
open(f"{D}/PROGRESS.md", "w").write("\n".join(o) + "\n")

# ---- keep the live block of MASTER-TRACKER.md current
try:
    mt = f"{D}/MASTER-TRACKER.md"; txt = open(mt).read()
    a, b = "<!-- LIVE:START -->", "<!-- LIVE:END -->"
    if a in txt and b in txt:
        L = [f"Updated {datetime.datetime.now():%Y-%m-%d %H:%M}.", ""]
        L.append(f"Last fully green commit: `{integ.get('green_sha','none')[:10]}`. A build is running: {'yes' if integ.get('building') else 'no'}.")
        L += ["", "| State | Tasks |", "|---|---|"]
        by = {}
        for t in plan: by.setdefault(state.get(t['id'], {}).get('state', 'pending'), []).append(t['id'])
        for k in ("running", "pending_relaunch", "blocked", "failed", "needs_review", "done", "pending"):
            if by.get(k): L.append(f"| {k} | {', '.join(by[k])} |")
        txt = txt[:txt.index(a) + len(a)] + "\n" + "\n".join(L) + "\n" + txt[txt.index(b):]
        open(mt, "w").write(txt)
except Exception:
    pass
