import {build} from 'esbuild';
import {readFileSync,writeFileSync} from 'node:fs';
const notices=[['Three.js r180','node_modules/three/LICENSE'],['cannon-es 0.20.0','node_modules/cannon-es/LICENSE'],['Bitcraze Crazyflie meshes','../lab/assets/parts_3d/third_party/bitcraze_crazyflie/LICENSE']];
writeFileSync('NOTICE.txt',notices.map(([title,path])=>title+'\n'+readFileSync(path,'utf8').replaceAll('\r','').trim()).join('\n\n')+'\n');
await build({entryPoints:['app.js'],bundle:true,target:'es2020',minify:true,loader:{'.stl':'binary'},outfile:'flight.bundle.js',banner:{js:'/*! DroneLab offline build. Three.js, cannon-es and Bitcraze MIT licenses in NOTICE.txt */'}});
