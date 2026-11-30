#!/usr/bin/env bash
# Reproduce the short-3 duplicates (2026-11-29): run interactive-short-3 instance <n> on the engine image of a
# combination, against the SolidBench server, as jbr does, and save the rows (TSV) it streams before its timeout.
# Usage: short3-repro.sh <combination> <instance> <label>
set -uo pipefail
E=~/experiment-link-traversal-derived-resource
P=jbr-experiment-experiment-jbr-derived-resources-combinations
c=$1; n=$2; label=$3
out=~/short3-repro; mkdir -p $out
python3 - "$E/generated/out-queries/interactive-short-3.sparql" "$n" > $out/query-$n.sparql <<'EOF'
import sys
blocks = [b for b in open(sys.argv[1]).read().split('\n\n') if b.strip()]
print(blocks[int(sys.argv[2])])
EOF
docker rm -f solidbench-server comunica > /dev/null 2>&1
docker network rm sb-debug > /dev/null 2>&1
docker network create sb-debug > /dev/null
docker run -d --name solidbench-server --network sb-debug -p 3000:3000 \
  -v $E/generated/out-fragments/http/solidbench-server_3000/:/data ${P}-combination_${c}-solidbench-server > /dev/null
docker run -d --name comunica --network sb-debug -p 3001:3000 \
  -v $E/input/context-client.json:/tmp/context.json ${P}-combination_${c}-sparql-endpoint-comunica > /dev/null
until curl -sf -o /dev/null -H 'Host: solidbench-server:3000' http://localhost:3000/dbpedia.org/; do sleep 1; done
until curl -s -o /dev/null http://localhost:3001/sparql; do sleep 1; done
sleep 2
start=$(date +%s.%N)
curl -s -N --max-time 190 -H 'Accept: text/tab-separated-values' --data-urlencode query@$out/query-$n.sparql \
  http://localhost:3001/sparql | while IFS= read -r line; do
    printf '%.1f\t%s\n' "$(echo "$(date +%s.%N) - $start" | bc)" "$line"
  done > $out/$label-$n.tsv
docker logs comunica > $out/$label-$n-engine.log 2>&1
docker rm -f solidbench-server comunica > /dev/null 2>&1
docker network rm sb-debug > /dev/null 2>&1
echo "$label instance $n: $(($(wc -l < $out/$label-$n.tsv) - 1)) rows"
