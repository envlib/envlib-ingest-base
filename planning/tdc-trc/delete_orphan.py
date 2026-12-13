"""Delete the unregistered remote that TDC's first `create` pushed (2026-12-14) under the old db_key.

The member toml's db_url and db_key disagreed (db_url `.../envlib/tdc-env`, db_key `envlib/tasman-env`), so `create`
pushed tdc-streamflow to `envlib/tasman-env/tdc-streamflow`, envlib's pre-register check read the db object through
db_url, found none, and refused to register. The remote is orphaned: in the bucket, not in the catalogue. Mike then
set both to `envlib/tdc-env`. Run once, from envlib-ingest-tdc (Mike asked Claude to run it, 2026-12-14):

    uv run python ../envlib-ingest-base/planning/tdc-trc/delete_orphan.py

Refuses unless the bucket and the old address are exactly these, the orphan's db object exists, the config's new
address holds nothing, and the public catalogue lists no `tdc` dataset. Prints no credentials.
"""

import json
import sys
import urllib.request

import ebooklet

sys.path.insert(0, '.')
import config  # noqa: E402 - the council repo's config, from the working directory
from envlib_ingest_base import runner  # noqa: E402

OLD_KEY = 'envlib/tasman-env/tdc-streamflow'
OLD_URL = 'https://b2.tethys-ts.xyz/file/tasman-env/envlib/tasman-env/tdc-streamflow'


def main():
    pub = runner.publisher(config)
    assert pub.member['bucket'] == 'tasman-env', pub.member['bucket']
    new = pub._member(config.DATASETS['streamflow'])
    assert new.db_key == 'envlib/tdc-env/tdc-streamflow', new.db_key
    old = pub._conn(pub.member, OLD_KEY, OLD_URL)
    assert old.db_key == OLD_KEY and old.db_url == OLD_URL, (old.db_key, old.db_url)
    cat = json.load(urllib.request.urlopen('https://api.envlib.xyz/catalogue?owner=tdc&f=json', timeout=60))
    assert cat['numberMatched'] == 0, f"the catalogue lists {cat['numberMatched']} tdc dataset(s): stop"
    assert not ebooklet.fsck(new).db_object_exists, 'the new address already holds a dataset: stop'
    before = ebooklet.fsck(old)
    print('orphan', OLD_KEY, 'db object exists before:', before.db_object_exists)
    assert before.db_object_exists, 'nothing to delete at the old address'
    with old.open('w') as w:
        w.delete_remote()
    after = ebooklet.fsck(old)
    print('db object exists after:', after.db_object_exists)
    assert not after.db_object_exists


if __name__ == '__main__':
    main()
