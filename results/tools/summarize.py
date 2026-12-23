import json, sys, statistics, pathlib
m = sys.argv[1]; R = pathlib.Path('/Users/x/pinot-scale/results')/m
q = json.load(open(R/'queries.json'))
print(f"## {m} headline queries (unmodified harness)")
for p, d in q['panels'].items():
    print(p, {k: round(v['p50'],1) for k,v in d.items()})
print('capacity', {k: round(v,2) for k,v in q['capacity_qps'].items()})
pg = q['postgres_bytes']; ps = q['pinot_size']['reportedSizeInBytes']
print('PG table', pg['table'], 'idx', pg['indexes'], 'total MB', round((pg['table']+pg['indexes'])/1e6,1), 'pinot MB', round(ps/1e6,1))
if (R/'queries-aligned.json').exists():
    a = json.load(open(R/'queries-aligned.json'))
    print(f"## {m} aligned"); print('anchor age s', round(a['anchor_age_seconds_at_start']), a['window_row_counts'])
    for p, d in a['panels'].items(): print(p, {k: round(v['p50'],1) for k,v in d.items()})
    print('capacity', {k: round(v,2) for k,v in a['capacity_qps'].items()})
print('## load (per round tps / checkout p99 / dash p50,p99)')
for d in ['none','primary','matview','replica','pinot']:
    rows = [json.load(open(R/f'load-round{r}-{d}.json')) for r in range(3) if (R/f'load-round{r}-{d}.json').exists()]
    tps = [x['transactions_per_second'] for x in rows]
    p99 = [x['checkout_ms']['p99'] for x in rows]
    dm = [x['dashboard_ms'] for x in rows if x['dashboard_ms']]
    print(f"{d:8} tps {[round(t) for t in tps]} median {round(statistics.median(tps))} mean {round(statistics.mean(tps))} | co p99 {[round(x,1) for x in p99]} median {round(statistics.median(p99),1)} | dash p50 {[round(x['p50']) for x in dm]} p99 {[round(x['p99']) for x in dm]} | dash n {[x['dashboard_queries'] for x in rows]}")
