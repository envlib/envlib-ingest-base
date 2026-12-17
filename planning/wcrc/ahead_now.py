"""Read-only: the newest stage readings at sites that showed hour-ahead stamps in the 03 UTC hour, with now."""
import datetime as dt
import pandas as pd
import config
from envlib_ingest_base import hilltop_council
a = hilltop_council.make_adapter(config)
a.stations('stage')
print('now UTC', dt.datetime.now(dt.timezone.utc).strftime('%H:%M:%S'), '= NZST', (dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=12)).strftime('%H:%M'), '= NZDT', (dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=13)).strftime('%H:%M'))
for sid in ['703', '1502', '853']:
    name = a._rows['stage'][sid]['SiteName']; meas = a._name_of('stage', sid)
    d = a.source.ht.get_data(name, meas, from_date='2026-12-16 14:00', to_date='2026-12-16 18:00')
    print(sid, name, meas, '(server stamps NZST):', '  '.join(f'{t:%H:%M:%S}={float(v) / 1000:.3f}' for t, v in zip(d['Time'], d['Value'])))
