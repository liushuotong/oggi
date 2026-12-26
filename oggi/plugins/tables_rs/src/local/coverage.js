host.innerHTML='<fieldset><label>染色体<select id="chrom"></select></label><label>覆盖类别<select id="kind"><option value="0">全部</option><option value="1">左侧独有</option><option value="3">共享</option><option value="2">右侧独有</option></select></label><label>起点（含）<input id="start" inputmode="numeric"></label><label>终点（不含）<input id="end" inputmode="numeric"></label></fieldset><button id="reset">完整范围</button><button id="bed">导出当前 BED</button><button id="plot">导出 SVG</button><p id="status" role="status"></p><div id="chart"></div><p>表格预览前 300 段。导出包含全部匹配段，按窗口边界截取。坐标从 0 开始，右端不含。</p><table><thead><tr><th>类别</th><th>起点</th><th>终点</th><th>长度</th></tr></thead><tbody></tbody></table>'
const chrom=$('#chrom'),kind=$('#kind'),from=$('#start'),to=$('#end')
const names=['','左侧独有','右侧独有','共享'],colors=['','#257c9d','#be6934','#13836b']
data.rows.forEach(([label],i)=>chrom.add(new Option(label,i)))
function reset(){
 const parts=data.rows[chrom.selectedIndex][1]
 from.value=parts[0][0];to.value=parts.at(-1)[1];kind.value='0';draw()
}
function draw(){
 const [label,parts]=data.rows[chrom.selectedIndex],body=$('tbody')
 body.replaceChildren();$('#chart').replaceChildren()
 $('#bed').disabled=$('#plot').disabled=true
 if(![from,to].every(el=>/^\d{1,19}$/.test(el.value))||BigInt(from.value)>=BigInt(to.value)||BigInt(to.value)>9223372036854775807n){
  $('#status').textContent='请输入有效的非负整数坐标，终点须大于起点。';return
 }
 const lo=BigInt(from.value),hi=BigInt(to.value)
 const svg=document.createElementNS('http://www.w3.org/2000/svg','svg')
 svg.setAttribute('viewBox','0 0 1040 272');svg.setAttribute('width',1040);svg.setAttribute('height',272)
 svg.setAttribute('font-family','system-ui,sans-serif')
 function el(tag,attrs,text){
  const node=document.createElementNS(svg.namespaceURI,tag)
  for(const [k,v] of Object.entries(attrs))node.setAttribute(k,v)
  if(text!==undefined)node.textContent=text
  svg.append(node);return node
 }
 el('rect',{width:1040,height:272,fill:'white'})
 el('text',{x:22,y:32,'font-size':18,fill:'#163544'},label+'  ·  ['+lo+', '+hi+')')
 const y=[0,68,176,122]
 for(const k of [1,3,2]){
  el('text',{x:22,y:y[k]+18,fill:colors[k]},names[k])
  el('rect',{x:137,y:y[k],height:26,width:860,fill:'#edf2f3',rx:3})
 }
 for(const [v,x,align] of [[lo,137,'start'],[hi,997,'end']])el('text',{x,y:243,'text-anchor':align,fill:'#465c67'},String(v))
 const scale=x=>Number(x-lo)/Number(hi-lo)*860
 let covered=0n
 const selected=[],paths=['','','','']
 for(const [a,b,k] of parts){
  if(+kind.value&&k!==+kind.value)continue
  const start=BigInt(a)>lo?BigInt(a):lo,end=BigInt(b)<hi?BigInt(b):hi
  if(end<=start)continue
  paths[k]+='M'+(137+scale(start))+' '+y[k]+'H'+(137+scale(end))+'v26H'+(137+scale(start))+'Z'
  covered+=end-start
  selected.push([label,start,end].join('\t'))
  if(selected.length<=300){
   const tr=body.insertRow()
   for(const v of [names[k],start,end,end-start])tr.insertCell().textContent=String(v)
  }
 }
 for(const k of [1,3,2])if(paths[k])el('path',{d:paths[k],fill:colors[k]})
 $('#chart').append(svg)
 $('#status').textContent=selected.length+' 段 · 覆盖 '+covered+' bp'
 $('#bed').disabled=$('#plot').disabled=!selected.length
 $('#bed').onclick=()=>save('selection.bed',selected.join('\n')+'\n','text/plain')
 $('#plot').onclick=()=>save('coverage.svg',new XMLSerializer().serializeToString(svg),'image/svg+xml')
}
chrom.onchange=$('#reset').onclick=reset
kind.onchange=from.oninput=to.oninput=draw
reset()
