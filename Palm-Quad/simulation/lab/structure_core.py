"""CalculiX quadratic beams. SI throughout, stresses from independent section cuts."""
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import numpy as np

CCX=Path(os.environ.get("LOCALAPPDATA",""))/"DroneLab/solvers/calculix_2.24_4win/ccx_i4_static.exe"


def solve(data,n):
    E=float(data['E'])*1e9
    density=float(data['density'])
    ratio=float(data['ratio'])
    case,g=data['case'],data['geom']
    if not (0<E<=1e13 and 0<density<=5e4 and .001<=ratio<=.5):
        raise ValueError("invalid material or thickness")
    if case is None:
        r=np.linspace(0,.2,2*n+1)
        b=np.full_like(r,.02)
        h=np.full_like(r,.004)
        f=np.zeros_like(r)
        f[-1]=1.
        omega=0.
        exact=.2**3/(3*E*.02*.004**3/12)
    else:
        if not g['airfoil']:
            raise ValueError("airfoil missing")
        R=g['diameter']/2
        station,chord,_=np.asarray(g['stations']).T
        r=np.linspace(R*station[0],R,2*n+1)
        b=R*np.interp(r/R,station,chord)
        h=b*ratio
        f=np.interp(r,case['r'],case['normal'])
        omega=case['rpm']*math.pi/30
        exact=None
    dx=r[1]-r[0]
    weights=np.full_like(r,2.)
    weights[1::2]=4
    weights[[0,-1]]=1
    weights*=dx/3
    if case is not None:
        f*=weights
    axial_force=weights*density*b*h*omega**2*r
    area=b*h
    # Section cuts use trapezoidal integration for the distributed inertial load.
    q=density*area*omega**2*r
    axial=np.r_[np.cumsum(((q[1:]+q[:-1])*dx/2)[::-1])[::-1],0.]/area
    bend=np.array([np.dot(f[i:],r[i:]-r[i]) for i in range(len(r))])*6/(b*h**2)
    deck=['*NODE']+[f"{i+1},{x:.10g},0.,0." for i,x in enumerate(r)]
    deck+=['*MATERIAL,NAME=MAT','*ELASTIC',f'{E:.9e},0.3']
    for i in range(n):
        j=2*i+1
        deck.extend([f'*ELEMENT,TYPE=B32R,ELSET=S{i}',f'{i+1},{j},{j+1},{j+2}',
                     f'*BEAM SECTION,ELSET=S{i},MATERIAL=MAT,SECTION=RECT',
                     f'{b[j]:.10g},{h[j]:.10g}','0.,1.,0.'])
    deck+=['*NSET,NSET=LINE',','.join(map(str,range(1,min(16,len(r))+1)))]
    for start in range(17,len(r)+1,16):
        deck.append(','.join(map(str,range(start,min(start+16,len(r)+1)))))
    deck+=['*BOUNDARY','1,1,6','*STEP','*STATIC','*CLOAD']
    for j in range(1,len(r)):
        deck.extend([f'{j+1},3,{f[j]:.9e}',f'{j+1},1,{axial_force[j]:.9e}'])
    deck+=['*NODE PRINT,NSET=LINE','U','*END STEP']
    with tempfile.TemporaryDirectory() as td:
        path=Path(td)
        (path/'beam.inp').write_text('\n'.join(deck)+'\n',encoding='ascii')
        proc=subprocess.run([str(CCX),'-i','beam'],cwd=td,stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT,timeout=20,env=dict(os.environ,OMP_NUM_THREADS="1"))
        log=proc.stdout.decode(errors='replace')
        if proc.returncode or '*ERROR' in log or 'Job finished' not in log:
            raise RuntimeError(log[-850:])
        vals={}
        for line in (path/'beam.dat').read_text().splitlines():
            cols=line.split()
            if len(cols)==4 and cols[0].isdigit():
                vals[int(cols[0])]=float(cols[3])
        w=[vals[i+1] for i in range(len(r))]
        if not all(map(math.isfinite,w)):
            raise ValueError("invalid displacement")
    return dict(r=r.tolist(),w=w,axial=(axial/1e6).tolist(),bend=(bend/1e6).tolist(),exact=exact)


def analyze(data):
    t=time.perf_counter()
    small=solve(data,16)
    out=solve(data,32)
    out['delta']=abs(small['w'][-1]-out['w'][-1])/max(abs(out['w'][-1]),1e-16)
    out['seconds']=time.perf_counter()-t
    return out


if __name__=='__main__':
    print(json.dumps(analyze(json.loads(sys.stdin.buffer.read())),allow_nan=False))
