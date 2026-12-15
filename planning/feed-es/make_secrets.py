"""Write the feed's Docker secret file for ES from its old tethys extraction, printing no secret value
(planning/feed-tdc-trc/make_secrets.py with ES's row; ES's extraction keeps its files in `env-monitoring-raw/`).

The file holds the bucket's `connection_config` from `<extraction>/<dir>/parameters.yml` and the Sentry DSN from
`<extraction>/<dir>/env_data.py` (the shape in tethys-extraction-envlib's README, "Files"). The files are written
with mode 0600 to ~/tethys-feed-secrets/; delete them once the secrets exist.

    uv run --no-project --with pyyaml python make_secrets.py
"""
import os
import pathlib
import re

import yaml

ROOT = pathlib.Path('~/git/tethys-repos').expanduser()
OUT = pathlib.Path('~/tethys-feed-secrets').expanduser()
ROWS = {'es': ('tethys-extraction-es-hilltop', 'env-monitoring-raw', 'es-hilltop')}
KEYS = ('service_name', 'endpoint_url', 'aws_access_key_id', 'aws_secret_access_key')


def main():
    OUT.mkdir(mode=0o700, exist_ok=True)
    for row, (repo, sub, bucket) in ROWS.items():
        d = ROOT / repo / sub
        s3 = yaml.safe_load((d / 'parameters.yml').read_text())['remote']['s3']
        assert s3['bucket'] == bucket, f'{row}: parameters.yml names bucket {s3["bucket"]!r}, expected {bucket!r}'
        cc = s3['connection_config']
        missing = [k for k in KEYS if not cc.get(k)]
        assert not missing, f'{row}: connection_config lacks {missing}'
        dsns = re.findall(r'dsn\s*=\s*["\']([^"\']+)["\']', (d / 'env_data.py').read_text())
        assert len(dsns) == 1, f'{row}: expected one Sentry DSN in env_data.py, found {len(dsns)}'
        path = OUT / f'tethys_feed_{row}.yml'
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, 'w') as f:
            yaml.safe_dump({'connection_config': {k: cc[k] for k in KEYS}, 'sentry_dsn': dsns[0]}, f,
                           sort_keys=False)
        print(f'{path}: bucket {bucket}, keys {list(KEYS)} and sentry_dsn')


if __name__ == '__main__':
    main()
