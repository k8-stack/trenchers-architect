#!/usr/bin/env python3
"""Q01: every SQL statement site in foldv3 that is NOT in tools/statements.py, with file and
line. Writes not_run_statement_sites.tsv. A site is a Rust string literal that starts with
SELECT, INSERT INTO, DELETE FROM or ALTER TABLE outside the test modules."""
import os, re, sys
sys.path.insert(0, os.path.dirname(__file__))
import statements

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = "/tmp/q01src/crates/st-indexerd-evm/src/foldv3"
ran = {s["src"] for s in statements.build()}
out = []
for name in sorted(os.listdir(SRC)):
    path = f"crates/st-indexerd-evm/src/foldv3/{name}"
    text = open(os.path.join(SRC, name)).read()
    cut = text.find("#[cfg(test)]")
    body = text if cut < 0 else text[:cut]
    for m in re.finditer(r'"(SELECT |INSERT INTO|DELETE FROM|ALTER TABLE )', body):
        line = body.count("\n", 0, m.start()) + 1
        if f"{path}:{line}" in ran:
            continue
        first = body[m.start() + 1: body.find("\n", m.start())].rstrip("\\ ").strip()
        kind = ("write" if not first.startswith("SELECT") else "read")
        out.append((path, line, kind, first[:140]))
with open(os.path.join(HERE, "not_run_statement_sites.tsv"), "w") as f:
    f.write("file\tline\tkind\tfirst line of the statement\n")
    for o in out:
        f.write("\t".join(str(x) for x in o) + "\n")
by = {}
for p, l, k, t in out:
    by.setdefault((os.path.basename(p), k), []).append(l)
for k, v in sorted(by.items()):
    print(k, len(v), v)
