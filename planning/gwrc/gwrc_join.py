import json, collections, sys
ml = json.load(open('gwrc-survey/measurement-lists.json'))
sl = json.load(open('gwrc-sitelists.json'))
ACT = '2026-11-08'
def active(site, name):
    for r in ml.get(site, []):
        if r['MeasurementName'] == name and r.get('DataType') == 'SimpleTimeSeries':
            return (r.get('To') or '') >= ACT, r.get('Units'), r.get('From')
    return None
for meas in ('Flow', 'Flow [Flow]', 'Stage', 'Rainfall'):
    rows = sl[meas]['rows']
    t = collections.Counter(); lic = collections.Counter()
    print('=====', meas)
    for sid, r in rows.items():
        a = active(r['SiteName'], meas)
        if not a or not a[0]: continue
        t[(r['DataLicense'], r['RecordingAuthority1'], a[1])] += 1
    for k, n in t.most_common(): print(f'  {n:4d} licence={k[0]!r} auth={k[1]!r} units={k[2]!r}')
    probs = [p for p in sl[meas]['problems'] if any((active(nm, meas) or (False,))[0] for nm in p['names'])]
    print('  active sites with a SiteID problem:', [(p['site_id'], p['names']) for p in probs])
    nc = [s for s in sl[meas]['no_coords'] if (active(s, meas) or (False,))[0]]
    print('  active sites without coords:', nc)
