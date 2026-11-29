#!/usr/bin/env python3
"""Master script for the BNB build program.

It does no engineering itself. For every task in plan.json it starts ONE NEW Claude Code
session (never a background sub-agent), in its own git worktree and its own tmux window,
gives it COMMON.md plus the task's brief, waits for the session to end, reads the status
file the agent wrote, merges the task's pull request into the integration branch, and
then starts whatever became ready. Independent tasks run at the same time. A task waits
for the tasks it depends on and for the owner decisions it needs.

  run.py status            table of every task
  run.py plan              the order tasks would run in, in waves
  run.py init              create the integration branches on GitHub (pushes two branches)
  run.py run               start everything that is ready, keep going until nothing is left
  run.py run --watch       same, and keep waiting so new decisions unblock tasks
  run.py run --only T01    run just these tasks (comma list), ignoring nothing else
  run.py approve T01       mark a task done by hand (after you merged its PR yourself)
  run.py retry T01         clear a failed or blocked task so it runs again
  run.py stop              kill every running agent window

Settings (environment variables):
  HOOD_MAX_PARALLEL   how many agents at once (default 3)
  HOOD_AUTO_MERGE     1 = merge a finished task's PR into the integration branch (default 1)
                      0 = stop at `needs_review` until you run `approve`
  HOOD_CLAUDE_FLAGS   extra flags for each session (default "--permission-mode acceptEdits")
  HOOD_CLAUDE_BIN     the claude binary (default "claude")
  HOOD_POLL_SECONDS   how often to look (default 60)
  HOOD_NO_GIT         1 = no git, no gh (for testing this script)
"""
import datetime
import json
import os
import shlex
import subprocess
import sys
import time
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
DESIGN = os.path.dirname(HERE)
ST_REPO = "/home/anand/TrenchersAI/solana-terminal"
FE_REPO = "/home/anand/TrenchersAI/trenchers_fe"
WT_PARENT = "/home/anand/TrenchersAI"
INTEG = {"st": "feat/bnb-v3", "fe": "bnb-v3-fe"}
INTEG_FROM = {"st": "BNB", "fe": "hood-v3-fe"}
REPO = {"st": ST_REPO, "fe": FE_REPO}
TMUX = "bnb-orch"

MAX_PARALLEL = int(os.environ.get("HOOD_MAX_PARALLEL", "3"))
AUTO_MERGE = os.environ.get("HOOD_AUTO_MERGE", "1") == "1"
ALLOW = ["Bash(git:*)", "Bash(GREPTILE_SKIP=1 git:*)", "Bash(gh:*)", "Bash(scripts/ci/task-ci.sh:*)",
         "Bash(cargo fmt:*)", "Bash(python3:*)", "Bash(curl:*)", "Bash(jq:*)", "Bash(ls:*)", "Bash(cat:*)",
         "Bash(grep:*)", "Bash(rg:*)", "Bash(sed:*)", "Bash(awk:*)", "Bash(head:*)", "Bash(tail:*)",
         "Bash(wc:*)", "Bash(find:*)", "Bash(diff:*)", "Bash(sort:*)", "Bash(mkdir:*)", "Bash(cd:*)",
         "Bash(date:*)", "Bash(echo:*)", "Bash(test:*)", "Bash(sleep:*)", "Bash(until:*)", "Bash(for:*)"]
CLAUDE_FLAGS = os.environ.get(
    "HOOD_CLAUDE_FLAGS",
    "--permission-mode acceptEdits --allowedTools " + " ".join(shlex.quote(a) for a in ALLOW))
INTEG_WT = os.path.join(WT_PARENT, "st-wt-bnb-integ")
INTEG_FILE = os.path.join(HERE, "integ.json")
FIXES_FILE = os.path.join(HERE, "fixes.json")
MAX_FIXES = 4
# 0 = start new backend tasks without waiting for a green integration build (faster; the
#     build and the fix agent run alongside). 1 = wait for green first (safer).
GATE_ON_GREEN = os.environ.get("HOOD_GATE_ON_GREEN", "0") == "1"
BUILD_CRATES = os.environ.get("HOOD_BUILD_CRATES", "st-indexerd-evm st-evm-core st-common st-api")
CLAUDE_BIN = os.environ.get("HOOD_CLAUDE_BIN", "claude")
POLL = int(os.environ.get("HOOD_POLL_SECONDS", "60"))
NO_GIT = os.environ.get("HOOD_NO_GIT", "0") == "1"
MAX_ATTEMPTS = 3

STATE_FILE = os.path.join(HERE, "state.json")
FINAL = ("done",)
STUCK = ("blocked", "failed", "needs_review")


def now():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def log(msg):
    line = f"[{now()}] {msg}"
    print(line, flush=True)
    with open(os.path.join(HERE, "logs", "master.log"), "a") as f:
        f.write(line + "\n")


def sh(cmd, cwd=None, check=True):
    r = subprocess.run(cmd, cwd=cwd, shell=isinstance(cmd, str), capture_output=True, text=True)
    if check and r.returncode != 0:
        raise RuntimeError(f"{cmd}\n{r.stdout}\n{r.stderr}")
    return r


def load_json(path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def save_state(state):
    tmp = STATE_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(state, f, indent=1)
    os.replace(tmp, STATE_FILE)


def load():
    plan = load_json(os.path.join(HERE, "plan.json"), None)
    if not plan:
        sys.exit("plan.json is missing. Run: python3 build_briefs.py")
    tasks = {t["id"]: t for t in plan["tasks"]}
    for t in load_json(FIXES_FILE, []):
        tasks[t["id"]] = t
    state = load_json(STATE_FILE, {})
    for tid in tasks:
        state.setdefault(tid, {"state": "pending", "attempts": 0})
    return tasks, state


def decisions():
    return load_json(os.path.join(HERE, "decisions.json"), {})


def missing_gates(task):
    d = decisions()
    out = []
    for g in task["gates"]:
        v = str(d.get(g, "")).strip()
        if not v:
            out.append(g)
        elif g.startswith(("FLAG_", "APPROVE_")) and not v.lower().startswith("yes"):
            out.append(g)
    return out


def ready(task, tasks, state):
    if state[task["id"]]["state"] != "pending":
        return False
    if any(state[d]["state"] not in FINAL for d in task["deps"]):
        return False
    return not missing_gates(task)


def paths(tid):
    return {
        "status": os.path.join(HERE, "status", f"{tid}.json"),
        "exit": os.path.join(HERE, "status", f"{tid}.exit"),
        "prompt": os.path.join(HERE, "prompts", f"{tid}.md"),
        "log": os.path.join(HERE, "logs", f"{tid}.log"),
        "wrapper": os.path.join(HERE, "prompts", f"{tid}.sh"),
    }


def worktree_for(task):
    tid, repo = task["id"], task["repo"]
    if repo == "none":
        return DESIGN
    wt = os.path.join(WT_PARENT, f"{repo}-wt-bnb-{tid.lower()}")
    if NO_GIT:
        os.makedirs(wt, exist_ok=True)
        return wt
    src, integ = REPO[repo], INTEG[repo]
    sh(["git", "-C", src, "fetch", "origin", integ])
    if not os.path.isdir(wt):
        sh(["git", "-C", src, "worktree", "add", "-B", f"bnb/{tid}", wt, f"origin/{integ}"])
    return wt


def write_prompt(task, wt, note):
    tid = task["id"]
    p = paths(tid)
    integ = INTEG.get(task["repo"], "(no repo: documents only, open no PR)")
    header = f"""# Session header (written by the master script)

TASK: {tid}  {task['title']}
WORKTREE: {wt}
BRANCH: bnb/{tid}
INTEGRATION_BRANCH: {integ}
STATUS_FILE: {p['status']}
DESIGN_FOLDER: {DESIGN}
STARTED: {now()}
"""
    if note:
        header += f"\nNOTE FROM THE MASTER SCRIPT: {note}\n"
    with open(os.path.join(HERE, "COMMON.md")) as f:
        common = f.read()
    with open(os.path.join(HERE, "briefs", f"{tid}.md")) as f:
        brief = f.read()
    with open(p["prompt"], "w") as f:
        f.write(header + "\n---\n\n" + common + "\n---\n\n" + brief)
    return p["prompt"]


def launch(task, state, note=""):
    tid = task["id"]
    p = paths(tid)
    for k in ("status", "exit"):
        if os.path.exists(p[k]):
            os.rename(p[k], p[k] + f".{int(time.time())}.old")
    wt = worktree_for(task)
    prompt = write_prompt(task, wt, note)
    session = str(uuid.uuid4())
    pre, extra = "", ""
    if task.get("cluster"):
        # Narrow, read-mostly access to the TESTING cluster's ClickHouse for the few tasks that need it.
        pre = "export KUBECONFIG=$HOME/.kube/hood-testing && "
        extra = " " + shlex.quote("Bash(kubectl -n ft-1 exec clickhouse-evm-0:*)")
    cmd = (
        f"{pre}cd {shlex.quote(wt)} && cat {shlex.quote(prompt)} | {CLAUDE_BIN} -p "
        f"--session-id {session} -n bnb-{tid} --add-dir {shlex.quote(DESIGN)} {CLAUDE_FLAGS}{extra} "
        f"2>&1 | tee -a {shlex.quote(p['log'])}; echo ${{PIPESTATUS[1]}} > {shlex.quote(p['exit'])}"
    )
    with open(p["wrapper"], "w") as f:
        f.write("#!/usr/bin/env bash\n" + cmd + "\n")
    os.chmod(p["wrapper"], 0o755)
    if sh(["tmux", "has-session", "-t", TMUX], check=False).returncode != 0:
        sh(["tmux", "new-session", "-d", "-s", TMUX, "-n", "master", "sleep infinity"])
    sh(["tmux", "new-window", "-d", "-t", TMUX, "-n", tid, f"bash {shlex.quote(p['wrapper'])}"])
    st = state[tid]
    st.update(state="running", attempts=st["attempts"] + 1, session=session, worktree=wt, started=now())
    st.pop("problem", None)
    save_state(state)
    log(f"{tid} started (attempt {st['attempts']}), session {session}, tmux window {TMUX}:{tid}")


def pr_info(url):
    r = sh(["gh", "pr", "view", url, "--json", "mergeable,baseRefName,state,headRefName"], check=False)
    return json.loads(r.stdout) if r.returncode == 0 and r.stdout.strip() else None


def finish(task, state, tasks):
    """The session ended. Read its status file and decide."""
    tid = task["id"]
    p, st = paths(tid), state[tid]
    report = load_json(p["status"], None)
    if not report or report.get("state") not in ("done", "blocked", "failed"):
        st.update(state="failed", problem="the session ended without a valid status file")
        log(f"{tid} FAILED: no valid status file. Log: {p['log']}")
        return
    st["report"] = {k: report.get(k) for k in ("summary", "pr", "ci", "ci_run", "blocked_on", "not_done", "found")}
    if report["state"] != "done":
        st.update(state=report["state"], problem=report.get("blocked_on") or report.get("summary", ""))
        log(f"{tid} {report['state'].upper()}: {st['problem']}")
        return
    if task["repo"] == "none" or NO_GIT:
        st["state"] = "done"
        log(f"{tid} done")
        return
    url = report.get("pr", "")
    if not url:
        st.update(state="failed", problem="reported done with no pull request")
        log(f"{tid} FAILED: done without a PR")
        return
    info = pr_info(url)
    integ = INTEG[task["repo"]]
    if not info or info["baseRefName"] != integ or info["headRefName"] != f"bnb/{tid}":
        st.update(state="needs_review", problem=f"PR base or head is not as expected ({info}); not merged")
        log(f"{tid} NEEDS REVIEW: unexpected PR  {url}")
        return
    if info["state"] == "MERGED":
        st["state"] = "done"
        mark_dirty(task)
        log(f"{tid} done (PR already merged)")
        return
    if info["mergeable"] == "CONFLICTING":
        if st["attempts"] < MAX_ATTEMPTS:
            st["state"] = "pending_relaunch"
            st["note"] = (f"Your pull request {url} conflicts with {integ}. Merge origin/{integ} into your "
                          "branch (a normal merge), resolve, re-run task CI, push, and write the status file again.")
            log(f"{tid} conflicts with {integ}; it will be relaunched")
        else:
            st.update(state="needs_review", problem="merge conflict after 3 attempts")
        return
    if not AUTO_MERGE:
        st.update(state="needs_review", problem="waiting for you to merge, then `run.py approve`")
        log(f"{tid} NEEDS REVIEW (auto-merge is off): {url}")
        return
    # Merge only after the PR's own real-ClickHouse gate is green (BNB lesson
    # 2026-11-26: B12, G6 merged with the check pending and broke the branch).
    if task["repo"] == "st":
        r = sh(["gh", "pr", "view", url, "--json", "statusCheckRollup"], check=False)
        try:
            checks = json.loads(r.stdout or "{}").get("statusCheckRollup", [])
        except ValueError:
            checks = []
        # CI-04 (2026-11-27): B28 merged with hood-fold-clickhouse red because only the BNB
        # job was gated. Gate every non-skipped check of the three workflows that test code.
        gated = ("bnb-fold-clickhouse", "hood-fold-clickhouse", "Check · CI")
        ch = [c for c in checks if (c.get("workflowName") or c.get("name")) in gated
              and (c.get("conclusion") or "").upper() != "SKIPPED"]
        has_bnb = any(c.get("name") == "bnb-fold-clickhouse" for c in ch)
        pending = [c for c in ch if not (c.get("conclusion") or "")]
        bad = [c for c in ch if (c.get("conclusion") or "").upper() not in ("", "SUCCESS", "NEUTRAL")]
        verdict = "SUCCESS"
        if bad:
            verdict = "/".join(sorted({f'{c.get("name")}={c.get("conclusion")}' for c in bad}))[:200]
        elif not has_bnb or pending:
            if not st.get("ci_wait_logged"):
                log(f"{tid} waiting for its PR checks (bnb-fold-clickhouse, hood-fold-clickhouse, Check · CI) before merging  {url}")
                st["ci_wait_logged"] = True
            return  # state stays running; finish() is called again next pass
        if verdict != "SUCCESS":
            if st["attempts"] < MAX_ATTEMPTS:
                st["state"] = "pending_relaunch"
                st["note"] = (f"The checks on your pull request {url} failed: {verdict}. Read its log "
                              "(gh run view <id> --log-failed), fix the cause (never weaken a test), push, wait for the "
                              "check to finish, and write the status file again.")
                log(f"{tid} PR checks failed ({verdict}); it will be relaunched")
            else:
                st.update(state="needs_review", problem=f"CI is {verdict} after {MAX_ATTEMPTS} attempts")
                log(f"{tid} NEEDS REVIEW: bnb-fold-clickhouse {verdict}  {url}")
            return
    r = sh(["gh", "pr", "merge", url, "--merge"], check=False)
    if r.returncode == 0:
        st["state"] = "done"
        mark_dirty(task)
        log(f"{tid} done, merged into {integ}: {url}")
    else:
        st.update(state="needs_review", problem=f"merge failed: {r.stderr.strip()[:300]}")
        log(f"{tid} NEEDS REVIEW: merge failed  {url}")


def integ():
    return load_json(INTEG_FILE, {"dirty": False, "building": False, "green_sha": "", "fixes": 0, "broken": False})


def save_integ(i):
    with open(INTEG_FILE, "w") as f:
        json.dump(i, f, indent=1)


def mark_dirty(task):
    if task["repo"] == "st" and not NO_GIT:
        i = integ()
        i["dirty"] = True
        save_integ(i)


def integ_build(tasks, state):
    """After merges, build and test the integration branch on GitHub. A red build starts a
    fix agent. Returns True when new backend tasks may start (branch verified green)."""
    if NO_GIT:
        return True
    i = integ()
    if i.get("broken"):
        return False
    branch = INTEG["st"]
    if i["dirty"] and not i["building"]:
        if any(state[t]["state"] in ("running", "pending_relaunch") and t.startswith("FIX") for t in tasks):
            return False
        sh(["git", "-C", ST_REPO, "fetch", "origin", branch, "robinhood"])
        if not os.path.isdir(INTEG_WT):
            sh(["git", "-C", ST_REPO, "worktree", "add", "--detach", INTEG_WT, f"origin/{branch}"])
        sh(["git", "-C", INTEG_WT, "checkout", "-q", "--detach", f"origin/{branch}"])
        sha = sh(["git", "-C", INTEG_WT, "rev-parse", "HEAD"]).stdout.strip()
        if sha == i.get("green_sha"):
            i["dirty"] = False
            save_integ(i)
            return True
        r = sh(["scripts/ci/task-ci.sh", "push", "bnb-integ", "origin/robinhood", "--crates", BUILD_CRATES],
               cwd=INTEG_WT, check=False)
        if r.returncode != 0:
            log(f"integration build could not start: {(r.stdout + r.stderr).strip()[-300:]}")
            return False
        i.update(dirty=False, building=True, sha=sha, pushed=time.time())
        save_integ(i)
        log(f"integration build started for {branch} at {sha[:10]}")
        return False
    if i["building"]:
        r = sh(["gh", "run", "list", "--branch", "ci/bnb-integ", "--limit", "1", "--json",
                "databaseId,status,conclusion,url,createdAt"], cwd=INTEG_WT, check=False)
        runs = json.loads(r.stdout) if r.returncode == 0 and r.stdout.strip() else []
        if not runs:
            return False
        run = runs[0]
        created = datetime.datetime.fromisoformat(run["createdAt"].replace("Z", "+00:00")).timestamp()
        if created < i["pushed"] - 120 or run["status"] != "completed":
            return False
        if run["conclusion"] == "success":
            # Green needs the real ClickHouse workflow too, on the same commit of the branch.
            r2 = sh(["gh", "run", "list", "--workflow", "bnb-fold-clickhouse.yml", "--commit", i["sha"],
                     "--limit", "1", "--json", "databaseId,status,conclusion,url"], cwd=INTEG_WT, check=False)
            ch = json.loads(r2.stdout) if r2.returncode == 0 and r2.stdout.strip() else []
            if not ch:
                if time.time() - i["pushed"] > 3600:
                    log(f"no bnb-fold-clickhouse run exists for {i['sha'][:10]} after 1 h: NOT green")
                    i["building"] = False
                    save_integ(i)
                return False
            if ch[0]["status"] != "completed":
                return False
            if ch[0]["conclusion"] != "success":
                log(f"Task CI passed but the ClickHouse workflow is {ch[0]['conclusion']} at {i['sha'][:10]}  {ch[0]['url']}")
                run = dict(ch[0], conclusion="failure")
        i["building"] = False
        if run["conclusion"] == "success":
            i.update(green_sha=i["sha"], fixes=0)
            save_integ(i)
            log(f"integration build GREEN at {i['sha'][:10]}  {run['url']}")
            return not i["dirty"]
        if any(t.startswith("R0") and state[t]["state"] not in FINAL for t in tasks):
            # Remediation tasks own the known failures. Do not start a second agent on them.
            save_integ(i)
            log(f"integration build RED at {i['sha'][:10]}  {run['url']}  (remediation tasks are still open; no fix agent)")
            return False
        i["fixes"] += 1
        if i["fixes"] > MAX_FIXES:
            i["broken"] = True
            save_integ(i)
            log(f"integration build RED {MAX_FIXES} times in a row. STOPPED starting backend tasks. {run['url']}")
            return False
        save_integ(i)
        failed = sh(["gh", "run", "view", str(run["databaseId"]), "--log-failed"], cwd=INTEG_WT, check=False).stdout
        fid = f"FIX{len(load_json(FIXES_FILE, [])) + 1}"
        with open(os.path.join(HERE, "logs", f"{fid}.ci-failed.log"), "w") as f:
            f.write(failed[-60000:])
        with open(os.path.join(HERE, "briefs", f"{fid}.md"), "w") as f:
            f.write(f"""# {fid}: make the integration branch build and pass its tests

The integration branch `{branch}` at `{i['sha']}` fails its build or tests on GitHub.
Run: {run['url']}
The failing part of the log (last 60 KB) is at `{HERE}/logs/{fid}.ci-failed.log`. Read it first.

## Goal

Make `{branch}` compile and pass its tests, with the smallest change that is correct.

## What to do

1. Read the failing log. Find every compile error and every failing test.
2. Fix them in your worktree. Do not change what a feature does to make a test pass; fix the
   cause. Do not delete or weaken a test unless it is wrong, and say why in your status file.
3. Run `cargo fmt` on the files you touched.
4. This task is the exception to "do not run CI": push your branch, run
   `scripts/ci/task-ci.sh push bnb-{fid.lower()} origin/robinhood`, wait with
   `scripts/ci/task-ci.sh status bnb-{fid.lower()}` until it completes, and repeat until green.
   Then `scripts/ci/task-ci.sh clean bnb-{fid.lower()}`.
5. Open the pull request into `{branch}`.

## Acceptance criteria

- Your task CI run is green. Put its URL in `ci_run` and set `ci` to `green`.
- Nothing outside the failures was changed.
""")
        fixes = load_json(FIXES_FILE, [])
        fixes.append({"id": fid, "phase": 0, "repo": "st", "title": "Fix the integration build",
                      "deps": [], "gates": [], "crates": ""})
        with open(FIXES_FILE, "w") as f:
            json.dump(fixes, f, indent=1)
        tasks[fid] = fixes[-1]
        state[fid] = {"state": "pending", "attempts": 0}
        save_state(state)
        log(f"integration build RED at {i['sha'][:10]}  {run['url']}  ->  {fid} will fix it")
        return False
    return True


INBOX = os.path.join(HERE, "inbox.json")


def apply_inbox(tasks, state):
    """`run.py retry|approve` leave a note here, so a running master picks it up."""
    cmds = load_json(INBOX, [])
    if not cmds:
        return
    os.remove(INBOX)
    for c in cmds:
        tid = c.get("task")
        if tid not in state:
            continue
        if c["action"] == "approve":
            state[tid]["state"] = "done"
            mark_dirty(tasks[tid])
        elif c.get("note"):
            state[tid].update(state="pending_relaunch", note=c["note"])
        else:
            state[tid]["state"] = "pending"
        state[tid].pop("problem", None)
        log(f"{tid}: {c['action']} requested")
    save_state(state)


def step(tasks, state, only=None):
    """One pass. Returns (running, launched)."""
    apply_inbox(tasks, state)
    for tid, t in tasks.items():
        if state[tid]["state"] == "running" and os.path.exists(paths(tid)["exit"]):
            finish(t, state, tasks)
            save_state(state)
    for tid, t in tasks.items():
        if state[tid]["state"] == "pending_relaunch":
            note = state[tid].pop("note", "")
            launch(t, state, note)
    verified = integ_build(tasks, state)
    running = [tid for tid in tasks if state[tid]["state"] == "running"]
    launched = 0
    order = sorted(tasks, key=lambda x: (not x.startswith("FIX"), list(tasks).index(x)))
    for tid in order:
        t = tasks[tid]
        if len(running) >= MAX_PARALLEL:
            break
        if only and tid not in only and not tid.startswith("FIX"):
            continue
        # `touch HOLD` in this folder pauses new task starts (fix tasks still run).
        hold = os.path.join(HERE, "HOLD")
        # HOLD pauses new starts. Task ids written inside the file are released one by one.
        if os.path.exists(hold) and not tid.startswith(("FIX", "R")) and tid not in open(hold).read().split():
            continue
        # A backend task starts only from a branch that is known to build. Fix tasks always may.
        if GATE_ON_GREEN and t["repo"] == "st" and not verified and not tid.startswith("FIX"):
            continue
        if ready(t, tasks, state):
            launch(t, state)
            running.append(tid)
            launched += 1
    return running, launched


def waves(tasks):
    done, out = set(), []
    while len(done) < len(tasks):
        w = [tid for tid, t in tasks.items() if tid not in done and all(d in done for d in t["deps"])]
        if not w:
            break
        out.append(w)
        done.update(w)
    return out


def cmd_status(tasks, state):
    print(f"{'task':5} {'state':13} {'try':3} {'waits for':28} {'needs decision':40} title")
    for tid, t in tasks.items():
        s = state[tid]
        waits = ",".join(d for d in t["deps"] if state[d]["state"] not in FINAL)
        print(f"{tid:5} {s['state']:13} {s['attempts']:<3} {waits:28} {','.join(missing_gates(t)):40} {t['title']}")
        if s.get("problem"):
            print(f"      -> {s['problem'][:200]}")
        if s.get("report", {}).get("pr"):
            print(f"      PR {s['report']['pr']}")


def cmd_plan(tasks, state):
    for i, w in enumerate(waves(tasks), 1):
        print(f"wave {i}:")
        for tid in w:
            t = tasks[tid]
            g = missing_gates(t)
            print(f"   {tid}  {t['title']}" + (f"   [waits for decisions: {', '.join(g)}]" if g else ""))
    print(f"\nUp to {MAX_PARALLEL} agents run at once. A task starts when everything it depends on is done "
          "and its decisions are filled in.")


def cmd_init():
    for repo, integ in INTEG.items():
        src = REPO[repo]
        if sh(["git", "-C", src, "ls-remote", "--heads", "origin", integ]).stdout.strip():
            print(f"{repo}: {integ} already exists on origin")
            continue
        # Through the GitHub API: a new branch name on an existing commit. A plain
        # `git push` of a ref that is not checked out is refused by the local pre-push hook.
        slug = sh(["git", "-C", src, "remote", "get-url", "origin"]).stdout.strip()
        slug = slug.split("github.com")[-1].lstrip(":/").removesuffix(".git")
        sha = sh(["gh", "api", f"repos/{slug}/git/ref/heads/{INTEG_FROM[repo]}", "--jq", ".object.sha"]).stdout.strip()
        sh(["gh", "api", f"repos/{slug}/git/refs", "-f", f"ref=refs/heads/{integ}", "-f", f"sha={sha}"])
        print(f"{repo}: created {integ} from {INTEG_FROM[repo]}")


def cmd_run(tasks, state, watch, only):
    log(f"master started: max parallel {MAX_PARALLEL}, auto merge {AUTO_MERGE}")
    for tid in tasks:
        s = state[tid]
        if s["state"] == "needs_review" and str(s.get("problem", "")).startswith("CI is"):
            s["state"] = "running"   # the exit file is there, so finish() runs again and merges
    if not os.path.exists(INTEG_FILE) and any(
            state[t]["state"] == "done" and tasks[t]["repo"] == "st" for t in tasks):
        i = integ()
        i["dirty"] = True
        save_integ(i)
    save_state(state)
    while True:
        running, launched = step(tasks, state, only)
        i = integ()
        if not running and not launched and (i["building"] or (i["dirty"] and not i.get("broken"))):
            time.sleep(POLL)
            continue
        if not running and not launched and watch and os.path.exists(os.path.join(HERE, "HOLD")):
            time.sleep(POLL)
            continue
        if not running and not launched:
            left = [tid for tid in tasks if state[tid]["state"] not in FINAL and (not only or tid in only)]
            if not left:
                log("everything is done")
                return
            if not watch:
                log("nothing is running and nothing is ready. Waiting tasks:")
                cmd_status({k: tasks[k] for k in left}, state)
                return
        time.sleep(POLL)


def main():
    a = sys.argv[1:]
    if not a or a[0] in ("-h", "--help"):
        print(__doc__)
        return
    os.makedirs(os.path.join(HERE, "logs"), exist_ok=True)
    tasks, state = load()
    c = a[0]
    if c == "status":
        cmd_status(tasks, state)
    elif c == "plan":
        cmd_plan(tasks, state)
    elif c == "init":
        cmd_init()
    elif c == "run":
        only = None
        if "--only" in a:
            only = set(a[a.index("--only") + 1].split(","))
        cmd_run(tasks, state, "--watch" in a, only)
    elif c in ("approve", "retry") and len(a) > 1:
        cmds = load_json(INBOX, [])
        cmds.append({"task": a[1], "action": c, "note": " ".join(a[2:])})
        with open(INBOX, "w") as f:
            json.dump(cmds, f)
        print(f"{a[1]}: {c} queued. A running master applies it on its next pass; "
              "otherwise it is applied when `run.py run` starts. Text after the task id is passed to the agent as a note.")
    elif c == "stop":
        sh(["tmux", "kill-session", "-t", TMUX], check=False)
        for tid in tasks:
            if state[tid]["state"] == "running":
                state[tid].update(state="failed", problem="stopped by `run.py stop`")
        save_state(state)
        print("stopped")
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
