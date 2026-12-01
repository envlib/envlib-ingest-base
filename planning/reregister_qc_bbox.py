"""Re-register ECan's two frozen QC streamflow entries with envlib 0.1.9, so their bbox is recomputed.

OPEN_WORK "Rebuild the ingest images on envlib 0.1.9, so the station bboxes that cross 180° are corrected".
`Catalogue.register` re-validates the already-remote dataset and rewrites its catalogue entry: no data push,
`created_at` kept, `modified_at` bumped. A LIVE catalogue write (Mike's go). Reads ~/.envlib/ecan.toml and
~/.envlib/commons.toml, and asserts each connection matches the stored entry before writing. Run it away from
the ECan cron's :49, because the catalogue lock is not leased:

    .venv/bin/python planning/reregister_qc_bbox.py      # in envlib-ingest-base, whose venv has envlib 0.1.9

Expected bbox afterwards (envlib-api/planning/close-checks-catalogue-2026-11-25.md):
[169.76028, -44.95052, -176.55923, -42.10505] for both.
"""
import os
import tomllib

import ebooklet
import envlib

assert envlib.__version__ == '0.1.9', envlib.__version__

TARGETS = {
    '814fd79beeea835cba784686': 'ecan-streamflow-qc-2026-10-14',
    '6ca5641030abab36e895f496': 'ecan-streamflow-qc-15min-2026-10-14',
}


def load(path, section):
    with open(os.path.expanduser(path), 'rb') as f:
        return tomllib.load(f)[section]


def conn(c, db_key, db_url=None):
    return ebooklet.S3Connection(
        access_key_id=c['access_key_id'],
        access_key=c['access_key'],
        bucket=c['bucket'],
        endpoint_url=c['endpoint_url'],
        db_key=db_key,
        db_url=db_url,
    )


member, commons = load('~/.envlib/ecan.toml', 'member'), load('~/.envlib/commons.toml', 'commons')
cat_conn = conn(commons, commons['db_key'])
cat = envlib.Catalogue(remotes=[cat_conn])
entries = {r.metadata['dataset_version_id']: r for r in cat.query(owner='ecan', processing_level='quality_controlled')}
assert set(entries) == set(TARGETS), set(entries)
for dvid, key in TARGETS.items():
    stored = entries[dvid].entry['remote_conn']
    mc = conn(member, f"{member['db_key']}/{key}", f"{member['db_url']}/{key}")
    d = mc.to_dict()
    for k in ('db_key', 'db_url', 'bucket', 'endpoint_url'):
        assert d.get(k) == stored.get(k), (dvid, k, d.get(k), stored.get(k))
    print(dvid, 'before bbox', entries[dvid].metadata['bbox'])
    res = cat.register(mc, cat_conn)
    assert res['dataset_version_id'] == dvid
    print(dvid, 'registered; bbox', res['state'].get('bbox'))
