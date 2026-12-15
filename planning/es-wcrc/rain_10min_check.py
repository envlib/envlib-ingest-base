"""ES's event-logged rain at 10 min against 1 h, over the 60-day raw cache: the toolkit's own event sum (resample,
events=True, config's max_gap) at both intervals, per active usable gauge. An hour whose six 10-min totals are all
stored should equal the hourly total; the report counts hours compared and differing, and how many hours each interval
stores. Run from the council's repo: `uv run python <this> config.py`.
"""
import json
import sys

import numpy as np

from envlib_ingest_base import hilltop, hilltop_council, resample

config = hilltop_council.load_config(sys.argv[1])
a = json.load(open('assessment/assessment.json'))
server = hilltop.server_key(config.BASE_URL, config.HTS)
rain = config.SERIES['rain']
tot = {'gauges': 0, 'hours': 0, 'tenmin': 0, 'compared': 0, 'differ': 0, 'hour_mm': 0.0, 'ten_mm_in_full_hours': 0.0}
worst = []
for sid, st in a['sites'].items():
    m = st['measurements'].get(rain['measurement'])
    if not st['usable'] or m is None or not m['active']:
        continue
    t, v, _q = hilltop.read_record(config.CACHE_DIR, server, rain['measurement'], sid)
    if t.size == 0:
        continue
    th, vh = resample(t, v, statistic='sum', freq='1h', events=True, max_gap=rain['max_gap'])
    tt, vt = resample(t, v, statistic='sum', freq='10min', events=True, max_gap=rain['max_gap'])
    tot['gauges'] += 1
    tot['hours'] += th.size
    tot['tenmin'] += tt.size
    hours = tt.astype('datetime64[h]')
    uh, counts = np.unique(hours, return_counts=True)
    full = uh[counts == 6]
    sums = {h: vt[hours == h].sum() for h in full}
    hv = dict(zip(th, vh))
    n_diff = 0
    for h, s in sums.items():
        if h in hv:
            tot['compared'] += 1
            tot['hour_mm'] += hv[h]
            tot['ten_mm_in_full_hours'] += s
            if not np.isclose(hv[h], s, atol=1e-9):
                tot['differ'] += 1
                n_diff += 1
    worst.append((n_diff, sid, st['name']))
print(json.dumps(tot, indent=1, default=float))
print('gauges with differing hours:', [w for w in sorted(worst, reverse=True) if w[0]][:10])
