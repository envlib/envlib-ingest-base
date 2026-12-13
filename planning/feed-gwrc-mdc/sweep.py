"""Sweep a review scope for secrets. Prints file:line with every long token masked; never prints a value.

    python sweep.py SCOPE_DIR [--plant]   (--plant: also checks that a planted key and DSN are caught, in a temp copy)
"""
import pathlib
import re
import shutil
import sys
import tempfile

PATTERNS = {
    'sentry': re.compile(r'sentry\.io|ingest\.[a-z0-9.]*sentry', re.I),
    'dsn-url': re.compile(r'https?://[0-9a-fA-F]{16,}@'),
    'dsn-assign': re.compile(r'dsn\s*[=:]\s*[\'"]?(?!<redacted)[^\s\'"<]{8,}', re.I),
    'key-assign': re.compile(r'(access_key|secret|password|token|api_key|key_id)[\w"\']*\s*[=:]\s*[\'"]?(?!<redacted)[A-Za-z0-9/+_\-]{12,}', re.I),
    'b2-key-id': re.compile(r'\b00[0-9a-f]{20,}\b'),
    'b2-app-key': re.compile(r'\bK00[0-9A-Za-z/+]{20,}'),
    'aws-key': re.compile(r'\bAKIA[0-9A-Z]{16}\b'),
}
LONG = re.compile(r'[A-Za-z0-9/+_\-]{12,}')
SKIP_SUFFIX = ('.lock',)


def sweep(scope):
    hits = []
    for f in sorted(scope.rglob('*')):
        if not f.is_file() or f.suffix in SKIP_SUFFIX:
            continue
        try:
            text = f.read_text()
        except (UnicodeDecodeError, OSError):
            hits.append((f, 0, 'binary', '(not text: inspect by hand)'))
            continue
        for i, line in enumerate(text.split('\n'), 1):
            for name, pat in PATTERNS.items():
                if pat.search(line):
                    hits.append((f, i, name, LONG.sub('<…>', line.strip())[:160]))
    return hits


def main():
    scope = pathlib.Path(sys.argv[1])
    hits = sweep(scope)
    for f, i, name, masked in hits:
        print(f'{f.relative_to(scope)}:{i}: [{name}] {masked}')
    print(f'{len(hits)} hits')
    if '--plant' in sys.argv:
        with tempfile.TemporaryDirectory() as d:
            p = pathlib.Path(d) / 's'
            shutil.copytree(scope / 'data', p)
            (p / 'planted.yml').write_text('aws_secret_access_key: K005abcdefghijklmnopqrstuvwxyz12\n'
                                           'sentry_dsn: https://0123456789abcdef0123456789abcdef@o1.ingest.sentry.io/1\n')
            names = {h[2] for h in sweep(p) if h[0].name == 'planted.yml'}
            print('plant caught by:', sorted(names))
            assert {'key-assign', 'b2-app-key', 'dsn-url', 'sentry'} <= names, names


if __name__ == '__main__':
    main()
