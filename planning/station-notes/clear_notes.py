"""Remove `station_comment` (a council's free-text site notes) from its live datasets, text and all.

    uv run python planning/station-notes/clear_notes.py REPO [REPO ...] [--dataset NAME] [--dry-run]

REPO is a council repo (`../envlib-ingest-es`), whose config names the datasets and the credentials file. Toolkit 0.9.0 to 0.18.0
wrote the variable; 0.19.0 does not. The notes can hold people's contact details, so the stored text has to go, not only the variable.

**Why two pushes.** A delete in ebooklet is lazy: it drops the key from the index, and the value's bytes stay in their group object, still
downloadable, until that group is next rewritten. An overwrite does rewrite the group into a new object and deletes the old one. So:

1. overwrite every note with a fixed word, and push;
2. delete the variable, and publish (which pushes, checks the remote, and refreshes the catalogue entry).

**What it checks, per dataset.** Before: the object holding the notes can be fetched from the public address. After: that object is gone (404), no
stored version of it is left in the bucket, a fresh public copy has no `station_comment`, and everything else is as it was (variables,
stations, axis, attributes, and the newest block of values).

**When.** Only between minutes 55 and 25 past the hour: the councils' hourly updates run from :29. An update that had already read the old variable
list when this one published would write the list back (the name, not the text). A dataset not reached in time is left alone; run it again. A
rerun skips what is done and finishes what was interrupted. `--dry-run` reads the public copies only, and writes nothing.
"""

import argparse
import datetime
import hashlib
import os
import pathlib
import re
import sys
import tempfile
import time

import cfdb
import ebooklet
import numpy as np
import requests
import s3func
from ebooklet import utils as eb_utils
from envlib import Catalogue, Metadata
from envlib_ingest_base import hilltop_council, runner

VAR = 'station_comment'
BLANK = 'removed'
GROUP_OBJECT = re.compile(r'(^|/)\d+\.[0-9a-f]{13}$')
LEASE = 1500  # seconds, the councils' value
WINDOW = (55, 25)  # start no dataset outside these minutes


def in_window(minute) -> bool:
    return minute >= WINDOW[0] or minute < WINDOW[1]


def notes(ds) -> list:
    """The station notes still stored (not missing, not already overwritten)."""
    if VAR not in ds:
        return []
    return [str(x) for x in ds[VAR].data if x is not None and str(x) not in ('', BLANK)]


def note_objects(ds) -> dict:
    """{object key: [(offset, length), ...]} of the group objects that hold the variable's values on the remote."""
    blt = ds._blt
    manifest = blt._remote_state.manifest
    out = {}
    for key, entry in blt._remote_index.items():
        if str(key).startswith(f'{VAR}!'):
            _ts, gid, off, ln = eb_utils.decode_index_entry(entry)
            if gid is None:
                raise SystemExit('per-key storage: this script is for grouped remotes')
            out.setdefault(eb_utils.group_obj_key(gid, manifest[gid]), []).append((off, ln))
    return out


def fingerprint(ds) -> dict:
    """Everything a reader sees except the notes; of the values, the newest 48 steps of every variable on the time axis."""
    out = {'attrs': {k: v for k, v in dict(ds.attrs).items()}}
    for name in sorted(set(ds.var_names) - {VAR}):
        v = ds[name]
        dims = tuple(v.coord_names) if hasattr(v, 'coord_names') else (name,)
        data = v[:, -48:].data if dims == ('point', 'time') else v.data
        a = np.asarray(data)
        raw = '\x1f'.join(map(str, a.ravel())).encode() if a.dtype.kind in 'OTU' else a.tobytes()
        out[name] = (dims, tuple(v.shape), hashlib.sha256(raw).hexdigest(), str(sorted(dict(v.attrs).items())))
    return out


def clear(open_w, publish) -> dict:
    """The two pushes. ``open_w()`` opens the dataset for writing; ``publish()`` pushes what the closed session left pending."""
    with open_w() as ds:
        if VAR not in ds:
            return {'notes': 0, 'objects': {}, 'done': True}
        n, objects = len(notes(ds)), note_objects(ds)
        if n:
            ds[VAR][:] = np.array([BLANK] * ds[VAR].shape[0], dtype=object)
            res = ds.push()
            if not res.updated or res.failures:
                raise SystemExit(f'the first push did not complete ({res}); nothing else was done. Run it again.')
        del ds[VAR]
    publish()
    return {'notes': n, 'objects': objects, 'done': False}


# --- the live side --------------------------------------------------------------------------------------------


def _public(url, tmp, tag):
    return cfdb.open_edataset(url, os.path.join(tmp, f'{tag}.cfdb'), flag='r')


def _left_versions(member, prefix, keys) -> list:
    """Stored versions of the given objects, deleted or superseded ones included."""
    s = s3func.S3Session(member['access_key_id'], member['access_key'], member['bucket'], endpoint_url=member['endpoint_url'])
    want = {f'{prefix}/{k}' for k in keys}
    return sorted(o['key'] for o in s.list_object_versions(prefix=prefix + '/').iter_objects() if o['key'] in want)


def one(pub, name, cfg, *, dry_run):
    url = f"{pub.member['db_url'].rstrip('/')}/{cfg['member_key']}"
    with tempfile.TemporaryDirectory(prefix='clear-notes-') as tmp:
        with _public(url, tmp, 'before') as ds:
            before, n, has = fingerprint(ds), len(notes(ds)), VAR in ds
            objects = note_objects(ds) if has else {}
        if not has:
            print(f'  {name}: already clear')
            return True
        status = [requests.get(f'{url}/{k}', headers={'Range': 'bytes=0-0'}, timeout=60).status_code for k in objects]
        if status != [206] * len(objects):  # the control for the 404 below
            raise SystemExit(f'{name}: the object(s) holding the notes answer {status}, not 206; stopping before any change')
        if dry_run:
            print(f'  {name}: {n} notes in {len(objects)} object(s), all public now')
            return True

        stored, want = before['attrs'].get('envlib_dataset_version_id'), Metadata(**cfg['metadata']).to_dict()['envlib_dataset_version_id']
        if stored != want:
            raise SystemExit(f"{name}: the stored id {stored} is not config's {want}; stopping")
        conn, work = pub._member(cfg), os.path.join(tmp, 'work.cfdb')

        def publish():
            cat_conn = pub._cat_conn()
            cat = Catalogue(remotes=[cat_conn], cache=os.path.join(tmp, 'catalogue'))  # its own cache: councils can run in parallel
            pub._assert_not_repointed(cat, cfg)
            cat.publish(work, conn, cat_conn, lock_lease=LEASE)

        res = clear(lambda: cfdb.open_edataset(conn, work, flag='w', lock_lease=LEASE), publish)

        problems = []
        status = {k: requests.get(f'{url}/{k}', headers={'Range': 'bytes=0-0'}, timeout=60).status_code for k in res['objects']} if res['notes'] else {}
        if any(s != 404 for s in status.values()):
            problems.append(f'an object that held the notes is still public: {status}')
        left = _left_versions(pub.member, f"{pub.member['db_key']}/{cfg['member_key']}", res['objects']) if res['notes'] else []
        if left:
            problems.append(f'{len(left)} stored version(s) of those objects are still in the bucket')
        # an earlier, interrupted run's old group objects would be here; `check`'s 1-byte write probes are too, and hold nothing
        orphans = [k for k in ebooklet.fsck(conn).orphans if GROUP_OBJECT.search(k)]
        if orphans:
            problems.append(f'{len(orphans)} unreferenced object(s) in the bucket, which may hold old notes')
        with _public(url, tmp, 'after') as ds:
            after, still = fingerprint(ds), VAR in ds
        if still:
            problems.append(f'{VAR} is still in the public copy')
        diff = [k for k in before.keys() | after.keys() if before.get(k) != after.get(k)]
        if diff:
            problems.append(f'changed besides the notes: {diff}')
        print(f"  {name}: {res['notes']} notes removed" + (f'  PROBLEMS: {problems}' if problems else ', checked'))
        return not problems


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument('repos', nargs='+', help='council repos, each with a config.py')
    p.add_argument('--dataset', action='append', help='a dataset name in config.DATASETS (repeatable; default: all)')
    p.add_argument('--dry-run', action='store_true', help='read the public copies only')
    args = p.parse_args(argv)
    if os.environ.get('ENVLIB_MEMBER_TOML'):
        p.error('ENVLIB_MEMBER_TOML is set, which would give every council the same bucket; unset it')
    ok, left = True, []
    for repo in args.repos:
        config = hilltop_council.load_config(pathlib.Path(repo).expanduser() / 'config.py')
        pub = runner.publisher(config)
        names = [n for n in config.DATASETS if not args.dataset or n in args.dataset]
        print(f'{pathlib.Path(repo).name}: {len(names)} datasets')
        for name in names:
            if not args.dry_run and not in_window(datetime.datetime.now(datetime.timezone.utc).minute):
                left.append(f'{pathlib.Path(repo).name} {name}')
                continue
            t = time.monotonic()
            ok = one(pub, name, config.DATASETS[name], dry_run=args.dry_run) and ok
            print(f'      {time.monotonic() - t:.0f} s', flush=True)
    if left:
        print(f'NOT DONE, outside minutes {WINDOW[0]} to {WINDOW[1]} past the hour (the hourly updates): {left}. Run it again.')
    print('ALL CHECKED' if ok and not left else 'NOT FINISHED' if ok else 'PROBLEMS, see above')
    return 0 if ok and not left else 1


if __name__ == '__main__':
    sys.exit(main())
