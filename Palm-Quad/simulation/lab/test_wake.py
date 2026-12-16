"""Closed-form on-axis velocity, far-field limit, convergence and bounds."""
import numpy as np
from wake_core import ring,analyze,history

z=np.array([0.,.1,1.,5.])
np.testing.assert_allclose(ring(z,np.zeros(1),96,core=0)[:,0],.92**2/(2*(.92**2+z*z)**1.5))
assert max(abs(history(100,8,6)))<1e-5
for spacing in [1.05,1.2,2.,4.]:
    x=analyze(.254,2.,spacing,1.225)
    np.testing.assert_allclose(np.mean(x["force"]),x["mean"])
    assert max(x['dt_error'],x['grid_error'])<.05
    assert np.isfinite(x["velocity"]).all() and min(x["force"])>0
    print(spacing,*(x[k] for k in ("mean","long_mean","dt_error","grid_error")))
try:
    analyze(.254,2.,.9,1.225)
except ValueError:
    pass
else:
    raise AssertionError("overlap")
