import concurrent.futures as cf,urllib.parse as up,xml.etree.ElementTree as ET,requests
B=dict(gdc='http://hilltop.gdc.govt.nz/data.hts',mdc='http://hydro.marlborough.govt.nz/data.hts',tdc='http://envdata.tasman.govt.nz/data.hts',wcrc='https://hilltop.wcrc.govt.nz/data.hts',hrc='https://hilltopserver.horizons.govt.nz/data.hts')
def q(c,req,s,m,extra=''):
    r=requests.get(f'{B[c]}?Service=Hilltop&Request={req}&Site={up.quote(s)}&Measurement={up.quote(m)}{extra}',timeout=60); return ET.fromstring(r.content)
def ml(c,s,m):
    r=q(c,'MeasurementList',s,m); return [(d.get('Name'),d.findtext('TSType'),d.findtext('DataType'),[(x.findtext('RequestAs'),x.findtext('Item')) for x in d.findall('Measurement')][:4],len(d.findall('Measurement'))) for d in r.findall('DataSource')] or ET.tostring(r)[:160]
def gd(c,s,m,ti='P2D'):
    r=q(c,'GetData',s,m,'&TimeInterval='+up.quote(ti)); d=r.find('.//DataSource'); e=r.find('.//Data/E'); er=r.find('.//Error')
    if er is not None: return 'ERROR '+(er.text or '')[:120]
    if d is None: return ET.tostring(r)[:160]
    return dict(ds=d.get('Name'),num=d.get('NumItems'),ts=d.findtext('TSType'),items=[(i.get('ItemNumber'),i.findtext('ItemName')) for i in d.findall('ItemInfo')],first=[(x.tag,x.text) for x in e] if e is not None else None)
import json
gs=[s for s,v in json.load(open('../types/gdc.new.json'))['out'].items() for r in v if r['MeasurementName']=='Flow' and r.get('Item')!='1' and (r['To'] or '')>'2026-12-22'][:1]
jobs=dict(gdc=lambda:[('filtered list',gs,ml('gdc',gs[0],'Flow')),('data',gd('gdc',gs[0],'Flow'))],
 mdc=lambda:[('2403 filtered',ml('mdc','2403','Water Take Daily')),('2403 data',gd('mdc','2403','Water Take Daily','2015-01-01/2026-12-23')),('NoData Doctors Flow',gd('mdc','Doctors Creek at Corletts','Flow','2000-01-01/2026-12-23')),('NoData 2277 Flow',gd('mdc','2277','Flow','2000-01-01/2026-12-23'))],
 tdc=lambda:[('NoData Bubbling',gd('tdc','Waikoropupu at Bubbling Spring (new)','Flow','2000-01-01/2026-12-23')),('NoData Brook',gd('tdc','HY Brook at Larges Lane','Flow','2000-01-01/2026-12-23'))],
 wcrc=lambda:[('NoData Maruia',gd('wcrc','Maruia Rv @ Lower Maruia Br','Flow','2000-01-01/2026-12-23')),('NoData Karamea',gd('wcrc','Karamea Rv @ Gorge','Flow (encoder)','2000-01-01/2026-12-23'))],
 hrc=lambda:[('Rain6 filtered',ml('hrc','Mangahao at Kakariki','Rainfall')),('data',gd('hrc','Mangahao at Kakariki','Rainfall'))])
def run(c):
    try: return c,jobs[c]()
    except Exception as e: return c,[(type(e).__name__,str(e)[:150])]
with cf.ThreadPoolExecutor(5) as p:
    for c,r in p.map(run,jobs):
        for x in r: print(c,*x)
