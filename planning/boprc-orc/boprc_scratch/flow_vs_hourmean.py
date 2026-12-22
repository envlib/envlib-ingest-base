"""Plan step 4.3's outside anchor: the scratch build's hourly flow means against BOPRC's own `Discharge.HourMean`. The
council stamps an hourly mean at the END of its hour (review sos-adapter-plan-1: 95.6 % of hours within 0.5 % with an
end stamp, 49.4 % with a start stamp), envlib labels an interval by its START, so the council's value at H is compared
with envlib's at H - 1 h. Prediction: at least 95 % of the hours both hold agree within 0.5 %.

Per site (review sos-adapter-code-1, finding K: the pooled share hid one site): an hour agrees when it is within 0.5 %
OR within `--abs-tol` (0.001 m3/s by default, twice the rounding of `HourMean`, which is served to 3 decimals), and
every site must agree at 95 % of its hours.

    uv run python flow_vs_hourmean.py LOCAL_DIR PROBE_DIR [--shift-minutes 60] [--abs-tol 0.001]

LOCAL_DIR is the `--local` folder; PROBE_DIR holds the probe's saved series (`boprc/`). `--shift-minutes 0` compares
start-to-start, the control that must fall well short. Exit 1 when the pooled share or any site's is under 95 %.
"""

import argparse
import glob
import json
import pathlib
import sys
import urllib.parse

import numpy as np
from cfdb import open_dataset


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('local')
    ap.add_argument('probe')
    ap.add_argument('--shift-minutes', type=int, default=60)
    ap.add_argument('--abs-tol', type=float, default=0.001)
    a = ap.parse_args()
    files = [f for f in sorted(pathlib.Path(a.local).expanduser().rglob('*streamflow*')) if f.is_file()]
    if len(files) != 1:
        sys.exit(f'expected one streamflow dataset under {a.local}, found {files}')
    with open_dataset(files[0]) as ds:
        refs = [str(x) for x in ds['station_ref'].data]
        t = np.asarray(ds['time'].data).astype('datetime64[m]')
        v = np.asarray(ds['streamflow'].data, 'float64')
    shift = np.timedelta64(a.shift_minutes, 'm')
    n = within = 0
    rel_all = []
    failing = []
    for f in sorted(glob.glob(f'{a.probe}/boprc/Discharge.HourMean%40*.json')):
        ref = urllib.parse.unquote(f).split('@')[1][:-5]
        if ref not in refs:
            print(f'{ref}: not in the build')
            continue
        council = {np.datetime64(s[:16], 'm') - shift: float(x)
                   for s, x in json.loads(pathlib.Path(f).read_text()) if x != 'EMPTY'}  # fmt: skip
        row = dict(zip(t, v[refs.index(ref)], strict=True))
        both = [k for k in council if k in row and np.isfinite(row[k])]
        absd = np.array([abs(row[k] - council[k]) for k in both])
        rel = absd / np.maximum(np.abs([council[k] for k in both]), 1e-9)
        ok = (rel <= 0.005) | (absd <= a.abs_tol)  # noqa: PLR2004
        k_in = int(ok.sum())
        n += len(both)
        within += k_in
        rel_all.extend(rel.tolist())
        med = float(np.median(rel)) if rel.size else float('nan')
        site_share = k_in / max(len(both), 1)
        if site_share < 0.95:  # noqa: PLR2004
            failing.append(ref)
        print(f'{ref}: {len(both)} hours, {k_in} within 0.5 % or {a.abs_tol} m3/s ({100 * site_share:.1f} %), median '
              f'relative difference {med:.5f}, median absolute {float(np.median(absd)):.5f} m3/s')  # fmt: skip
    share = within / max(n, 1)
    print(f'total: {n} hours, {within} within 0.5 % or {a.abs_tol} m3/s ({100 * share:.1f} %), median relative '
          f'difference {float(np.median(rel_all)):.5f}; shift {a.shift_minutes} min; sites under 95 %: {failing}')
    sys.exit(0 if share >= 0.95 and not failing else 1)  # noqa: PLR2004


if __name__ == '__main__':
    main()
