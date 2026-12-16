"""Steady hover bookkeeping. No actuator commands or certified operating limits."""
import math
from bisect import bisect_left
from rotor_momentum import compute_ideal_hover_power_w
from static_props import compute_shaft_power_w, compute_thrust_n

DEFAULTS=dict(dry=500.,payload=100.,battery=200.,energy=30.,count=4,diameter=.254,rho=1.225,
              eta_low=.45,eta_high=.60,aux=5.,fixed_cost=300.,pack_cost=100.,source="教学假设")


def inverse_curve(analysis,d,rho):
    ds=analysis.dataset
    if ds.is_fictional:
        raise ValueError("实测模式要求导入真实静态表")
    if not math.isclose(analysis.diameter_m,d,rel_tol=1e-6) or not math.isclose(analysis.air_density_kg_m3,rho,rel_tol=1e-6):
        raise ValueError("请与静态页的直径和密度保持一致")
    rows=ds.rows
    forces=[compute_thrust_n(p.rpm,p.ct,d,rho) for p in rows]
    for a,b in zip(rows,rows[1:]):
        # d(rpm² CT)/d(rpm) / rpm is linear within each interval.
        slope=(b.ct-a.ct)/(b.rpm-a.rpm)
        if min(2*a.ct+a.rpm*slope,2*b.ct+b.rpm*slope)<=0:
            raise ValueError("推力曲线无法保证单调，不作转速反解")

    def lookup(t):
        if not forces[0]<=t<=forces[-1]:
            return None,None
        i=max(1,bisect_left(forces,t))
        a,b=rows[i-1:i+1]
        lo,hi=a.rpm,b.rpm
        for _ in range(45):
            rpm=(lo+hi)/2
            f=(rpm-a.rpm)/(b.rpm-a.rpm)
            ct=a.ct+f*(b.ct-a.ct)
            if compute_thrust_n(rpm,ct,d,rho)<t:
                lo=rpm
            else:
                hi=rpm
        return rpm,compute_shaft_power_w(rpm,a.cp+f*(b.cp-a.cp),d,rho)
    return lookup


def evaluate(data,analysis=None):
    values={}
    for k in DEFAULTS:
        if k=="source":
            continue
        v=data.get(k)
        if v is None and k in ("energy","eta_low","eta_high","fixed_cost","pack_cost"):
            values[k]=None
            continue
        try:
            val=float(v)
        except (TypeError,ValueError,OverflowError):
            raise ValueError(f"请补齐数字 · {k}") from None
        if isinstance(v,bool) or not math.isfinite(val) or not 0<=val<=1e9:
            raise ValueError(f"超出范围 · {k}")
        values[k]=val
    source=str(data.get("source") or "").strip()
    if not source:
        raise ValueError("请说明质量、效率及价格的来源")
    n=values['count']
    d,rho=values['diameter'],values['rho']
    if not (n.is_integer() and 1<=n<=100 and .001<=d<=20 and .01<=rho<=5):
        raise ValueError("请检查桨数、桨径和密度")
    n=int(n)
    if min(values['battery'],values['dry'])<.001:
        raise ValueError("电池和空机质量须为正")
    low,high=values['eta_low'],values['eta_high']
    if any(x is not None and not 0<x<=1 for x in (low,high)) or (low and high and high<low):
        raise ValueError("效率应满足 0 < 下限 ≤ 上限 ≤ 1")
    lookup=inverse_curve(analysis,d,rho) if analysis is not None else None

    def point(scale):
        battery=values['battery']*scale
        mass=values['dry']+values['payload']+battery
        t=mass*.00980665
        ideal=compute_ideal_hover_power_w(t,n,d,rho)
        rpm=shaft=None
        base=ideal
        notes=[]
        if lookup:
            rpm,p=lookup(t/n)
            if rpm is None:
                notes.append("单桨需求超出测点，禁止外推")
                base=None
            else:
                shaft=base=p*n
                if shaft<ideal:
                    notes.append("轴功率低于理论下限，请检查量纲与来源")
                    base=None
        pmin=pmax=mmin=mmax=None
        if not low or not high:
            notes.append("效率缺失")
        elif base:
            pmin=base/high+values["aux"]
            pmax=base/low+values["aux"]
            if values["energy"]:
                wh=values["energy"]*scale
                mmin=60*wh/pmax
                mmax=60*wh/pmin
        if not values["energy"]:
            notes.append("可用电量缺失或为零")
        cost=None
        if values["fixed_cost"] is not None and values["pack_cost"] is not None:
            cost=values["fixed_cost"]+values["pack_cost"]*scale
        else:
            notes.append("价格未齐")
        return dict(battery=battery,mass_g=mass,thrust_n=t,ideal_w=ideal,rpm=rpm,shaft_w=shaft,
                    power_low=pmin,power_high=pmax,minutes_low=mmin,minutes_high=mmax,
                    cost=cost,note=" · ".join(notes))
    result=point(1.)
    # Sample the near range densely, then continue far enough to show the
    # downturn from extra battery mass in the teaching example.
    scales=[i/20 for i in range(5,81)]+[i/4 for i in range(17,41)]
    result["sweep"]=[point(scale) for scale in scales]
    result["source"]=source
    result["model"]="静态表反解" if lookup else "理想功率与综合效率"
    if lookup:
        result['reference']=dict(model=analysis.dataset.model_name,sha256=analysis.dataset.sha256,
                                 origin=analysis.dataset.source_label)
    result['note']=" · ".join(filter(None,[result['note'],result["model"],"静止等载，未校验电流、温升或推力余量"]))
    return result
