// End-to-end local desktop with a deterministic tool-calling endpoint.
// Neither test page nor model service requires network access outside loopback.
'use strict'
const {app,BrowserWindow}=require('electron')
const fs=require('node:fs'),p=require('node:path'),http=require('node:http'),assert=require('node:assert/strict')
const {pathToFileURL}=require('node:url')
const delay=ms=>new Promise(r=>setTimeout(r,ms))
const {tmp,cleanup}=require('./smoke-profile.cjs')('cu-integration')
const project=p.join(tmp,'demo'),cfg=p.join(tmp,'config/oggi'),state=p.join(tmp,'state')
const page=p.join(project,'samples.html')
const url=pathToFileURL(page).href
for(const x of [cfg,project,state])fs.mkdirSync(x,{recursive:true})
Object.assign(process.env,{HOME:tmp,USERPROFILE:tmp,XDG_STATE_HOME:state,XDG_CONFIG_HOME:p.dirname(cfg),OGGI_AGENT_PROVIDER:'api',OGGI_TEST_NO_NOTIFICATIONS:'1'})
delete process.env.CODEX_HOME
app.setPath('userData',tmp);app.dock?.hide()
const fixture=`<!doctype html><meta charset="utf-8"><title>Plant samples</title>
<style>body{max-width:840px;margin:56px auto;font:17px system-ui;color:#142c35}h1{font-size:32px}p{color:#526975}button,input,select{font:inherit;padding:9px 15px;border:1px solid #a1b1be;border-radius:8px;background:white}button{background:#0e5453;color:#fff;cursor:pointer}table{margin:26px 0;border-collapse:collapse;width:100%}td,th{padding:12px 16px;text-align:left;border-bottom:1px solid #e1e9ec}th{background:#f2f6f7}</style>
<h1>Plant samples</h1><p>Synthetic demonstration dataset</p>
<label>Sample filter <input type="search" placeholder="Search"></label>
<select aria-label="Tissue"><option>All</option><option>Root</option><option>Leaf</option></select>
<button id="apply">Apply</button>
<table><thead><tr><th>Sample</th><th>Tissue</th><th>Reads</th></tr></thead><tbody></tbody></table><button id="download">Export CSV</button><p id="count"></p>
<script>
const rows=[['P01','Root',32],['P02','Leaf',14],['P03','Root',48],['Q01','Root',17],['S01','Stem',63]]
let current
function draw(){
 const q=document.querySelector('input').value.toLowerCase(),t=document.querySelector('select').value
 current=rows.filter(r=>r[0].toLowerCase().includes(q)&&(t==='All'||r[1]===t))
 const body=document.querySelector('tbody');body.replaceChildren()
 for(const row of current){const tr=body.insertRow();for(const cell of row)tr.insertCell().textContent=cell}
 document.querySelector('#count').textContent=current.length+' samples shown'
}
draw()
document.querySelector('#apply').onclick=draw
document.querySelector('#download').onclick=()=>{
 const link=document.createElement('a');link.download='selected.csv'
 link.href=URL.createObjectURL(new Blob(['Sample,Tissue,Reads\\n'+current.map(row=>row.join(',')+'\\n').join('')],{type:'text/csv'}))
 link.click();document.querySelector('#count').textContent='Exported '+current.length+' samples'
}
</script>`
fs.writeFileSync(page,fixture)
const expected='Sample,Tissue,Reads\nP01,Root,32\nP03,Root,48\n'
const destination=p.join(project,'Downloads/selected.csv')
const errors=[]
let task='native',step=0,completion,visibleState,screenshotSeen=false
const endpoint=http.createServer((req,res)=>{
 let input=''
 req.on('data',chunk=>input+=chunk)
 req.on('end',()=>{
  try{
   const body=JSON.parse(input),last=body.messages.at(-1)
   const available=body.tools?.some(item=>item.function?.name==='computer_use')
   function reply(message){
    res.writeHead(200,{'Content-Type':'application/json'})
    res.end(JSON.stringify({choices:[{message}]}))
   }
   if(task==='disabled'||task==='plan'){
    assert(!available,'Disabled and plan-only turns cannot control the computer.')
    return reply({content:'No UI actions sent.'})
   }
   if(task==='fallback'&&available){
    res.writeHead(400,{'Content-Type':'application/json'});res.end(JSON.stringify({error:{message:'unsupported tools parameter'}}));return
   }
   if(task!=='fallback')assert(available,'Missing tool')
   const result=body.messages.slice().reverse().find(m=>m.role==='tool'||typeof m.content==='string'&&m.content.startsWith('Tool observation:'))
   let view
   if(step&&result){
    if(result.content.includes("Tool error:"))throw Error(result.content.slice(0,210))
    view=JSON.parse(result.content.replace(/^Tool observation:\s*/,''))
    if(view.error)throw Error(view.error)
    assert(!('png' in view))
   }
   const target=name=>{
    const element=view.elements.find(x=>x.name===name)
    if(!element)throw Error('Missing '+name+' in '+JSON.stringify(view.elements.map(x=>x.name)))
    return {snapshot:view.snapshot,ref:element.ref}
   }
   function command(args){
    console.log(task,step,args.op)
    step++
    if(task==='fallback')return reply({content:JSON.stringify({action:'computer_use',...args})})
    reply({content:null,tool_calls:[{type:'function',id:'call-'+task+'-'+step,function:{name:'computer_use',arguments:JSON.stringify(args)}}]})
   }
   if(task==='mac'){
    if(!step)return command({op:'open',app:'com.apple.calculator'})
    const button=['All Clear','1','2','Add','3','0','Equals'][step-1]
    if(button)return command({op:'click',...target(button)})
    if(step===8)return command({op:'screenshot',ocr:true})
    assert(view.elements.some(e=>e.name==='42'||e.value==='42')||view.text.includes('42'))
    return reply({content:'Calculator result 42'})
   }
   if(!step)return command({op:'open',url})
   if(task==='fallback'){
    if(step===1)return command({op:'click',...target('Apply')})
    assert(view.text.includes('5 samples shown'))
    return reply({content:'Text fallback read 5 samples.'})
   }
   if(task==='takeover'){
    if(step===1)return command({op:'wait',text:'not yet present',seconds:12})
    throw Error('Model called after takeover')
   }
   if(step===1)return command({op:'type',...target('Sample filter'),text:'P'})
   if(step===2)return command({op:'select',...target('Tissue'),text:'Root'})
   if(step===3)return command({op:'click',...target('Apply')})
   if(step===4){
    assert(view.text.includes('2 samples shown'))
    return command({op:'screenshot'})
   }
   if(step===5){
    screenshotSeen=last.content[1]?.image_url?.url?.startsWith('data:image/png;base64,')
    assert(screenshotSeen,'Next model request did not get the requested screenshot')
    return command({op:'click',...target('Export CSV')})
   }
   if(step===6&&!view.downloads?.length)return command({op:'wait',seconds:.6})
   assert(!input.includes('data:image/png;base64,'),'Screenshot replayed into later context')
   if(view.downloads?.length){
    assert(view.downloads.some(x=>x.path===destination&&x.bytes>0))
    return command({op:'open',url:pathToFileURL(destination).href})
   }
   assert(view.text.includes('P01,Root,32')&&view.text.includes('P03,Root,48'))
   reply({content:'Verified export of 2 samples.'})
  }catch(e){errors.push(e.message);console.error(e.message.slice(0,480));res.writeHead(400);res.end('{}')}
 })
})
fs.writeFileSync(p.join(cfg,'desktop.json'),JSON.stringify({folder:project,typing:false,language:'zh',dark:true,computerShow:false}))
endpoint.listen(0,'127.0.0.1',()=>{
 const live=process.env.OGGI_CU_LOCAL_TEST_PORT
 fs.writeFileSync(p.join(cfg,'api.json'),JSON.stringify({provider:'openai',model:live?'deepseek-flash':'offline',api_key:'',base_url:'http://127.0.0.1:'+(live||endpoint.address().port)+'/v1'}))
 fs.writeFileSync(p.join(cfg,'api-active.json'),JSON.stringify('openai'))
})
app.once('browser-window-created',(_,win)=>{
 win.hide()
 const web=win.webContents
 web.setBackgroundThrottling(false)
 web.on('console-message',e=>{if(e.level==='error')errors.push(e.message)})
 const js=code=>web.executeJavaScript(code)
 const wait=async (test,label,seconds=20)=>{
  const until=Date.now()+seconds*1000
  while(Date.now()<until&&!errors.length){if(await test())return;await delay(70)}
  throw Error('Waiting for '+label+' '+errors.join(' ').slice(0,260))
 }
 const el=s=>'document.querySelector('+JSON.stringify(s)+')'
 const click=async s=>{await wait(()=>js('!!'+el(s)),s);await js(el(s)+'.click()');await delay(90)}
 const chat='.chat .composer textarea'
 const send=async text=>{
  step=0
  await js(el(chat)+'.focus();document.execCommand("insertText",false,'+JSON.stringify(text)+')')
  await click('.chat .send:not([disabled])')
 }
 const done=async (text,seconds)=>wait(()=>js('document.querySelector(".chat")?.innerText.includes('+JSON.stringify(text)+')&&!document.querySelector(".chat .send.stop")'),text,seconds)
 const shot=async name=>{
  if(!process.env.OGGI_SCREENSHOTS)return
  await delay(220)
  fs.writeFileSync(p.join(process.env.OGGI_SCREENSHOTS,name+'.png'),(await web.capturePage()).resize({width:1120}).toPNG())
 }
 const fresh=async()=>{await click('aside .nav');await wait(()=>js('!!document.querySelector(".welcome")'),'empty chat')}
 web.once('did-finish-load',async()=>{
  let ok=false
  try{
   await wait(()=>js('!!'+el(chat)),'composer')
   const live=process.env.OGGI_CU_LOCAL_TEST_PORT
   const status=await js('window.oggi.call("computerSystem")')
   console.log('Native capabilities',status)
   await send('用电脑操作打开这个本地 HTML 页面 '+url+' 。通过页面表单在 Sample filter 输入 P，Tissue 选 Root，点击 Apply，然后点击 Export CSV。用页面返回的文件记录核对导出结果，报告样本编号和 Reads 合计。只用 computer_use，不运行命令或写代码。')
   if(live){
    await wait(()=>fs.existsSync(destination)&&fs.statSync(destination).size>0,'model driven CSV',300)
    await wait(()=>js('!!document.querySelector(".msg.agent")&&!document.querySelector(".send.stop")'),'model final answer',180)
    const answer=await js('document.querySelector(".msg.agent:last-of-type")?.innerText||document.querySelector(".msg.agent").innerText')
    assert(answer.includes('P01')&&answer.includes('P03')&&answer.includes('80'),'Wrong summary '+answer.slice(0,180))
   }else await done('Verified export')
   assert.equal(fs.readFileSync(destination,'utf8'),expected)
   assert.deepEqual(fs.readdirSync(p.dirname(destination)),['selected.csv'])
   assert(await js('!!document.querySelector(".cuStrip img")'))
   await shot(live?'live-chat':'browser-chat')
   await click('.cuStrip .grow')
   await wait(()=>js('!!document.querySelector(".cuReview img")'),'local preview')
   await shot(live?'live-preview':'browser-preview')
   await click('.chatManager [aria-label=关闭]')
   console.log('Verified downloaded data with an independent exact CSV comparison')
   if(!live){
    await fresh();task='fallback';await send('浏览这个页面，查看记录数。')
    await done('Text fallback read 5')
    if(process.env.OGGI_TEST_NATIVE==='1'&&status.accessibility&&status.screenCapture){
     await fresh();task='mac';await send('使用系统计算器计算 12+30。');await done('Calculator result 42',60);await shot('calculator-chat')
    }
    await fresh();task='takeover';await send('等待网页出现。')
    await wait(()=>step===2&&js('!!document.querySelector(".cuStrip")'),'takeover step')
    await click('.cuStrip button:last-child')
    await wait(()=>js('!document.querySelector(".send.stop")'),'cancel')
    await fresh();task='plan';await send('只设计方案，不操作网页。')
    await done('No UI actions sent')
    await fresh();task='disabled'
    await click('.composerTools button');await click('.composerActions button:has(.lucide-monitor)')
    await click('.cuRoom button');await click('.cuSettings input[type=checkbox]')
    await click('.settings [aria-label=关闭]')
    await send('Check the tool registry');await done('No UI actions sent')
    console.log('Verified JSON fallback, takeover, plan mode and plugin disable')
   }
   assert.deepEqual(errors,[])
   const saved=fs.readdirSync(p.join(state,'oggi/sessions'),{recursive:true}).filter(n=>n.endsWith('.json'))
   for(const name of saved)assert(!fs.readFileSync(p.join(state,'oggi/sessions',name),'utf8').includes('data:image/png;base64,'))
   if(process.env.OGGI_SCREENSHOTS){
    const folder=p.join(process.env.OGGI_SCREENSHOTS,live?'live':'local')
    fs.mkdirSync(folder,{recursive:true})
    fs.copyFileSync(destination,p.join(folder,'selected.csv'))
    fs.copyFileSync(page,p.join(folder,'samples.html'))
   }
   ok=true
  }catch(e){
   console.error(e,errors.slice(0,3),tmp)
   await shot('integration-error').catch(err=>console.warn('Capture failed:',err.message))
  }
  finally{
   endpoint.close();endpoint.closeAllConnections?.()
   app.once('quit',()=>{if(ok)cleanup();else process.exit(1)})
   app.quit()
  }
 })
})
require('./main.cjs')
