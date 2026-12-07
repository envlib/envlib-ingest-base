"""Read-only: count stored versions of one db object key (list_object_versions only)."""
import sys, os, tomllib, boto3, collections
toml, section, key = sys.argv[1], sys.argv[2], sys.argv[3]
c = tomllib.load(open(os.path.expanduser(toml), 'rb'))
c = c.get(section, c)
s3 = boto3.client('s3', endpoint_url=c.get('endpoint_url'), aws_access_key_id=c.get('access_key_id'), aws_secret_access_key=c.get('access_key'))
p = s3.get_paginator('list_object_versions')
vs, dm = [], 0
for page in p.paginate(Bucket=c['bucket'], Prefix=key):
    vs += [v for v in page.get('Versions', []) if v['Key'] == key]
    dm += sum(1 for d in page.get('DeleteMarkers', []) if d['Key'] == key)
vs.sort(key=lambda v: v['LastModified'])
print(key, 'versions', len(vs), 'delete markers', dm, 'total bytes', f"{sum(v['Size'] for v in vs):,}")
if vs: print('oldest', vs[0]['LastModified'], 'newest', vs[-1]['LastModified'])
print('per day', sorted(collections.Counter(str(v['LastModified'])[:10] for v in vs).items())[-4:])
