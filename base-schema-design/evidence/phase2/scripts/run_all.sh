#!/bin/bash
cd "$(dirname "$0")"
export MAXRPS=3.3
python3 -u collect.py days > log_days.txt 2>&1
python3 -u collect.py runs > log_runs.txt 2>&1
python3 -u collect.py history > log_history.txt 2>&1
