// Run with Electron. All pages, inputs, downloads and browser state are isolated.
'use strict'
const {app, nativeImage}=require('electron')
const createBrowser=require('./services/computer-browser.cjs')
const fs=require('node:fs'),p=require('node:path')
const {pathToFileURL}=require('node:url')
const {setTimeout:delay}=require('node:timers/promises')
const assert=require('node:assert/strict')
const http=require('node:http')
const {tmp,cleanup}=require('./smoke-profile.cjs')('browser')
app.setPath('userData',tmp)
app.dock?.hide()
const workspace=p.join(tmp,'project')
fs.mkdirSync(workspace)
const page=p.join(workspace,'sample.html')
fs.writeFileSync(page,`<!doctype html><meta charset="utf-8"><title>Local dataset</title>
<style>body{font:16px sans-serif} #drag{width:130px;height:50px;background:#945;color:white;user-select:none}input,button,select{padding:5px}</style>
<h1>Local observations</h1>
<form><label>Filter <input type="search"></label>
<select aria-label="Group"><option value="all">All</option><option value="a">Alpha</option><option value="b">Beta</option></select>
<button>Apply</button></form>
<p id="status">Ready</p><table><tbody></tbody></table>
<button id="export">Export CSV</button>
<label>File <input type="file" accept=".csv"></label><span id="upload"></span>
<p><input type="password" aria-label="Password" value="masked-password"><input name="api_key" value="masked-credential"></p>
<div id="drag" role="button" aria-label="Drag handle">Drag</div>
<div style="display:flex;gap:25px"><div draggable="true" id="source" role="button" aria-label="Source">Source item</div>
<div id="destination" role="button" aria-label="Destination" style="padding:10px;background:#ddd">Drop here</div></div>
<button id="replace">Replace target</button>
<button id="change">Change in 600ms</button>
<a href="next.html">Next page</a>
<div style="height:1800px">More records</div><p>End of dataset</p>
<script>
const field=document.querySelector('input[type=search]'),group=document.querySelector('select'),rows=document.querySelector('tbody')
const data=[['a','rice'],['b','rice'],['b','barley']]
let result=[]
document.querySelector('form').onsubmit=e=>{
 e.preventDefault()
 result=data.filter(([g,s])=>s.includes(field.value)&&(group.value==='all'||g===group.value))
 rows.replaceChildren()
 for(const [g,s] of result){
   const tr=rows.insertRow()
   tr.insertCell().textContent=g
   tr.insertCell().textContent=s
 }
 document.querySelector('#status').textContent='Found '+result.length+' entries'
}
document.querySelector('#export').onclick=()=>{
 const link=document.createElement('a')
 link.download='table.csv'
 link.href=URL.createObjectURL(new Blob(['group,species\\n'+result.map(r=>r.join(',')).join('\\n')+'\\n'],{type:'text/csv'}))
 link.click()
}
document.querySelector('input[type=file]').onchange=e=>document.querySelector('#upload').textContent=e.target.files[0].name
const handle=document.querySelector('#drag')
handle.onpointerdown=e=>handle.setPointerCapture(e.pointerId)
handle.onpointermove=e=>{if(e.buttons===1)handle.textContent='Moved handle'}
document.querySelector('#source').ondragstart=e=>e.dataTransfer.setData('text/plain','dragged data')
document.querySelector('#destination').ondragover=e=>e.preventDefault()
document.querySelector('#destination').ondrop=e=>{
 e.preventDefault()
 e.currentTarget.textContent=e.dataTransfer.getData('text/plain')
}
document.querySelector('#change').onclick=()=>setTimeout(()=>{
 const el=document.querySelector('#replace')
 el.replaceWith(el.cloneNode(true))
},600)
</script>`)
fs.writeFileSync(p.join(workspace,'next.html'),'<!doctype html><title>Next</title><p>Second page</p>')
fs.writeFileSync(p.join(tmp,'other.html'),'outside')
fs.mkdirSync(p.join(workspace,'Downloads'))
fs.writeFileSync(p.join(workspace,'Downloads','table.csv'),'existing')
const server=http.createServer((req,res)=>{
 if(req.url==='/export.csv'){
  res.writeHead(200,{'Content-Type':'text/csv','Content-Disposition':'attachment; filename="data.csv"'})
  res.end('id,value\n1,5\n');return
 }
 if(req.url==='/blocked'){
  res.writeHead(200,{'Content-Type':'application/octet-stream','Content-Disposition':'attachment; filename="blocked.exe"'})
  res.end('not executable');return
 }
 if(req.url==='/submit'&&req.method==='POST'){
  let body=''
  req.on('data',chunk=>body+=chunk)
  req.on('end',()=>res.end('<p>Submission '+(body==='species=rice'?'received':'failed')+'</p>'))
  return
 }
 res.writeHead(200,{'Content-Type':'text/html; charset=utf-8'})
 res.end(`<!doctype html><title>HTTP demo</title>
 <form method="post" action="/submit"><input aria-label="Species" name="species"><button>Submit</button></form>
 <input type="password" value="sensitive" style="position:absolute;top:250px;left:250px;width:120px">
 <a href="/export.csv">Download</a>
 <a href="/blocked">Blocked</a>
 <a href="/popup" target="_blank">Popup</a>
 <button onclick="Notification.requestPermission().then(p=>this.textContent='Permission '+p)">Request permission</button>
 <p>Restricted world</p>
 <script>
 document.querySelector('p').textContent=typeof require==='undefined'&&typeof window.oggi==='undefined'?'Page isolated':'Page unsafe'
 setTimeout(()=>document.body.append('Delayed text'),350)
 </script>`)
})
let takeover=0
const browser=createBrowser({workspace,show:false,onTakeover:()=>takeover++})
let s
function el(name){
 const item=s.elements.find(x=>x.name===name)
 assert(item,'Missing '+name+' in '+JSON.stringify(s?.elements?.map(x=>x.name)))
 return item
}
async function perform(op,args={}){
 s=await browser.perform({op,snapshot:s?.snapshot,...args})
 return s
}
async function check(){
 await assert.rejects(perform('open',{url:pathToFileURL(p.join(tmp,'other.html')).href}))
 await assert.rejects(perform('open',{url:'javascript:void(0)'}))
 await assert.rejects(perform('open',{url:'https://user:pass@example.invalid'}))
 await perform('open',{url:pathToFileURL(page).href,screenshot:true})
 assert.equal(s.title,'Local dataset')
 assert(!JSON.stringify({...s,png:''}).includes('masked-'))
 assert(!s.elements.some(row=>row.name==='Password'))
 assert(s.png)
 assert.deepEqual(nativeImage.createFromBuffer(Buffer.from(s.png,'base64')).getSize(),{width:s.width,height:s.height})
 const first=s.snapshot
 await perform('type',{ref:el('Filter').ref,text:'wrong'})
 assert.equal(el('Filter').value,'wrong')
 await assert.rejects(perform('type',{snapshot:first,ref:el('Filter').ref,text:'stale'}),/stale/i)
 await perform('type',{ref:el('Filter').ref,text:'ri'})
 await perform('type',{text:'ce',replace:false})
 assert.equal(el('Filter').value,'rice')
 await perform('select',{ref:el('Group').ref,text:'Beta'})
 assert.equal(el('Group').value,'b')
 await perform('key',{ref:el('Filter').ref,key:'Enter'})
 await perform('wait',{text:'Found 1 entries',seconds:2})
 assert(s.text.includes('rice')&&!s.text.includes('barley'))
 await perform('click',{ref:el('Export CSV').ref})
 if(!s.downloads.length)await perform('wait',{seconds:.7})
 assert.equal(s.downloads.length,1,JSON.stringify(s.notice))
 const file=s.downloads[0].path
 assert.equal(p.dirname(file),p.join(workspace,'Downloads'))
 assert.equal(fs.readFileSync(file,'utf8'),'group,species\nb,rice\n')
 assert.equal(fs.readFileSync(p.join(workspace,'Downloads','table.csv'),'utf8'),'existing')
 await perform('upload',{ref:el('File').ref,file})
 assert(s.text.includes(p.basename(file)))
 await assert.rejects(perform('upload',{ref:el('File').ref,file:workspace}))
 console.log('Browser: local file, protected inputs, PNG, type, select, Enter, wait, CSV and upload passed')
 const box=el('Drag handle').bounds
 await perform('drag',{x:box.x+10,y:box.y+10,to_x:box.x+110,to_y:box.y+30})
 assert(s.text.includes('Moved handle'))
 const source=el('Source').bounds,dest=el('Destination').bounds
 await perform('drag',{x:source.x+12,y:source.y+6,to_x:dest.x+20,to_y:dest.y+12})
 assert(s.text.includes('dragged data'),'Expected HTML drag and drop')
 const b=el('Change in 600ms').bounds
 await perform('click',{x:b.x+4,y:b.y+4})
 await delay(750)
 await assert.rejects(perform('click',{ref:el('Replace target').ref}),/changed|stale/i)
 await perform('observe')
 await perform('click',{ref:el('Next page').ref})
 assert.equal(s.title,'Next')
 await perform('back')
 assert.equal(s.title,'Local dataset')
 await perform('forward')
 assert.equal(s.title,'Next')
 await perform('back')
 await perform('scroll',{direction:'down',amount:800})
 assert(s.scrollY>0)
 assert.equal(takeover,0,'Synthetic input must not cause takeover')
 browser.target().webContents.emit('before-input-event',{}, {type:'keyDown',key:'Escape'})
 assert.equal(takeover,1)
 await assert.rejects(perform('observe'),/TAKEOVER/)
 await perform('observe',{resume:true})
 await perform('close')
 assert(!browser.isOpen())
 console.log('Browser: drag, coordinates, stale identity, navigation history, scroll and takeover passed')
 await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve))
 const url='http://127.0.0.1:'+server.address().port
 await perform('open',{url:url+'/?token=not-for-display'})
 assert(s.text.includes('Page isolated'))
 assert(!s.url.includes('not-for-display'))
 await perform('wait',{text:'Delayed text',seconds:2})
 const image=await perform('screenshot')
 const bitmap=nativeImage.createFromBuffer(Buffer.from(image.png,'base64')).toBitmap()
 const offset=4*(image.width*260+265)
 assert.deepEqual([...bitmap.subarray(offset,offset+4)],[38,38,38,255])
 await assert.rejects(perform('click',{x:265,y:260}),/Protected/)
 await perform('click',{ref:el('Request permission').ref})
 await perform('wait',{text:'Permission denied',seconds:2})
 await perform('click',{ref:el('Popup').ref})
 assert(s.notice?.includes('popup'))
 await perform('click',{ref:el('Blocked').ref})
 assert(s.notice?.includes('blocked'))
 assert(!fs.existsSync(p.join(workspace,'Downloads','blocked.exe')))
 await perform('click',{ref:el('Download').ref})
 if(!s.downloads.length)await perform('wait',{seconds:.7})
 assert.equal(fs.readFileSync(s.downloads[0].path,'utf8'),'id,value\n1,5\n')
 await perform('type',{ref:el('Species').ref,text:'rice'})
 await perform('click',{ref:el('Submit').ref})
 assert(s.text.includes('Submission received'))
 assert.equal(takeover,1)
 await perform('open',{url:url+'/export.csv'})
 assert.equal(s.downloads.length,1)
 assert.notEqual(p.basename(s.downloads[0].path),'data.csv')
 assert.equal(fs.readFileSync(s.downloads[0].path,'utf8'),'id,value\n1,5\n')
 const waiting=perform('wait',{text:'should never arrive',seconds:4})
 await delay(50)
 browser.target().webContents.sendInputEvent({type:'mouseDown',button:'left',x:70,y:70,clickCount:1})
 await assert.rejects(waiting,/TAKEOVER/)
 assert.equal(takeover,2)
 await perform('observe',{resume:true})
 assert(s.text.includes('Submission received'))
 await perform('close')
 console.log('Browser: isolated HTTP profile, real form POST, protected fields, permission denial, blocked popup and executable, download and takeover passed')
}
app.on('window-all-closed',()=>{})
app.whenReady().then(async()=>{
 let code=0
 try{await check()}catch(e){console.error(e);code=1}
 finally{browser.close();server.close();server.closeAllConnections();if(!code)cleanup();app.exit(code)}
})
