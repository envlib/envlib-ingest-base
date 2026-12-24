"""Hours after a logging change until runner.fit_alarm first fires: 6-h hourly runs against the 7-day daily run (every deep hour offset tried)."""
import types
import numpy as np
from envlib_ingest_base import runner
H=np.timedelta64(1,'h'); C=np.datetime64('2026-12-10T00:00','us')
def log(a,b,s): return np.arange(a,b,np.timedelta64(s,'s')).astype('datetime64[us]')
def cfg(stat,ev,freq):
    d={'series':'x','metadata':{'aggregation_statistic':stat,'frequency_interval':freq},'stations':{'R':{}}}
    if ev: d['max_gap']=freq
    s={'x':{'statistic':stat,**({'logging':'events','max_gap':'3h'} if ev else {})}}
    return types.SimpleNamespace(SERIES=s,DATASETS={'d':d},SLOTS={},LEAD_HOURS=3),d
def first(conf,d,t,win,step,off):
    for k in range(off,24*9,step):
        now=C+k*H; lo=now-(win+3)*H; s=(t>=lo)&(t<=now)
        if runner.fit_alarm(conf,d,'R',t[s],np.zeros(s.sum()),lo): return k
    return None
for label,stat,ev,freq,a,b in [('mean 10min, 5 -> 15 min','mean',0,'10min',300,900),('mean 15min, 5 -> 30 min','mean',0,'15min',300,1800),('mean 15min, 5 min -> 1 h','mean',0,'15min',300,3600),
  ('mean 15min, 15 -> 30 min','mean',0,'15min',900,1800),('slot sum 10min, 5 -> 15 min','sum',0,'10min',300,900),('event sum 10min, heartbeat 5 min -> 1 h','sum',1,'10min',300,3600)]:
    t=np.concatenate([log(C-9*24*H,C,a),log(C,C+10*24*H,b)]); conf,d=cfg(stat,ev,freq)
    hourly=first(conf,d,t,6,1,1); deep=[first(conf,d,t,168,24,o) for o in range(1,25)]
    print(f'{label:42s} hourly {hourly} h   daily {min(deep)}-{max(deep)} h')
