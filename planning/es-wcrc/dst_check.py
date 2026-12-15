"""Raw readings 00:00-05:00 server time on both 2026 daylight-saving days, at every active site of the named measurements.
A fixed-NZST server is continuous across both; a daylight-time server skips 02:00-03:00 in September and repeats in April."""
import json, pathlib, sys, datetime as dt, urllib.parse, urllib.request, xml.etree.ElementTree as ET
d = pathlib.Path(sys.argv[1]).expanduser(); base = sys.argv[2]; meas = sys.argv[3:]
ml = json.loads((d/'measurement-lists.json').read_text())
for m in meas:
    sites = sorted({s for s, rows in ml.items() for r in rows if r['MeasurementName']==m and (r.get('To') or '') >= '2026-12-01' and (r.get('From') or '9') < '2026-03-01'})
    print(f'== {m}: {len(sites)} sites')
    for site in sites:
        out = []
        for frm, to in (('2026-09-27 00:00', '2026-09-27 05:00'), ('2026-04-05 00:00', '2026-04-05 05:00')):
            q = urllib.parse.urlencode({'Service': 'Hilltop', 'Request': 'GetData', 'Site': site, 'Measurement': m, 'From': frm, 'To': to}, quote_via=urllib.parse.quote)
            try:
                r = ET.fromstring(urllib.request.urlopen(f'{base}?{q}', timeout=90).read())
            except Exception as e:
                out.append(f'{frm[5:10]} error {type(e).__name__}'); continue
            ts = [dt.datetime.fromisoformat(e.findtext('T')) for e in r.iter('E')]
            if len(ts) < 2:
                out.append(f'{frm[5:10]} n={len(ts)}'); continue
            gaps = [(b - a).total_seconds() / 60 for a, b in zip(ts, ts[1:])]
            modal = max(set(gaps), key=gaps.count)
            big = [f'{ts[i]:%H:%M}+{g:.0f}' for i, g in enumerate(gaps) if g > 1.5 * modal]
            out.append(f'{frm[5:10]} n={len(ts)} step={modal:.0f} back={sum(g <= 0 for g in gaps)} gaps={big}')
        print(f'  {site}: ' + ' | '.join(out))
