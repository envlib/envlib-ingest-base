"""Does each tethys station still hold the same place's data once the feed writes it? The check on the matching that does not use the matching.

    uv run python .../seam.py snapshot OUT.pkl                 (in tethys-extraction-envlib, before the cutover: what the old extraction stored)
    uv run python .../seam.py compare OUT.pkl --before [--plant]   (before: what the feed would write now)
    uv run python .../seam.py compare OUT.pkl [--plant]            (after the first run)

`compare` reads tethys again, through tethysts, and sets each station's values against its own old ones, hour by hour, under the same tethys id. The old extraction asked
ECan by site number and knew nothing of envlib, so a station given another site's data stands out. Fails when, at a station written before:
  - its site number (`ref`) or coordinates changed, for any product;
  - fewer than AGREE of its shared hours agree (hourly flow and stage: within 2 % or 2 stored steps), other than at KNOWN;
  - it was active in the snapshot, envlib has newer data for its number, and it has not advanced.
Rain and last_value are held to the first and third only: dry gauges look alike, and last_value changes its meaning. --plant swaps two stations first."""
import argparse, io, os, pickle, sys, time, warnings
import pandas as pd, requests
from tethysts import Tethys
warnings.filterwarnings('ignore')
sys.path.insert(0, os.getcwd())
import feed
AGREE, KNOWN = .5, {'68806'}  # 68806: ECan serves two flow series there since 2026-11-04 (OPEN_WORK)
API = 'https://api.envlib.xyz'
ROW = feed.load_config('transfers.yml')['transfers']['ecan']


_real, _answers = requests.get, {}


def get(url, params=None, **kw):
    """requests.get for the public API: each answer read once, and a 429 waited out (the API limits each client)."""
    key = (url, str(params))
    while key not in _answers:
        r = _real(url, params=params, **kw)
        if r.status_code == 429: time.sleep(min(int(r.headers.get('Retry-After', 30)) + 1, 120)); continue
        if not url.startswith(API): return r
        _answers[key] = r
    return _answers[key]


requests.get = get  # feed.py asks through it too


def read(public_url, since):
    t = Tethys([{'bucket': ROW['bucket'], 'public_url': public_url, 'version': 4}]); out = {}
    for p in feed.products(ROW):
        ds = p['tethys']; meta = t._datasets[ds]; stns = t.get_stations(ds); live = [s['station_id'] for s in stns if s['time_range']['to_date'] >= since]
        r = t.get_results(ds, station_ids=live, from_date=since, squeeze_dims=True); par = meta['parameter']
        v = r[[par, 'station_id']].to_dataframe().reset_index()[['station_id', 'time', par]].rename(columns={par: 'v'}).dropna()
        out[ds] = {'name': f"{par} {'last_value' if p.get('step') else '1H'}", 'step': meta['precision'], 'collection': p['collection'], 'values': v, 'strict': par != 'precipitation' and not p.get('step'),
                   'stations': {s['station_id']: (s.get('ref'), tuple(s['geometry']['coordinates']), s['time_range']['to_date'], s.get('name')) for s in stns}}
    return out


def would_write(public_url, old):
    """What the feed would write now, in read()'s form: envlib's rows through the feed's own matching, over tethys's present stations. Before the cutover."""
    cfg = feed.load_config('transfers.yml'); base = read(public_url, old['since']); since = pd.Timestamp(old['since'])
    for p in feed.products(ROW):
        n = base[p['tethys']]; par = n['name'].split(' ')[0]
        if requests.get(f"{API}/collections/{p['collection']}", timeout=30).status_code == 404: print(f"  ({p['collection']} is not in envlib yet: left as it is)"); continue
        rows = feed.read_product(API, cfg['area'], p, par, since)
        held = {sid: {'station_id': sid, 'ref': e[0], 'geometry': {'coordinates': list(e[1])}, 'time_range': {'to_date': e[2]}, 'name': e[3]} for sid, e in n['stations'].items()}
        rows, left_out = feed.match_tethys_stations(rows, held); print(f"  {n['name']}: left out {left_out}")
        n['values'] = rows.dropna(subset=['value'])[['station_id', 'time', 'value']].rename(columns={'value': 'v'})
        for s in feed.station_frame(rows, held).itertuples(): n['stations'][s.station_id] = (s.ref, (s.lon, s.lat), '', s.name)
    return base


def envlib_newest(coll, par, since):
    """{site number: its newest envlib stamp}, straight from the API."""
    cfg = feed.load_config('transfers.yml')
    r = requests.get(f'{API}/collections/{coll}/area', params={'coords': cfg['area'], 'datetime': since + 'T00:00:00Z/..', 'f': 'CSV', 'parameter-name': par}, timeout=90)
    if r.status_code == 404:
        print(f'  ({coll} is not in envlib yet: whether its stations advance is not checked)'); return {}
    r.raise_for_status()
    d = pd.read_csv(io.StringIO(r.text), dtype={'station_ref': str}).dropna(subset=[par])
    return pd.to_datetime(d['time'], utc=True).dt.tz_localize(None).groupby(d['station_ref']).max().to_dict()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('command', choices=('snapshot', 'compare')); ap.add_argument('file'); ap.add_argument('--public-url', default=ROW['public_url']); ap.add_argument('--plant', action='store_true'); ap.add_argument('--before', action='store_true')
    a =ap.parse_args(); bad = []
    if a.command == 'snapshot':
        since = str((pd.Timestamp.utcnow() - pd.Timedelta(days=9)).date()); s = read(a.public_url, since); pickle.dump({'since': since, 'products': s}, open(a.file, 'wb'))
        return print({v['name']: (len(v['stations']), len(v['values'])) for v in s.values()}, 'since', since)
    old = pickle.load(open(a.file, 'rb')); since = old['since']; new = would_write(a.public_url, old) if a.before else read(a.public_url, since)
    for ds, o in old['products'].items():
        n = new[ds]; name = o['name']; was = o['values'].groupby('station_id')['time'].max()
        if a.plant:  # two active stations' data exchanged, their entries kept
            x, y = sorted(was.index)[3:5]; n['values']['station_id'] = n['values']['station_id'].replace({x: y, y: x})
        moved = [s for s, e in o['stations'].items() if s in n['stations'] and e[:2] != n['stations'][s][:2]]; gone = set(o['stations']) - set(n['stations'])
        m = o['values'].merge(n['values'], on=['station_id', 'time'], suffixes=('_o', '_n')); d = (m.v_o - m.v_n).abs(); m['ok'] = d <= (2 * o['step']) + .02 * m.v_o.abs(); share = m.groupby('station_id')['ok'].mean()
        ref = {s: e[0] for s, e in o['stations'].items()}; low = {ref[s]: round(float(v), 2) for s, v in share.items() if v < AGREE}
        now = n['values'].groupby('station_id')['time'].max(); par = name.split(' ')[0]; e = envlib_newest(o['collection'], par, since)
        stuck = [ref[s] for s, t in was.items() if e.get(ref[s], t) > t + pd.Timedelta(hours=3) and now.get(s, t) <= t]
        print(f'{name}: {len(m)} hours at {m.station_id.nunique()} stations; within 2 %: {m.ok.mean():.4f}; stations under {AGREE:.0%}: {low}; number or place changed {len(moved)}, gone {len(gone)}, not advancing {stuck}; new stations {len(set(n["stations"]) - set(o["stations"]))}')
        bad += [f'{name}: {len(moved)} stations changed number or place'] * bool(moved) + [f'{name}: {len(gone)} stations gone'] * bool(gone) + [f'{name}: not advancing: {stuck}'] * bool(stuck)
        if o['strict'] and set(low) - KNOWN: bad.append(f'{name}: another place\'s data? {sorted(set(low) - KNOWN)}')
    print('FAIL' if bad else 'PASS', *bad, sep='\n  '); sys.exit(bool(bad))


if __name__ == '__main__':
    main()
