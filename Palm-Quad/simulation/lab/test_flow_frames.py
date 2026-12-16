"""Point-by-point comparison and rejection checks for the short reference case."""
import tempfile
import shutil
from pathlib import Path
from flow_frames import load_frames,FLOW
import numpy as np
import h5py

frames=load_frames()
report=max((FLOW/'runs').glob('case-*/report.json'),key=lambda f:f.stat().st_mtime_ns)
folder=report.parent/'rotorhover-example'
assert len(frames)==37 and frames[0]['x'].shape==(0,3)
for f in folder.glob('*_pfield.*.h5'):
    with h5py.File(f) as h:
        i=int(h['nt'][()])
        a=frames[i]
        assert np.isclose(a['t'],i/(5400/60)/36,atol=1e-12)
        if i:
            for name,k in [('x','X'),('gamma','Gamma')]:
                np.testing.assert_array_equal(a[name],h[k][:])
with tempfile.TemporaryDirectory() as tmp:
    base=Path(tmp)
    def reject():
        try:
            load_frames(base)
        except (ValueError,OSError):
            return
        raise AssertionError('invalid data accepted')
    reject()
    dest=base/'case-test'/folder.name
    dest.mkdir(parents=True)
    shutil.copy(report,dest.parent)
    csv=next(folder.glob('*_convergence.csv'))
    shutil.copy(csv,dest)
    reject()
    head,*rows=csv.read_text().splitlines()
    (dest/csv.name).write_text('\n'.join([head]+rows[::-1]))
    reject()
print('37 frames and rejection checks passed')
