"""Retract WCRC's five datasets from the commons (2026-12-16): created and backfilled with most stage sites' values an
hour late, because WCRC's loggers stamp local clock time and the config read every stamp as fixed NZST
(planning/wcrc/README.md, "The clock"). They are recreated once the toolkit reads each site's clock. Nobody reads them
yet, and the cron was never deployed.

MIKE RUNS THIS (commons writes are his to run). From envlib-ingest-wcrc:

    uv run python ../envlib-ingest-base/planning/wcrc/retract.py            # dry run: the plan, nothing changed
    uv run python ../envlib-ingest-base/planning/wcrc/retract.py --yes      # retract

ECan's raw/deregister.py, with WCRC's guards: each of config's five dataset version ids must be in the catalogue, owned
by `wcrc`, at bucket `west-coast-env` under `envlib/wcrc-env/`; the catalogue must list no other `wcrc` entry; and the
member toml must name that bucket and prefix. `deregister(delete_data=True)` removes each entry (pushed at once), then
deletes the member objects under the dataset's write lock. Afterwards it checks that no `wcrc` entry is left and the
bucket prefix is empty. Prints no credentials.
"""

import argparse
import sys

import envlib
import s3func
from envlib import Metadata

sys.path.insert(0, '.')
import config  # noqa: E402 - the council repo's config, from the working directory
from envlib_ingest_base import runner  # noqa: E402

BUCKET = 'west-coast-env'
PREFIX = 'envlib/wcrc-env'


def wcrc_entries():
    return {e.metadata['dataset_version_id']: e for e in envlib.Catalogue().query(owner='wcrc')}


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--yes', action='store_true', help='retract (default: dry run)')
    args = p.parse_args()

    pub = runner.publisher(config)
    m = pub.member
    assert m['bucket'] == BUCKET and m['db_key'] == PREFIX, (m['bucket'], m['db_key'])

    entries = wcrc_entries()
    plan = []
    for name, cfg in config.DATASETS.items():
        dvid = Metadata(**cfg['metadata']).to_dict()['envlib_dataset_version_id']
        e = entries.pop(dvid, None)
        assert e is not None, f'{name}: {dvid} is not in the catalogue: stop'
        rc = e._entry.get('remote_conn') or {}
        assert e.metadata.get('owner') == 'wcrc', (name, e.metadata.get('owner'))
        assert rc.get('bucket') == BUCKET and rc.get('db_key') == f"{PREFIX}/{cfg['member_key']}", (name, rc.get('bucket'),
                                                                                                      rc.get('db_key'))
        print(f"{name}: {dvid} at {rc['bucket']}/{rc['db_key']}, {e.metadata.get('time_start')} .. "
              f"{e.metadata.get('time_end')}")
        plan.append((name, dvid))
    assert not entries, f'the catalogue lists other wcrc entries {sorted(entries)}: stop'
    assert len(plan) == 5, plan

    if not args.yes:
        print(f'dry run: would retract {len(plan)} datasets; nothing changed.')
        return 0

    cat, cat_conn = pub._cat()
    for name, dvid in plan:
        cat.deregister(dvid, cat_conn, delete_data=True, access_key_id=m['access_key_id'], access_key=m['access_key'])
        print(f'{name}: retracted (entry removed, member data deleted)')

    left = wcrc_entries()
    s = s3func.S3Session(m['access_key_id'], m['access_key'], BUCKET, endpoint_url=m['endpoint_url'])
    objs = list(s.list_objects(prefix=PREFIX + '/').iter_objects())
    print(f'after: wcrc entries in the catalogue {len(left)}; objects under {BUCKET}/{PREFIX}/ {len(objs)}')
    if left or objs:
        print('NOT CLEAN: see above')
        return 1
    print('clean')
    return 0


if __name__ == '__main__':
    sys.exit(main())
