"""How far behind are GWRC's stations? For every usable station active in the last 30 days, the MeasurementList's
`To` (the newest stamp, NZST) against the wall clock. Read-only; one MeasurementList per site."""
import json, sys, time, collections
import numpy as np, pandas as pd
from envlib_ingest_base import hilltop_council
config = hilltop_council.load_config(sys.argv[1])
a = hilltop_council.make_adapter(config)
src = a.source
seen, lags, failed = {}, collections.defaultdict(list), []
for key, s in config.SERIES.items():
    a.stations(key)
    for sid, row in a._rows[key].items():
        name = row['SiteName']
        if name not in seen:
            try:
                seen[name] = src.ht.get_measurement_list(name)
            except Exception as e:  # noqa: BLE001
                failed.append(name); seen[name] = None
            time.sleep(0.1)
        ml = seen[name]
        if ml is None or ml.empty:
            continue
        sel = ml[ml['MeasurementName'] == a._name_of(key, sid)]  # toolkit 0.13.0: the site's recorded name
        if sel.empty:
            continue
        to_utc = pd.Timestamp(sel['To'].max()) - pd.Timedelta(hours=12)
        now = pd.Timestamp.now(tz='UTC').tz_localize(None)
        lag = (now - to_utc).total_seconds() / 60
        if lag < 30 * 24 * 60:
            lags[key].append(lag)
now = pd.Timestamp.now(tz='UTC').tz_localize(None)
print(f'measured at {now:%Y-%m-%d %H:%M} UTC ({(now + pd.Timedelta(hours=12)):%H:%M} NZST); failed lists: {len(failed)}')
for key, v in lags.items():
    v = np.array(v)
    print(f'{key}: {v.size} active stations; newest stamp behind now (min): median {np.median(v):.0f}, p75 {np.percentile(v,75):.0f}, '
          f'p90 {np.percentile(v,90):.0f}, max {v.max():.0f}; under 30 min {int((v < 30).sum())}, 30-60 min {int(((v >= 30) & (v < 60)).sum())}, over 60 {int((v >= 60).sum())}')
