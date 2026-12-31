// Exercise renderer drag events against local files, without touching the user's profile.
const {app,dialog}=require('electron')
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict')
const {tmp,cleanup}=require('./smoke-profile.cjs')('attach')
const cwd=path.join(tmp,'Project A'),cfg=path.join(tmp,'config/oggi'),other=path.join(tmp,'Project B')
Object.assign(process.env,{HOME:tmp,USERPROFILE:tmp,XDG_CONFIG_HOME:path.dirname(cfg),XDG_STATE_HOME:path.join(tmp,'state'),OGGI_AGENT_PROVIDER:'api',OGGI_TEST_NO_NOTIFICATIONS:'1'})
delete process.env.CODEX_HOME
app.setPath('userData',tmp)
app.dock?.hide()
for(const folder of [cfg,other,cwd,path.join(cwd,'alpha'),path.join(cwd,'beta')])fs.mkdirSync(folder,{recursive:true})
const doc=path.join(cwd,'实验 数据.txt'),folder=path.join(cwd,'alpha')
fs.writeFileSync(doc,'test-data')
fs.writeFileSync(path.join(folder,'A.csv'),'sample,n\n1,10')
fs.writeFileSync(path.join(cwd,'beta','A.csv'),'sample,n\n2,15')
const english=!!process.env.OGGI_EN
const t=(zh,en)=>english?en:zh
fs.writeFileSync(path.join(cfg,'desktop.json'),JSON.stringify({folder:cwd,language:t('zh','en'),typing:false,
 dark:!process.env.OGGI_LIGHT,projects:[other],size:Number(process.env.OGGI_FONT||14)}))
const delay=ms=>new Promise(r=>setTimeout(r,ms))
const errors=[]
let submissions=0
const server=require('node:http').createServer((req,res)=>{
 submissions++
 req.resume()
 res.setHeader('content-type','application/json')
 res.end(JSON.stringify({choices:[{message:{content:'OK'}}]}))
})
server.listen(0,'127.0.0.1',()=>{
 fs.writeFileSync(path.join(cfg,'api.json'),JSON.stringify({provider:'openai',api_key:'',model:'offline',base_url:'http://127.0.0.1:'+server.address().port+'/v1'}))
 fs.writeFileSync(path.join(cfg,'api-active.json'),JSON.stringify('openai'))
})
app.once('browser-window-created',(_,win)=>{
 win.hide()
 const wc=win.webContents
 wc.setBackgroundThrottling(false)
 wc.on('console-message',e=>{if(e.level==='error')errors.push(e.message)})
 const js=code=>wc.executeJavaScript(code)
 const until=async exp=>{
  for(let i=0;i<150;i++){if(await js('Boolean('+exp+')'))return;await delay(35)}
  throw Error('Timeout: '+exp)
 }
 const btn=selector=>'document.querySelector('+JSON.stringify(selector)+')'
 const click=async selector=>{await until(btn(selector));await js(btn(selector)+'.click()');await delay(75)}
 const input=btn('.chat .composer textarea')
 const key=(el,key,extra={})=>js('!'+el+'.dispatchEvent(new KeyboardEvent("keydown",{bubbles:true,cancelable:true,key:'+JSON.stringify(key)+',...'+JSON.stringify(extra)+'}))')
 const type=async(text,el=input)=>js('(()=>{const el='+el+';el.focus();el.select();return document.execCommand("insertText",false,'+JSON.stringify(text)+')})()')
 const rect=selector=>js('JSON.parse(JSON.stringify('+btn(selector)+'.getBoundingClientRect()))')
 const event=async(type,el=input,related='null',data='window.filesForDrop')=>{
  const handled=await js('!'+el+'.dispatchEvent(new DragEvent('+JSON.stringify(type)+',{bubbles:true,cancelable:true,relatedTarget:'+related+',dataTransfer:'+data+'}))')
  await delay(45)
  return handled
 }
 const debug=wc.debugger
 const setFiles=async list=>{
  await js('document.body.appendChild(Object.assign(document.createElement("input"),{type:"file",id:"testDisk",multiple:true,hidden:true}));true')
  const {root}=await debug.sendCommand('DOM.getDocument')
  const {nodeId}=await debug.sendCommand('DOM.querySelector',{nodeId:root.nodeId,selector:'#testDisk'})
  await debug.sendCommand('DOM.setFileInputFiles',{nodeId,files:list})
  await js('window.filesForDrop=new DataTransfer();for(const file of document.querySelector("#testDisk").files)window.filesForDrop.items.add(file);document.querySelector("#testDisk").remove()')
 }
 const assertRest=async()=>until('!document.querySelector(".fileDrag,.dropCue,.dropHint,.activeDrop")')
 wc.once('did-finish-load',async()=>{
  let ok=false
  try{
   await until(input)
   debug.attach()
   // Hiding the native test window can deliver a late OS blur in the middle
   // of a simulated drag. Keep page focus stable between the explicit exit events.
   await debug.sendCommand('Emulation.setFocusEmulationEnabled',{enabled:true})
   await setFiles([folder,doc])
   wc.send('event',{event_type:'transcript_delta',payload:{item:{role:'user',text:'Check file labels'}}})
   wc.send('event',{event_type:'transcript_delta',payload:{item:{role:'agent',text:'Ready for the comparison.'}}})
   await type('保留我的草稿')
   await delay(200)
   const before=await rect('.chat .composer'),feed=await rect('.chat .transcript')
   const historyStyle='JSON.stringify([getComputedStyle(document.querySelector(".chat")).backgroundColor,...Array.from(document.querySelectorAll(".msg"),r=>[getComputedStyle(r).opacity,getComputedStyle(r).color,r.innerText])])'
   const style=await js(historyStyle)
   assert(await event('dragenter',btn('.msg.user')))
   assert(await event('dragover',btn('.msg.agent')))
   await until(btn('.dropCue'))
   const active=await rect('.chat .composer')
   assert.deepEqual(active,before)
   assert.deepEqual(await rect('.chat .transcript'),feed)
   assert.equal(await js(historyStyle),style)
   assert(await js('document.querySelector(".composer").contains(document.querySelector(".dropCue"))'))
   assert(!await js('!!document.querySelector(".dropHint")'))
   assert(await js('getComputedStyle(document.querySelector(".composer")).outlineStyle==="none"'))
   assert(await js('getComputedStyle(document.querySelector(".composer")).boxShadow==="none"'))
   assert(await js('document.querySelector(".dropCue").scrollWidth<=document.querySelector(".dropCue").clientWidth+1'))
   await event('dragleave',btn('.msg.agent'),input)
   assert(await js('!!document.querySelector(".dropCue")'))
   await event('dragleave',input,btn('aside'))
   await assertRest()
   for(const [eventName,el] of [['dragend','document'],['blur','window'],['drop',btn('aside')]]){
    await event('dragover')
    await until(btn('.dropCue'))
    await event(eventName,el)
    await assertRest()
   }
   await event('dragover')
   await key(input,'Escape')
   await assertRest()
   assert.equal(await js(input+'.value'),'保留我的草稿')
   assert.equal(await event('dragover',input,'null','(()=>{let t=new DataTransfer();t.setData("text/plain","memo");return t})()'),false)
   await assertRest()
   console.log('No mask, dashed line or geometry changes. Child transitions and all drag exits passed.')
   // Wait on one real local stat to ensure submit does not outrun attachment resolution.
   const realpath=fs.promises.realpath
   let resume
   fs.promises.realpath=async function(file,...args){
    if(file===doc)await new Promise(resolve=>{resume=resolve})
    return realpath.call(this,file,...args)
   }
   try{
    assert(await event('drop'))
    await assertRest()
    assert(resume)
    assert(await js(btn('.chat .send')+'.disabled'))
    await key(input,'Enter')
    assert.equal(submissions,0)
    assert.equal(await js(input+'.value'),'保留我的草稿')
   }finally{fs.promises.realpath=realpath;resume?.()}
   await until('document.querySelectorAll(".chatRef").length===2')
   await event('drop')
   assert.equal(await js('document.querySelectorAll(".chatRef").length'),2)
   assert.equal(await js('document.activeElement===document.querySelector(".chat textarea")'),true)
   await click('.chatRef .icon:last-child');await click('.chatRef .icon:last-child')
   await type('查看#实验 数据')
   assert(await key(input,'Enter'))
   await until(btn('.pathMatches [role=option]'))
   assert.equal(submissions,0)
   await key(input,'Enter')
   await until(btn('.chatRef'))
   assert.equal(await js(input+'.value'),'查看')
   await click('.chatRef .icon:last-child')
   await type('示例#alpha')
   await until(btn('.pathMatches [role=option]'))
   await js(input+'.setSelectionRange(0,0)')
   await until('!document.querySelector(".pathMatches")')
   assert.equal(await js(input+'.value'),'示例#alpha')
   await type('# title')
   assert(!await js('!!document.querySelector(".pathMatches")'))
   await type('Question #alpha')
   await until(btn('.pathMatches [role=option]'))
   await key(input,'Tab')
   await until(btn('.chatRef'))
   console.log('Disk-backed file and folder drop, focus, deduplication, in-flight submit and # keyboard passed.')
   await click('.top .projectButton')
   const tree=btn('.treePicker .fileTree'),location=btn('.treePicker input[aria-label]')
   await until(btn('.treePicker [role=treeitem][title$="alpha"]'))
   await key(tree,'ArrowDown')
   await until(location+'.value.endsWith("alpha")')
   await click('.treePicker input[type=checkbox]')
   await until(btn('.treePicker [role=treeitem][title$="beta"]'))
   await key(tree,'Home')
   await key(tree,'ArrowDown')
   await until(location+'.value.endsWith("beta")')
   assert(await js('document.querySelector(".wbLayout").inert'))
   const readDir=fs.promises.readdir
   let go
   fs.promises.readdir=async function(file,...args){
    if(file===other)await new Promise(r=>{go=r})
    return readDir.call(this,file,...args)
   }
   try{
    await type(other,location)
    await click('.treePicker .primary')
    assert(go)
    await key(location,'Escape')
    await until('!document.querySelector(".treePicker")')
    await click('.top .projectButton')
    go()
    await delay(180)
    assert.equal(await js(location+'.value'),cwd)
    assert.equal(await js(btn('.top .projectButton')+'.title'),cwd)
   }finally{fs.promises.readdir=readDir;go?.()}
   await key(location,'Escape')
   await until('!document.querySelector(".treePicker")')
   console.log('Keyboard path selection and stale picker cancellation passed.')
   await click('.composerTools > button');await click('.composerActions button:last-child')
   await click('.researchPrompt button')
   await until(btn('.materialRows input'))
   assert(await js('document.querySelector(".research").contains(document.activeElement)'))
   const q=btn('.researchForm textarea')
   await type('Revised question',q)
   await click('.materialRows input')
   assert(await event('dragover',btn('.researchMaterials')))
   assert.equal(await js('getComputedStyle(document.querySelector(".researchMaterials")).borderStyle'),'solid')
   await event('dragleave',btn('.researchMaterials'))
   await assertRest()
   await click('.researchTitle button:last-child')
   await click('.researchPrompt button')
   await until(btn('.materialRows input'))
   assert.equal(await js(q+'.value'),'Revised question')
   assert(await js(btn('.materialRows input')+'.checked'))
   await click('.researchTitle button:last-child')
   await click('.chatRef .icon:last-child')
   await click('.researchPrompt button')
   await delay(250)
   assert.equal(await js('document.querySelectorAll(".materialRows input:checked").length'),0)
   await click('.researchTitle button:last-child')
   assert.equal(submissions,0)
   assert.deepEqual(errors,[])
   console.log('No attachment resurrection, question preserved, local drop hint in Research passed.')
   ok=true
  }catch(e){
   console.error(e,errors,tmp)
   if(process.env.OGGI_SCREENSHOTS)fs.writeFileSync(path.join(process.env.OGGI_SCREENSHOTS,'failed-drop.png'),(await wc.capturePage()).resize({width:1120}).toPNG())
  }finally{
   if(debug.isAttached())debug.detach()
   server.close();server.closeAllConnections?.()
   app.once('quit',()=>{
    if(ok)cleanup()
    if(!ok)process.exit(1)
   })
   app.quit()
  }
 })
})
require('./main.cjs')
