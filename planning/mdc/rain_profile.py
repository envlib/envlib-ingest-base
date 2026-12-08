"""Read-only profile of MDC's cached rain records: how the tips and heartbeats are laid out."""
import pathlib
import sys

import numpy as np

from envlib_ingest_base import hilltop

CACHE = pathlib.Path('~/data/hilltop-cache').expanduser()
SERVER = 'hydro.marlborough.govt.nz_data.hts'
d = CACHE / SERVER / 'rainfall'
refs = sorted(p.name for p in d.iterdir() if p.is_dir())
print(f'{len(refs)} rain sites')
tot = {'n': 0, 'zero': 0, 'pos': 0, 'on10': 0, 'on15': 0, 'on60': 0, 'pos_on10': 0, 'zero_on60': 0, 'zero_on15': 0}
rows = []
for ref in refs:
    t, v, q = hilltop.read_record(CACHE, SERVER, 'Rainfall', ref)
    if t.size == 0:
        continue
    ti = t.astype('int64') // 1_000_000
    zero = v == 0
    pos = v > 0
    on10 = ti % 600 == 0
    on15 = ti % 900 == 0
    on60 = ti % 3600 == 0
    # heartbeat spacing: median spacing of zero readings
    tz = ti[zero]
    hb = float(np.median(np.diff(tz))) / 60 if tz.size > 1 else float('nan')
    # tip sizes
    sizes = np.unique(np.round(v[pos], 3), return_counts=True)
    top = sorted(zip(sizes[1], sizes[0]), reverse=True)[:3]
    # gap: longest silence in hours
    longest = float(np.max(np.diff(ti))) / 3600 if ti.size > 1 else float('nan')
    # quality codes
    qc = np.unique(q[np.isfinite(q)]).astype(int).tolist()
    rows.append((ref, t.size, int(pos.sum()), round(100 * pos[on10].sum() / max(pos.sum(), 1)), round(hb, 1),
                 top, round(longest, 1), qc, round(float(v.sum()), 1), str(t[0])[:16], str(t[-1])[:16]))
    tot['n'] += t.size
    tot['zero'] += int(zero.sum())
    tot['pos'] += int(pos.sum())
    tot['pos_on10'] += int((pos & on10).sum())
    tot['zero_on60'] += int((zero & on60).sum())
    tot['zero_on15'] += int((zero & on15).sum())
print('ref n tips %tips_on10min heartbeat_min top_sizes(count,mm) longest_silence_h codes total_mm first last')
for r in rows:
    print(*r)
print(tot)
if len(sys.argv) > 1:
    ref = sys.argv[1]
    t, v, q = hilltop.read_record(CACHE, SERVER, 'Rainfall', ref)
    i = int(np.argmax(v > 0))
    for k in range(max(0, i - 5), i + 25):
        print(t[k], v[k], q[k])
