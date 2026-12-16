"""Optional solver integration test, using the installed isolated Julia environment."""
from pathlib import Path
import os, json, sys, subprocess
import numpy as np
from widgets.aero import DEFAULT_POLAR, ROOT, polar_rows


def run(g, rpm):
    payload = dict(geom=g, polar=DEFAULT_POLAR, rho=1.225, rpms=rpm, n=32)
    response = subprocess.check_output(
        [ROOT/"julia-1.10.10/bin/julia.exe", "--startup-file=no", "--project="+str(ROOT/"cc"),
         Path(__file__).with_name("aero.jl")], input=json.dumps(payload).encode(),
        env=dict(os.environ, JULIA_DEPOT_PATH=str(ROOT/"depot")), timeout=90)
    data = json.loads(response)
    for c, coarse in zip(data["cases"], data["coarse"], strict=True):
        r = np.asarray(c["r"])
        force = g["blades"] * np.trapezoid(c["normal"],r)
        torque = g["blades"] * np.trapezoid(r*c["tangent"],r)
        np.testing.assert_allclose([force,torque,torque*c["rpm"]*np.pi/30],[c["T"],c["Q"],c["P"]])
        assert force>0 and torque>0 and abs(coarse/force-1)<.02
    return data["cases"]


if __name__ == "__main__":
    try:
        polar_rows("-1 0 0\n0 nan 0\n1 0 0")
    except ValueError:
        pass
    else:
        raise AssertionError("invalid polar accepted")
    if len(sys.argv)==3:
        geom=np.loadtxt(sys.argv[1],skiprows=1)
        table=np.loadtxt(sys.argv[2],skiprows=1)
        cases=run(dict(diameter=.254,blades=2,stations=geom.tolist()),table[:,0].tolist())
        errors=[]
        for c,(rpm,ct,cp) in zip(cases,table,strict=True):
            t=ct*1.225*(rpm/60)**2*.254**4
            p=cp*1.225*(rpm/60)**3*.254**5
            errors.append([100*(c['T']/t-1),100*(c['P']/p-1)])
            print(rpm,*errors[-1])
        print("MAPE %",np.mean(np.abs(errors),axis=0))
    else:
        run(dict(diameter=.254,blades=2,stations=[[.2,.1,32],[.6,.13,18],[1.,.06,11]]),[4000])
    print("OK")
