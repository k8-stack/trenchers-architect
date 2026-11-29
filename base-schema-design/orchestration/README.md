# Robinhood build: orchestration

A master script that runs the implementation roadmap as a chain of separate Claude Code
sessions. It builds nothing itself.

## How it works

1. `build_briefs.py` holds the whole plan: 23 tasks, what each depends on, and which owner
   decisions each needs. It writes `plan.json` and one prompt file per task in `briefs/`.
2. `run.py run` starts every task that is ready. Each task is ONE NEW Claude Code session
   (`claude -p`, not a background sub-agent), in its own git worktree, in its own tmux
   window. The session gets `COMMON.md` (rules for every agent) plus its brief.
3. When a session ends it must have written `status/<task>.json`: done, blocked or failed,
   with its pull request and CI result.
4. For a task that is done with green CI, the script merges its pull request into the
   integration branch (a regular merge), marks it done, and starts whatever became ready.
5. Independent tasks run at the same time, up to `HOOD_MAX_PARALLEL` (default 3). A task
   waits for the tasks it depends on.
6. A task that needs an owner decision waits until `decisions.json` has an answer.

## Files

| File | What |
|---|---|
| `build_briefs.py` | The single source of the plan. Edit here, then re-run it |
| `plan.json` | Generated: tasks, dependencies, decision gates |
| `briefs/T*.md` | Generated: one prompt per task (goal, why, files, steps, tests, acceptance) |
| `COMMON.md` | Rules every agent gets: no production, no cluster changes, no local Rust builds, PR only into the integration branch, the status file format |
| `decisions.json` | **You fill this in.** Empty answers hold the tasks that need them |
| `run.py` | The master script |
| `state.json` | Written by `run.py`: where every task stands |
| `status/` | Written by the agents |
| `prompts/`, `logs/` | The exact prompt each session got; each session's output; `logs/master.log` |

## Commands

```bash
cd /home/anand/TrenchersAI/architect/robinhood-schema-design/orchestration
python3 run.py plan            # the order, in waves
python3 run.py status          # where every task stands
python3 run.py init            # once: create the two integration branches on GitHub
python3 run.py run --only T01  # run one task
python3 run.py run --watch     # run everything, keep waiting for decisions
python3 run.py retry T06b      # run a failed or blocked task again
python3 run.py approve T01     # mark done by hand (you merged the PR yourself)
python3 run.py stop            # kill every running agent
tmux attach -t hood-orch       # watch the agents; one window per task
```

## Branches

| Repo | Integration branch | Created from | Task branches |
|---|---|---|---|
| `solana-terminal` | `feat/hood-v3` | `feat/hood-fold` (pull request 4895) | `hood/T01`, `hood/T02`, ... |
| `trenchers_fe` | `hood-v3-fe` | `ft-1-hood` | `hood/T11b` |

Agents open pull requests only into the integration branch. The script merges only there.
Nothing is ever merged into `robinhood`, `dev` or `main` by this program.

## Settings

| Variable | Default | Meaning |
|---|---|---|
| `HOOD_MAX_PARALLEL` | 3 | Agents at once |
| `HOOD_AUTO_MERGE` | 1 | 0 stops each finished task at `needs_review` until you `approve` it |
| `HOOD_CLAUDE_FLAGS` | `--permission-mode acceptEdits` | Flags for each session. See below |
| `HOOD_POLL_SECONDS` | 60 | How often the script looks |

**Permissions.** A session started with `claude -p` cannot ask you anything. With the
default flags it can edit files, and any shell command not already allowed in your
settings is refused, so an agent may stop as `blocked`. To run fully unattended you must
choose to pass `HOOD_CLAUDE_FLAGS="--dangerously-skip-permissions"`. That removes every
permission check for these sessions. It is your decision; the script does not default to it.

## When something stops

| State | Meaning | What to do |
|---|---|---|
| `blocked` | The agent needs a decision, a credential or a running system | Read `status/<task>.json`, fix the cause, `run.py retry <task>` |
| `failed` | No status file, or the agent gave up | Read `logs/<task>.log`; `retry` |
| `needs_review` | CI was not green, the PR looked wrong, or a merge failed | Look at the PR; merge it yourself and `approve`, or `retry` |

A session can be reopened interactively: its id is in `state.json`
(`claude --resume <session id>` from the task's worktree).

## Tested

The scheduler was tested on 2026-11-24 with a fake agent in a scratch copy: dependencies,
parallel starts, a blocked task, and decision gates all behaved as designed. No real
agent session has been started.
