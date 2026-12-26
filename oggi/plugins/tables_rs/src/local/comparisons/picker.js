{
const grid=$('table'),heads=Array.from(grid.tHead.rows[0].cells).slice(1)
const rows=Array.from(grid.tBodies[0].rows)
const names=heads.map(th=>th.textContent)
const cells=rows.map(row=>Array.from(row.cells).slice(1))
const initial=names.map((_,i)=>i)
let order=initial.slice()
const visible=()=>order.filter(i=>selected.has(i))
const moving=$('#moving')
function controls(){
  const at=moving.selectedIndex
  $('#earlier').disabled=at<=0
  $('#later').disabled=at<0||at===moving.options.length-1
  moving.disabled=at<0
}
moving.onchange=controls
function reorder(next){
  if(next.every((id,k)=>id===order[k]))return
  order=next
  const header=grid.tHead.rows[0]
  for(const i of order){
    header.append(heads[i])
    grid.tBodies[0].append(rows[i])
    for(const j of order)rows[i].append(cells[i][j])
  }
}
function move(delta){
  const ids=visible(),k=moving.selectedIndex
  if(k<0||k+delta<0||k+delta>=ids.length)return
  const a=order.indexOf(ids[k]),b=order.indexOf(ids[k+delta])
  const next=order.slice()
  next[a]=order[b];next[b]=order[a]
  reorder(next);paint()
}
$('#earlier').onclick=()=>move(-1)
$('#later').onclick=()=>move(1)
$('#natural').onclick=()=>{reorder(initial.slice());paint()}
const marked=new Set()
const selected=new Set(names.map((n,i)=>i))
function paint(){
  rows.forEach((row,i)=>{
    row.hidden=!selected.has(i)
    heads[i].hidden=!selected.has(i)
    heads[i].classList.toggle('mark',marked.has(i))
    heads[i].querySelector('button').setAttribute('aria-pressed',String(marked.has(i)))
    row.cells[0].classList.toggle('mark',marked.has(i))
    for(let j=0;j<rows.length;j++){
      const td=cells[i][j]
      td.hidden=!selected.has(j)
      td.classList.toggle('focus',marked.has(i)||marked.has(j))
    }
  })
  const previous=moving.value
  moving.replaceChildren(...visible().map(i=>new Option(names[i],String(i))))
  if(previous!==''&&selected.has(Number(previous)))moving.value=previous
  controls()
  $('#summary').textContent='显示 '+selected.size+' / '+names.length+' 组 · 已高亮 '+marked.size+' 组'
  $('#saveView').disabled=$('#exportView').disabled=!selected.size
}
function toggle(i){
  if(marked.has(i))marked.delete(i);else marked.add(i)
  paint()
}
names.forEach((n,i)=>{
  const b=document.createElement('button')
  b.textContent=n;b.title='切换行列高亮';b.onclick=()=>toggle(i)
  heads[i].replaceChildren(b)
  const label=document.createElement('label'),input=document.createElement('input')
  input.type='checkbox';input.checked=true
  input.onchange=()=>{if(input.checked)selected.add(i);else selected.delete(i);paint()}
  label.append(input,document.createTextNode(n));$('#choices').append(label)
})
$('#groupfilter').oninput=e=>{
  Array.from($('#choices').children).forEach((label,i)=>label.hidden=!names[i].toLowerCase().includes(e.target.value.toLowerCase()))
}
$('#all').onclick=()=>{
  reorder(initial.slice())
  marked.clear()
  $('#groupfilter').value=''
  Array.from($('#choices').children).forEach((label,i)=>{label.hidden=false;label.firstChild.checked=true;selected.add(i)})
  paint()
}
$('#exportView').onclick=()=>{
  const tsv=s=>/[\t"\r\n]/.test(s)?'"'+s.replaceAll('"','""')+'"':s
  const ids=visible()
  const lines=[['group',...ids.map(i=>names[i])],...ids.map(i=>[names[i],...ids.map(j=>{
    const td=cells[i][j];return td.dataset.value??td.textContent
  })])]
  const a=document.createElement('a')
  a.href=URL.createObjectURL(new Blob([lines.map(line=>line.map(tsv).join('\t')).join('\n')+'\n'],{type:'text/tab-separated-values;charset=utf-8'}))
  a.download='coverage-selected.tsv';a.click()
  setTimeout(()=>URL.revokeObjectURL(a.href),5000)
}
function snapshot(){
  return {version:1,groups:names,visible:visible().map(i=>names[i]),highlighted:names.filter((_,i)=>marked.has(i))}
}
function restore(view){
  const valid=a=>Array.isArray(a)&&new Set(a).size===a.length&&a.every(x=>names.includes(x))
  if(view?.version!==1||Object.keys(view).length!==4||!valid(view.groups)||view.groups.length!==names.length||!valid(view.visible)||!view.visible.length||!valid(view.highlighted))throw Error('视图版本或分组不匹配')
  marked.clear();selected.clear()
  $('#groupfilter').value=''
  names.forEach((name,i)=>{
    if(view.highlighted.includes(name))marked.add(i)
    if(view.visible.includes(name))selected.add(i)
    const label=$('#choices').children[i]
    label.hidden=false;label.firstChild.checked=selected.has(i)
  })
  const queue=view.visible.map(n=>names.indexOf(n))
  let cursor=0
  reorder(initial.map(i=>selected.has(i)?queue[cursor++]:i))
  paint()
  $('#notice').textContent='已按组名恢复视图和顺序'
}
$('#saveView').onclick=()=>{
  const a=document.createElement('a')
  a.href=URL.createObjectURL(new Blob([JSON.stringify(snapshot(),null,2)],{type:'application/json'}))
  a.download='coverage-view.json';a.click()
  setTimeout(()=>URL.revokeObjectURL(a.href),5000)
  $('#notice').textContent='视图仅保存组名、选择和高亮'
}
$('#loadView').onclick=()=>$('#viewFile').click()
$('#viewFile').onchange=async e=>{
  const file=e.target.files[0];e.target.value=''
  if(!file)return
  try{
    if(file.size>1048576)throw Error()
    restore(JSON.parse(await file.text()))
  }catch{$('#notice').textContent='无法载入。请检查视图格式、版本、组名和文件大小（上限 1 MiB）。'}
}
const saved=$('#summary').dataset.view
if(saved)restore(JSON.parse(new TextDecoder().decode(Uint8Array.from(atob(saved),c=>c.charCodeAt(0)))))
else paint()
}
