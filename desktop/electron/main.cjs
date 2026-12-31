const {app,BrowserWindow,ipcMain,shell,dialog,Menu,nativeTheme,session,clipboard}=require('electron')
const fs=require('node:fs'),p=require('node:path'),os=require('node:os')
const {spawn,execFile}=require('node:child_process')
const exec=require('node:util').promisify(execFile)
const win=process.platform==='win32',mac=process.platform==='darwin'
const home=os.homedir(), cfg=p.join(process.env.XDG_CONFIG_HOME||p.join(home,'.config'),'oggi','desktop.json')
const bundled=fs.existsSync(p.join(process.resourcesPath,'app','main.cjs'))
const paths=bundled?(mac?process.resourcesPath:p.resolve(process.resourcesPath,win?'..':'../..')):p.resolve(__dirname,'../..')
const runtime=p.join(paths,'runtime'), bin=p.join(paths,'bin')
const localConfig=bundled&&mac?JSON.parse(fs.readFileSync(p.join(paths,'config.json'),'utf8')):{}
const python=(!bundled?process.env.OGGI_DESKTOP_PYTHON||(win?'python':'python3'):localConfig.python||p.join(runtime,win?'python.exe':'bin/python3.11'))
const env={...process.env,PYTHONDONTWRITEBYTECODE:'1',PYTHONNOUSERSITE:'1',PYTHONSAFEPATH:'1',PYTHONUTF8:'1'}
delete env.PYTHONHOME
delete env.PYTHONPATH
if(mac||!bundled)env.PYTHONPATH=paths
env.PATH=[p.join(runtime,'bin'),bin,paths,p.join(home,'.local/bin'),'/opt/homebrew/bin','/usr/local/bin',process.env.PATH].join(p.delimiter)
if(bundled){
 env.OGGI_AGENT_TUI_BIN=mac?p.join(paths,'../MacOS/oggi-agents-tui'):p.join(bin,win?'oggi-agents-tui.exe':'oggi-agents-tui')
 if(!mac)env.OGGI_REDUCE_RS=bin
 if(win)env.OGGI_SUBCOLI_LIB=p.join(bin,'oggi_subcoli.dll')
}
let prefs={}
try{prefs=JSON.parse(fs.readFileSync(cfg,'utf8'))}catch{}
function exists(folder){try{return fs.statSync(folder).isDirectory()}catch{return false}}
let cwd=exists(prefs.folder)?prefs.folder:p.join(home,'oggi')
const at=process.argv.indexOf('--workspace')
if(at>=0&&exists(process.argv[at+1]))cwd=p.resolve(process.argv[at+1])
let window,bridge,closing=false,quitting=false,drained=false
const terminals=require('./services/terminals.cjs')({event,python,env})
function event(event_type,payload){if(!closing&&window&&!window.isDestroyed())window.webContents.send('event',{event_type,payload})}
const chatState=require('./services/chat-state.cjs')({
 root:p.join(process.env.XDG_STATE_HOME||p.join(home,'.local','state'),'oggi'),event,
 english:()=>prefs.language==='en',show:showMain
})
const computer=require('./services/computer-use.cjs')({
 helper:bundled?p.join(paths,'../MacOS/oggi-computer-use'):p.join(__dirname,'build','oggi-computer-use'),
 prefs,post,event
})
const popouts=new Set()
const allowed=new Set('desktop_queue desktop_changes desktop_fork refresh_state desktop_profiles desktop_default_model desktop_save_profile desktop_profile_preview desktop_switch_profile desktop_delete_profile desktop_restore_profiles desktop_remove_model desktop_profile_models desktop_effort desktop_fast desktop_chat_profile desktop_threshold desktop_compact desktop_jobs desktop_genomes desktop_skills desktop_info desktop_settings desktop_plan_mode list_instructions desktop_auto_title desktop_suggestions desktop_poll desktop_history desktop_design_turn desktop_workflows desktop_tool_status desktop_tool_prepare desktop_environment desktop_chat_action list_chats switch_chat desktop_agents desktop_research desktop_research_pipeline desktop_runtime submit_user_turn cancel_current_turn'.split(' '))
// A conversation can be moved with /cd and keep its id across workspaces.
const chatKey=(path,id)=>JSON.stringify([path,id])
const background=new Map()
let navigation=null
function post(child,command_type,payload={}){
 if(child?.stdin.writable)child.stdin.write(JSON.stringify({command_type,payload})+'\n')
}
function send(command_type,payload={}){post(bridge,command_type,payload)}
function shutdown(child){
 if(child?.stdin.writable)child.stdin.end('{"command_type":"shutdown"}\n')
}
function start(){
 if(bridge)return
 fs.mkdirSync(cwd,{recursive:true})
 cwd=fs.realpathSync(cwd)
 prefs.projects=Array.from(new Set((prefs.projects||[]).filter(exists).map(x=>fs.realpathSync(x))))
 if(Array.isArray(prefs.collapsedProjects))prefs.collapsedProjects=prefs.projects.filter(x=>prefs.collapsedProjects.includes(x))
 bridge=launchBridge(cwd)
 send('refresh_state');send('desktop_profiles');send('desktop_tool_status')
}
function launchBridge(workspace,secondary=false){
 const config={workspace,desktop:true,secondary,computer_use:prefs.computerUse!==false}
 const child=spawn(python,['-B','-P','-m','oggi.agents.tui_bridge','--startup-config',JSON.stringify(config)],{cwd:workspace,env,windowsHide:true})
 child.stdin.on('error',()=>{})
 child.on('error',e=>event('desktop_error',{message:e.message}))
 child.stderr.resume()
 require('node:readline').createInterface({input:child.stdout}).on('line',line=>{
  let row
  try{row=JSON.parse(line)}catch{return}
  routeEvent(child,row)
 })
 child.on('close',()=>{
  computer.finishTurn(child)
  if(closing)return
  if(child===navigation?.starting)endSwitch('Could not start the conversation.')
  if(child===bridge){chatState.observe(child,'offline',{},true);bridge=null;endSwitch();event('offline',{})}
  if(background.get(child.slot)===child)finishBackground(child,true)
 })
 post(child,'desktop_auto_title',{enabled:!!prefs.auto_title})
 post(child,'desktop_suggestions',{enabled:prefs.suggestions!==false})
 return child
}
function endSwitch(message,navigationCompleted=false){
 if(navigation?.starting)shutdown(navigation.starting)
 navigation=null
 event('desktop_switched',{failed:!!message||!navigationCompleted})
 if(message)event('desktop_error',{message})
}
function activate(next){
 const {current}=navigation
 if(current.busy){
  bridge.sid=current.session
  bridge.workspace=current.workspace
  bridge.slot=chatKey(bridge.workspace,bridge.sid)
  background.set(bridge.slot,bridge)
  event('desktop_park',current)
 }else shutdown(bridge)
 bridge=next
 navigation.starting=null
}
function finishBackground(child,failed=false){
 if(failed)chatState.observe(child,'offline',{},true)
 background.delete(child.slot)
 event('desktop_finished',{session:child.sid,workspace:child.workspace,failed})
 shutdown(child)
}
function routeEvent(child,row){
 const {event_type:k,payload:data}=row
 if(closing)return
 if(computer.onEvent(child,k,data))return
 chatState.observe(child,k,data,child!==bridge||!window?.isFocused())
 if(child===navigation?.starting){
  // Wait for a validated checkpoint. Ignore the temporary startup session.
  if(k==='error'||k==='desktop_error')return endSwitch(data.message)
  if(k!=='transcript_reset')return
  activate(child)
 }
 if(child!==bridge){
  if(background.get(child.slot)!==child)return
  if(k==='turn_completed'||k==='desktop_design_done')return finishBackground(child)
  event('desktop_background',{session:child.sid,workspace:child.workspace,row})
  return
 }
 if(k==='desktop_route'&&navigation){
  navigation.current=data
  const target=navigation.target
  const parked=background.get(chatKey(target.path,target.id))
  if(parked&&parked.workspace===target.path){
   background.delete(parked.slot)
   activate(parked)
   cwd=target.path
   event('desktop_resume',{session:target.id,workspace:target.path})
   navigation=null
   send('desktop_profiles');send('refresh_state')
   return
  }
  if(data.busy){
   const next=navigation.starting=launchBridge(target.path,true)
   post(next,'switch_chat',target)
   post(next,'desktop_profiles')
   return
  }
  send('switch_chat',target)
  return
 }
 if(navigation?.starting&&(k==='turn_completed'||k==='desktop_design_done'))navigation.current.busy=false
 if(k==='transcript_reset'&&navigation)navigation.reset=true
 if(k==='state_snapshot')cwd=data.session.workspace
 event(k,data)
 if(navigation&&!navigation.starting&&((navigation.reset&&k==='state_snapshot')||k==='error'))endSwitch('',k==='state_snapshot')
}
function dirPath(file){
 return p.resolve(cwd,file==='~'?home:file.startsWith('~/')?p.join(home,file.slice(2)):file)
}
function trusted(e){return window && !window.isDestroyed() && e.senderFrame===window.webContents.mainFrame}
ipcMain.on('chat',(e,{command_type:kind,payload})=>{
 if(!trusted(e)||!allowed.has(kind))return
 if(payload?.input_id&&(!bridge?.stdin.writable||navigation&&!navigation.reset)){
  event('desktop_input_status',{id:payload.input_id,accepted:false})
  return event('desktop_error',{message:'当前会话暂时不可用，已保留草稿。'})
 }
 if(kind==='cancel_current_turn')computer.cancel(bridge)
 if(kind==='desktop_design_turn'&&bridge&&!navigation)chatState.observe(bridge,'design_started',{},false)
 if(kind==='switch_chat'){
  if(navigation)return
  if(!bridge||!exists(payload.path))return endSwitch('项目目录不可用。')
  navigation={target:{path:fs.realpathSync(payload.path),id:payload.id}}
  send('desktop_route')
  return
 }
 if(kind==='desktop_chat_action'&&background.has(chatKey(payload.path,payload.id)))return event('desktop_error',{message:'运行中的会话暂时无法移动。'})
 if(navigation&&!navigation.reset&&!['desktop_history','desktop_info','refresh_state','desktop_profiles'].includes(kind))return
 send(kind,payload)
})
ipcMain.handle('request',async(e,name,a,b)=>{
 if(closing||window?.isDestroyed())return
 if(!trusted(e))throw Error('Invalid frame')
 const io=fs.promises
 switch(name){
 case 'start':start();send('refresh_state');return {home,cwd,inputState:chatState.snapshot(),prefs:{...prefs,dark:prefs.dark??'auto'},catalog:JSON.parse(fs.readFileSync(p.join(__dirname,'build/catalog.json')))}
 case 'computerSystem':return computer.system(a)
 case 'computerControl':return computer.control(a)
 case 'draft':return chatState.saveDraft(a)
 case 'taskRead':return chatState.acknowledge(a,b)
 case 'discardRecovery':return chatState.discardRecovery(a)
 case 'screenshot':return chatState.screenshot(a)
 case 'imageReferences':return chatState.images(a,b)
 case 'imagePreview':return chatState.preview(a)
 case 'matches':return a===cwd&&typeof b==='string'?chatState.matches(cwd,b):{items:[]}
 case 'copyText':{
  // Write-only IPC for the trusted app frame. Never expose clipboard reads.
  if(typeof a!=='string'||!a.length||a.includes('\0'))throw Error('Invalid clipboard text')
  await clipboard.writeText(a)
  return true
 }
 case 'external':{
  const url=new URL(a)
  if(!['https:','http:'].includes(url.protocol))throw Error('Unsupported link')
  await shell.openExternal(url.href);return
 }
 case 'save':
  for(const key of ['dark','language','projects','motion','typing','auto_title','folder','size','section','threshold','compactPercent','modelCompact','contextWindows','connectionOrder','suggestions','sidebarWidth','layout','shortcuts','collapsedProjects','chatDelivery','researchDelivery','activityMode','computerUse','computerPreview','computerVision','computerShow'])if(key in a)prefs[key]=a[key]
  if('computerUse' in a||'computerPreview' in a||'computerShow' in a){
   for(const child of [bridge,navigation?.starting,...background.values()])
    post(child,'computer_config',{enabled:prefs.computerUse!==false})
   computer.update()
  }
  fs.mkdirSync(p.dirname(cfg),{recursive:true,mode:0o700});fs.writeFileSync(cfg+'.next',JSON.stringify(prefs),{mode:0o600});fs.renameSync(cfg+'.next',cfg);return
 case 'pickReferences':{
  const focused=BrowserWindow.getFocusedWindow()
  const owner=popouts.has(focused)?focused:window
  const {canceled,filePaths}=await dialog.showOpenDialog(owner,{defaultPath:cwd,
   filters:a==='image'?[{name:'PNG / JPEG',extensions:['png','jpg','jpeg']}]:undefined,
   properties:[a==='folder'?'openDirectory':'openFile','multiSelections']})
  if(canceled)return []
  if(a==='image')return chatState.images(filePaths,b)
  a=filePaths
 }
 // fall through
 case 'references':{
  if(!Array.isArray(a)||a.some(x=>typeof x!=='string'||!p.isAbsolute(x)))throw Error('Invalid local path')
  const entries=[],missing=[],seen=new Set()
  for(const path of new Set(a)){
   try{
    const real=await io.realpath(path),stat=await io.stat(real)
    if(!stat.isDirectory()&&!stat.isFile())throw Error('Invalid reference')
    if(!seen.has(real))entries.push({path:real,folder:stat.isDirectory()})
    seen.add(real)
   }catch{missing.push(p.basename(path))}
  }
  if(missing.length){
   const message=(prefs.language==='en'?'Could not attach ':'无法添加 ')+missing.slice(0,3).join(', ')+(missing.length>3?'…':'')
   if(!entries.length)throw Error(message)
   event('desktop_error',{message})
  }
  return entries
 }
 case 'dir':{
  const path=dirPath(a||cwd)
  const rows=await io.readdir(path,{withFileTypes:true})
  return {path,parent:p.dirname(path),items:rows.map(x=>({name:x.name,path:p.join(path,x.name),folder:x.isDirectory()})).sort((a,b)=>Number(b.folder)-Number(a.folder)||a.name.localeCompare(b.name))}
 }
 case 'mkdir':{
  if(!b.trim()||b==='.'||b==='..'||/[\\/:]/.test(b))throw Error('Invalid name')
  const dir=p.join(dirPath(a),b);await io.mkdir(dir);return dir
 }
 case 'trash':{
  const dir=await io.realpath(dirPath(a))
  if(!p.relative(dir,cwd).startsWith('..')||!p.relative(dir,home).startsWith('..')||!p.relative(dir,paths).startsWith('..'))throw Error('Protected folder')
  await shell.trashItem(dir);return
 }
 case 'show':shell.showItemInFolder(dirPath(a));return
 case 'researchPDF':{
  if(typeof a!=='string'||!/^research-[a-f0-9]{10}-(?:r\d+|supp)-(?:Fig\d+|E\d+(?:-sensitivity)?|draft)(?:-v\d+)?\.pdf$/.test(a))throw Error('Invalid PDF')
  const file=p.join(await io.realpath(cwd),'manuscripts',a)
  if(await io.realpath(file)!==file||!(await io.lstat(file)).isFile())throw Error('Invalid PDF location')
  return shell.openPath(file)
 }
 case 'researchImage':{
  if(typeof a!=='string'||!/^research-[a-f0-9]{10}-(?:r\d+-(?:E\d+(?:-sensitivity)?|Fig\d+|draft)|supp-(?:F\d+|Fig\d+|draft))(?:-v\d+)?\.png$/.test(a))throw Error('Invalid chart')
  const root=await io.realpath(cwd)
  const file=p.join(root,'manuscripts',a)
  if(await io.realpath(file)!==file)throw Error('Invalid chart location')
  const stat=await io.lstat(file)
  if(!stat.isFile()||stat.size>8*1024*1024)throw Error('Invalid chart file')
  const buf=await io.readFile(file)
  if(buf.subarray(0,8).toString('hex')!=='89504e470d0a1a0a')throw Error('Invalid PNG')
  return 'data:image/png;base64,'+buf.toString('base64')
 }
 case 'read':{
  const file=dirPath(a)
  if(p.extname(file)==='.md'&&!fs.existsSync(file))return ''
  const fd=await io.open(file,'r')
  try{const buf=Buffer.alloc(256*1024);const {bytesRead}=await fd.read(buf);return buf.subarray(0,bytesRead).toString('utf8')}finally{await fd.close()}
 }
 case 'instructions':{
   if(!a||!['project','global','memory'].includes(a.scope))throw Error('Invalid instruction scope')
   const project=a.scope==='project'?await io.realpath(a.project):null
   if(project&&!(await io.stat(project)).isDirectory())throw Error('Choose a project directory')
   const folder=project||p.dirname(cfg)
   const file=a.scope==='memory'?p.join(folder,'memory','MEMORY.md'):p.join(folder,'AGENTS.md')
   const limit=a.scope==='memory'?8192:32768
   if(a.scope==='memory'&&fs.lstatSync(p.dirname(file),{throwIfNoEntry:false})?.isSymbolicLink())throw Error('Cannot use a linked memory folder')
   const stat=fs.lstatSync(file,{throwIfNoEntry:false})
   if(stat&&(!stat.isFile()||stat.size>limit))throw Error('Instruction file is linked, oversized or unavailable')
   if(b===undefined)return {path:file,text:stat?await io.readFile(file,'utf8'):''}
   if(typeof b!=='string'||b.includes('\0')||Buffer.byteLength(b)>limit)throw Error('Instruction text exceeds the allowed size or contains invalid characters')
   await io.mkdir(p.dirname(file),{recursive:true,mode:0o700})
   const temp=await io.mkdtemp(p.join(p.dirname(file),'.oggi-edit-'))
   const staged=p.join(temp,'document')
   try{await io.writeFile(staged,b,{mode:stat?stat.mode&0o777:0o600});await io.rename(staged,file)}
   finally{await io.unlink(staged).catch(()=>{});await io.rmdir(temp)}
   return {path:file,text:b}
 }
 case 'export':{
   const file=p.join(cwd,'workflow-'+Date.now()+'.json')
   await io.writeFile(file,JSON.stringify(a,null,2),{flag:'wx'});return file
 }
 case 'git':{
  if(b?.cwd!==cwd)throw Error('Workspace changed')
  const project=cwd,opts={cwd:project,env,windowsHide:true,maxBuffer:16*1024*1024}
  b=b.value
  if(a==='changes'){
   const root=await exec('git',['rev-parse','--show-toplevel'],opts).catch(()=>null)
   if(!root)return null
   const raw=(await exec('git',['--no-pager','status','--porcelain=v1','--no-renames','-z','--untracked-files=all','--','.'],opts)).stdout
   return raw.split('\0').filter(Boolean).map(row=>{
    const path=p.join(root.stdout.trimEnd(),row.slice(3))
    return {status:row.slice(0,2),name:p.relative(project,path),path}
   })
  }
  if(a==='commit'){
   // The tree lists only this project. A plain commit consumes the whole
   // index, whereas a path-limited commit would include unstaged edits.
   const prefix=(await exec('git',['rev-parse','--show-prefix'],opts)).stdout.replace(/\r?\n$/,'')
   if(prefix){
    const staged=(await exec('git',['diff','--cached','--no-relative','--no-renames','--name-only','-z','--'],opts)).stdout
    if(staged.split('\0').some(name=>name&&!name.startsWith(prefix)))
     throw Error(prefs.language==='en'?'Staged changes outside this project. Open the repository root to review and commit.':'项目外也有暂存文件。请打开仓库根目录核对后提交。')
   }
   if(project!==cwd)throw Error('Workspace changed')
  }
  const args={status:['status','--short','--branch'],diff:['diff','--no-ext-diff','HEAD'],log:['log','-15','--oneline'],stage:['add','--',b],unstage:['restore','--staged','--',b],commit:['commit','-m',b]}[a]
  if(!args)throw Error('Unknown Git operation')
  return (await exec('git',['--no-pager','--literal-pathspecs',...args],opts)).stdout
 }
 case 'runFiles':{
  if(a.cwd!==cwd||!/^run-[\w-]+$/.test(a.run))throw Error('Invalid run')
  const file=p.join(cwd,'.oggi','agent-runs',a.run,'run.json')
  if(await io.realpath(file)!==file||(await io.stat(file)).size>16*1024*1024)throw Error('Invalid run record')
  const {steps}=JSON.parse(await io.readFile(file,'utf8'))
  return {steps:steps.map(({status,outputs,stdout})=>({status,outputs,stdout}))}
 }
 case 'preview':{
  if(b!==cwd)throw Error('Workspace changed')
  const file=dirPath(a)
  if(!(await io.stat(file)).isFile())throw Error('Not a regular file')
  const fd=await io.open(file,'r')
  try{
   const {size}=await fd.stat(),buf=Buffer.alloc(Math.min(size,256*1024))
   const {bytesRead}=await fd.read(buf,0,buf.length,0)
   const bytes=buf.subarray(0,bytesRead)
   const binary=bytes.includes(0)
   return {size,binary,text:binary?'':bytes.toString('utf8'),truncated:size>bytesRead}
  }finally{await fd.close()}
 }
 case 'term':return terminals.request(a,b,cwd)
 }
})
function showMain(){
 if(closing||quitting||!window||window.isDestroyed())return
 if(window.isMinimized())window.restore()
 if(!window.isVisible())window.show()
 window.focus()
}
function shutdownDesktop(){
 if(closing)return
 closing=true
 computer.shutdown()
 chatState.flush()
 shutdown(bridge)
 shutdown(navigation?.starting)
 background.forEach(shutdown)
 terminals.close().finally(()=>{
  drained=true
  setImmediate(()=>app.quit())
 })
}
if(!app.requestSingleInstanceLock())app.quit()
app.on('second-instance',showMain)
app.on('activate',showMain)
app.on('before-quit',()=>{quitting=true})
app.on('window-all-closed',()=>{if(window)shutdownDesktop()})
app.on('will-quit',e=>{
 if(closing&&!drained)e.preventDefault()
})
app.whenReady().then(()=>{
 session.defaultSession.setPermissionRequestHandler((_w,_p,cb)=>cb(false))
 const chrome={backgroundColor:(typeof prefs.dark==='boolean'?prefs.dark:nativeTheme.shouldUseDarkColors)?'#191919':'#ffffff',
 title:'oggi',titleBarStyle:mac?'hiddenInset':'default',trafficLightPosition:mac?{x:13,y:12}:undefined,autoHideMenuBar:true}
 // Electron reports device-independent pixels. A scaled Windows desktop can be
 // smaller than the usual minimum even before the taskbar and window frame.
 const area=require('electron').screen.getPrimaryDisplay().workAreaSize
 window=new BrowserWindow({...chrome,width:Math.min(area.width,1190),height:Math.min(area.height,802),
 minWidth:Math.min(area.width,win?760:1080),minHeight:Math.min(area.height,win?480:700),
 webPreferences:{preload:p.join(__dirname,'preload.cjs'),contextIsolation:true,nodeIntegration:false,sandbox:true}})
 window.webContents.on('will-navigate',e=>e.preventDefault())
 const popout=require('node:url').pathToFileURL(p.join(__dirname,'popout.html')).href
 window.webContents.setWindowOpenHandler(({url})=>(url.startsWith(popout+'?id=')&&/^[a-f0-9-]{36}$/.test(url.slice(popout.length+4)))?{
  action:'allow',overrideBrowserWindowOptions:{...chrome,minWidth:360,minHeight:260,show:false,
    webPreferences:{sandbox:true,contextIsolation:true,nodeIntegration:false}}
 }:{action:'deny'})
 window.webContents.on('did-create-window',(child,details)=>{
  popouts.add(child)
  child.once('closed',()=>popouts.delete(child))
  child.once('ready-to-show',()=>{
   if(child.isDestroyed())return
   const {screen}=require('electron')
   const bounds=child.getBounds()
   const area=screen.getDisplayMatching(bounds).workArea
   const width=Math.min(area.width,Math.max(360,bounds.width))
   const height=Math.min(area.height,Math.max(260,bounds.height))
   child.setBounds({width,height,x:Math.max(area.x,Math.min(bounds.x,area.x+area.width-width)),
    y:Math.max(area.y,Math.min(bounds.y,area.y+area.height-height))})
   child.show()
  })
  child.webContents.on('will-navigate',(e,url)=>{if(url!==details.url)e.preventDefault()})
  child.webContents.setWindowOpenHandler(()=>({action:'deny'}))
 })
 window.webContents.on('before-input-event',(e,i)=>{if((mac?i.meta:i.control)&&i.key.toLowerCase()==='r')e.preventDefault()})
 window.loadFile(p.join(__dirname,'index.html'))
 // A macOS close is a view operation. Quit is the only normal shutdown path.
 window.on('close',e=>{
  if(!mac||quitting||closing)return
  e.preventDefault()
  chatState.flush()
  window.hide()
 })
 window.on('closed',shutdownDesktop)
})
