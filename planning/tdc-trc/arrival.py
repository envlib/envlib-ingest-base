"""When do a council's readings for the hour just ended arrive? One snapshot of every usable station's newest stamp
(its MeasurementList `To`, the server's NZST, in UTC), appended as one JSON line. Run it every few minutes after the
top of an hour, then `arrival.py report FILE` gives, at each snapshot minute, the share of active stations whose newest
stamp has reached the hour's top: the runner publishes an hour only once a station has a reading at or after its end.
GWRC's single-snapshot `planning/gwrc/freshness.py`, run as a series. Read-only; one MeasurementList per site.

    uv run python arrival.py snap CONFIG OUT.jsonl
    uv run python arrival.py report OUT.jsonl
"""

import collections
import json
import sys
import time

import numpy as np
import pandas as pd

from envlib_ingest_base import hilltop, hilltop_council


def snap(config_path, out):
    config = hilltop_council.load_config(config_path)
    a = hilltop_council.make_adapter(config)
    offset = pd.Timedelta(hours=int(config.UTC_OFFSET[1:3])) * (1 if config.UTC_OFFSET[0] == '+' else -1)
    start = pd.Timestamp.now(tz='UTC').tz_localize(None)
    lists, newest, failed = {}, {}, []
    for key, s in config.SERIES.items():
        a.stations(key)
        excluded = set(s.get('excluded', ()))
        for sid, row in a._rows[key].items():
            if sid in excluded:
                continue
            name = row['SiteName']
            if name not in lists:
                try:
                    lists[name] = a.source.ht.get_measurement_list(name)
                except Exception:  # noqa: BLE001 - a failed list is counted, not fatal
                    lists[name] = None
                    failed.append(name)
                time.sleep(0.1)
            ml = lists[name]
            if ml is None or ml.empty:
                continue
            # the site's recorded name when the series names several (toolkit 0.13.0), else the series' one name
            sel = ml[ml['MeasurementName'] == a._name_of(key, sid)]
            if not sel.empty:
                # through the site's clock (toolkit 0.14.0, config.SITE_CLOCKS): a site the table corrects is judged
                # on its true time, so a lead left over is one the table does not know
                nominal = np.array([(pd.Timestamp(sel['To'].max()) - offset).to_datetime64()], 'datetime64[us]')
                true = hilltop.site_times(a.clocks.get(sid), config.UTC_OFFSET, nominal)[0]
                if not np.isnat(true):
                    newest[f'{key}:{sid}'] = str(pd.Timestamp(true))
    end = pd.Timestamp.now(tz='UTC').tz_localize(None)
    with open(out, 'a') as f:
        f.write(json.dumps({'start': str(start), 'end': str(end), 'failed': failed, 'newest': newest}) + '\n')
    print(f'{start:%H:%M:%S}-{end:%H:%M:%S} UTC: {len(newest)} series, {len(failed)} failed lists')


def report(path):
    snaps = [json.loads(line) for line in open(path)]
    top = pd.Timestamp(snaps[0]['start']).floor('h')
    print(f'the hour ending {top} UTC; a series is active when its newest stamp is within 30 days')
    for sp in snaps:
        minute = (pd.Timestamp(sp['start']) - top).total_seconds() / 60
        by = collections.defaultdict(lambda: [0, 0])
        late = collections.defaultdict(list)
        for k, v in sp['newest'].items():
            key, t = k.split(':')[0], pd.Timestamp(v)
            if t < top - pd.Timedelta(days=30):
                continue
            by[key][0] += 1
            if t >= top:
                by[key][1] += 1
            else:
                late[key].append(round((top - t).total_seconds() / 60))
        cells = [f'{key} {n_ok}/{n} ({n_ok / n:.0%}), late by min median {np.median(late[key]) if late[key] else 0:.0f}'
                 for key, (n, n_ok) in sorted(by.items())]
        print(f'  :{minute:04.1f}  ' + '; '.join(cells))


if __name__ == '__main__':
    {'snap': lambda: snap(sys.argv[2], sys.argv[3]), 'report': lambda: report(sys.argv[2])}[sys.argv[1]]()
