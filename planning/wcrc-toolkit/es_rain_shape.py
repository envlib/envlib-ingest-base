"""ES's event-logged rain in the 60-day raw cache: what the readings are. Per usable active gauge: the smallest
positive value (the tip), the share of readings on the 5-min grid, positive readings on and off the grid, the largest
reading, readings worth more than 4 tips that follow a silence longer than 10 min (the shape of a council-made slot
total, review mdc-gaps-plan-1 finding 2), and the quality codes. Run from envlib-ingest-es: uv run python <this> config.py"""
import collections, json, sys
import numpy as np
from envlib_ingest_base import hilltop, hilltop_council
config = hilltop_council.load_config(sys.argv[1])
a = json.load(open('assessment/assessment.json'))
server = hilltop.server_key(config.BASE_URL, config.HTS)
meas = config.SERIES['rain']['measurement']
codes, tips, suspects, tot = collections.Counter(), collections.Counter(), [], collections.Counter()
for sid, st in sorted(a['sites'].items()):
    m = st['measurements'].get(meas)
    if not st['usable'] or m is None or not m['active']:
        continue
    t, v, q = hilltop.read_record(config.CACHE_DIR, server, meas, sid)
    if t.size < 2:
        continue
    tot['gauges'] += 1; tot['readings'] += t.size
    sec = (t.astype('int64') // 1_000_000)
    on5 = sec % 300 == 0
    pos = v > 0
    tip = float(v[pos].min()) if pos.any() else float('nan')
    tips[round(tip, 3)] += 1
    tot['on_grid'] += int(on5.sum()); tot['pos_on_grid'] += int((pos & on5).sum()); tot['pos_off_grid'] += int((pos & ~on5).sum())
    gap = np.r_[np.inf, np.diff(sec)]
    sus = pos & (v > 4 * tip + 1e-9) & (gap > 600)
    for i in np.flatnonzero(sus):
        suspects.append((sid, st['name'], str(t[i])[:16], float(v[i]), int(gap[i] // 60), q[i]))
    for c in q[pos]:
        codes[None if np.isnan(c) else int(c)] += 1
print(dict(tot)); print('tip sizes (gauges):', dict(tips)); print('quality codes of positive readings:', dict(codes))
print(f'{len(suspects)} readings > 4 tips after a silence > 10 min:')
for s in suspects[:40]:
    print('  ', s)
