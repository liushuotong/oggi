// The TSV comes from Rust's csv writer. Index complete records, including quoted newlines.
{
const bytes = Uint8Array.from(atob($('#source').textContent), c=>c.charCodeAt(0))
$('#source').remove()
const raw = new TextDecoder().decode(bytes)
const offsets=[0]
let quoted=false
for(let i=0;i<raw.length;i++){
  if(raw[i]==='"') quoted=!quoted
  if(!quoted && raw[i]==='\n') offsets.push(i+1)
}
if(offsets.at(-1)<raw.length)offsets.push(raw.length)
function record(i){return raw.slice(offsets[i],offsets[i+1])}
function cells(i){
  const line=record(i).replace(/\r?\n$/,'')
  if(!line.includes('"'))return line.split('\t')
  let q=false,value='',row=[]
  for(let j=0;j<line.length;j++){
    const c=line[j]
    if(c==='"'){
      if(q&&line[j+1]==='"'){j++;value+='"'}else q=!q
    }else if(!q&&c==='\t'){row.push(value);value=''}
    else value+=c
  }
  row.push(value)
  return row
}
const heads=cells(0), count=offsets.length-2
heads.forEach((text,i)=>$('#column').add(new Option(text,String(i))))
const table=$('tbody'), pageSize=100
let selected=[],number=0
function draw(){
  const start=number*pageSize,end=Math.min(selected.length,start+pageSize)
  const fragment=document.createDocumentFragment()
  for(let i=start;i<end;i++){
    const tr=document.createElement('tr')
    for(const cell of cells(selected[i])){
      const td=document.createElement('td')
      td.textContent=cell
      tr.append(td)
    }
    fragment.append(tr)
  }
  table.replaceChildren(fragment)
  $('#total').textContent='匹配 '+selected.length+' / '+count+' 行'+(end?' · 当前 '+(start+1)+'–'+end:'')
  $('#prev').disabled=!number
  $('#next').disabled=end>=selected.length
  $('#save').disabled=!selected.length
  $('#grid').scrollTop=0
}
const kinds=$('#kinds').textContent
let sort=-1,direction=0
const headers=Array.from($('thead').rows[0].cells)
const metric=$('#metric'),lower=$('#lower'),upper=$('#upper')
headers.forEach((th,i)=>{
  if(kinds[i]!=='t')metric.add(new Option(heads[i],String(i)))
  const button=document.createElement('button')
  button.className='sort'
  button.title='点击依次升序、降序、恢复原顺序'
  button.onclick=()=>{
    direction=sort!==i?1:direction===1?-1:0
    sort=direction?i:-1
    filter()
  }
  th.replaceChildren(button)
})
$('#limits').hidden=metric.options.length===1
function numeric(s,k){
  if(kinds[k]==='i')return /^[+-]?\d{1,39}$/.test(s)?BigInt(s):null
  if(!/^[+-]?(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?$/i.test(s))return null
  const n=Number(s)
  return Number.isFinite(n)?n:null
}
// Run only when the disclosure is open. No filtering or sorting of the source data.
const baseline=JSON.parse(atob($('#baseline').textContent))
const summary=$('#columnSummary'),field=$('#profileField'),result=$('#profileResult')
heads.forEach((name,i)=>field.add(new Option(name,String(i))))
let report=[]
function profile(){
  if(!summary.open)return
  const k=Number(field.value),isNumeric=kinds[k]!=='t'
  const all=baseline[k]
  let present=0,zeros=isNumeric?0:null,min=null,max=null,low,high
  if(selected.length===count){
    ;[present,zeros,min,max]=all
  }else for(const i of selected){
    const s=cells(i)[k]
    if(s==='')continue
    present++
    if(!isNumeric)continue
    const x=numeric(s,k)
    if(x===0||x===0n)zeros++
    if(min===null||x<low){min=s;low=x}
    if(max===null||x>high){max=s;high=x}
  }
  const row=(scope,n,[filled,zero,lo,hi])=>[scope,heads[k],n,filled,n-filled,filled?zero:null,lo,hi]
  report=[['scope','field','rows','present','missing','zero','min','max'],
          row('all',count,all),row('matched',selected.length,[present,zeros,min,max])]
  result.replaceChildren()
  for(const [scope,,n,filled,empty,zero,lo,hi] of report.slice(1)){
    const p=document.createElement('p')
    p.textContent=(scope==='all'?'全部':'匹配')+' '+n+' 行 · 有值 '+filled+' · 缺失 '+empty+
      (isNumeric?' · 零值 '+(zero??'—')+' · 范围 '+(lo===null?'—':lo+' 至 '+hi):'')
    result.append(p)
  }
  $('#saveProfile').disabled=!!$('#problem').textContent
}
summary.ontoggle=field.onchange=profile
$('#saveProfile').onclick=()=>{
  const a=document.createElement('a')
  const escape=x=>/["\n\r\t]/.test(x)?'"'+String(x).replaceAll('"','""')+'"':x
  a.href=download(report.map(row=>row.map(escape).join('\t')+'\n'))
  a.download=$('#complete').download.replace('.tsv','-profile.tsv')
  a.click()
  setTimeout(()=>URL.revokeObjectURL(a.href),5000)
}
function filter(){
  const q=$('#filter').value.toLowerCase(),key=Number($('#column').value),mode=$('#match').value
  const k=Number(metric.value),a=lower.value.trim(),b=upper.value.trim()
  const lo=a?numeric(a,k):null,hi=b?numeric(b,k):null
  const range=k>=0&&!!(a||b)
  const error=range&&((a&&lo===null)||(b&&hi===null))?(kinds[k]==='i'?'请输入整数':'请输入有限数值'):
    range&&lo!==null&&hi!==null&&lo>hi?'下限不能大于上限':''
  $('#problem').textContent=error
  headers.forEach((th,i)=>{
    th.setAttribute('aria-sort',sort!==i?'none':direction===1?'ascending':'descending')
    th.firstChild.textContent=heads[i]+(sort!==i?' ↕':direction===1?' ↑':' ↓')
  })
  selected=[]
  const keys=sort>=0?new Array(count+1):null
  for(let i=1;!error&&i<=count;i++){
    const search=q||mode!=='contains'
    if(!search&&!range&&!keys){selected.push(i);continue}
    const row=cells(i)
    if(search&&!(key<0?row:[row[key]]).some(x=>mode==='empty'?x==='':mode==='exact'?x.toLowerCase()===q:x.toLowerCase().includes(q)))continue
    if(range){
      const x=numeric(row[k],k)
      if(x===null||(lo!==null&&x<lo)||(hi!==null&&x>hi))continue
    }
    if(keys)keys[i]=row[sort]===''?null:kinds[sort]==='t'?row[sort]:numeric(row[sort],sort)
    selected.push(i)
  }
  if(keys)selected.sort((i,j)=>{
    const a=keys[i],b=keys[j]
    if(a===b)return i-j
    if(a===null||b===null)return a===null?1:-1
    return (a<b?-1:1)*direction
  })
  number=0
  $('#filter').disabled=mode==='empty'
  profile()
  draw()
}
metric.onchange=()=>{
  lower.value=upper.value=''
  lower.disabled=upper.disabled=metric.value==='-1'
  filter()
}
lower.oninput=upper.oninput=$('#filter').oninput=$('#column').onchange=$('#match').onchange=filter
$('#prev').onclick=()=>{number--;draw()}
$('#next').onclick=()=>{number++;draw()}
$('#clear').onclick=()=>{$('#column').value='-1';$('#match').value='contains';$('#filter').value='';sort=-1;direction=0;metric.value='-1';metric.onchange()}
function download(parts){return URL.createObjectURL(new Blob(parts,{type:'text/tab-separated-values;charset=utf-8'}))}
$('#complete').href=download([bytes])
$('#save').onclick=()=>{
  const a=document.createElement('a'),chunks=[record(0)]
  for(let i=0;i<selected.length;i+=4096)chunks.push(selected.slice(i,i+4096).map(record).join(''))
  a.href=download(chunks)
  a.download=$('#complete').download.replace('.tsv','-filtered.tsv')
  a.click()
  setTimeout(()=>URL.revokeObjectURL(a.href),5000)
}
filter()
}
