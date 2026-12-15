"""Rain max_gap evidence for an event-logging council (GWRC's planning/gwrc/max_gap_table.py, with the output path
as an argument; first used for TDC, 2026-12-11): the toolkit's event sum over each usable gauge's 60-day raw cache,
at several max_gap values. For each: hours stored, wet hours (hours holding a tip) left absent, and the mm in them.

    uv run python <this> CONFIG OUT.json   (from the council's repo: reads assessment/assessment.json)
"""
import json
import sys

import numpy as np

from envlib_ingest_base import hilltop, hilltop_council, resample

config = hilltop_council.load_config(sys.argv[1])
a = json.load(open('assessment/assessment.json'))
server = hilltop.server_key(config.BASE_URL, config.HTS)
RAIN = hilltop_council.names_of(config, 'rain')[0]  # 'Rainfall' at most councils, 'Rainfall (raw)' at WCRC
GAPS =('2h', '3h', '4h', '6h', '8h', '12h')
tot = {g: {'stored': 0, 'wet_lost': 0, 'mm_lost': 0.0} for g in GAPS}
wet_all, mm_all, per = 0, 0.0, {}
H = np.timedelta64(1, 'h')
for sid, st in a['sites'].items():
    if not st['usable'] or RAIN not in st['measurements'] or not st['measurements'][RAIN]['active']:
        continue
    t, v, q = hilltop.read_record(config.CACHE_DIR, server, RAIN, sid)
    t0 = t[0].astype('datetime64[h]') + H  # hours fully inside the record (first-stamp hour aside)
    lab = (t - np.timedelta64(1, 'us')).astype('datetime64[h]')  # right-closed: (L, L+1h] -> L
    wet_h = {}
    for L, x in zip(lab[(v > 0) & (lab >= t0)], v[(v > 0) & (lab >= t0)]):
        wet_h[L] = wet_h.get(L, 0.0) + x
    wet_all += len(wet_h)
    mm_all += sum(wet_h.values())
    per[sid] = {'name': st['name']}
    for g in GAPS:
        lt, lv = resample(t, v, statistic='sum', freq='1h', events=True, max_gap=g)
        stored = set(np.asarray(lt).astype('datetime64[h]').tolist())
        lost = [L for L in wet_h if L.tolist() not in stored]
        tot[g]['stored'] += len(stored)
        tot[g]['wet_lost'] += len(lost)
        tot[g]['mm_lost'] += sum(wet_h[L] for L in lost)
        per[sid][g] = (len(stored), len(lost), round(sum(wet_h[L] for L in lost), 1))
print(f'{len(per)} active usable gauges; {wet_all} wet hours, {mm_all:.1f} mm in the cache')
print('| max_gap | hours stored | wet hours absent | mm in them | share of wet hours |')
print('|---|---|---|---|---|')
for g in GAPS:
    x = tot[g]
    print(f"| {g} | {x['stored']} | {x['wet_lost']} | {x['mm_lost']:.1f} | {x['wet_lost'] / wet_all:.2%} |")
worst = sorted(per.items(), key=lambda kv: -kv[1]['2h'][1])[:10]
print('gauges losing most wet hours at 2h (stored, wet absent, mm) at 2h / 3h / 6h:')
for sid, p in worst:
    print(f"  {sid:>6} {p['name'][:40]:40} {p['2h']} {p['3h']} {p['6h']}")
json.dump(per, open(sys.argv[2], 'w'), indent=1, default=str)
