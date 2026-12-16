// Bootstrap 95% confidence intervals of the medians used in the success criterion "edge benefit"
// (M1 and M2 in E1; M2 in E2), with 10,000 resamples and a fixed seed.
// Usage: node bootstrap_ic.js <folder "resultados" of the df769fd raw-data archive>
// A criterion is met when the median of C3 is lower than that of C2 and the two intervals do not overlap.
const fs=require('fs'),path=require('path');const R=process.argv[2];
let seed=20261201;const rnd=()=>{seed=(seed*1664525+1013904223)>>>0;return seed/4294967296};
const med=a=>{const s=[...a].sort((x,y)=>x-y),n=s.length;return n%2?s[(n-1)/2]:(s[n/2-1]+s[n/2])/2};
function ci(a,B=10000){const m=[];for(let b=0;b<B;b++){const r=a.map(()=>a[Math.floor(rnd()*a.length)]);m.push(med(r))}m.sort((x,y)=>x-y);return[m[Math.floor(.025*B)],m[Math.floor(.975*B)-1]]}
const runs={};for(const d of fs.readdirSync(R)){const m=d.match(/^(e[12])_(c[23])_(P\d)_n(\d+)_r\d+$/);if(!m)continue;const j=JSON.parse(fs.readFileSync(path.join(R,d,'metricas.json')));const k=`${m[1]} ${m[3]} n${m[4]}`;(runs[k]??={})[m[2]]??=[];runs[k][m[2]].push(j)}
for(const k of Object.keys(runs).sort()){for(const met of (k.startsWith('e1')?['M1_distribucion_s','M2_trafico_externo_bytes']:['M2_trafico_externo_bytes'])){const f=met.startsWith('M2')?1e6:1;const a=runs[k].c2.map(j=>j[met]/f),b=runs[k].c3.map(j=>j[met]/f);const A=ci(a),C=ci(b);const ok=med(b)<med(a)&&C[1]<A[0];console.log(`${k} ${met.slice(0,2)} C2 ${med(a).toFixed(2)} [${A[0].toFixed(2)}-${A[1].toFixed(2)}] C3 ${med(b).toFixed(2)} [${C[0].toFixed(2)}-${C[1].toFixed(2)}] ${ok?'CUMPLE':'NO'}`)}}
