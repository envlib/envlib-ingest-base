"""Hourly runs on the runner against one build over the whole record, for ECan's flow and stage (hourly and 15-min means): does a fetch window's first, partly covered
interval ever replace a full one? (OPEN_WORK "`mean`: a fetch window's first interval overwrites the full-interval mean".)

    python mean_replay.py <envlib-ingest-ecan-env> NEW.pkl [...]       (NEW.pkl: side_by_side.py new; toolkit 0.17.0)"""
import collections, os, pickle, sys
import numpy as np
repo = sys.argv[1]; sys.path[:0] = [repo + '/raw', repo]; sys.dont_write_bytecode = True
import config
from envlib_ingest_base import runner
C = os.path.expanduser('~/data/ecan-cache/data.ecan.govt.nz'); bad = 0
for f in sys.argv[2:]:
    store = pickle.load(open(f, 'rb')); n = collections.Counter(); d = collections.Counter(); first = collections.Counter()
    for (name, ref), got in store.items():
        cfg = config.DATASETS[name]; b = config.SERIES[cfg['series']]['bounds']; z = np.load(f"{C}/{cfg['series']}/{ref}/readings.npz"); t, v = z['t'].astype('datetime64[us]'), z['v']; ok = (v >= b['min_value']) & (v <= b['max_value'])
        x = runner.dataset_values(config, cfg, ref, t[ok], v[ok], np.full(ok.sum(), np.nan)); whole = dict(zip(x[0].astype('datetime64[s]').tolist(), x[1].tolist())); step = 10. ** -cfg['encoding']['precision']
        for k, y in got.items(): n[name] += 1; d[name] += k not in whole or abs(whole[k] - y) > .5 * step
    print({k: (n[k], 'intervals, unlike the single build:', d[k]) for k in n}); bad += sum(d.values())
print('FAIL' if bad else 'PASS', bad); sys.exit(bool(bad))
