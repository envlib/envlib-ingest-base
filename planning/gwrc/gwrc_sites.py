import json, sys, collections
from envlib_ingest_base import hilltop
src = hilltop.HilltopSource('https://hilltop.gw.govt.nz/', 'data.hts')
out = {}
for meas in ('Flow', 'Stage', 'Rainfall', 'Flow [Flow]'):
    rows, nc, probs = src.site_rows(meas)
    out[meas] = {'rows': rows, 'no_coords': nc, 'problems': [{'message': p['message'], 'site_id': p['site_id'], 'names': [r['SiteName'] for r in p['rows']]} for p in probs]}
    print(meas, len(rows), 'with SiteID+coords;', len(nc), 'no coords;', len(probs), 'problems')
    for p in out[meas]['problems'][:8]: print('   ', p['message'][:150])
json.dump(out, open(sys.argv[1], 'w'), indent=1, default=str)
print(hilltop.SITE_PARAMETERS)
