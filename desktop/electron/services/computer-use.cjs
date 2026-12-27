'use strict'
// One local coordinator for all the desktop's independent session workers.
// Only the main process can ask a driver to act. Never forward page IPC or
// model-supplied scripts, and never open an automation/debugging port.
const {spawn}=require('node:child_process')
const {existsSync}=require('node:fs')
const path=require('node:path')
const {nativeImage}=require('electron')
const {createInterface}=require('node:readline')
const createBrowser=require('./computer-browser.cjs')
const inputs=new Set(['click','type','key','scroll','select','drag','back','forward','upload'])
const operations=new Set(['status','list','windows','open','observe','wait','screenshot','close',...inputs])
const slot=(workspace,id)=>JSON.stringify([workspace,id])
const redact=value=>String(value||'').replace(/[\r\n\x00-\x1f]/g,' ').replace(/(bearer|api[_-]?key|token|password|secret)\s*[:= ]\s*[^\s]+/ig,'[redacted]').slice(0,220)
const error=(code,message)=>({code,error:redact(message)})
const stale=()=>error('stale_snapshot','Window state changed or expired. Observe the current target before input.')

// The private subprocess speaks one request and one response per line. Closing
// the pipe releases held inputs. SIGTERM also cancels a pending drag or wait.
class NativeDriver {
 constructor(helper){
  this.helper=helper
  this.proc=null
  this.pending=null
 }
 start(){
  if(this.proc)return
  if(!existsSync(this.helper))throw Error('The macOS Computer Use helper is not installed.')
  const env=Object.fromEntries(['HOME','LANG','TMPDIR','USER','__CF_USER_TEXT_ENCODING'].filter(k=>process.env[k]).map(k=>[k,process.env[k]]))
  const proc=this.proc=spawn(this.helper,[],{stdio:['pipe','pipe','ignore'],env})
  const fail=()=>{
   if(proc!==this.proc)return
   this.proc=null
   this.pending?.reject(Error('The macOS driver disconnected. Inspect the window before retrying.'))
  }
  proc.on('error',fail)
  proc.stdin.on('error',fail)
  proc.on('close',fail)
  createInterface({input:proc.stdout}).on('line',line=>{
   if(proc!==this.proc||!this.pending)return
   try{this.pending.resolve(JSON.parse(line))}
   catch{this.pending.reject(Error('Invalid response from the macOS driver.'));this.close()}
  })
 }
 call(request){
  if(this.pending)throw Error('The macOS driver is busy.')
  this.start()
  return new Promise((resolve,reject)=>{
   const timer=setTimeout(()=>this.close(),45000)
   const done=fn=>value=>{clearTimeout(timer);this.pending=null;fn(value)}
   this.pending={resolve:done(resolve),reject:done(reject)}
   this.proc.stdin.write(JSON.stringify(request)+'\n')
  })
 }
 close(){
  const proc=this.proc
  this.proc=null
  if(!proc)return
  if(this.pending){
   this.pending.reject(Error('Computer Use interrupted. Check the result before continuing.'))
   proc.kill('SIGTERM')
  }
  proc.stdin.end()
 }
}

module.exports=function createComputerUse({helper,prefs,post,event}){
 const sessions=new Map(),requests=new Map()
 const enabled=()=>prefs.computerUse!==false
 const nativeAvailable=()=>process.platform==='darwin'&&existsSync(helper)
 let macOwner=null,shuttingDown=false
 const now=()=>Date.now()
 const current=child=>child?.identity&&sessions.get(slot(child.identity.workspace,child.identity.session_id))
 function getRecord(workspace,session){
  const key=slot(workspace,session)
  let r=sessions.get(key)
  if(!r){
   r={key,workspace,session,active:false,paused:false,backend:null,latest:null,steps:[],worker:null,
    native:null,browser:null,preview:'',title:'',pending:null,updated:now()}
   sessions.set(key,r)
  }
  return r
 }
 const state=r=>({session:r.session,workspace:r.workspace,backend:r.backend,active:r.active,busy:!!r.pending,
  paused:r.paused,open:r.backend==='browser'?!!r.browser?.isOpen():!!r.native?.proc,
  preview:r.preview,title:r.title,steps:r.steps.slice(-24),updated:r.updated})
 function publish(r){
  r.updated=now()
  if(!shuttingDown)event('computer_state',state(r))
 }
 function releaseNative(r){
  if(macOwner===r)macOwner=null
  r.native?.close()
  r.native=null
  if(r.backend==='mac')r.latest=null
 }
 function release(r){
  if(!r)return
  releaseNative(r)
  r.browser?.close()
  r.browser=null
  r.latest=null
  r.preview=''
  r.active=false
  r.backend=null
  r.worker=null
  r.paused=false
  r.title=''
 }
 function pause(r,user=true){
  if(!r)return
  const child=r.worker
  if(user&&r.active&&child)post(child,'cancel_current_turn')
  r.paused=user
  r.latest=null
  r.active=false
  r.worker=null
  if(r.pending)r.pending.cancelled=true
  releaseNative(r)
  if(!user&&r.pending&&r.backend==='browser')r.browser?.close()
  publish(r)
 }
 async function nativeOnce(req){
  if(!nativeAvailable())return {available:false}
  const driver=new NativeDriver(helper)
  try{return {available:true,...await driver.call(req)}}
  finally{driver.close()}
 }
 async function system(permission){
  if(permission&&!['accessibility','screenCapture'].includes(permission))throw Error('Invalid permission')
  return nativeOnce(permission?{op:'requestPermission',permission}:{op:'permissions'})
 }
 function closeIdle(){
  // Keep a bounded pool of dormant browser sessions. Never close a visible
  // window, interrupt a turn or evict a window that the user has taken over.
  const background=[...sessions.values()].filter(r=>!r.active&&!r.pending&&!r.paused&&r.browser?.isOpen()&&
    !r.browser.target().isVisible()&&!r.downloading).sort((a,b)=>b.updated-a.updated)
  for(const r of background.slice(4)){
   release(r)
   publish(r)
  }
  const idle=[...sessions.values()].filter(x=>!x.active&&!x.pending&&!x.browser?.isOpen()&&!x.native?.proc)
    .sort((a,b)=>b.updated-a.updated)
  for(const r of idle.slice(16))sessions.delete(r.key)
 }
 function finishTurn(child){
  for(const r of sessions.values()){
   if(r.worker!==child)continue
   if(r.pending)pause(r,false)
   r.active=false
   r.worker=null
   r.latest=null
   if(macOwner===r)macOwner=null
   // No global event monitor between turns. A new turn must explicitly open
   // the intended app again, never silently target a different front window.
   if(r.backend==='mac')releaseNative(r)
   publish(r)
  }
  closeIdle()
 }
 async function perform(r,child,request){
  const {op}=request
  if(!operations.has(op))return error('bad_op','Unsupported operation.')
  if(op==='status')return {browser:true,mac:await system(),current:r.backend,paused:r.paused}
  if(op==='close'){
   release(r)
   return {closed:true}
  }
  if(op==='list')return nativeOnce({op:'list'})
  if(op==='open'){
   r.latest=null
   r.elements=[]
   if(Boolean(request.url)===Boolean(request.app))return error('target_required','Choose a single URL or app.')
   const next=request.url?'browser':'mac'
   if(r.backend!==next){
    releaseNative(r)
    if(next==='mac'&&r.browser){r.browser.close();r.browser=null}
   }
   if(next==='mac'&&!nativeAvailable())return error('unsupported','The native app driver requires macOS 14+. Browser control is available.')
   if(next==='browser'&&r.paused){r.browser?.close();r.browser=null}
   r.backend=next
   r.paused=false
   r.preview=''
  }
  if(!r.backend)return error('target_required','Use open with a url or app first.')
  if(r.paused&&op!=='observe')return error('takeover','User took over. Wait for a new user request.')
  if(inputs.has(op)){
   if(!r.latest||r.latest!==request.snapshot||now()-r.observedAt>120000)return stale()
   // Consume a snapshot before dispatch, including when the result is uncertain.
   r.latest=null
  }
  const control={...request}
  if(prefs.computerVision===false&&(request.screenshot||op==='screenshot'))control.ocr=true
  delete control.vision
  if(r.paused&&op==='observe'){
   control.resume=true
   r.paused=false
  }
  if(op==='upload'&&!child.attachedFiles?.has(request.file))
   return error('not_attached','Attach that file to the current turn first.')
  const preview=prefs.computerPreview!==false
  if(preview||control.ocr)control.screenshot=true
  let result
  if(r.backend==='browser'){
   if(!r.browser){
    r.browser=createBrowser({workspace:r.workspace,show:prefs.computerShow===true,onTakeover:()=>{
     if(r.backend==='browser')pause(r)
    }})
   }
   result=await r.browser.perform(control)
   r.downloading=!!result.downloading
   if(control.ocr&&result.png&&nativeAvailable()){
    try{
     const ocr=await nativeOnce({op:'ocrPNG',png:result.png})
     if(ocr.text)result.ocr=ocr.text.slice(0,4000)
     if(ocr.items)result.ocrLabels=ocr.items.slice(0,80)
    }catch{result.ocrUnavailable=true}
   }
  }else{
   if(macOwner&&macOwner!==r)return error('busy','Another conversation is controlling the desktop. Do not take over.')
   if(op!=='open'&&!r.native?.proc)return error('target_required','Reopen the named app before continuing.')
   macOwner=r
   r.native??=new NativeDriver(helper)
   const driver=r.native
   if(op==='open'||!r.permissions)r.permissions=await driver.call({op:'permissions'})
   if(r.pending?.cancelled||r.native!==driver)return error('takeover','Interrupted by user.')
   const access=r.permissions
   if(access.sessionLocked)return error('locked','Mac is locked. Resume after unlocking.')
   if(!access.accessibility&&!access.screenCapture)
    return error('permission','Mac 辅助功能与屏幕录制尚未授权。请在电脑操作设置查看状态。')
   if(inputs.has(op)&&!access.accessibility)return error('permission','Mac 辅助功能尚未授权，不能输入。')
   if(!access.screenCapture){
    control.screenshot=false
    control.ocr=false
    if(op==='screenshot')control.op='observe'
   }
   result=await driver.call(control)
   if(!access.screenCapture)result.screenshotUnavailable='Screen Recording is off. Use element IDs.'
   if(result.code==='takeover')pause(r)
  }
  if(r.pending?.cancelled)return error('takeover','Control was interrupted.')
  if(result.snapshot&&!result.error){
   r.latest=result.snapshot
   r.observedAt=now()
   r.elements=(result.elements||[]).map(({ref,name,role,bounds})=>({ref,name,role,bounds}))
   r.title=redact(result.title||result.app)
  }
  if(result.error||result.screenshotUnavailable||op==='open'||!result.png&&result.snapshot)r.preview=''
  if(result.dispatched&&result.error)result.instruction='Input may already have taken effect. Observe and verify before any further input.'
  if(result.png){
   if(preview){
    const img=nativeImage.createFromBuffer(Buffer.from(result.png,'base64'))
    if(!img.isEmpty()){
     const size=img.getSize()
     const scale=Math.min(1,560/size.width,320/size.height)
     r.preview=img.resize({width:Math.max(1,Math.round(size.width*scale))}).toDataURL()
    }
   }
   if(!request.vision||prefs.computerVision===false)delete result.png
  }
  return result
 }
 async function run(child,data){
  const {id,workspace,session,request}=data
  const reply=result=>post(child,'computer_result',{id,result})
  if(!enabled()||shuttingDown)return reply(error('disabled','Computer Use is off.'))
  if(!child.identity||child.identity.workspace!==workspace||child.identity.session_id!==session||
     child.computerTurn!==data.turn_id||!id||!request)return reply(error('expired','The conversation or turn changed.'))
  const r=getRecord(workspace,session)
  if(r.pending)return reply(error('busy','A Computer Use request is in progress.'))
  if(child.takenOver)return reply(error('takeover','User control is active.'))
  const element=request.snapshot&&r.latest===request.snapshot&&r.elements?.find(e=>e.ref===request.ref)
  const record={op:request.op,started:now(),status:'running',target:redact(element?.name||element?.role)}
  if(r.turn!==data.turn_id||r.worker!==child){r.steps=[];r.turn=data.turn_id}
  r.worker=child
  r.active=true
  r.steps.push(record)
  r.steps=r.steps.slice(-24)
  const pending={id,r,child,cancelled:false}
  r.pending=pending
  requests.set(id,pending)
  publish(r)
  let result
  try{result=await perform(r,child,request)}
  catch(e){result=error('observation_required',e.message)}
  finally{
   requests.delete(id)
   if(r.pending===pending)r.pending=null
  }
  if(pending.cancelled||shuttingDown)result=error('takeover','Stopped by user.')
  if(result.code==='takeover')child.takenOver=true
  record.status=result.error?'failed':'completed'
  record.ms=now()-record.started
  record.message=redact(result.error||record.target||result.title||result.app||'')
  if(record.target)result.targetName=record.target
  if(result.downloads?.length)record.files=result.downloads.map(x=>path.basename(x.path))
  publish(r)
  if(!shuttingDown)reply(result)
 }
 function onEvent(child,k,data){
  if(k==='computer_request'){void run(child,data);return true}
  if(k==='computer_abort'){
   const pending=requests.get(data.id)
   if(pending?.child===child)pause(pending.r,false)
   return true
  }
  if(k==='turn_started'){
   child.computerTurn=data.turn_id;child.takenOver=false
   child.attachedFiles=new Set(data.references||[])
  }
  if(k==='turn_completed'||k==='turn_settled'||k==='desktop_design_done'){
   finishTurn(child)
   child.computerTurn=null
   child.attachedFiles=null
  }
  return false
 }
 function cancel(child){const r=current(child);if(r?.worker===child)pause(r,false)}
 function control({session,workspace,command}){
  const r=sessions.get(slot(workspace,session))
  if(!r)return null
  if(command==='show'){
   const w=r.browser?.target()
   if(!w)throw Error('The browser window has closed.')
   w.show();w.focus()
  }else if(command==='stop'){
   if(r.worker)r.worker.takenOver=true
   pause(r)
  }else if(command==='close'){
   if(r.active)pause(r)
   release(r);publish(r)
  }
  return state(r)
 }
 function update(){
  for(const r of sessions.values()){
   if(!enabled()){if(r.active)pause(r);release(r)}
   if(prefs.computerPreview===false)r.preview=''
   publish(r)
  }
 }
 function shutdown(){
  shuttingDown=true
  for(const r of sessions.values())release(r)
  sessions.clear()
 }
 return {onEvent,finishTurn,control,cancel,update,shutdown,system}
}
