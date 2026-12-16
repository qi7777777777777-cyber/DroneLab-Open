"""Spanwise NeuralFoil tables with CCBlade BEM. Limited sections are flagged."""
import json
import math
import os
import subprocess
import sys
import time
from pathlib import Path
import numpy as np
from apc_library import ROOT
from polar_bank import make,ANGLES

MU=1.81e-5
RHO=1.225


def bracket(nodes,x):
    j=int(np.clip(np.searchsorted(nodes,x),1,len(nodes)-1))
    w=float(np.clip((x-nodes[j-1])/(nodes[j]-nodes[j-1]),0,1))
    return [(k,v) for k,v in ((j-1,1-w),(j,w)) if v>1e-10]


def blend(bank,x,re):
    data=np.zeros((2,len(ANGLES)))
    refs=[]
    for i,w in bracket(bank["r"],x):
        for j,z in bracket(np.log(bank["re"]),math.log(re)):
            p=bank["polars"][i][j]
            if len(p)<2:
                raise ValueError(f"Insufficient polar: station {i}, Re={bank['re'][j]}")
            a,l,d,confidence=np.array(p).T
            data+=w*z*np.array([np.interp(ANGLES,a,l),np.interp(ANGLES,a,d)])
            refs.append((a,confidence))
    return dict(a=ANGLES,l=data[0].tolist(),d=data[1].tolist()),refs


def prepare(m,bank,rpm,n):
    if not 100<=rpm<=20000:
        raise ValueError("rpm out of range")
    x,ch,angle=np.array(m['stations']).T
    R=m["diameter"]/2
    t=np.linspace(m['hub'],1,n+1)[1:-1]
    radius=R*t
    chord=R*np.interp(t,x,ch)
    re=RHO*(rpm*math.pi/30)*radius*chord/MU
    foils,refs=zip(*(blend(bank,s,v) for s,v in zip(t,re)))
    case=dict(rpm=float(rpm),r=radius.tolist(),c=chord.tolist(),beta=np.interp(t,x,angle).tolist(),
              rho=RHO,mu=MU,blades=m['blades'],hub=R*m['hub'],d=m['diameter'],foils=foils)
    return case,re.tolist(),refs


def analyze(model,rpms):
    start=time.perf_counter()
    bank=make(model)
    prepared=[prepare(model,bank,rpm,n) for rpm in rpms for n in (32,64)]
    raw=subprocess.run([ROOT/'julia-1.10.10/bin/julia.exe','--startup-file=no','--project='+str(ROOT/'cc'),
                        Path(__file__).with_name('multi.jl')],input=json.dumps([p[0] for p in prepared]).encode(),
                       env=dict(os.environ,JULIA_DEPOT_PATH=str(ROOT/'depot')),timeout=100,capture_output=True)
    if raw.returncode:
        raise ValueError(raw.stderr.decode(errors="replace")[:900])
    out=json.loads(raw.stdout)
    cases=[]
    for i in range(1,len(out),2):
        case,re,refs=prepared[i]
        row=out[i]
        flags=[]
        for v,a,arrays in zip(re,row['alpha'],refs,strict=True):
            reasons=[]
            if not bank['re'][0]<=v<=bank['re'][-1]:
                reasons.append('Re')
            for angles,confidence in arrays:
                if np.interp(a,angles,confidence)<.5:
                    reasons.append('low confidence')
                if not angles[0]<=a<=angles[-1]:
                    reasons.append('alpha')
                elif np.diff(angles)[max(0,np.searchsorted(angles,a)-1)]>3:
                    reasons.append('gap')
            flags.append(sorted(set(reasons)))
        row.update(radius=case['r'],re=re,rpm=case['rpm'],delta=abs(out[i-1]['T']/row['T']-1),
                   limited=sum(bool(s) for s in flags),limits=flags)
        cases.append(row)
    return dict(cases=cases,missing=bank['missing'],seconds=time.perf_counter()-start,
                model=model['sha256'],method='NeuralFoil 0.3.3 large + CCBlade 1.0.0')


if __name__=='__main__':
    print(json.dumps(analyze(**json.loads(sys.stdin.buffer.read())),allow_nan=False))
