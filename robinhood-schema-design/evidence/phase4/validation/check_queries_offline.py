#!/usr/bin/env python3
"""Checks every statement of ../queries/queries.py WITHOUT a server (task T08).

check_queries.py and execute_empty.py ask a ClickHouse server to analyse and run
each statement. They are the real type-check. This file is what can be checked
with no server at all, so a statement can be changed and screened on any machine:

  1. every placeholder is one the server checkers can bind;
  2. brackets and quotes are balanced;
  3. every table named exists in the schema, and is declared in the statement's
     `tables` list (and nothing is declared that is not read);
  4. every bare name is a column of a table the statement reads, an alias the
     statement defines, a function call or a keyword. This is what catches a
     column that the schema does not have (for example a statement that selects
     `launch_time` from a table the migration forgot);
  5. every materialized view returns exactly the columns of its target table;
  6. with --migrations DIR [DIR ...]: the tables and views that the migration
     files produce (CREATE TABLE, then every ADD COLUMN and MODIFY QUERY, in file
     order) have the same columns, types and view bodies as build_schema.py.

It does NOT check types of expressions, function names or argument counts, or
that a statement runs. Only the server checkers do. A statement that passes here
and has not been through them is marked server_checked=False in queries.py.

Usage:
  python3 check_queries_offline.py [--migrations <repo>/migrations/clickhouse-robinhood ...]
Exit status 0 when nothing failed.
"""
import argparse
import glob
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "queries"))
sys.path.insert(0, os.path.join(HERE, "..", "schema"))
from queries import Q  # noqa: E402
import build_schema as S  # noqa: E402

KEYWORDS = set("""SELECT FROM WHERE AND OR NOT IN AS ORDER BY DESC ASC LIMIT GROUP HAVING FINAL INNER LEFT JOIN ON
UNION ALL INTERVAL SECOND MINUTE HOUR DAY NULL""".split())


def base_type(ty):
    return ty.split(" MATERIALIZED ")[0].split(" DEFAULT ")[0]


COLS = {t["name"]: [c[0] for c in S.cols_of(t)] for t in S.T}


def server_bind_keys():
    """The placeholders check_queries.py can bind (read from its source: importing it would call the server)."""
    src = open(os.path.join(HERE, "check_queries.py")).read()
    block = src[src.index("BIND = {"):src.index("def prep")]
    return set(re.findall(r'"(\{[a-z_]+\})"\s*:', block))


def strip_strings(sql):
    return re.sub(r"'(?:[^'\\]|\\.)*'", "''", sql)


def balanced(sql):
    depth = 0
    for ch in strip_strings(sql):
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth < 0:
                return False
    return depth == 0 and sql.count("'") % 2 == 0


def check_statement(q, bind_keys):
    """Returns a list of problems (empty when the statement passes)."""
    problems = []
    sql = q["sql"]
    used = set(re.findall(r"\{[a-z_]+\}", sql))
    unbound = sorted(used - bind_keys)
    if unbound:
        problems.append("placeholders the server checker cannot bind: " + ", ".join(unbound))
    if not balanced(sql):
        problems.append("unbalanced brackets or quotes")
    tables = re.findall(r"robinhood\.([a-z0-9_]+)", sql)
    missing = sorted(set(t for t in tables if t not in COLS))
    if missing:
        problems.append("tables not in the schema: " + ", ".join(missing))
    if set(tables) != set(q["tables"]):
        problems.append(f"`tables` says {sorted(q['tables'])}, the statement reads {sorted(set(tables))}")
    known = set()
    for t in tables:
        known.update(COLS.get(t, []))
    body = strip_strings(re.sub(r"\{[a-z_]+\}", "0", sql))
    body = re.sub(r"robinhood\.[a-z0-9_]+", "T", body)
    aliases = set(re.findall(r"\bAS\s+([A-Za-z_][A-Za-z0-9_]*)", body))
    unknown = []
    for m in re.finditer(r"[A-Za-z_][A-Za-z0-9_]*", body):
        name = m.group(0)
        after = body[m.end():m.end() + 1]
        if after == "(":  # a function call
            continue
        if name in KEYWORDS or name == "T" or name in aliases or name in known:
            continue
        if after == "." and name in aliases:
            continue
        unknown.append(name)
    if unknown:
        problems.append("names that are no column of the tables read, alias or keyword: " + ", ".join(sorted(set(unknown))))
    return problems


def select_names(sel):
    """Output column names of a view body: the alias, or the bare column, of each top-level item."""
    m = re.match(r"\s*SELECT\s+(.*?)\s+FROM\s", sel, re.S)
    items, depth, cur = [], 0, ""
    for ch in m.group(1):
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        if ch == "," and depth == 0:
            items.append(cur)
            cur = ""
        else:
            cur += ch
    items.append(cur)
    out = []
    for it in items:
        it = " ".join(it.split())
        am = re.search(r"\bAS ([A-Za-z_][A-Za-z0-9_]*)$", it)
        out.append(am.group(1) if am else it)
    return out


def check_view(t):
    name, src, sel = t["mv"]
    want = [c[0] for c in S.cols_of(t) if " MATERIALIZED " not in c[1]]
    got = select_names(sel)
    if got == ["*"]:
        got = [c[0] for c in S.cols_of(next(x for x in S.T if x["name"] == src)) if " MATERIALIZED " not in c[1]]
    problems = []
    if sorted(got) != sorted(want):
        problems.append(f"view gives {sorted(set(got) - set(want))} extra and lacks {sorted(set(want) - set(got))}")
    return name, problems


def norm(sql):
    return " ".join(sql.split())


def migrated_schema(dirs):
    """Tables (name -> [(col, type)]) and view bodies (name -> select) after the migration files, in name order."""
    files = {}
    for d in dirs:
        for f in sorted(glob.glob(os.path.join(d, "*.sql"))):
            files.setdefault(os.path.basename(f), f)
    tables, views = {}, {}
    col_re = re.compile(r"`([a-z0-9_]+)` (.*?) CODEC\(")
    for fname in sorted(files):
        text = open(files[fname]).read()
        text = "\n".join(line for line in text.split("\n") if not line.lstrip().startswith("--"))
        for stmt in text.split(";"):
            s = stmt.strip()
            m = re.match(r"CREATE TABLE IF NOT EXISTS robinhood\.([a-z0-9_]+)\s*\((.*?)\n\)\s*ENGINE", s, re.S)
            if m:
                tables[m.group(1)] = col_re.findall(m.group(2))
                continue
            m = re.match(r"CREATE MATERIALIZED VIEW IF NOT EXISTS robinhood\.([a-z0-9_]+)\s+TO robinhood\.[a-z0-9_]+\s+AS\s+(.*)", s, re.S)
            if m:
                views[m.group(1)] = norm(m.group(2))
                continue
            m = re.match(r"ALTER TABLE robinhood\.([a-z0-9_]+)\s+(.*)", s, re.S)
            if not m:
                continue
            name, rest = m.group(1), m.group(2)
            mq = re.match(r"MODIFY QUERY\s+(.*)", rest, re.S)
            if mq:
                views[name] = norm(mq.group(1))
                continue
            for col, ty in re.findall(r"ADD COLUMN IF NOT EXISTS `([a-z0-9_]+)` (.*?) CODEC\(", rest):
                if col not in [c for c, _ in tables.get(name, [])]:
                    tables.setdefault(name, []).append((col, ty))
    return sorted(files), tables, views


def check_migrations(dirs):
    files, tables, views = migrated_schema(dirs)
    print("== migrations against build_schema.py: " + ", ".join(files))
    bad = 0
    for t in S.T:
        want = [(c[0], c[1]) for c in S.cols_of(t)]
        got = tables.get(t["name"])
        if got == want:
            print("OK   " + t["name"])
        else:
            bad += 1
            g, w = dict(got or []), dict(want)
            diff = [f"only in the generator: {c}" for c in w if c not in g]
            diff += [f"only in the migrations: {c}" for c in g if c not in w]
            diff += [f"{c}: migrations `{g[c]}`, generator `{w[c]}`" for c in w if c in g and g[c] != w[c]]
            if not diff:
                diff = ["same columns, different order"]
            print("FAIL " + t["name"] + "  " + "; ".join(diff))
        if t.get("mv"):
            name, _, sel = t["mv"]
            ok = views.get(name) == norm(sel.replace("{db}", S.DB))
            bad += not ok
            print(("OK   " if ok else "FAIL ") + name + ("" if ok else "  view body differs from the generator"))
    return bad


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--migrations", nargs="+", default=[], help="directories holding the numbered .sql files")
    args = ap.parse_args()
    bind_keys = server_bind_keys()
    bad = 0
    print(f"== {len(Q)} statements, offline (names, tables, placeholders, brackets)")
    for q in Q:
        problems = check_statement(q, bind_keys)
        bad += bool(problems)
        tag = "" if q.get("server_checked", True) else "   [not yet through the server checkers]"
        print(("OK   " if not problems else "FAIL ") + q["id"] + tag + ("" if not problems else "  " + " | ".join(problems)))
    print("== materialized view bodies: output column names against the target table")
    for t in S.T:
        if t.get("mv"):
            name, problems = check_view(t)
            bad += bool(problems)
            print(("OK   " if not problems else "FAIL ") + name + ("" if not problems else "  " + " | ".join(problems)))
    if args.migrations:
        bad += check_migrations(args.migrations)
    pending = [q["id"] for q in Q if not q.get("server_checked", True)]
    print(f"statements still to go through check_queries.py and execute_empty.py on a server: {len(pending)} ({', '.join(pending)})")
    print(f"failed={bad}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
