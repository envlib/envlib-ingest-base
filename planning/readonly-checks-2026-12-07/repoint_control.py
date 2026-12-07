"""Read-only: the part of envlib 0.3.0's re-point refusal that is NEW for live writers, the endpoint.

What it shows, and what it does not (code review lock-fixes-code-1, finding 6; Mike accepted this as the gate):
- exact: each entry's stored endpoint equals its writer toml's endpoint, normalised as envlib 0.3.0 does;
- weak: the key's suffix only has to APPEAR in the writer's repo (as a literal or a computed key). It does not
  compute which key a writer sends for which dataset_version_id, so a writer re-pointed to a new key while the
  old name survives somewhere in the repo would pass. The (bucket, db_key) half is checked on every run by the
  toolkit's own guard for the runner-based writers (GDC, FENZ, restricted), and a refused writer fails loudly,
  naming repoint=True, with no data lost.

Every writer sends (endpoint_url, bucket, base db_key + '/' + member key) from its member toml. For each of the
live entries (commons + restricted), this finds the toml whose bucket holds it and checks:
  - the normalised endpoint in the toml equals the normalised endpoint stored in the entry;
  - the stored db_key starts with that toml's base db_key + '/';
  - the key's last segment (or, for a dated QC build, its member key) appears as a literal in the owning repo, or
    is among the keys that repo's config computes (WRF-3k and the restricted repo build theirs with f-strings,
    which a literal search cannot see; their configs are imported in their own environments, nothing else).
Only bucket, endpoint_url and db_key are read from the tomls; no credential is printed.

Run from a repo whose env has envlib (e.g. envlib-ingest-fenz):  uv run python repoint_control.py
"""
import glob
import json
import os
import pathlib
import re
import subprocess
import tomllib
import urllib.parse

import envlib

RESTRICTED_URL = 'https://b2.envlib.xyz/file/envlib/envlib-restricted/catalogue'
INGEST = pathlib.Path.home() / 'git/envlib-repos/ingest'
REPO_OF_TOML = {  # which ingest repo writes with which member toml
    'ecan.toml': 'envlib-ingest-ecan-env', 'ecmwf.toml': 'envlib-ingest-esa-sst', 'envlib.toml': 'envlib-ingest-wrf-3k',
    'gdc.toml': 'envlib-ingest-gdc', 'fenz.toml': 'envlib-ingest-fenz', 'niwa.toml': 'envlib-ingest-fenz-restricted',
    'metservice.toml': 'envlib-ingest-fenz-restricted',
}


def norm(url):
    if not url:
        return None
    p = urllib.parse.urlsplit(str(url).strip())
    return urllib.parse.urlunsplit((p.scheme.lower(), p.netloc.lower(), p.path.rstrip('/'), '', ''))


def member_sections():
    out = []
    for path in sorted(glob.glob(os.path.expanduser('~/.envlib/*.toml'))):
        name = os.path.basename(path)
        if name not in REPO_OF_TOML:
            continue
        with open(path, 'rb') as f:
            conf = tomllib.load(f)
        for section, vals in conf.items():
            if isinstance(vals, dict) and {'bucket', 'endpoint_url', 'db_key'} <= set(vals):
                out.append((name, section, vals['bucket'], norm(vals['endpoint_url']), vals['db_key'].rstrip('/')))
    return out


def computed_keys():
    """The member keys the f-string configs compute, from importing each config in its repo's own environment."""
    jobs = {
        'envlib-ingest-wrf-3k': [({}, 'import config, json; print(json.dumps([d.member_key for d in config.DATASETS.values()]))')],
        'envlib-ingest-fenz-restricted': [
            ({'FENZ_OWNER': owner}, "import config, json; print(json.dumps([c['member_key'] for c in config.DATASETS.values()]))")
            for owner in ('esnz', 'metservice')
        ],
    }
    out = {}
    for repo, runs in jobs.items():
        keys = set()
        for env, code in runs:
            res = subprocess.run(['uv', 'run', '--project', str(INGEST / repo), 'python', '-c', code], cwd=INGEST / repo,
                                 env={**os.environ, **env}, capture_output=True, text=True, timeout=300, check=True)
            keys |= set(json.loads(res.stdout.strip().splitlines()[-1]))
        out[repo] = keys
    return out


def literal_in_repo(repo, text):
    for path in (INGEST / repo).rglob('*.py'):
        if '.venv' in path.parts or 'tests' in path.parts:
            continue
        if re.search(r"['\"]" + re.escape(text) + r"['\"]", path.read_text(errors='ignore')):
            return True
    return False


sections = member_sections()
computed = computed_keys()
bad = 0
rows = [('commons', r) for r in envlib.Catalogue().datasets]
rows += [('restricted', r) for r in envlib.Catalogue(RESTRICTED_URL).datasets]
for where, r in rows:
    rc = r.entry.get('remote_conn') or {}
    m = r.metadata
    homes = [s for s in sections if s[2] == rc.get('bucket') and str(rc.get('db_key', '')).startswith(s[4] + '/')]
    if not homes:
        print(f'NO TOML {where} {m["owner"]} {rc.get("bucket")}/{rc.get("db_key")}')
        bad += 1
        continue
    name, section, bucket, endpoint, base = homes[0]
    suffix = rc['db_key'][len(base) + 1:]
    dated = re.fullmatch(r'(.+)-\d{4}-\d{2}-\d{2}', suffix)
    repo = REPO_OF_TOML[name]
    found = (suffix in computed.get(repo, ()) or literal_in_repo(repo, suffix)
             or bool(dated and literal_in_repo(repo, dated.group(1))))
    ok_endpoint = endpoint == norm(rc.get('endpoint_url'))
    status = 'ok' if ok_endpoint and found else 'CHECK'
    bad += status != 'ok'
    print(f'{status:5s} {where:10s} {m["owner"]:10s} {name}[{section}] endpoint {"same" if ok_endpoint else "DIFFERS"} '
          f'| key {suffix} {"in config" if found else "NOT FOUND as a literal"}')
print(f'{len(rows)} entries, {bad} to check')
