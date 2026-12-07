"""Read-only: a bucket's lifecycle rules."""
import sys, os, tomllib, boto3
c = tomllib.load(open(os.path.expanduser(sys.argv[1]), 'rb'))[sys.argv[2]]
s3 = boto3.client('s3', endpoint_url=c['endpoint_url'], aws_access_key_id=c['access_key_id'], aws_secret_access_key=c['access_key'])
try:
    print(c['bucket'], s3.get_bucket_lifecycle_configuration(Bucket=c['bucket']).get('Rules'))
except Exception as e:
    print(c['bucket'], 'lifecycle:', type(e).__name__, str(e)[:200])
