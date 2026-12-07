"""Read-only: version history of objects under GDC's tethys prefix (list_object_versions only)."""
import os, tomllib, boto3, collections
c = tomllib.load(open(os.path.expanduser('~/.envlib/gdc.toml'), 'rb'))['member']
s3 = boto3.client('s3', endpoint_url=c['endpoint_url'], aws_access_key_id=c['access_key_id'], aws_secret_access_key=c['access_key'])
n, per_key, oldest = 0, collections.Counter(), None
for page in s3.get_paginator('list_object_versions').paginate(Bucket=c['bucket'], Prefix='tethys/'):
    for v in page.get('Versions', []):
        n += 1; per_key[v['Key']] += 1
        if oldest is None or v['LastModified'] < oldest[0]: oldest = (v['LastModified'], v['Key'], v['IsLatest'])
print('versions', n, 'keys', len(per_key), 'max versions per key', max(per_key.values()) if per_key else 0)
noncur = [(k, c_) for k, c_ in per_key.items() if c_ > 1]
print('keys with >1 version', len(noncur))
print('oldest version', oldest)
nc = []
for page in s3.get_paginator('list_object_versions').paginate(Bucket=c['bucket'], Prefix='tethys/'):
    nc += [v for v in page.get('Versions', []) if not v['IsLatest']]
print('non-current versions', len(nc))
print('non-current by day', sorted(collections.Counter(str(v['LastModified'])[:10] for v in nc).items()))
