const {app,BrowserWindow,ipcMain,shell,Menu,nativeTheme,session,clipboard}=require('electron')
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
let window,bridge,terminal,closing=false
function event(event_type,payload){if(window&&!window.isDestroyed())window.webContents.send('event',{event_type,payload})}
const allowed=new Set('refresh_state desktop_profiles desktop_default_model desktop_save_profile desktop_profile_preview desktop_switch_profile desktop_delete_profile desktop_restore_profiles desktop_remove_model desktop_profile_models desktop_effort desktop_fast desktop_chat_profile desktop_threshold desktop_compact desktop_jobs desktop_genomes desktop_skills desktop_tbtools desktop_info desktop_settings desktop_plan_mode list_instructions desktop_auto_title desktop_suggestions desktop_poll desktop_history desktop_design_turn desktop_workflows desktop_tool_status desktop_tool_prepare desktop_environment desktop_chat_action list_chats switch_chat desktop_agents desktop_research desktop_research_pipeline desktop_runtime submit_user_turn cancel_current_turn'.split(' '))
function send(command_type,payload={}){
 if(bridge?.stdin.writable)bridge.stdin.write(JSON.stringify({command_type,payload})+'\n')
}
function start(){
 if(bridge)return
 fs.mkdirSync(cwd,{recursive:true})
 cwd=fs.realpathSync(cwd)
 prefs.projects=Array.from(new Set((prefs.projects||[]).filter(exists).map(x=>fs.realpathSync(x))))
 if(Array.isArray(prefs.collapsedProjects))prefs.collapsedProjects=prefs.projects.filter(x=>prefs.collapsedProjects.includes(x))
 const child=spawn(python,['-B','-P','-m','oggi.agents.tui_bridge','--startup-config',JSON.stringify({workspace:cwd,desktop:true})],{cwd,env,windowsHide:true})
 bridge=child
 child.stdin.on('error',()=>{})
 child.on('error',e=>event('desktop_error',{message:e.message}))
 child.stderr.resume()
 require('node:readline').createInterface({input:child.stdout}).on('line',line=>{
  try{
   const row=JSON.parse(line)
   if(row.event_type==='state_snapshot')cwd=row.payload.session.workspace
   event(row.event_type,row.payload)
  }catch{}
 })
 child.on('exit',()=>{if(bridge===child){bridge=null;if(!closing)event('offline',{})}})
 send('desktop_auto_title',{enabled:!!prefs.auto_title})
 send('desktop_suggestions',{enabled:prefs.suggestions!==false})
 send('refresh_state');send('desktop_profiles');send('desktop_tool_status')
}
function dirPath(file){
 return p.resolve(cwd,file==='~'?home:file.startsWith('~/')?p.join(home,file.slice(2)):file)
}
function trusted(e){return window && e.senderFrame===window.webContents.mainFrame}
ipcMain.on('chat',(e,m)=>{if(trusted(e)&&allowed.has(m.command_type))send(m.command_type,m.payload)})
ipcMain.handle('request',async(e,name,a,b)=>{
 if(!trusted(e))throw Error('Invalid frame')
 const io=fs.promises
 switch(name){
 case 'start':start();send('refresh_state');return {home,cwd,prefs:{...prefs,dark:prefs.dark??'auto'},catalog:JSON.parse(fs.readFileSync(p.join(__dirname,'build/catalog.json')))}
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
  for(const key of ['dark','language','projects','motion','typing','auto_title','folder','size','section','threshold','modelCompact','contextWindows','connectionOrder','suggestions','sidebarWidth','shortcuts','collapsedProjects'])if(key in a)prefs[key]=a[key]
  await io.mkdir(p.dirname(cfg),{recursive:true,mode:0o700});fs.writeFileSync(cfg+'.next',JSON.stringify(prefs),{mode:0o600});fs.renameSync(cfg+'.next',cfg);return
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
  const args={status:['status','--short','--branch'],diff:['diff','--no-ext-diff','HEAD'],log:['log','-15','--oneline'],stage:['add','--',b],unstage:['restore','--staged','--',b],commit:['commit','-m',b]}[a]
  if(!args)throw Error('Unknown Git operation')
  return (await exec('git',['--no-pager','--literal-pathspecs',...args],{cwd,env,windowsHide:true})).stdout
 }
 case 'term':{
  if(a==='input'){terminal?.stdin.write(b);return}
  if(terminal){terminal.kill();terminal=null}
  if(a==='stop')return
  const command=a==='tui'?[python,'-B','-m','oggi','agents','--link','--workspace',cwd]:[win?'powershell.exe':process.env.SHELL||'/bin/sh']
  const args=win?command:mac?['/usr/bin/script','-q','/dev/null',...command]:['script','-qfec',command.map(v=>"'"+v.replaceAll("'","'\\''")+"'").join(' '),'/dev/null']
  const child=spawn(args[0],args.slice(1),{cwd,env:{...env,TERM:'xterm-256color'},windowsHide:true})
  terminal=child
  child.stdin.on('error',()=>{})
  for(const out of [child.stdout,child.stderr])out.setEncoding('utf8').on('data',text=>event('terminal',{text}))
  child.on('error',err=>event('desktop_error',{message:err.message}))
  child.on('exit',()=>{if(terminal===child){terminal=null;event('terminal',{text:'\r\n[exit]\r\n'})}})
  return
 }
 }
})
if(!app.requestSingleInstanceLock())app.quit()
app.on('second-instance',()=>{window?.show();window?.focus()})
app.whenReady().then(()=>{
 session.defaultSession.setPermissionRequestHandler((_w,_p,cb)=>cb(false))
 window=new BrowserWindow({width:1190,height:802,minWidth:1080,minHeight:700,backgroundColor:(typeof prefs.dark==='boolean'?prefs.dark:nativeTheme.shouldUseDarkColors)?'#191919':'#ffffff',
 title:'oggi',titleBarStyle:mac?'hiddenInset':'default',trafficLightPosition:mac?{x:16,y:15}:undefined,autoHideMenuBar:true,
 webPreferences:{preload:p.join(__dirname,'preload.cjs'),contextIsolation:true,nodeIntegration:false,sandbox:true}})
 window.webContents.on('will-navigate',e=>e.preventDefault())
 window.webContents.setWindowOpenHandler(()=>({action:'deny'}))
 window.webContents.on('before-input-event',(e,i)=>{if((i.meta||i.control)&&i.key.toLowerCase()==='r')e.preventDefault()})
 window.loadFile('index.html')
 window.on('closed',()=>{closing=true;bridge?.stdin.end('{"command_type":"shutdown"}\n');terminal?.kill();app.quit()})
})
