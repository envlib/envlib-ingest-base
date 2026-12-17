"""Verify Fable finding 1: every gap of 60 min or more at the five ahead sites, 2026-03-25..now (read-only)."""
import time
import pandas as pd
import config
from envlib_ingest_base import hilltop_council
ht = hilltop_council.make_adapter(config).source.ht
for site, meas in [('Arnold Rv @ Moana', 'Stage (radar)'), ('Styx Rv @ Bridge 1', 'Stage (radar)'), ('Saltwater Ck @ SH6', 'Stage (radar)'),
                   ('Little Wanganui Rv @ SH67', 'Stage (radar)'), ('Grey Rv @ Cobden Cut', 'Stage (radar)'), ('Arnold Rv @ Moana', 'Flow (radar)')]:
    d = ht.get_data(site, meas, from_date='2026-03-25 00:00', to_date='2026-12-18 00:00')
    t = pd.to_datetime(d['Time']).sort_values().reset_index(drop=True)
    g = t.diff().dt.total_seconds() / 60
    big = [(f'{t[i]:%m-%d %H:%M}', int(g[i])) for i in g.index[g >= 60]]
    print(f'{site} {meas}: {t.size} readings {t.iloc[0]:%m-%d} .. {t.iloc[-1]:%m-%d %H:%M}; gaps >= 60 min (end stamp, min): {big}')
    time.sleep(1)
