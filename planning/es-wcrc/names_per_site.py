"""Per active site: which candidate flow/stage/rain measurement names it serves (active = To within 30 days, server time)."""
import collections, datetime as dt, json, pathlib, sys
d = pathlib.Path(sys.argv[1]).expanduser()
off = float(sys.argv[2])
ml = json.loads((d / 'measurement-lists.json').read_text())
as_of = dt.datetime.fromisoformat(json.loads((d / 'survey.json').read_text())['as_of'])
act = (as_of + dt.timedelta(hours=off) - dt.timedelta(days=30)).isoformat(sep=' ')
kinds = {'flow': lambda n: n.lower().startswith('flow') and 'gauging' not in n.lower(),
         'stage': lambda n: n.lower().startswith(('stage', 'water level')) and 'gauging' not in n.lower(),
         'rain': lambda n: n.lower().startswith('rainfall')}
for k, f in kinds.items():
    combos = collections.Counter()
    for site, rows in ml.items():
        names = sorted({r['MeasurementName'] for r in rows if f(r['MeasurementName']) and (r.get('To') or '') >= act})
        if names:
            combos[tuple(names)] += 1
    print(f'== {k}: {sum(combos.values())} active sites')
    for c, n in combos.most_common():
        print(f'  {n:3d}  {" + ".join(c)}')
