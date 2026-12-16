"""Prescribed periodic ring train in nondimensional R, vi, R/vi units.

No free-wake roll-up, swirl or feedback. The slope of the thrust response
is a teaching assumption, not a measured propeller coefficient.
"""
import ctypes
import json
import math
import sys
import time
import numpy as np


def peak_mb():
    if sys.platform == 'win32':
        from ctypes import wintypes as wt
        class Counters(ctypes.Structure):
            _fields_=[("cb",wt.DWORD),("faults",wt.DWORD),("peak",ctypes.c_size_t),
                      ("other",ctypes.c_size_t*7)]
        c=Counters()
        c.cb=ctypes.sizeof(c)
        if ctypes.windll.psapi.GetProcessMemoryInfo(ctypes.c_void_p(-1),ctypes.byref(c),c.cb):
            return c.peak/1048576
        return None
    import resource
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/(1048576 if sys.platform=='darwin' else 1024)


def ring(z,x,n,core=.08):
    """Axial Biot–Savart kernel at radii x for a unit-circulation ring of radius .92."""
    a=.92
    c=np.cos((np.arange(n)+.5)*2*np.pi/n)
    y=x[None,:,None]
    num=a*a-a*y*c
    den=a*a+y*y-2*a*y*c+z[:,None,None]**2+core**2
    return .5*np.mean(num/den**1.5,axis=2)


def history(spacing,steps,n,count=32):
    # Equal-area disk quadrature, distance to the neighbouring axis in R.
    radius=np.sqrt((np.arange(n)+.5)/n)
    azimuth=(np.arange(4*n)+.5)*2*np.pi/(4*n)
    s=spacing*2
    x=np.sqrt(s*s+radius[:,None]**2+2*s*radius[:,None]*np.cos(azimuth)).ravel()
    # One ring per 0.25 R/vi, convected at 1.5 vi. Approximate sheet strength 2 vi.
    period=.25
    phases=(np.arange(steps)+.5)/steps
    ages=(np.arange(count)[None,:]+phases[:,None])*period
    z=ages.ravel()*1.5
    mean=np.empty_like(z)
    for j in range(0,len(z),12):
        mean[j:j+12]=ring(z[j:j+12],x,n*8).mean(axis=1)
    return (2*period*1.5)*mean.reshape(ages.shape).sum(axis=1)


def analyze(diameter,thrust,spacing,rho):
    start=time.perf_counter()
    if not (.05<=diameter<=1 and .1<=thrust<=20 and 1.05<=spacing<=4 and .8<=rho<=1.5):
        raise ValueError("out of teaching range")
    R=diameter/2
    vi=math.sqrt(thrust/(2*rho*math.pi*R**2))
    # Freeze ring geometry. Compare midpoint time quadrature and spatial quadrature separately.
    def response(v):
        return thrust*(1-.5*v)
    base=history(spacing,8,6)
    finer_t=history(spacing,16,6)
    finer_x=history(spacing,8,12)
    longer=history(spacing,8,6,64)
    force=response(base)
    avg=float(force.mean())
    ts=(np.arange(32)+.5)*.25/8*R/vi
    return dict(diameter=diameter,thrust=thrust,spacing=spacing,rho=rho,
                model="prescribed-rings-v1; assumed T/T0=1-0.5*u/vi; positive velocity down",
                time=ts.tolist(),force=np.tile(force,4).tolist(),velocity=np.tile(base*vi,4).tolist(),
                mean=avg,long_mean=float(response(longer).mean()),
                dt_error=abs(float(response(finer_t).mean())/avg-1),
                grid_error=abs(float(response(finer_x).mean())/avg-1),
                seconds=time.perf_counter()-start,peak_mb=peak_mb())


if __name__=="__main__":
    print(json.dumps(analyze(**json.loads(sys.stdin.buffer.read())),allow_nan=False))
