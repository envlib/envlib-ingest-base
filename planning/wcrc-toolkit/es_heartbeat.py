"""ES rain: the silences between readings at usable active gauges (60-day cache), and what the toolkit's event sum
stores at 10 min with max_gap 3h (today's series value), 10min and 6min, against the hourly sum at 3h."""
import collections, json, sys
import numpy as np
from envlib_ingest_base import hilltop, hilltop_council, resample
config = hilltop_council.load_config(sys.argv[1])
a = json.load(open('assessment/assessment.json'))
server = hilltop.server_key(config.BASE_URL, config.HTS)
meas = config.SERIES['rain']['measurement']
bins = collections.Counter(); stored = collections.Counter(); mm = collections.Counter()
for sid, st in sorted(a['sites'].items()):
    m = st['measurements'].get(meas)
    if not st['usable'] or m is None or not m['active']:
        continue
    t, v, q = hilltop.read_record(config.CACHE_DIR, server, meas, sid)
    if t.size < 2:
        continue
    g = np.diff(t).astype('timedelta64[s]').astype(int)
    for lo, hi, lab in ((0, 300, '<=5min'), (301, 600, '5-10min'), (601, 3600, '10-60min'), (3601, 10800, '1-3h'), (10801, 10**9, '>3h')):
        bins[lab] += int(((g >= lo) & (g <= hi)).sum())
    th, vh = resample(t, v, statistic='sum', freq='1h', events=True, max_gap='3h')
    stored['1h@3h'] += th.size; mm['1h@3h'] += float(vh.sum())
    for mg in ('3h', '10min', '6min'):
        tt, vt = resample(t, v, statistic='sum', freq='10min', events=True, max_gap=mg)
        stored[f'10min@{mg}'] += tt.size; mm[f'10min@{mg}'] += float(vt.sum())
print('silences between readings:', dict(bins))
print('intervals stored:', dict(stored)); print('mm stored:', {k: round(x, 1) for k, x in mm.items()})
print('10-min intervals per stored hour at 3h:', round(stored['10min@3h'] / stored['1h@3h'], 3))
