"""GWRC evidence for the plan: clock across the 2026 DST changes (Stage), and how each GW rain gauge logs (14 days)."""
import json, sys, time, collections
import numpy as np, pandas as pd
from envlib_ingest_base import hilltop, hilltop_survey, intervals
src = hilltop.HilltopSource('https://hilltop.gw.govt.nz/', 'data.hts')
out = {'clock': [], 'rain': {}}
changes = hilltop_survey.nz_dst_changes(pd.Timestamp('2026-12-09 10:00'))
for site in ('Hutt River at Taita Gorge', 'Ruamahanga River at Waihenga', 'Waiwhetu Stream at Whites Line East'):
    for kind, at in changes:
        w = {'site': site, 'change': kind} | hilltop_survey._clock_window(src, site, 'Stage', at)
        out['clock'].append(w); print(w, flush=True); time.sleep(0.3)
sl = json.load(open('gwrc-sitelists.json'))['Rainfall']['rows']
ml = json.load(open('gwrc-survey/measurement-lists.json'))
ACT = '2026-11-08'
for sid, r in sorted(sl.items(), key=lambda x: x[1]['SiteName']):
    n = r['SiteName']; a = r['RecordingAuthority1'] or ''
    if not any(x['MeasurementName'] == 'Rainfall' and (x.get('To') or '') >= ACT for x in ml.get(n, [])):
        continue
    if not a.startswith('GW-') or 'Fire Index' in a:
        continue
    try:
        df = src.ht.get_data(n, 'Rainfall', from_date='2026-11-25 00:00', to_date='2026-12-09 10:00', raise_errors=True)
    except Exception as e:
        out['rain'][sid] = {'name': n, 'error': str(e)[:100]}; print(sid, n, 'ERR', e, flush=True); continue
    t = df['Time'].to_numpy().astype('datetime64[s]').astype('int64'); v = df['Value'].to_numpy(float)
    d = np.diff(np.sort(t))
    vals, cnt = np.unique(d[d > 0], return_counts=True) if d.size else (np.array([0]), np.array([1]))
    wet = v[v > 0]
    tips = collections.Counter(np.round(wet, 3)).most_common(3)
    es = intervals.event_share(df['Time'].to_numpy(), v)
    rec = {'name': n, 'auth': a, 'licence': r['DataLicense'], 'n': int(t.size), 'zeros': int((v == 0).sum()),
           'wet': int(wet.size), 'modal_s': int(vals[np.argmax(cnt)]), 'max_silence_h': round(float(d.max()) / 3600, 1) if d.size else None,
           'silences_over_2h': int((d > 7200).sum()), 'event_share': None if es is None else round(es, 2),
           'tips': [(float(k), c) for k, c in tips], 'total_mm': round(float(wet.sum()), 1), 'dupe_stamps': int((d == 0).sum())}
    out['rain'][sid] = rec; print(sid, rec, flush=True); time.sleep(0.3)
json.dump(out, open(sys.argv[1], 'w'), indent=1)
