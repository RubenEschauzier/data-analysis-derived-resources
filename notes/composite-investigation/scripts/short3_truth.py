"""The exact answer (bag semantics, no DISTINCT) of every interactive-short-3 instance, from the pods' profile cards.

Branch 1: <me> knows ?k . ?k hasPerson ?person   (in <me>'s card)
Branch 2: ?person knows ?k . ?k hasPerson <me>   (in ?person's card)
Both: ?k creationDate ?date . ?person firstName, lastName, id (in ?person's card).
"""
import re
import sys
from collections import defaultdict
from pathlib import Path

root = Path(sys.argv[1])  # generated/
V = 'http://solidbench-server:3000/www.ldbc.eu/ldbc_socialnet/1.0/vocabulary/'
TERM = re.compile(r'<[^>]*>|_:\S+|"(?:[^"\\]|\\.)*"(?:\^\^<[^>]*>|@[\w-]+)?')
me_re = re.compile(r'pods/(\d+)/profile/card#me> rdf:type')
instances = me_re.findall((root / 'out-queries' / 'interactive-short-3.sparql').read_text())

knows = defaultdict(list)        # person -> [(knows node (scoped to the card), friend, date)]
props = defaultdict(dict)        # person -> {firstName, lastName, id}
for card in (root / 'out-fragments' / 'http' / 'solidbench-server_3000' / 'pods').glob('*/profile/card.nq'):
    nodes = defaultdict(dict)
    owner_knows = []
    for line in card.open(encoding='utf-8'):
        t = TERM.findall(line)
        if len(t) < 3:
            continue
        s, p, o = t[:3]
        if p == f'<{V}knows>':
            owner_knows.append((s, o))
        elif p == f'<{V}hasPerson>':
            nodes[s]['person'] = o
        elif p == f'<{V}creationDate>' and s.startswith('_:'):
            nodes[s]['date'] = o
        elif p in (f'<{V}firstName>', f'<{V}lastName>', f'<{V}id>'):
            props[s][p.rsplit('/', 1)[1][:-1]] = o
    for s, k in owner_knows:
        n = nodes.get(k, {})
        knows[s].append((f'{card}|{k}', n.get('person'), n.get('date')))

for pod in instances:
    me = f'<http://solidbench-server:3000/pods/{pod}/profile/card#me>'
    rows = []
    for _, friend, date in knows[me]:                       # branch 1
        if friend in props and date and len(props[friend]) == 3:
            rows.append(('out', friend, date))
    for person, edges in knows.items():                      # branch 2
        for _, friend, date in edges:
            if friend == me and date and len(props[person]) == 3:
                rows.append(('in', person, date))
    out = sum(r[0] == 'out' for r in rows)
    print(f'{pod}: {len(rows)} rows ({out} from its own card, {len(rows) - out} from others\' cards); '
          f'distinct friends {len({r[1] for r in rows})}; persons with id/name in data: {len(props)}')
