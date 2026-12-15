"""SiteInfo of a council's active flow, stage and rain sites that carry no RecordingAuthority1, for the clues to whose
they are (LawaSiteID, SecondSynonym, Comment).

    uv run --project ~/git/envlib-repos/ingest/envlib-ingest-base python siteinfo.py BASE_URL SURVEY_DIR

Reads SURVEY_DIR/profile.json (this folder's council_profile.py), writes SURVEY_DIR/unattributed-siteinfo.json. The
comments can name private landowners and consent holders, so the output stays in ~/data and is never copied into a repo.
TDC/TRC's `planning/tdc-trc/siteinfo.py`, reading the measurements and the active cutoff from the profile (that copy
named three measurements and a fixed date).
"""

import json, sys, urllib.parse, requests, xml.etree.ElementTree as ET
base, survey = sys.argv[1], sys.argv[2]
p = json.load(open(f'{survey}/profile.json'))
names = {}
for m, prof in p['measurements'].items():
    for s in prof['sites']:
        if s['last'] and p['active_from'] <= s['last'] <= p['future_from'] and not s['authority']:
            names.setdefault(s['name'], []).append(m)
out = {}
for n, ms in sorted(names.items()):
    # Hilltop does not read '+' as a space, so the site name is %20-quoted by hand
    r = requests.get(f"{base}data.hts?Service=Hilltop&Request=SiteInfo&Site={urllib.parse.quote(n)}", timeout=60)
    root = ET.fromstring(r.content)
    site = root.find('Site')
    f = {} if site is None else {c.tag: (c.text or '').strip() for c in site}
    if not f:
        f = {'_status': str(r.status_code), '_body': r.text[:200]}
    out[n] = f
    keep = {k: f.get(k) for k in ('LawaSiteID', 'SecondSynonym', 'GISTag', 'RecordingAuthority2', 'Comment', 'Owner', '_status', '_body') if f.get(k)}
    print(f"{n} [{','.join(ms)}]: {keep}")
json.dump(out, open(f'{survey}/unattributed-siteinfo.json', 'w'), indent=1)
