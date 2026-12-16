# SI, zero axial inflow. The polar is supplied separately from blade geometry.
using CCBlade, JSON3
function interp(rows,x,j)
    k = clamp(searchsortedfirst([s[1] for s in rows], x),2,length(rows))
    a,b = rows[k-1],rows[k]
    f=clamp((x-a[1])/(b[1]-a[1]),0.0,1.0)
    return (1-f)*a[j]+f*b[j]
end

function run(g, polar, rpm, rho, n)
    R=Float64(g.diameter)/2
    hub=R*g.stations[1][1]
    rotor=Rotor(hub,R,Int(g.blades))
    airfoil(alpha,Re,M)=(interp(polar,rad2deg(alpha),2),interp(polar,rad2deg(alpha),3))
    omega=rpm*pi/30
    r=collect(range(hub,R,length=n+1))[2:end-1]
    chord=[R*interp(g.stations,x/R,2) for x in r]
    theta=[deg2rad(interp(g.stations,x/R,3)) for x in r]
    sections=Section.(r,chord,theta,Ref(airfoil))
    op=simple_op.(0.0,omega,r,rho)
    out=solve.(Ref(rotor),sections,op)
    T,Q=thrusttorque(rotor,sections,out)
    alpha=rad2deg.(out.alpha)
    all(isfinite,[T;Q;alpha;out.Np;out.Tp]) || error("non-finite loads")
    any((out.Np .== 0) .& (out.Tp .== 0)) && error("unresolved station")
    minimum(alpha)>=polar[1][1] && maximum(alpha)<=polar[end][1] || error("angle outside polar")
    return (;rpm,T,Q,P=omega*Q,r=[hub;r;R],normal=[0.;out.Np;0.],tangent=[0.;out.Tp;0.],alpha)
end

x=JSON3.read(read(stdin,String))
cases=[run(x.geom,x.polar,rpm,x.rho,x.n*2) for rpm in x.rpms]
coarse=[run(x.geom,x.polar,rpm,x.rho,x.n).T for rpm in x.rpms]
println(JSON3.write((;cases,coarse)))
