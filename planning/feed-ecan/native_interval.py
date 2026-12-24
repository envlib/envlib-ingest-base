"""How often ECan's flow and stage stations log, from the last 2 days of the web service the live ingest reads (envlib-ingest-ecan-env
raw/source.py). Decides the interval of a subhourly ECan dataset, which tethys's `last_value` products need. Read-only: one request per
station and series, three at a time.

    python native_interval.py OUT.json      (from envlib-ingest-ecan-env/raw, in that repo's environment)
"""
import collections, concurrent.futures as cf, json, os, sys
sys.path[:0] = [os.getcwd(), os.path.dirname(os.getcwd())]
import numpy as np
import config, source

out = {}
for name in ('streamflow', 'gage_height'):
    cfg = config.DATASETS[name]; stns = source.discover_stations(cfg)

    def one(ref):
        try: df = source.fetch_site(cfg, ref, '2_Days')
        except Exception as e: return ref, {'error': f'{type(e).__name__}: {str(e)[:80]}'}
        if df is None or len(df) < 3: return ref, {'n': 0 if df is None else len(df)}
        t = np.sort(df['time'].to_numpy().astype('datetime64[s]')); d = np.diff(t).astype(int) / 60
        hour = t.astype('datetime64[m]').astype(int) % 60
        return ref, {'n': len(t), 'median_min': float(np.median(d)), 'p95_min': float(np.percentile(d, 95)), 'on_hour': int((hour == 0).sum()), 'last': str(t[-1])}

    with cf.ThreadPoolExecutor(3) as ex: res = dict(ex.map(one, stns))
    out[name] = {r: dict(v, name=stns[r]['name']) for r, v in res.items()}
    c = collections.Counter(v.get('median_min', 'none') for v in res.values())
    print(name, len(stns), 'stations; median interval (min): stations', sorted(c.items(), key=str), '| errors', sum('error' in v for v in res.values()))
    for lim in (5, 10, 15, 30): print(f'   95 % of gaps within {lim} min:', sum(v.get('p95_min', 1e9) <= lim * 1.05 for v in res.values()))
json.dump(out, open(sys.argv[1], 'w'), indent=1)
