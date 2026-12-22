"""ThinSOS 0.1.2 parsing under the toolkit's pandas, offline: real response shapes (ORC, 2026-12-21), no requests."""
import sys, warnings, json
sys.path.insert(0, '/home/mike/git/ThinSOS')
warnings.simplefilter('always')
import pandas as pd, urllib3
from thinsos import core
print('pandas', pd.__version__, 'urllib3', urllib3.__version__)

foi = {"identifier": "EM131", "name": "Kakanui at Clifton Falls Bridge (EM131)",
       "geometry": {"type": "Point", "coordinates": [-45.0317916896325, 170.752200506484]}}
bulk = {"type": "OM_Measurement", "procedure": "Environmental_Monitoring", "observableProperty": "Discharge",
        "featureOfInterest": foi, "phenomenonTime": ["2026-12-20T00:00:00.000Z", "2026-12-20T00:10:00.000Z"],
        "resultTime": "2026-12-20T21:18:23.660Z",
        "result": {"fields": [{"name": "phenomenonTime", "type": "time"}, {"name": "Discharge", "type": "quantity", "uom": "m^3/s"}],
                   "values": [["2026-12-20T00:00:00.000Z", 0.644], ["2026-12-20T00:05:00.000Z", "EMPTY"], ["2026-12-20T00:10:00.000Z", 0.65]]}}
single = {"type": "OM_Measurement", "procedure": "Environmental_Monitoring", "observableProperty": "Discharge",
          "featureOfInterest": foi, "phenomenonTime": "2026-12-20T00:00:00.000Z",
          "resultTime": "2026-12-20T21:18:19.511Z", "result": {"uom": "m^3/s", "value": 0.644}}

print('\n-- foi_parse:', core.foi_parse(foi))
for name, obs in (('bulk', [bulk]), ('single', [single])):
    df = core.obs_process(obs)
    print(f'\n-- obs_process {name}: columns {list(df.columns)}')
    print(df[[c for c in ('phenomenonTime', 'resultTime', 'result', 'uom') if c in df]].to_string())
    print('dtypes', dict(df.dtypes.astype(str)))

# get_observation's long-window branch (date_range freq='60M'), run alone
try:
    print('\n-- date_range 60M:', len(pd.date_range('2000-01-01', '2026-01-01', freq='60M')))
except Exception as e:
    print('\n-- date_range 60M FAILS:', type(e).__name__, e)

# the request body SOSish.filters builds from a naive and a Z string
s = object.__new__(core.SOSish)
s.body_base = {"service": "SOS", "version": "2.0.0"}
s.data_availability = pd.DataFrame({'offering': ['Discharge.Master@EM131']})
s.request = 'GetObservation'
for a in ('2026-12-20 00:00:00', '2026-12-20T00:00:00Z'):
    print('\n-- filters from', repr(a), '->', s.filters('Discharge.Master@EM131', a, '2026-12-20 01:00:00')['temporalFilter'])
r = urllib3.PoolManager().request  # does HTTPResponse have .json()?
print('\nHTTPResponse.json exists:', hasattr(urllib3.response.HTTPResponse, 'json'))
