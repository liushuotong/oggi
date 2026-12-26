host.innerHTML='<fieldset><label>分组<select id="group"></select></label><label>指标<select id="metric"></select></label><label>排序<select id="order"><option value="0">原始顺序</option><option value="2">有效数降序</option><option value="3">缺失数降序</option><option value="4">均值降序</option><option value="6">中位数降序</option></select></label></fieldset><p id="status" role="status"></p><button>导出匹配行 TSV</button><div style="overflow:auto"><table style="min-width:700px"><thead><tr></tr></thead><tbody></tbody></table></div><p>NA 表示没有可用值或样本不足。只汇总已计算的数据。</p>'
const filters=[$('#group'),$('#metric')]
filters.forEach((select,i)=>{
  select.add(new Option('全部',''))
  for(const value of new Set(data.rows.map(row=>row[i])))select.add(new Option(value,value))
})
for(const name of ['分组','指标','有效数','缺失数','均值','样本标准差','中位数']){
  const th=document.createElement('th')
  th.textContent=name
  $('thead tr').append(th)
}
function refresh(){
  const rows=data.rows.filter(row=>filters.every((f,i)=>!f.value||f.value===row[i]))
  const index=Number($('#order').value)
  if(index)rows.sort((a,b)=>a[index]===b[index]?0:a[index]==='NA'?1:b[index]==='NA'?-1:Number(b[index])-Number(a[index]))
  $('#status').textContent=rows.length+' / '+data.rows.length+' 行'+(rows.length>500?'，预览前 500 行':'')
  $('tbody').replaceChildren()
  for(const row of rows.slice(0,500)){
    const tr=$('tbody').insertRow()
    row.forEach((value,i)=>tr.insertCell().textContent=i<2||value==='NA'?value:Number(Number(value).toPrecision(6)))
  }
  $('button').disabled=!rows.length
  $('button').onclick=()=>tsv('summary.tsv',[data.columns,...rows])
}
host.onchange=refresh
refresh()
