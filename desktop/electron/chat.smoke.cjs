// Isolated end-to-end desktop controls with a local model and disk-backed images.
const {app,dialog}=require('electron')
const path=require('node:path'),fs=require('node:fs')
const assert=require('node:assert/strict')
const {tmp,cleanup}=require('./smoke-profile.cjs')('input')
const cwd=path.join(tmp,'project'),source=path.join(tmp,'外部材料'),cfg=path.join(tmp,'config/oggi')
const state=path.join(tmp,'state/oggi'),stateFile=path.join(state,'desktop-input.json')
Object.assign(process.env,{HOME:tmp,USERPROFILE:tmp,XDG_CONFIG_HOME:path.dirname(cfg),XDG_STATE_HOME:path.dirname(state),OGGI_AGENT_PROVIDER:'api',OGGI_TEST_NO_NOTIFICATIONS:'1'})
delete process.env.CODEX_HOME
app.setPath('userData',tmp)
app.dock?.hide()
for(const dir of [cfg,cwd,source,state])fs.mkdirSync(dir,{recursive:true})
for(let i=0;i<10;i++)fs.writeFileSync(path.join(source,'file-'+i+'.txt'),'example')
fs.writeFileSync(path.join(cwd,'alpha.csv'),'alpha')
fs.writeFileSync(path.join(cwd,'note.txt'),'original')
fs.writeFileSync(path.join(cfg,'desktop.json'),JSON.stringify({folder:cwd,language:'zh',typing:false}))
const old='a'.repeat(32)
fs.writeFileSync(stateFile,JSON.stringify({
 drafts:{[old]:{path:cwd,text:'restored draft',refs:[]}},
 tasks:{[old]:{id:old,status:'running',path:cwd,time:Date.now(),message:'Interrupted task',queue:[{id:4,message:'queued before quit'}]}}
}))
// Verify restart, acknowledgement and replacement within the same session.
{
 const createState=require('./services/chat-state.cjs')
 const root=path.join(tmp,'task-recovery')
 const open=()=>createState({root,event(){},english:()=>true,show(){}})
 const target={id:old,path:cwd}
 const child={identity:{session_id:old,workspace:cwd}}
 let store=open()
 function start(text){
  store.observe(child,'transcript_delta',{item:{role:'user',text}})
  store.observe(child,'turn_started',{references:[source],images:[docPath]})
 }
 const docPath=path.join(source,'file-1.txt')
 start('interrupted')
 store.observe(child,'queued_input_update',{items:[{message:'queued',editing:'edited'}]})
 store=open()
 store.acknowledge(target,true)
 const stale={...target,time:store.snapshot().tasks[old].time}
 start('failed')
 store.discardRecovery(stale)
 store.observe(child,'turn_completed',{status:'failed'},false)
 store.acknowledge(target,true)
 start('different input')
 store.observe(child,'turn_completed',{status:'completed'},false)
 store=open()
 const row=store.snapshot().tasks[old]
 assert.equal(row.unread,false)
 assert.deepEqual(row.backlog.map(x=>x.editing??x.message),['interrupted','edited','failed'])
 assert.deepEqual(row.backlog[0].images,[docPath])
 assert.deepEqual(row.backlog[2].references,[source])
}
const requests=[]
let release
const server=require('node:http').createServer((req,res)=>{
 let body=''
 req.on('data',c=>body+=c)
 req.on('end',()=>{
  const packet=JSON.parse(body)
  const last=packet.messages?.at(-1)
  requests.push(last)
  function reply(message){
   res.setHeader('Content-Type','application/json')
   res.end(JSON.stringify({choices:[{message}]}))
  }
  if(last?.role==='user'&&last.content?.includes('block until editing')){
   release=()=>reply({content:'First message is done'})
  }else if(last?.role==='user'&&last.content?.includes('hold input')){
   release=()=>reply({tool_calls:[{id:'stale',type:'function',function:{name:'write_file',arguments:JSON.stringify({path:'stale.txt',content:'unexpected'})}}]})
  }else if(last?.role==='user'&&last.content?.includes('write note')){
   reply({tool_calls:[{id:'note',type:'function',function:{name:'write_file',arguments:JSON.stringify({path:'note.txt',content:'changed'})}}]})
  }else reply({content:'Finished step '+requests.length})
 })
})
server.listen(0,'127.0.0.1',()=>{
 fs.writeFileSync(path.join(cfg,'api.json'),JSON.stringify({provider:'openai',api_key:'',model:'offline',base_url:'http://127.0.0.1:'+server.address().port+'/v1'}))
 fs.writeFileSync(path.join(cfg,'api-active.json'),JSON.stringify('openai'))
})
app.once('browser-window-created',(_,win)=>{
 win.hide()
 win.webContents.setBackgroundThrottling(false)
 const errors=[]
 win.webContents.on('console-message',e=>{if(e.level==='error')errors.push(e.message)})
 const pause=ms=>new Promise(r=>setTimeout(r,ms))
 const js=code=>win.webContents.executeJavaScript(code)
 const wait=async expression=>{
  for(let i=0;i<160;i++){if(await js("!!("+expression+")"))return;await pause(50)}
  throw Error('Timeout: '+expression)
 }
 const el=selector=>'document.querySelector('+JSON.stringify(selector)+')'
 const click=async selector=>{await wait(el(selector));await js(el(selector)+'.click()');await pause(70)}
 const label=async name=>{
  const button='Array.from(document.querySelectorAll("button")).find(x=>!x.disabled&&(x.innerText.trim()==='+JSON.stringify(name)+'||x.getAttribute("aria-label")==='+JSON.stringify(name)+'))'
  await wait('!!'+button);await js(button+'.click()');await pause(70)
 }
 const box='.chat .composer textarea'
 const type=async(text,selector=box)=>{
  await js('(()=>{let e='+el(selector)+';e.focus();e.select();document.execCommand("insertText",false,'+JSON.stringify(text)+')})()')
  await pause(70)
 }
 const send=async text=>{await type(text);await click('.chat .toolbar .send:not([disabled])')}
 win.webContents.once('did-finish-load',async()=>{
  let ok=false
  try{
   // A delayed native blur of the hidden test window can move the caret
   // while the simulated # reference is waiting on disk completion.
   win.webContents.debugger.attach()
   await win.webContents.debugger.sendCommand('Emulation.setFocusEmulationEnabled',{enabled:true})
   await wait(el(box))
   await label('任务与草稿')
   assert(await js(el('.taskInbox')+'.innerText.includes("已中断")'))
   await label('移除任务提醒')
   await wait(el('.taskInbox')+'.innerText.includes("queued before quit")')
   const savedTask=JSON.parse(fs.readFileSync(stateFile)).tasks[old]
   assert.equal(savedTask.unread,false)
   assert.equal(savedTask.queue[0].message,'queued before quit')
   await label('丢弃待恢复消息')
   assert(JSON.parse(fs.readFileSync(stateFile)).tasks[old])
   await label('确认丢弃全部待恢复消息')
   await wait('!'+el('.taskInbox .taskRow'))
   assert(!JSON.parse(fs.readFileSync(stateFile)).tasks[old])
   await click('.taskInbox .flex button')
   await wait(el(box)+'.value==="restored draft"')
   await type('#alpha')
   await wait(el(box)+'.value==="#alpha"')
   await click('.pathMatches button')
   await wait(el('.chatRef'))
   await label('移除引用 · alpha.csv')
   async function pasteScreenshot(size=16){
    const png=fs.readFileSync(path.join(__dirname,'../../assets/oggi/oggi-'+size+'.png')).toString('base64')
    await js(`(()=>{const dt=new DataTransfer();dt.items.add(new File([Uint8Array.from(atob('${png}'),c=>c.charCodeAt(0))],'pasted.png',{type:'image/png'}));${el(box)}.dispatchEvent(new ClipboardEvent('paste',{clipboardData:dt,bubbles:true,cancelable:true}))})()`)
    await wait(el('.chatRef img'))
    await pause(50)
   }
   await pasteScreenshot()
   await send('check png')
   await wait(el('.msg.agent'))
   assert(requests[0].content.some(x=>x.type==='image_url'&&x.image_url.url.startsWith('data:image/png;base64,')))
   console.log('Draft recovery, interrupted state, file search, PNG paste and request passed')
   await send('hold input')
   await wait(el('.send.stop'))
   await send('queued a');await send('queued b')
   await wait('document.querySelectorAll(".inputQueue .flex").length===2')
   await label('下移')
   await wait(el('.inputQueue .flex')+'.innerText.includes("queued b")')
   await label('编辑排队消息')
   await type('edited input','.inputQueue textarea')
   await label('保存排队消息')
   await wait(el('.inputQueue .flex')+'.innerText.includes("edited input")')
   await label('撤回排队消息')
   await type('correct direction')
   await label('立即纠偏')
   await wait('document.querySelectorAll(".inputQueue .flex").length===2')
   assert(release);release()
   await wait('!'+el('.send.stop')+'&&!'+el('.inputQueue'))
   assert(!fs.existsSync(path.join(cwd,'stale.txt')))
   assert(requests.some(x=>x.content==='correct direction'))
   assert(requests.at(-1).content.includes('queued a'))
   assert(!JSON.stringify(requests).includes('edited input'))
   console.log('Edit, reorder, withdraw and live steering passed')
   for(const action of ['保存排队消息','取消编辑并保留原文','撤回排队消息']){
    release=null
    const count=requests.length
    await send('block until editing')
    await wait(el('.send.stop'))
    await send('original question')
    await label('编辑排队消息')
    await wait(el('.inputQueue textarea'))
    await type('不要执行，只解释','.inputQueue textarea')
    assert(release);release()
    await wait(el('.transcript')+'.innerText.includes("First message is done")&&'+el('.inputQueue textarea'))
    await pause(250)
    assert.equal(requests.length,count+1,'Old message sent while editing')
    if(action==='保存排队消息'){
     await label('新建对话')
     await wait(el('.runningChat'))
     await click('.runningChat + button')
     await wait(el('.inputQueue textarea'))
     assert.equal(await js(el('.inputQueue textarea')+'.value'),'不要执行，只解释')
     assert.equal(requests.length,count+1,'Switching chats released a held message')
    }
    await label(action)
    await wait('!'+el('.send.stop')+'&&!'+el('.inputQueue'))
    if(action==='撤回排队消息')assert.equal(requests.length,count+1)
    else{
     assert.equal(requests.length,count+2)
     assert(requests.at(-1).content.includes(action==='保存排队消息'?'不要执行，只解释':'original question'))
    }
   }
   console.log('Finishing while editing: held until save, cancel or withdraw')
   const recall=key=>js(el(box)+'.dispatchEvent(new KeyboardEvent("keydown",{key:'+JSON.stringify(key)+',bubbles:true,cancelable:true}))')
   await recall('ArrowUp')
   await wait(el(box)+'.value==="block until editing"')
   await recall('ArrowDown')
   await wait(el(box)+'.value===""')
   release=null
   await send('block until editing')
   await wait(el('.send.stop'))
   await send('block until editing')
   await wait(el('.toast'))
   assert.equal(await js(el(box)+'.value'),'block until editing','rejected duplicate should retain draft')
   await click('.toast button')
   await js(el(box)+'.focus();document.execCommand("selectAll");document.execCommand("delete")')
   for(const size of [16,32]){
    await pasteScreenshot(size)
    await click('.chat .send:not(.stop)')
    await wait('!'+el('.chatRef'))
   }
   await wait('document.querySelectorAll(".inputQueue .flex").length===2')
   assert.equal(await js(el('.inputQueue')+'.innerText.split("请查看截图").length-1'),2)
   await label('撤回排队消息')
   await label('撤回排队消息')
   assert(release);release()
   await wait('!'+el('.send.stop'))
   dialog.showOpenDialog=async()=>({filePaths:[path.join(__dirname,'../../assets/oggi/oggi-32.png')]})
   await label('添加');await label('添加图片')
   await wait(el('.chatRef img'))
   await click('.chatRef .refName')
   await wait(el('.imagePreview'))
   assert.equal(await js(el('.imagePreview')+'.naturalWidth'),32)
   await click('.finder button')
   await click('.chatRef .icon:last-child')
   console.log('History, duplicate rejection preserving text, queued screenshots and image preview passed')
   await send('write note')
   await wait('!'+el('.send.stop'))
   assert.equal(fs.readFileSync(path.join(cwd,'note.txt'),'utf8'),'changed')
   await label('添加');await label('本会话的文件改动')
   await wait(el('.turnChanges pre')+'?.innerText.includes("+changed")')
   await label('撤销此文件的改动');await label('确认撤销')
   await wait(el('.turnChanges')+'.innerText.includes("已撤销")')
   assert.equal(fs.readFileSync(path.join(cwd,'note.txt'),'utf8'),'original')
   await click('.chatManager [aria-label=关闭]')
   await js(el('.msg.user')+'.dispatchEvent(new MouseEvent("contextmenu",{bubbles:true,cancelable:true}))')
   await label('编辑并重发')
   await wait(el(box)+'.value==="check png"')
   assert(!await js('!!'+el('.msg.user')))
   await wait(el('.chatRef'))
   await click('.chatRef .icon:last-child')
   await send('alternate')
   await wait(el('.msg.agent'))
   await js(el('.msg.agent')+'.dispatchEvent(new MouseEvent("contextmenu",{bubbles:true,cancelable:true}))')
   await label('从这里新建分支')
   await wait('document.querySelectorAll(".project .thread").length>=3')
   assert.equal(await js('document.querySelectorAll(".msg.user").length'),1)
   console.log('Real write, diff, undo, edit and fork passed')
   dialog.showOpenDialog=async()=>({filePaths:[source]})
   await label('添加');await click('.composerActions button:nth-child(2)')
   await wait(el('.chatRef'))
   await label('添加');await click('.composerActions button:last-child')
   await label('材料与模型')
   await wait('document.querySelectorAll(".materialRows label").length===10')
   assert.equal(await js('document.querySelectorAll(".materialRows input:checked").length'),0)
   await type('file-2','[aria-label=筛选材料]')
   await label('全选 · 1')
   assert.equal(await js('document.querySelectorAll(".materialRows input:checked").length'),1)
   await click('.researchTitle [aria-label=关闭]')
   await type('save this draft')
   await pause(350)
   const input=JSON.parse(fs.readFileSync(stateFile))
   assert(Object.values(input.drafts).some(d=>d.text==='save this draft'&&d.refs[0]?.path===source))
   assert.deepEqual(errors,[])
   console.log('Folder selection, filtering, saved draft and references passed')
   ok=true
  }catch(e){console.error(e,errors,await js("document.body.innerText.slice(-1100)"),tmp)}
  finally{
   if(win.webContents.debugger.isAttached())win.webContents.debugger.detach()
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
