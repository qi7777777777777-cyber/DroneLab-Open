"""Separate surrogate bank. No imputation of any measured or XFOIL data."""
import json
from pathlib import Path
import subprocess
from apc_library import ROOT,section

RE=[5000,10000,20000,40000,80000,160000,320000,640000]
ANGLES=list(range(-14,25))

def make(m):
    indices=sorted({min(range(len(m['stations'])),key=lambda i:abs(m['stations'][i][0]-x))
                    for x in [m['hub'],.24,.34,.50,.65,.85,.98,.99,1]})
    data=dict(coords=[section(m,i).tolist() for i in indices],angles=ANGLES,re=RE)
    raw=subprocess.run([ROOT/'nf/Scripts/python.exe',Path(__file__).with_name('nf_table.py')],
                       input=json.dumps(data).encode(),timeout=90,capture_output=True)
    if raw.returncode:
        raise ValueError(raw.stderr.decode(errors='replace')[-500:])
    return dict(r=[m['stations'][i][0] for i in indices],re=RE,
                polars=json.loads(raw.stdout),missing=0)
