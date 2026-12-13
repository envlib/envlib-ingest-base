"""Search a scope for the real key-shaped values of the local configs, without printing any value.

    python value_sweep.py SCOPE_DIR
"""
import pathlib
import re
import subprocess
import sys

HOME = pathlib.Path.home()
PAT = re.compile(r'(?:key|secret|password|token|dsn)[\w"\']*\s*[:=]\s*["\']?([^\s"\'#,]{12,})', re.I)
DSN = re.compile(r'https?://[0-9a-fA-F]{16,}@[^\s"\']+')
PUBLIC = {'envlib-commons/catalogue'}  # a db_key, public (the catalogue URL)


def sources():
    return (list((HOME / 'git/tethys-repos').glob('tethys-extraction-*/*/parameters.yml'))
            + list((HOME / 'git/tethys-repos').glob('tethys-extraction-*/*/env_data.py'))
            + list((HOME / 'git/tethys-repos').glob('tethys-extraction-*/*/process_data.py'))
            + list((HOME / 'git/forecasts-repos').glob('*/model/parameters.yml'))
            + list((HOME / 'git/forecasts-repos').glob('*/model/run_model.py'))
            + list((HOME / '.envlib').glob('*.toml')) + list((HOME / '.envlib').glob('*.yml')))


def main():
    scope = pathlib.Path(sys.argv[1])
    vals, files = set(), sources()
    for f in files:
        try:
            t = f.read_text()
        except (OSError, UnicodeDecodeError):
            continue
        vals.update(m.group(1) for m in PAT.finditer(t) if not m.group(1).startswith(('/', '<', '$', '{')))
        vals.update(DSN.findall(t))
    vals -= PUBLIC
    vals = {v for v in vals if not re.fullmatch(r'[a-z_][a-z_.()\[\]]*', v)}  # code expressions, not values
    hits = 0
    for v in vals:
        r = subprocess.run(['grep', '-rlF', v, str(scope)], capture_output=True, text=True)
        for line in r.stdout.split():
            hits += 1
            print('VALUE FOUND in', line.replace(str(scope) + '/', ''), f'(length {len(v)})')
    print(f'{len(files)} source files, {len(vals)} key-shaped values, {hits} found in the scope')
    sys.exit(1 if hits else 0)


if __name__ == '__main__':
    main()
