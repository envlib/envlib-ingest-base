"""Replay the subhourly mean alarm over the raw caches, as the hourly cron would see it (read-only).

Old rule (runner.fit_alarm today): the window's modal logging interval is coarser than the dataset interval.
New rule (the assessment's planned mean measure): fewer than 90 % of the window's mean outputs hold a reading.
Windows: 8 h of raw (UPDATE_HOURS 6 + LEAD_HOURS 2), one per hour, over each station's cached record."""
import collections
import importlib.util
import pathlib

import numpy as np

from envlib_ingest_base import hilltop
from envlib_ingest_base.intervals import current_interval
from envlib_ingest_base.resample import resample

C = pathlib.Path('~/data/hilltop-cache').expanduser()
F = 600_000_000
H = 3_600_000_000


def load(path):
    spec = importlib.util.spec_from_file_location('st_' + path.parent.name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def new_rule(t):
    mt, _mv = resample(t, np.ones(t.size), statistic='mean', freq='10min')
    if mt.size == 0:
        return None
    lab = mt.astype('int64')
    ti = t.astype('int64')
    held = np.searchsorted(ti, lab + F, side='left') - np.searchsorted(ti, lab, side='left') > 0
    return float(held.mean())


def old_rule(t):
    modal = current_interval(t, days=int(np.ceil((t[-1] - t[0]) / np.timedelta64(1, 'D')) + 1))
    return modal


base = pathlib.Path('~/git/envlib-repos/ingest').expanduser()
councils = {
    'gdc': ('hilltop.gdc.govt.nz_data.hts', load(base / 'envlib-ingest-gdc/stations.py'),
            {'Flow': 'FLOW_10MIN', 'Water Level': 'STAGE_10MIN'}),
    'mdc': ('hydro.marlborough.govt.nz_data.hts', load(base / 'envlib-ingest-mdc/stations.py'),
            {'Flow': 'FLOW_SUBHOURLY', 'Stage': 'STAGE_SUBHOURLY'}),
}
for council, (server, st, tables) in councils.items():
    counts = collections.Counter()
    per_station = collections.Counter()
    for meas, tname in tables.items():
        for ref, row in getattr(st, tname).items():
            t, _v, _q = hilltop.read_record(C, server, meas, ref)
            t = t[t >= np.datetime64(row['start'], 'us')]
            if t.size < 2:
                continue
            ti = t.astype('int64')
            for end in range((ti[0] // H + 8) * H, int(ti[-1]), H):
                i0, i1 = np.searchsorted(ti, end - 8 * H), np.searchsorted(ti, end, side='right')
                w = t[i0:i1]
                if w.size < 2:
                    continue
                old = old_rule(w)
                old_alarm = old is not None and old > 600
                frac = new_rule(w)
                new_alarm = frac is not None and frac < 0.9
                counts[(old_alarm, new_alarm)] += 1
                if old_alarm != new_alarm:
                    per_station[(meas, ref, 'old' if old_alarm else 'new')] += 1
    print(council, 'windows (old alarm, new alarm):', dict(counts))
    for k, n in per_station.most_common(12):
        print('   ', k, n)
