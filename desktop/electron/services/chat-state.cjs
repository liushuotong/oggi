// Only local metadata, drafts and unconsumed input. Checkpoints own the transcript.
const fs=require('node:fs'),p=require('node:path'),{randomUUID}=require('node:crypto')
const {Notification,nativeImage}=require('electron')
const io=fs.promises
const imageLimit=20*1024*1024
module.exports=function chatState({root,event,english,show}){
 const file=p.join(root,'desktop-input.json'),screens=p.join(root,'screenshots')
 const drafts={},tasks={}
 // Preserve legacy keys for existing records and keep moved conversations independent.
 function slot(table,id,path){
  const alternate=JSON.stringify([path,id])
  return Object.hasOwn(table,alternate)||table[id]&&table[id].path!==path?alternate:id
 }
 let timer,search=0,warning=''
 try{
  const saved=JSON.parse(fs.readFileSync(file,'utf8'))
  for(const [key,row] of Object.entries(saved.drafts||{})){
   const id=row.id||key
   if(/^[0-9a-f]{32}$/.test(id)&&typeof row.path==='string'&&Array.isArray(row.refs)&&typeof row.text==='string')
    drafts[slot(drafts,id,row.path)]={...row,id}
  }
  for(const [key,row] of Object.entries(saved.tasks||{})){
   const id=row.id||key
   if(!/^[0-9a-f]{32}$/.test(id)||typeof row.path!=='string')continue
   tasks[slot(tasks,id,row.path)]=row.status==='running'?{...row,id,status:'interrupted',unread:true}:{...row,id}
  }
 }catch(e){if(e.code!=='ENOENT')warning='Could not restore desktop drafts.'}
 function flush(){
  clearTimeout(timer)
  try{
   fs.mkdirSync(root,{recursive:true,mode:0o700})
   const next=file+'.'+randomUUID()
   fs.writeFileSync(next,JSON.stringify({drafts,tasks}),{mode:0o600,flag:'wx'})
   fs.renameSync(next,file)
  }catch{event('desktop_error',{message:english()?'Could not save drafts.':'草稿保存失败，请检查磁盘空间。'})}
 }
 function persist(){clearTimeout(timer);timer=setTimeout(flush,180)}
 const titles={
  completed:['任务已完成','Task completed'],failed:['任务失败','Task failed'],
  waiting:['任务等待回复','Waiting for input'],planned:['草案已生成','Draft ready'],cancelled:['任务已取消','Task cancelled'],
  interrupted:['任务已中断','Task interrupted']}
 function notify(row){
  if(process.env.OGGI_TEST_NO_NOTIFICATIONS==='1'||!Notification.isSupported())return
  try{
   const n=new Notification({title:(titles[row.status]||titles.completed)[english()?1:0],body:'oggi · '+p.basename(row.path),silent:true})
   n.on('click',()=>{show();event('desktop_inbox',{id:row.id})})
   n.show()
  }catch{} // The in-app inbox remains available if system notifications are blocked.
 }
 const recoverable=row=>row?.message&&(['failed','interrupted'].includes(row.status)||row.research&&row.status==='waiting')
 const hasRecovery=row=>row.queue?.length||row.backlog?.length||recoverable(row)
 const visibleTasks=()=>Object.fromEntries(Object.entries(tasks).filter(([,row])=>!row.dismissed||hasRecovery(row)))
 function publish(row){
  const saved=Object.values(tasks).filter(x=>!x.unread&&!hasRecovery(x)&&x.status!=='running').sort((x,y)=>y.time-x.time)
  for(const x of saved.slice(60))delete tasks[slot(tasks,x.id,x.path)]
  event('desktop_tasks',{tasks:visibleTasks(),latest:row?.id})
  flush()
 }
 function observe(child,k,data,away){
  if(k==='state_snapshot'){
   const previous=child.identity
   // /cd moves the active session without issuing a new turn. Its original
   // task still needs a terminal status in the project that owns the command.
   if(previous&&(previous.workspace!==data.session.workspace||previous.session_id!==data.session.session_id)){
    const prior=tasks[slot(tasks,previous.session_id,previous.workspace)]
    if(prior?.status==='running'){
     prior.status='completed'
     prior.time=Date.now()
     publish(prior)
    }
   }
   child.identity=data.session
   return
  }
  if(!child.identity)return
  const {workspace:path,session_id:id}=child.identity
  const key=slot(tasks,id,path)
  if(k==='transcript_delta'&&data.item?.role==='user'&&!data.restored){
   if(data.steer&&tasks[key]?.status==='running'){
    tasks[key].message+='\n'+data.item.text
    persist()
   }else child.prompt=data.item.text
   return
  }
  if(k==='turn_started'||k==='design_started'){
   const old=tasks[key]
   const backlog=[...(old?.backlog||[])]
   // A standalone failure or an app restart has no turn_settled event. Keep
   // its original input before replacing this conversation's task record.
   if(recoverable(old)){
    const {message,references,images,status,research}=old
    backlog.push({message,references,images,status,research,read:!old.unread})
   }else if(old?.settled&&['failed','waiting'].includes(old.settled)){
    const {message,references,images,settled:status}=old
    backlog.push({message,references,images,status})
    notify({...old,status})
   }
   if(old&&old.status!=='running')
    for(const item of old.queue||[])backlog.push({...item,read:!old.unread})
   const row=tasks[key]={path,id,status:'running',time:Date.now(),message:child.prompt||'',backlog,
    references:data.references||[],images:data.images||[],queue:old?.status==='running'?old.queue:[]}
   child.prompt=''
   publish(row)
   return
  }
  const row=tasks[key]
  if(!row||row.status!=='running')return
  if(k==='queued_input_update'){row.queue=data.items;data.preview?persist():flush();return}
  if(k==='turn_settled'){row.settled=row.failed?'failed':data.status;return}
  if(k==='error'||k==='api_error'||k==='desktop_error'&&/冲突/.test(data.message))row.failed=true
  if(k==='research_plan_draft')row.planned=true
  if(k==='research_progress'){row.research=true;row.phase=data.stage;row.researchState=data.state;persist()}
  if(!['turn_completed','desktop_design_done','offline'].includes(k))return
  const research=row.researchState
  row.status=k==='offline'?'interrupted':data.status==='cancelled'?'cancelled':
   row.failed||research==='failed'?'failed':row.planned?'planned':['paused','blocked','limit','draft'].includes(research)?'waiting':data.status||'completed'
  const alert=away||row.status==='waiting'||row.status==='failed'
  row.unread=alert||!!row.backlog?.some(item=>!item.read)
  if(row.status==='completed'){
   row.message=row.message.slice(0,140)
   delete row.images
   delete row.references
  }
  row.time=Date.now()
  publish(row)
  if(alert)notify(row)
 }
 function saveDraft({id,path,text,refs,research}){
  if(!/^[0-9a-f]{32}$/.test(id)||typeof text!=='string'||!Array.isArray(refs)||!p.isAbsolute(path))return
  const key=slot(drafts,id,path)
  if((!text&&!refs.length&&!research)||/^\s*\/api(?:\s|$)/.test(text))delete drafts[key]
  else drafts[key]={id,text,refs,path,research,time:Date.now()}
  persist()
 }
 async function screenshot(bytes){
  if(!ArrayBuffer.isView(bytes)||bytes.byteLength>imageLimit)throw Error('截图不得超过 20 MiB')
  const buf=Buffer.from(bytes)
  if(buf.length<24||buf.subarray(0,8).toString('hex')!=='89504e470d0a1a0a'||buf.readUInt32BE(16)*buf.readUInt32BE(20)>40000000)throw Error('无效或过大的 PNG 图片')
  const image=nativeImage.createFromBuffer(buf)
  if(image.isEmpty())throw Error('无法读取截图')
  await io.mkdir(screens,{recursive:true,mode:0o700})
  if((await io.lstat(screens)).isSymbolicLink())throw Error('Invalid screenshot folder')
  const path=p.join(screens,randomUUID().replaceAll('-','')+'.png')
  await io.writeFile(path,buf,{mode:0o600,flag:'wx'})
  const {width,height}=image.getSize()
  const thumb=image.resize(width>height?{width:80}:{height:80}).toDataURL()
  return {path,folder:false,image:true,bytes:buf.length,thumb}
 }
 async function preview(name){
  if(typeof name!=='string'||p.dirname(name)!==screens||!/^[0-9a-f]{32}\.png$/.test(p.basename(name)))throw Error('Invalid screenshot')
  const stat=await io.lstat(name)
  if(!stat.isFile()||stat.nlink!==1||stat.size>imageLimit||(await io.lstat(screens)).isSymbolicLink())throw Error('Invalid screenshot')
  return 'data:image/png;base64,'+(await io.readFile(name)).toString('base64')
 }
 async function images(paths,existing={}){
  const files=[...new Set(paths)]
  if(!files.length||files.length+(existing.count||0)>8)throw Error(english()?'Up to 8 images per turn.':'每轮最多添加 8 张图片。')
  let bytes=existing.bytes||0
  const results=[]
  for(const path of files){
   if(!p.isAbsolute(path)||!/[.](png|jpe?g)$/i.test(path))throw Error('PNG / JPEG only')
   const stat=await io.lstat(path)
   if(!stat.isFile()||stat.size>imageLimit)throw Error('Invalid image or file exceeds 20 MiB')
   const raw=await io.readFile(path)
   const image=nativeImage.createFromBuffer(raw)
   const {width,height}=image.getSize()
   if(image.isEmpty()||width*height>40000000)throw Error(english()?'Unsupported image size.':'图片过大或格式不符。')
   const png=image.toPNG()
   bytes+=png.length
   if(bytes>imageLimit)throw Error(english()?'Images exceed 20 MiB.':'每轮图片合计不得超过 20 MiB。')
   results.push({png,source:path})
  }
  return Promise.all(results.map(async ({png,source})=>({...await screenshot(png),source})))
 }
 async function matches(cwd,query){
  const fold=text=>text.normalize('NFC').replaceAll('\\','/').toLowerCase()
  const token=++search,dirs=[cwd],hits=[],q=fold(query).replace(/^\.\//,'')
  const order=(a,b)=>a.rank-b.rank||a.label.length-b.label.length||a.label.localeCompare(b.label)
  let count=0,truncated=false
  for(let i=0;i<dirs.length;i++){
   if(i>1200||count>30000){truncated=true;break}
   if(token!==search)return {items:[]}
   try{
    const dir=await io.opendir(dirs[i])
    for await(const entry of dir){
     if(++count>30000||token!==search){truncated=true;break}
     if(entry.name.startsWith('.')||['node_modules','__pycache__','target'].includes(entry.name))continue
     const folder=entry.isDirectory()
     if(!folder&&!entry.isFile())continue
     const path=p.join(dirs[i],entry.name),label=p.relative(cwd,path)
     const relative=fold(label)
     if(folder&&q){
      // Prefer a typed subdirectory without ever opening paths constructed from the query.
      if(q.startsWith(relative+'/'))dirs.splice(i+1,0,path)
      else dirs.push(path)
     }
     if(!relative.includes(q))continue
     const name=fold(entry.name)
     const rank=relative===q?0:name===q?1:name.startsWith(q)?2:relative.startsWith(q)?3:name.includes(q)?4:5
     hits.push({path,label,folder,rank})
     // Keep the best matches even if the exact name comes late in directory order.
     if(hits.length>=100){hits.sort(order);hits.length=20;truncated=true}
    }
   }catch{truncated=true}
  }
  hits.sort(order)
  return {items:hits.slice(0,20),truncated:truncated||hits.length>20}
 }
 function acknowledge(target,dismiss){
  const id=typeof target==='string'?target:slot(tasks,target.id,target.path)
  if(!Object.hasOwn(tasks,id))return
  const row=tasks[id]
  row.unread=false
  for(const item of row.backlog||[])item.read=true
  if(dismiss&&row.status!=='running')row.dismissed=true
  publish()
 }
 function discardRecovery({id,path,time}){
  const key=slot(tasks,id,path),row=tasks[key]
  if(!row?.dismissed||row.status==='running'||row.time!==time)return
  delete tasks[key]
  publish()
 }
 return {flush,observe,saveDraft,screenshot,preview,images,matches,acknowledge,discardRecovery,
  snapshot:()=>({drafts,tasks:visibleTasks(),warning})}
}
