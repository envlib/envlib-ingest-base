"""Finding 4: is the configured row the same in a filtered MeasurementList (what the hourly run asks for) as in the full one? 6 sites per name set, one request at a time per server."""
import os,sys,json,logging,concurrent.futures as cf; sys.dont_write_bytecode=True; sys.path.insert(0,os.path.expanduser('~/git/hilltop-py'))
from hilltoppy import web_service as ws
exec(open('../types/names.py').read())
B=dict(gdc='http://hilltop.gdc.govt.nz/',gwrc='https://hilltop.gw.govt.nz/',tdc='http://envdata.tasman.govt.nz/',trc='https://extranet.trc.govt.nz/getdata/',es='http://odp.es.govt.nz/',wcrc='https://hilltop.wcrc.govt.nz/',mdc='http://hydro.marlborough.govt.nz/')
def go(c):
    st=json.load(open(f'../types/{c}/sites.json')); n=same=0; sizes=[]; bad=[]
    for m in N[c][:4]:
        ss=[s for s,ms in st.items() if m in ms]
        for s in ss[::max(1,len(ss)//(2 if c=='mdc' else 4))][:2 if c=='mdc' else 4]:
            try: a,b=(ws.measurement_list(B[c],'data.hts',s,measurement=x,timeout=60) for x in(m,None))
            except Exception as e: bad.append((s,m,str(e)[:60])); continue
            f=lambda d:[{k:str(v) for k,v in r.items() if v==v and k!='To'} for r in d.to_dict('records') if r['MeasurementName'].lower()==m.lower()]
            n+=1; same+=f(a)==f(b); sizes.append((len(a),len(b)))
            if f(a)!=f(b): bad.append((s,m,f(a),f(b)))
    return c,'lists compared',n,'configured row same',same,'| rows filtered vs full',sizes[:5],bad[:2]
with cf.ThreadPoolExecutor(7) as p:
    for r in p.map(go,B): print(*r)
