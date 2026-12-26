host.innerHTML='<fieldset><label>参考组<select id="ref"></select></label><label>比较组<select id="other"></select></label><label>方向<select id="direction"><option value="">全部</option><option value="forward">同向</option><option value="reverse">反向</option></select></label><label>最低一致率 %<input id="pct" type="number" min="0" max="100" value="0" step="any"></label></fieldset><p id="status"></p><button id="save">导出 SVG</button><button id="rows">导出匹配记录</button><div id="chart"></div><h2>原始覆盖比例</h2><p>行是参考组，列是比较组。单击百分比切换组对。未提供的比较显示为空缺，筛选不改变原始统计。</p><div style="overflow:auto"><table id="grid"></table></div>'
const names=Object.keys(data.axes),ref=$('#ref'),other=$('#other'),direction=$('#direction'),pct=$('#pct')
const grid=$('#grid')
grid.style.minWidth=Math.max(460,120*(names.length+1))+'px'
const heading=grid.insertRow()
heading.insertCell().textContent='覆盖 / 行总长'
for(const name of names){
 ref.add(new Option(name,name));heading.insertCell().textContent=name
}
function pair(a,b){return data.pairs.find(p=>(p.left===a&&p.right===b)||(p.right===a&&p.left===b))}
function reset(){
 other.replaceChildren(new Option('全部',''))
 for(const b of names)if(pair(ref.value,b))other.add(new Option(b,b))
 direction.value='';pct.value='0'
}
for(const a of names){
 const tr=grid.insertRow()
 tr.insertCell().textContent=a
 for(const b of names){
  const cell=tr.insertCell(),p=pair(a,b)
  if(!p){cell.textContent=a===b?'—':'空缺';continue}
  const value=p.fractions[Number(p.right===a)]
  const btn=document.createElement('button')
  btn.textContent=(100*value).toFixed(2)+'%'
  btn.style.cssText='width:100%;margin:0;background:rgba(0,105,93,'+(.08+.92*value)+');color:'+(value>.54?'white':'#143c38')
  btn.onclick=()=>{ref.value=a;reset();other.value=b;draw()}
  cell.append(btn)
 }
}
function draw(){
 const a=ref.value,targets=names.filter(b=>pair(a,b)&&(!other.value||other.value===b))
 const svg=document.createElementNS('http://www.w3.org/2000/svg','svg')
 const height=targets.length*230+78
 svg.setAttribute('viewBox','0 0 1100 '+height)
 svg.setAttribute('width','1100');svg.setAttribute('height',height)
 svg.setAttribute('font-family','system-ui, sans-serif')
 function el(tag,props,text){
  const n=document.createElementNS(svg.namespaceURI,tag)
  for(const [k,v] of Object.entries(props))n.setAttribute(k,v)
  if(text!==undefined)n.textContent=text
  svg.append(n);return n
 }
 el('rect',{width:1100,height,fill:'#fff'})
 el('text',{x:24,y:32,fill:'#173843','font-size':18},'参考组  '+a)
 el('text',{x:830,y:32,fill:'#087d78'},'● 同向')
 el('text',{x:935,y:32,fill:'#bf582a'},'● 反向')
 const selected=[],valid=pct.checkValidity()&&pct.value!==''
 const models=new Map()
 for(const name of [a,...targets]){
  const m=new Map();let total=0
  for(const [id,len] of Object.entries(data.axes[name])){
   m.set(id,[total,len]);total+=len
  }
  models.set(name,{m,total})
 }
 const max=Math.max(...Array.from(models.values(),m=>m.total))
 const scale=990/max
 function axis(name,y,top){
  const m=models.get(name).m
  for(const [id,[offset,len]] of m){
   const x=70+offset*scale,w=len*scale
   const bar=el('rect',{x,y:y-5,width:w,height:10,fill:'#204458',stroke:'#fff','stroke-width':.8})
   const label=document.createElementNS(svg.namespaceURI,'title')
   label.textContent=name+' · '+id+' · '+len;bar.append(label)
   if(w>id.length*10+8)el('text',{x:x+w/2,y:y+(top?-10:21),'text-anchor':'middle','font-size':11,fill:'#143c52'},id)
  }
 }
 targets.forEach((b,k)=>{
  const p=pair(a,b),flip=a===p.right,top=98+230*k,bot=top+126
  const paths=['',''];let count=0
  for(const row of p.blocks){
   const [l,s,e,r,u,v,identity]=row
   const reverse=(s>e)!==(u>v)
   const dir=reverse?'reverse':'forward'
   if(!valid||identity<+pct.value||(direction.value&&direction.value!==dir))continue
   const [x,i,j,y,h,g]=flip?[r,u,v,l,s,e]:[l,s,e,r,u,v]
   const pos=(key,id,coord,low)=>(70+scale*(models.get(key).m.get(id)[0]+coord-Number(low))).toFixed(4)
   const x1=pos(a,x,i,i<=j),x2=pos(a,x,j,j<i),y1=pos(b,y,h,h<=g),y2=pos(b,y,g,g<h)
   paths[Number(reverse)]+='M'+x1+' '+top+'H'+x2+'L'+y2+' '+bot+'H'+y1+'Z'
   count++;selected.push([a,b,x,i,j,y,h,g,dir,identity])
  }
  el('text',{x:24,y:top-32,fill:'#244659','font-size':15},a+' ↔ '+b+'  ·  '+count+' / '+p.blocks.length)
  paths.forEach((d,i)=>{if(d)el('path',{d,fill:i?'#cf683d':'#07887f',opacity:.58})})
  axis(a,top,true);axis(b,bot,false)
 })
 el('text',{x:24,y:height-12,fill:'#536979','font-size':12},'按分段长度统一缩放 · 一致率 ≥ '+pct.value+'%')
 $('#chart').replaceChildren(svg)
 $('#status').textContent=valid?targets.length+' 对 · '+selected.length+' 条匹配记录':'请输入 0 到 100 之间的数值'
 $('#save').disabled=$('#rows').disabled=!selected.length
 $('#rows').onclick=()=>tsv('blocks.tsv',[['reference','other','segment1','start1','end1','segment2','start2','end2','direction','identity'],...selected])
 $('#save').onclick=()=>save('comparison.svg',new XMLSerializer().serializeToString(svg),'image/svg+xml')
}
ref.onchange=()=>{reset();draw()}
other.onchange=direction.onchange=pct.oninput=draw
reset();draw()
