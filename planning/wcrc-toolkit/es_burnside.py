"""What the toolkit's hourly event sum stores for ES 8274 (Mataura River at Burnside, daily readings) from the raw
cache, around its daily readings; and whether 8274 is in the hourly rain dataset's stations (assessment usable)."""
import json, sys
import numpy as np
from envlib_ingest_base import hilltop, hilltop_council, resample
config = hilltop_council.load_config(sys.argv[1])
server = hilltop.server_key(config.BASE_URL, config.HTS)
s = config.SERIES['rain']
t, v, q = hilltop.read_record(config.CACHE_DIR, server, s['measurement'], '8274')
print('readings', t.size, 'first', t[:3], 'spacings (min) of the first 10:', np.diff(t[:11]).astype('timedelta64[m]'))
th, vh = resample(t, v, statistic='sum', freq='1h', events=True, max_gap=s['max_gap'])
print('hourly stored:', th.size, 'nonzero:', int((vh > 0).sum()))
for x, y in zip(th, vh):
    if y > 0:
        print('  ', x, y)
a = json.load(open('assessment/assessment.json'))
print('assessment usable:', a['sites']['8274']['usable'], a['sites']['8274']['name'])
