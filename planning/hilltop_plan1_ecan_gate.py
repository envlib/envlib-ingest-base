"""ECan rain release gate for toolkit 0.9.0 (Hilltop plan 1; planning/hilltop-migration.md).

Runs ECan's production `fetch_and_resample` (1_Week, left-out hours marked) against an OLDER
toolkit's `resample` on the same live raw feed. Pass: per site, the outputs are identical except
that the new one lacks the old one's first hour (the endpoint's partial first hour), and nothing
straddles once hours are marked. Exit 1 on any other difference.

    # old resampler: a checkout of the previous release, e.g. `git worktree add /tmp/tk081 <0.8.1 commit>`
    <toolkit venv>/bin/python planning/hilltop_plan1_ecan_gate.py /tmp/tk081/envlib_ingest_base/resample.py

Reads `~/git/envlib-repos/ingest/envlib-ingest-ecan-env` (its `raw/config.py` and `raw/source.py`).
Read-only: one 1_Week request per ECan rain site (about 90).

The raw feed and `fetch_and_resample` are two separate fetches. A reading that ECan publishes between
them shows as a DIFF in which the new output is one hour later at both ends (2026-11-30: site 326112,
run at 19:1x UTC). Avoid running it in the first ~20 minutes after the hour, and re-run a lone DIFF
before treating it as real.
"""
import importlib.util, pathlib, sys
import numpy as np
ECAN = pathlib.Path.home() / 'git/envlib-repos/ingest/envlib-ingest-ecan-env'
sys.path[:0] = [str(ECAN / 'raw'), str(ECAN)]
import config, source
from envlib_ingest_base import mark_missing_slots
from envlib_ingest_base.resample import _freq_us, _prep, _sum_parts
spec = importlib.util.spec_from_file_location('old_resample', sys.argv[1])
old = importlib.util.module_from_spec(spec); spec.loader.exec_module(old)
cfg = config.DATASETS['precipitation']; meta = cfg['metadata']
kw = dict(statistic=meta['aggregation_statistic'], freq=meta['frequency_interval'], gap_multiplier=config.GAP_MULTIPLIER,
          min_coverage=config.MIN_COVERAGE, round_to=config.TIMESTAMP_ROUND)
stations = source.discover_stations(cfg)
raw = {}
for ref in sorted(stations):
    try:
        df = source.fetch_site(cfg, ref, '1_Week')
    except source.CadenceError:
        continue
    if df is not None:
        raw[ref] = (df['time'].to_numpy(), df['value'].to_numpy())
new = source.fetch_and_resample(cfg, '1_Week', stations)
same = first_only = 0; diffs = []; straddled = []; firsts = []
for ref, (t, v) in raw.items():
    ot, ov = old.resample(t, v, **kw)
    nt, nv = new.get(ref, (np.empty(0, 'datetime64[us]'), np.empty(0)))
    ws = source._window_start('1_Week')
    mt, mv = mark_missing_slots(t, v, cfg['native_slot'], start=ws, round_to=config.TIMESTAMP_ROUND)
    pt, pv = _prep(mt, mv, kw['round_to'], keep_nan=True)
    if _sum_parts(pt, pv, _freq_us(kw['freq']), None, kw['gap_multiplier'])[3].size:
        straddled.append(ref)
    if np.array_equal(ot, nt) and np.array_equal(ov, nv):
        same += 1
    elif ot.size == nt.size + 1 and np.array_equal(ot[1:], nt) and np.allclose(ov[1:], nv):
        first_only += 1
        firsts.append((ref, str(ot[0])[:13], float(ov[0]), str(t[0])[:19]))
    else:
        only_old = sorted(set(ot.astype(str)) - set(nt.astype(str))); only_new = sorted(set(nt.astype(str)) - set(ot.astype(str)))
        common = np.intersect1d(ot, nt); changed = [str(c) for c in common if ov[ot == c][0] != nv[nt == c][0]]
        diffs.append((ref, ot.size, nt.size, only_old[:4], only_new[:4], changed[:4]))
print(f'sites compared: {len(raw)}  identical: {same}  differ ONLY by the first slot: {first_only}  other: {len(diffs)}  '
      f'straddles after marking: {len(straddled)} {straddled}  (new output sites: {len(new)})')
print('identical sites:', same)
for f in firsts[:3]:
    print('  first-only e.g.', f)
for d in diffs:
    print('  DIFF', d)
sys.exit(1 if (diffs or straddled) else 0)
