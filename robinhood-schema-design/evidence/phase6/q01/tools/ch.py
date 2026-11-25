#!/usr/bin/env python3
"""Q01 helper: run ONE statement on the test ClickHouse (ft-1, clickhouse-evm-0).

Every statement carries max_execution_time = 60 and max_memory_usage = 3000000000.
Usage:  ch.py [-f FORMAT] [-p name=value ...] [--id QUERY_ID] < statement.sql
   or:  ch.py -q "SELECT 1"
"""
import subprocess, sys, argparse, uuid

BASE = ["kubectl", "-n", "ft-1", "exec", "-i", "clickhouse-evm-0", "--",
        "clickhouse-client", "--max_execution_time", "60",
        "--max_memory_usage", "3000000000"]


def run(sql, fmt=None, params=None, qid=None, extra=None, timeout=120):
    """Returns (returncode, stdout, stderr, query_id)."""
    qid = qid or "q01-" + uuid.uuid4().hex[:16]
    cmd = BASE + ["--query_id", qid]
    if fmt:
        cmd += ["--format", fmt]
    for k, v in (params or {}).items():
        cmd += [f"--param_{k}={v}"]
    for k, v in (extra or {}).items():
        cmd += [f"--{k}", str(v)]
    try:
        # The design statements select raw FixedString bytes: the answer is not valid UTF-8.
        p = subprocess.run(cmd, input=sql, capture_output=True, text=True, errors="replace", timeout=timeout)
        return p.returncode, p.stdout, p.stderr, qid
    except subprocess.TimeoutExpired as e:
        return 124, "", "client timeout after %ss" % timeout, qid


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("-q")
    ap.add_argument("-f", default=None)
    ap.add_argument("-p", action="append", default=[])
    ap.add_argument("--id", default=None)
    a = ap.parse_args()
    sql = a.q if a.q else sys.stdin.read()
    params = dict(x.split("=", 1) for x in a.p)
    rc, out, err, qid = run(sql, a.f, params, a.id)
    sys.stdout.write(out)
    if err.strip():
        sys.stderr.write(err)
    sys.exit(rc)
