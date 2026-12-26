const style=document.createElement('style')
style.textContent='main{max-width:1420px}svg{width:100%;height:auto}#controls{display:flex;gap:12px;flex-wrap:wrap;align-items:end;margin:24px 0}select,#controls input{font:inherit;display:block;width:100%;padding:10px;margin:5px 0 0;border:1px solid #ccdcd8;border-radius:8px;background:white}#controls label{flex:1;min-width:105px}path[data-dir]{cursor:pointer}path[data-dir]:hover{fill-opacity:.92;stroke:#173647}#detail{overflow-wrap:anywhere}'
document.head.append(style)
$('#controls').innerHTML='<label>比较轨道<select id="track"></select></label><label>参考分段<select id="ref"></select></label><label>方向<select id="dir"><option value="">全部</option><option value="forward">同向</option><option value="reverse">反向</option></select></label><label>最低一致率 %<input id="pct" value="0" type="number" min="0" max="100" step="any"></label><button id="reset">重置</button><button id="save">导出 SVG</button><button id="table">导出 TSV</button>'
const paths=[...document.querySelectorAll('path[data-dir]')]
for(const key of ['track','ref']){
 const el=$('#'+key)
 el.add(new Option('全部',''))
 for(const v of new Set(paths.map(p=>p.dataset[key])))el.add(new Option(v,v))
}
for(const p of paths)p.onclick=()=>$('#detail').textContent=p.querySelector('title').textContent
function download(name,text,type){
 const link=document.createElement('a')
 link.href=URL.createObjectURL(new Blob([text],{type}))
 link.download=name;link.click();setTimeout(()=>URL.revokeObjectURL(link.href),30000)
}
function draw(){
 const valid=$('#pct').checkValidity()&&$('#pct').value!==''
 const selected=[]
 for(const p of paths){
  const show=valid&&+p.dataset.pct>=+$('#pct').value&&['track','ref','dir'].every(k=>!$('#'+k).value||$('#'+k).value===p.dataset[k])
  p.style.display=show?'':'none'
  if(show)selected.push(p.dataset)
 }
 $('#detail').textContent=valid?'点击区块查看端点与方向，悬停金色区间查看标注。':'请输入 0 到 100 之间的一致率。'
 $('#count').textContent=selected.length+' / '+paths.length+' blocks'
 $('#save').disabled=$('#table').disabled=!selected.length
 $('#table').onclick=()=>download('blocks.tsv',[['track','ref','query','start1','end1','start2','end2','direction','identity'],...selected.map(p=>[p.track,p.ref,p.query,...p.loc.split(','),p.dir,p.pct])].map(r=>r.map(x=>x.includes('"')?'"'+x.replaceAll('"','""')+'"':x).join('\t')).join('\n')+'\n','text/tab-separated-values')
}
$('#controls').oninput=draw
$('#reset').onclick=()=>{for(const s of document.querySelectorAll('select'))s.selectedIndex=0;$('#pct').value=0;draw()}
$('#save').onclick=()=>{
 const svg=$('svg').cloneNode(true)
 for(const path of svg.querySelectorAll('path[data-dir]'))if(path.style.display==='none')path.remove()
 download('blocks.svg',new XMLSerializer().serializeToString(svg),'image/svg+xml')
}
draw()
