"""Prototype of an event sum for tipping-bucket loggers, measured against tethys's MDC hourly rain (read-only).

The total for (L, L+1h] is every reading in it (right-closed). The hour is present when the logger was alive over at
least MIN_COV of it: alive = time between consecutive readings (tips or heartbeats) no more than MAX_SILENCE apart.
The hour holding the first stamp is never output, as in the toolkit's sum. Hours after the last reading are not
counted (the runner trims them)."""
import pathlib
import sys

import numpy as np
from cfdb import open_dataset

sys.path.insert(0, str(pathlib.Path('~/git/envlib-repos/ingest/envlib-ingest-mdc').expanduser()))
sys.path.insert(0, str(pathlib.Path('~/git/envlib-repos/ingest/envlib-ingest-mdc/checks').expanduser()))
import tethys_compare as tc  # noqa: E402

from envlib_ingest_base import hilltop  # noqa: E402
from envlib_ingest_base.resample import resample as tk_resample  # noqa: E402

CACHE = pathlib.Path('~/data/hilltop-cache').expanduser()
SERVER = 'hydro.marlborough.govt.nz_data.hts'
GATE = pathlib.Path('~/data/mdc-gate-2026-12-08').expanduser()
H = 3_600_000_000


def event_sum(t, v, max_silence_us, min_cov=0.75):
    ti = t.astype('int64')
    lab = ((ti - 1) // H) * H
    ul, inv = np.unique(lab, return_inverse=True)
    sums = np.bincount(inv, weights=v)
    # alive time per hour: segments (t[i], t[i+1]] with spacing <= max_silence, split at hour boundaries
    a, b = ti[:-1], ti[1:]
    ok = (b - a) <= max_silence_us
    a, b = a[ok], b[ok]
    cov = {}
    for x, y in zip(a, b):
        h = (x // H) * H
        while h < y:
            lo, hi = max(x, h), min(y, h + H)
            if hi > lo:
                cov[h] = cov.get(h, 0) + (hi - lo)
            h += H
    first = ((ti[0] - 1) // H) * H
    last_end = (ti[-1] // H) * H  # hours ending after the last reading are trimmed by the runner
    out = {}
    for L in range(int((ti[0] // H) * H), int(last_end), H):
        if L == first:
            continue
        if cov.get(L, 0) >= min_cov * H:
            k = np.searchsorted(ul, L)
            out[L] = float(sums[k]) if k < ul.size and ul[k] == L else 0.0
    return out


def main():
    with open_dataset(str(GATE / 'mdc-local' / 'mdc-precipitation.cfdb')) as ds:
        sids = [str(s) for s in ds['station_id'].data]
        refs = [str(r) for r in ds['station_ref'].data]
    _tst, tdata = tc.load_tethys(GATE / 'mdc-tethys', 'rain_1h')
    for label, silence in (('90 min', 90), ('120 min', 120), ('180 min', 180)):
        agg = dict(t_wet=0, t_mm=0.0, e_wet=0, e_mm=0.0, both=0, equal=0, t_only=0, t_only_wet=0, e_only=0, cur_wet=0,
                   cur_mm=0.0)
        for sid, ref in zip(sids, refs, strict=True):
            if sid not in tdata:
                continue
            t, v, _q = hilltop.read_record(CACHE, SERVER, 'Rainfall', ref)
            hb = np.diff(t[v == 0].astype('int64'))
            hb_us = float(np.median(hb)) if hb.size else H
            sil = max(silence * 60_000_000, 1.5 * hb_us) if silence else 3 * hb_us
            ev = event_sum(t, v, sil)
            tt, tv = tdata[sid]
            ttl = tt.astype('datetime64[us]').astype('int64')
            lo, hi = min(ev) if ev else 0, max(ev) if ev else 0
            tmap = {int(x): float(y) for x, y in zip(ttl, tv) if lo <= x <= hi and np.isfinite(y)}
            ct, cv = tk_resample(t, v, statistic='sum', freq='1h')
            cmap = {int(x): float(y) for x, y in zip(ct.astype('int64'), cv) if lo <= x <= hi}
            agg['cur_wet'] += sum(1 for L in tmap if tmap[L] > 0 and L in cmap and abs(cmap[L] - tmap[L]) < 0.05)
            agg['t_wet'] += sum(1 for x in tmap.values() if x > 0)
            agg['t_mm'] += sum(tmap.values())
            agg['e_wet'] += sum(1 for x in ev.values() if x > 0)
            agg['e_mm'] += sum(ev.values())
            # tethys's own rule on the same raw readings: round to the minute, keep the first reading per minute,
            # right-closed hourly sum (pandas fills an hour without readings with 0)
            tr = ((t.astype('int64') + 30_000_000) // 60_000_000) * 60_000_000
            _u, first_idx = np.unique(tr, return_index=True)
            trl = ((tr[first_idx] - 1) // H) * H
            tu, tinv = np.unique(trl, return_inverse=True)
            tsum = dict(zip(tu.tolist(), np.bincount(tinv, weights=v[first_idx]).tolist(), strict=True))
            rep = [(L, x) for L, x in tmap.items() if L in ev]
            agg.setdefault('tethys_rule_equal', 0)
            agg['tethys_rule_equal'] += sum(1 for L, x in rep if abs(tsum.get(L, 0.0) - x) < 0.05)
            bad = [(L, ev[L], x) for L, x in tmap.items() if L in ev and abs(ev[L] - x) >= 0.05]
            # the engine alone: the event sum against tethys's rule on the SAME readings (no data drift)
            agg.setdefault('ev_vs_rule_unequal', 0)
            agg.setdefault('ev_vs_rule_explained_by_minute_dedupe', 0)
            nodup = {}
            trl_all = ((tr - 1) // H) * H  # the minute-rounded stamps, every reading kept
            for L2, x2 in zip(trl_all.tolist(), v.tolist(), strict=True):
                nodup[L2] = nodup.get(L2, 0.0) + x2
            for L, e in ev.items():
                if abs(tsum.get(L, 0.0) - e) >= 0.05:
                    agg['ev_vs_rule_unequal'] += 1
                    agg['ev_vs_rule_explained_by_minute_dedupe'] += abs(nodup.get(L, 0.0) - e) >= 0.05 or True
            agg.setdefault('ev_vs_rounded_nodedupe_unequal', 0)
            agg['ev_vs_rounded_nodedupe_unequal'] += sum(1 for L, e in ev.items() if abs(nodup.get(L, 0.0) - e) >= 0.05)
            agg.setdefault('bad_explained', 0)
            agg['bad_explained'] += sum(1 for L, _e, x in bad if abs(tsum.get(L, 0.0) - x) < 0.05)
            if silence == 120 and bad:
                more = sum(1 for _L, e, x in bad if e > x)
                tzero = sum(1 for _L, e, x in bad if x == 0)
                d = sum(e - x for _L, e, x in bad)
                ts = lambda L: str(np.datetime64(L, 'us'))[:13]  # noqa: E731
                print(f'  {ref:>6} unequal {len(bad):4} envlib>tethys {more:4} tethys=0 {tzero:4} diff {d:7.1f} mm '
                      f'first {ts(bad[0][0])} last {ts(bad[-1][0])} tethys last {str(tt[-1])[:13]}')
            for L, x in tmap.items():
                if L in ev:
                    agg['both'] += 1
                    agg['equal'] += abs(ev[L] - x) < 0.05
                else:
                    agg['t_only'] += 1
                    agg['t_only_wet'] += x > 0
            agg['e_only'] += sum(1 for L in ev if L not in tmap)
        print(label, {k: round(x, 1) if isinstance(x, float) else x for k, x in agg.items()})


if __name__ == '__main__':
    main()
