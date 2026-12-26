host.innerHTML = '<label>名称包含<input id="search" type="search"></label><fieldset><label>最大 P 值<input id="max" type="number" min="0" max="1" step="any" required></label><label>最小数量<input id="min" type="number" min="0" step="any" required></label><label>最多显示<input id="limit" type="number" min="1" required></label><label>排序<select id="rank"><option value="p">P 值升序</option><option value="count">数量降序</option><option value="magnitude">绝对值降序</option></select></label></fieldset><div id="status" role="status"></div><button id="plot">导出 SVG</button><button id="table">导出当前 TSV</button><button id="reset">还原</button><div id="chart"></div>'
function reset(){
  for(const id of ['max','min','limit','rank']) $('#'+id).value=data[id]
  $('#search').value=''
  refresh()
}
function refresh(){
  const query=$('#search').value.trim().toLowerCase()
  const valid=[...host.querySelectorAll('input')].every(e=>e.validity.valid)
  const score={count:r=>-r[2],p:r=>r[3],magnitude:r=>-Math.abs(r[1])}[$('#rank').value]
  const matches=valid?data.rows.filter(([label,x,n,p])=>label.toLowerCase().includes(query) &&
    n>=Number($('#min').value) && p<=Number($('#max').value)):[]
  const rows=matches.sort((a,b)=>score(a)-score(b)).slice(0,Number($('#limit').value))
  $('#chart').replaceChildren()
  $('#status').textContent=valid?'显示 '+rows.length+' / 匹配 '+matches.length+' / 全部 '+data.rows.length:'请检查筛选范围'
  $('#plot').disabled=$('#table').disabled=!rows.length
  if(!rows.length)return
  const svg=document.createElementNS('http://www.w3.org/2000/svg','svg')
  svg.setAttribute('viewBox','0 0 960 '+(142+rows.length*46))
  svg.setAttribute('font-family','system-ui,sans-serif')
  svg.setAttribute('fill','#153640')
  function draw(tag,attrs,text){
    const el=document.createElementNS(svg.namespaceURI,tag)
    for(const [key,v] of Object.entries(attrs)) el.setAttribute(key,v)
    if(text!==undefined)el.textContent=text
    svg.append(el)
    return el
  }
  draw('rect',{width:'100%',height:'100%',fill:'white'})
  draw('text',{x:24,y:35,'font-size':23,'font-weight':'bold'},data.title||'Enrichment')
  draw('text',{x:24,y:67},'面积 ∝ 数量　● P ≤ 0.05　橙色 P > 0.05')
  draw('text',{x:750,y:67},'值 / 数量 / P')
  let low=0,high=0,maxN=0
  for(const [,x,n] of rows){low=Math.min(low,x);high=Math.max(high,x);maxN=Math.max(maxN,n)}
  if(low===high)high=1
  const scale=Math.max(-low,high)
  const px=x=>275+435*(x/scale-low/scale)/(high/scale-low/scale)
  const bottom=88+46*rows.length
  for(let i=0;i<=4;i++){
    const x=275+i*435/4
    draw('line',{x1:x,x2:x,y1:84,y2:bottom,stroke:'#dbe5e6'})
    draw('text',{x,y:bottom+20,'text-anchor':'middle'},Number((low*(1-i/4)+high*(i/4)).toPrecision(4)))
  }
  draw('text',{x:490,y:bottom+43,'text-anchor':'middle'},data.axis)
  rows.forEach(([label,x,n,p],i)=>{
    const y=107+46*i
    const short=Array.from(label)
    draw('text',{x:24,y:y+5},short.length>15?short.slice(0,14).join('')+'…':label)
    const dot=draw('circle',{cx:px(x),cy:y,r:19*Math.sqrt(n/maxN),fill:p<=.05?'#007e72':'#c36330'})
    const tip=document.createElementNS(svg.namespaceURI,'title')
    tip.textContent=[label,x,n,p].join(' · ')
    dot.append(tip)
    draw('text',{x:750,y:y+5,'font-size':14},[x,n,p].map(v=>Number(v.toPrecision(4))).join(' / '))
  })
  $('#chart').append(svg)
  $('#plot').onclick=()=>save('bubbles.svg',new XMLSerializer().serializeToString(svg),'image/svg+xml')
  $('#table').onclick=()=>tsv('bubbles.tsv',[['label','value','count','p'],...rows])
}
host.oninput=refresh
$('#reset').onclick=reset
reset()
