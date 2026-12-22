import json, sys, numpy as np
from envlib_ingest_base import resample
s = json.load(open(sys.argv[1]))
t = np.array([np.datetime64(a[:-1], 'us') for a, v in s if v != 'EMPTY'])
v = np.array([float(v) for a, v in s if v != 'EMPTY'])
for g in ('65min', '90min', '2h'):
    lab, val = resample(t, v, statistic='sum', freq='1h', events=True, max_gap=g)
    win = (lab >= np.datetime64('2026-11-24T11:00')) & (lab <= np.datetime64('2026-11-24T15:00'))
    print(g, [(str(a)[11:16], float(b)) for a, b in zip(lab[win], val[win])])
