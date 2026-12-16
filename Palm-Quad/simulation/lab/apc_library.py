"""APC PE0 SI import. Only local files are used at runtime."""
import hashlib
import math
import os
from pathlib import Path
import re
import numpy as np

ROOT=Path(os.getenv("LOCALAPPDATA",Path.home()))/"DroneLab"/"solvers"


def parse(raw):
    text=raw.decode("utf-8-sig",errors="replace")
    lines=text.strip().splitlines()
    if not lines or not re.match(r"^\s*[0-9.]+[xX][0-9.]+",lines[0]):
        raise ValueError("缺少 APC 型号")
    model=lines[0].split()[0]
    def field(key):
        vals=re.findall(r"^\s*"+key+r":\s*([0-9.]+)",text,re.M)
        if len(vals)!=1: raise ValueError("缺失或重复 "+key)
        return float(vals[0])
    radius,hub,count=map(field,["RADIUS","HUBTRA","BLADES"])
    if not (0<hub<radius<500 and 1<=count<=12 and count.is_integer()):
        raise ValueError("半径、轮毂或叶数无效")
    foils=re.findall(r"^\s*AIRFOIL[12]:\s*[0-9.]+,\s*([\w.-]+)",text,re.M)
    transition=[field('AIRFOIL'+i)/radius for i in '12']
    if len(foils)!=2 or not 0<=transition[0]<=transition[1]<=1:
        raise ValueError("翼型过渡无效")
    headers=[i for i,l in enumerate(lines) if l.strip().startswith('STATION')]
    if len(headers)!=1 or lines[headers[0]].split()[7:9]!=['THICKNESS','TWIST'] or '(IN)' not in lines[headers[0]+1]:
        raise ValueError("仅支持 14 列英寸 PE0")
    rows=[]
    for line in lines[headers[0]+2:]:
        if not line.strip(): continue
        if line.strip().startswith('RADIUS:'): break
        a=list(map(float,line.split()))
        if len(a)!=14 or not all(map(math.isfinite,a)) or not 0<=a[0]<=radius or a[1]<=0 or not 0<a[7]<1:
            raise ValueError("站位无效")
        if rows and a[0]<=rows[-1][0]: raise ValueError("站位非递增")
        rows.append(a)
    if len(rows)<3 or rows[-1][0]!=radius:
        raise ValueError("未覆盖桨尖")
    version=next((l.strip() for l in lines if l.startswith('v')),'未知版本')
    return dict(model=model,source=version+(' · 网页数值摘录' if '# web numeric extract' in text else ' · 本地 PE0'),
                sha256=hashlib.sha256(raw).hexdigest(),diameter=.0508*radius,blades=int(count),
                stations=[[a[0]/radius,a[1]/radius,a[8]] for a in rows],
                thickness=[a[7] for a in rows],foils=foils,transition=transition,hub=hub/radius)


def catalog():
    items={}
    for f in sorted(ROOT.glob('*.PE0')):
        try:
            m=parse(f.read_bytes())
            items[m['sha256']]=m
        except (OSError,ValueError,IndexError):
            continue
    return list(items.values())


def import_file(path):
    try:
        raw=Path(path).read_bytes()
        m=parse(raw)
        ROOT.mkdir(parents=True,exist_ok=True)
        target=ROOT/(m['sha256']+'.PE0')
        if not target.exists(): target.write_bytes(raw)
        return m
    except (OSError,IndexError) as exc:
        raise ValueError(str(exc)) from exc


def section(m,i):
    """Cosine grid, linear blend of camber and thickness, normalize local t/c."""
    if m['foils']!=['E63','APC12']:
        raise ValueError("仅已验证 E63 → APC12 近似")
    a,b=m['transition']
    w=float(np.clip((m['stations'][i][0]-a)/max(b-a,1e-12),0,1))
    x=(1-np.cos(np.linspace(0,np.pi,81)))/2
    surf=[]
    for name in ('e63','naca4412'):
        u,y=np.loadtxt(ROOT/(name+'.dat'),skiprows=1).T
        k=u.argmin()
        surf.append(np.array([np.interp(x,u[k::-1],y[k::-1]),np.interp(x,u[k:],y[k:])]))
    top,bottom=(1-w)*surf[0]+w*surf[1]
    center=(top+bottom)/2
    thick=(top-bottom)*m['thickness'][i]/max(top-bottom)
    return np.c_[np.r_[x[::-1],x[1:]],np.r_[(center+thick/2)[::-1],(center-thick/2)[1:]]]
