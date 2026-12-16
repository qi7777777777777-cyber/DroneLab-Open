"""Compare OpenVSP design curves after a .vsp3 save/reload in a disposable process."""
import pathlib, os, sys, json
root=pathlib.Path(os.environ['LOCALAPPDATA'])/'DroneLab'/'solvers'/'OpenVSP-3.57.1-win64'
dll=os.add_dll_directory(str(root))
sys.path.insert(0,str(root/'python/openvsp/openvsp'))
import vsp as v
def check(d, count, stations, dest):
    v.ClearVSPModel()
    p=v.AddGeom('PROP')
    r,c,b=map(list,zip(*stations))
    v.SetParmVal(p,"Diameter","Design",d)
    v.SetParmVal(p,"NumBlade","Design",count)
    xs=v.GetXSec(v.GetXSecSurf(p,0),0)
    v.SetParmVal(v.GetXSecParm(xs,"RadiusFrac"),r[0])
    v.Update()
    v.SetPCurve(p,v.PROP_CHORD,r,c,v.LINEAR)
    v.SetPCurve(p,v.PROP_TWIST,r,b,v.LINEAR)
    for k in range(1,len(r)):
        if r[k]>=.75:
            beta=b[k-1]+(b[k]-b[k-1])*(.75-r[k-1])/(r[k]-r[k-1])
            v.SetParmVal(p,"Beta34","Design",beta)
            break
    v.Update()
    v.WriteVSPFile(str(dest))
    v.ClearVSPModel()
    v.ReadVSPFile(str(dest))
    v.Update()
    p=v.FindGeoms()[0]
    return [v.GetParmVal(p,"Diameter","Design"),v.GetParmVal(p,"NumBlade","Design"),v.PCurveGetTVec(p,v.PROP_CHORD),v.PCurveGetValVec(p,v.PROP_CHORD),v.PCurveGetValVec(p,v.PROP_TWIST),v.GetParmVal(p,"Feather","Design")]

if __name__ == "__main__":
    import math, tempfile
    g=json.loads(sys.stdin.buffer.read())
    with tempfile.TemporaryDirectory(dir=root.parent) as td:
        d,n,r,c,b,feather=check(g["diameter"],g["blades"],g["stations"],pathlib.Path(td)/"case.vsp3")
        if not math.isclose(n,g["blades"]) or len(r)!=len(g["stations"]):
            raise ValueError("OpenVSP changed station or blade count")
        relative=abs(d/g["diameter"]-1)
        twist=0
        for i,(ri,ci,bi) in enumerate(g["stations"]):
            relative=max(relative,abs(d*r[i]/(ri*g["diameter"])-1),abs(d*c[i]/(ci*g["diameter"])-1))
            twist=max(twist,abs(b[i]+feather-bi))
        print(json.dumps(dict(version=v.GetVSPVersion(),stations=len(r),relative=relative,twist=twist,ok=relative<=0.001 and twist<=0.1),allow_nan=False))
