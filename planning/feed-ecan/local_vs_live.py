"""A local build of ECan's datasets (ingest.py create --local DIR) against what envlib serves for the same hours, by site number.

    PYTHONPATH=.:raw uv run python .../local_vs_live.py DIR      (from envlib-ingest-ecan-env; public API, read-only)"""
import io, sys
import cfdb, numpy as np, pandas as pd, urllib3
import config
from envlib_ingest_base import runner
API = 'https://api.envlib.xyz'; http = urllib3.PoolManager(); AREA = 'POLYGON((165 -48,179.99 -48,179.99 -34,165 -34,165 -48))'; bad = 0
for name, cfg in config.DATASETS.items():
    with cfdb.open_dataset(f"{sys.argv[1]}/{cfg['member_key']}.cfdb") as ds:
        t = ds['time'].data; refs = [str(r) for r in ds['station_ref'][:].data]; v = np.asarray(ds[cfg['variable']][:].data)
    from envlib import Metadata
    did = Metadata(**cfg['metadata']).to_dict()['envlib_dataset_id']; start = str(t[0].astype('datetime64[s]')) + 'Z'
    r = http.request('GET', f'{API}/collections/{did}/area', fields={'coords': AREA, 'datetime': start + '/..', 'f': 'CSV', 'parameter-name': cfg['variable']})
    if r.status != 200: print(f'{name}: {len(refs)} sites, {int(np.isfinite(v).sum())} values locally; not live yet (HTTP {r.status})'); continue
    L = pd.DataFrame(v, index=refs, columns=pd.DatetimeIndex(t).astype('datetime64[ns]')).rename_axis('ref').stack().rename('local').rename_axis(['ref', 'time'])
    e = pd.read_csv(io.BytesIO(r.data), dtype={'station_ref': str}).dropna(subset=[cfg['variable']]); e['time'] = pd.to_datetime(e['time'], utc=True).dt.tz_localize(None).astype('datetime64[ns]')
    E = e.set_index(['station_ref', 'time'])[cfg['variable']].rename('live').rename_axis(['ref', 'time']); m = pd.concat([L.dropna(), E], axis=1); step = 10.0 ** -cfg['encoding']['precision']
    both = m.dropna(); d = (both.local - both.live).abs() > .5 * step + 1e-9 + 1e-6 * both.live.abs(); lo = m[m.live.isna()]; li = m[m.local.isna()]; f = lambda x: x.index.get_level_values('ref').value_counts().head(5).to_dict(); h = lambda x: x.index.get_level_values('time').strftime('%d %H').value_counts().head(3).to_dict()
    print(f'{name}: {len(both)} hours in both, {int(d.sum())} differ {f(both[d]) if d.any() else ""} {h(both[d]) if d.any() else ""}; local only {len(lo)} {h(lo)} {f(lo)}; live only {len(li)} {h(li)} {f(li)}')
