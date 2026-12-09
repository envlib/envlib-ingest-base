import json, collections, sys
m = json.load(open(sys.argv[1]))
asof = '2026-11-08'  # active = last reading within 30 days of 2026-12-08
def flowish(n): return 'flow' in n.lower() and 'mean' not in n.lower() and 'avg' not in n.lower() and 'forecast' not in n.lower()
c = collections.Counter(); combos = collections.Counter(); act = collections.Counter()
for site, rows in m.items():
    names = [r['MeasurementName'] for r in rows if r.get('DataType') == 'SimpleTimeSeries']
    actn = [r['MeasurementName'] for r in rows if r.get('DataType') == 'SimpleTimeSeries' and (r.get('To') or '') >= asof]
    key = tuple(sorted(n for n in actn if n in ('Flow','Flow [Flow]','Flow 2','Flow (l/s)','Stage','Stage 2','Rainfall','Rainfall 2','Flow [Water Level for Small Streams]','Stage [Water Level for Small Streams]','Derived Flow','Flow (Derived)')))
    combos[key] += 1
for k, n in combos.most_common(40): print(n, k)
