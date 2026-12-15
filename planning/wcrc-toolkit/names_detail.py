"""Per active WCRC site and kind: every candidate name it serves, with Units, Interpolation, To, and whether
that name's SiteList lists it with coordinates (profile.json). Active = To within 30 days of the survey (server time)."""
import collections, datetime as dt, json, pathlib, sys
d = pathlib.Path(sys.argv[1]).expanduser(); off = float(sys.argv[2])
ml = json.loads((d / 'measurement-lists.json').read_text())
prof = json.loads((d / 'profile.json').read_text())
as_of = dt.datetime.fromisoformat(json.loads((d / 'survey.json').read_text())['as_of'])
act = (as_of + dt.timedelta(hours=off) - dt.timedelta(days=30)).isoformat(sep=' ')
listed = {m: {s['name'] for s in v['sites']} for m, v in prof['measurements'].items()}
kinds = {'flow': lambda n: n.lower().startswith('flow') and 'gauging' not in n.lower(),
         'stage': lambda n: n.lower().startswith(('stage', 'water level')) and 'gauging' not in n.lower(),
         'rain': lambda n: n.lower().startswith('rainfall')}
units = collections.Counter()
for k, f in kinds.items():
    print(f'== {k}')
    for site, rows in sorted(ml.items()):
        rs = [r for r in rows if f(r['MeasurementName'])]
        live = [r for r in rs if (r.get('To') or '') >= act]
        if not live:
            continue
        for r in rs:
            units[(k, r['MeasurementName'], r.get('Units'), r.get('Interpolation'))] += 1
        if k == 'rain' and len(live) == 1:
            continue
        desc = '; '.join(f"{r['MeasurementName']} [{r.get('Units')},{r.get('Interpolation')},{r.get('TSType')}] "
                         f"{(r.get('From') or '')[:10]}..{(r.get('To') or '')[:16]}"
                         f"{'' if site in listed.get(r['MeasurementName'], ()) else ' (not in profiled SiteList w/ coords)'}"
                         for r in rs)
        print(f'  {site}: {desc}')
print('== units per name (sites serving it, at active sites)')
for (k, n, u, i), c in sorted(units.items()):
    print(f'  {k:5s} {n!r:32s} {u!r:10s} {i!r:14s} {c}')
