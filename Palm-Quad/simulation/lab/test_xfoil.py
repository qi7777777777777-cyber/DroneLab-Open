import numpy as np
from apc_library import catalog
from xfoil_core import analyze

ref=analyze(None,0,200000,[-2,0,2])
assert not ref['missing']
np.testing.assert_allclose(ref['polar'],[[-2,-.3084,.01066],[0,0,.0102],[2,.3084,.01066]],atol=.0002)
m=next(v for v in catalog() if v['model']=='10x4.7SF')
xs=list(range(-4,9))
r=analyze(m,30,50000,xs)
observed=[row[0] for row in r["polar"]]
assert sorted(observed+r["missing"])==xs and all(row[2]>0 for row in r["polar"])
print('NACA symmetric reference passed; APC',len(observed),'of',len(xs),'missing',r['missing'])
