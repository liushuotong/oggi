host.innerHTML='<fieldset><label>视图<select id="view"><option>UMAP</option><option>PCA</option><option>QC</option></select></label><label>分组<select id="group"></select></label><label>查找列名<input type="search" id="search"></label></fieldset><p id="status"></p><svg viewBox="0 0 900 480" role="img" aria-label="坐标图"></svg><p id="detail" aria-live="polite"></p><button id="save">导出筛选表 TSV</button><button id="plot">下载 SVG</button>'
const group=$('#group'),view=$('#view'),search=$('#search'),svg=$('svg')
const columns=['cell','cluster','total','detected','UMAP_1','UMAP_2','PC_1','PC_2']
group.add(new Option('全部',''))
for(const k of [...new Set(data.rows.map(r=>r[1]))].sort((a,b)=>a-b))group.add(new Option('分组 '+k,String(k)))
function draw(){
 const [a,b]=[[4,5],[6,7],[2,3]][view.selectedIndex]
 const rows=data.rows.filter(r=>(group.value===''||String(r[1])===group.value)&&r[0].toLowerCase().includes(search.value.toLowerCase()))
 svg.replaceChildren()
 $('#status').textContent=rows.length+' / '+data.rows.length+' 列'
 $('#detail').textContent='点击数据点查看详情'
 $('#plot').disabled=$('#save').disabled=!rows.length
 const el=(tag,attrs,label,parent=svg)=>{
   const node=document.createElementNS(svg.namespaceURI,tag)
   for(const [k,v] of Object.entries(attrs))node.setAttribute(k,v)
   if(label!==undefined)node.textContent=label
   parent.append(node);return node
 }
 const scale=(i,start,width)=>{
   let lo=Infinity,hi=-Infinity
   for(const row of data.rows){lo=Math.min(lo,+row[i]);hi=Math.max(hi,+row[i])}
   for(let j=0;j<=4;j++){
     const p=start+width*j/4
     el('path',{d:i===a?'M'+p+' 20V420':'M74 '+p+'H872',stroke:'#d8e4e2'})
     el('text',{x:i===a?p:66,y:i===a?443:p+4,'text-anchor':i===a?'middle':'end',fill:'#455c63','font-size':12},Number((lo+(hi-lo)*j/4).toPrecision(4)))
   }
   return v=>start+width*(hi===lo?.5:(v-lo)/(hi-lo))
 }
 const x=scale(a,74,798),y=scale(b,420,-400)
 el('text',{x:475,y:471,'text-anchor':'middle'},columns[a])
 el('text',{transform:'translate(14 220) rotate(-90)','text-anchor':'middle'},columns[b])
 for(const row of rows){
   const c=el('circle',{cx:x(row[a]),cy:y(row[b]),r:4,opacity:.78,fill:'hsl('+(173+row[1]*137.5)%360+',60%,36%)',cursor:'pointer'})
   const label=row[0]+' · 分组 '+row[1]+' · '+columns[a]+' '+row[a]+' · '+columns[b]+' '+row[b]
   el('title',{},label,c)
   c.onclick=()=>$('#detail').textContent=label
 }
 $('#save').onclick=()=>tsv('cells.tsv',[columns,...rows])
 $('#plot').onclick=()=>save('cells.svg',new XMLSerializer().serializeToString(svg),'image/svg+xml')
}
view.onchange=group.onchange=search.oninput=draw
draw()
