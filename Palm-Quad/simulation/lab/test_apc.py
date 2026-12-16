from apc_library import ROOT, parse, section
import numpy as np

for name in ('10x47SF','10x7SF'):
    raw=(ROOT/(name+'-PERF.PE0')).read_bytes()
    m=parse(raw)
    lines=raw.decode().splitlines()
    data=np.array([list(map(float,row.split())) for row in lines if len(row.split())==14 and row.strip()[0].isdigit()])
    assert len(data)==51 and m['diameter']==.254 and m['blades']==2
    assert np.allclose(m["transition"],[.98,1]) and m["foils"]==["E63","APC12"]
    r,c,b=np.array(m["stations"]).T
    np.testing.assert_allclose([127*r,127*c,b],[25.4*data[:,0],25.4*data[:,1],data[:,8]],rtol=1e-10)
    for i in (10,25,47,50):
        y=section(m,i)[:,1]
        assert abs(max(y[80::-1]-y[80:])-data[i,7])<1e-9
    for broken in (raw.replace(b"(IN)",b"(MM)"),raw.replace(b"BLADES:",b"OTHER:")):
        try: parse(broken)
        except ValueError: pass
        else: raise AssertionError
    print(name,m['sha256'])
