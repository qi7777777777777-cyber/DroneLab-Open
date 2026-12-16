"""Independent dimensional audit from UIUC original text and torque."""
import math,json,statistics,hashlib
from collections import Counter
from apc_library import ROOT

groups=json.loads((ROOT/'tunnel.json').read_text())['groups']
assert len({(g['model'],g['geometry']) for g in groups})==len(groups)==6
for g in groups:
    prefix='apcsf_'+g['model'][:-2]
    f,=ROOT.glob(prefix+'_static_*.txt')
    assert hashlib.sha256(f.read_bytes()).hexdigest()==g['static']
    lines=f.read_text().strip().splitlines()
    assert lines[0].split()==['RPM','CT','CP']
    d=int(prefix.split('_')[1].split('x')[0])*0.0254
    et,ep=[],[]
    reasons=Counter()
    for raw,c in zip(lines[1:],g['rows'],strict=True):
        r,t,p=map(float,raw.split())
        assert [r,t,p]==[c['rpm'],c['ct'],c['cp']]
        force=1.225*d**4*(r/60)**2
        torque=force*d/(2*math.pi)
        et.append(100*abs(c['T']-force*t)/(force*t))
        ep.append(100*abs(c['Q']-torque*p)/(torque*p))
        assert math.isclose(c['predCT'],c['T']/force) and math.isclose(c['predCP'],c['Q']/torque)
        assert len(c['limits'])==63 and c['grid']<2
        reasons.update(z for a in c['limits'] for z in a)
    print(prefix,g['geometry'],len(et),round(max(et),2),round(max(ep),2),reasons)
    assert math.isclose(statistics.mean(et),g['mapeT']) and math.isclose(statistics.mean(ep),g['mapeP'])
    if g['geometry']=='UIUC':
        assert statistics.mean(et)<10 and statistics.mean(ep)<15
