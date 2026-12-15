"""ES's active stage sites: median `Water Level` in m (from the site assessment) against each site's SiteInfo
`Altitude` (m) and `Datum`. A level on an elevation datum sits a little below the site's altitude; a level on a local
gauge datum sits near 0 m. Read-only: one SiteInfo request per site. Run from envlib-ingest-es:
`uv run python <this> assessment/assessment.json`.
"""
import json
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

B = 'http://odp.es.govt.nz/data.hts'
a = json.load(open(sys.argv[1]))
rows = []
for sid, st in a['sites'].items():
    m = st['measurements'].get('Water Level')
    if not st['usable'] or m is None or not m['active'] or m['median'] is None:
        continue
    q = urllib.parse.urlencode({'Service': 'Hilltop', 'Request': 'SiteInfo', 'Site': st['name']}, quote_via=urllib.parse.quote)
    si = ET.fromstring(urllib.request.urlopen(f'{B}?{q}', timeout=90).read()).find('Site')
    f = {c.tag: (c.text or '').strip() for c in si} if si is not None else {}
    # Altitude is free text: '470', and at some sites '320 m'
    alt = float(f['Altitude'].removesuffix('m').strip()) if f.get('Altitude') else None
    rows.append((m['median'], alt, f.get('Datum', ''), sid, st['name']))
print('| median (m) | altitude (m) | median - altitude | datum | SiteID | site |\n|---|---|---|---|---|---|')
for med, alt, datum, sid, name in sorted(rows, reverse=True):
    d = '' if alt is None else f'{med - alt:.1f}'
    print(f'| {med:.3f} | {alt} | {d} | {datum} | {sid} | {name} |')
