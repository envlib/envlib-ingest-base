"""Plan step 4.1 (review sos-adapter-plan-1, finding K): does ORC's server answer a GetObservation whose end is
2 h after now the same as one ending at now? Read-only; four requests plus the listing.

    uv run python planning/boprc-orc/request_ahead_check.py
"""
import datetime

import pandas as pd
from thinsos import SOSish

URL = 'http://orc52north.orc.govt.nz/service'
now = pd.Timestamp(datetime.datetime.now(datetime.timezone.utc)).tz_localize(None).floor('s')
sos = SOSish(URL, timeout=60, retries=1)
for off in ('Discharge.Master@EM131', 'Rainfall.Master@GT187'):
    a = sos.get_observation(off, now - pd.Timedelta(hours=6), now, dedupe=False)
    b = sos.get_observation(off, now - pd.Timedelta(hours=6), now + pd.Timedelta(hours=2), dedupe=False)
    same = len(a) == len(b) and (a['time'].values == b['time'].values).all() and \
        (a['result'].astype(str).values == b['result'].astype(str).values).all()
    print(f'{off}: now {now} UTC; ending at now {len(a)} readings (last {a["time"].max()}); ending at now + 2 h '
          f'{len(b)} readings (last {b["time"].max()}); identical: {bool(same)}')
