"""Rain max_gap evidence for an SOS council (planning/tdc-trc/max_gap_table.py with the SOS cache key and shorter gaps):
the toolkit's event sum over each usable, active gauge's 60-day raw cache at several max_gap values. For each: hours
stored, wet hours (hours holding a tip) left absent, and the mm in them; and each gauge's longest silence and its
heartbeat (the median spacing of its zeros).

    uv run python <this> CONFIG OUT.json   (from the council's repo: reads assessment/assessment.json)
"""

import json
import sys

import numpy as np

from envlib_ingest_base import hilltop, hilltop_council, resample

config = hilltop_council.load_config(sys.argv[1])
a = json.load(open('assessment/assessment.json'))
server = hilltop_council.server_key(config)
RAIN = hilltop_council.names_of(config, 'rain')[0]
GAPS = ('65min', '75min', '90min', '2h', '3h')
tot = {g: {'stored': 0, 'wet_lost': 0, 'mm_lost': 0.0} for g in GAPS}
wet_all, mm_all, per = 0, 0.0, {}
H = np.timedelta64(1, 'h')
for sid, st in a['sites'].items():
    if not st['usable'] or RAIN not in st['measurements'] or not st['measurements'][RAIN]['active']:
        continue
    t, v, _q = hilltop.read_record(config.CACHE_DIR, server, RAIN, sid)
    t0 = t[0].astype('datetime64[h]') + H  # hours fully inside the record (first-stamp hour aside)
    lab = (t - np.timedelta64(1, 'us')).astype('datetime64[h]')  # right-closed: (L, L+1h] -> L
    wet_h = {}
    for L, x in zip(lab[(v > 0) & (lab >= t0)], v[(v > 0) & (lab >= t0)], strict=True):
        wet_h[L] = wet_h.get(L, 0.0) + x
    wet_all += len(wet_h)
    mm_all += sum(wet_h.values())
    gaps_min = np.diff(t) / np.timedelta64(1, 'm')
    zeros = t[v == 0]
    hb = float(np.median(np.diff(zeros) / np.timedelta64(1, 'm'))) if zeros.size > 1 else None
    per[sid] = {'name': st['name'], 'heartbeat_min': hb, 'longest_silence_min': float(gaps_min.max()),
                'silences_over': {g: 0 for g in GAPS}, 'wet_lost': {}}  # fmt: skip
    for g in GAPS:
        g_min = np.timedelta64(np.timedelta64(int(g[:-3]) if g.endswith('min') else int(g[:-1]) * 60, 'm'))
        per[sid]['silences_over'][g] = int((gaps_min > g_min / np.timedelta64(1, 'm')).sum())
        lt, _lv = resample(t, v, statistic='sum', freq='1h', events=True, max_gap=g)
        stored = set(np.asarray(lt).astype('datetime64[h]').tolist())
        lost = [L for L in wet_h if L.tolist() not in stored]
        tot[g]['stored'] += len(stored)
        tot[g]['wet_lost'] += len(lost)
        tot[g]['mm_lost'] += sum(wet_h[L] for L in lost)
        per[sid]['wet_lost'][g] = len(lost)
out = {'gauges': len(per), 'wet_hours': wet_all, 'wet_mm': round(mm_all, 1), 'by_gap': tot, 'per_gauge': per}
json.dump(out, open(sys.argv[2], 'w'), indent=1, default=str)
print(f'{len(per)} gauges, {wet_all} wet hours ({mm_all:.1f} mm) in the 60-day cache')
for g in GAPS:
    print(f'max_gap {g:>6}: stored {tot[g]["stored"]:6d} hours; wet hours absent {tot[g]["wet_lost"]:4d} '
          f'({tot[g]["mm_lost"]:.1f} mm)')
hbs = sorted((p['heartbeat_min'] or 0, s) for s, p in per.items())
print('heartbeats (median minutes between zeros):', [(s, round(h, 1)) for h, s in hbs])
