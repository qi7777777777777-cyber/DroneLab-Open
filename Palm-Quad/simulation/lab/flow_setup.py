"""Optional local install. Requires the V2.3 Windows Julia and Python installations."""
import os
import subprocess
from flow_run import FLOW,ROOT,REVISION

REPOS={
    'FLOWUnsteady':REVISION,
    'AirfoilPrep.jl':'16db0d24f82b041382c70c7cb73ba6f0bd67df52',
    'FLOWVLM':'f7c437250f25c8919c30a4088852e19fdfb360d6',
    'FLOWNoise':'4e0334c67f6cca570d564a8ba0fe674beb071215',
    'BPM.jl':'b1440522d1f93e414d51d36207f9587ea6ed59e4',
    'FLOWVPM.jl':'49298ccc7447042fb3c6e8fcdb515888fdbbd8f7'
}

if __name__=='__main__':
    FLOW.mkdir(exist_ok=True)
    for name,rev in REPOS.items():
        path=FLOW/name
        if not path.exists():
            subprocess.check_call(['git','init',str(path)])
            subprocess.check_call(['git','fetch','--depth=1','https://github.com/byuflowlab/'+name+'.git',rev],cwd=path)
            subprocess.check_call(['git','-c','core.autocrlf=true','checkout','--detach',rev],cwd=path)
        if subprocess.check_output(['git','rev-parse','HEAD'],cwd=path).decode().strip()!=rev:
            raise ValueError(f'{name} revision mismatch')
        subprocess.check_call(['git','diff','--exit-code','HEAD'],cwd=path)
    py=ROOT/'nf/Scripts/python.exe'
    subprocess.check_call([py,'-m','pip','install','mpmath==1.4.1'])
    env=dict(os.environ,JULIA_PKG_PRECOMPILE_AUTO='0',JULIA_DEPOT_PATH=str(ROOT/'depot'),
             PYTHON=str(py),MPLBACKEND='Agg',JULIA_NUM_PRECOMPILE_TASKS='2')
    code="""
import Pkg
pkgs=["AirfoilPrep.jl","FLOWVLM","FLOWNoise","BPM.jl","FLOWVPM.jl","FLOWUnsteady"]
Pkg.develop([Pkg.PackageSpec(path=abspath(n)) for n in pkgs])
Pkg.add(["JSON3","PyCall"])
Pkg.build("PyCall")
import FLOWUnsteady
"""
    subprocess.check_call([ROOT/'julia-1.10.10/bin/julia.exe','--startup-file=no','--project=.','-e',code],
                          cwd=FLOW,env=env)
