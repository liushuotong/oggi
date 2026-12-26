host.innerHTML = '<fieldset><legend>选择集合，默认显示全部成员</legend></fieldset><label><input type="checkbox" id="exact">只属于选中集合（互斥交集）</label><input id="search" placeholder="按成员名称搜索" aria-label="成员名称"><div id="status" role="status"></div><button>导出匹配成员 TSV</button><table><thead><tr><th>成员</th><th>所属集合</th></tr></thead><tbody></tbody></table>'
const countAt = (item,group) => Object.hasOwn(data.copies[group],item)?data.copies[group][item]:0
if(data.copies){
  const note=document.createElement('p')
  note.textContent='每组计数 ≥ '+data.minimum+' 时计入交集。原始计数包含未达标的组，重新聚类使用完整计数。'
  host.prepend(note)
  const download=document.createElement('button')
  download.id='downloadCounts'
  download.textContent='导出匹配成员原始计数 TSV'
  $('table').before(download)
  const heading=document.createElement('th')
  heading.textContent='各组原始计数'
  $('thead tr').append(heading)
}
const choices = data.groups.map(name=>{
  const label=document.createElement('label'), input=document.createElement('input')
  input.type='checkbox'
  label.append(input,name)
  $('fieldset').append(label)
  return input
})
function refresh(){
  const groups = data.groups.filter((_,i)=>choices[i].checked)
  const query = $('#search').value.toLowerCase().trim()
  const rows = data.rows.filter(([id,sets])=>id.toLowerCase().includes(query) &&
    groups.every(g=>sets.includes(g)) && (!groups.length || !$('#exact').checked || sets.length===groups.length))
  $('#status').textContent = rows.length+' / '+data.rows.length+' 个成员'+(rows.length>200?'，预览前 200 个':'')
  $('tbody').replaceChildren()
  for(const [item,sets] of rows.slice(0,200)){
    const tr=$('tbody').insertRow()
    tr.insertCell().textContent=item
    tr.insertCell().textContent=sets.join(' · ')
    if(data.copies)tr.insertCell().textContent=data.groups.map(g=>g+' × '+countAt(item,g)).join(' · ')
  }
  if(data.copies){
    const download=$('#downloadCounts')
    download.disabled=!rows.length
    download.onclick=()=>tsv('matched-counts.tsv',[['item',...data.groups],...rows.map(([item])=>[item,...data.groups.map(g=>countAt(item,g))])])
  }
  $('button').disabled=!rows.length
  $('button').onclick=()=>tsv('members.tsv',[['set','item'],...rows.flatMap(([item,sets])=>sets.map(g=>[g,item]))])
}
host.oninput=refresh
refresh()
