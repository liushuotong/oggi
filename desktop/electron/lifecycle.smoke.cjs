// macOS close, Dock reopen & quit. No credentials, user data or external model.
const {app,BrowserWindow}=require('electron')
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict')
const {tmp:root,cleanup}=require('./smoke-profile.cjs')('lifetime')
const cwd=path.join(root,'project'),cfg=path.join(root,'config/oggi'),state=path.join(root,'state/oggi')
Object.assign(process.env,{HOME:root,USERPROFILE:root,XDG_CONFIG_HOME:path.dirname(cfg),
 XDG_STATE_HOME:path.dirname(state),OGGI_AGENT_PROVIDER:'api',OGGI_TEST_NO_NOTIFICATIONS:'1'})
delete process.env.CODEX_HOME
app.setPath('userData',root)
app.dock?.hide()
fs.mkdirSync(cfg,{recursive:true});fs.mkdirSync(cwd)
fs.writeFileSync(path.join(cfg,'desktop.json'),JSON.stringify({folder:cwd,typing:false,language:'zh'}))
let calls=0,complete,passed=false
const terminalPids=[]
const server=require('node:http').createServer((req,res)=>{
 calls++
 req.resume()
 complete=()=>{res.writeHead(200,{'Content-type':'application/json'});res.end(JSON.stringify({choices:[{message:{content:'completed in background'}}]}))}
})
server.listen(0,'127.0.0.1',()=>{
 fs.writeFileSync(path.join(cfg,'api.json'),JSON.stringify({provider:'openai',model:'offline',api_key:'',base_url:'http://127.0.0.1:'+server.address().port+'/v1'}))
 fs.writeFileSync(path.join(cfg,'api-active.json'),JSON.stringify('openai'))
})
const delay=ms=>new Promise(r=>setTimeout(r,ms))
const wait=async (fn,label)=>{for(let i=0;i<175;i++){if(await fn())return;await delay(40)}throw Error('Timed out: '+label)}
const active=pid=>{try{process.kill(pid,0);return true}catch{return false}}
const readState=()=>JSON.parse(fs.readFileSync(path.join(state,'desktop-input.json'),'utf8'))
const errors=[]
app.once('browser-window-created',(_,win)=>{
 const web=win.webContents
 const js=expr=>web.executeJavaScript(expr)
 web.on('console-message',e=>{if(e.level==='error')errors.push(e.message)})
 web.once('did-finish-load',async()=>{
  try{
   const prompt='document.querySelector(".chat .composer textarea")'
   await wait(()=>js('!!'+prompt),'composer')
   const pid=web.getOSProcessId()
   for(let i=0;i<2;i++){
    const result=await js('window.oggi.call("term","create",{cwd:'+JSON.stringify(cwd)+',kind:"shell",cols:80,rows:26})')
    terminalPids.push(result.pid)
   }
   if(process.platform==='darwin'){
    await js(prompt+'.focus();document.execCommand("insertText",false,"hold test until hidden")')
    await js('document.querySelector(".chat .send").click()')
    await wait(()=>complete,'local delayed reply')
    await wait(()=>js(prompt+'.value===""'),'admission')
    await js(prompt+'.focus();document.execCommand("insertText",false,"draft stays here")')
    win.close()
    await wait(()=>!win.isVisible(),'hide')
    assert(!win.isDestroyed())
    assert(terminalPids.every(active))
    assert(Object.values(readState().drafts).some(d=>d.text==='draft stays here'))
    complete()
    await wait(()=>Object.values(readState().tasks).some(x=>x.status==='completed'&&x.unread),'task while hidden')
    app.emit('activate',{},false)
    await wait(()=>win.isVisible(),'Dock reopen')
    assert.equal(web.getOSProcessId(),pid)
    await wait(()=>js('document.querySelector(".chat").innerText.includes("completed in background")'),'reply')
    assert.equal(await js(prompt+'.value'),'draft stays here')
    assert.equal(calls,1)
    win.close()
    await wait(()=>!win.isVisible(),'second hide')
    app.emit('second-instance')
    await wait(()=>win.isVisible(),'open again')
    assert.equal(BrowserWindow.getAllWindows().length,1)
    assert.equal(web.getOSProcessId(),pid)
    assert(terminalPids.every(active))
    if(!process.env.OGGI_QUIT_VISIBLE)win.close()
   }
   assert.deepEqual(errors,[])
   passed=true
  }catch(e){console.error(e,errors)}
  finally{server.close();server.closeAllConnections?.();app.quit()}
 })
})
app.on('quit',()=>{
 const leftovers=terminalPids.filter(active)
 if(!passed||leftovers.length){console.error('Failed lifecycle:',root,leftovers);process.exit(1)}
 console.log('Close kept the reply, draft, renderer and both PTYs. Quit finished both PTYs.')
 cleanup()
})
require('./main.cjs')
