"""Independent standard-beam and constant chord checks with native ccx."""
import math
import numpy as np
from structure_core import analyze, solve

s=dict(E=70,density=2700,ratio=.12,case=None,geom=None)
ref=.2**3/(3*70e9*(.02*.004**3/12))
a=analyze(s)
assert abs(a["w"][-1]/ref-1)<.02 and a["delta"]<.02
assert abs(a["bend"][0]-3.75)<1e-8 and max(a["axial"])==0
assert abs(solve(dict(s,E=140),32)["w"][-1]/a["w"][-1]-.5)<1e-4
g=dict(diameter=.4,stations=[[.2,.1,30],[1,.1,10]],airfoil="NACA0012")
case=dict(rpm=2000,r=[.04,.2],normal=[10,10])
s.update(geom=g,case=case)
b=analyze(s)
axial=2700*(2000*math.pi/30)**2*(.2**2-.04**2)/2/1e6
np.testing.assert_allclose([b["axial"][0],b["bend"][0]],[axial,10*.16**2/2*6/(.02*.0024**2)/1e6])
try:
    solve(dict(s,geom=dict(g,airfoil="")),16)
except ValueError:
    pass
else:
    raise AssertionError("missing airfoil")
print("OK",ref,a["w"][-1],a["delta"],b["delta"])
