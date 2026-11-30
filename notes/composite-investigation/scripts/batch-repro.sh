#!/usr/bin/env bash
# Run a list of SolidBench query instances once each on one engine (the image of a combination, optionally with a
# patched file mounted), against the SolidBench server, as jbr does (2026-11-30). For correctness checks: the rows of
# every instance are saved sorted, so two configurations can be compared as multisets with diff.
# Usage: [ENGINE_MOUNT=<host file>:<container file>] batch-repro.sh <combination> <label> <template>#<instance>...
# Output: ~/batch-repro/<label>/<template>-<instance>.tsv (sorted rows) and <label>/times.txt
set -uo pipefail
E=~/experiment-link-traversal-derived-resource
P=jbr-experiment-experiment-jbr-derived-resources-combinations
c=$1; label=$2; shift 2
out=~/batch-repro/$label; mkdir -p $out; : > $out/times.txt
docker rm -f solidbench-server comunica > /dev/null 2>&1
docker network rm sb-debug > /dev/null 2>&1
docker network create sb-debug > /dev/null
docker run -d --name solidbench-server --network sb-debug -p 3000:3000 \
  -v $E/generated/out-fragments/http/solidbench-server_3000/:/data ${P}-combination_${c}-solidbench-server > /dev/null
docker run -d --name comunica --network sb-debug -p 3001:3000 ${ENGINE_MOUNT:+-v $ENGINE_MOUNT} \
  -v $E/input/context-client.json:/tmp/context.json ${P}-combination_${c}-sparql-endpoint-comunica > /dev/null
until curl -sf -o /dev/null -H 'Host: solidbench-server:3000' http://localhost:3000/dbpedia.org/; do sleep 1; done
until curl -s -o /dev/null http://localhost:3001/sparql; do sleep 1; done
sleep 2
for item in "$@"; do
  template=${item%#*}; n=${item#*#}
  python3 - "$E/generated/out-queries/$template.sparql" "$n" > $out/query.sparql <<'EOF'
import sys
blocks = [b for b in open(sys.argv[1]).read().split('\n\n') if b.strip()]
print(blocks[int(sys.argv[2])])
EOF
  start=$(date +%s.%N)
  curl -s --max-time 190 -H 'Accept: text/tab-separated-values' --data-urlencode query@$out/query.sparql \
    http://localhost:3001/sparql | tail -n +2 | sort > $out/$template-$n.tsv
  echo "$template#$n $(wc -l < $out/$template-$n.tsv) rows $(printf '%.2f' $(echo "$(date +%s.%N) - $start" | bc)) s" >> $out/times.txt
done
docker rm -f solidbench-server comunica > /dev/null 2>&1
docker network rm sb-debug > /dev/null 2>&1
cat $out/times.txt
