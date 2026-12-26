const bar=document.createElement('section')
bar.innerHTML='<div style="display:flex;gap:12px;align-items:baseline"><button id="add">添加网址</button><button id="export">导出收藏 TSV</button><span id="count" role="status"></span></div><div id="editor" hidden><label>名称<input id="name"></label><label>网址<input id="url" type="url"></label><button id="apply">保存</button> <button id="cancel">取消</button><p id="error" role="alert"></p></div><small>更改只在本页保留，请在关闭前导出。</small>'
$('#query').after(bar)
let current
const entries=()=>Array.from(document.querySelectorAll('article'))
function filter(){
 const rows=entries(),q=$('#query').value.toLowerCase().trim()
 for(const row of rows)row.hidden=!(row.querySelector('a').textContent+' '+row.querySelector('p').textContent).toLowerCase().includes(q)
 $('#count').textContent=rows.filter(r=>!r.hidden).length+' / '+rows.length
 $('#export').disabled=!rows.length
}
function edit(row){
 current=row;$('#error').textContent='';$('#editor').hidden=false
 $('#name').value=row?row.querySelector('a').textContent.replace(/ ↗$/,''):''
 $('#url').value=row?row.querySelector('p').textContent:''
 $('#name').focus()
}
function controls(row){
 for(const [title,action] of [['编辑',()=>edit(row)],['移除',()=>{if(current===row)$('#cancel').click();row.remove();filter()}]]){
  const button=document.createElement('button');button.textContent=title
  button.style.cssText='margin:8px 8px 0 0;padding:5px 12px;font-size:14px'
  button.onclick=action;row.append(button)
 }
}
$('#query').oninput=filter
$('#add').onclick=()=>edit(null)
$('#cancel').onclick=()=>{current=null;$('#editor').hidden=true}
$('#apply').onclick=()=>{
 const name=$('#name').value.trim(),raw=$('#url').value.trim()
 let url
 try{url=new URL(raw)}catch{}
 if(!name||!url||!/^https?:\/\//i.test(raw)||!['https:','http:'].includes(url.protocol)||url.username||url.password||/[\s"\\]/.test(raw)){
  $('#error').textContent='请填写名称和有效的 HTTP 或 HTTPS 网址';return
 }
 const row=current||document.createElement('article')
 if(!current){
  const a=document.createElement('a');a.target='_blank';a.rel='noopener noreferrer'
  row.append(a,document.createElement('p'));controls(row);bar.after(row)
 }
 row.querySelector('a').href=url.href;row.querySelector('a').textContent=name+' ↗'
 row.querySelector('p').textContent=url.href
 $('#cancel').click();$('#query').value='';filter()
}
$('#export').onclick=()=>{
 const quote=s=>'"'+s.replaceAll('"','""')+'"'
 const rows=entries().map(r=>[r.querySelector('a').textContent.replace(/ ↗$/,''),r.querySelector('p').textContent].map(quote).join('\t'))
 const a=document.createElement('a');a.download='bookmarks.tsv';a.href=URL.createObjectURL(new Blob(['title\turl\n'+rows.join('\n')+'\n'],{type:'text/tab-separated-values'}));a.click()
 setTimeout(()=>URL.revokeObjectURL(a.href),30000)
}
entries().forEach(controls);filter()
