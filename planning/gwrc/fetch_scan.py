"""Every usable GWRC site, one fetch over the last 8 hours (an hourly update's window), as the runner's adapter makes
it: which sites answer with data, with GWRC's 'No data from' (empty), or with an error. Read-only.

    uv run python <this> CONFIG OUT_JSON      (from envlib-ingest-gwrc, so its locked toolkit is used)
"""
import json
import sys
import time

import numpy as np

from envlib_ingest_base import hilltop_council

config = hilltop_council.load_config(sys.argv[1])
adapter = hilltop_council.make_adapter(config)
end = np.datetime64('now', 's')
start = end - np.timedelta64(8, 'h')
out = {}
for key in config.SERIES:
    st = adapter.stations(key)
    for ref in sorted(st, key=lambda x: (len(x), x)):  # the runner's order is by ref too
        t0 = time.time()
        try:
            t, v, q = adapter.fetch(key, ref, start, end)
            res = {'n': int(t.size)}
        except Exception as e:  # noqa: BLE001 - recorded, the scan goes on
            res = {'error': str(e)[-160:]}
        res |= {'name': st[ref]['name'], 's': round(time.time() - t0, 2)}
        out[f'{key} {ref}'] = res
        time.sleep(0.1)
json.dump(out, open(sys.argv[2], 'w'), indent=1)
errs = {k: v for k, v in out.items() if 'error' in v}
print(len(out), 'fetches;', sum(1 for v in out.values() if v.get('n')), 'with data;',
      sum(1 for v in out.values() if v.get('n') == 0), 'empty;', len(errs), 'errors;',
      round(sum(v['s'] for v in out.values())), 's in fetches')
for k, v in errs.items():
    print(' ', k, v['name'], '|', v['error'][-90:])
