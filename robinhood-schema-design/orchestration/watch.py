#!/usr/bin/env python3
"""Live view of one build agent.

  watch.py T01          follow task T01's session as it works
  watch.py              follow whichever tasks are running, switching to new ones

It reads the session's own transcript file, which Claude Code writes as it goes,
so it shows the agent's text, every tool call and a short piece of each result.
It only reads. Closing it does not affect the agent.
"""
import glob
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
C = {"dim": "\033[2m", "b": "\033[1m", "cy": "\033[36m", "gr": "\033[32m", "ye": "\033[33m",
     "re": "\033[31m", "ma": "\033[35m", "x": "\033[0m"}


def state():
    try:
        with open(os.path.join(HERE, "state.json")) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def transcript(session):
    hits = glob.glob(os.path.expanduser(f"~/.claude/projects/*/{session}.jsonl"))
    return hits[0] if hits else None


def short(s, n):
    s = " ".join(str(s).split())
    return s if len(s) <= n else s[:n] + " ..."


def tool_line(name, inp):
    if name == "Bash":
        return short(inp.get("command", ""), 300)
    if name in ("Read", "Edit", "Write"):
        p = inp.get("file_path", "")
        extra = ""
        if name == "Edit":
            extra = "  " + C["dim"] + short(inp.get("new_string", ""), 120) + C["x"]
        return p.replace("/home/anand/TrenchersAI/", "") + extra
    return short(json.dumps(inp), 240)


def show(tid, line):
    try:
        d = json.loads(line)
    except ValueError:
        return
    t = d.get("type")
    msg = d.get("message") or {}
    content = msg.get("content")
    tag = f"{C['dim']}{time.strftime('%H:%M:%S')} {tid}{C['x']} "
    if t == "assistant" and isinstance(content, list):
        for c in content:
            if c.get("type") == "text" and c.get("text", "").strip():
                print(f"\n{tag}{C['b']}{c['text'].strip()}{C['x']}", flush=True)
            elif c.get("type") == "tool_use":
                print(f"{tag}{C['cy']}{c.get('name')}{C['x']}  {tool_line(c.get('name'), c.get('input') or {})}",
                      flush=True)
    elif t == "user" and isinstance(content, list):
        for c in content:
            if c.get("type") == "tool_result":
                body = c.get("content")
                if isinstance(body, list):
                    body = " ".join(x.get("text", "") for x in body if isinstance(x, dict))
                colour = C["re"] if c.get("is_error") else C["dim"]
                print(f"         {colour}-> {short(body, 260)}{C['x']}", flush=True)


def follow(only):
    files, announced = {}, set()
    print(f"{C['ye']}Watching {only or 'every running task'}. Ctrl-C closes this view only.{C['x']}", flush=True)
    while True:
        st = state()
        for tid, s in st.items():
            if only and tid != only:
                continue
            sess = s.get("session")
            if not sess or (not only and s.get("state") != "running" and tid not in files):
                continue
            if files.get(tid, (None,))[0] != sess:
                path = transcript(sess)
                if not path:
                    continue
                files[tid] = (sess, open(path), path)
                print(f"\n{C['ma']}=== {tid} attempt {s.get('attempts')}  session {sess} ==={C['x']}", flush=True)
                announced.discard(tid)
        for tid, (sess, f, path) in files.items():
            for line in f.readlines():
                show(tid, line)
            s = st.get(tid, {})
            if s.get("state") not in ("running", None) and tid not in announced:
                announced.add(tid)
                print(f"\n{C['gr']}=== {tid} ended: {s.get('state')}  {s.get('problem', '')} ==={C['x']}", flush=True)
                pr = (s.get("report") or {}).get("pr")
                if pr:
                    print(f"{C['gr']}    {pr}{C['x']}", flush=True)
        time.sleep(1)


if __name__ == "__main__":
    try:
        if len(sys.argv) > 2 and sys.argv[1] == "--session":
            # watch.py --session <uuid> <label>: follow one session that is not in the plan
            label = sys.argv[3] if len(sys.argv) > 3 else "sess"
            path = None
            while not path:
                path = transcript(sys.argv[2])
                time.sleep(1)
            with open(path) as fh:
                while True:
                    for line in fh.readlines():
                        show(label, line)
                    time.sleep(1)
        follow(sys.argv[1] if len(sys.argv) > 1 else None)
    except KeyboardInterrupt:
        pass
