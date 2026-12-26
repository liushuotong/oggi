host.innerHTML='<fieldset><label>模块<select id="module"></select></label><label>查找行名<input type="search" id="query"></label></fieldset><p id="status"></p><button id="save">导出匹配行 TSV</button><p>拓扑重叠从 0（浅色）到 1（深色）。移动指针查看行对，精确值见 tom.tsv。</p><canvas width="650" height="650" style="width:min(100%,650px)" aria-label="拓扑重叠热图"></canvas><p id="detail" aria-live="polite"></p><table><thead><tr><th>行名</th><th>模块</th><th>连接度</th><th>模块内连接度</th><th>与 PC1 相关</th></tr></thead><tbody></tbody></table>'
const mod=$('#module'),q=$('#query'),plot=$('canvas'),ctx=plot.getContext('2d')
mod.add(new Option('全部',''))
for(const m of [...new Set(data.rows.map(row=>row[1]))].sort())mod.add(new Option(m,m))
let list=[]
function redraw(){
  list=data.rows.map((r,i)=>i).filter(i=>(!mod.value||data.rows[i][1]===mod.value)&&data.rows[i][0].toLowerCase().includes(q.value.toLowerCase())).sort((i,j)=>data.rows[i][1].localeCompare(data.rows[j][1]))
  const n=list.length
  $('#status').textContent=n+' / '+data.rows.length+' 行'
  $('#detail').textContent=''
  $('#save').disabled=!n
  plot.style.display=n?'block':'none'
  $('tbody').replaceChildren()
  for(const [i,a] of list.entries()){
    const tr=$('tbody').insertRow()
    data.rows[a].forEach((x,k)=>tr.insertCell().textContent=k<2||x==='NA'?x:Number(x).toPrecision(5))
    for(const [j,b] of list.entries()){
      const t=data.tom[a][b]/10000
      ctx.fillStyle='rgb('+Math.round(242-235*t)+','+Math.round(248-146*t)+','+Math.round(247-148*t)+')'
      ctx.fillRect(Math.floor(j*650/n),Math.floor(i*650/n),Math.ceil(650/n)+1,Math.ceil(650/n)+1)
    }
  }
}
plot.onpointermove=e=>{
  const r=plot.getBoundingClientRect(), a=list[Math.floor((e.clientY-r.top)/r.height*list.length)], b=list[Math.floor((e.clientX-r.left)/r.width*list.length)]
  if(a!==undefined&&b!==undefined)$('#detail').textContent=data.rows[a][0]+' × '+data.rows[b][0]+' · TOM '+(data.tom[a][b]/10000).toFixed(4)
}
$('#save').onclick=()=>tsv('members.tsv',[['id','module','connectivity','within_module','correlation_PC1'],...list.map(i=>data.rows[i])])
mod.onchange=q.oninput=redraw
redraw()
