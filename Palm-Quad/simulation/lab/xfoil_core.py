"""Headless XFOIL 6.99 adapter. Only successfully saved polar rows are returned."""
import hashlib
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import numpy as np
from apc_library import ROOT,section

EXE=ROOT/'xfoil.exe'
SHA='c17342f84ae260c2b11a74cd0e2fb8189a5f8954c6bb7a8467a0f27055c7faea'


def solve(coords,re,angles):
    if not 1000<=re<=5e6 or not (0<len(angles)<=121) or any(not -45<=a<=45 for a in angles):
        raise ValueError("invalid Re or angle")
    if hashlib.sha256(EXE.read_bytes()).hexdigest()!=SHA:
        raise ValueError("XFOIL executable hash mismatch")
    with tempfile.TemporaryDirectory() as td:
        path=Path(td)
        if coords is None:
            load="NACA 0012"
        else:
            np.savetxt(path/'foil.dat',coords,fmt='%.9f',header="DroneLab",comments="")
            load="LOAD foil.dat"
        requested=set(map(float,angles))
        sweep=sorted(a for a in requested if a>=0)+sorted((a for a in requested if a<0),reverse=True)
        commands=['PLOP','G','',load,'PANE','PSAV shape.dat','OPER',f'VISC {re:.3f}',
                  'ITER 160','PACC','polar.dat','']+[f'ALFA {a:.3f}' for a in sweep]+['PACC','','QUIT','']
        res=subprocess.run([EXE],input='\n'.join(commands).encode("ascii"),cwd=td,timeout=42,
                           capture_output=True,creationflags=0x08000000)
        if res.returncode or not (path/'polar.dat').exists():
            raise ValueError("XFOIL failed: "+res.stdout[-160:].decode(errors='replace'))
        rows=[]
        for line in (path/'polar.dat').read_text().splitlines():
            try:
                a,cl,cd=map(float,line.split()[:3])
            except ValueError:
                continue
            if a in requested and cd>0 and all(map(math.isfinite,(cl,cd))):
                rows.append([a,cl,cd])
                requested.remove(a)
        return dict(coords=np.loadtxt(path/'shape.dat').tolist(),polar=sorted(rows),missing=sorted(requested),
                    version="XFOIL 6.99",re=re,sha256=SHA)


def analyze(model,i,re,angles):
    start=time.perf_counter()
    coords=section(model,i) if model else None
    result=solve(coords,re,angles)
    result['seconds']=time.perf_counter()-start
    return result


if __name__=='__main__':
    print(json.dumps(analyze(**json.loads(sys.stdin.buffer.read())),allow_nan=False))
