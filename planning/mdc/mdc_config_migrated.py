"""MDC's config moved onto the toolkit's helpers (a scratch check of plan mdc-gaps-plan-1, step 5; the real repo moves
after the release)."""

import stations
from envlib_ingest_base import hilltop, hilltop_council

BASE_URL = 'http://hydro.marlborough.govt.nz/'
HTS = 'data.hts'
UTC_OFFSET = '+12:00'

usable = hilltop.site_rule(
    authorities=('MDC', 'MDC-ESM'),
    unattributed=('12829', '12830'),
    excluded=('12881',),
    name_patterns=(r'^\d+ |\bWell\b', r'^Lake '),
)

SERIES = {
    'flow': {'measurement': 'Flow', 'variable': 'streamflow', 'statistic': 'point', 'units': 'm3/sec',
             'site_factors': {'9': 0.001}},
    'stage': {'measurement': 'Stage', 'variable': 'gage_height', 'statistic': 'point', 'units': 'mm'},
    'rain': {'measurement': 'Rainfall', 'variable': 'precipitation', 'statistic': 'sum', 'units': 'mm',
             'logging': 'events', 'max_gap': '2h'},
}

CACHE_DIR = '~/data/hilltop-cache'
MEMBER_TOML = '~/.envlib/mdc.toml'

DATASETS = hilltop_council.datasets(
    owner='mdc', abbrev='MDC', council='Marlborough District Council', region='Marlborough',
    attribution='Data licenced by Marlborough District Council (CC-BY-4.0).', interval='10min',
    subhourly=('streamflow', 'gage_height'), stations=stations,
    encodings={'gage_height': {'precision': 3, 'min_value': -5.0, 'max_value': 100.0}},
)
SLOTS = stations.SLOTS
HISTORY_START = getattr(stations, 'HISTORY_START', None)  # None until `stations` has run

UPDATE_HOURS = 6
DEEP_DAYS = 7
DEEP_UTC_HOUR = 13
LEAD_HOURS = 2
HORIZON_MARGIN_HOURS = 24
LOCK_LEASE = 1500
