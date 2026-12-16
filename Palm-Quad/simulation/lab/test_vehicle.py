import math
from vehicle_core import DEFAULTS,evaluate
from static_props import analyze_static_prop,parse_uiuc_static_text

s=evaluate(DEFAULTS)
assert s['mass_g']==800 and s["cost"]==400
for p in s["sweep"]:
    wh=p['battery']*.15
    area=math.pi*.254**2
    t=(600+p['battery'])*9.80665/1000
    v=(t/2/area/1.225)**.5
    assert math.isclose(p["ideal_w"],2*1.225*area*v**3)
    assert math.isclose(p["cost"],300+p['battery']*.5)
    for k,eff in [('low',.45),('high',.6)]:
        assert math.isclose(p['minutes_'+k]/60*(t*v/eff+5),wh)

for key in ('eta_low','eta_high','energy'):
    assert evaluate(dict(DEFAULTS,**{key:None}))['minutes_high'] is None
for k,v in [('battery',0),('count',1.5),('eta_high',.1),('rho',math.nan)]:
    try:
        evaluate(dict(DEFAULTS,**{k:v}))
    except ValueError:
        pass
    else:
        raise AssertionError(k)

ds=parse_uiuc_static_text("RPM CT CP\n2000 0.10 0.06\n4000 0.12 0.08\n6000 0.14 0.10",model_name="test")
a=analyze_static_prop(ds,.254)
x=evaluate(DEFAULTS,a)
n=x["rpm"]/60
ct=.10+(x["rpm"]-2000)*.00001
assert math.isclose(ct*1.225*n**2*.254**4*4,7.84532)
assert math.isclose((ct-.04)*1.225*n**3*.254**5*4,x["shaft_w"])
assert evaluate(dict(DEFAULTS,payload=100000),a)["minutes_low"] is None
assert len(s["sweep"])==100
assert max(p["minutes_high"] for p in s["sweep"])>s["sweep"][-1]["minutes_high"]
print("OK: 100 mass/power/energy/cost balances, missing inputs, inverse curve and limits")
