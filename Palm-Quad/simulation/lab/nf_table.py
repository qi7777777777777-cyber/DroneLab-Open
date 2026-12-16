"""Run only in the isolated NeuralFoil venv. Outputs predictions, never XFOIL records."""
import json
import sys
import neuralfoil as nf
import numpy as np

def generate(req):
    angles=np.tile(req["angles"],len(req["re"]))
    reynolds=np.repeat(req["re"],len(req["angles"]))
    table=[]
    for xy in req["coords"]:
        y=nf.get_aero_from_coordinates(coordinates=np.array(xy),alpha=angles,Re=reynolds,model_size="large")
        data=np.column_stack([angles,y['CL'],y['CD'],y['analysis_confidence']])
        if not np.all(np.isfinite(data)) or np.min(data[:,2])<=0:
            raise ValueError("invalid surrogate output")
        table.append(data.reshape(len(req["re"]),-1,4).tolist())
    return table

if __name__=="__main__":
    print(json.dumps(generate(json.loads(sys.stdin.buffer.read())),allow_nan=False))
