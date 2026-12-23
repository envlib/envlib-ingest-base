import json,collections
C=json.load(open('census.json')); S,L=C['sites'],C['lists']; T=json.load(open('tethys_stations.json'))
act={m:{n:d for n,v in L.items() for d in v if any(q==m for q,_ in d['m']) and d['to']>='2026-11-23'} for m in('Flow','Stage','Rainfall','Rainfall [Rainfall]')}
OPEN=lambda n:S[n].get('RecordingAuthority1')=='MWRC' and S[n].get('DataLicense')=='CC BY 4.0'
for m,k in(('Flow','streamflow/raw_data'),('Stage','gage_height/raw_data'),('Rainfall','precipitation/raw_data')):
    t={r[0] for r in T[k]}; own={n for n in act[m] if OPEN(n)}
    print('##',m,'active',len(act[m]),'MWRC+CC BY',len(own),'| tethys',len(t),'kept',len(t&own),'\n  tethys lost:',[(n,S.get(n,{}).get('RecordingAuthority1'),S.get(n,{}).get('DataLicense'),'active' if n in act[m] else 'inactive/other name') for n in sorted(t-own)],'\n  new vs tethys:',len(own-t),sorted(own-t))
    print('  other active:',[(n,S[n].get('RecordingAuthority1'),S[n].get('DataLicense')) for n in sorted(set(act[m])-own)])
f,s=set(act['Flow']),set(act['Stage']); print('flow without stage',sorted(f-s))
print('rain both names',sorted(set(act['Rainfall'])&set(act['Rainfall [Rainfall]'])))
