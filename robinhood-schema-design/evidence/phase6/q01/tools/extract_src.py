#!/usr/bin/env python3
"""Q01: copy the files under test out of origin/feat/hood-v3 without a checkout."""
import subprocess, os, sys

REPO = "/home/anand/TrenchersAI/solana-terminal"
REF = "origin/feat/hood-v3"
OUT = "/tmp/q01src"
os.makedirs(OUT, exist_ok=True)

def git(*a):
    return subprocess.run(["git", "-C", REPO, *a], capture_output=True, text=True, check=True).stdout

commit = git("rev-parse", REF).strip()
open(os.path.join(OUT, "COMMIT"), "w").write(commit + "\n")
files = [l for l in git("ls-tree", "-r", "--name-only", REF,
                        "migrations/clickhouse-robinhood/",
                        "crates/st-indexerd-evm/src/foldv3/",
                        "crates/st-indexerd-evm/src/read_v3.rs",
                        "crates/st-indexerd-evm/src/bin/",
                        "crates/st-indexerd-evm/tests/",
                        "crates/st-api/src/hood/robinhood_directory.rs").splitlines() if l]
for f in files:
    dst = os.path.join(OUT, f)
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    open(dst, "w").write(git("show", f"{REF}:{f}"))
    print(f)
print("commit", commit)
