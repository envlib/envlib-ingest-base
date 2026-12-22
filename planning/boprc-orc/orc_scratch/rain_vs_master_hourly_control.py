"""THE CONTROL of `rain_vs_master_hourly.py` (identical but for the hour's shift, removed on purpose): it must fail.
Its log is `rain_vs_master_hourly_control.log` (370 hours differ, exit 1).

Plan step 4.2's rain prediction: the scratch build's hourly rain equals ORC's own `Rainfall.Master-Hourly` at every
hour both hold. ORC stamps an hourly total at the END of its hour (`planning/boprc-orc/orc-rain_hourly_compare.log`),
envlib labels an interval by its START, so the council's value at H is compared with envlib's at H - 1 h.

    uv run python rain_vs_master_hourly.py LOCAL_DIR PROBE_DIR

LOCAL_DIR is the `--local` folder of the scratch build; PROBE_DIR holds the probe's saved series (`orc/`). Reports, per
gauge and in total: hours both hold, equal (within 0.05 mm), different; hours only the council holds (positive or
zero) and only envlib holds. Exit 1 if any hour differs.
"""

import glob
import json
import pathlib
import sys
import urllib.parse

import numpy as np
from cfdb import open_dataset


def main(local, probe):
    files = sorted(pathlib.Path(local).expanduser().rglob('*precipitation*'))
    files = [f for f in files if f.is_file()]
    if len(files) != 1:
        sys.exit(f'expected one precipitation dataset under {local}, found {files}')
    with open_dataset(files[0]) as ds:
        refs = [str(x) for x in ds['station_ref'].data]
        t = np.asarray(ds['time'].data).astype('datetime64[m]')
        v = np.asarray(ds['precipitation'].data, 'float64')
    tot = {'both': 0, 'equal': 0, 'differ': 0, 'council_only_pos': 0, 'council_only_zero': 0, 'envlib_only': 0}
    for f in sorted(glob.glob(f'{probe}/orc/Rainfall.Master-Hourly%40*.json')):
        ref = urllib.parse.unquote(f).split('@')[1][:-5]
        if ref not in refs:
            print(f'{ref}: not in the build')
            continue
        council = {np.datetime64(s[:16], 'm'): float(x)
                   for s, x in json.loads(pathlib.Path(f).read_text()) if x != 'EMPTY'}  # fmt: skip
        row = v[refs.index(ref)]
        lo, hi = t[0], max(council)
        mine = {tt: x for tt, x in zip(t, row, strict=True) if np.isfinite(x) and lo <= tt <= hi}
        c = {tt: x for tt, x in council.items() if lo <= tt <= hi}
        both = mine.keys() & c.keys()
        diff = [(str(k), mine[k], c[k]) for k in sorted(both) if abs(mine[k] - c[k]) > 0.05]  # noqa: PLR2004
        r = {'both': len(both), 'equal': len(both) - len(diff), 'differ': len(diff),
             'council_only_pos': sum(1 for k in c.keys() - mine.keys() if c[k] > 0),
             'council_only_zero': sum(1 for k in c.keys() - mine.keys() if c[k] == 0),
             'envlib_only': len(mine.keys() - c.keys())}  # fmt: skip
        for k in tot:
            tot[k] += r[k]
        print(ref, r, diff[:3])
    print('total', tot)
    sys.exit(1 if tot['differ'] else 0)


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2])
