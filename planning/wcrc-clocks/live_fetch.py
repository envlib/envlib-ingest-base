"""A real fetch of every site of a council over one fixed window (review wcrc-clocks-code-1, finding 6: `check` makes no
GetData request, so the live-council check never ran the code 0.14.0 changes). Read-only; one GetData per site and
series. Run from the council's repo on each toolkit, with the same END, and compare the two JSON files with
live_fetch_compare.py.

    PYTHONPATH=. uv run python live_fetch.py END OUT.json   (END: ISO UTC, e.g. two hours ago)
"""

import json
import sys

import numpy as np

import config
import envlib_ingest_base
from envlib_ingest_base import hilltop_council

end = np.datetime64(sys.argv[1], 'us')
start = end - np.timedelta64(6, 'h')
adapter = hilltop_council.make_adapter(config)
out = {'version': envlib_ingest_base.__version__, 'start': str(start), 'end': str(end), 'series': {}, 'failed': {}}
for key in config.SERIES:
    refs = sorted(adapter.stations(key))
    counts = {}
    for ref in refs:
        try:
            t, v, _q = adapter.fetch(key, ref, start, end)
        except Exception as e:  # noqa: BLE001 - a failed site is recorded, not fatal
            out['failed'][f'{key}:{ref}'] = f'{type(e).__name__}: {e}'[:200]
            continue
        counts[ref] = [int(t.size), float(np.nansum(v)) if t.size else 0.0]
    out['series'][key] = counts
drain = getattr(adapter, 'drain_alarms', None)
out['alarms'] = [list(a) for a in drain()] if drain else []
with open(sys.argv[2], 'w') as f:
    json.dump(out, f, indent=1)
print(out['version'], {k: len(v) for k, v in out['series'].items()}, 'failed', len(out['failed']), 'alarms',
      [a[:2] for a in out['alarms']])
