"""Static UIUC volume 1 vs frozen V2.3. No calibration."""
import hashlib
import json
import numpy as np
from apc_library import ROOT,catalog
from multire import analyze,RHO

SERIES={'9x4.7SF':'kt1032','10x4.7SF':'kt0835','10x7SF':'kt0827'}

def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def matched(m):
    u=np.loadtxt(ROOT/('apcsf_'+m['model'][:-2]+'_geom.txt'),skiprows=1)
    if not np.isfinite(u).all() or np.any(np.diff(u[:,0])<=0) or u[0,0]>m['hub'] or u[-1,0]!=1:
        raise ValueError('Invalid UIUC geometry')
    x,c,b=np.array(m['stations']).T
    return dict(m,stations=np.c_[x,np.interp(x,u[:,0],u[:,1]),np.interp(x,u[:,0],u[:,2])].tolist())

def compare(m):
    model=m['model']
    base='apcsf_'+model[:-2]
    file=ROOT/(base+'_static_'+SERIES[model]+'.txt')
    geom=ROOT/(base+'_geom.txt')
    r,t,p=np.loadtxt(file,skiprows=1).T
    if not np.all(np.isfinite([r,t,p])) or np.min([r,t,p])<=0:
        raise ValueError('Invalid UIUC data')
    for name,q in [('UIUC',matched(m)),('APC',m)]:
        sim=analyze(q,r)
        rows=[]
        for c,rpm,ct,cp in zip(sim['cases'],r,t,p,strict=True):
            assert rpm==c['rpm']
            n=rpm/60
            d=q['diameter']
            rows.append(dict(rpm=rpm,ct=ct,cp=cp,predCT=c['T']/(RHO*n**2*d**4),
                             predCP=c['P']/(RHO*n**3*d**5),limited=c['limited'],
                             grid=c['delta']*100,T=c['T'],Q=c['Q'],P=c['P'],limits=c['limits']))
        def mape(k):
            return 100*np.mean([abs(a['pred'+k.upper()]/a[k]-1) for a in rows])
        yield dict(model=model,geometry=name,holdout=model=='9x4.7SF',mapeT=mape('ct'),mapeP=mape('cp'),
                   rows=rows,static=digest(file),geom=digest(geom),apc=m['sha256'],method=sim['method'])

if __name__=='__main__':
    target=ROOT/'tunnel.json'
    groups=[]
    for model in SERIES:
        m,=[q for q in catalog() if q['model']==model]
        for g in compare(m):
            a=g['rows']
            print(model,g['geometry'],len(a),g['mapeT'],g['mapeP'],max(u['grid'] for u in a),
                  sum(u['limited'] for u in a),flush=True)
            groups.append(g)
    tmp=target.with_suffix('.tmp')
    tmp.write_text(json.dumps(dict(groups=groups),allow_nan=False))
    tmp.replace(target)
