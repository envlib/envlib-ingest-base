"""For 62 min, every 3 min: ECan's site list (2 requests); saves each site's newest reading time."""
import os,sys,time; R=os.path.expanduser('~/git/envlib-repos/ingest/envlib-ingest-ecan-env'); sys.path[:0]=[R+'/raw',R]
import pandas as pd, config, source
end=time.time()+62*60
while time.time()<end:
    now=pd.Timestamp.now('UTC').tz_localize(None)
    try:
        d=pd.concat([source._get_csv(config.WATER_SUMMARY.format(area=a)) for a in ('NORTH','SOUTH')]); d=d[d.SiteOwner.str.upper()=='ECAN']
        pd.DataFrame({'at':now,'ref':d.site_no,'last':pd.to_datetime(d['Last Sample'],format=config.DATETIME_FORMAT)-pd.Timedelta(hours=12),'flow':pd.to_numeric(d.Flow,errors='coerce').notna()}).to_csv('arrive2.csv',mode='a',header=not os.path.exists('arrive2.csv'),index=False)
    except Exception as e: print(f'{now:%H:%M} failed {str(e)[:80]}',flush=True)
    time.sleep(180)
