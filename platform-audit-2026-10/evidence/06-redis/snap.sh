#!/bin/bash
# read-only snapshot; usage snap.sh <tag>
T=$1
R="kubectl --context franktrench-production-admin -n trenchers exec redis-0 -c redis -- redis-cli"
date -u +%FT%TZ > $T.time
$R INFO ALL > $T.info.txt 2>&1
$R CONFIG GET maxmemory > $T.config.txt 2>&1
for c in maxmemory-policy save appendonly client-output-buffer-limit timeout maxclients tcp-keepalive repl-backlog-size notify-keyspace-events stream-node-max-entries lazyfree-lazy-user-del; do $R CONFIG GET $c >> $T.config.txt 2>&1; done
$R MEMORY STATS > $T.memstats.txt 2>&1
$R DBSIZE > $T.dbsize.txt 2>&1
$R CLIENT LIST > $T.clients.txt 2>&1
$R PUBSUB CHANNELS '*' > $T.channels.txt 2>&1
$R PUBSUB NUMPAT > $T.numpat.txt 2>&1
$R SLOWLOG GET 50 > $T.slowlog.txt 2>&1
$R LATENCY LATEST > $T.latency.txt 2>&1
$R INFO COMMANDSTATS > $T.cmdstats.txt 2>&1
