# Per-operator tuple counts (arrived/filtered/pruned) of q15#0 in each replication of the FedShop full run (2026-11-29),
# from the adaptive join statistics in query-results-raw.json. Run in ~/jbr-experiment-fedshop-discovery-full on the VM.
import json
d = json.load(open('combinations/combination_0/output/query-results-raw.json'))
q = [r for r in d if r['name'] == 'q15' and str(r['id']) == '0']
names = ['listing', 'page', 'offer-product', 'offer-vendor', 'vendor-country', 'reviewer-country', 'reviewer-name',
         'review-for', 'review-reviewer', 'review-publisher', 'C review star', 'C offer star', 'C reviewer star']
print('operator          ' + ''.join('%22s' % ('rep%d arr/filt/pruned' % i) for i in range(len(q))))
for i, n in enumerate(names):
    cells = []
    for r in q:
        ts = r['adaptiveStats'][0]['timeseries']
        cells.append('%d/%d/%d' % (sum(ts['arrived'].get(str(i), [])), sum(ts['filtered'].get(str(i), [])),
                                   sum(ts['pruned'].get(str(i), []))))
    print('%-18s' % n + ''.join('%22s' % c for c in cells))
for k in ('results', 'bindings'):
    print(k, [sum(v) if isinstance(v, list) else v for v in (r['adaptiveStats'][0]['timeseries'].get(k) for r in q)])
for j, r in enumerate(q):
    c = r['adaptiveStats'][0]['timeseries']['composites']
    print('rep', j, {k: sorted((x['domain'].split('/')[3], x['at']) for x in v) for k, v in c.items()})
