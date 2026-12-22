"""TDC's Hilltop requests through hilltop-py, with and without the NZ proxy, in TDC's production image."""
import time

import pandas as pd
from envlib_ingest_base import hilltop

import config

P = 'http://127.0.0.1:18888'


def run(label, **kw):
    t0 = time.time()
    try:
        src = hilltop.HilltopSource(config.BASE_URL, config.HTS, utc_offset=config.UTC_OFFSET, timeout=20, **kw)
        sites = src.ht.get_site_list(measurement='Flow')
        site = 'HY Motueka at Woodstock'  # a published flow station of tdc-streamflow
        ml = src.ht.get_measurement_list(site)
        now = pd.Timestamp.now(tz='Pacific/Auckland').tz_localize(None).floor('h')
        d = src.ht.get_data(site, 'Flow', from_date=str(now - pd.Timedelta('2D')), to_date=str(now))
        newest = d['Time'].max() if len(d) else None
        print(f'{label}: OK in {time.time() - t0:.1f} s: {len(sites)} flow sites; {site!r}: {len(ml)} measurements, '
              f'{len(d)} readings in 2 days, newest {newest}')
    except Exception as e:
        print(f'{label}: FAILED after {time.time() - t0:.1f} s: {type(e).__name__}: {str(e)[:120]}')


run('TDC through the proxy', proxies={'http': P, 'https': P})
run('TDC direct (control)')
