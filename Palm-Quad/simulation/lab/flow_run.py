"""Isolated Windows runner for BYU FLOW Lab's rotorhover example."""
import ctypes as ct
import hashlib
import json
import os
import subprocess
import tempfile
from pathlib import Path
import time
from apc_library import ROOT

FLOW=ROOT/'flow'
SCRIPT=FLOW/'FLOWUnsteady/examples/rotorhover/rotorhover.jl'
REVISION='66d986673b5fce034d594127fa3b41c4dbd58e9b'
DIGEST='7fd3bd7e1838e79472816ca1fc0addf48434a7c4956d204dcfa9a5ff4a18e36a'


def job():
    # Win64 JOBOBJECT_EXTENDED_LIMIT_INFORMATION. Closing worker kills descendants.
    if ct.sizeof(ct.c_void_p)!=8:
        raise RuntimeError("Requires 64-bit Windows")
    k=ct.WinDLL('kernel32',use_last_error=True)
    k.CreateJobObjectW.restype=ct.c_void_p
    h=ct.c_void_p(k.CreateJobObjectW(None,None))
    data=ct.create_string_buffer(144)
    ct.c_uint32.from_buffer(data,16).value=0x2000
    if not h or not k.SetInformationJobObject(h,9,data,len(data)) or not k.AssignProcessToJobObject(h,ct.c_void_p(-1)):
        raise ct.WinError(ct.get_last_error())
    def peak():
        if not k.QueryInformationJobObject(h,9,data,len(data),None):
            raise ct.WinError(ct.get_last_error())
        return ct.c_size_t.from_buffer(data,136).value/1048576
    return peak


def run():
    peak=job()
    raw=SCRIPT.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=DIGEST:
        raise ValueError('Unverified rotorhover.jl')
    src=raw.decode()
    for old,new in [('paraview        = true','paraview = false'),('nrevs           = 10','nrevs = 1'),
                    ('plot_disc=true','plot_disc=false'),('save_wopwopin=true','save_wopwopin=false')]:
        if src.count(old)!=1:
            raise ValueError(old)
        src=src.replace(old,new)
    folder=FLOW/'runs'
    folder.mkdir(exist_ok=True)
    work=Path(tempfile.mkdtemp(dir=folder,prefix='case-'))
    script=work/'case.jl'
    script.write_bytes(src.encode())
    env=dict(os.environ,JULIA_DEPOT_PATH=str(ROOT/'depot'),PYTHON=str(ROOT/'nf/Scripts/python.exe'),
             MPLBACKEND='Agg',JULIA_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1',JULIA_NUM_PRECOMPILE_TASKS='2')
    start=time.perf_counter()
    log=work/'run.log'
    with log.open('wb') as f:
        code=subprocess.call([ROOT/'julia-1.10.10/bin/julia.exe','--startup-file=no','--project='+str(FLOW),script],
                             cwd=work,env=env,timeout=1170,stdout=f,stderr=f,stdin=subprocess.DEVNULL)
    elapsed=time.perf_counter()-start
    result=work/'rotorhover-example'
    files=list(result.glob('*_pfield.*.h5'))
    if code or len(files)!=37 or any(p.stat().st_size==0 for p in files):
        raise RuntimeError(f'FLOW exit={code}, check {log}')
    report=dict(example='DJI 9443 · 5400 RPM',steps=36,frames=len(files),seconds=elapsed,
                memory_mb=peak(),path=str(result),revision=REVISION)
    (work/'report.json').write_text(json.dumps(report))
    return report

if __name__=='__main__':
    print(json.dumps(run()))
