const host = $('#data'), data = JSON.parse(host.dataset.json)
const style = document.createElement('style')
style.textContent = 'main{max-width:1250px}svg{width:100%;height:auto}fieldset{border:0;padding:0;display:flex;flex-wrap:wrap;gap:12px}fieldset label{min-width:120px;flex:1}select{display:block;padding:14px;margin-top:6px;font:inherit}input[type=checkbox]:not([type=color]){display:inline;width:auto;margin:6px}button{margin:10px 8px 12px 0}table{border-collapse:collapse;background:white;width:100%;table-layout:fixed}td,th{padding:8px;text-align:left;overflow-wrap:anywhere;border-bottom:1px solid #dae4df}#status{color:#086356;font-weight:bold}'
document.head.append(style)
function save(name, text, type) {
  const a = document.createElement('a')
  a.download = name
  a.href = URL.createObjectURL(new Blob([text], {type}))
  a.click()
  setTimeout(() => URL.revokeObjectURL(a.href), 30000)
}
function tsv(name,rows) {
  const quote = v => /["\r\n\t]/.test(v) ? '"' + String(v).replaceAll('"','""') + '"' : String(v)
  save(name, rows.map(row=>row.map(quote).join('\t')).join('\n')+'\n','text/tab-separated-values;charset=utf-8')
}
