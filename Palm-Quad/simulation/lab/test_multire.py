"""Offline acceptance with installed local solver data."""
from apc_library import catalog
from multire import analyze,blend,prepare,MU,RHO
from polar_bank import ANGLES
import numpy as np

def check():
    m=next(q for q in catalog() if q['model']=='10x4.7SF')
    polars=[[[[a,i+2*j+a,.02,.9] for a in ANGLES] for j in range(2)] for i in range(2)]
    bank=dict(r=[0,1],re=[10000,40000],polars=polars)
    for r,re,offset in [(0,10000,0),(1,40000,3),(.5,20000,1.5)]:
        np.testing.assert_allclose(blend(bank,r,re)[0]['l'],np.add(ANGLES,offset))
    k,re,_=prepare(m,bank,3000,64)
    np.testing.assert_allclose(re,RHO*100*np.pi*np.array(k['r'])*k['c']/MU)
    for c in analyze(m,[300,3000,4500,6000])['cases']:
        r=np.r_[k['hub'],c['radius'],k['d']/2]
        def integ(y):
            return sum((y[1:]+y[:-1])*np.diff(r))*m['blades']/2
        t=integ(np.r_[0,c['normal'],0])
        q=integ(np.r_[0,c['tangent'],0]*r)
        np.testing.assert_allclose([t,q,q*c['rpm']*np.pi/30],[c['T'],c['Q'],c['P']],rtol=1e-9)
        if c['rpm']==300:
            assert c['limited']>0
        else:
            assert c['delta']<.02
        print(c['rpm'],c['delta'],c['limited'])

if __name__=='__main__':
    check()
