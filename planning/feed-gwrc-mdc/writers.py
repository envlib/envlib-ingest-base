"""Active datasets and schedules of every tethys writer of gwrc-env (no secret value printed)."""
import pathlib
import sys

import yaml

ROOT = pathlib.Path('~/git/tethys-repos').expanduser()
CONFIGS = [
    'tethys-extraction-gwrc/env-raw',
    'tethys-extraction-gwrc/env-qa',
    'tethys-extraction-mdc/env-raw',
    'tethys-web-service/env-raw',
]


def main():
    for d in CONFIGS:
        p = ROOT / d / 'parameters.yml'
        cfg = yaml.safe_load(p.read_text())
        src = cfg['source']
        print(f'===== {d}: version_date {src.get("results_version")}; top keys {sorted(cfg)}')
        for k in ('bucket',):
            for sect in cfg.values():
                if isinstance(sect, dict) and k in sect:
                    print(f'  bucket: {sect[k]}')
        for meas, dss in (src.get('datasets') or {}).items():
            for ds in dss or []:
                print(f'  {meas!r}: {ds["parameter"]} {ds["product_code"]} {ds["frequency_interval"]} '
                      f'{ds["aggregation_statistic"]} owner={ds["owner"]}')
        for extra in ('last_value', 'stations', 'sites'):
            if extra in src:
                print(f'  {extra}: {src[extra]}')
        sw = ROOT / d / 'docker-swarm.yml'
        if sw.exists():
            for line in sw.read_text().splitlines():
                if any(s in line for s in ('schedule', 'command', 'image:', 'timeout')):
                    print('  swarm:', line.strip())


if __name__ == '__main__':
    sys.exit(main())
