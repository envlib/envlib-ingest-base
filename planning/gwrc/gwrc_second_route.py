"""Second route for the plan's site table: hilltop-py's raw web_service SiteList (not HilltopSource.site_rows),
activity from the survey's stored MeasurementLists, the same name filter written independently."""
import json, re, collections
from hilltoppy import web_service as ws
ml = json.load(open('gwrc-survey/measurement-lists.json'))
GW = ('GW-Eastern', 'GW-Western', 'GW-Western/Niwa', 'GW-Western/WWL')
skip = lambda n: bool(re.match(r'[A-Z]{1,2}\d\d/\d', n)) or n.startswith('Lake ') or 'Lagoon' in n or 'Water Supply' in n or 'Backup' in n or 'Barrage' in n
for meas in ('Flow', 'Stage', 'Rainfall'):
    df = ws.site_list('https://hilltop.gw.govt.nz/', 'data.hts', location='LatLong', measurement=meas,
                      site_parameters=['SiteID', 'DataLicense', 'RecordingAuthority1'])
    c = collections.Counter()
    for r in df.to_dict('records'):
        n = r['SiteName']
        last = max((x.get('To') or '' for x in ml.get(n, []) if x['MeasurementName'] == meas), default='')
        if last < '2026-11-08' or skip(n): continue
        gw = r.get('RecordingAuthority1') in GW
        lic = isinstance(r.get('DataLicense'), str) and r['DataLicense'].strip() != ''
        c['GW lic' if gw and lic else 'GW unlic' if gw else 'other'] += 1
    print(meas, dict(c))
