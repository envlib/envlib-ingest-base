"""ES's "other" rain hours from the gate (envlib wet, tethys another value, no named class): does tethys's own rain rule,
restated from tethys's Hilltop extractions (env_data.py: stamps rounded to the minute, the first reading in each minute
kept, hours summed right-closed, (L, L + 1 h] labelled L), reproduce tethys's stored value from the same raw readings?
    python rain_other_check.py GATE_JSON RAW_DIR   (RAW_DIR: the gate dump's raw/<ref>.npz)"""
import collections
import json
import pathlib
import sys

import numpy as np
import pandas as pd

g = json.loads(pathlib.Path(sys.argv[1]).expanduser().read_text())
raw = pathlib.Path(sys.argv[2]).expanduser()
other = g['results']['precipitation']['rain_other']
H = pd.Timedelta('1h')
reproduced, not_reproduced = 0, []
for item in other:
    ref, label, _e, env, _t, teth = item.split()
    L = pd.Timestamp(label)
    z = np.load(raw / f'{ref}.npz')
    s = pd.Series(z['v'], index=pd.DatetimeIndex(z['t'].astype('datetime64[us]')))
    w = s[(s.index > L - H) & (s.index <= L + 2 * H)]
    r = pd.Series(w.values, index=w.index.round('min'))
    r = r[~r.index.duplicated(keep='first')]
    tethys_rule = float(r[(r.index > L) & (r.index <= L + H)].sum())
    if abs(tethys_rule - float(teth)) < 0.05:
        reproduced += 1
    else:
        not_reproduced.append((item, round(tethys_rule, 2)))
print(f'{len(other)} "other" hours; tethys\'s own rule reproduces tethys at {reproduced}')
print('by station:', collections.Counter(i.split()[0] for i in other).most_common(8))
for x in not_reproduced[:12]:
    print('  not reproduced:', x)
