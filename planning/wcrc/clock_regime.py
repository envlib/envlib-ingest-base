"""Which clock does each kept WCRC series stamp in? Read-only: one GetData per series, 2026-09-27 00:00-05:00 server
time, the night New Zealand daylight time began (02:00 NZST became 03:00 NZDT).

- `local`: no stamp strictly inside (02:00, 03:00), and the gap that spans the hour is 55-65 min longer than the
  series' step (the night's median spacing): the real shapes are `02:00+65` at 5 min and `01:45+75` at 15 min.
  CORRECTED 2026-12-17: this is an hour of lost readings, not evidence of a clock change. The two tidal loggers with
  the hole kept one clock from March to December by their tides, and most of the 40 series it flags are on NZST
  (review wcrc-clocks-plan-1; planning/wcrc/README.md, "The clock"). Read `local` as "has the hole".
- `fixed NZST`: a stamp strictly inside (02:00, 03:00), or, for a logger whose step is an hour or more, a spanning gap
  no longer than its step. The logger did not jump.
- `undetermined`: too few readings that night (an event logger, a dead or newer series), or a gap that is neither.

`--self-test` runs the rule on series built like the real loggers' (5 min, 15 min at an odd phase, hourly; jumped and
not; an event gauge); it must pass, and each case fails against its own mutant of the rule (see `MUTANTS`).

Each series is read under its recorded name (stations.MEASUREMENTS for flow and stage; config's for rain). Writes a JSON
of the verdicts beside its log.

    uv run python planning/wcrc/clock_regime.py OUT.json   (from envlib-ingest-wcrc, PYTHONPATH=.)
"""

import json
import sys
import time

import numpy as np
import pandas as pd

import config
from envlib_ingest_base import hilltop_council

FROM, TO = '2026-09-27 00:00', '2026-09-27 05:00'
H2, H3 = pd.Timestamp('2026-09-27 02:00'), pd.Timestamp('2026-09-27 03:00')


def verdict(t, mutant=None):
    t = pd.Series(pd.to_datetime(t)).sort_values().reset_index(drop=True)
    if t.size < 3:
        return 'undetermined', f'n={t.size}'
    inside = int(((t > H2) & (t < H3)).sum()) if mutant != 'closed hour' else int(((t >= H2) & (t < H3)).sum())
    d = np.diff(t.values).astype('timedelta64[s]').astype(int) / 60
    step = float(np.median(d))
    if inside:
        return 'fixed NZST', f'n={t.size} step={step:g} min, {inside} stamps inside 02:00-03:00'
    span = [k for k in range(d.size) if t[k] <= H2 and t[k + 1] >= H3]
    if not span:
        return 'undetermined', f'n={t.size} step={step:g} min, no readings on both sides of the hour'
    k = span[0]
    extra = d[k] - step
    where = f'{t[k]:%H:%M}+{d[k]:g}'
    lo = 55 if mutant != 'any gap' else 0
    if lo <= extra <= 65:
        return 'local', f'n={t.size} step={step:g} min, gap {where}'
    if step >= 60 and extra <= 5 and mutant != 'no hourly branch':
        return 'fixed NZST', f'n={t.size} step={step:g} min, gap {where}'
    return 'undetermined', f'n={t.size} step={step:g} min, spanning gap {where}'


def _night(step_min, phase_min=0, jump=False, start='2026-09-27 00:00', end='2026-09-27 05:00'):
    """A night's stamps as a logger writes them: a reading every step from the phase (in NZST). A jumped logger stamps
    each reading after 02:00 NZST an hour later, its clock having skipped from 02:00 to 03:00; the real 5-min shape is
    02:00 then 03:05 (`02:00+65`). Stamps past the window's end are dropped, as the request's `To` drops them."""
    t = pd.date_range(pd.Timestamp(start) + pd.Timedelta(minutes=phase_min), end, freq=f'{step_min}min')
    if jump:
        t = pd.DatetimeIndex([x if x <= H2 else x + pd.Timedelta('1h') for x in t])
        t = t[t <= pd.Timestamp(end)]
    return pd.Series(t)


CASES = [  # (name, stamps, expected verdict)
    ('5 min, jumped (02:00+65)', _night(5, jump=True), 'local'),
    ('5 min, continuous', _night(5), 'fixed NZST'),
    ('15 min at :10:46, jumped (01:55+75)', _night(15, phase_min=10.77, jump=True), 'local'),
    ('15 min at :10:46, continuous', _night(15, phase_min=10.77), 'fixed NZST'),
    ('hourly, jumped (02:00+120)', _night(60, jump=True), 'local'),
    ('hourly, continuous', _night(60), 'fixed NZST'),
    ('event gauge, two heartbeats', pd.Series(pd.to_datetime(['2026-09-27 00:00', '2026-09-27 03:00'])), 'undetermined'),
    ('5 min, a 30-min outage across the hour', _night(5)[lambda s: (s < H2 + pd.Timedelta('10min')) |
                                                      (s > H2 + pd.Timedelta('35min'))].reset_index(drop=True),
     'fixed NZST'),
    ('15 min, a 3-h outage', _night(15)[lambda s: (s < H2 - pd.Timedelta('1h')) | (s > H3 + pd.Timedelta('1h'))]
     .reset_index(drop=True), 'undetermined'),
]
MUTANTS = ['closed hour', 'any gap', 'no hourly branch']  # each must fail at least one case


def self_test():
    ok = True
    for name, t, want in CASES:
        got = verdict(t)[0]
        ok &= got == want
        print(f'  {"ok  " if got == want else "FAIL"} {name}: {got} (want {want})')
    for m in MUTANTS:
        caught = [name for name, t, want in CASES if verdict(t, mutant=m)[0] != want]
        ok &= bool(caught)
        print(f'  mutant {m!r}: {"caught by " + ", ".join(caught) if caught else "NOT CAUGHT"}')
    print('SELF-TEST PASS' if ok else 'SELF-TEST FAIL')
    return 0 if ok else 1


def main(out):
    a = hilltop_council.make_adapter(config)
    rows = []
    for key, s in config.SERIES.items():
        a.stations(key)
        for sid, row in sorted(a._rows[key].items()):
            if sid in s.get('excluded', ()):
                continue
            name = a._name_of(key, sid)
            if name is None:
                continue
            try:
                df = a.source.ht.get_data(row['SiteName'], name, from_date=FROM, to_date=TO)
                t = pd.to_datetime(df['Time']) if 'Time' in df else pd.Series([], dtype='datetime64[ns]')
            except Exception as e:  # noqa: BLE001 - a failed read is an undetermined series, named
                rows.append({'series': key, 'site_id': sid, 'site': row['SiteName'], 'name': name,
                             'verdict': 'undetermined', 'detail': f'read failed: {type(e).__name__}'})
                continue
            v, detail = verdict(t)
            rows.append({'series': key, 'site_id': sid, 'site': row['SiteName'], 'name': name, 'verdict': v,
                         'detail': detail})
            time.sleep(0.2)
    with open(out, 'w') as f:
        json.dump(rows, f, indent=1)
    counts = pd.DataFrame(rows).groupby(['series', 'verdict']).size()
    print(counts.to_string())
    for r in rows:
        print(f"  {r['series']:5s} {r['site_id']:>5s} {r['site'][:34]:34s} {r['name'][:18]:18s} {r['verdict']:12s} "
              f"{r['detail']}")


if __name__ == '__main__':
    sys.exit(self_test() if sys.argv[1] == '--self-test' else main(sys.argv[1]))
