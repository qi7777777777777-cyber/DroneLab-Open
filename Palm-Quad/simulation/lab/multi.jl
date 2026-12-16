using CCBlade, JSON3

function interp(xs,ys,t)
    j=clamp(searchsortedfirst(xs,t),2,length(xs))
    f=clamp((t-xs[j-1])/(xs[j]-xs[j-1]),0.,1.)
    return (1-f)*ys[j-1]+f*ys[j]
end

function calc(k)
    R=k.d/2
    rotor=Rotor(k.hub,R,Int(k.blades))
    omega=k.rpm*pi/30
    r=Float64.(collect(k.r))
    function af(row)
        a=Float64.(collect(row.a))
        l=Float64.(collect(row.l))
        d=Float64.(collect(row.d))
        return (alpha,Re,M)->(interp(a,l,rad2deg(alpha)),interp(a,d,rad2deg(alpha)))
    end
    sections=Section.(r,collect(k.c),deg2rad.(collect(k.beta)),af.(collect(k.foils)))
    op=simple_op.(0.,omega,r,k.rho;mu=k.mu,asound=343.)
    out=solve.(Ref(rotor),sections,op)
    T,Q=thrusttorque(rotor,sections,out)
    all(isfinite,[T;Q;out.Np;out.Tp;out.alpha]) || error("non-finite")
    any((out.Np .== 0) .& (out.Tp .== 0)) && error("station failed")
    return (;T,Q,P=Q*omega,alpha=rad2deg.(out.alpha),normal=out.Np,tangent=out.Tp)
end
println(JSON3.write(map(calc,JSON3.read(read(stdin,String)))))
