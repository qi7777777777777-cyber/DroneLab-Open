"""Audit the latest completed V2.5 single-rotor run against its own raw monitor."""
from flow_run import FLOW
import h5py,numpy as np,json
report=max((FLOW/'runs').glob('*/report.json'),key=lambda f:f.stat().st_mtime)
folder=report.parent/'rotorhover-example'
files=sorted(folder.glob('*_pfield.*.h5'),key=lambda p:int(p.name.split('.')[-2]))
data=json.loads(report.read_text())
csv=np.loadtxt(next(folder.glob('*_convergence.csv')),skiprows=1,delimiter=',')
assert len(files)==len(csv)==data['frames']==37
assert np.isfinite(csv).all()
for i,f in enumerate(files):
    deg,t,dt,rpm=csv[i,:4]
    np.testing.assert_allclose([deg,t,dt,rpm],[10*i,i/3240,1/3240,5400],atol=1e-12)
    with h5py.File(f) as h:
        assert h['nt'][()]==h['t'][()]==i
        n=h['np'][()]
        x,g=h['X'][:],h['Gamma'][:]
        assert x.shape==g.shape==(n,3) and np.isfinite([x,g]).all()
        if not i:
            assert n==1 and not x.any() and not g.any()
        else:
            assert n>1 and g.any()
print(len(files),n,t,x.min(axis=0),x.max(axis=0))
