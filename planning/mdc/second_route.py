"""Second, independent route (pandas) for the numbers the plan asserts about MDC's rain (read-only)."""
import collections
import pathlib

import numpy as np
import pandas as pd
from cfdb import open_dataset

C = pathlib.Path('~/data/hilltop-cache').expanduser() / 'hydro.marlborough.govt.nz_data.hts' / 'rainfall'
GATE = pathlib.Path('~/data/mdc-gate-2026-12-08').expanduser()


def load(ref):
    d = C / ref
    import json
    man = json.loads((d / 'manifest.json').read_text())
    parts = [np.load(d / p['file']) for p in man['pieces']]
    s = pd.Series(np.concatenate([p['v'] for p in parts]),
                  index=pd.to_datetime(np.concatenate([p['t'] for p in parts]), unit='us'))
    s = s[~s.index.duplicated()].sort_index()
    return s[np.isfinite(s.values)]


refs = sorted(p.name for p in C.iterdir() if p.is_dir())
tips = beats = 0
hb = collections.Counter()
sil = collections.Counter()
wet = 0
mm = 0.0
for ref in refs:
    s = load(ref)
    tips += int((s > 0).sum())
    beats += int((s == 0).sum())
    z = s[s == 0].index.to_series().diff().dropna()
    hb[int(round(z.median().total_seconds() / 60))] += 1
    gaps = s.index.to_series().diff().dropna().dt.total_seconds() / 60
    sil['=120'] += int((gaps == 120).sum())
    sil['120<g<=180'] += int(((gaps > 120) & (gaps <= 180)).sum())
    sil['>180'] += int((gaps > 180).sum())
    # event sum with pandas: alive minutes per hour from segments <= 120 min, right-closed hourly sum
    tot = s.resample('1h', closed='right', label='left').sum(min_count=1)
    alive = pd.Series(0.0, index=tot.index)
    t = s.index
    for a, b in zip(t[:-1], t[1:]):
        if (b - a) > pd.Timedelta('120min'):
            continue
        h = a.floor('1h')
        while h < b:
            lo, hi = max(a, h), min(b, h + pd.Timedelta('1h'))
            if hi > lo and h in alive.index:
                alive[h] += (hi - lo).total_seconds()
            h += pd.Timedelta('1h')
    first = (t[0] - pd.Timedelta('1us')).floor('1h')
    last_end = t[-1].floor('1h')
    keep = (alive >= 0.75 * 3600) & (alive.index != first) & (alive.index < last_end)
    vals = tot[keep].fillna(0.0)
    wet += int((vals > 0).sum())
    mm += float(vals.sum())
print('gauges', len(refs), 'tips', tips, 'heartbeat zeros', beats)
print('heartbeat interval (min) -> gauges', dict(hb))
print('silences', dict(sil))
print('event sum (all 26 gauges, whole cache, not restricted to tethys overlap): wet hours', wet, 'mm', round(mm, 1))
