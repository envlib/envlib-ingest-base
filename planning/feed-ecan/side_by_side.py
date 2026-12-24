"""ECan's old engine (image 0.12, toolkit 0.9.0) and the runner with ECan's adapter (toolkit 0.17.0), over the same readings and the same hourly runs.

    python side_by_side.py old <old-engine folder> OUT.pkl [flow|stage|rain ...]     (an environment with toolkit 0.9.0)
    python side_by_side.py new <envlib-ingest-ecan-env> OUT.pkl [flow|stage|rain ...]    (toolkit 0.17.0)
    python side_by_side.py compare OLD.pkl NEW.pkl [--plant]

ECan's service is replaced by the raw cache (~/data/ecan-cache): a request at the simulated time gets the readings of its period up to that time. Each engine runs
RUNS times, an hour apart, the 12 UTC run being the weekly one, and each run's values are merged as the dataset would (new values win). Both start from nothing, so the switch of
a dataset that already exists is not tested here. --plant shifts one site by an hour first, and every 15-min value by one step: `compare` must then fail."""
import collections, os, pickle, sys
import numpy as np, pandas as pd
sys.dont_write_bytecode = True
RUNS, FIRST = int(os.environ.get('RUNS', 30)), np.datetime64(os.environ.get('FIRST', '2026-12-22T19:39'), 's')
H = np.timedelta64(1, 'h'); PERIOD_H = {'2_Days': 48, '1_Week': 168, '2_Weeks': 336, '1_Month': 720}
CACHE = os.path.expanduser('~/data/ecan-cache/data.ecan.govt.nz'); KEYS = {'flow': 'streamflow', 'stage': 'gage_height', 'rain': 'precipitation'}
clock = {'now': FIRST}; answers = {}
MAY_LOSE = .002  # of the rain hours: 7 of 13,930 (.0005) were stored by the old engine only in December 2026, at gauges that leave hours out


def load(key):
    for ref in sorted(os.listdir(f'{CACHE}/{key}')):
        p = f'{CACHE}/{key}/{ref}/readings.npz'
        if os.path.exists(p):
            z = np.load(p); answers[key, ref] = (z['t'].astype('datetime64[us]'), z['v'])


def service(url):
    """The per-site answer as the service writes it (NZST text), for the period in the URL, up to the simulated time."""
    q = dict(x.split('=', 1) for x in url.split('?')[1].split('&')); key = 'rain' if '/78/' in url else {'River%20Flow': 'flow', 'River%20Stage': 'stage'}[q['StageFlow']]
    t, v = answers[key, q['SiteNo']]; now = clock['now'].astype('datetime64[us]'); k = (t <= now) & (t > now - PERIOD_H[q['Period']] * H)
    return pd.DataFrame({'DateTime': pd.DatetimeIndex(t[k] + 12 * H).strftime('%d/%m/%Y %I:%M:%S %p'), 'RainfallTotal' if key == 'rain' else 'Value': v[k]})


def merge(store, name, series):
    for ref, s in series.items():
        store.setdefault((name, ref), {}).update(zip(np.asarray(s[0]).astype('datetime64[s]').tolist(), np.asarray(s[1]).tolist()))


def main_old(folder, out, keys):
    sys.path.insert(0, folder); import config, source
    source._get_csv = service; start = source._window_start; source._window_start = lambda period: start(period, now=clock['now']); store = {}
    for key in keys:
        load(key); cfg = config.DATASETS[KEYS[key]]; refs = [r for k, r in answers if k == key]
        for i in range(RUNS):
            clock['now'] = FIRST + i * H; deep = int(str(clock['now'])[11:13]) == config.DEEP_UPDATE_UTC_HOUR
            merge(store, KEYS[key], source.fetch_and_resample(cfg, config.DEEP_UPDATE_PERIOD if deep else config.UPDATE_PERIOD, refs))
    pickle.dump(store, open(out, 'wb')); print('old', {k: sum(n == KEYS[k] for n, _ in store) for k in keys})


def main_new(repo, out, keys):
    sys.path[:0] = [repo + '/raw', repo]; import config, source
    from envlib_ingest_base import runner
    config.DATASETS = {n: c for n, c in config.DATASETS.items() if c['series'] in keys}; store = {}
    class Local:
        def exists(self, cfg): return True
        def update(self, cfg, stations, series, **kw): merge(store, next(n for n, c in config.DATASETS.items() if c is cfg), series); return {}
    for key in keys: load(key)
    class Adapter(source.EcanAdapter):
        def stations(self, key): return {r: {'lon': 0., 'lat': 0., 'name': r} for k, r in answers if k == key}
    alarms = []; runner._alarm = lambda *a: alarms.append(a)
    for i in range(RUNS):
        clock['now'] = FIRST + i * H; now = clock['now'].astype('datetime64[us]')
        assert runner.update(config, Adapter(config, get=service, now=lambda: now), Local(), now=now) == []
    pickle.dump(store, open(out, 'wb')); print('new', collections.Counter(n for n, _ in store), 'alarms', collections.Counter(a[:2] for a in alarms).most_common(5))


def compare(a, b, plant):
    """Every hour from the weekly run's window (or the last 40 h without one) to the newest. Fails on: a value that differs; a flow or stage hour that one engine lacks, but
    for the old engine's unfinished newest hour; a rain hour of the runner's that is not the gauge's own raw total; or more than MAY_LOSE of the rain hours stored by the
    old engine only. Rain hours the runner alone stores are named, and pass when they are right."""
    old, new = (pickle.load(open(p, 'rb')) for p in (a, b)); sec = lambda t: t.astype('datetime64[h]').astype('datetime64[s]').tolist(); last = FIRST + (RUNS - 1) * H; newest = sec(last); hour = H.astype('timedelta64[s]').tolist(); bad = []
    weekly = [FIRST + i * H for i in range(RUNS) if str(FIRST + i * H)[11:13] == '12']; lo = sec(weekly[0] - 166 * H if weekly else last - 40 * H)
    for name in KEYS.values():
        step = {'streamflow': 1e-4, 'gage_height': 1e-3, 'precipitation': .1}[name]; refs = sorted({r for n, r in old if n == name} | {r for n, r in new if n == name}); kinds = collections.Counter(); where = collections.defaultdict(collections.Counter); n = wrong = 0
        if not refs: continue
        rain = name == 'precipitation'
        if rain: load('rain')
        for j, ref in enumerate(refs):
            o, w = ({t: x for t, x in s.get((name, ref), {}).items() if t >= lo} for s in (old, new)); n += len(o.keys() & w.keys())
            if plant and j == len(refs) // 2: w = {t + hour: x for t, x in w.items()}
            if rain:
                t, v = answers['rain', ref]; raw = dict(zip(t.astype('datetime64[s]').tolist(), v.tolist())); wrong += sum(abs(raw.get(t + hour, -9) - x) > .05 for t, x in w.items())
            for t in o.keys() | w.keys():
                if t in o and t in w:
                    if abs(o[t] - w[t]) <= .5 * step + 1e-9: continue
                    kind = 'values differ'
                else: kind = 'new only' if t in w else 'old only, unfinished newest hour' if t == newest else 'old only'
                kinds[kind] += 1; where[kind][ref] += 1
        print(f'{name}: {len(refs)} sites, {n} hours in both; {dict(kinds)}'); [print('    ', k, where[k].most_common(6)) for k in kinds if 'unfinished' not in k]
        one = kinds['old only'] + kinds['new only']
        if kinds['values differ']: bad.append(f'{name}: {kinds["values differ"]} values differ')
        if rain: print(f'     the runner\'s hours that are not their gauge\'s own total: {wrong}'); bad += [f'{name}: {wrong} wrong totals'] * bool(wrong) + [f'{name}: {kinds["old only"]} hours lost'] * (kinds['old only'] > MAY_LOSE * n)
        elif one: bad.append(f'{name}: {one} hours in one engine only')
        q15 = f'{name}_15min'  # the hourly mean is the mean of its four 15-min means
        if any(m == q15 for m, _ in new):
            miss = tot = 0; quarter = np.timedelta64(15, 'm').astype('timedelta64[s]').tolist()
            for ref in refs:
                x = new.get((q15, ref), {})
                for t, val in new.get((name, ref), {}).items():
                    p = [x.get(t + (k + bool(plant)) * quarter) for k in range(4)]
                    if None not in p: tot += 1; miss += abs(np.mean(p) - val) > 1.01 * step
            print(f'     15-min: {tot} hours, not the mean of their four: {miss}'); bad += [f'{name}: {miss} hours unlike their 15-min values'] * bool(miss)
    print('FAIL' if bad else 'PASS', *bad, sep='\n  '); sys.exit(bool(bad))


if __name__ == '__main__':
    if sys.argv[1] == 'compare': compare(sys.argv[2], sys.argv[3], '--plant' in sys.argv)
    else: {'old': main_old, 'new': main_new}[sys.argv[1]](sys.argv[2], sys.argv[3], sys.argv[4:] or list(KEYS))
