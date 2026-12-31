import {ActivityGroup,Duration} from './components/Activity'
import {activityMode,groupActivity,settleActivity} from './components/activityModel.mjs'
import {ComputerStrip,ComputerPanel,ComputerSettings} from './components/ComputerUse'
import {InputQueue,Mentions,useMentions,useInputHistory,TaskInbox} from './components/ChatTools'
import {TurnChanges} from './components/TurnChanges'
import {Bell,Image as ImageIcon} from 'lucide-react'
import {ToolbarPopup} from './components/ToolbarPopup'
import {ToolCatalog, NativeForm, formArgs} from './components/ToolCatalog'
import {Research,ResearchProgress} from './Research'
import {handlePipelineEvent} from './ResearchPipeline'
import {ShortcutSettings,shortcutAction} from './Shortcuts'
import {ExecutionSettings,ProjectGoals,RuntimeSettings} from './RuntimeSettings'
import {Connections} from "./Connections"
import {ArrowUpRight,FlaskConical,Zap,RotateCcw,ChevronsUpDown,ChevronsDownUp,HardDrive,Leaf,Sparkles} from "lucide-react"
import React,{useEffect as effect,useState as state,useRef as ref,useMemo as memo} from 'react'
import {createRoot} from 'react-dom/client'
import {RichText,NextSteps,copyText} from './RichText'
import {PanelLeft,SquarePen,Search,History,FolderPlus,Settings,Settings2,Folder,FolderOpen,ChevronLeft,ChevronDown,ChevronRight,ChevronUp,Check,Circle,CircleCheck,Ellipsis,Copy,Trash2,Archive,Plus,ArrowUp,Square,X,Sun,Moon,Monitor,ChartColumn,Server,Box,Database,FileText,GitBranch,Terminal as TerminalIcon,Workflow,Users,Clock,Plug,File,FilePlus2,Undo2,Upload,Download,RefreshCw,AlignLeft,Save,PanelRight,FolderTree,Globe,BookOpen,Play,ArrowRight,Pencil,Braces,SlidersHorizontal,MessageSquare,Command} from 'lucide-react'
import {ReactFlow,Controls,Background,MarkerType,ReactFlowProvider,useReactFlow,useNodesInitialized,useViewportStore,Handle,Position} from '@xyflow/react'
import * as dagre from '@dagrejs/dagre'
import {createPortal} from 'react-dom'
import {Actions} from 'flexlayout-react'
import {Dock} from './workbench/model.mjs'
import {registerViews} from './workbench/registry'
import {ContextMeter,contextUsage,budget} from './components/ContextMeter'
import {FileTree,TreePicker,basename} from './components/FileTree'
import {dragPath,usePathDrop,acceptsPaths} from './components/PathDrop'
import {launch,receiveTerminal} from './views/Terminal'
import '@xyflow/react/dist/style.css'
import '@xterm/xterm/css/xterm.css'
import './ui.css'
import {flowLabels,statusText} from './workbench/language'
import {Workbench,togglePane} from './workbench/Workbench'
const api=window.oggi,send=api.send,call=api.call,mac=api.platform==='darwin'
const file=(s='')=>s.split(/[\\/]/).pop()||s
const num=(n)=>n==null?'—':n.toLocaleString('en-US')
const short=(n)=>n==null?'—':new Intl.NumberFormat('en',{notation:'compact',maximumFractionDigits:1}).format(n)
const chatKey=(path,id)=>JSON.stringify([path,id])
let store:any={inputKey:'',attaching:{},submitting:{},page:'chat',panel:'',prefs:{},q:{},stream:[],threads:[],projects:[],info:{},s:{},gen:{},design:{},boards:{},drafts:{},references:{},tasks:{},draftPaths:{},queue:[],activity:[],ready:false}
let notify,unsub,counter=0,requests={},timeout
const typedAnswers=new Set<string>()
function AnswerBody({a,r,i}){
 const key=a.inputKey+':'+r.turn+':'+i
 const [animate]=state(()=>!r.restored&&!r.notice&&r.role==='agent'&&r.turn>0&&!r.streaming&&!r.wasStreaming&&
  i===a.stream.length-1&&a.prefs.typing!==false&&!typedAnswers.has(key))
 effect(()=>{if(animate){typedAnswers.add(key);if(typedAnswers.size>4000)typedAnswers.delete(typedAnswers.values().next().value)}},[animate,key])
 return <RichText text={r.streaming?r.text.replace(/\n[ \t]*(?:\*\*)?next_steps\s*[:：][\s\S]*$/i,''):r.text} typing={animate&&a.prefs.typing!==false} language={a.prefs.language}/>
}
let dock,bindDocument
const set=(patch)=>{
 if('search' in patch&&!patch.searchDoc)patch.searchDoc=null
 store={...store,...patch};notify?.(store)
 if(patch.page&&dock){
  const view=patch.page==='auto'?({design:'workflow',research:'research',jobs:'scheduled'}[patch.autoTab]||'workflow'):patch.page
  dock.open(view)
 }
}
const t=(zh,en)=>store.prefs.language==='en'?en:zh
const pref=(patch)=>{set({prefs:{...store.prefs,...patch}});call('save',patch).catch(err)}
const err=(e)=>{set({error:e.message||String(e)});clearTimeout(timeout);timeout=setTimeout(()=>set({error:''}),7500)}
window.addEventListener('unhandledrejection',e=>err(e.reason))
function info(section,name='',key=section){
 const request=String(++counter);requests[key]=request;send('desktop_info',{request,name,section})
}
function refresh(){send('desktop_history',{paths:store.projects});send('refresh_state')}
function greeting(){return ((store.hello??Math.floor(Math.random()*6))+1+Math.floor(Math.random()*5))%6}
function openChat(path=store.cwd,id='new'){
 if(Object.values(store.tasks).some((r:any)=>r.id===id&&r.path===path&&r.unread))call('taskRead',{id,path})
 if(path===store.cwd&&id===store.sid){set({page:'chat',panel:'',search:false,menu:''});return}
 if(store.switching||!store.ready)return
 set({switching:true,page:'chat',panel:'',popup:'',search:false,menu:'',hello:id==='new'?greeting():store.hello})
 send('switch_chat',{path,id})
}
function chatAction(item,action,title=''){
 send('desktop_chat_action',{...item,source:item.area,action,title});set({menu:''})
}
const panelAlias={plugins:'tools',inbox:'agents'}
const nav=(panel)=>{set({panel:panelAlias[panel]||panel,popup:'',menu:'',search:false})}
function openResearchFlow(draftId=''){
 set({page:'auto',autoTab:'research',researchViewMode:'flow',researchDraftOpen:draftId||'',researchChat:null,popup:'',menu:''})
}
function openResearch(question=''){
 const {sid,inputKey,researchDrafts}=store
 if(!sid)return
 const text=question.replace(/^\/research(?:\s+|$)/,'').trim()
 const previous=researchDrafts?.[inputKey]
 set({popup:'',menu:'',researchChat:sid,researchDrafts:{...researchDrafts,
   [inputKey]:{...previous,...(previous?.composerQuestion!==text&&(text||previous?.composerQuestion)?{question:text}:{}),composerQuestion:text}}})
}
const chatRef=/^oggi:\/\/chat\/([a-f0-9]{32})\/?$/i
function visitChat(value){
 const match=chatRef.exec(value.trim())
 if(!match)return false
 const target=threadList().find(row=>row.id===match[1]&&row.area==='active')
 if(!target)err(t('本机找不到这段对话，请检查项目和归档。','Chat not found in recent projects. Check the archive.'))
 else if(target.id!==store.sid)openChat(target.path,target.id)
 return true
}
function showMenu(event,items){
 event.preventDefault()
 event.stopPropagation()
 const rect=event.currentTarget.getBoundingClientRect()
 const anchored=event.type==='click'
 set({contextMenu:{doc:event.currentTarget.ownerDocument,x:anchored?rect.right-202:event.clientX,y:anchored?rect.bottom+4:event.clientY,items:items.filter(Boolean)},popup:'',menu:''})
}
function copyItem(label,text){
 return text&&{label,icon:Copy,run:()=>copyText(text,store.prefs.language)}
}
function chatLink(id){
 return /^[a-f0-9]{32}$/.test(id||'')&&copyItem(t('复制本机对话链接','Copy local chat link'),'oggi://chat/'+id)
}
function forkChat(row,edit=false){
 send('desktop_fork',{workspace:store.cwd,session:store.sid,index:row.historyIndex,edit})
}
function messageMenu(e,row){
 const element=e.currentTarget
 const selected=element.ownerDocument.getSelection()
 const selection=selected&&selected.rangeCount&&!selected.isCollapsed&&selected.containsNode(element,true)?selected.toString():''
 const link=e.target.closest('a[href]')?.getAttribute('href')
 const url=link&&(/^https?:\/\//i.test(link)||chatRef.test(link))?link:''
 const source=element.querySelector('.messageBody')
 const visibleText=()=>{
  if(!source)return row.text
  const buttons=Array.from(source.querySelectorAll('button,.codeHeader'))
  const original=buttons.map(el=>el.style.display)
  try{
   buttons.forEach(el=>el.style.display='none')
   return source.innerText
  }finally{buttons.forEach((el,i)=>el.style.display=original[i])}
 }
 const text=visibleText()
 const quote=selection||text
 const id=store.threads?.find(item=>item.id===store.sid&&item.area==='active')?.id
 showMenu(e,[
  Number.isInteger(row.historyIndex)&&{label:t('从这里新建分支','Fork from here'),icon:GitBranch,run:()=>forkChat(row)},
  row.role==='user'&&Number.isInteger(row.historyIndex)&&{label:t('编辑并重发','Edit and resend'),icon:Pencil,run:()=>forkChat(row,true)},
  copyItem(t('复制链接地址','Copy link address'),url),
  url&&{label:t('打开链接','Open link'),icon:ArrowUpRight,run:()=>visitChat(url)||call('external',url)},
  copyItem(t('复制选中文字','Copy selection'),selection),
  copyItem(t('复制消息','Copy message'),text),
  copyItem(t('复制 Markdown','Copy Markdown'),row.text),
  {label:t('引用到输入框','Quote in chat'),icon:MessageSquare,run:()=>{
    const current=store.drafts[store.inputKey]||''
    draft((current?current+'\n\n':'')+quote.split('\n').map(line=>'> '+line).join('\n')+'\n\n')
    requestAnimationFrame(()=>document.querySelector<HTMLTextAreaElement>('.composer textarea')?.focus())
  }},
  chatLink(id)
 ])
}
function ContextMenu({menu}){
 const el=ref(null)
 const close=()=>set({contextMenu:null})
 React.useLayoutEffect(()=>{
  const box=el.current,rect=box.getBoundingClientRect()
  const document=box.ownerDocument,window=document.defaultView,{innerWidth,innerHeight}=window
  box.style.left=Math.max(8,Math.min(menu.x,innerWidth-rect.width-8))+'px'
  box.style.top=Math.max(8,Math.min(menu.y,innerHeight-rect.height-8))+'px'
  function outside(e){if(e.type==='scroll'&&!e.target.contains?.(box))return;if(!box.contains(e.target))close()}
  function key(e){
   const dismiss=shortcutAction(e,store.prefs.shortcuts)==='close'
   if(!dismiss&&!['ArrowDown','ArrowUp','Enter'].includes(e.key))return
   e.preventDefault();e.stopPropagation()
   if(dismiss)return close()
   const nodes=Array.from(box.querySelectorAll('button')) as HTMLButtonElement[]
   const i=nodes.findIndex(x=>x===document.activeElement)
   if(e.key==='Enter')return nodes[Math.max(i,0)]?.click()
   nodes[(i<0?(e.key==='ArrowDown'?0:nodes.length-1):(i+(e.key==='ArrowDown'?1:-1)+nodes.length)%nodes.length)]?.focus()
  }
  window.addEventListener('mousedown',outside,true)
  window.addEventListener('scroll',outside,true)
  window.addEventListener('keydown',key,true)
  window.addEventListener('blur',close)
  window.addEventListener('resize',close)
  return ()=>{
   window.removeEventListener('mousedown',outside,true)
   window.removeEventListener('scroll',outside,true)
   window.removeEventListener('keydown',key,true)
   window.removeEventListener('blur',close)
   window.removeEventListener('resize',close)
  }
 },[menu])
 return <div ref={el} className="chatMenu scroll" role="menu" onContextMenu={e=>e.preventDefault()}>
  {menu.items.map(({icon:I,label,run})=><button key={label} role="menuitem" onMouseDown={e=>e.preventDefault()} onClick={async()=>{
   close()
   try{await run()}catch(e){err(e)}
  }}><I/>{label}</button>)}
 </div>
}

function planMode(enabled){
 send('desktop_plan_mode',{session:store.sid,enabled})
 set({popup:''})
}
// A renderer can outlive a workspace change. Only the matching acknowledgement
// may clear a draft, and only while it is still the version that was sent.
const submissions=new Map<string,any>()
function submit(kind,payload,clear='chat'){
 const {sid,cwd,inputKey:key,drafts,references,researchDrafts,picks}=store
 if(!store.ready||!key||store.switching||store.submitting[key]||store.attaching[key])return
 const input_id=crypto.randomUUID()
 submissions.set(input_id,{sid,cwd,key,text:drafts[key],refs:references[key],research:researchDrafts?.[key],clear,picks})
 set({submitting:{...store.submitting,[key]:input_id}})
 send(kind,{...payload,session:sid,workspace:cwd,input_id})
}
function receipt({id,accepted}){
 const input=submissions.get(id)
 if(!input)return
 submissions.delete(id)
 const {key,sid,cwd,text,refs,research,clear,picks}=input
 if(store.submitting[key]!==id)return
 set({submitting:{...store.submitting,[key]:null}})
 if(!accepted)return
 if(clear&&store.drafts[key]===text&&store.references[key]===refs)discard(sid,cwd)
 if(clear==='research'&&store.researchDrafts?.[key]===research)
  set({researchDrafts:{...store.researchDrafts,[key]:undefined}})
 if(key===store.inputKey&&clear){
  set({researchMode:null,...(store.picks===picks?{picks:[]}:{}),...(clear==='research'?{researchChat:null}:{})})
 }
}
function ask(message,delivery='',references=[],images=[],fromComposer=false){
 if(fromComposer&&!references.length&&!images.length&&['/compact','压缩上下文','立即压缩上下文','/research','/new','/resume','/api','/model','/effort','/usage','/tools','/init','/instructions','/workspace','/computer'].includes(message.trim()))draft('')
 if(visitChat(message))return
 if(['/plan','/plan off'].includes(message.trim()))return planMode(message.trim()==='/plan')
 if(['/compact','压缩上下文','立即压缩上下文'].includes(message.trim())){set({popup:'meter'});send('desktop_compact',{session:store.sid});return}
 if(message.trim()==='/research')return set({researchMode:store.sid})
 if(!message.trim())return
 if(message==='/new')return openChat()
 if(message==='/resume')return set({search:true})
 if(['/api','/model','/effort'].includes(message))return nav('models')
 if(message==='/computer')return nav('computer')
 if(message==='/usage')return nav('usage')
 if(message==='/tools'){dock.open('catalog');return}
 if(message==='/init'||message==='/instructions')return nav('instructions')
 if(message==='/workspace')return browse(store.cwd,p=>openChat(p),'folder')
 set({page:'chat',panel:'',popup:'',menu:''})
 if(fromComposer)submit('submit_user_turn',{message,delivery,references,images})
 else send('submit_user_turn',{message,delivery,references,images,session:store.sid,workspace:store.cwd})
}
function saveInput(id,path,text,refs){
 if(!id||!path)return
 const key=chatKey(path,id)
 set({drafts:{...store.drafts,[key]:text},references:{...store.references,[key]:refs},draftPaths:{...store.draftPaths,[key]:{id,path}}})
 call('draft',{id,path,text,refs}).catch(err)
}
function setReferences(id,items,path=store.cwd){
 saveInput(id,path,store.drafts[chatKey(path,id)]||'',items)
}
function discard(id,path=store.cwd){saveInput(id,path,'',[])}
let recovering=null
function inputParts(message,{references=[],images=[],folders=[]}={}){
 const quoted=new Set(references.map(x=>JSON.stringify(x)))
 const text=message.split('\n').filter(line=>!quoted.has(line)).join('\n')
 const refs=[...references.map(path=>({path,folder:folders.includes(path)})),...images.map(path=>({path,image:true}))]
 return {text,refs}
}
function visitTask(row,input=null){
 const {id,path}=row
 const key=chatKey(path,id)
 const saved=key===store.inputKey||parkedChats.has(key)||store.threads.some(x=>x.id===id&&x.area==='active'&&x.path===path)
 const {text,refs}=input?inputParts(input.message,input):{text:store.drafts[key]||'',refs:store.references[key]||[]}
 if(input||!saved)recovering={id,path,text,refs,move:!input&&!saved}
 if(key===store.inputKey)restoreInput()
 if(!saved)call('taskRead',{id,path})
 openChat(path,saved?id:'new')
}
function restoreInput(){
 if(!recovering||recovering.path!==store.cwd)return
 const {id,text,refs,move}=recovering
 recovering=null
 const target=store.sid
 const draft=[store.drafts[store.inputKey],text].filter(Boolean).join('\n')
 const items=[...(store.references[store.inputKey]||[]),...refs]
 saveInput(target,store.cwd,draft,[...new Map(items.map(x=>[x.path,x])).values()])
 if(move&&id!==target)discard(id)
}
// Preserve insertion order across native dialogs, paste and drops. In-flight
// file resolution belongs to its original conversation even if the user leaves.
const loadingInputs=new Map<string,Promise<void>>()
function addReferences(load,box?,open=false){
 const {sid,cwd,inputKey:key}=store
 if(!sid||store.switching)return
 set({popup:'',attaching:{...store.attaching,[key]:(store.attaching[key]||0)+1}})
 const job=(loadingInputs.get(key)||Promise.resolve()).then(async()=>{
  const items=await load(store.references[key]||[])
  if(!items?.length)return
  const all=[...(store.references[key]||[]),...items]
  setReferences(sid,[...new Map(all.map(x=>[x.source||x.path,x])).values()],cwd)
  if(store.inputKey===key&&!store.switching){
   if(open)set({page:'chat',panel:''})
   if(!store.panel&&!store.researchChat&&!store.picker)box?.focus()
  }
 }).catch(err).finally(()=>{
  if(loadingInputs.get(key)===job)loadingInputs.delete(key)
  set({attaching:{...store.attaching,[key]:Math.max(0,store.attaching[key]-1)}})
 })
 loadingInputs.set(key,job)
 return job
}
function pasteFiles(e,box){
 const files=Array.from(e.clipboardData.files as FileList)
 if(!files.length)return
 e.preventDefault()
 const images=files.filter(x=>x.type==='image/png')
 const paths=files.filter(x=>x.type!=='image/png').map(x=>api.filePath(x)).filter(Boolean)
 if(paths.length)attach(paths,box)
 if(!images.length){
  if(!paths.length)err(t('请粘贴 PNG 截图或本地文件。','Paste a PNG screenshot or local files.'))
  return
 }
 addReferences(async refs=>{
  const existing=refs.filter(x=>x.image)
  if(images.length+existing.length>8||[...images,...existing].reduce((n,x)=>n+(x.size||x.bytes||0),0)>20*1024*1024)
   throw Error(t('每轮最多 8 张截图，合计 20 MiB。','Up to 8 screenshots and 20 MiB per turn.'))
  return Promise.all(images.map(async f=>call('screenshot',new Uint8Array(await f.arrayBuffer()))))
 },box)
}
function attach(input:string|string[],box?){
 return addReferences(async()=>{
  if(!Array.isArray(input))return call('pickReferences',input)
  if(!input.length)throw Error(t('请拖入本地文件或文件夹。','Drop local files or folders.'))
  return call('references',input)
 },box,!box)
}
function attachImage(box,paths?:string[]){
 return addReferences(async refs=>{
  const existing=refs.filter(x=>x.image)
  const limits={count:existing.length,bytes:existing.reduce((n,x)=>n+(x.bytes||0),0)}
  return paths?call('imageReferences',paths,limits):call('pickReferences','image',limits)
 },box)
}
async function viewReference(item,label){
 if(!item.image)return call('show',item.path)
 const key=store.inputKey
 const url=await call('imagePreview',item.path)
 if(key===store.inputKey)set({text:{image:url,title:label}})
}
function draft(text){saveInput(store.sid,store.cwd,text,store.references[store.inputKey]||[])}
function compose(text){draft([store.drafts[store.inputKey],text].filter(Boolean).join('\n'));set({page:'chat',panel:'',popup:''})}
function browse(path,accept,mode='file'){set({picker:{mode,path,accept,id:++counter}})}
const level=k=>({off:t('关闭','Off'),none:t('无','None'),minimal:t('最低','Minimal'),default:t('默认','Default'),low:t('低','Low'),medium:t('中','Medium'),high:t('高','High'),xhigh:t('极高','Extra high'),max:t('最高','Max')})[k]||k
// A checkpoint sends reset, history rows, then the new session snapshot.
// Keep the previous conversation visible until its replacement is complete.
let restoredRows:any[]|null=null
// Retain live rows only while a task is away. Completed chats use their normal checkpoint.
const parkedChats=new Map<string,any>()
function updateBackground({session,workspace,row:{event_type:k,payload:p}}){
 if(k==='desktop_input_status')return receipt(p)
 const chat=parkedChats.get(chatKey(workspace,session))
 if(!chat)return
 if(k==='state_snapshot')chat.s=p
 if(k==='progress_delta')chat.stage={...p,start:Date.now()}
 if(k==='queued_input_update')Object.assign(chat,{queued:p.count,queue:p.items})
 if(k==='turn_started')Object.assign(chat,{activeTurn:p.turn_id,begin:Date.now(),stage:null,checkChoices:[],nextSteps:[]})
 if(k==='research_progress')chat.liveResearch=p
 if(k==='turn_settled')chat.stream=settleActivity(chat.stream,p.turn_id,p.status)
 if(k==='context_compacting')chat.compacting=p.active
 if(k==='context_compacted')chat.stream.push({role:'compacted',summary:p.summary,automatic:p.automatic,method:p.method||'local'})
 if(k==='next_steps')chat.nextSteps=p.items
 if(k==='skill_choices')chat.checkChoices=p.choices
 if(k==='desktop_design')chat.design=p
 if(['desktop_error','error','api_error'].includes(k))err(file(chat.cwd)+' · '+(p.message||p.text||p.error))
 Object.assign(chat,streamEvent(chat,k,p))
}
function threadList(){
 const list=store.threads.slice()
 for(const chat of parkedChats.values()){
  const id=chat.sid
  if(!list.some(x=>x.id===id&&x.path===chat.cwd))
   list.unshift({id,path:chat.cwd,area:'active',completed:false,title:chat.stream.find(x=>x.role==='user')?.text?.slice(0,80)||t('运行中的任务','Running task')})
 }
 return list
}
function receive({event_type:k,payload:p}){
 const a=store,turn=p.turn_id||0
 if(k==='desktop_input_status')return receipt(p)
 if(k==='offline'){
  for(const [id,value] of submissions)if(value.key===a.inputKey)receipt({id,accepted:false})
 }
 if(k==='computer_state'){
  if(a.cwd===p.workspace&&a.sid===p.session)set({computer:p})
  return
 }
 if(k==='desktop_tasks'){set({tasks:p.tasks});return}
 if(k==='desktop_inbox')return nav('taskInbox')
 if(k==='desktop_changes'){
  if(p.workspace===a.cwd&&p.session===a.sid)set({changes:p})
  return
 }
 if(k==='desktop_fork'){
  if(p.draft){const {text,refs}=inputParts(p.draft,p.attachments);saveInput(p.id,p.path,text,refs)}
  if(a.sid===p.source&&a.cwd===p.path)openChat(p.path,p.id)
  else send('desktop_history',{paths:a.projects})
  return
 }
 if(k==='desktop_switched'){set({switching:false});if(!p.failed)restoreInput();recovering=null;return}
 if(k==='desktop_park'){
  const {s,cwd,sid,stream,busy,designBusy,design,begin,activeTurn,stage,queued,queue,compacting,liveResearch,checkChoices,nextSteps}=a
  parkedChats.set(chatKey(p.workspace,p.session),{s,cwd,sid,stream,busy,designBusy,design,begin,activeTurn,stage,queued,queue,compacting,liveResearch,checkChoices,nextSteps})
  return
 }
 if(k==='desktop_background')return updateBackground(p)
 if(k==='desktop_finished'){
  const key=chatKey(p.workspace,p.session)
  if(a.submitting[key])receipt({id:a.submitting[key],accepted:false})
  parkedChats.delete(chatKey(p.workspace,p.session))
  send('desktop_history',{paths:a.projects})
  if(p.failed)err(t('后台会话意外退出。','Background session disconnected.'))
  return
 }
 if(k==='desktop_resume'){
  const chat=parkedChats.get(chatKey(p.workspace,p.session))
  parkedChats.delete(chatKey(p.workspace,p.session))
  restoredRows=chat.stream
  receive({event_type:'state_snapshot',payload:chat.s})
  set({...chat,switching:false});restoreInput()
  return
 }
 if(k==='transcript_reset'){
  // Only conversation switches end with a session snapshot. A plain reset is immediate.
  restoredRows=p.conversation?[]:null
  if(!restoredRows)set({stream:[],checkChoices:[],nextSteps:[],design:{},popup:'',steps:[],researchMode:null,queued:0,queue:[],changes:null})
  return
 }
 if(k==='offline'||k==='error'||k==='desktop_error')restoredRows=null
 if(k==='state_snapshot'){
  const cwd=p.session.workspace,sid=p.session.session_id,projects=[cwd,...a.projects.filter(x=>x!==cwd)].slice(0,20)
  p.commands=p.commands?.map(c=>c.name==='discover'?{...c,description:t('独立选题与查新 · 可用 --through 限定年份','Discover questions · use --through for a year cutoff')}:c.name==='web'?{...c,description:t('联网检索公开网页和论文','Search the web and literature')}:c.name==='compact'?{...c,description:t('压缩上下文，保留原始聊天记录','Compact context locally')}:c.name==='login'?{...c,description:t('登录 ChatGPT','Sign in to ChatGPT')}:c)
  if(cwd!==a.cwd||sid!==a.sid){
   set({picker:null,text:null,contextMenu:null,menu:'',popup:'',report:null,liveResearch:null,researchViewMode:null,researchDraftOpen:'',computer:null})
   call('computerControl',{command:'get',workspace:cwd,session:sid}).then(r=>{
    if(r&&store.cwd===cwd&&store.sid===sid&&(!store.computer||r.updated>store.computer.updated))set({computer:r})
   }).catch(err)
   if(cwd!==a.cwd)dock?.projectChanged(cwd)
  }
  const transcript=!a.ready||restoredRows?{
   booted:true,busy:false,designBusy:false,stage:null,compacting:false,stream:restoredRows??[],checkChoices:[],nextSteps:[],design:{},popup:'',researchMode:null,queued:0,queue:[],changes:null
  }:{}
  restoredRows=null
  set({...transcript,s:p,cwd,sid,inputKey:chatKey(cwd,sid),projects,ready:true,steps:p.planbox?.items||[],...(cwd!==a.cwd||sid!==a.sid?{runtime:null,execution:null,projectGoal:null,conversationInbox:null,runtimeCursor:0,runtimeEvents:[],runtimeUnread:0}:{})})
  if(cwd!==a.cwd||sid!==a.sid||!a.ready){pref({folder:cwd,projects});send('desktop_history',{paths:projects})}
  if(sid!==a.sid||a.s.active_model_profile_id!==p.active_model_profile_id||a.s.thinking_effort!==p.thinking_effort){if(p.thinking_effort||p.active_model_profile_id?.startsWith('chatgpt/'))info('effort_levels')}
  if(!a.ready||sid!==a.sid||cwd!==a.cwd||a.s.active_model_profile_id!==p.active_model_profile_id)info('context')
  if(!a.ready||sid!==a.sid||cwd!==a.cwd){info('research');if(a.sid&&a.sid!==sid)set({picks:[],researchDraftOpen:''})}
 }
 if(k==='desktop_runtime'){
  if(p.session!==a.sid||p.workspace&&p.workspace!==a.cwd)return
  if(p.error)err(p.error)
  else if(p.action==='execution_options')set({execution:p})
  else if(p.action?.startsWith('inbox_'))set({conversationInbox:p})
  else set({runtime:p,runtimeUnread:p.unread,projectGoal:p.goals?.find(g=>['active','blocked','reviewing'].includes(g.status))||null,
   ...(a.execution&&p.permissions?{execution:{...a.execution,mode:p.permissions.mode}}:{})})
 }
 if(k==='runtime_sync'){
  if(p.workspace!==a.cwd||p.session!==a.sid)return
  const incoming=p.events||[],cursor=Math.max(a.runtimeCursor||0,p.cursor||0)
  const goalChanged=(p.project_goal?.id!==a.projectGoal?.id||p.project_goal?.updated_ms!==a.projectGoal?.updated_ms)
  const unchanged=!goalChanged&&!incoming.length&&cursor===(a.runtimeCursor||0)&&p.unread===a.runtimeUnread
  if(unchanged&&!p.recovered)return
  const events=incoming.length?[...(a.runtimeEvents||[]),...incoming].slice(-200):(a.runtimeEvents||[])
  set({runtimeEvents:events,runtimeCursor:cursor,runtimeUnread:p.unread,projectGoal:p.project_goal})
  if((goalChanged||incoming.length||p.unread!==a.runtimeUnread||p.recovered)&&['agents','goals'].includes(a.panel))send('desktop_runtime',{action:'get',session:a.sid,workspace:a.cwd,agent_id:a.runtime?.selected_agent||''})
 }
 if(k==='research_progress'&&p.workspace===a.cwd&&p.session===a.sid)set({liveResearch:p})
 if(k==='desktop_research_pipeline'){handlePipelineEvent(p);if(p.spec)set({info:{...a.info,research_pipeline:p}})}
 if(k==='research_plan_draft'&&p.session===a.sid)set({researchDraftOpen:p.draft_id,page:'auto',autoTab:'research',researchViewMode:'flow',researchChat:null,popup:''})
 if(k==='context_summary_unavailable'&&p.session===a.sid)err(t('未生成有效摘要，原上下文已保留。可稍后重试或选择本地精简。','No usable summary was produced. Context was kept. Retry or trim locally.'))
 if(k==='context_compacting'&&p.session===a.sid)set({compacting:p.active})
 if(k==='context_compacted'&&p.session===a.sid)set({stream:[...a.stream,{role:'compacted',summary:p.summary,automatic:p.automatic,method:p.method||'local'}]})
 if(k==='cache_usage'&&(!p.session||p.session===a.sid))set({s:{...a.s,cache_usage:p}})
 if(k==='trajectory_changed'&&p.session===a.sid&&dock?.model.getNodeById('trajectory')?.isVisible())info('trajectory')
 if(k==='skill_choices'&&p.session===a.sid)set({checkChoices:p.choices})
 if(k==='desktop_history')set({threads:p.items||[]})
 if(['desktop_chat_records','chats_open'].includes(k))send('desktop_history',{paths:a.projects})
 if(k==='next_steps'&&p.session===a.sid)set({nextSteps:p.items})
 if(k==='turn_started')set({activeTurn:turn,checkChoices:[],nextSteps:[],stage:null,busy:true,begin:Date.now()})
 if(k==='progress_delta')set({stage:{...p,start:Date.now()}})
 if(k==='turn_settled')set({stage:null,stream:settleActivity(a.stream,turn,p.status)})
 if(k==='turn_completed'){set({busy:false,stage:null,queued:0,queue:[],stream:settleActivity(a.stream,turn,p.status)});refresh();info('context');if(dock?.model.getNodeById('trajectory')?.isVisible())info('trajectory');if(dock?.model.getNodeById('research')||a.researchChat)info('research');if(['agents','goals'].includes(a.panel))send('desktop_runtime',{action:'get',session:a.sid,workspace:a.cwd,agent_id:a.runtime?.selected_agent||''})}
 if(k==='queued_input_update'&&p.session===a.sid)set({queued:p.count,queue:p.items})
 if(k==='planbox_update')set({steps:p.items||[]})
 if(k==='desktop_design')set({design:p,designBusy:false})
 if(k==='desktop_design_done'){set({designBusy:false});refresh()}
 if(k==='desktop_workflows'){
  if(p.board)loadBoard(p.board)
  const workflows=p.items||[],boards={...a.boards}
  if(p.saved_id){
   const entry=workflows.find(x=>x.id===p.saved_id)
   if(entry&&boards[a.sid])boards[a.sid]={...boards[a.sid],id:entry.id,name:entry.name}
   err(t('已保存工作流','Workflow saved'))
  }
  if(p.deleted_id)for(const id in boards)if(boards[id].id===p.deleted_id)boards[id]={...boards[id],id:''}
  set({workflows,boards,saveOpen:false})
 }
 if(k==='desktop_tool_status')set({toolStatus:p})
 if(k==='desktop_tool_report'){set({report:p});if(p.appended){set({panel:''});dock?.open('plan')}}
 if(k==='desktop_info'){
  const id=Object.keys(requests).find(x=>requests[x]===p.request)
  if(id==='tool_status'&&a.catalog&&!p.error){
   const groups=a.catalog.groups.map(g=>g.id!=='integration'?g:{...g,tools:[
    ...g.tools.filter(x=>!x.condaAdapter),...(p.adapters||[]).map(x=>({...x,condaAdapter:true}))
   ]})
   set({info:{...a.info,[id]:p},catalog:{...a.catalog,groups}})
  }else if(id)set({info:{...a.info,[id]:p}})
  if(id==='context_summary'&&p.session===a.sid&&p.text)set({text:{markdown:p.text,title:t('上下文摘要','Context summary')},popup:''})
  if(id==='research'&&p.workspace===a.cwd){
   const job=p.cycles?.find(j=>j.session===a.sid)
   if(a.liveResearch?.session!==a.sid||job&&job.updated>=a.liveResearch.updated)set({liveResearch:job})
  }
  if(id==='effort_levels'&&a.s.active_model_profile_id?.startsWith('chatgpt/'))info('context')
 }
 if(k==='profile_preview')set({profilePreview:p})
 if(k==='provider_profiles'){const available={...a.available};const discovery={...a.discovery};const changed=p.saved_id||p.deleted_id;if(changed){delete available[changed];delete discovery[changed]}
  const picks=(a.picks||[]).filter(v=>p.items.some(x=>x.id===v.id&&!x.removed_models?.includes(v.model)))
  set({profiles:p,available,discovery,picks,...(p.notice?{info:{...a.info,context:null}}:{})});if(p.notice){send('refresh_state');info('context')}}
 if(k==='model_choices'&&p.profile_id){
  if(p.stale){set({discovery:{...a.discovery}});return}
  if(!p.error&&p.profile_id==='chatgpt'&&a.s.model_mode==='chatgpt')info('effort_levels')
  const available={...a.available}
  if(!p.error)available[p.profile_id]=p.models||[]
  set({available,discovery:{...a.discovery,[p.profile_id]:p}})
  if(p.profile_id===a.profiles?.active)info('context')
 }
 if(k==='instruction_files')set({instructions:p})
 if(k==='desktop_jobs')set(p.log!=null?{jobLog:p.log}:{jobs:p.items})
 if(k==='desktop_environment'){info('diagnostics');info('tool_status')}
 if(k==='genome_progress')set({progress:p.text})
 if(k==='genome_library'){set({gen:p,progress:''});if(p.error)err(p.error)}
 if(k==='desktop_skills'){
  set({skillBusy:false})
  if(p.error)err(p.error)
  else{
   const mcpLabel=p.mcpAction==='mcp_enable'?t('已启用 ','Enabled '):p.mcpAction==='mcp_disable'?t('已停用 ','Disabled '):t('已移除 ','Removed ')
   const skillStatus=p.mcpAction==='mcp_list'?a.skillStatus:p.installed?t('已安装 ','Installed ')+p.installed:p.removed?t('已移除 ','Removed ')+p.removed:p.servers?t('已导入 ','Imported ')+p.servers.join(', '):p.mcpAction?mcpLabel+p.mcpTarget:''
   set({...(p.items?{skills:p.items}:{}),skillStatus,...(p.candidates?{skillSources:p.candidates}:{}),...(p.mcp?{mcpConfig:p.mcp}:{})})
   if(p.mcpAction&&p.mcpAction!=='mcp_list')info('context')
   if(p.servers)send('desktop_skills',{action:'mcp_list'})
   if(skillStatus){info('installed');info('context')}
  }
 }

 if(k==='settings_finished')send('refresh_state')
 if(k==='settings_notice'&&!p.text.startsWith('Thinking effort:'))err(p.text)
 if(k==='error'||k==='answer_reset')set({nextSteps:[]})
 if(k==='offline')set({switching:false,ready:false,booted:true,busy:false,compacting:false,stage:null,queued:0,stream:a.stream.map(row=>row.streaming?{...row,streaming:false}:row.status==='running'?{...row,status:'cancelled',ms:Date.now()-row.start}:row)})
 if(k==='api_error')set({connectionError:{message:p.message}})
 if(['desktop_error','error','api_error','profile_error'].includes(k)){err(p.message||p.text||p.error)}
 if(k==='terminal')receiveTerminal(p)
 const patch=streamEvent(a,k,p,restoredRows)
 if(patch)set(patch)
}
function streamEvent(a,k,p,restoredRows=null){
 // Parallel tool workers can lack the bridge thread's turn_id.
 const turn=p.turn_id??(a.busy&&!restoredRows?a.activeTurn:0)??0
 if(k==='desktop_anchor'){
  const rows=a.stream.slice(),index=rows.findLastIndex(x=>x.role==='user'&&x.turn===turn&&x.historyIndex==null)
  if(index>=0)rows[index]={...rows[index],historyIndex:p.index,imageCount:p.image_count,attachments:p.attachments}
  return {stream:rows}
 }
 if(k==='answer_reset')return ({stream:a.stream.filter(x=>!(x.turn===turn&&x.streaming))})
 if(['answer_delta','transcript_delta','markdown_document','thinking_end','thinking_delta','execution_detail'].includes(k)){
  const rows=restoredRows??a.stream.slice(),msg={...(p.item||p)}
  if(msg.role==='user'&&msg.text?.startsWith('/workflow ')&&msg.text.includes('\n{')){
   try{const [head,...body]=msg.text.split('\n');const parsed=JSON.parse(body.join('\n'));const list=parsed.nodes?.map(x=>x.title)||parsed.tbtools_plugins
   if(list)msg.text=[head.slice(10),parsed.goal,list.join(' → ')].filter(Boolean).join('\n')}catch{}
  }
  if(msg.text==='New conversation'||msg.text?.startsWith('Resumed · '))return
  if(['answer_delta','transcript_delta','markdown_document'].includes(k)){
   const index=restoredRows?-1:rows.findIndex(x=>x.turn===turn&&x.streaming)
   const live=k==='answer_delta',role=msg.role||'agent'
   const row={role,historyIndex:p.history_index,imageCount:p.image_count,attachments:p.attachments,restored:!!p.restored||!!restoredRows,text:(live&&index>=0?rows[index].text:'')+(msg.text||''),streaming:live,wasStreaming:live||index>=0,notice:msg.item_type==='notice',turn}
   if(!restoredRows&&role==='user'&&rows.at(-1)?.role==='user'&&rows.at(-1).turn===turn&&rows.at(-1).text===row.text)return
   if(index>=0&&role==='agent')rows[index]=row;else rows.push(row)
  }else{
   const thinking=k==='thinking_delta'||k==='thinking_end'
   const key=(restoredRows?'history:'+p.after+':':'')+(thinking?'thought:'+p.id:turn+':'+(p.id||k))
   const i=rows.findIndex(x=>x.key===key),old=rows[i]
   const text=thinking?(k==='thinking_end'?p.text:(old?.text||'')+(p.text||p.delta||'')):
    [p.output,p.error].filter(Boolean).join('\n')
   if(thinking&&!text?.trim()&&!old)return
   const row={key,role:'detail',kind:thinking?'thinking':k,title:p.title||p.message,text,turn,
    model:p.model,summary:p.summary,status:k==='thinking_delta'?'running':p.status,ms:p.elapsed_ms,
    truncated:p.truncated,start:old?.start??(p.restored?p.started_at:Date.now()-(p.elapsed_ms||0))}
   if(i<0)rows.push(row);else rows[i]=row
  }
  if(!restoredRows)return ({stream:rows,...(msg.role==='user'?{}:{stage:null})})
 }
}
function setup(){
 document.addEventListener('oggi-open-chat',(e:CustomEvent)=>visitChat(e.detail))
 api.on(receive)
 call('start').then(({cwd,home,prefs,catalog,inputState})=>{
  const drafts={},references={},draftPaths={}
  for(const row of Object.values(inputState.drafts) as any){
   const key=chatKey(row.path,row.id)
   drafts[key]=row.text;references[key]=row.refs;draftPaths[key]={path:row.path,id:row.id}
  }
  set({drafts,references,draftPaths,tasks:inputState.tasks})
  if(inputState.warning)err(inputState.warning)
  const projects=Array.from(new Set([cwd,...(prefs.projects||[])]))
  set({cwd,home,prefs,catalog,projects,hello:greeting(),tab:prefs.section||'projects'})
  send('desktop_history',{paths:projects});send('desktop_poll',{after:0});info('context')
  setInterval(()=>{if(store.ready)send('desktop_poll',{after:store.runtimeCursor||0,session:store.sid,workspace:store.cwd})},3500)
 })
}
function GoalIcon(){
 return <svg className="goalIcon" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" strokeLinecap="round" strokeLinejoin="round">
  <path d="M12 4.1a9 9 0 1 0 7.9 7.9M10 8a5 5 0 1 0 6 6"/>
  <path d="M11 13 18 6m-1 1V4.5L20 1.5V4h2.5l-3 3Z"/>
  <circle cx="11" cy="13" r="1" fill="currentColor"/>
 </svg>
}
function Icon({i:I,label,click,disabled=false,cls=''}){
 return <button className={'icon '+cls} aria-label={label} title={label} disabled={disabled} onClick={click}><I/></button>
}
function Tabs({pairs,value,change}){
 return <div className="tabs">{pairs.map(([k,name])=><button key={String(k)} aria-pressed={value===k} className={value===k?'on':''} onClick={()=>change(k)}>{name}</button>)}</div>
}
let interactionDoc=document
function layerDocument(){
 return interactionDoc.defaultView&&!interactionDoc.defaultView.closed?interactionDoc:document
}
function Modal({children,close,cls=''}){
 const host=ref<HTMLDivElement>(null)
 const [doc]=state(layerDocument)
 const [previous]=state(()=>doc.activeElement as HTMLElement)
 React.useLayoutEffect(()=>{
  const layer=host.current
  const dialog=layer.querySelector<HTMLElement>('.modal')
  const below=Array.from(layer.parentElement.children).filter((x:HTMLElement)=>x!==layer&&!x.inert&&
   x.matches('.wbLayout,.wbChild,.top,.veil,.toolbarPopup'))
  for(const el of below)el.inert=true
  if(!dialog.contains(doc.activeElement)){
   const initial=dialog.querySelector<HTMLElement>('.researchForm textarea,.fileTree[role=tree],input[aria-label="目录路径"]')
   ;(initial||dialog).focus({preventScroll:true})
  }
  function tab(e){
   if(e.key!=='Tab'||layer.inert||e.defaultPrevented)return
   const focusable=Array.from(dialog.querySelectorAll<HTMLElement>('button,input,textarea,select,a[href],[tabindex]'))
    .filter(x=>x.tabIndex>=0&&!x.matches(':disabled')&&x.getClientRects().length)
   const pos=focusable.indexOf(doc.activeElement as HTMLElement)
   if(pos<0||(e.shiftKey?pos===0:pos===focusable.length-1)){
    e.preventDefault()
    focusable[e.shiftKey?focusable.length-1:0]?.focus()
   }
  }
  doc.addEventListener('keydown',tab)
  return ()=>{
   doc.removeEventListener('keydown',tab)
   for(const el of below)el.inert=false
   if(previous?.isConnected)previous.focus({preventScroll:true})
  }
 },[])
 return createPortal(<div ref={host} className="veil" onMouseDown={e=>{if(e.target===e.currentTarget)close()}}>
  <section className={'modal '+cls} tabIndex={-1} role="dialog" aria-modal="true">{children}</section>
 </div>,doc.querySelector('.shell')||doc.body)
}
function Sidebar({a}){
 const [edit,rename]=state(''),[title,write]=state('')
 const folded=new Set<string>(Array.isArray(a.prefs.collapsedProjects)?a.prefs.collapsedProjects:[])
 function foldProjects(paths){
  set({menu:''})
  pref({collapsedProjects:paths})
 }
 function toggleProject(path){
  if(folded.has(path))folded.delete(path)
  else folded.add(path)
  foldProjects(a.projects.filter(p=>folded.has(p)))
 }
 const folder=()=>browse(a.cwd,path=>openChat(path),'folder')
 const item=(I,name,action)=> <button className="nav" onClick={action}><I/>{name}</button>
 function row(r){
 const key=r.path+r.id,editing=key===edit,current=a.sid===r.id&&r.path===a.cwd
 return <div className="threadGroup" key={key}>
 <div className={'thread'+(current?' active':'')} data-menu={a.menu===key||undefined} onContextMenu={e=>showMenu(e,[
  chatLink(r.id),copyItem(t('复制对话标题','Copy title'),r.title),
  {label:t('重命名','Rename'),icon:Pencil,run:()=>{rename(key);write(r.title)}},
  {label:t('归档','Archive'),icon:Archive,run:()=>chatAction(r,'archive')}
 ])}>
 {editing?<form onSubmit={e=>{e.preventDefault();if(title.trim())chatAction(r,'rename',title);rename('')}}><input autoFocus value={title} onChange={e=>write(e.target.value)} onKeyDown={e=>{if(e.key==='Escape')rename('')}}/><button><Check/></button></form>:<>
 {parkedChats.has(chatKey(r.path,r.id))?<span className="runningChat pulse" aria-label={t('后台运行中','Running in background')} title={t('后台运行中','Running in background')}><Clock/></span>:<Icon i={r.completed?CircleCheck:Circle} label={r.completed?t('重新打开','Reopen'):t('标记完成','Mark done')} click={()=>chatAction(r,r.completed?'reopen':'complete')} cls="status"/>}
 <button className="clip grow" title={r.title} aria-current={current?'page':undefined} onClick={()=>openChat(r.path,r.id)}>{r.title}</button>
 <Icon i={Ellipsis} label={t('操作','Actions')} click={()=>set({menu:a.menu===key?'':key})}/></>}
 </div>
 {a.menu===key&&<div className="options"><button onClick={()=>{rename(key);write(r.title);set({menu:''})}}><Pencil/>{t('重命名','Rename')}</button><button onClick={()=>chatAction(r,'archive')}><Archive/>{t('归档','Archive')}</button><button onClick={()=>chatAction(r,'trash')}><Trash2/>{t('移到回收站','Move to trash')}</button></div>}
 </div>}
 const list=threadList().filter(r=>r.area==='active')
 const unread=Object.values(a.tasks).filter((r:any)=>r.unread).length
 const pendingDraft=Object.keys(a.draftPaths).some(id=>a.drafts[id]||a.references[id]?.length)
 return <aside>
 {item(SquarePen,t('新建对话','New chat'),()=>openChat())}
 {item(History,t('自动化','Automations'),()=>set({page:'auto',autoTab:a.liveResearch?.state==='running'?'research':'design',popup:''}))}
 <div className="flex taskNav">{item(Search,t('搜索','Search'),()=>set({search:true}))}
  <button title={t('任务与草稿','Tasks and drafts')} aria-label={t('任务与草稿','Tasks and drafts')} onClick={()=>nav('taskInbox')}><Bell/>{unread||pendingDraft&&<Pencil/>||null}</button>
 </div>
 <Tabs value={a.tab} change={section=>{set({tab:section});pref({section})}} pairs={[['open',t('进行中','Active')],['done',t('已完成','Done')],['projects',t('项目','Projects')]]}/>
 <div className="flex muted sub projectActions">
  <span className="grow">{t('项目','Projects')}</span>
  {a.tab==='projects'&&<>
   <Icon i={ChevronsUpDown} label={t('全部展开','Expand all')} disabled={!a.projects.some(p=>folded.has(p))} click={()=>foldProjects([])}/>
   <Icon i={ChevronsDownUp} label={t('全部收起','Collapse all')} disabled={a.projects.every(p=>folded.has(p))} click={()=>foldProjects(a.projects)}/>
  </>}
  <Icon i={FolderPlus} label={t('添加文件夹','Add folder')} click={folder}/>
 </div>
 <div className="scroll grow sidebarList" key={a.tab}>{a.tab==='projects'?a.projects.map(path=>{
  const expanded=!folded.has(path),chats=list.filter(x=>x.path===path)
  return <div key={path} className="project">
   <div className="flex projectRow" data-current={a.cwd===path||undefined} data-menu={a.menu===path||undefined}>
    <button className="projectToggle" aria-label={expanded?t('收起项目','Collapse project'):t('展开项目','Expand project')} aria-expanded={expanded} onClick={()=>toggleProject(path)}><ChevronRight className="projectArrow"/></button>
    <button className="projectName grow clip" title={path} draggable onDragStart={e=>dragPath(e,path)} onClick={()=>{
     if(!expanded)toggleProject(path)
     openChat(path,a.cwd===path?a.sid:chats[0]?.id||'new')
    }}>
     <Folder/><span className="clip">{file(path)}</span>
    </button>
    <Icon i={Plus} label={t('新建对话','New chat')} click={()=>openChat(path)}/>
    <Icon i={Ellipsis} label={t('项目操作','Project actions')} click={()=>set({menu:a.menu===path?'':path})}/>
   </div>
   {a.menu===path&&<div className="options">
    {a.cwd===path?<button onClick={()=>nav('goals')}><GoalIcon/>{t('目标模式','Goal mode')}</button>:
     <button onClick={()=>openChat(path,chats[0]?.id||'new')}>{t('打开项目','Open project')}</button>}
    <button onClick={()=>call('show',path)}>{t('在文件管理器中显示','Reveal folder')}</button>
    <button disabled={a.cwd===path||chats.some(x=>parkedChats.has(chatKey(x.path,x.id)))} onClick={()=>{
     const projects=a.projects.filter(x=>x!==path)
     set({projects,menu:''});pref({projects,collapsedProjects:projects.filter(x=>folded.has(x))})
     send('desktop_history',{paths:projects})
    }}>{t('从列表移除','Remove from list')}</button>
   </div>}
   <div className="projectChats" inert={!expanded||undefined} aria-hidden={!expanded}>
    <div>{chats.length?chats.map(row):<small className="projectEmpty">{t('暂无对话','No chats yet')}</small>}</div>
   </div>
  </div>
 }):list.filter(r=>r.completed===(a.tab==='done')).map(row)}</div>
 <div className="sidefoot flex"><button className="sideAction grow" onClick={()=>nav('general')}><Settings/>{t('设置','Settings')}</button><button className="sideAction" title={t('工作区','Workspace')} aria-label={t('工作区','Workspace')} onClick={()=>nav('workspace')}><FolderTree/></button></div></aside>
}
function Finder({a}){
 const [q,Q]=state(''),[tab,T]=state('active'),[index,I]=state(0)
 const hits=[...(tab==='active'?a.projects.map(path=>({path,title:file(path)})):[]),...threadList().filter(x=>x.area===tab)].filter(x=>(x.title+x.path).toLowerCase().includes(q.toLowerCase()))
 function enter(x){if(!x)return;if(tab!=='active'){chatAction(x,'restore');return}openChat(x.path,x.id||a.threads.find(r=>r.path===x.path&&r.area==='active')?.id||'new')}
 effect(()=>{(a.searchDoc||document).getElementById('hit'+index)?.scrollIntoView({block:'nearest'})},[index])
 return <Modal cls="finder chatFinder" close={()=>set({search:false})}><div className="flex"><Search/><input autoFocus className="grow bare" placeholder={t('搜索会话或项目','Search chats and projects')} value={q} onChange={e=>{Q(e.target.value);I(0)}} onKeyDown={e=>{if(e.key==='ArrowDown')I(Math.max(0,Math.min(hits.length-1,index+1)));if(e.key==='ArrowUp')I(Math.max(0,index-1));if(e.key==='Enter')enter(hits[index])}}/><button onClick={()=>set({search:false})}>{t('关闭','Close')}</button></div>
 <Tabs value={tab} change={k=>{T(k);I(0)}} pairs={[['active',t('全部','All')],['archive',t('已归档','Archived')],['trash',t('回收站','Trash')]]}/>
 <div className="scroll grow">{!hits.length&&<p className="muted">{t('没有匹配的结果','No results')}</p>}{hits.map((x,i)=><div className="flex" key={i}><button id={'hit'+i} className={'grow result '+(index===i?'active':'')} onClick={()=>enter(x)}>{x.id?<MessageSquare/>:<Folder/>}<span className="clip grow">{x.title}</span><small className="clip">{x.path.replace(a.home,'~')}</small>{tab!=='active'?t('还原','Restore'):'↵'}</button>{tab==='archive'&&<Icon i={Trash2} label={t('删除','Delete')} click={()=>chatAction(x,'trash')}/>}</div>)}</div>
 <small>↑ ↓ {t('选择','Select')}　 ↵ {t('打开','Open')}　 ⎋ {t('关闭','Close')}</small></Modal>
}
function Picker({a}){
 const current=a.picker
 const close=()=>{if(store.picker===current)set({picker:null})}
 return <Modal cls="finder treePicker" close={close}><TreePicker key={current.id} a={a} t={t} close={close}
  select={x=>{if(store.picker!==current)return;close();current.accept?.(x)}}/></Modal>
}
function Pending({a}){
 const stage=a.stage
 const waiting=stage?.phase==='waiting'&&stage.message?.startsWith('Waiting for ')
 const label=a.compacting?t('正在压缩上下文…','Compacting…'):waiting?
  t('正在等待 ','Waiting for ')+stage.message.slice(12).replace(/(?:…|\.\.\.)$/,'')+'…':
  stage?.message==='oggi · reported'?t('子任务已返回，正在汇总…','Subtask returned. Reviewing results…'):
  stage?.message==='oggi · failed'?t('子任务失败，正在检查…','Subtask failed. Checking…'):
  stage?.message||t('处理中…','Working…')
 return <div className="activityHead pendingLine" role="status"><span className="pulse">{label}</span>
  <Duration t={t} start={stage?.start||a.begin} running={true} ms={null}/>
  {!!a.queued&&<small>{t('排队中 ','Queued ')}{a.queued}</small>}
 </div>
}

// Keep the welcome view in the same grid cell as the transcript during its
// short exit. A history restore must never animate a greeting over old messages.
function ChatWelcome({a,visible,greeting}){
 const [dismissed,dismiss]=state('')
 const previous=visible&&a.ready&&a.prefs.suggestions!==false&&a.researchMode!==a.sid&&!a.picks?.length&&
  a.threads.find(r=>r.area==='active'&&!r.completed&&r.path===a.cwd&&r.id!==a.sid)
 const [last,remember]=state(previous)
 effect(()=>{if(visible)remember(previous)},[visible,previous])
 const item=visible?previous:last
 return <div className="chatIntro" aria-hidden={!visible} inert={!visible||undefined}>
  <div className={visible?'greeting welcome':'greeting'}>{greeting}</div>
  {item&&dismissed!==item.id&&<div className="resumeLine">
   <button className="resumeChat" title={item.title} onClick={()=>openChat(item.path,item.id)}>
    <span className="clip">{t('继续上次对话','Resume chat')} · {item.title}</span><ArrowUpRight aria-hidden="true"/>
   </button>
   <Icon i={X} cls="dismissResume" label={t('隐藏续聊提示','Dismiss previous chat')} click={()=>dismiss(item.id)}/>
  </div>}
 </div>
}

function Chat({a}){
 const researchBusy=a.busy&&a.liveResearch&&a.liveResearch.session===a.sid&&a.liveResearch.state==='running'
 const d=a.drafts[a.inputKey]||'', box=ref(null),feed=ref(null),pinned=ref(true)
 const entries=a.stream,effort=a.s.thinking_effort
 const mode=activityMode(a.prefs.activityMode)
 const transcript=memo(()=>groupActivity(entries),[entries])
 const hasActivity=entries.some(x=>x.status==='running'||x.streaming)
 const pending=a.busy&&a.stage?.phase!=='queue_edit'&&(a.compacting||(!hasActivity&&(a.stage||entries.at(-1)?.role!=='agent')))
 effect(()=>{if(!a.switching)box.current?.focus()},[a.sid,a.switching])
 effect(()=>{if(d.startsWith('@')&&!a.skills&&!a.skillBusy)skillAction()},[d.startsWith('@')])
 React.useLayoutEffect(()=>{if(feed.current&&pinned.current)feed.current.scrollTop=feed.current.scrollHeight},[entries,a.stage])
 const greet=[t('你好，今天想研究什么？','Hello. What would you like to explore?'),t('今天，想从哪个问题开始？','What question shall we start with today?'),t('欢迎回来，今天有什么新想法？','Welcome back. What’s on your mind?'),t('有了新发现？一起看看。','Found something interesting? Let’s take a look.'),t('先从一个小问题开始吧。','Let’s start with one small question.'),t('今天的数据里，藏着什么线索？','What clues are in today’s data?')]
 const drop=usePathDrop(paths=>attach(paths,box.current),!a.ready||a.switching,
  ()=>{if(store.popup||store.contextMenu)set({popup:'',contextMenu:null})})
 const refs=a.references[a.inputKey]||[]
 const m=useMentions(a,d,box,(entry,text)=>{
  saveInput(a.sid,a.cwd,text,refs.some(x=>x.path===entry.path)?refs:[...refs,{path:entry.path,folder:entry.folder}])
 })
 const recall=useInputHistory(entries,d,refs,box,row=>{
  const restored=row?inputParts(row.text,row.attachments):{text:'',refs:[]}
  saveInput(a.sid,a.cwd,restored.text,restored.refs)
  return restored
 })
 const processing=a.attaching[a.inputKey]||a.submitting[a.inputKey]
 const showStop=a.busy&&!d.trim()&&!refs.length
 const delivery=researchBusy?(a.prefs.researchDelivery||'default'):(a.prefs.chatDelivery||'default')
 const modelName=a.s.model_label?.endsWith('unconfigured')?t('配置模型','Set model'):a.s.model_label?.split(' · ').pop()
 const goal=a.projectGoal
 const goalText=goal?.status==='blocked'?t('已达上限','Limit reached'):goal?.status==='reviewing'?t('验收中','Reviewing'):
  t('目标模式','Goal mode')+(goal?' · '+goal.turns+'/'+(goal.turn_limit??'∞'):'')
 const sendNow=(override='')=>{
  if(store.attaching[a.inputKey]||store.submitting[a.inputKey]||store.switching||store.inputKey!==a.inputKey||
     !a.ready||(!d.trim()&&!refs.length)||(store.drafts[a.inputKey]||'')!==d||store.references[a.inputKey]!==a.references[a.inputKey])return
  m.reset();recall.reset()
  const images=refs.filter(x=>x.image).map(x=>x.path)
  const paths=refs.filter(x=>!x.image).map(x=>x.path)
  if(refs.length&&!a.busy&&(a.researchMode===a.sid||/^\s*\/research(?:\s|$)/.test(d)))return openResearch(d)
  if(images.length&&/^\s*[/@$]/.test(d))return err(t('请在普通对话中发送截图，或从自主研究中添加材料。','Send screenshots in chat or add them to Research.'))
  const content=[d.trim()?d:images.length&&t('请查看截图','Review the screenshot'),...paths.map(path=>JSON.stringify(path))].filter(Boolean).join('\n')
  pinned.current=true
  if(chatRef.test(d.trim())&&!refs.length){draft('');visitChat(d);return}
  if(['/plan','/plan off'].includes(d.trim())){
   if(a.busy)return
   set({researchMode:null});draft('');ask(d);return
  }
  if(/^\s*\/discover(?:\s|$)/i.test(d)){
   if(a.busy)return
   set({popup:''})
   if(a.picks?.length){submit('desktop_agents',{models:a.picks,message:content.trim(),references:paths})}
   else ask(content.trim(),'',paths,[],true)
   return
  }
  if(a.researchMode===a.sid&&!a.busy&&!/^[@$]/.test(d)){
   set({popup:''})
   const message=/^\/research\b/.test(d)?content:'/research '+content
   if(a.picks?.length){submit('desktop_agents',{models:a.picks,message,references:paths})}
   else ask(message,'',paths,[],true)
   return
  }
  if(!researchBusy&&a.picks?.length&&!/^[@$/]/.test(d)){
   if(a.busy)return
   submit('desktop_agents',{models:a.picks,message:content,references:paths,images});return
  }
  ask(content,a.busy?(override||delivery):'',paths,images,true)}
 const modelButton=ref<HTMLButtonElement>(null),controls=ref<HTMLDivElement>(null)
 const {total:tokens,limit,v:usage,estimated}=contextUsage(a)
 const usageLabel=usage.breakdown?(estimated?'≈':'')+Math.floor(tokens*100/limit)+'%':''
 const contextLabel=t('上下文','Context')
 const effortLabel=a.s.model_id?level(effort):''
 const modelLabel=[a.s.model_label,effortLabel].filter(Boolean).join(' · ')
 const showContext=()=>{info('context');set({popup:a.popup==='meter'?'':'meter'})}
 const skillNames=a.skills?.map(x=>x.name)||a.info.context?.skills||[]
 const selectedSkill=(a.skills||[]).find(x=>d.startsWith('@'+x.name+' '))
 const shortcuts=(selectedSkill?.choices||[]).filter(x=>x.toLowerCase().startsWith(d.slice(selectedSkill.name.length+2).toLowerCase())&&d!=='@'+selectedSkill.name+' '+x)
 const matchingSkills=/^[@$][\w.-]*$/.test(d)?skillNames.filter(n=>n.toLowerCase().startsWith(d.slice(1).toLowerCase())&&n!==d.slice(1)):[]
 const planCommand=a.s.plan_mode?'/plan off':'/plan'
 const commands=d.startsWith('/')&&(!d.includes(' ')||planCommand.startsWith(d))?[
  {usage:planCommand,description:a.s.plan_mode?t('退出规划，保留草案','Leave planning and keep the draft'):t('进入规划模式，先拟方案，不执行分析','Plan without running the analysis'),insert_text:planCommand},
  {usage:'/computer',description:t('查看电脑操作与接管','Computer Use and takeover'),insert_text:'/computer'},
  {usage:'/discover 主题',description:t('先查文献并审核科学问题','Review the question before researching'),insert_text:'/discover '},
  {usage:'/research',description:t('自主研究与论文写作','Research and manuscript writing'),insert_text:'/research'},
  ...(a.s.commands||[]).filter(x=>!['plan','discover','research'].includes(x.name))].filter(x=>x.usage.startsWith(d)&&x.usage!==d):[]
 return <div className={'chat'+(drop.active?' fileDrag':'')} {...drop.events}>
 <div className="chatStage grow">
 <ChatWelcome a={a} visible={!transcript.length} greeting={greet[a.hello]}/>
 {!!transcript.length&&<div className="scroll grow" ref={feed} onScroll={e=>{let el=e.currentTarget;pinned.current=el.scrollHeight-el.scrollTop-el.clientHeight<75}}><div className="transcript">{transcript.map(({steps,key,row:r,index:i})=>steps?
   <ActivityGroup key={mode+':'+key} steps={steps} mode={mode} t={t} language={a.prefs.language}/>:
   r.role==='compacted'?<div key={i} className="compactMark"><button onClick={()=>{info('context');set({popup:'meter'})}}>
  <AlignLeft/>{r.method==='model'?(r.automatic?t('已自动压缩上下文','Context auto-compacted'):t('上下文已压缩','Context compacted')):(r.automatic?t('已自动精简上下文','Context auto-simplified'):t('上下文已本地精简','Context simplified locally'))}<ChevronRight/></button></div>:<div key={i} className={'msg '+r.role} onContextMenu={e=>messageMenu(e,r)}>
 {!!r.imageCount&&<small className="block">{r.imageCount}{t(' 张截图',' screenshots')}</small>}
 <div className="messageBody"><AnswerBody a={a} r={r} i={i}/></div>
 <div className="messageActions">
  <Icon i={Copy} label={t('复制','Copy')} click={()=>copyText(r.text,a.prefs.language)}/>
  {Number.isInteger(r.historyIndex)&&<>
   {r.role==='user'&&<Icon i={Pencil} label={t('编辑此消息','Edit message')} click={()=>forkChat(r,true)}/>}
   <Icon i={GitBranch} label={t('从此消息建立分支','Fork at this message')} click={()=>forkChat(r)}/>
  </>}
 </div></div>)}{pending&&<Pending a={a}/>}</div></div>}
 </div>
 {a.checkChoices?.length&&!a.busy&&!d&&!a.popup?
  <div className="serverChecks"><div className="flex"><small className="grow">{a.s.plan_mode?t('退出规划后可执行只读检查','Exit plan mode to run a check'):t('本机只读检查 · 点击执行','Local read-only checks · Click to run')}</small>
   <Icon i={X} label={t('关闭','Close')} click={()=>set({checkChoices:[]})}/></div>
   {a.s.plan_mode?<button className="outline" onClick={()=>planMode(false)}>{t('退出规划','Exit plan mode')}</button>:
   <div className="scroll flex wrap">{a.checkChoices.map(x=><button key={x.message} onClick={()=>ask(x.message)}><Server/>{x.target} · {x.action}</button>)}</div>}
  </div>:<NextSteps a={a} t={t} accept={value=>{draft(value);box.current?.focus()}}/>}
 <ComputerStrip a={a} t={t} inspect={()=>nav('computer')}/>
 <InputQueue a={a} t={t} send={send}/>
 <div className="composer">
 <Mentions m={m} t={t}/>
 {!!a.attaching[a.inputKey]&&<small role="status">{t('正在添加附件…','Adding attachments…')}</small>}
 {a.liveResearch&&a.liveResearch.session===a.sid&&a.liveResearch.workspace===a.cwd&&<button className="researchLink" title={a.liveResearch.stage} onClick={()=>set({page:'auto',autoTab:'research',researchViewMode:'timeline',popup:''})}>
  <FlaskConical/><span className="clip grow">{t('自主研究','Research')} · {t('第 ','Round ')}{a.liveResearch.round}{t(' 轮','')} · {a.liveResearch.stage}</span><ChevronRight/></button>}
 {!!a.sid&&a.researchMode===a.sid&&<div className="flex researchPrompt"><FlaskConical/><b>{t('自主研究','Research')}</b><small className="grow">{t('默认 3 轮 · 可指定联网检索、期刊和参考论文','3 rounds · Specify public search, journal and references')}</small>
   <button onClick={()=>openResearch(d)}>{t('材料与模型','Sources and models')}<ChevronRight/></button>
   <button onClick={()=>openResearchFlow('')}><Workflow/>{t('流程与技能','Flow & skills')}</button>
   <Icon i={X} label={t('退出自主研究模式','Exit research mode')} click={()=>set({researchMode:null})}/></div>}
 {a.popup==='meter'&&<ContextMeter {...{a,t,pref,send,info}} anchor={modelButton.current}/>}

 {a.picks?.length>0&&refs.length>0&&<small>{t('所选模型将收到图片、文本片段和目录中的文件名。','The selected models receive attached images, text excerpts and top-level folder names.')}</small>}
 {a.picks?.length>0&&<div className="flex wrap chosen"><Users/>{a.picks.map(x=><span key={x.id+x.model}>{x.label} · {x.model||'Codex'}</span>)}<Icon i={X} label={t('取消多模型','Clear models')} click={()=>set({picks:[]})}/></div>}
 {shortcuts.length>0&&<div className="scroll skillShortcuts"><small>{t('本机快捷操作 · 发送后执行','Local checks · Send to run')}</small>
  <div className="flex wrap">{shortcuts.map(x=><button key={x} onClick={()=>{draft('@'+selectedSkill.name+' '+x);box.current.focus()}}>{x}</button>)}</div></div>}
 {matchingSkills.length>0&&<div className="scroll suggestions">{matchingSkills.map(name=><button key={name} onClick={()=>chooseSkill(name)}><FileText/>@{name}</button>)}</div>}
 {commands?.length>0&&<div className="scroll suggestions">{commands.map(x=><button key={x.usage} onClick={()=>{if(x.insert_text==='/research'){draft('');set({researchMode:a.sid});box.current.focus()}else{draft(x.insert_text);box.current.focus()}}}><code>{x.usage}</code><small>{x.description}</small></button>)}</div>}
 {!!refs.length&&<div className="chatRefs scroll flex wrap" aria-label={t('本轮引用','Turn references')}>
  {refs.map((item,i)=>{
   const {path,folder,image,thumb,source}=item
   const name=source?basename(source):image?t('截图 ','Screenshot ')+refs.slice(0,i+1).filter(x=>x.image).length:basename(path)
   const label=!image&&refs.some(x=>x!==item&&!x.image&&basename(x.path)===name)?
    path.split(/[\\/]/).slice(-2).join('/'):name
   const asImage=!image&&!folder&&/\.(?:png|jpe?g)$/i.test(path)
   return <span key={path} title={source||path} className="chatRef flex">
    <button className="refName" title={image?t('预览图片','Preview image'):path}
     aria-label={(image?t('预览图片','Preview image'):t('在文件管理器中显示','Reveal in folder'))+' · '+label} onClick={()=>viewReference(item,label)}>
     {image?thumb?<img src={thumb} alt=""/>:<ImageIcon/>:folder?<Folder/>:<FileText/>}
     <span className="clip">{label}</span>
    </button>
    {asImage&&<Icon i={ImageIcon} label={t('作为图片发送','Send as image')+' · '+name} click={()=>attachImage(box.current,[path])}/>}
    <Icon i={X} label={t('移除引用','Remove reference')+' · '+name} click={()=>setReferences(a.sid,refs.filter(x=>x.path!==path))}/>
   </span>
  })}
 </div>}
 <textarea ref={box} aria-label={t('输入任务','Message')} title={t('输入 # 引用文件，/ 查看命令','Type # for files or / for commands')} rows={1} value={d} placeholder={researchBusy&&delivery!=='default'?t('输入研究结束后处理的消息','Message to send after research'):researchBusy?t('补充要求，或输入暂停研究、停止研究','Add instructions, pause or stop research'):a.researchMode===a.sid?t('说明研究方向、目标期刊或参考论文','Describe a topic, target journal or references'):a.s.plan_mode?t('规划模式，输入 /plan off 退出','Planning mode · Type /plan off to exit'):t('描述任务，或拖入文件…','Describe a task or drop files here…')} onPaste={e=>pasteFiles(e,box.current)} onBlur={m.reset}
  onCompositionStart={m.reset} onCompositionEnd={e=>m.match(e.currentTarget)}
  onChange={e=>{recall.reset();draft(e.target.value);if(!e.nativeEvent.isComposing)m.match(e.currentTarget)}} onKeyDown={e=>{if(m.key(e)||!processing&&recall.key(e))return;if(e.key==='Enter'&&!e.shiftKey&&!e.nativeEvent.isComposing){e.preventDefault();sendNow()}}}/>
 <div className="toolbar">
 <div className="flex composerTools" ref={controls}>
 {drop.active&&<span role="status" className="dropCue"><FolderPlus/><span>{t('松开添加文件或文件夹','Drop to attach files or folders')}</span><span>{t('松开添加','Drop to attach')}</span></span>}
 <Icon i={Plus} label={t('添加','Add')} click={()=>set({popup:a.popup==='add'?'':'add'})}/>
 {a.popup==='add'&&<ToolbarPopup align="start" anchor={controls.current?.firstElementChild} className="pop composerActions" label={t('添加','Add')}>
  <button onClick={()=>attach('file',box.current)}><FilePlus2/>{t('添加文件','Attach files')}</button>
  <button onClick={()=>attach('folder',box.current)}><FolderPlus/>{t('添加文件夹','Attach folders')}</button>
  <button onClick={()=>attachImage(box.current)}><ImageIcon/>{t('添加图片','Attach images')}</button>
  <button onClick={()=>nav('computer')}><Monitor/>{t('电脑操作','Computer Use')}</button>
  <button onClick={()=>nav('changes')}><GitBranch/>{t('本会话的文件改动','File changes in this chat')}</button>
  <button disabled={!a.ready} onClick={()=>{set({popup:'skillPicker'});skillAction()}}><Plug/>{t('使用技能','Use skill')}</button>
  <button disabled={!a.ready} onClick={()=>{set({popup:'',researchMode:a.sid});box.current?.focus()}}><FlaskConical/>{t('自主研究','Research')}</button>
 </ToolbarPopup>}
 {a.popup==='skillPicker'&&<ToolbarPopup align="start" anchor={controls.current?.firstElementChild} className="pop composerActions skillPicker" label={t('使用技能','Use skill')}>
  <div className="scroll">{(a.skills||[]).map(x=><button className="break" key={x.name} title={x.description} onClick={()=>chooseSkill(x.name)}>{x.local?<Server/>:<FileText/>}{x.name}</button>)}</div>
  <hr/><button onClick={()=>{set({openSkills:true,toolsTab:'skills'});nav('tools')}}><Plus/>{t('安装和管理技能','Install and manage skills')}</button>
 </ToolbarPopup>}
 <button className={'icon goalToggle'+(goal?' active':'')} title={goalText} aria-label={t('目标模式','Goal mode')} onClick={()=>nav('goals')}>
  <GoalIcon/>{goal&&<span className="clip">{goalText}</span>}
 </button>
 <div className="grow"/>
 {tokens>=limit*.8&&<button className="icon contextAlert" title={contextLabel+' · '+usageLabel}
  aria-label={contextLabel+' · '+usageLabel} aria-expanded={a.popup==='meter'} onClick={showContext}>
  <svg viewBox="0 0 20 20" aria-hidden="true" fill="none" stroke="currentColor" strokeWidth="2.5">
   <circle cx="10" cy="10" r="7" opacity=".22"/>
   <circle cx="10" cy="10" r="7" transform="rotate(-90 10 10)" pathLength="100" strokeDasharray={Math.min(100,100*tokens/limit)+' 100'}/>
  </svg>
 </button>}
 </div>
 <div className="effortHost">
 {a.popup==='effort'&&<ToolbarPopup anchor={modelButton.current} className="pop effortCard" label={t('对话模型','Chat model')}>
  <Effort a={a} chat/>
  <button className="contextEntry" aria-label={contextLabel} onClick={showContext}>
   <span className="grow">{contextLabel}</span><span>{usageLabel}</span><ChevronRight aria-hidden="true"/>
  </button>
 </ToolbarPopup>}
 <button ref={modelButton} title={modelLabel} aria-expanded={a.popup==='effort'||a.popup==='meter'} aria-haspopup="dialog"
  className={'modelButton '+(a.popup==='effort'||a.popup==='meter'?'active':'')}
  onClick={()=>{if(!['effort','meter'].includes(a.popup)){info('context');set({popup:'effort'})}else set({popup:''})}}>
  <span className="clip">{modelName}</span>{effortLabel&&<small>{effortLabel}</small>}<ChevronDown aria-hidden="true"/>
 </button>
 </div>
 <div className="sendActions">
 {a.busy&&d.trim()&&!refs.length&&!/^\s*[/@$]/.test(d)&&<Icon i={Zap} label={t('立即纠偏','Steer now')} click={()=>sendNow('steer')}/>}
 {a.busy&&!showStop&&<Icon i={Square} label={t('停止当前任务','Stop current task')} click={()=>send('cancel_current_turn')}/>}
 {showStop
  ?<Icon key="stop" i={Square} cls="send stop" label={t('停止','Stop')} click={()=>send('cancel_current_turn')}/>
  :<Icon key="send" i={ArrowUp} cls="send" label={t('发送','Send')} click={()=>sendNow()} disabled={!a.ready||!!processing||(!d.trim()&&!refs.length)}/> }
 </div>
 </div></div>
 </div>
}
function Plan({a}){
 if(!a.steps?.length)return <div className="plan col">
  <b>{t('分析计划','Plan')}</b>
  <p className="emptyPlan">{t('在对话中描述分析需求，生成的步骤和执行状态会显示在这里。','Describe your analysis in chat to see the steps and progress here.')}</p>
  <button className="outline" onClick={()=>dock.open('chat')}><MessageSquare/>{t('打开对话','Open chat')}</button>
  <button className="outline" onClick={()=>dock.open('workflow')}><Workflow/>{t('设计工作流','Design workflow')}</button>
 </div>
 return <div className="plan col"><div className="flex"><b className="grow">{t('分析计划','Plan')}</b><Icon i={X} label={t('关闭','Close')} click={()=>dock.model.doAction(Actions.deleteTab('plan'))}/></div><div className="scroll grow">{(a.steps||[]).map(x=><div className="card break" key={x.ordinal}><small>{x.ordinal} · {statusText(x.status,t)}</small><pre>{x.label}</pre></div>)}</div>
 <div className="flex wrap"><button disabled={a.busy||!a.steps?.length} onClick={()=>send('desktop_workflows',{action:'from_plan',workspace:a.cwd,session:a.sid})}><Workflow/>{t('转为工作流','Convert to workflow')}</button><button onClick={()=>ask('/check')}>{t('检查','Check')}</button><button onClick={()=>ask('/results')}>{t('结果','Results')}</button><button className="primary" disabled={!a.steps?.length||a.busy} onClick={()=>a.s.automatic?ask('/run'):compose('/run')}>{a.s.automatic?t('运行计划','Run plan'):t('准备执行','Review run')}</button></div></div>
}
function traceKind(k){return k==='user'?t('用户','User'):k==='assistant'?t('回答','Answer'):k==='thinking'?t('思考','Thinking'):k==='tool'?t('工具','Tool'):k==='compaction'?t('压缩','Compaction'):t('请求','Request')}
const traceKey=r=>`${r.turn}:${r.id}`
function tracePreview(r){
 if(r.kind==='tool')return r.title||t('工具调用','Tool call')
 if(r.kind==='compaction')return `${num(r.before)} → ${num(r.after)} ${t('字符','chars')} · ${r.method==='model'?t('模型摘要','Model summary'):t('本地精简','Local only')}`
 if(r.kind==='request'){const total=r.hit!=null&&r.miss!=null?r.hit+r.miss:null;return `${num(r.input??total)} ${t('输入 Tokens','input tokens')} · ${t('命中','hit')} ${total?Math.round(100*r.hit/total)+'%':'—'}`}
 return String(r.text||'').replace(/\s+/g,' ').trim()
}
function traceSub(r){
 if(r.kind==='tool'||r.kind==='thinking')return [r.status||'',r.kind==='thinking'?r.model||'':''].filter(Boolean).join(' · ')
 if(r.kind==='request')return [r.model,r.status].filter(Boolean).join(' · ')
 if(r.kind==='compaction')return r.automatic?t('自动','Auto'):t('手动','Manual')
 return ''
}
function Trajectory({a}){
 const data=a.info.trajectory&&a.info.trajectory.session===a.sid&&a.info.trajectory.workspace===a.cwd?a.info.trajectory:null
 const [query,Q]=state(''),[chosen,S]=state('')
 effect(()=>{if(!data)info('trajectory')},[a.sid,a.cwd])
 const rows=data?.records||[]
 const search=query.trim().toLowerCase()
 const visible=rows.filter(r=>!search||JSON.stringify(r).toLowerCase().includes(search))
 const grouped=new Map<number,any[]>()
 for(const r of visible){
  const turn=typeof r.turn==='number'?r.turn:0
  if(!grouped.has(turn))grouped.set(turn,[])
  grouped.get(turn).push(r)
 }
 const groups=Array.from(grouped,([turn,rows])=>({turn,rows})).sort((a,b)=>a.turn-b.turn)
 const chosenRow=rows.find(r=>traceKey(r)===chosen)
 const usage=data?.usage||a.s.cache_usage||{hit:0,miss:0,requests:0}
 const tokens=(usage.hit||0)+(usage.miss||0)
 const toolCount=new Set(rows.filter(r=>r.kind==='tool').map(traceKey)).size
 const turnCount=data?.turns??new Set(rows.filter(r=>r.turn>0).map(r=>r.turn)).size
 const fields:any[]=chosenRow?[
  [t('轮次','Turn'),String(chosenRow.turn)],
  ...(chosenRow.at?[[t('时间','Time'),traceTime(chosenRow.at)]]:[]),
  ...(chosenRow.model?[[t('模型','Model'),chosenRow.model]]:[]),
  ...(chosenRow.status?[[t('状态','Status'),chosenRow.status]]:[]),
  ...(chosenRow.elapsed_ms!=null?[[t('耗时','Elapsed'),(chosenRow.elapsed_ms/1000).toFixed(1)+t(' 秒',' s')]]:[]),
  ...(chosenRow.kind==='request'?[[t('供应商','Provider'),chosenRow.provider||'—'],[t('用途','Purpose'),chosenRow.purpose||'—'],[t('输入','Input'),num(chosenRow.input)],[t('输出','Output'),num(chosenRow.output_tokens)],[t('命中','Hit'),num(chosenRow.hit)],[t('未命中','Miss'),num(chosenRow.miss)],[t('命中率','Hit rate'),chosenRow.hit!=null&&chosenRow.miss!=null&&chosenRow.hit+chosenRow.miss?Math.round(100*chosenRow.hit/(chosenRow.hit+chosenRow.miss))+'%':'—']]:[]),
  ...(chosenRow.kind==='compaction'?[[t('压缩前','Before'),num(chosenRow.before)],[t('压缩后','After'),num(chosenRow.after)],[t('方式','Method'),chosenRow.method==='model'?t('模型摘要','Model summary'):t('本地精简','Local only')],[t('触发','Trigger'),chosenRow.automatic?t('自动','Automatic'):t('手动','Manual')],[t('摘要','Summary'),chosenRow.summary?t('有','Yes'):t('无','No')]]:[])
 ]:[]
 if(data&&!rows.length&&!turnCount&&!usage.requests&&!data.chars)return <div className="trajectory">
  <div className="paneEmpty">
   <History/><h3>{t('还没有轨迹记录','No activity yet')}</h3>
   <p>{t('在对话中发送任务后，可以在这里查看模型请求、工具调用和上下文压缩记录。','After you send a task, review model requests, tool calls and context compaction here.')}</p>
   <div className="flex wrap"><button className="outline" onClick={()=>dock.open('chat')}><MessageSquare/>{t('打开对话','Open chat')}</button>
    <button onClick={()=>info('trajectory')}><RefreshCw/>{t('刷新','Refresh')}</button></div>
  </div>
 </div>
 return <div className="trajectory">
  <header className="trajTop"><div className="grow"><b>{t('轨迹','Trajectory')}</b><small className="block">{data?t('近期请求、思考、工具与压缩记录','Recent model requests, thinking, tools and compaction'):t('正在读取轨迹…','Loading trajectory…')}</small></div>
   <button onClick={()=>info('trajectory')}><RefreshCw/>{t('刷新','Refresh')}</button></header>
  <div className="trajStats">
   <div><small>{t('轮次','Turns')}</small><b>{turnCount}</b></div>
   <div><small>{t('模型请求','Model requests')}</small><b>{num(usage.requests||0)}</b></div>
   <div><small>{t('工具调用','Tool calls')}</small><b>{toolCount}</b></div>
   <div><small>{t('缓存命中','Cache hit')}</small><b>{tokens?Math.round(100*(usage.hit||0)/tokens)+'%':'—'}</b></div>
   <div><small>{t('历史字符','History chars')}</small><b>{num(data?.chars??0)}</b></div>
  </div>
  <div className="trajFilters flex"><input className="grow" placeholder={t('搜索轨迹…','Search the trajectory…')} value={query} onChange={e=>Q(e.target.value)}/></div>
  <TraceTimeline rows={rows} choose={S}/>
  <div className="trajBody">
   <div className="trajList scroll">
    {!rows.length&&<div className="empty">{data?t('还没有记录','No records yet'):t('正在读取…','Loading…')}</div>}
    {!!rows.length&&!visible.length&&<div className="empty">{t('没有匹配的记录','No matching records')}</div>}
    {groups.map(g=><section key={g.turn} className="trajTurn">
     <div className="trajTurnHead"><span>{g.turn>0?t('第 ','Turn ')+g.turn+t(' 轮',''):t('未关联轮次','Unassigned turn')}</span><small>{g.rows.length}{t(' 条记录',' records')}</small></div>
     {g.rows.map(r=><button key={traceKey(r)} className={'trajRow '+r.kind+(chosen===traceKey(r)?' on':'')} onClick={()=>S(traceKey(r))}>
      <span className="trajKind">{traceKind(r.kind)}</span>
      <span className="trajPreview clip">{tracePreview(r)||t('（空）','(empty)')}</span>
      <small className="trajSub clip">{traceSub(r)}</small>
     </button>)}
    </section>)}
   </div>
   {chosenRow&&<aside className="trajInspector scroll">
    <div className="flex"><b className="grow">{traceKind(chosenRow.kind)}</b><Icon i={X} label={t('关闭','Close')} click={()=>S('')}/></div>
    {chosenRow.kind==='tool'&&<div className="break"><b>{chosenRow.title}</b></div>}
    <div className="trajFields">{fields.map(([k,v],i)=><div key={i}><small>{k}</small><span className="break">{v}</span></div>)}</div>
    {(chosenRow.text||chosenRow.output||chosenRow.error)&&<pre className="trajDetail">{chosenRow.kind==='tool'?[chosenRow.error,chosenRow.output].filter(Boolean).join('\n'):chosenRow.text}</pre>}
   </aside>}
  </div>
 </div>
}
function traceTime(ms){
 try{return new Date(ms+28800000).toISOString().replace('T',' ').slice(0,19)}catch{return ''}
}
function TraceTimeline({rows,choose}){
 if(!rows.length)return null
 const laneOf=r=>r.kind==='tool'?'tool':r.kind==='user'?'input':'model'
 const n=rows.length,step=100/n
 const lanes=[['input',t('输入','Input')],['model',t('模型','Model')],['tool',t('工具','Tool')]]
 return <div className="trajOverview" aria-label={t('按记录顺序的时间条','Record sequence overview')}>
  {lanes.map(([k,name])=><div className="trajLane" key={k}><small>{name}</small>
   <div className="trajTrack">{rows.map((r,i)=>laneOf(r)!==k?null:
    <i key={traceKey(r)} className={(r.kind==='tool'&&r.status&&r.status!=='completed')?'bad':k}
     style={{left:(i*step+step*.12)+'%',width:(step*.76)+'%'}}
     title={(r.at?traceTime(r.at)+' · ':'')+traceKind(r.kind)+' · '+tracePreview(r).slice(0,120)}
     onClick={()=>choose(traceKey(r))}/>)}</div></div>)}
 </div>
}
function Environment({a}){
 const d=a.info.diagnostics
 const refresh=()=>{set({info:{...store.info,diagnostics:null}});info('diagnostics')}
 effect(refresh,[a.cwd])
 const mode=d?.execution?.mode
 const group=(items,optional)=>{
  const rows=items.filter(x=>x.optional===optional)
  return rows.filter(x=>x.status==='ok').length+'/'+rows.length
 }
 return <section className="environment">
  <div className="flex wrap"><h3 className="grow">{t('分析环境','Analysis environment')}</h3>
   <button onClick={refresh}><RefreshCw/>{t('重新检查','Refresh')}</button></div>
  {!d?<small role="status">{t('正在检查依赖和工具…','Checking dependencies and tools…')}</small>:d.error?<p>{d.error}</p>:<>
   {d.environments.map(env=>{
    const choice=env.active?'bundled':'conda'
    const selected=mode===choice&&(env.active||d.execution.python===env.python)
    const found=env.tools.filter(x=>x.path)
    const missing=env.packages.filter(x=>x.status!=='ok')
    return <div className="card environmentCard" key={choice+env.python}>
     <div className="flex wrap"><b>{env.active?t('应用内置','Bundled'):'Conda'}</b>
      <small className="grow">{env.version&&'Python '+env.version}{env.oggi&&' · oggi '+env.oggi}</small>
      {selected?<small className="toolState">{t('使用中','In use')}</small>:<button className="outline" disabled={a.busy||!!env.error&&env.error!=='Timeout'} onClick={()=>send('desktop_environment',{choice,python:env.python})}>{t('切换到此环境','Use this environment')}</button>}
     </div>
     {env.error?<p>{env.error==='Timeout'?t('检查超时','Timed out'):t('解释器检查失败','Interpreter check failed')}</p>:<>
      <div className="flex wrap envCounts"><span>{t('必需包','Required')} {group(env.packages,false)}</span><span>{t('可选包','Optional')} {group(env.packages,true)}</span><span>{t('可用工具','Tools')} {found.length}/{env.tools.length}</span></div>
      {!!missing.length&&<small className="block break">{t('未能导入','Unavailable')} · {missing.map(x=>x.name).join(', ')}</small>}
     </>}
     <details><summary>{t('解释器与工具路径','Interpreter and tools')}</summary><code className="break">{env.python}</code>
      {env.tools.map(x=><div key={x.name} className="envPath"><span>{x.name}</span><code className="break">{x.path||t('未找到','Missing')}</code></div>)}</details>
    </div>
   })}
   {!d.environments.some(x=>!x.active)&&<small>{t('未检测到名为 oggi 的 Conda 环境。','No Conda environment named oggi was found.')}</small>}
   <div className="card flex"><span className="grow break">{d.workspace}</span><small className="toolState">{d.writable?t('可写','Writable'):t('不可写','Not writable')}</small></div>
  </>}
 </section>
}
function Effort({a,chat=false}){
 const [choose,Choose]=state(false),[filter,Filter]=state('')
 const data=a.info.effort_levels
 const speed=data&&data.session===a.sid&&data.model===a.s.model_id&&data.mode===a.s.model_mode?data:null
 const fast=!!speed?.fast_supported
 const levels=speed?.levels||[],base=a.s.default_effort||a.s.thinking_effort,current=chat?a.s.thinking_effort:base
 const [temp,T]=state<number|null>(null),[drag,D]=state(false)
 const last=Math.max(1,levels.length-1),selected=Math.max(0,levels.indexOf(current))
 const fraction=temp??selected/last,index=Math.round(fraction*last)
 const disabled=a.busy||levels.length<2
 effect(()=>{T(null);D(false)},[a.s.model_label,current])
 effect(()=>{if(a.s.model_id&&!speed)info('effort_levels')},[a.sid,a.s.active_model_profile_id])
 const [loading,L]=state(false)
 effect(()=>{L(false)},[data])
 function reload(){L(true);info('effort_levels','refresh')}
 function commit(i){
  if(disabled)return
  D(false)
  const next=Math.min(last,Math.max(0,i))
  T(next/last)
  if(chat)send('desktop_effort',{session:a.sid,model:a.s.model_id,value:levels[next]===base?null:levels[next]})
  else send('desktop_settings',{command:'/effort '+levels[next]})
  setTimeout(()=>T(null),450)
 }
 const at=e=>{const r=e.currentTarget.getBoundingClientRect();return Math.max(0,Math.min(1,(e.clientX-r.left-14)/(r.width-28)))}
 const track=<div role="slider" aria-valuemin={0} aria-valuemax={last} aria-valuenow={index} aria-valuetext={level(levels[index])} aria-label={chat?t('当前对话思考强度','Chat reasoning effort'):t('默认思考强度','Default reasoning effort')} tabIndex={disabled?-1:0}
 className={'track '+(drag?'dragging':'')} style={{'--ratio':fraction} as any}
 onPointerDown={e=>{if(disabled)return;e.currentTarget.setPointerCapture(e.pointerId);D(true);T(at(e))}}
 onPointerMove={e=>{if(e.currentTarget.hasPointerCapture(e.pointerId))T(at(e))}}
 onPointerUp={e=>{if(e.currentTarget.hasPointerCapture(e.pointerId)){e.currentTarget.releasePointerCapture(e.pointerId);commit(Math.round(at(e)*last))}}}
 onPointerCancel={()=>{D(false);T(null)}} onKeyDown={e=>{if(['ArrowRight','ArrowLeft','Home','End'].includes(e.key)){e.preventDefault();commit(e.key==='Home'?0:e.key==='End'?last:index+(e.key==='ArrowRight'?1:-1))}}}>
 <div className="rail"><div className="fill"/><div className="ticks">{levels.map(k=><i key={k} title={level(k)}/>)}</div><div className="knob"/></div></div>
 const unavailable=<div className="flex effortUnavailable"><small className="grow">
  {loading||!data?t('正在获取思考档位…','Loading reasoning levels…'):speed?t('当前模型仅支持默认档位','Only the default level is available'):t('暂时未能获取思考档位','Could not load reasoning levels')}</small>
  <button disabled={loading} onClick={reload}><RefreshCw/>{t('重试','Retry')}</button></div>
 if(chat&&(choose||!a.s.model_id)){
  const needle=filter.trim().toLowerCase()
  const entries=(a.profiles?.items||[]).map(x=>{
   const ids=[...new Set([x.active?a.s.model_id:null,x.model,x.default_model,x.saved_model,...(x.models||[]),...(a.available?.[x.id]||[])])]
   return {...x,ids:ids.filter(m=>m&&!x.removed_models?.includes(m)&&[x.label,m].join(' ').toLowerCase().includes(needle))}
  }).filter(x=>!needle||x.ids.length)
  return <div className="col modelPicker">
   <div className="flex">{a.s.model_id&&<Icon i={ChevronLeft} label={t("返回","Back")} click={()=>Choose(false)}/>}<b className="grow">{t("当前对话模型","Chat model")}</b><Icon i={Settings} label={t("管理连接","Connections")} click={()=>nav("models")}/></div>
   <small>{t("下一条消息及相关上下文将发送至所选模型。","Your next message and context go to the selected model.")}</small>
   <div className="presetSearch"><Search/><input placeholder={t("搜索供应商或模型","Find a provider or model")} value={filter} onChange={e=>Filter(e.target.value)}/></div>
   <div className="scroll">{!entries.length&&<small>{t("没有匹配的模型","No matching models")}</small>}{entries.map(x=><section key={x.id}>
    <div className="flex"><small className="grow">{x.label}</small>{<Icon i={RefreshCw} label={t("获取可用模型","Load models")} click={()=>send("desktop_profile_models",{id:x.id})}/>}</div>
    {x.ids.map(m=><button key={m} className="modelRow" title={m} aria-pressed={x.active&&m===a.s.model_id} disabled={a.busy} onClick={()=>{if(!x.active||m!==a.s.model_id)send("desktop_chat_profile",{id:x.id,session:a.sid,model:m});Choose(false);Filter('')}}>
      <span>{m||t("本机默认模型","Local default")}</span>{x.active&&m===a.s.model_id&&<Check/>}
    </button>)}
   </section>)}</div>
  </div>
 }
 if(chat&&levels.length<2)return <div className="col effortMissing">
  <div className="grow center"><b>{t('思考强度','Reasoning effort')}</b>
   <button onClick={()=>Choose(true)}>{a.s.model_id}<ChevronRight/></button></div>
  {unavailable}
 </div>
 if(!current||levels.length<2)return a.s.model_id?unavailable:null
 if(chat)return <><div className="flex">{fast?<Icon i={Zap} cls={speed.fast?"lit":""} label={t("快速模式，可能消耗额外额度","Fast mode may use extra quota")} click={()=>{send("desktop_fast",{model:speed.model,enabled:!speed.fast});info("effort_levels")}}/>:<span style={{width:27}}/>}<div className="grow center"><b>{level(levels[index])}</b><button onClick={()=>Choose(true)} title={a.s.model_label}>{a.s.model_label?.split(' · ').pop()}<ChevronRight/></button></div>
 <Icon i={RotateCcw} label={t('恢复默认','Reset')+' · '+level(base)} click={()=>{send('desktop_effort',{session:a.sid,model:a.s.model_id,value:null});T(null)}} disabled={disabled}/></div>{track}</>
 return <div className="row flex"><div className="grow">{t('默认思考强度','Default reasoning effort')}<small className="block">{t('对话可单独调整','Override in any chat')}</small></div>{track}<span className="value">{level(levels[index])}</span></div>
}
function Agents({a}){
 const [picks,S]=state(a.picks||[])
 const entries=a.profiles?.items||[]
 function toggle(x,m){
  const item={id:x.id,label:x.label,model:m}
  S(picks.some(v=>v.id===x.id&&v.model===m)?picks.filter(v=>v.id!==x.id||v.model!==m):[...picks,item])
 }
 return <>
 <p className="muted">{t('选择参与下一次对话的模型。它们将独立回答同一个问题，主模型不变。','Choose models for the next message. Each answers independently without changing the main model.')}</p>
 {entries.map(x=><section key={x.id} className="card"><div className="flex"><b className="grow">{x.label}</b>
 {<button onClick={()=>send('desktop_profile_models',{id:x.id})}><RefreshCw/>{t('获取模型','Load models')}</button>}</div>
 {[...new Set([x.default_model,x.model,...(x.models||[]),...(a.available?.[x.id]||[])])].filter(m=>m&&!x.removed_models?.includes(m)).map(m=>{
 const checked=picks.some(v=>v.id===x.id&&v.model===m)
 return <label className="row" key={m}><input type="checkbox" checked={checked} disabled={!checked&&picks.length>=3} onChange={()=>toggle(x,m)}/>{m||t('本机默认模型','Local default')}</label>})}</section>)}
 <div className="flex wrap"><button onClick={()=>nav('models')}>{t('管理连接','Connections')}</button><div className="grow"/><button onClick={()=>{S([]);set({picks:[]})}}>{t('清空','Clear')}</button><button className="primary" disabled={!picks.length} onClick={()=>set({picks,page:'chat',panel:''})}>{t('用于下一条消息','Use for next message')} · {picks.length}/3</button></div></>
}
function Usage({a}){
 const [period,P]=state('all'),[prov,V]=state(''),[model,M]=state(''),[section,S]=state('models'),[metric,K]=state('tokens'),[filter,F]=state(''),[dates,D]=state([]),[fail,B]=state(false)
 const params=JSON.stringify({period,provider:prov,model,from:dates[0],to:dates[1]})
 const load=()=>info('usage_stats',params)
 effect(()=>{load()},[params,a.reloadUsage])
 const d=a.info.usage_stats||{},tot=d.totals||{},list=(d[section]||[]).filter(x=>(!fail||section!=='recent'||!x.success)&&[x.model,x.name,x.provider,x.time].some(v=>v?.toLowerCase().includes(filter.toLowerCase())))
 const total=x=>x?.input==null&&x?.output==null?null:(x.input||0)+(x.output||0)
 const value=(x,key)=>key==='tokens'?total(x):x?.[key]
 const data=Object.fromEntries((d.heatmap||[]).map(x=>[x.name,x])),peak=Math.max(1,...Object.values(data).map(x=>value(x,metric)||0))
 const levels=[.08,.28,.48,.70,.95]
 const heatLevel=n=>n>0?Math.min(4,Math.ceil(4*Math.sqrt(n/peak))):0
 const select=(v,setter,all,options)=><select value={v} onChange={e=>setter(e.target.value)}><option value="">{all}</option>{options?.map(k=><option key={k}>{k}</option>)}</select>
 return <>
 <div className="flex filters"><select value={period} onChange={e=>{P(e.target.value);D([])}}>{[['all',t('全部时间','All time')],['session',t('当前会话','Session')],['today',t('今天','Today')],['7',t('近 7 天','7 days')],['30',t('近 30 天','30 days')],...(dates.length?[['dates',dates.join(' – ')]]:[])].map(([key,val])=><option key={key} value={key}>{val}</option>)}</select>{select(prov,v=>{V(v);M('')},t('全部服务商','Providers'),d.provider_names)}{select(model,M,t('全部模型','Models'),d.model_names)}</div>
 <div className="card usage"><div className="tiles">{[['tokens',t('总用量','Total tokens')],['input',t('输入','Input')],['output',t('输出','Output')],['requests',t('总请求数','Requests')]].map(([k,title])=><button key={k} className={metric===k?'picked':''} onClick={()=>K(k)}><small>{title}</small><strong title={num(value(tot,k))}>{tot.requests?short(value(tot,k)):'0'}</strong></button>)}</div>
 <div className="flex"><b className="grow">{t('用量热力图','Usage heatmap')}</b><small>{t('近 53 周 · 按住 Shift 选择范围','53 weeks · Shift-click to select range')}</small></div>
 <div className="months">{(d.calendar||[]).map((day,i)=>i%7===0&&+day.slice(-2)<=7&&i<357?<small style={{left:i/7/53*100+'%'}} key={i}>{+day.slice(5,7)}{t('月','')}</small>:null)}</div>
 <div className="heat">{(d.calendar||[]).map(day=><button key={day} title={day+'  '+(data[day]?num(value(data[day],metric)):'0')} onClick={e=>{D(e.shiftKey&&dates.length?[dates[0],day].sort():[day,day]);P('dates')}} className={day>=dates[0]&&day<=dates[1]?'selected':''} style={{opacity:levels[heatLevel(value(data[day],metric))]}}/>)}</div>
 <div className="flex"><small className="grow">UTC+8 · {tot.reported||0} / {tot.requests||0} {t('次请求报告用量','reported usage')}</small><small className="heatLegend">{t('少','Less')}{levels.map((opacity,i)=><i key={i} style={{opacity}} title={i?t('峰值占比 ','Relative to peak ')+((i-1)**2*6.25)+'–'+(i*i*6.25)+'%':'0'}/>)}{t('多','More')}</small></div></div>
 <div className="card"><div className="flex wrap"><Tabs value={section} change={S} pairs={[['recent',t('请求日志','Log')],['providers',t('服务商','Providers')],['models',t('模型','Models')]]}/><input className="grow" placeholder={t('筛选','Filter')} value={filter} onChange={e=>F(e.target.value)}/></div>
 {section==='recent'&&<label><input type="checkbox" checked={fail} onChange={()=>B(!fail)}/>{t('仅失败 · 最近 100 条','Failures only · last 100')}</label>}
 {list.length?<div className="scroll"><table><thead><tr>{[t('名称','Name'),t('请求','Calls'),'Tokens',t('输入','Input'),t('输出','Output'),t('缓存','Cached'),t('成功率','Success'),t('耗时','Time')].map(x=><th key={x}>{x}</th>)}</tr></thead><tbody>{list.map((x,i)=><tr key={i}><td>{x.name||x.model}<small className="block">{x.time}</small></td><td>{x.requests||1}</td><td>{short(total(x))}</td><td>{short(x.input)}</td><td>{short(x.output)}</td><td>{short(x.cached)}</td><td>{Math.round(100*x.success/(x.requests||1))}%</td><td>{num(x.latency_ms)} ms</td></tr>)}</tbody></table></div>:<div className="empty">{d.error||t('暂无请求记录','No requests recorded')}</div>}</div></>
}
function loadBoard(entry){
 const old=store.boards[store.sid]
 const rows=entry.nodes||[]
 if(rows.length)checkNodes(rows)
 set({page:'auto',autoTab:'design',panel:'',boardKey:crypto.randomUUID(),researchChat:null,saveOpen:false,report:null,boards:{...store.boards,
   [store.sid]:{rows,id:entry.id||'',name:entry.name||'',custom:true,undo:old?.rows?.length?[old.rows]:[]}}})
}
function WorkflowList({a,flows,inspect}){
 const [trash,R]=state('')
 const language=t('zh','en')
 const tools=a.catalog.groups.flatMap(g=>g.tools)
 const copy=(kind,name,seq)=>{
  const nodes=seq.split(' → ').map((id,i,ids)=>{
   const tool=tools.find(x=>x.name===id)
   let parents=i?[ids[i-1]]:[]
   if(kind==='combined'&&id==='busco')parents=[]
   if(kind==='combined'&&id==='cluster')parents=['identify','subcoli','species-tree']
   if(kind==='family'&&id==='cluster')parents=['identify','subcoli']
   return {id,parents,tool:id,args:'',title:tool[language],detail:tool['purpose_'+language]}
  })
  loadBoard({name:name+t(' 副本',' copy'),nodes})
 }
 const importFile=()=>browse(a.cwd,async path=>{
  const saved=JSON.parse(await call('read',path))
  if(saved.version!=null&&saved.version!==1)throw Error(t('不支持此工作流版本','Unsupported workflow version'))
  loadBoard({nodes:checkNodes(saved.nodes),name:typeof saved.name==='string'?saved.name:''})
 })
 return <div className="workflowList">
  <div className="flex"><h3 className="grow">{t('我的工作流','My workflows')}</h3>
   <button onClick={importFile}><Upload/>{t('导入 JSON','Import JSON')}</button>
   <button className="primary" disabled={!a.ready||a.designBusy} onClick={()=>loadBoard({})}><Plus/>{t('新建工作流','New workflow')}</button>
  </div>
  {!a.workflows?.length?<button className="newFlow" onClick={()=>loadBoard({})}><Workflow/><span>{t('从空白画布开始，或复制下方模板','Start from a blank canvas or copy a template below')}</span></button>:
   a.workflows.map(x=><div className="card flowItem" key={x.id}>
    <button className="grow" onClick={()=>loadBoard(x)}><Workflow/><div className="grow"><b>{x.name}</b><small className="block clip">{x.nodes.map(n=>n.title).join(' → ')}</small></div></button>
    {trash===x.id?<><button onClick={()=>R('')}>{t('取消','Cancel')}</button><button onClick={()=>{send('desktop_workflows',{action:'delete',id:x.id});R('')}}>{t('确认删除','Delete?')}</button></>:<>
    <Icon i={Copy} label={t('复制工作流','Duplicate')} click={()=>loadBoard({name:x.name+t(' 副本',' copy'),nodes:x.nodes})}/>
    <Icon i={Download} label={t('导出 JSON','Export JSON')} click={async()=>err(t('已保存至 ','Saved in ')+await call('export',{version:1,name:x.name,nodes:x.nodes}))}/>
    <Icon i={Trash2} label={t('删除工作流','Delete workflow')} click={()=>R(x.id)}/></>}
   </div>)}
  <h3>{t('内置模板','Built-in templates')}</h3>
  {flows.map(([kind,title,seq])=><div key={kind} className="card flowItem">
   <button className="grow" onClick={()=>inspect({name:'workflow:'+kind,title})}><Workflow/><div className="grow"><b>{title}</b><small className="block">{seq}</small></div><ChevronRight/></button>
   <button onClick={()=>copy(kind,title,seq)}><Copy/>{t('复制编辑','Customize')}</button>
  </div>)}
 </div>
}
const workflowFlows=()=>[['family',t('基因家族鉴定','Gene family identification'),'identify → subcoli → cluster'],['phylogeny',t('系统发育','Phylogeny'),'busco → species-tree'],['combined',t('联合分析','Combined workflow'),'identify → subcoli → busco → species-tree → cluster']]
const quoteArg=v=>api.platform==='win32'?'"'+String(v).replaceAll('"','\\"')+'"':"'"+String(v).replaceAll("'","'\\''")+"'"
const wsPath=(cwd,p)=>{const c=String(cwd).replaceAll('\\','/').replace(/\/$/,''),v=String(p||'').replaceAll('\\','/');return v.startsWith(c+'/')?v.slice(c.length+1):v}
function ToolDetail({a,item,back,addToWorkflow,checkEnvironment}){
 const type=item.name.split(':')[1],lang=t('zh','en')
 const [args,A]=state(''),[fields,F]=state(item.preset||{}),[request,Request]=state('')
 effect(()=>{info('tools',item.name)},[item.name])
 const report=request&&a.report?.request===request?a.report:null
 const update=(key,value)=>{F(old=>({...old,[key]:value}));Request('')}
 const inputs=[['manifest',t('组装清单','Manifest')],['gff-dir',t('注释目录','GFF directory')],['genome-dir',t('基因组目录','Genome folder')],...(type!=='phylogeny'?[['hmm','HMM'],['ref',t('参考蛋白（可选）','Reference proteins (optional)')]]:[]),...(type!=='family'?[['lineage',t('BUSCO 谱系','BUSCO lineage')]]:[]),['threads',t('线程数','Threads')],['output',t('输出目录','Output folder')]]
 const words=type?inputs.filter(([k])=>fields[k]).map(([k])=>'--'+k+' '+quoteArg(fields[k])).join(' '):item.fields?formArgs(item.fields,fields,quoteArg):args
 const prepare=append=>{
  const id=crypto.randomUUID()
  Request(id)
  send('desktop_tool_prepare',{tool:item.name,args:words,append,request:id,...(item.origin?{tbtools:item.origin}:{})})
 }
 const ok=a.info.tool_status?.available?.[item.name]
 const help=a.info.tools?.name===item.name?a.info.tools.text:''
 const label=item[lang]||item.title
 const checked=!!report&&!report.issues?.length
 return <div className="col toolDetail"><div className="flex wrap"><button className="selfStart" onClick={()=>{back();set({report:null})}}><ChevronLeft/>{t('返回工具列表','Back to tools')}</button><h3 className="grow" style={{margin:0}}>{label}</h3>{ok!=null&&<small className={'toolState'+(ok===false?' bad':'')}>{ok?t('可用','Ready'):t('当前环境不可用','Unavailable')}</small>}</div>
 {ok===false&&<div className="card flex wrap"><small className="grow">{t('当前运行环境缺少所需程序。','A required executable is missing.')}</small><button onClick={checkEnvironment}>{t('检查运行环境','Check runtime')}</button></div>}
 {item.fields?<NativeForm item={item} values={fields} update={update} pick={key=>browse(a.cwd,path=>update(key,wsPath(a.cwd,path)))} help={help} t={t}/>:
 type?<><p>{t('使用已有组装清单，或选择注释与基因组目录。','Use an existing manifest or both GFF and genome folders.')}</p>{inputs.map(([k,title])=><label className="flex" key={k}><span className="fieldname">{title}</span><input className="grow" value={fields[k]||''} placeholder={'--'+k} onChange={e=>{update(k,e.target.value)}}/>{k!=='threads'&&<Icon i={FolderOpen} label={t('浏览','Browse')} click={()=>browse(a.cwd,v=>{update(k,v)},k.endsWith('dir')||k==='output'?'folder':'file')}/>}</label>)}</>:
 <><p>{item['purpose_'+lang]}</p><pre className="toolHelp">{help||t('正在读取参数说明…','Loading tool help…')}</pre><textarea rows={3} value={args} placeholder={t('命令参数','Arguments')} onChange={e=>{A(e.target.value);Request('')}}/></>}
 <div className="flex wrap">
  <button className="active" disabled={ok===false||a.busy} onClick={()=>prepare(false)}>{t('检查并预览','Check & preview')}</button>
  <button className="primary" disabled={!checked||ok===false||a.busy} onClick={()=>prepare(true)}>{t('加入计划','Add to plan')}</button>
  <button onClick={()=>compose(t('请根据工作区文件准备 ','Use workspace inputs to prepare ')+label+(item.fields?' · '+item.name+(item.origin?' #'+item.origin.row:'')+' '+words:''))}>{t('交给 AI','Ask AI')}</button>
  {item.fields&&<button disabled={!checked||ok===false} onClick={()=>addToWorkflow(item,words,label)}><Workflow/>{t('加入工作流画布','Add to canvas')}</button>}
 </div>
 {report&&<pre className="toolHelp">{report.command}{'\n'}{report.issues?.join('\n')}</pre>}</div>
}

function McpManager({a}){
 const [q,Q]=state(''),[remove,R]=state('')
 effect(()=>{set({skillStatus:''});skillAction('mcp_list')},[])
 const mcp=a.mcpConfig||{servers:[],editable:true}
 const rows=mcp.servers.filter(x=>(x.name+x.detail).toLowerCase().includes(q.toLowerCase()))
 const action=(act,name)=>{skillAction(act,name)}
 return <div className="col">
  <MCPImport a={a}/>
  <div className="flex wrap"><small className="grow">{t('管理已配置的 MCP 服务。启停或移除后新请求立即生效。','Manage configured MCP servers. Enable, disable or remove takes effect on subsequent calls.')}</small><Icon i={RefreshCw} label={t('刷新','Refresh')} click={()=>skillAction('mcp_list')}/></div>
  <div className="flex"><input className="grow" value={q} onChange={e=>Q(e.target.value)} placeholder={t('搜索 MCP 服务','Search MCP servers')}/></div>
  {!mcp.editable&&<small>{t('当前配置为 TOML 或符号链接文件，此处只读；请在原配置文件中修改。','This TOML or symlinked configuration is read-only here. Edit it in its source file.')}</small>}
  <div className="card">{rows.map(x=><div className="row flex wrap" key={x.name}>
   <div className="grow"><b>{x.name}</b><small className="kind"> {x.kind} · {x.enabled?t('已启用','Enabled'):t('已停用','Disabled')}</small><small className="block break">{x.detail}</small></div>
   {x.enabled&&<button onClick={()=>compose('/mcp tools '+x.name)}>{t('用于对话','Use in chat')}</button>}
   {mcp.editable&&(remove===x.name?<><button onClick={()=>R('')}>{t('取消','Cancel')}</button><button disabled={a.skillBusy||a.busy} onClick={()=>{action('mcp_remove',x.name);R('')}}>{t('确认移除','Confirm')}</button></>:<><button disabled={a.skillBusy||a.busy} onClick={()=>action(x.enabled?'mcp_disable':'mcp_enable',x.name)}>{x.enabled?t('停用','Disable'):t('启用','Enable')}</button><button disabled={a.skillBusy||a.busy} onClick={()=>R(x.name)}>{t('移除','Remove')}</button></>)}
  </div>)}{!rows.length&&<div className="empty">{t('暂无匹配的 MCP 服务','No matching MCP servers')}</div>}</div>
 </div>
}

function Extensions({a}){
 const tab=['skills','computer','mcp','environment'].includes(a.toolsTab)?a.toolsTab:'skills'
 return <div className="col toolsHub">
  <Tabs pairs={[['skills',t('技能','Skills')],['computer',t('电脑操作','Computer Use')],['mcp','MCP'],['environment',t('运行环境','Runtime')]]}
   value={tab} change={k=>set({toolsTab:k,openSkills:k==='skills'})}/>
  {tab==='computer'?<ComputerSettings a={a} t={t} pref={pref}/>:tab==='environment'?<Environment a={a}/>:tab==='skills'?<SkillLibrary a={a}/>:<McpManager a={a}/>}
 </div>
}
function ToolLibrary({a}){
 const host=ref<HTMLDivElement>(null)
 const empty={query:'',category:'',page:1}
 const [filter,Filter]=state(empty),[item,I]=state(null)
 effect(()=>{info('tool_status')},[])
 const scrollTop=()=>host.current?.scrollTo(0,0)
 const addToWorkflow=(item,args,title)=>{
  const key=store.sid,existing=store.boards[key],base=existing?.rows||store.design?.nodes||[]
  const node={id:'rust-'+crypto.randomUUID(),parents:base.slice(-1).map(x=>x.id),tool:item.name,args,title,detail:title,...(item.origin?{tbtools:item.origin}:{})}
  const rows=[...base,node]
  try{checkNodes(rows)}catch(e){return err(e)}
  set({boards:{...store.boards,[key]:{...existing,rows,undo:[...(existing?.undo||[]),base].slice(-24)}},report:null,panel:'',boardKey:crypto.randomUUID()})
  dock.open('workflow')
 }
 const openItem=i=>{
  if(i?.name==='genome-library')return nav('genomes')
  if(i?.kind==='preview')return browse(a.cwd,async x=>set({text:await call('read',x)}))
  scrollTop();I(i);set({report:null})
 }
 return <div ref={host} className="scroll grow catalogPane"><div className="col toolsHub">
  {item?<ToolDetail a={a} item={item} checkEnvironment={()=>{set({toolsTab:'environment'});nav('tools')}} back={()=>openItem(null)} addToWorkflow={addToWorkflow}/>:
   <ToolCatalog catalog={a.catalog} available={a.info.tool_status?.available} filter={filter}
     change={delta=>{Filter(prev=>({...prev,...delta}));scrollTop()}} open={openItem} t={t}/>}
 </div></div>
}
function Genomes({a}){
 const [family,F]=state(a.lastFamily||''),[chosen,C]=state([]),[q,Q]=state(''),[tab,T]=state(a.genTab||'online')
 const rows=(a.gen.items||[]).filter(x=>[x.accession,x.species,x.family].join(' ').toLowerCase().includes(q.toLowerCase()))
 function run(action,name=family){
  if(action!=='cancel'){Q('');C([]);set({lastFamily:name,genTab:action==='local'?'local':'online'})}
  send('desktop_genomes',{action,family:name,ids:chosen})
  set({progress:t('处理中…','Working…')})
 }
 const view=key=>{T(key);C([]);Q('');set({genTab:key,gen:{}});if(key==='local')run('local');else F('')}
 const search=name=>{if(a.progress||!name.trim())return;F(name);run('search',name)}
 const common=[['禾本科','Poaceae'],['十字花科','Brassicaceae'],['豆科','Fabaceae'],['茄科','Solanaceae'],['蔷薇科','Rosaceae'],['菊科','Asteraceae']]
 const askAI=()=>compose(t('请核对本地基因组库和 NCBI，准备下载以下植物科的基因组、蛋白与 GFF3。','Check local and NCBI plant references for DNA, proteins and GFF3. ')+family+' '+chosen.join(', '))
 return <section className="genomes col">
 <div className="flex wrap"><Tabs value={tab} change={k=>{if(!a.progress)view(k)}} pairs={[['online',t('按科查询','Find by family')],['local',t('本地文件','Local files')]]}/></div>
 {tab==='online'&&<section className="queryBox">
 <form onSubmit={e=>{e.preventDefault();search(family)}}><div className="flex grow"><Search/><input className="grow bare" value={family} onChange={e=>F(e.target.value)} placeholder={t('输入科名、拉丁学名或分类编号','Family name or taxonomy ID')}/></div><button className="primary" disabled={!!a.progress||!family.trim()}>{t('查询','Search')}</button></form>
 <div className="flex wrap muted"><small>RefSeq</small><span>·</span><small>{t('带注释的参考组装','Annotated references')}</small><span className="grow"/>{['FASTA','Protein','GFF3'].map(x=><code key={x}>{x}</code>)}</div></section>}
 {a.progress?<div className="card flex"><RefreshCw/><div className="grow">{a.progress}</div><button onClick={()=>run('cancel')}>{t('停止','Stop')}</button></div>:a.gen.items?.length?
 <><div className="flex wrap batch"><input className="grow" placeholder={t('筛选物种或组装号','Filter species or accessions')} value={q} onChange={e=>Q(e.target.value)}/><small>{rows.length} {t('套','sets')}</small>{tab==='online'&&<><button onClick={()=>C(chosen.length?[]:rows.filter(x=>!x.local).map(x=>x.accession))}>{chosen.length?t('清空','Clear'):t('全选','All')}</button><button onClick={askAI}><Sparkles/>{t('交给 AI','Ask AI')}</button><button className="primary" disabled={!chosen.length} onClick={()=>run('download')}><Download/>{t('下载','Download')} ({chosen.length})</button></>}</div>
 {tab==='local'&&a.gen.root&&<div className="materialTree outputsTree"><FileTree root={a.gen.root} t={t} remember={'genomes:'+a.gen.root}
  onPick={r=>{if(!r.folder)call('show',r.path)}}/></div>}
 <div className="card">{rows.map(x=><label className="row flex" key={x.accession}>{x.local?<Icon i={FolderOpen} label={t('显示目录','Reveal')} click={()=>call('show',x.path)}/>:<input type="checkbox" checked={chosen.includes(x.accession)} onChange={e=>C(e.target.checked?[...chosen,x.accession]:chosen.filter(k=>k!==x.accession))}/>}<span className="grow">{x.species}<small className="block">{x.family} · {x.accession}</small></span><small>{num(x.bases)} bp</small></label>)}{!rows.length&&<div className="empty">{t('没有匹配项','No matches')}</div>}</div></>:
 tab==='online'?<><div className="flex"><b className="grow">{a.gen.items?t('未找到组装，试试其他植物科','No matches. Try another family'):t('常用植物科','Plant families')}</b><button onClick={askAI}><Sparkles/>{t('交给 AI','Ask AI')}</button></div><div className="families">{common.map(([zh,en])=><button key={en} onClick={()=>search(en)}><Leaf/><span className="grow">{t(zh,en)}<small className="block">{t(en,zh)}</small></span><ChevronRight/></button>)}</div></>:<div className="empty">{t('暂无本地组装','No local assemblies')}</div>}
 <div className="flex muted storage"><HardDrive/><small className="clip" title={a.gen.root}>{a.gen.root?.replace(a.home,'~')||'~/.local/share/oggi/genomes'}</small></div>
 </section>
}
function skillAction(action='list',value=''){
 set({skillBusy:true,skillStatus:''})
 send('desktop_skills',{action,value})
}
function chooseSkill(name){
 const message=(store.drafts[store.inputKey]||'').replace(/^[@$][\w.-]*\s*/,'')
 draft('@'+name+' '+message)
 set({page:'chat',panel:'',popup:'',picks:[],researchMode:null})
 requestAnimationFrame(()=>document.querySelector<HTMLTextAreaElement>('.composer textarea')?.focus())
}
function SkillLibrary({a}){
 const [term,Q]=state(''),[importing,Import]=state(false),[remove,R]=state('')
 const list=a.skills||[]
 const matches=text=>text.toLowerCase().includes(term.trim().toLowerCase())
 const installed=list.filter(x=>matches(x.name+' '+x.description))
 const choices=(a.skillSources||[]).filter(matches)
 const busy=a.busy||a.skillBusy||!a.ready
 const refresh=()=>skillAction(importing?'codex':'list')
 effect(()=>{skillAction()},[])
 return <section className="skillLibrary col">
  <div className="flex wrap">
   {importing?<button onClick={()=>{Import(false);Q('');skillAction()}}><ChevronLeft/>{t('已安装','Installed')}</button>:
    <b className="grow">{t('已安装','Installed')} · {list.length}</b>}
   {importing?<b className="grow">{t('从 Codex 导入','Import from Codex')}</b>:
    <button disabled={busy} onClick={()=>{Q('');Import(true);skillAction('codex')}}><Download/>{t('从 Codex 导入','Import from Codex')}</button>}
   <button className="primary" disabled={busy} onClick={()=>browse(a.home,path=>{Import(false);Q('');skillAction('install',path)},'skill')}><Plus/>{t('安装本地技能','Install local skill')}</button>
  </div>
  <small>{t('选择 SKILL.md 或所在文件夹。文件夹会连同参考文件和脚本一起安装，脚本不会自动运行。','Select SKILL.md or its folder. Folders include references and scripts; scripts never run automatically.')}</small>
  <div className="presetSearch"><Search/><input className="grow bare" placeholder={t('搜索技能','Search skills')} value={term} onChange={e=>Q(e.target.value)}/><Icon i={RefreshCw} label={t('刷新技能','Refresh skills')} click={refresh}/></div>
  {a.skillStatus&&<small className="skillStatus" role="status">{a.skillStatus}</small>}
  <div className="card skillList">
   {importing?choices.map(name=>{
     const added=list.some(x=>x.name===name)
     return <div className="flex row" key={name}><FileText/><span className="grow break">{name}</span>
       <button disabled={busy||added} onClick={()=>skillAction('import',name)}>{added?<><Check/>{t('已安装','Installed')}</>:<><Plus/>{t('导入','Import')}</>}</button></div>
   }):installed.map(x=><div className="flex row" key={x.name}>
    {x.local?<Server/>:<FileText/>}
    <div className="grow"><div className="flex wrap"><b className="break">{x.name}</b>
    <small className="kind">{x.local?t('本机快捷操作','Local actions'):x.kind==='user'?t('本机安装','Installed'):x.kind==='builtin'?t('内置','Built in'):t('外部','External')}</small></div>
    <small className="block break">{x.description}</small></div>
    {remove===x.name?<><button onClick={()=>R('')}>{t('取消','Cancel')}</button><button disabled={busy} onClick={()=>{skillAction('remove',x.name);R('')}}>{t('确认移除','Remove')}</button></>:
     <><button onClick={()=>chooseSkill(x.name)}>{t('用于对话','Use in chat')}<ArrowUpRight/></button>
     <Icon i={Trash2} label={t('移除技能','Remove skill')} disabled={x.kind!=='user'||busy} click={()=>R(x.name)}/></>}
   </div>)}
   {!(importing?choices:installed).length&&<div className="empty">{a.skillBusy?t('正在读取…','Loading…'):t('未找到匹配的技能','No matching skills')}</div>}
  </div>
 </section>
}
function MCPImport({a}){
 const [path,P]=state('')
 return <section className="col">
 <div className="flex"><small className="grow">{t('导入可信的 MCP JSON 配置，保留已有服务。','Import trusted MCP JSON without replacing existing servers.')}</small>
 <button className="outline" disabled={a.busy||a.skillBusy} onClick={()=>browse(a.home,P)}><Plus/>{t('添加 MCP 服务','Add MCP server')}</button></div>
 {path&&<div className="card col"><span className="break">{path}</span>
 <small>{t('调用服务时可执行配置中的本机程序。请确认来源可信。','Using the service can run local programs. Import trusted configurations only.')}</small>
 <div className="flex end"><button onClick={()=>P('')}>{t('取消','Cancel')}</button><button className="primary" disabled={a.busy||a.skillBusy} onClick={()=>{skillAction('mcp',path);P('')}}>{t('确认导入','Import')}</button></div></div>}
 {a.skillStatus&&<small role="status">{a.skillStatus}</small>}
 </section>
}

function Scheduled({a}){
 const [job,J]=state({name:'',time:'09:00',command:''}),[review,R]=state(null)
 const exec=(action,id='')=>send('desktop_jobs',{action,id,...job})
 effect(()=>{exec('list')},[a.cwd])
 return <div className="col plugins scroll"><h2>{t('每日定时任务','Daily tasks')} · UTC+8</h2><small>{t('命令会以你的权限在工作区运行，退出应用后仍有效。','Scheduled commands run as your user in the workspace even after closing the app.')}</small>
 <div className="flex"><input className="grow" placeholder={t('任务名称','Task name')} value={job.name} onChange={e=>J({...job,name:e.target.value})}/><input type="time" value={job.time} onChange={e=>J({...job,time:e.target.value})}/></div><textarea rows={3} value={job.command} onChange={e=>J({...job,command:e.target.value})} placeholder={t('脚本或命令','Script or command')}/>
 <button className="primary selfStart" disabled={!job.command||!job.name} onClick={()=>R({action:'create',...job})}>{t('创建任务','Create task')}</button>
 {review&&<div className="card"><pre>{review.name} · {review.time} UTC+8{'\n'}{review.command}</pre><div className="flex"><button onClick={()=>R(null)}>{t('取消','Cancel')}</button><button className="primary" onClick={()=>{send('desktop_jobs',review);R(null)}}>{review.action==='create'?t('确认创建并启用','Create and enable'):t('确认删除','Confirm deletion')}</button></div></div>}
 {a.jobs?.map(j=><div className="row flex" key={j.id}><span className="grow">{j.time}　{j.name}</span><button onClick={()=>exec(j.enabled?'disable':'enable',j.id)}>{j.enabled?t('暂停','Pause'):t('启用','Enable')}</button><button onClick={()=>exec('log',j.id)}>{t('日志','Log')}</button><Icon i={Trash2} label={t('删除','Delete')} click={()=>R({...j,action:'delete'})}/></div>)}<pre>{a.jobLog}</pre></div>
}
function checkNodes(rows){
 if(!Array.isArray(rows)||!rows.length||rows.length>32)throw Error(t('保留 1 到 32 个步骤','Use 1–32 steps'))
 const ids=new Set(rows.map(n=>n.id))
 if(ids.size!==rows.length||rows.some(x=>!/^[-_\w]+$/.test(x.id)||typeof x.title!=='string'||!x.title.trim()||typeof x.detail!=='string'||!Array.isArray(x.parents)||!x.parents.every(p=>typeof p==="string")||(x.tool!=null&&typeof x.tool!=="string")||(x.args!=null&&typeof x.args!=="string")))throw Error(t('步骤格式不完整','Invalid step'))
 const done=new Set()
 rows.forEach(()=>rows.forEach(x=>{if(x.parents.every(id=>done.has(id)))done.add(x.id)}))
 if(done.size!==rows.length)throw Error(t('存在循环或缺失的前置步骤','A dependency is missing or cyclic'))
 return rows
}
function Board({a}){
 const [discussing,discuss]=state(false)
 const flow=useReactFlow(),nodesReady=useNodesInitialized(),preset=a.catalog[t('zh','en')],data=a.design||{}
 const [review,Review]=state(false),[focus,F]=state(null),[msg,M]=state(''),[tax,T]=state(false),[species,S]=state(''),[modules,U]=state(false),[positions,Z]=state({}),[lib,L]=state(false)
 function editStep(step){
  if(!step)return
  if(focus?.id!==step.id)F(step)
  dock.open('parameters')
 }
 const key=a.sid, board=a.boards[key],rows=board?.rows||data.nodes||preset,undo=board?.undo||[]
 const [naming,Name]=state(false),[name,Title]=state(board?.name||''),[signature,Request]=state('')
 const newStep=()=>editStep({id:'node'+Date.now(),title:'',detail:'',parents:rows.slice(-1).map(x=>x.id),tool:'',args:''})
 const save=(steps,history=[...undo,rows].slice(-24))=>{
  try{
   if(steps.length)checkNodes(steps)
   set({report:null,boards:{...store.boards,[key]:{...store.boards[key],rows:steps,undo:history}}})
   F(null);Z({})
  }catch(e){err(e)}
 }
 const tools=a.catalog.groups.flatMap(g=>g.tools).filter(x=>x.kind==='command')
 const currentReport=signature&&a.report?.request===signature?a.report:null
 const prepare=(append)=>{
   const request=crypto.randomUUID()
   Request(request)
   send('desktop_tool_prepare',{tool:'workflow:custom',nodes:rows,append,request})
 }
 const persist=(copy=false)=>{
   send('desktop_workflows',{action:'save',version:1,id:copy?'':board?.id||'',name:name.trim(),nodes:rows})
 }
 effect(()=>{if(a.workflows)Name(false)},[a.workflows])
 effect(()=>{if(lib)send('desktop_workflows',{action:'list'})},[lib])
 effect(()=>{if(board?.name)Title(board.name)},[board?.name])
 const source=ref(data.nodes)
 effect(()=>{
  if(data.nodes&&board&&source.current!==data.nodes){
   save(data.nodes.map(n=>{const old=rows.find(x=>x.id===n.id&&x.title===n.title);return old?.tool?{...n,tool:old.tool,args:old.args}:n}))
  }
  source.current=data.nodes
 },[data.nodes])
 function remove(id){save(rows.filter(x=>x.id!==id).map(x=>({...x,parents:[...new Set(x.parents.flatMap(k=>k===id?rows.find(v=>v.id===id).parents:[k]))]})))}
 const layout=memo(()=>{
 if(!rows.length)return {nodes:[],edges:[]}
 const g=new dagre.graphlib.Graph();g.setGraph({nodesep:36,ranksep:34,marginx:32,marginy:24});g.setDefaultEdgeLabel(()=>({}))
 rows.forEach(x=>g.setNode(x.id,{width:178,height:48}))
 rows.forEach(x=>x.parents.forEach(y=>g.setEdge(y,x.id)));dagre.layout(g)
 return {nodes:rows.map(x=>({id:x.id,position:{x:g.node(x.id).x-89,y:g.node(x.id).y-24},data:{label:<span title={x.detail}>{x.title}</span>},style:{width:178,height:48}})),edges:rows.flatMap(x=>x.parents.map(y=>({id:y+':'+x.id,source:y,target:x.id,type:'smoothstep',markerEnd:{type:MarkerType.ArrowClosed}})))}
 },[rows])
 const graphWidth=useViewportStore(s=>s.width),graphHeight=useViewportStore(s=>s.height)
 effect(()=>{
  if(!nodesReady||!graphWidth||!graphHeight)return
  const timer=setTimeout(()=>flow.fitView({padding:16,maxZoom:1,duration:0}),60)
  return ()=>clearTimeout(timer)
 },[nodesReady,rows,graphWidth,graphHeight,flow])
 const sendDesign=()=>{if(!msg.trim()||a.designBusy||a.busy)return;send('desktop_design_turn',{message:msg+(board?'\n'+t('基于当前流程修订','Revise the existing design')+JSON.stringify(rows):'')});M('');set({designBusy:true})}
 const end=ref(null)
 effect(()=>{end.current?.scrollIntoView({block:'nearest'})},[data.discussion,a.designBusy])
 function add(step){const live=new Set(rows.map(x=>x.id));const parents=step.parents.filter(id=>live.has(id));save([...rows.map(x=>x.id==='report'?{...x,parents:[...x.parents,step.id]}:x),{...step,parents:parents.length?parents:rows.filter(x=>x.id!=='report').slice(-1).map(x=>x.id)}])}
 return <div className={'designer'+(discussing?' discussing':'')}>
 {discussing&&<section className="discuss col">
 <div className="flex"><h3 className="grow">{t('研究问题','Research question')}</h3>
  <Icon i={X} label={t('收起讨论','Hide discussion')} click={()=>discuss(false)}/></div>
 <div className="scroll">{!data.discussion?.length&&<p className="muted">{t('描述研究问题，或在画布中添加工具和步骤。','Describe a question or add steps on the canvas.')}</p>}
 {data.discussion?.map((x,i)=><div className={'msg '+x.role} key={i}><RichText text={x.text} language={a.prefs.language}/></div>)}
 {data.questions?.map(x=><p key={x} className="muted">{x}</p>)}{a.designBusy&&<small className="pulse">{t('正在整理流程…','Preparing steps…')}</small>}<div ref={end}/></div>
 <div className="composer"><textarea aria-label={t('研究问题','Research question')} rows={2} value={msg} onChange={e=>M(e.target.value)} onKeyDown={e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.nativeEvent.isComposing){e.preventDefault();sendDesign()}}} placeholder={t('例如，MADS-box 家族为何扩张？','Why did the MADS-box family expand?')}/><div className="flex"><small className="grow">{t('仅设计，不执行分析','Design only')}</small><Icon i={a.designBusy?Square:ArrowUp} cls={a.designBusy?'send stop':'send'} disabled={!a.designBusy&&(!msg.trim()||a.busy)} label={a.designBusy?t('停止','Stop'):t('发送','Send')} click={()=>a.designBusy?send('cancel_current_turn'):sendDesign()}/></div></div>
 </section>}
 <section className="preview col">
 {review&&<section className="workflowReview col">
 <div className="flex"><button onClick={()=>Review(false)}><ChevronLeft/>{t('返回编辑','Back to canvas')}</button><span className="grow"/><small>{rows.length} {t('个步骤','steps')}</small></div>
 <h2>{t('工作流草案','Workflow draft')}</h2>
 <small className="clip" title={a.cwd}>{t("工作区","Workspace")} · {file(a.cwd)}</small>
 {data.goal&&<p>{data.goal}</p>}
 {data.species?.length>0&&<span>{data.species.join(' · ')}</span>}
 <div className="scroll grow">
 {rows.map((node,i)=><div key={node.id} className="step"><span>{String(i+1).padStart(2,"0")}</span><div><b>{node.title}</b><small className="block">{node.detail}</small>
 {node.parents.length>0&&<small className="block">{t("依赖","Needs")} · {node.parents.map(id=>rows.find(n=>n.id===id)?.title).join(" / ")}</small>}</div></div>)}
 {data.questions?.length>0&&<div className="card"><b>{t("待确认","Open questions")}</b>{data.questions.map(x=><p key={x}>{x}</p>)}</div>}
 </div>
 {rows.every(n=>n.tool)&&<div className="directCheck">
  {currentReport&&<pre>{currentReport.command}{'\n'}{currentReport.issues.join('\n')}</pre>}
  <div className="flex"><button className="active" disabled={a.busy} onClick={()=>prepare(false)}>{t('检查工具与参数','Check tools and arguments')}</button><button disabled={a.busy||!currentReport||currentReport.issues.length>0} onClick={()=>prepare(true)}>{t('加入计划','Add to plan')}</button></div>
 </div>}
 <small>{t("AI 会核对文件和工具，生成工作流草案。","AI will check inputs and tools and prepare a draft workflow.")}</small>
 <div className="flex end"><button onClick={async()=>err(t("已保存至 ","Saved to ")+await call("export",{version:1,name:board?.name||"",nodes:rows}))}><Download/>{t("导出","Export")}</button>
 <button className="primary" disabled={a.designBusy||a.busy||!a.ready} onClick={()=>ask('/workflow '+t('核对工作区文件，准备工作流并列出缺少的信息。','Check workspace files, prepare the workflow and identify missing information.')+'\n'+JSON.stringify({...data,discussion:undefined,reply:undefined,nodes:rows}))}>{t("让 AI 生成计划","Generate plan with AI")}<ArrowRight/></button></div></section>}
 <div className="flex wrap previewHead">
 {!discussing&&<button className="discussOpen" aria-expanded={false} onClick={()=>discuss(true)}><MessageSquare/>{a.designBusy?t('正在设计…','Designing…'):t('讨论流程','Discuss')}</button>}
 <h3 className="grow clip" title={board?.name}>{board?.name||t('流程预览','Workflow preview')}</h3>
 <button onClick={()=>L(!lib)}><Workflow/>{t('工作流库','Library')}</button><button onClick={()=>{T(!tax);U(false);S((data.species||[]).join(', '))}}>{t('物种','Species')}{data.species?.length?' · '+data.species.length:''}<ChevronDown/></button>
 <button onClick={()=>{U(!modules);T(false)}}>{t('模块','Modules')}<ChevronDown/></button>
 {focus&&<button onClick={()=>dock.open('parameters')}><SlidersHorizontal/>{t('编辑参数','Edit parameters')}</button>}
 <Icon i={Plus} label={t('添加步骤','Add step')} click={newStep}/>
 <Icon i={Undo2} label={t('撤销','Undo')} click={()=>save(undo.at(-1),undo.slice(0,-1))} disabled={!undo.length}/>
 </div>
 {tax&&<div className="flex"><input className="grow" placeholder={t('用逗号分隔物种名','Comma-separated species')} value={species} onChange={e=>S(e.target.value)}/><button disabled={!species.trim()||a.busy||a.designBusy} onClick={()=>{send('desktop_design_turn',{message:t('物种改为','Replace species: ')+species});set({designBusy:true});T(false)}}>{t('应用','Apply')}</button></div>}
 {modules&&<div className="flex wrap">{preset.slice(3,7).map(x=>{const on=rows.some(y=>y.id===x.id);return <button key={x.id} className={on?'active':''} onClick={()=>on?remove(x.id):add(x)}>{on?<Check/>:<Plus/>}{x.title}</button>})}<button onClick={()=>save(preset)}>{t('恢复示例','Example')}</button></div>}
 {naming&&<form className="wrap flowName" onSubmit={e=>{e.preventDefault();persist()}}><input className="grow" autoFocus required maxLength={100} value={name} placeholder={t('工作流名称','Workflow name')} onChange={e=>Title(e.target.value)}/><button type="button" onClick={()=>Name(false)}>{t('取消','Cancel')}</button>{board?.id&&<button type="button" onClick={()=>persist(true)}>{t('另存为','Save as')}</button>}<button className="primary" disabled={!name.trim()}>{t('保存','Save')}</button></form>}
 {lib&&<Modal cls="workflowLibModal" close={()=>L(false)}><div className="col"><div className="flex"><h3 className="grow" style={{margin:0}}>{t('工作流库','Workflow library')}</h3><Icon i={X} label={t('关闭','Close')} click={()=>L(false)}/></div><WorkflowList a={a} flows={workflowFlows()} inspect={entry=>{const kind=entry.name.split(':')[1],row=workflowFlows().find(f=>f[0]===kind);if(!row)return;const tools=a.catalog.groups.flatMap(g=>g.tools),lang=t('zh','en'),[k,title,seq]=row;const nodes=seq.split(' → ').map((id,i,ids)=>{const tool=tools.find(x=>x.name===id);let parents=i?[ids[i-1]]:[];if(k==='combined'&&id==='busco')parents=[];if(k==='combined'&&id==='cluster')parents=['identify','subcoli','species-tree'];if(k==='family'&&id==='cluster')parents=['identify','subcoli'];return {id,parents,tool:id,args:'',title:tool?.[lang]||id,detail:tool?.['purpose_'+lang]||title}});L(false);loadBoard({name:title,nodes})}}/></div></Modal>}
 <div className="graph grow">
 {!rows.length&&!focus&&<div className="blankFlow"><button className="primary" onClick={newStep}><Plus/>{t("添加第一个步骤","Add first step")}</button></div>}
 <ReactFlow ariaLabelConfig={a.prefs.language==='en'?undefined:flowLabels} key={JSON.stringify(rows)} defaultNodes={layout.nodes} defaultEdges={layout.edges} fitView fitViewOptions={{maxZoom:1,padding:16}} minZoom={.2} maxZoom={2} deleteKeyCode={null} onNodeClick={(_,n)=>editStep(rows.find(x=>x.id===n.id))} onConnect={({source,target})=>save(rows.map(x=>x.id===target?{...x,parents:[...new Set([...x.parents,source])]}:x))} onEdgeDoubleClick={(_,e)=>save(rows.map(x=>x.id===e.target?{...x,parents:x.parents.filter(k=>k!==e.source)}:x))}>
 <Background gap={19} size={1} color="var(--edge)"/><Controls showInteractive={false}/></ReactFlow>
 {focus&&a.parameterHost&&createPortal(<div className="editor col"><div className="flex"><b className="grow">{t('编辑步骤','Edit step')}</b><Icon i={X} label={t('关闭','Close')} click={()=>F(null)}/></div><select value={focus.tool||''} aria-label={t('选择工具','Select tool')} onChange={e=>{
  const tool=tools.find(v=>v.name===e.target.value)
  if(tool)info('tools',tool.name)
  F({...focus,tool:tool?.name||'',args:'',tbtools:undefined,inputs:[],outputs:[],stdout:null,title:tool?.[t('zh','en')]||focus.title,detail:tool?.['purpose_'+t('zh','en')]||focus.detail})
 }}>
 <option value="">{t("自定义步骤（可选工具）","Custom step · optional tool")}</option>
 {a.catalog.groups.map(g=><optgroup key={g.id} label={g[t('zh','en')]}>{g.tools.filter(v=>v.kind==='command').map(v=><option value={v.name} key={v.name}>{v[t('zh','en')]} · {v.name}</option>)}</optgroup>)}
 </select>
 <input autoFocus value={focus.title} placeholder={t('名称','Name')} onChange={e=>F({...focus,title:e.target.value})}/><textarea rows={3} value={focus.detail} placeholder={t('用途、输入和输出','Purpose, inputs and outputs')} onChange={e=>F({...focus,detail:e.target.value})}/>{focus.tool&&<><input aria-label={t('标准输出文件','Stdout file')} placeholder={t('标准输出文件（可选）','Stdout file (optional)')} value={focus.stdout||''} onChange={e=>F({...focus,stdout:e.target.value||null})}/><textarea aria-label={t("工具参数","Arguments")} rows={2} placeholder={t("工具参数，可在生成计划时补充","Optional arguments")} value={focus.args||''} onChange={e=>F({...focus,args:e.target.value})}/><details onToggle={e=>{if(e.currentTarget.open)info('tools',focus.tool)}}><summary>{t('参数说明','Tool help')}</summary><pre>{a.info.tools?.name===focus.tool?a.info.tools.text:''}</pre></details></>}<small>{t('前置步骤','Dependencies')}</small>
 <div className="scroll deps">{rows.filter(x=>x.id!==focus.id).map(x=><label key={x.id}><input type="checkbox" checked={focus.parents.includes(x.id)} onChange={e=>F({...focus,parents:e.target.checked?[...focus.parents,x.id]:focus.parents.filter(k=>k!==x.id)})}/>{x.title}</label>)}</div>
 <div className="flex">{rows.some(x=>x.id===focus.id)&&<button onClick={()=>remove(focus.id)}>{t('移除','Remove')}</button>}<div className="grow"/><button className="primary" onClick={()=>{const n={...focus,detail:focus.detail||focus.title};save(rows.some(x=>x.id===n.id)?rows.map(x=>x.id===n.id?n:x):[...rows,n])}}>{t('保存','Save')}</button></div></div>,a.parameterHost)}
 </div>
 <div className="flex wrap previewFoot"><Icon i={Upload} label={t('导入 JSON','Import JSON')} click={()=>browse(a.cwd,async x=>{const v=JSON.parse(await call('read',x));if(v.version!=null&&v.version!==1)throw Error(t('不支持此版本','Unsupported version'));loadBoard({name:typeof v.name==='string'?v.name:'',nodes:checkNodes(v.nodes)})})}/><Icon i={Download} label={t('导出 JSON','Export JSON')} click={async()=>err(t('已保存至 ','Saved in ')+await call('export',{version:1,name:board?.name||'',nodes:rows}))}/><small className="grow">{rows.length} {t('个步骤','steps')}</small>
 <button disabled={!!focus||!rows.length||a.designBusy} onClick={()=>{Title(board?.name||'');Name(!naming)}}><Save/>{t("保存工作流","Save workflow")}</button>
 <button className="primary" disabled={!rows.length||a.designBusy||!!focus} onClick={()=>Review(true)}>{t('准备工作流','Prepare workflow')}<ArrowRight/></button></div>
 </section></div>
}
function ResearchPanel({a,close=null}){
 return <Research key={a.cwd+a.sid} a={a} t={t} info={info} send={send} browse={browse} close={close}
   openPipeline={(draftId='')=>{if(close)close();openResearchFlow(draftId)}}
   sendTask={data=>{
    if(a.inputKey!==store.inputKey||store.attaching[a.inputKey]||store.submitting[a.inputKey])return
    const creating=['auto','outline','start','draft','review'].includes(data.action)
    submit('desktop_research',data,creating?'research':'')
    set({page:'chat',researchChat:null})
   }}
   update={value=>set({researchDrafts:{...store.researchDrafts,[a.inputKey]:value}})}
   view={async name=>set({text:{markdown:await call('read','manuscripts/'+name)}})} reveal={name=>call('show','manuscripts/'+name)}/>
}
function Parameters(){
 const mount=React.useCallback(node=>set({parameterHost:node}),[])
 return <div className="parameterHost" ref={mount}><small>{t('在工作流中选择步骤','Select a workflow step')}</small></div>
}
function openTerminal(kind,dir=store.cwd){
 nav('')
 launch(store.cwd,kind,dir).catch(err)
 dock.open('terminal')
}
function preview(path,pin=false){
 const pinned='preview:'+JSON.stringify([store.cwd,path])
 if(dock.model.getNodeById(pinned)||dock.parked(pinned))return dock.open(pinned,'preview')
 const id=pin?pinned:'preview'
 if(pin&&dock.model.getNodeById('preview')?.getConfig()?.path===path)
  dock.model.doAction(Actions.deleteTab('preview'))
 const config={path,cwd:store.cwd,title:file(path)}
 dock.open(id,'preview',config)
 dock.model.doAction(Actions.updateNodeAttributes(id,{name:config.title,config}))
}
function fileMenu(e,row){
 showMenu(e,[
  copyItem(t('复制路径','Copy path'),row.path),
  {label:t('添加到对话','Add to chat'),icon:FilePlus2,run:()=>attach([row.path])},
  {label:t('在终端打开','Open in terminal'),icon:TerminalIcon,run:()=>openTerminal('shell',row.folder?row.path:row.path.replace(/[\\/][^\\/]+$/,''))},
  {label:t('在文件管理器中显示','Reveal file'),icon:FolderOpen,run:()=>call('show',row.path)}
 ])
}
function views(){
 return registerViews({t,send,preview,menu:fileMenu,
  sessions:a=><Sidebar a={a}/>,chat:a=><Chat a={a}/>,trajectory:a=><Trajectory a={a}/>,
  plan:a=><Plan a={a}/>,parameters:()=> <Parameters/>,
  workflow:a=><div className="auto col"><ReactFlowProvider><Board key={a.sid+String(a.boardKey)} a={a}/></ReactFlowProvider></div>,
  catalog:a=><ToolLibrary a={a}/>,
  scheduled:a=><div className="auto col"><Scheduled a={a}/></div>,
  research:a=><div className="auto col"><ResearchProgress a={a} t={t} info={info} browse={browse} changeView={v=>set({researchViewMode:v})}
    jump={id=>id===a.sid?set({page:'chat'}):openChat(a.cwd,id)}
    view={async name=>set({text:{markdown:await call('read','manuscripts/'+name)}})} reveal={name=>call('show','manuscripts/'+name)}/></div>
 })
}
function App(){
 const [a,N]=state(store);notify=N
 effect(()=>{if(!unsub){setup();unsub=true}
 const key=e=>{
 if(e.defaultPrevented||e.isComposing||e.repeat||!dock)return
 if(e.target.closest?.('.xterm')&&!e.metaKey&&!(e.ctrlKey&&e.code==='Backquote'))return
 const id=shortcutAction(e,store.prefs.shortcuts)
 if(!id)return
 if(id==='close'){
  if(store.error)set({error:''});else if(store.picker)set({picker:null});else if(store.text!=null)set({text:null});else if(store.search)set({search:false});else if(store.popup)set({popup:''});else if(store.menu)set({menu:''});else if(store.panel)nav('');else if(store.researchChat)set({researchChat:null})
  else if(store.busy&&e.target.closest?.('.chat')&&!e.target.closest('.fileDrag,.inputQueue')&&!store.queue?.some(x=>x.editing!=null))send('cancel_current_turn')
  else return
  e.preventDefault();return
 }
 if(store.researchChat||store.picker||store.text||store.panel||store.search)return
 const cmd={chat:()=>openChat(),search:()=>set({search:true,searchDoc:e.target.ownerDocument}),settings:()=>nav('general'),sidebar:()=>togglePane(dock,'left'),panel:()=>togglePane(dock,'bottom'),auxiliary:()=>togglePane(dock,'right'),folder:()=>browse(store.cwd,p=>openChat(p),'folder'),terminal:()=>{const zone=dock.zoneOf('terminal');if(e.target.closest?.('.xterm')&&zone&&zone!=='center')togglePane(dock,zone);else dock.open('terminal')}}
 if(cmd[id]){e.preventDefault();cmd[id]()}
 }
 const click=e=>{if(!e.target.closest('.toolbarPopup,.toolbar')&&store.popup)set({popup:''});if(!e.target.closest('.project,.threadGroup')&&store.menu)set({menu:''})}
 const remember=e=>{if(e.target?.ownerDocument)interactionDoc=e.target.ownerDocument}
 const rejectOutside=e=>{
  if(!e.defaultPrevented&&acceptsPaths(e.dataTransfer)){
   e.preventDefault()
   if(e.type==='dragover')e.dataTransfer.dropEffect='none'
  }
 }
 bindDocument=(doc,off=false)=>{
  if(off&&doc!==document){
   if(interactionDoc===doc)interactionDoc=document
   if(doc.querySelector('.veil'))set({panel:'',researchChat:null,picker:null,text:null})
   if(store.searchDoc===doc)set({search:false})
   if(store.contextMenu?.doc===doc)set({contextMenu:null})
  }
  const method=off?'removeEventListener':'addEventListener'
  doc[method]('keydown',key);doc[method]('mousedown',click)
  doc[method]('dragover',rejectOutside);doc[method]('drop',rejectOutside)
  for(const kind of ['click','pointerdown','keydown','drop','contextmenu'])doc[method](kind,remember,true)
 }
 bindDocument(document)
 return ()=>bindDocument(document,true)
 },[])
 const system=matchMedia('(prefers-color-scheme: dark)')
 const [dark,R]=state(system.matches)
 effect(()=>{system.onchange=e=>R(e.matches)},[])
 const {limit,estimated,v}=contextUsage(a)
 const {tokens:compactAt}=budget(limit,a.prefs.compactPercent)
 effect(()=>{
  if(!a.ready||!a.sid||!v.meter_key)return
  send('desktop_threshold',{session:a.sid,model_id:a.s.model_id,meter_key:v.meter_key,compact_at:compactAt,window_tokens:estimated?null:limit,estimate:limit,model:a.prefs.modelCompact!==false})
  info('context')
 },[a.ready,a.sid,a.cwd,a.s.model_id,v.meter_key,compactAt,limit,estimated,a.prefs.modelCompact])
 if(!a.catalog||!a.booted)return null
 const theme=((a.prefs.dark==='auto'?dark:a.prefs.dark)?'dark ':'light ')+(a.prefs.motion===false?'still ':'')
 if(!dock){
  dock=new Dock(views(),a.prefs,layout=>call('save',{layout}).catch(err))
  dock.projectChanged(a.cwd)
 }
 dock.registry=views()
 return <div inert={a.switching||undefined} aria-busy={!!a.switching} className={'shell workbench '+theme+(mac?'mac':'')} style={{fontSize:(a.prefs.size||14)+'px'}}>
 {a.contextMenu&&createPortal(<ContextMenu menu={a.contextMenu}/>,a.contextMenu.doc.querySelector('.shell')||a.contextMenu.doc.body)}
 <Workbench {...{a,dock,showMenu,t,theme}} bind={(...args)=>bindDocument(...args)} chooseProject={()=>browse(a.cwd,path=>openChat(path),'folder')} search={e=>set({search:true,searchDoc:e.currentTarget.ownerDocument})} reconnect={()=>call('start')}/>
 {a.researchChat&&a.researchChat===a.sid&&<Modal cls="researchModal" close={()=>set({researchChat:null})}>
  <ResearchPanel a={a} close={()=>set({researchChat:null})}/></Modal>}
 {a.panel==='computer'?<Modal close={()=>nav('')} cls="workspaceModal chatManager">
  <div className="flex"><Monitor/><h2 className="grow">{t('电脑操作','Computer Use')}</h2><Icon i={X} label={t('关闭','Close')} click={()=>nav('')}/></div>
  <ComputerPanel a={a} t={t} settings={()=>{set({toolsTab:'computer'});nav('tools')}}/>
 </Modal>:['taskInbox','changes'].includes(a.panel)?<Modal close={()=>nav('')} cls="workspaceModal chatManager">
  <div className="flex"><h2 className="grow">{a.panel==='changes'?t('本会话的文件改动','File changes in this chat'):t('任务与草稿','Tasks and drafts')}</h2><Icon i={X} label={t('关闭','Close')} click={()=>nav('')}/></div>
  {a.panel==='changes'?<TurnChanges key={a.sid} a={a} t={t} send={send}/>:<TaskInbox a={a} t={t} visit={visitTask} discard={discard}/>}
 </Modal>:a.panel==='goals'?<Modal close={()=>nav('')} cls="workspaceModal goalModal">
  <div className="flex"><GoalIcon/><h2>{t('目标模式','Goal mode')}</h2><span className="grow clip muted" title={a.cwd}>{file(a.cwd)}</span><Icon i={X} label={t('关闭','Close')} click={()=>nav('')}/></div>
  <ProjectGoals key={a.cwd} a={a} t={t} send={send} modelPicker={<Effort a={a} chat/>}/>
 </Modal>:a.panel&&a.panel!=='workspace'&&<SettingsPanel a={a}/>}{a.panel==='workspace'&&<WorkspaceModal a={a}/>}{a.search&&createPortal(<Finder a={a}/>,a.searchDoc?.defaultView&&!a.searchDoc.defaultView.closed?a.searchDoc.querySelector('.shell'):document.querySelector('.shell'))}{a.picker&&<Picker key={a.picker.id} a={a}/>}
 {a.text!=null&&<Modal cls="finder" close={()=>set({text:null})}><div className="flex"><b className="grow">{a.text.title}</b><button onClick={()=>set({text:null})}>{t('关闭','Close')}</button></div>{a.text.image?<img className="imagePreview" src={a.text.image} alt={a.text.title}/>:typeof a.text==='string'?<pre className="scroll">{a.text}</pre>:<div className="scroll msg paperView"><RichText text={a.text.markdown} language={a.prefs.language}/></div>}</Modal>}
 {a.error&&createPortal(<div role="alert" className="toast flex"><span>{a.error}</span><Icon i={X} label={t('关闭','Close')} click={()=>set({error:''})}/></div>,layerDocument().querySelector('.shell')||document.body)}
 </div>
}

function FontSize({a}){
 const size=a.prefs.size||14
 const [value,V]=state(String(size))
 function apply(v){
  const n=/^\d+$/.test(v)?Math.min(24,Math.max(11,Number(v))):size
  V(String(n));pref({size:n})
 }
 return <div className="flex pixels"><button aria-label={t("减小字号","Decrease font size")} onClick={()=>apply(String(size-1))}>−</button>
 <input type="number" min={11} max={24} step={1} aria-label={t("字体大小","Font size")} value={value} onChange={e=>{const v=e.target.value;V(v);if(/^\d+$/.test(v)&&+v>=11&&+v<=24)pref({size:+v})}} onBlur={()=>apply(value)} onKeyDown={e=>{if(e.key==="Enter")e.currentTarget.blur()}}/><small>px</small>
 <button aria-label={t("增大字号","Increase font size")} onClick={()=>apply(String(size+1))}>+</button><Icon i={RotateCcw} label={t("恢复默认","Reset")} click={()=>apply("14")}/></div>
}
const sections=[['general',Settings2,'通用','General'],['models',Server,'模型与账户','Models & accounts'],['usage',ChartColumn,'用量统计','Usage'],['instructions',FileText,'项目指令','Instructions'],['tools',Workflow,'工具与扩展','Tools & extensions'],['genomes',Database,'基因组库','Genome library'],['agents',Users,'多智能体','Agents'],['keys',Command,'快捷键','Shortcuts']]
function InstructionEditor({a}){
 const [scope,Scope]=state('project'),[project,Project]=state(a.cwd),[doc,Doc]=state(null),[saving,Saving]=state(false),[saved,Saved]=state(false)
 const projects=[...new Set([project,a.cwd,...a.projects].filter(Boolean))]
 const target={scope,project}
 effect(()=>{
  let active=true;Doc(null);Saved(false)
  call('instructions',target).then(value=>{if(active)Doc(value)},e=>{if(active)err(e)})
  return ()=>{active=false}
 },[scope,project])
 async function save(){
  Saving(true)
  try{await call('instructions',target,doc.text);Saved(true)}catch(e){err(e)}finally{Saving(false)}
 }
 return <div className="col instructionEditor"><h3>{scope==='memory'?'MEMORY.md':'AGENTS.md'}</h3>
  <Tabs value={scope} change={key=>{if(!saving&&key!==scope){Doc(null);Scope(key)}}} pairs={[["project",t('项目指令','Project instructions')],["global",t('全局指令','Global instructions')],["memory",t('全局记忆','Global memory')]]}/>
  {scope==='project'&&<div className="flex wrap"><select className="grow" aria-label={t('选择项目','Choose project')} disabled={saving} value={project} onChange={e=>{Doc(null);Project(e.target.value)}}>{projects.map(path=><option key={path} value={path}>{file(path)} · {path}</option>)}</select><button disabled={saving} onClick={()=>browse(project,path=>{if(path!==project){Doc(null);Project(path)}},'folder')}><FolderOpen/>{t('浏览项目','Browse projects')}</button></div>}
  {scope==='memory'&&<small>{t('保存可跨对话复用的偏好或决定。相关内容随对话请求提供给所选模型，上限 8 KB。','Save reusable preferences and decisions across chats. The selected model receives these notes as reference. Limit: 8 KB.')}</small>}
  <small className="break">{doc?.path}</small>
  <textarea aria-label={t('文档内容','Document content')} rows={16} disabled={!doc||saving} value={doc?.text||''} onChange={e=>{Doc({...doc,text:e.target.value});Saved(false)}}/>
  <div className="flex"><button className="primary" disabled={!doc||saving} onClick={save}>{t('保存','Save')}</button>{saved&&<small role="status">{t('已保存','Saved')}</small>}</div>
 </div>
}

function WorkspaceModal({a}){
 return <Modal close={()=>nav('')} cls="workspaceModal"><div className="col">
  <div className="flex"><h2 className="grow">{t('工作区','Workspace')}</h2><Icon i={X} label={t('关闭','Close')} click={()=>nav('')}/></div>
  <div className="card flex"><Folder/><span className="grow break">{a.cwd}</span><button onClick={()=>browse(a.cwd,path=>openChat(path),'folder')}><FolderOpen/>{t('打开其他文件夹','Open folder')}</button></div>
  <div className="flex wrap wsActions"><button onClick={()=>nav('goals')}><GoalIcon/>{t('目标模式','Goal mode')}</button><button onClick={()=>{nav('');dock.open('files')}}><File/>{t('文件','Files')}</button>{['shell','tui'].map(mode=><button key={mode} onClick={()=>openTerminal(mode)}><TerminalIcon/>{mode==='shell'?t('新建终端','New terminal'):t('启动 oggi agents','Start oggi agents')}</button>)}<button onClick={()=>(nav(''),dock.open('plan'))}><AlignLeft/>{t('分析计划','Plan')}</button></div>
  <button className="selfStart" onClick={()=>{nav('');dock.open('git')}}><GitBranch/>{t('版本控制','Git')}</button>
 </div></Modal>
}

function SettingsPanel({a}){
 const [providerView,connectionView]=state('list')
 const k=a.panel,close=()=>nav('')
 effect(()=>{
  if(['models','agents'].includes(k))send('desktop_profiles')
 },[k])
 const row=(name,sub,body)=><div className="flex row"><div className="grow">{name}{sub&&<small className="block">{sub}</small>}</div>{body}</div>
 const sw=(key,name,sub)=>row(name,sub,<input className="switch" type="checkbox" aria-label={name} checked={key==='auto_title'?!!a.prefs[key]:a.prefs[key]!==false} onChange={e=>{pref({[key]:e.target.checked});if(key==='suggestions')send('desktop_suggestions',{enabled:e.target.checked});if(key==='auto_title')send('desktop_auto_title',{enabled:e.target.checked})}}/>)
 const sec=sections.find(s=>s[0]===k)
 return <Modal close={close} cls="settings"><div className="settingsnav scroll"><h2>{t('设置','Settings')}</h2>{sections.map(([key,I,zh,en]:any)=><button key={key} onClick={()=>{connectionView("list");nav(key)}} className={key===k?'active':''}><I/>{t(zh,en)}</button>)}</div>
 <section className="grow col"><div className="flex"><Icon i={ChevronLeft} label={t('返回','Back')} click={()=>k==='models'&&providerView!=='list'?connectionView('list'):k==='general'?close():nav('general')}/><h2 className="grow">{sec?t(sec[2],sec[3]):''}</h2>{k==='usage'&&<Icon i={RefreshCw} label={t('刷新','Refresh')} click={()=>set({reloadUsage:Date.now()})}/>}<Icon i={X} label={t('关闭','Close')} click={close}/></div><div className="settingsbody scroll" key={k}>
 {k==='general'&&<>
 <h3>{t('外观','Appearance')}</h3><div className="card">{row(t('外观','Theme'),t('选择应用的明暗外观','Choose a color scheme'),<Tabs pairs={[[false,<><Sun/>{t('浅色','Light')}</>],[true,<><Moon/>{t('深色','Dark')}</>],['auto',<><Monitor/>{t('跟随系统','System')}</>]]} value={a.prefs.dark??'auto'} change={dark=>pref({dark})}/>)}
 {row(t('语言','Language'),t('选择界面显示语言','Choose the interface language'),<Tabs pairs={[['en',t('英文','English')],['zh',t('简体中文','Simplified Chinese')]]} value={a.prefs.language||'zh'} change={language=>pref({language})}/>)}
 {sw('motion',t('界面动画','Interface animations'),t('为项目、会话、分栏和弹窗添加过渡动画','Animate projects, chats, panes and dialogs'))}
 {row(t('字体大小','Font size'),'11–24 px',<FontSize a={a}/>)}</div>
 <h3>{t('对话','Conversation')}</h3><div className="card">
 {row(t('思考与工具调用','Reasoning and tools'),
  {compact:t('只显示进度和耗时。','Show progress and elapsed time.'),standard:t('实时预览一行思考内容，完成后收起。','Preview one line while thinking, then collapse.'),detailed:t('展开思考内容和工具输出。','Expand reasoning and tool output.')}[activityMode(a.prefs.activityMode)],
  <select aria-label={t('思考与工具调用','Reasoning and tools')} className="activityMode" value={activityMode(a.prefs.activityMode)} onChange={e=>pref({activityMode:e.target.value})}>
   <option value="compact">{t('精简','Compact')}</option>
   <option value="standard">{t('标准','Standard')}</option>
   <option value="detailed">{t('详细','Detailed')}</option>
  </select>)}
 {sw('typing',t('逐字显示回答','Stream text'),'')}{sw('suggestions',t('下一步建议','Next steps'),t('根据近期对话提供可编辑的建议，不自动发送。','Use recent conversation to suggest drafts. Nothing is sent automatically.'))}{sw('auto_title',t('AI 自动命名','AI chat titles'),t('使用当前模型读取近期对话。手动命名的标题会保留。','Uses recent messages with the current model. Manual titles are preserved.'))}<Effort a={a}/></div>
 <h3>{t('任务进行时的新消息','New messages during a task')}</h3>
 <div className="card deliverySettings">
  {row(t('普通对话','Chat'),t('当前回复完成后处理新消息。','Process new messages after the current reply.'),
   <select aria-label={t('对话消息顺序','Chat message order')} value={a.prefs.chatDelivery||'default'} onChange={e=>pref({chatDelivery:e.target.value})}>
    <option value="default">{t('按发送顺序','In order sent')}</option>
    <option value="next">{t('优先于普通消息','Before regular messages')}</option>
   </select>)}
  {row(t('自主研究','Research'),t('选择新消息是否用于正在进行的研究。','Choose whether to apply new messages to the active research task.'),
   <select aria-label={t('研究期间的新消息','Messages during research')} value={a.prefs.researchDelivery||'default'} onChange={e=>pref({researchDelivery:e.target.value})}>
    <option value="default">{t('补充当前研究','Steer current research')}</option>
    <option value="queue">{t('研究结束后按顺序处理','Queue until research ends')}</option>
    <option value="next">{t('研究结束后优先处理','Prioritize after research')}</option>
   </select>)}
 </div>
 <ExecutionSettings key={JSON.stringify([a.cwd,a.sid])} a={a} t={t} send={send}/>
 <small>oggi　3.3.0</small></>}
 {k==='usage'&&<Usage a={a}/>}{k==='models'&&<Connections a={a} t={t} send={send} pref={pref} nav={nav} changeView={connectionView} screen={providerView}/>}{k==='tools'&&<Extensions a={a}/>}
 {k==='genomes'&&<Genomes a={a}/>}
 {k==='instructions'&&<InstructionEditor a={a}/>}
 {k==='agents'&&<RuntimeSettings key={JSON.stringify([a.cwd,a.sid])} a={a} t={t} send={send} multi={<Agents a={a}/>}/>}
 {k==='keys'&&<ShortcutSettings a={a} t={t} pref={pref}/>}
 </div></section></Modal>
}

class Recovery extends React.Component<any,any>{
 state={failed:false}
 static getDerivedStateFromError(){return {failed:true}}
 render(){return this.state.failed?<div className="recovery"><b>{t('页面未能显示','Could not display this page')}</b><button onClick={()=>{set({page:'chat',popup:'',panel:'',search:false,picker:null});this.setState({failed:false})}}>{t('恢复对话','Restore chat')}</button></div>:this.props.children}
}
createRoot(document.querySelector('#root')).render(<Recovery><App/></Recovery>)
