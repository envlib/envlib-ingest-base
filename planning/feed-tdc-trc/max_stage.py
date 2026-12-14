"""The highest stage per station in the TDC and TRC gate builds, to see whether any reaches tethys's int16 limit
(32.7675 m, the reason for `known_unequal`). Run in envlib-ingest-tdc's environment:

    cd ~/git/envlib-repos/ingest/envlib-ingest-tdc && uv run python <this file>
"""
import os

import cfdb
import numpy as np

FILES = ['~/data/tdc-gate-2026-12-11/local/tdc-gage-height.cfdb', '~/data/trc-gate-2026-12-11/local/trc-gage-height.cfdb']


def main():
    for f in FILES:
        with cfdb.open_dataset(os.path.expanduser(f)) as ds:
            dv = ds['gage_height']
            pi = dv.coord_names.index('point')
            mx = np.full(dv.shape[pi], -np.inf)
            for sl, d in dv.iter_chunks():
                d = np.where(np.isfinite(d), d, -np.inf)
                m = d.max(axis=tuple(i for i in range(d.ndim) if i != pi))
                mx[sl[pi]] = np.maximum(mx[sl[pi]], m)
            names = ds['station_name'].data
            print(f'{os.path.basename(f)}: {dv.shape} {dict(zip(dv.coord_names, dv.shape))}')
            for i in np.argsort(-mx)[:4]:
                print(f'  {names[i]} {mx[i]:.3f}')


if __name__ == '__main__':
    main()
