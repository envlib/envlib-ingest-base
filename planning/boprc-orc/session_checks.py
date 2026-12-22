"""This session's checks on the saved probe series (2026-12-21), offline: no request is made.

    python session_checks.py PROBE_DIR      (PROBE_DIR = the probe's data folder, holding orc/, boprc/ and the listings)

1. 'EMPTY': every marker lies inside a gap the stamps show (next minus previous numeric reading > 1.5 x the median).
2. The availability listing's end against the last served stamp, per saved offering.
3. Rain logging: per gauge, the grid its stamps sit on, the tip sizes, and (BOPRC) the zero one minute before a tip and
   the heartbeat spacing of the on-10-min zeros.
4. Active offerings per site and label (listing end within 30 days of 2026-12-20 20:00 UTC), and the bad points.
"""

import collections
import glob
import json
import pathlib
import statistics
import sys
import urllib.parse
from datetime import datetime, timedelta, timezone


def P(s):
    return datetime.fromisoformat(s.replace('Z', '+00:00'))


def series(path):
    return json.loads(pathlib.Path(path).read_text())


def offering(path):
    return urllib.parse.unquote(pathlib.Path(path).name)[:-5]


def empty_markers(d):
    print('== 1. EMPTY markers')
    for n in ('orc', 'boprc'):
        tot = vis = edge = 0
        bad = []
        for f in sorted(glob.glob(f'{d}/{n}/*.json')):
            s = series(f)
            num = [(P(t), v) for t, v in s if v != 'EMPTY']
            if len(num) < 3:
                continue
            med = statistics.median((b[0] - a[0]).total_seconds() for a, b in zip(num, num[1:]))
            for i, (t, v) in enumerate(s):
                if v != 'EMPTY':
                    continue
                tot += 1
                prev = [P(a) for a, b in s[:i] if b != 'EMPTY']
                nxt = [P(a) for a, b in s[i + 1:] if b != 'EMPTY']
                if not prev or not nxt:
                    edge += 1
                    continue
                g = (nxt[0] - prev[-1]).total_seconds()
                if g > 1.5 * med:
                    vis += 1
                else:
                    bad.append((offering(f), t, g / 60, med / 60))
        print(f'{n}: EMPTY {tot}, inside a visible gap {vis}, at a series edge {edge}, not visible {bad[:5]}')


def listing_lag(d):
    print('== 2. availability end minus last served stamp (minutes)')
    for n in ('orc', 'boprc'):
        av = {x['offering']: x for x in json.loads(pathlib.Path(f'{d}/{n}-availability.json').read_text())}
        diffs = []
        for f in glob.glob(f'{d}/{n}/*.json'):
            s, off = series(f), offering(f)
            if s and off in av:
                diffs.append(((P(av[off]['to']) - P(s[-1][0])).total_seconds() / 60, off))
        diffs.sort()
        print(f'{n}: {len(diffs)} offerings; min {diffs[0]}, median {diffs[len(diffs) // 2][0]}, max {diffs[-1]}')


def grid_of(s):
    g_best = None
    for g in (1, 5, 10, 15, 20, 30, 60):
        if all((t.minute * 60 + t.second) % (g * 60) == 0 for t, _v in s):
            g_best = g
    return g_best


def rain(d):
    print('== 3. rain logging')
    for f in sorted(glob.glob(f'{d}/orc/Rainfall.Master%40*.json')):
        s = [(P(t), v) for t, v in series(f) if v != 'EMPTY']
        pos = [v for _t, v in s if v > 0]
        hz = sum(1 for t, v in s if t.minute == 0 and t.second == 0 and v == 0)
        print(f'orc {offering(f):24s} n={len(s):6d} grid={grid_of(s)} zeros-on-hour={hz:4d} '
              f'positive={len(pos):5d} values={collections.Counter(pos).most_common(3)}')
    tot = pre = 0
    hb = collections.Counter()
    grids = collections.Counter()
    for f in sorted(glob.glob(f'{d}/boprc/Precip%20Total.Primary%40*.json')):
        s = [(P(t), v) for t, v in series(f) if v != 'EMPTY']
        if not s:
            continue
        grids[grid_of(s)] += 1
        byt = dict(s)
        for t, v in s:
            if v > 0:
                tot += 1
                pre += byt.get(t - timedelta(minutes=1)) == 0
        z = [t for t, v in s if v == 0 and t.minute % 10 == 0]
        gaps = collections.Counter(int((b - a).total_seconds() // 60) for a, b in zip(z, z[1:]))
        hb[gaps.most_common(1)[0][0]] += 1
    print(f'boprc: gauges by stamp grid (minutes) {dict(grids)}; positive readings {tot}, with a zero 1 min before '
          f'{pre}; gauges by heartbeat spacing (min) {dict(hb)}')


def active(d):
    print('== 4. active labels per site (listing end within 30 days), bad points')
    probe = datetime(2026, 12, 20, 20, 0, tzinfo=timezone.utc)
    for n, params in (('orc', ('Discharge', 'Rainfall', 'Stage')), ('boprc', ('Discharge', 'Stage', 'Precip Total'))):
        av = json.loads(pathlib.Path(f'{d}/{n}-availability.json').read_text())
        foi = json.loads(pathlib.Path(f'{d}/{n}-foi.json').read_text())
        act = collections.defaultdict(lambda: collections.defaultdict(list))
        for x in av:
            if x['parameter'] in params and P(x['to']) > probe - timedelta(days=30):
                act[x['parameter']][x['location']].append(x['label'])
        for p, sites in act.items():
            combos = collections.Counter(tuple(sorted(v)) for v in sites.values())
            print(f'{n} {p}: {len(sites)} sites; label sets {combos.most_common()}')
        zero = [x['identifier'] for x in foi if x['geometry']['coordinates'] == [0.0, 0.0]]
        names = collections.Counter(x['name'] for x in foi)
        suffix = sum(x['name'].endswith(f' ({x["identifier"]})') for x in foi)
        print(f'{n}: {len(foi)} features, {len(zero)} at [0, 0] {zero}, repeated full names '
              f'{sum(v > 1 for v in names.values())}, names ending " (<identifier>)" {suffix}')


if __name__ == '__main__':
    d = sys.argv[1]
    empty_markers(d)
    listing_lag(d)
    rain(d)
    active(d)
