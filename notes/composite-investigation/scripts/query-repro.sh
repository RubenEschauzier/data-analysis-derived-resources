#!/usr/bin/env bash
# Run one SolidBench query instance several times on the engine image of a combination, against the SolidBench
# server, as jbr does (2026-11-29). The first run warms the engine up; every run's rows (TSV, with the seconds since
# the request) and the engine log (at the given level) are kept.
# ENGINE_MOUNT=<host file>:<container file> mounts a patched engine file.
# Usage: query-repro.sh <combination> <template> <instance> <label> [runs (default 4)] [log level (default warn)]
# Output: ~/query-repro/<label>-<template>-<instance>-run<k>.tsv and <label>-<template>-<instance>-engine.log
set -uo pipefail
E=~/experiment-link-traversal-derived-resource
P=jbr-experiment-experiment-jbr-derived-resources-combinations
c=$1; template=$2; n=$3; label=$4; runs=${5:-4}; level=${6:-warn}
out=~/query-repro; mkdir -p $out
query=$out/$template-$n.sparql
python3 - "$E/generated/out-queries/$template.sparql" "$n" > $query <<'EOF'
import sys
blocks = [b for b in open(sys.argv[1]).read().split('\n\n') if b.strip()]
print(blocks[int(sys.argv[2])])
EOF
docker rm -f solidbench-server comunica > /dev/null 2>&1
docker network rm sb-debug > /dev/null 2>&1
docker network create sb-debug > /dev/null
docker run -d --name solidbench-server --network sb-debug -p 3000:3000 \
  -v $E/generated/out-fragments/http/solidbench-server_3000/:/data ${P}-combination_${c}-solidbench-server > /dev/null
docker run -d --name comunica --network sb-debug -p 3001:3000 -e LOG_LEVEL=$level ${ENGINE_MOUNT:+-v $ENGINE_MOUNT} \
  -v $E/input/context-client.json:/tmp/context.json ${P}-combination_${c}-sparql-endpoint-comunica > /dev/null
until curl -sf -o /dev/null -H 'Host: solidbench-server:3000' http://localhost:3000/dbpedia.org/; do sleep 1; done
until curl -s -o /dev/null http://localhost:3001/sparql; do sleep 1; done
sleep 2
for k in $(seq 1 $runs); do
  echo "=== run $k $(date +%s.%N)" >> $out/marks.txt
  start=$(date +%s.%N)
  curl -s -N --max-time 190 -H 'Accept: text/tab-separated-values' --data-urlencode query@$query \
    http://localhost:3001/sparql | while IFS= read -r line; do
      printf '%.3f\t%s\n' "$(echo "$(date +%s.%N) - $start" | bc)" "$line"
    done > $out/$label-$template-$n-run$k.tsv
  end=$(echo "$(date +%s.%N) - $start" | bc)
  echo "$label $template#$n run $k: $(($(wc -l < $out/$label-$template-$n-run$k.tsv) - 1)) rows, last at $(tail -1 $out/$label-$template-$n-run$k.tsv | cut -f1) s, end at $(printf '%.3f' $end) s"
  sleep 1
done
docker logs comunica > $out/$label-$template-$n-engine.log 2>&1
docker rm -f solidbench-server comunica > /dev/null 2>&1
docker network rm sb-debug > /dev/null 2>&1
