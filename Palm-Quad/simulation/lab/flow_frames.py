"""Validated V2.5 free particles. Import HDF5 only on demand."""
from flow_run import FLOW, REVISION
import json
import numpy as np


def load_frames(base=FLOW/'runs'):
    import h5py
    reports=list(base.glob('case-*/report.json'))
    if not reports:
        raise ValueError('请先运行 V2.5 单桨算例')
    report=max(reports,key=lambda p:p.stat().st_mtime_ns)
    meta=json.loads(report.read_text())
    folder=report.parent/'rotorhover-example'
    if meta['revision']!=REVISION or meta['steps']!=36 or meta['frames']!=37:
        raise ValueError('目前仅支持 V2.5 单圈算例')
    data=np.loadtxt(folder/'rotorhover-example_convergence.csv',skiprows=1,delimiter=',')
    if data.shape!=(37,7) or not np.isfinite(data).all():
        raise ValueError('监测表缺失或损坏')
    frames=[]
    for i,row in enumerate(data):
        if not np.allclose(row[:4],[i*10,i/3240,1/3240,5400],rtol=1e-8,atol=1e-12):
            raise ValueError('时间或转速不一致')
        with h5py.File(folder/f'rotorhover-example_pfield.{i}.h5') as h:
            n=int(h['np'][()])
            if not 0<n<20000 or h['nt'][()]!=i or h['t'][()]!=i:
                raise ValueError('粒子数或步号异常')
            if any(h[key].shape!=(n,3) for key in ('X','Gamma')):
                raise ValueError('粒子向量维数异常')
            x,g=h['X'][:],h['Gamma'][:]
            if not np.isfinite([x,g]).all():
                raise ValueError('粒子数据异常')
            if not i:
                if n!=1 or x.any() or g.any():
                    raise ValueError('占位帧异常')
                x,g=x[:0],g[:0]
            frames.append(dict(x=x,gamma=g,t=float(row[1]),step=i))
    return frames
