import {Research,ResearchProgress} from './Research'
import {handlePipelineEvent} from './ResearchPipeline'
import {ShortcutSettings,shortcutAction} from './Shortcuts'
import {ProjectGoals,RuntimeSettings} from './RuntimeSettings'
import {Connections} from "./Connections"
import {ArrowUpRight,FlaskConical,Zap,RotateCcw,ChevronsUpDown,ChevronsDownUp,HardDrive,Leaf,Sparkles} from "lucide-react"
import React,{useEffect as effect,useState as state,useRef as ref,useMemo as memo} from 'react'
import {createRoot} from 'react-dom/client'
import {RichText,NextSteps,copyText} from './RichText'
import {PanelLeft,SquarePen,Search,History,FolderPlus,Settings,Settings2,Folder,FolderOpen,ChevronLeft,ChevronDown,ChevronRight,ChevronUp,Check,Circle,CircleCheck,Ellipsis,Copy,Trash2,Archive,Plus,ArrowUp,Square,X,Sun,Moon,Monitor,ChartColumn,Server,Box,Database,FileText,GitBranch,Terminal as TerminalIcon,Workflow,Users,Target,Clock,Plug,File,FilePlus2,Undo2,Upload,Download,RefreshCw,AlignLeft,Save,PanelRight,FolderTree,Info,Globe,BookOpen,Play,ArrowRight,Pencil,Braces,SlidersHorizontal,MessageSquare,Command} from 'lucide-react'
import {ReactFlow,Controls,Background,MarkerType,ReactFlowProvider,useReactFlow,useNodesInitialized,useViewportStore,Handle,Position} from '@xyflow/react'
import * as dagre from '@dagrejs/dagre'
import {createPortal} from 'react-dom'
import {Actions} from 'flexlayout-react'
import {Dock} from './workbench/model.mjs'
import {registerViews} from './workbench/registry'
import {ContextMeter,contextUsage,budget} from './components/ContextMeter'
import {FileTree,TreePicker} from './components/FileTree'
import {launch,receiveTerminal} from './views/Terminal'
import '@xyflow/react/dist/style.css'
import '@xterm/xterm/css/xterm.css'
import './ui.css'
import {flowLabels,statusText} from './workbench/language'
import {Workbench} from './workbench/Workbench'
const api=window.oggi,send=api.send,call=api.call,mac=api.platform==='darwin'
const file=(s='')=>s.split(/[\\/]/).pop()||s
const num=(n)=>n==null?'—':n.toLocaleString('en-US')
const short=(n)=>n==null?'—':new Intl.NumberFormat('en',{notation:'compact',maximumFractionDigits:1}).format(n)
let store:any={page:'chat',panel:'',prefs:{},q:{},stream:[],threads:[],projects:[],info:{},s:{},gen:{},plugins:{},design:{},boards:{},drafts:{},activity:[],ready:false}
let notify,unsub,counter=0,requests={},afterPick,timeout
const typedAnswers=new Set<string>()
function AnswerBody({a,r,i}){
 const key=a.sid+':'+r.turn+':'+i
 const [animate]=state(()=>!r.notice&&r.role==='agent'&&r.turn>0&&!r.streaming&&!r.wasStreaming&&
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
 if(path===store.cwd&&id===store.sid){set({page:'chat',panel:'',search:false,menu:''});return}
 if(store.busy||store.designBusy||store.s.run_status==='running'){
  err(t('当前任务结束后可切换对话。','Wait for the current task to finish before switching chats.'));return
 }
 set({page:'chat',panel:'',popup:'',search:false,menu:'',hello:id==='new'?greeting():store.hello})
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
 const {sid,researchDrafts}=store
 if(!sid)return
 const text=question.replace(/^\/research(?:\s+|$)/,'').trim()
 const previous=researchDrafts?.[sid]
 set({popup:'',menu:'',researchChat:sid,researchDrafts:{...researchDrafts,
   [sid]:{...previous,...(text?{question:text}:{})}}})
}
const chatRef=/^oggi:\/\/chat\/([a-f0-9]{32})\/?$/i
function visitChat(value){
 const match=chatRef.exec(value.trim())
 if(!match)return false
 const target=store.threads?.find(row=>row.id===match[1]&&row.area==='active')
 if(!target)err(t('本机找不到这段对话，请检查项目和归档。','Chat not found in recent projects. Check the archive.'))
 else if(store.busy||store.designBusy)err(t('任务结束后可打开对话。','Wait for the current task to finish.'))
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
  copyItem(t('复制链接地址','Copy link address'),url),
  url&&{label:t('打开链接','Open link'),icon:ArrowUpRight,run:()=>visitChat(url)||call('external',url)},
  copyItem(t('复制选中文字','Copy selection'),selection),
  copyItem(t('复制消息','Copy message'),text),
  copyItem(t('复制 Markdown','Copy Markdown'),row.text),
  {label:t('引用到输入框','Quote in chat'),icon:MessageSquare,run:()=>{
    const current=store.drafts[store.sid]||''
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
function ask(message,delivery=''){
 if(visitChat(message))return
 if(['/plan','/plan off'].includes(message.trim()))return planMode(message.trim()==='/plan')
 if(['/compact','压缩上下文','立即压缩上下文'].includes(message.trim())){set({popup:'meter'});send('desktop_compact',{session:store.sid});return}
 if(message.trim()==='/research')return set({researchMode:store.sid})
 if(!message.trim())return
 if(message==='/new')return openChat()
 if(message==='/resume')return set({search:true})
 if(['/api','/model','/effort'].includes(message))return nav('models')
 if(message==='/usage')return nav('usage')
 if(message==='/tools'){set({toolsTab:'catalog'});nav('tools');return}
 if(message==='/init'||message==='/instructions')return nav('instructions')
 if(message==='/workspace')return browse(store.cwd,p=>openChat(p),'folder')
 set({page:'chat',panel:'',popup:'',menu:''})
 send('submit_user_turn',{message,delivery})
}
function draft(text){set({drafts:{...store.drafts,[store.sid]:text}})}
function compose(text){draft([store.drafts[store.sid],text].filter(Boolean).join('\n'));set({page:'chat',panel:'',popup:''})}
function browse(path,cb,mode='file'){afterPick=cb;set({picker:{mode,path}})}
const level=k=>({off:t('关闭','Off'),none:t('无','None'),minimal:t('最低','Minimal'),default:t('默认','Default'),low:t('低','Low'),medium:t('中','Medium'),high:t('高','High'),xhigh:t('极高','Extra high'),max:t('最高','Max')})[k]||k
function receive({event_type:k,payload:p}){
 const a=store,turn=p.turn_id||0
 if(k==='state_snapshot'){
  const cwd=p.session.workspace,sid=p.session.session_id,projects=[cwd,...a.projects.filter(x=>x!==cwd)].slice(0,20)
  p.commands=p.commands?.map(c=>c.name==='discover'?{...c,description:t('独立选题与查新 · 可用 --through 限定年份','Discover questions · use --through for a year cutoff')}:c.name==='web'?{...c,description:t('联网检索公开网页和论文','Search the web and literature')}:c.name==='compact'?{...c,description:t('压缩上下文，保留原始聊天记录','Compact context locally')}:c.name==='login'?{...c,description:t('登录 ChatGPT','Sign in to ChatGPT')}:c)
  if(cwd!==a.cwd||sid!==a.sid){
   afterPick=null
   set({picker:null,text:null,contextMenu:null,menu:'',popup:'',report:null,liveResearch:null})
   if(cwd!==a.cwd)dock?.projectChanged(cwd)
  }
  set({s:p,cwd,sid,projects,ready:true,steps:p.planbox?.items||[],...(cwd!==a.cwd||sid!==a.sid?{runtime:null,projectGoal:null,conversationInbox:null,runtimeCursor:0,runtimeEvents:[],runtimeUnread:0}:{})})
  if(!a.ready)set({booted:true,stream:[],checkChoices:[],nextSteps:[],design:{},popup:'',researchMode:null,queued:0})
  if(cwd!==a.cwd||sid!==a.sid||!a.ready){pref({folder:cwd,projects});send('desktop_history',{paths:projects})}
  if(sid!==a.sid||a.s.active_model_profile_id!==p.active_model_profile_id||a.s.thinking_effort!==p.thinking_effort){if(p.thinking_effort||p.active_model_profile_id?.startsWith('chatgpt/'))info('effort_levels')}
  if(!a.ready||sid!==a.sid||cwd!==a.cwd||a.s.active_model_profile_id!==p.active_model_profile_id)info('context')
  if(!a.ready||sid!==a.sid||cwd!==a.cwd){info('research');if(a.sid&&a.sid!==sid)set({picks:[],researchDraftOpen:''})}
 }
 if(k==='desktop_runtime'){
  if(p.session!==a.sid||p.workspace&&p.workspace!==a.cwd)return
  if(p.error)err(p.error)
  else if(p.action?.startsWith('inbox_'))set({conversationInbox:p})
  else set({runtime:p,runtimeUnread:p.unread,projectGoal:p.goals?.find(g=>['active','blocked','reviewing'].includes(g.status))||null})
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
 if(k==='transcript_reset')set({checkChoices:[],nextSteps:[],stream:[],design:{},popup:'',steps:[],researchMode:null,queued:0})
 if(k==='turn_started')set({checkChoices:[],nextSteps:[],stage:null,busy:true,begin:Date.now()})
 if(k==='progress_delta')set({stage:{...p,start:Date.now()}})
 if(k==='turn_completed'){set({busy:false,stage:null,queued:0,stream:a.stream.map(x=>x.turn===turn&&x.streaming?{...x,streaming:false}:x)});refresh();info('context');if(dock?.model.getNodeById('trajectory')?.isVisible())info('trajectory');if(dock?.model.getNodeById('research')||a.researchChat)info('research');if(['agents','goals'].includes(a.panel))send('desktop_runtime',{action:'get',session:a.sid,workspace:a.cwd,agent_id:a.runtime?.selected_agent||''})}
 if(k==='queued_input_update')set({queued:p.count,queuedItems:p.items||[]})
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
  if(id)set({info:{...a.info,[id]:p}})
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
 if(k==='desktop_tbtools'){if(p.error)err(p.error);else set({plugins:p});set({pluginBusy:false})}
 if(k==='settings_finished')send('refresh_state')
 if(k==='settings_notice'&&!p.text.startsWith('Thinking effort:'))err(p.text)
 if(k==='error'||k==='answer_reset')set({nextSteps:[]})
 if(k==='offline')set({ready:false,booted:true,busy:false,compacting:false,stage:null,queued:0,stream:a.stream.map(row=>row.streaming?{...row,streaming:false}:row.status==='running'?{...row,status:'cancelled',ms:Date.now()-row.start}:row)})
 if(k==='api_error')set({connectionError:{message:p.message}})
 if(['desktop_error','error','api_error','profile_error'].includes(k)){err(p.message||p.text||p.error);set({pluginBusy:false})}
 if(k==='terminal')receiveTerminal(p)
 if(k==='answer_reset')set({stream:a.stream.filter(x=>!(x.turn===turn&&x.streaming))})
 if(['answer_delta','transcript_delta','markdown_document','thinking_end','thinking_delta','execution_detail'].includes(k)){
  const rows=a.stream.slice(),msg={...(p.item||p)}
  if(msg.role==='user'&&msg.text?.startsWith('/workflow ')&&msg.text.includes('\n{')){
   try{const [head,...body]=msg.text.split('\n');const parsed=JSON.parse(body.join('\n'));const list=parsed.nodes?.map(x=>x.title)||parsed.tbtools_plugins
   if(list)msg.text=[head.slice(10),parsed.goal,list.join(' → ')].filter(Boolean).join('\n')}catch{}
  }
  if(msg.text==='New conversation'||msg.text?.startsWith('Resumed · '))return
  if(['answer_delta','transcript_delta','markdown_document'].includes(k)){
   const index=rows.findIndex(x=>x.turn===turn&&x.streaming)
   const live=k==='answer_delta',role=msg.role||'agent'
   const row={role,text:(live&&index>=0?rows[index].text:'')+(msg.text||''),streaming:live,wasStreaming:live||index>=0,notice:msg.item_type==='notice',turn}
   if(role==='user'&&rows.at(-1)?.role==='user'&&rows.at(-1).text===row.text)return
   if(index>=0&&role==='agent')rows[index]=row;else rows.push(row)
  }else{
   const thinking=k==='thinking_delta'||k==='thinking_end'
   const key=thinking?'thought:'+p.id:turn+':'+(p.id||k)
   const i=rows.findIndex(x=>x.key===key),old=rows[i]
   const text=thinking?(k==='thinking_end'?p.text:(old?.text||'')+(p.text||p.delta||'')):
    [p.output,p.error].filter(Boolean).join('\n')
   if(thinking&&!text?.trim())return
   const row={key,role:'detail',kind:thinking?'thinking':k,title:p.title||p.message,text,turn,
    model:p.model,summary:p.summary,status:k==='thinking_delta'?'running':p.status,ms:p.elapsed_ms,
    truncated:p.truncated,start:old?.start??Date.now()}
   if(i<0)rows.push(row);else rows[i]=row
  }
  set({stream:rows,...(msg.role==='user'?{}:{stage:null})})
 }
}
function setup(){
 document.addEventListener('oggi-open-chat',(e:CustomEvent)=>visitChat(e.detail))
 api.on(receive)
 call('start').then(({cwd,home,prefs,catalog})=>{
  const projects=Array.from(new Set([cwd,...(prefs.projects||[])]))
  set({cwd,home,prefs,catalog,projects,hello:greeting(),tab:prefs.section||'projects'})
  send('desktop_history',{paths:projects});send('desktop_poll',{after:0});info('context')
  setInterval(()=>{if(store.ready)send('desktop_poll',{after:store.runtimeCursor||0,session:store.sid,workspace:store.cwd})},3500)
 })
}
function Icon({i:I,label,click,disabled=false,cls=''}){
 return <button className={'icon '+cls} aria-label={label} title={label} disabled={disabled} onClick={click}><I/></button>
}
function Tabs({pairs,value,change}){
 return <div className="tabs">{pairs.map(([k,name])=><button key={String(k)} aria-pressed={value===k} className={value===k?'on':''} onClick={()=>change(k)}>{name}</button>)}</div>
}
function Modal({children,close,cls=''}){
 return <div className="veil" onMouseDown={e=>{if(e.target===e.currentTarget)close()}}><section className={'modal '+cls} role="dialog">{children}</section></div>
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
 const item=(k,I,name,action)=> <button className={'nav '+(a.page===k&&!a.panel?'active':'')} onClick={action}><I/>{name}</button>
 function row(r){
 const key=r.path+r.id,editing=key===edit
 return <div className={'thread '+(a.sid===r.id&&r.path===a.cwd?'active':'')} key={key} onContextMenu={e=>showMenu(e,[
  chatLink(r.id),copyItem(t('复制对话标题','Copy title'),r.title),
  {label:t('重命名','Rename'),icon:Pencil,run:()=>{rename(key);write(r.title)}},
  {label:t('归档','Archive'),icon:Archive,run:()=>chatAction(r,'archive')}
 ])}>
 {editing?<form onSubmit={e=>{e.preventDefault();if(title.trim())chatAction(r,'rename',title);rename('')}}><input autoFocus value={title} onChange={e=>write(e.target.value)} onKeyDown={e=>{if(e.key==='Escape')rename('')}}/><button><Check/></button></form>:<>
 <Icon i={r.completed?CircleCheck:Circle} label={r.completed?t('重新打开','Reopen'):t('标记完成','Mark done')} click={()=>chatAction(r,r.completed?'reopen':'complete')} cls="status"/>
 <button className="clip grow" onClick={()=>openChat(r.path,r.id)}>{r.title}</button>
 <Icon i={Ellipsis} label={t('操作','Actions')} click={()=>set({menu:a.menu===key?'':key})}/></>}
 {a.menu===key&&<div className="options"><button onClick={()=>{rename(key);write(r.title);set({menu:''})}}><Pencil/>{t('重命名','Rename')}</button><button onClick={()=>chatAction(r,'archive')}><Archive/>{t('归档','Archive')}</button><button onClick={()=>chatAction(r,'trash')}><Trash2/>{t('移到回收站','Move to trash')}</button></div>}
 </div>}
 const list=a.threads.filter(r=>r.area==='active')
 return <aside>
 {item('chat',SquarePen,t('新建对话','New chat'),()=>openChat())}
 {item('auto',History,t('自动化','Automations'),()=>set({page:'auto',autoTab:a.liveResearch?.state==='running'?'research':'design',popup:''}))}
 {item('search',Search,t('搜索','Search'),()=>set({search:true}))}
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
   <div className={'flex '+(a.cwd===path?'active':'')}>
    <button className="projectToggle grow clip" title={path} aria-expanded={expanded} onClick={()=>toggleProject(path)}>
     <ChevronRight className="projectArrow"/><Folder/><span className="clip">{file(path)}</span>
    </button>
    <Icon i={Plus} label={t('新建对话','New chat')} click={()=>openChat(path)}/>
    <Icon i={Ellipsis} label={t('项目操作','Project actions')} click={()=>set({menu:a.menu===path?'':path})}/>
   </div>
   {a.menu===path&&<div className="options">
    {a.cwd===path?<button onClick={()=>nav('goals')}><Target/>{t('目标模式','Goal mode')}</button>:
     <button disabled={a.busy||a.designBusy} onClick={()=>openChat(path,chats[0]?.id||'new')}>{t('打开项目','Open project')}</button>}
    <button onClick={()=>call('show',path)}>{t('在文件管理器中显示','Reveal folder')}</button>
    <button disabled={a.cwd===path} onClick={()=>{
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
 const hits=[...(tab==='active'?a.projects.map(path=>({path,title:file(path)})):[]),...a.threads.filter(x=>x.area===tab)].filter(x=>(x.title+x.path).toLowerCase().includes(q.toLowerCase()))
 function enter(x){if(!x)return;if(tab!=='active'){chatAction(x,'restore');return}openChat(x.path,x.id||a.threads.find(r=>r.path===x.path&&r.area==='active')?.id||'new')}
 effect(()=>{(a.searchDoc||document).getElementById('hit'+index)?.scrollIntoView({block:'nearest'})},[index])
 return <Modal cls="finder" close={()=>set({search:false})}><div className="flex"><Search/><input autoFocus className="grow bare" placeholder={t('搜索会话或项目','Search chats and projects')} value={q} onChange={e=>{Q(e.target.value);I(0)}} onKeyDown={e=>{if(e.key==='ArrowDown')I(Math.max(0,Math.min(hits.length-1,index+1)));if(e.key==='ArrowUp')I(Math.max(0,index-1));if(e.key==='Enter')enter(hits[index])}}/><button onClick={()=>set({search:false})}>{t('关闭','Close')}</button></div>
 <Tabs value={tab} change={k=>{T(k);I(0)}} pairs={[['active',t('全部','All')],['archive',t('已归档','Archived')],['trash',t('回收站','Trash')]]}/>
 <div className="scroll grow">{hits.map((x,i)=><div className="flex" key={i}><button id={'hit'+i} className={'grow result '+(index===i?'active':'')} onClick={()=>enter(x)}>{x.id?<MessageSquare/>:<Folder/>}<span className="clip grow">{x.title}</span><small className="clip">{x.path.replace(a.home,'~')}</small>{tab!=='active'?t('还原','Restore'):'↵'}</button>{tab==='archive'&&<Icon i={Trash2} label={t('删除','Delete')} click={()=>chatAction(x,'trash')}/>}</div>)}</div>
 <small>↑ ↓ {t('选择','Select')}　 ↵ {t('打开','Open')}　 ⎋ {t('关闭','Close')}</small></Modal>
}
function Picker({a}){
 const close=()=>{afterPick=null;set({picker:null})}
 return <Modal cls="finder" close={close}><TreePicker a={a} t={t} close={close} select={x=>{const accept=afterPick;close();accept?.(x)}}/></Modal>
}
function Duration({start,ms,running}){
 const [now,Now]=state(Date.now())
 effect(()=>{
  if(!running)return
  const timer=setInterval(()=>Now(Date.now()),1000)
  return ()=>clearInterval(timer)
 },[running])
 if(!running&&ms==null)return null
 const value=Math.max(0,running?now-start:ms)
 return <span className="duration">{running?Math.floor(value/1000):(value/1000).toFixed(1)}{t(' 秒',' s')}</span>
}
function ActivityRow({row}){
 const [toggle,Toggle]=state<boolean|null>(null)
 const body=ref(null),follow=ref(true)
 const hasText=!!row.text?.trim(),running=row.status==='running'
 const thinking=row.kind==='thinking'
 const expanded=hasText&&(toggle??(thinking&&running))
 const status=({running:t('运行中','Running'),failed:t('失败','Failed'),cancelled:t('已取消','Cancelled'),blocked:t('受阻','Blocked'),completed:t('完成','Done')})[row.status]||row.status
 effect(()=>{
  if(expanded&&body.current&&follow.current&&thinking&&running)body.current.scrollTop=body.current.scrollHeight
 },[expanded,row.text,running])
 const title=thinking?(running?t('思考中','Thinking'):row.summary?t('思考摘要','Reasoning summary'):t('思考内容','Thinking')):row.title
 if(!title&&!hasText)return null
 const label=<>
  {hasText&&<ChevronRight className={expanded?'down':''}/>}
  <span className={running?'pulse':''}>{title||t('工具输出','Output')}</span>
  {thinking&&row.model&&<small className="clip" title={row.model}>{row.model}</small>}
  {(!thinking||!['running','completed'].includes(row.status))&&<small>{status}</small>}
  <Duration start={row.start} ms={row.ms} running={running}/>
 </>
 return <div className={'activity '+(thinking?'thought':'toolDetail')}>
  {hasText?<button className="activityHead" aria-expanded={expanded} onClick={()=>Toggle(!expanded)}>{label}</button>:
   <div className="activityHead" role="status">{label}</div>}
  {expanded&&<pre className="scroll" ref={body} onScroll={e=>{const el=e.currentTarget;follow.current=el.scrollHeight-el.scrollTop-el.clientHeight<40}}>{row.text}{row.truncated&&t('\n（内容过长，已截断）','\n(Truncated)')}</pre>}
 </div>
}
function Pending({a}){
 const stage=a.stage
 const waiting=stage?.phase==='waiting'&&stage.message?.startsWith('Waiting for ')
 const label=a.compacting?t('正在压缩上下文…','Compacting…'):waiting?
  t('正在等待 ','Waiting for ')+stage.message.slice(12).replace(/(?:…|\.\.\.)$/,'')+'…':
  stage?.message||t('处理中…','Working…')
 return <div className="activityHead pendingLine" role="status"><span className="pulse">{label}</span>
  <Duration start={stage?.start||a.begin} running={true} ms={null}/>
  {!!a.queued&&<small>{t('排队中 ','Queued ')}{a.queued}</small>}
 </div>
}

function Chat({a}){
 const researchBusy=a.busy&&a.liveResearch&&a.liveResearch.session===a.sid&&a.liveResearch.state==='running'
 const d=a.drafts[a.sid]||'', box=ref(null),feed=ref(null),pinned=ref(true)
 const entries=a.stream,effort=a.s.thinking_effort
 const hasActivity=entries.some(x=>x.status==='running'||x.streaming)
 const pending=a.busy&&(a.compacting||(!hasActivity&&(a.stage||entries.at(-1)?.role!=='agent')))
 effect(()=>{box.current?.focus()},[a.sid])
 effect(()=>{if(d.startsWith('@')&&!a.skills&&!a.skillBusy)skillAction()},[d.startsWith('@')])
 effect(()=>{if(!box.current)return;box.current.style.height='auto';box.current.style.height=Math.min(160,Math.max(43,box.current.scrollHeight))+'px'},[d])
 effect(()=>{if(feed.current&&pinned.current)feed.current.scrollTop=feed.current.scrollHeight},[entries,a.stage])
 const greet=[t('你好，今天想研究什么？','Hello. What would you like to explore?'),t('今天，想从哪个问题开始？','What question shall we start with today?'),t('欢迎回来，今天有什么新想法？','Welcome back. What’s on your mind?'),t('有了新发现？一起看看。','Found something interesting? Let’s take a look.'),t('先从一个小问题开始吧。','Let’s start with one small question.'),t('今天的数据里，藏着什么线索？','What clues are in today’s data?')]
 const [delivery,Delivery]=state('default')
 effect(()=>{if(!a.busy)Delivery('default')},[a.busy])
 const sendNow=()=>{if(!a.ready||!d.trim()||store.drafts[a.sid]!==d)return
  if(chatRef.test(d.trim())){draft('');visitChat(d);return}
  if(['/plan','/plan off'].includes(d.trim())){
   if(a.busy)return
   set({researchMode:null});draft('');ask(d);return
  }
  if(/^\s*\/discover(?:\s|$)/i.test(d)){
   if(a.busy)return
   set({researchMode:null,popup:''});draft('');pinned.current=true
   if(a.picks?.length){send('desktop_agents',{models:a.picks,message:d.trim()});set({picks:[]})}
   else ask(d.trim())
   return
  }
  if(a.researchMode===a.sid&&!a.busy&&!/^[@$]/.test(d)){
   set({researchMode:null});draft('');pinned.current=true
   const message=/^\/research\b/.test(d)?d:'/research '+d
   if(a.picks?.length){send('desktop_agents',{models:a.picks,message});set({picks:[]})}
   else ask(message)
   return
  }
  if(!researchBusy&&a.picks?.length&&!/^[@$/]/.test(d)){
   if(a.busy)return
   send('desktop_agents',{models:a.picks,message:d});draft('');set({picks:[]});return
  }
  draft('');pinned.current=true;ask(d,a.busy?delivery:'')}
 const meterButton=ref<HTMLButtonElement>(null)
 const {total:tokens,limit}=contextUsage(a)
 const skillNames=a.skills?.map(x=>x.name)||a.info.context?.skills||[]
 const selectedSkill=(a.skills||[]).find(x=>d.startsWith('@'+x.name+' '))
 const shortcuts=(selectedSkill?.choices||[]).filter(x=>x.toLowerCase().startsWith(d.slice(selectedSkill.name.length+2).toLowerCase())&&d!=='@'+selectedSkill.name+' '+x)
 const matchingSkills=/^[@$][\w.-]*$/.test(d)?skillNames.filter(n=>n.toLowerCase().startsWith(d.slice(1).toLowerCase())&&n!==d.slice(1)):[]
 const planCommand=a.s.plan_mode?'/plan off':'/plan'
 const commands=d.startsWith('/')&&(!d.includes(' ')||planCommand.startsWith(d))?[
  {usage:planCommand,description:a.s.plan_mode?t('退出规划，保留草案','Leave planning and keep the draft'):t('进入规划模式，先拟方案，不执行分析','Plan without running the analysis'),insert_text:planCommand},
  {usage:'/discover 主题',description:t('先查文献并审核科学问题','Review the question before researching'),insert_text:'/discover '},
  {usage:'/research',description:t('自主研究与论文写作','Research and manuscript writing'),insert_text:'/research'},
  ...(a.s.commands||[]).filter(x=>x.name!=='plan'&&x.name!=='discover')].filter(x=>x.usage.startsWith(d)&&x.usage!==d):[]
 return <div className="chat">
 {entries.length?<div className="scroll grow" ref={feed} onScroll={e=>{let el=e.currentTarget;pinned.current=el.scrollHeight-el.scrollTop-el.clientHeight<75}}><div className="transcript">{entries.map((r,i)=>r.role==='compacted'?<div key={i} className="compactMark"><button onClick={()=>{info('context');set({popup:'meter'})}}>
  <AlignLeft/>{r.method==='model'?(r.automatic?t('已自动压缩上下文','Context auto-compacted'):t('上下文已压缩','Context compacted')):(r.automatic?t('已自动精简上下文','Context auto-simplified'):t('上下文已本地精简','Context simplified locally'))}<ChevronRight/></button></div>:r.role==='detail'?<ActivityRow key={r.key} row={r}/>:<div key={i} className={'msg '+r.role} onContextMenu={e=>messageMenu(e,r)}>
 <div className="messageBody"><AnswerBody a={a} r={r} i={i}/></div>
 <Icon i={Copy} label={t('复制','Copy')} click={()=>copyText(r.text,a.prefs.language)}/></div>)}{pending&&<Pending a={a}/>}</div></div>:<div key={a.hello} className="welcome">{greet[a.hello]}</div>}
 {a.checkChoices?.length&&!a.busy&&!d&&!a.popup?
  <div className="serverChecks"><div className="flex"><small className="grow">{a.s.plan_mode?t('退出规划后可执行只读检查','Exit plan mode to run a check'):t('本机只读检查 · 点击执行','Local read-only checks · Click to run')}</small>
   <Icon i={X} label={t('关闭','Close')} click={()=>set({checkChoices:[]})}/></div>
   {a.s.plan_mode?<button className="outline" onClick={()=>planMode(false)}>{t('退出规划','Exit plan mode')}</button>:
   <div className="scroll flex wrap">{a.checkChoices.map(x=><button key={x.message} onClick={()=>ask(x.message)}><Server/>{x.target} · {x.action}</button>)}</div>}
  </div>:<NextSteps a={a} t={t} accept={value=>{draft(value);box.current?.focus()}} resume={openChat}/>}
 <div className="composer">
 {a.liveResearch&&a.liveResearch.session===a.sid&&a.liveResearch.workspace===a.cwd&&<button className="researchLink" title={a.liveResearch.stage} onClick={()=>set({page:'auto',autoTab:'research',popup:''})}>
  <FlaskConical/><span className="clip grow">{t('自主研究','Research')} · {t('第 ','Round ')}{a.liveResearch.round}{t(' 轮','')} · {a.liveResearch.stage}</span><ChevronRight/></button>}
 {!!a.sid&&a.researchMode===a.sid&&<div className="flex researchPrompt"><FlaskConical/><b>{t('自主研究','Research')}</b><small className="grow">{t('默认 3 轮 · 可指定联网检索、期刊和参考论文','3 rounds · Specify public search, journal and references')}</small>
   <button onClick={()=>openResearch(d)}>{t('材料与模型','Sources and models')}<ChevronRight/></button>
   <button onClick={()=>openResearchFlow('')}><Workflow/>{t('流程与技能','Flow & skills')}</button>
   <Icon i={X} label={t('退出自主研究模式','Exit research mode')} click={()=>set({researchMode:null})}/></div>}
 {!!(a.queued&&a.queuedItems?.length)&&<small className="block" role="status">{t('等待处理','Waiting')} · {a.queuedItems.map(x=>(x.priority?t('优先 ','Next '):'')+'#'+x.id).join(' · ')}</small>}
 {a.popup==='meter'&&<ContextMeter {...{a,t,pref,send,info}} anchor={meterButton.current}/>}

 {a.picks?.length>0&&<div className="flex wrap chosen"><Users/>{a.picks.map(x=><span key={x.id+x.model}>{x.label} · {x.model||'Codex'}</span>)}<Icon i={X} label={t('取消多模型','Clear models')} click={()=>set({picks:[]})}/></div>}
 {shortcuts.length>0&&<div className="scroll skillShortcuts"><small>{t('本机快捷操作 · 发送后执行','Local checks · Send to run')}</small>
  <div className="flex wrap">{shortcuts.map(x=><button key={x} onClick={()=>{draft('@'+selectedSkill.name+' '+x);box.current.focus()}}>{x}</button>)}</div></div>}
 {matchingSkills.length>0&&<div className="scroll suggestions">{matchingSkills.map(name=><button key={name} onClick={()=>chooseSkill(name)}><FileText/>@{name}</button>)}</div>}
 {commands?.length>0&&<div className="scroll suggestions">{commands.map(x=><button key={x.usage} onClick={()=>{if(x.insert_text==='/research'){draft('');set({researchMode:a.sid});box.current.focus()}else{draft(x.insert_text);box.current.focus()}}}><code>{x.usage}</code><small>{x.description}</small></button>)}</div>}
 <textarea ref={box} rows={1} value={d} placeholder={researchBusy?t('补充要求，或输入暂停研究、停止研究','Add instructions, pause or stop research'):a.researchMode===a.sid?t('说明研究方向、目标期刊或参考论文','Describe a topic, target journal or references'):a.s.plan_mode?t('规划模式，输入 /plan off 退出','Planning mode · Type /plan off to exit'):t('描述任务，输入 / 查看命令','Describe your task or type / for commands')} onChange={e=>draft(e.target.value)} onKeyDown={e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.nativeEvent.isComposing){e.preventDefault();sendNow()}}}/>
 <div className="flex toolbar">
 <Icon i={Plus} label={t('添加','Add')} click={()=>set({popup:a.popup==='add'?'':'add'})}/>
 {a.popup==='add'&&<div className="pop composerActions">
  <button onClick={()=>{set({popup:''});browse(a.cwd,path=>draft(d+' "'+path+'"'))}}><FilePlus2/>{t('添加文件','Attach file')}</button>
  <button disabled={!a.ready} onClick={()=>{set({popup:'skillPicker'});skillAction()}}><Plug/>{t('使用技能','Use skill')}</button>
  <button disabled={!a.ready} onClick={()=>{set({popup:'',researchMode:a.sid});box.current?.focus()}}><FlaskConical/>{t('自主研究','Research')}</button>
 </div>}
 {a.popup==='skillPicker'&&<div className="pop composerActions skillPicker">
  <div className="scroll">{(a.skills||[]).map(x=><button className="break" key={x.name} title={x.description} onClick={()=>chooseSkill(x.name)}>{x.local?<Server/>:<FileText/>}{x.name}</button>)}</div>
  <hr/><button onClick={()=>{set({openSkills:true,toolsTab:'skills'});nav('tools')}}><Plus/>{t('安装和管理技能','Install and manage skills')}</button>
 </div>}
 <button className="clip" title={a.cwd} onClick={()=>browse(a.cwd,path=>openChat(path),'folder')}><Folder/>{file(a.cwd)}</button>
 <button className={'icon goalToggle'+(a.projectGoal?' active':'')} title={t('目标模式','Goal mode')} aria-label={t('目标模式','Goal mode')} onClick={()=>nav('goals')}>
  <Target/>{a.projectGoal&&<span>{a.projectGoal.status==='blocked'?t('已达上限','Limit reached'):a.projectGoal.status==='reviewing'?t('验收中','Reviewing'):t('目标模式','Goal mode')+' · '+a.projectGoal.turns+'/'+(a.projectGoal.turn_limit??'∞')}</span>}
 </button>
 <div className="grow"/>
 <button ref={meterButton} title={t('上下文','Context')} aria-label={t('上下文','Context')} onClick={()=>{info('context');set({popup:a.popup==='meter'?'':'meter'})}}><svg width="17" height="17" viewBox="0 0 20 20"><circle cx="10" cy="10" r="7" fill="none" stroke="currentColor" strokeWidth="3" opacity=".28"/>{limit?<circle cx="10" cy="10" r="7" fill="none" stroke="currentColor" strokeWidth="3" transform="rotate(-90 10 10)" pathLength="100" strokeDasharray={Math.min(100,100*tokens/limit)+' 100'}/>:<circle cx="10" cy="10" r="2" fill="currentColor"/>}</svg></button>
 <div className="effortHost">
 {a.popup==='effort'&&<div className="pop effortCard"><Effort a={a} chat/></div>}
 <button title={a.s.model_label} className={'modelButton '+(a.popup==='effort'?'active':'')} onClick={()=>set({popup:a.popup==='effort'?'':'effort'})}><span className="clip">{a.s.model_label?.endsWith('unconfigured')?t('配置模型','Set model'):a.s.model_label?.split(' · ').pop()}</span><small>{level(effort)}</small></button>
 </div>
 {a.busy&&!!d.trim()&&<><select aria-label={t('消息投递方式','Message delivery')} value={delivery} onChange={e=>Delivery(e.target.value)}>
  <option value="default">{researchBusy?t('补充当前研究','Steer this research'):t('按顺序排队','Queue')}</option>
  {researchBusy&&<option value="queue">{t('研究结束后排队','Queue after research')}</option>}
  <option value="next">{t('下一条优先处理','Process next')}</option>
 </select><Icon i={ArrowUp} label={t('投递消息','Deliver message')} click={sendNow}/></>}

 <Icon i={a.busy?Square:ArrowUp} cls="send" label={a.busy?t('停止','Stop'):t('发送','Send')} click={()=>a.busy?send('cancel_current_turn'):sendNow()} disabled={!a.busy&&(!a.ready||!d.trim())}/>
 </div></div></div>
}
function Plan({a}){
 if(!a.steps?.length)return <div className="plan col">
  <b>{t('分析计划','Plan')}</b>
  <p className="emptyPlan">{t('在对话中描述分析需求，生成的步骤和执行状态会显示在这里。','Describe your analysis in chat to see the steps and progress here.')}</p>
  <button className="outline" onClick={()=>dock.open('chat')}><MessageSquare/>{t('打开对话','Open chat')}</button>
  <button className="outline" onClick={()=>dock.open('workflow')}><Workflow/>{t('设计工作流','Design workflow')}</button>
 </div>
 return <div className="plan col"><div className="flex"><b className="grow">{t('分析计划','Plan')}</b><Icon i={X} label={t('关闭','Close')} click={()=>dock.model.doAction(Actions.deleteTab('plan'))}/></div><div className="scroll grow">{(a.steps||[]).map(x=><div className="card break" key={x.ordinal}><small>{x.ordinal} · {statusText(x.status,t)}</small><pre>{x.label}</pre></div>)}</div>
 <div className="flex wrap"><button disabled={a.busy||!a.steps?.length} onClick={()=>send('desktop_workflows',{action:'from_plan',workspace:a.cwd,session:a.sid})}><Workflow/>{t('转为工作流','Convert to workflow')}</button><button onClick={()=>ask('/check')}>{t('检查','Check')}</button><button onClick={()=>ask('/results')}>{t('结果','Results')}</button><button className="primary" disabled={!a.steps?.length||a.busy} onClick={()=>compose('/run')}>{t('准备执行','Review run')}</button></div></div>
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
      {selected?<small className="toolState">{t('使用中','In use')}</small>:<button className="outline" disabled={a.busy||!!env.error} onClick={()=>send('desktop_environment',{choice,python:env.python})}>{t('切换到此环境','Use this environment')}</button>}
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
const tbPluginFromArgs=args=>{const m=String(args||'').match(/--plugin\s+(?:"([^"]*)"|'([^']*)'|([^\s]+))/);return m?m[1]||m[2]||m[3]||'':''}
const setTbPluginArg=(args,name)=>{const a=String(args||''),m=a.match(/--plugin\s+(?:"[^"]*"|'[^']*'|[^\s]+)/),flag='--plugin '+quoteArg(name);return m?a.slice(0,m.index)+flag+a.slice(m.index+m[0].length):flag+(a.trim()?' '+a.trim():'')}

function ToolDetail({a,item,back,addTbToWorkflow,checkEnvironment}){
 const type=item.name.split(':')[1],lang=t('zh','en')
 const [args,A]=state(''),[fields,F]=state({}),[tbInputs,TbI]=state(()=>Array(item.inputs||0).fill('')),[tbOut,TbO]=state('')
 effect(()=>{A('');F({});TbI(Array(item.inputs||0).fill(''));TbO('result.tsv');set({report:null});info('tools',item.name)},[item.name,item.tbName||''])
 const report=a.report?.tool===item.name?a.report:null
 const inputs=[['manifest',t('组装清单','Manifest')],['gff-dir',t('注释目录','GFF directory')],['genome-dir',t('基因组目录','Genome folder')],...(type!=='phylogeny'?[['hmm','HMM'],['ref',t('参考蛋白（可选）','Reference proteins (optional)')]]:[]),...(type!=='family'?[['lineage',t('BUSCO 谱系','BUSCO lineage')]]:[]),['threads',t('线程数','Threads')],['output',t('输出目录','Output folder')]]
 const tbWords=['--plugin',item.tbName,...tbInputs.filter(v=>v.trim()).flatMap(v=>['--input',wsPath(a.cwd,v)]),...(tbOut.trim()?['-o',wsPath(a.cwd,tbOut)]:[])].map(quoteArg).join(' ')
 const words=type?inputs.filter(([k])=>fields[k]).map(([k])=>'--'+k+' '+quoteArg(fields[k])).join(' '):item.tbName?tbWords:args
 const prepare=append=>send('desktop_tool_prepare',{tool:item.name,args:words,append})
 const ok=item.tbName?a.plugins.available:a.info.tool_status?.available?.[item.name]
 const help=a.info.tools?.name===item.name?a.info.tools.text:''
 const label=item.tbName||item[lang]||item.title
 return <div className="col toolDetail"><div className="flex wrap"><button className="selfStart" onClick={()=>{back();set({report:null})}}><ChevronLeft/>{t('返回工具列表','Back to tools')}</button><h3 className="grow" style={{margin:0}}>{label}</h3>{ok!=null&&<small className={'toolState'+(ok===false?' bad':'')}>{ok?t('可用','Ready'):t('当前环境不可用','Unavailable')}</small>}</div>
 {ok===false&&<div className="card flex wrap"><small className="grow">{t('当前运行环境缺少所需程序或 TBtools-II 运行时。','This environment is missing a required executable or the TBtools-II runtime.')}</small><button onClick={checkEnvironment}>{t('检查运行环境','Check runtime')}</button></div>}
 {item.tbName?<><p>{t('选择工作区内的输入文件和新的输出文件名，预览确认后加入计划或工作流。','Choose workspace input files and a new output name, preview, then add to plan or workflow.')}</p>{tbInputs.map((v,i)=><label className="flex" key={i}><span className="fieldname">{t('输入文件 ','Input file ')}{i+1}</span><input className="grow" value={v} placeholder={t('工作区内文件路径','Workspace file path')} onChange={e=>{const next=[...tbInputs];next[i]=e.target.value;TbI(next)}}/><Icon i={FolderOpen} label={t('浏览','Browse')} click={()=>browse(a.cwd,path=>{const next=[...tbInputs];next[i]=wsPath(a.cwd,path);TbI(next)})}/></label>)}<label className="flex"><span className="fieldname">{t('输出文件','Output file')}</span><input className="grow" value={tbOut} placeholder="result.tsv" onChange={e=>TbO(e.target.value)}/></label><small className="break">{words}</small></>:
 type?<><p>{t('使用已有组装清单，或选择注释与基因组目录。','Use an existing manifest or both GFF and genome folders.')}</p>{inputs.map(([k,title])=><label className="flex" key={k}><span className="fieldname">{title}</span><input className="grow" value={fields[k]||''} placeholder={'--'+k} onChange={e=>{F({...fields,[k]:e.target.value});set({report:null})}}/>{k!=='threads'&&<Icon i={FolderOpen} label={t('浏览','Browse')} click={()=>browse(a.cwd,v=>{F({...fields,[k]:v});set({report:null})},k.endsWith('dir')||k==='output'?'folder':'file')}/>}</label>)}</>:
 <><p>{item['purpose_'+lang]}</p><pre className="toolHelp">{help||t('正在读取参数说明…','Loading tool help…')}</pre><textarea rows={3} value={args} placeholder={t('命令参数','Arguments')} onChange={e=>{A(e.target.value);set({report:null})}}/></>}
 <div className="flex wrap"><button className="active" onClick={()=>prepare(false)}>{t('检查并预览','Check & preview')}</button><button className="primary" disabled={!report||report.issues?.length>0} onClick={()=>prepare(true)}>{t('加入计划','Add to plan')}</button><button onClick={()=>compose(t('请根据工作区文件准备 ','Use workspace inputs to prepare ')+label+(item.tbName?'（TBtools 插件）':''))}>{t('交给 AI','Ask AI')}</button>{item.tbName&&<button disabled={!tbInputs.every(v=>v.trim())||!tbOut.trim()} onClick={()=>addTbToWorkflow(item.tbName,tbWords,label)}><Workflow/>{t('加入工作流画布','Add to canvas')}</button>}</div>
 {report&&<pre className="toolHelp">{report.command}{'\n'}{report.issues?.join('\n')}</pre>}</div>
}

function PluginPackages({a}){
 const [q,Q]=state(''),[remove,R]=state(''),[busy,B]=state(false)
 const run=(action,value='')=>{B(true);set({pluginBusy:true});send('desktop_tbtools',{action,value})}
 effect(()=>{if(!a.plugins.tools)run('list')},[])
 const rows=(a.plugins.tools||[]).filter(x=>!x.builtin&&(x.name+x.zh+x.en).toLowerCase().includes(q.toLowerCase()))
 return <div className="col">
  <div className="card col"><div className="flex wrap"><b className="grow">{t('TBtools 插件包（.plugin / .zip）','TBtools plugin packages (.plugin / .zip)')}</b><small className={'toolState'+(a.plugins.available?'':' bad')}>{a.plugins.available?t('运行环境已就绪','Host ready'):t('缺少 TBtools-II','Host missing')}</small></div>
   {a.plugins.available?<small className="break">{t('宿主 JAR：','Host JAR: ')}{a.plugins.host}</small>:<small>{t('后台调用需要 TBtools-II 与 JDK 11+。可通过环境变量 OGGI_TBTOOLS_JAR 指向 TBtools_JRE1.6.jar 后重启应用。','Headless execution requires TBtools-II and JDK 11+. Point OGGI_TBTOOLS_JAR at TBtools_JRE1.6.jar and restart if auto-detection fails.')}</small>}
   <div className="flex wrap wsActions"><button className="outline" disabled={busy||a.pluginBusy} onClick={()=>browse(a.cwd,path=>{run('install',path);Q('')})}><Plus/>{t('安装本地插件','Install plugin')}</button><button onClick={()=>{run('list');info('tool_status')}}><RefreshCw/>{t('刷新','Refresh')}</button></div></div>
  <div className="flex presetSearch"><input className="grow bare" value={q} onChange={e=>Q(e.target.value)} placeholder={t('搜索已安装的插件包','Search installed plugin packages')}/><Icon i={RefreshCw} label={t('刷新','Refresh')} click={()=>run('list')}/></div>
  <div className="card">{rows.map(x=><div className="row flex wrap" key={x.name}><Box/><div className="grow"><b>{x.name}</b><small className="block">{x[t('zh','en')]}</small></div>
   <button disabled={!x.inputs||a.busy} onClick={()=>compose(t('使用 TBtools 插件自动选择输入和保存结果。插件名为 ','Use the TBtools plugin with workspace inputs and save results. Plugin ')+x.name)}>{t('用于对话','Use in chat')}</button>
   {remove===x.name?<><button onClick={()=>R('')}>{t('取消','Cancel')}</button><button onClick={()=>{run('remove',x.name);R('')}}>{t('确认卸载','Confirm remove')}</button></>:<button disabled={busy||a.pluginBusy} onClick={()=>R(x.name)}>{t('卸载','Remove')}</button>}</div>)}
   {!rows.length&&<div className="empty">{t('暂无匹配的已安装插件包','No matching installed plugin packages')}</div>}</div>
 </div>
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

function Tools({a}){
 const tab=['catalog','packages','skills','mcp','environment'].includes(a.toolsTab)?a.toolsTab:'catalog'
 const [q,Q]=state(''),[item,I]=state(null),[cat,C]=state('')
 effect(()=>{send('desktop_tbtools',{action:'list'});info('tool_status')},[])
 const lang=t('zh','en')
 const tbItems=(a.plugins.tools||[]).filter(x=>x.inputs>0).map(x=>({name:'tbtools-plugin',tbName:x.name,zh:x.name,en:x.name,inputs:x.inputs,kind:'command',purpose_zh:'通过 TBtools-II 后台执行，可预览并加入计划或工作流画布。',purpose_en:'Run through the TBtools-II headless host and add to a plan or canvas.'}))
 const groups=[...(tbItems.length?[{id:'tbtools-headless',zh:'TBtools 插件',en:'TBtools plugins',tools:tbItems}]:[]),...a.catalog.groups.map(g=>({...g,tools:g.tools.filter(i=>!['tbtools-plugin','mcp'].includes(i.name))}))].filter(g=>g.tools.length)
 const changeTab=k=>{Q('');C('');I(null);document.querySelector('.settingsbody')?.scrollTo(0,0);set({toolsTab:k,openSkills:k==='skills',report:null})}
 const addTbToWorkflow=(plugin,argsText,title)=>{
  const key=store.sid,existing=store.boards[key],base=existing?.rows||store.design?.nodes||[]
  const prev=base.length?base[base.length-1].id:null
  const node={id:'tb-'+Date.now().toString(36),parents:prev?[prev]:[],tool:'tbtools-plugin',args:argsText,title,detail:title}
  const rows=[...base,node]
  set({boards:{...store.boards,[key]:{...existing,rows,undo:[...(existing?.undo||[]),base].slice(-24)}},report:null,panel:'',page:'auto',autoTab:'design',boardKey:crypto.randomUUID()})
 }
 const openItem=i=>{
  if(i.name==='genome-library')return nav('genomes')
  I(i);set({report:null})
 }
 return <div className="col toolsHub"><Tabs pairs={[['catalog',t('工具','Tools')],['packages',t('插件包','Packages')],['skills',t('技能','Skills')],['mcp','MCP'],['environment',t('运行环境','Runtime')]]} value={tab} change={changeTab}/>
 {tab==='environment'?<Environment a={a}/>:tab==='skills'?<SkillLibrary a={a}/>:tab==='packages'?<PluginPackages a={a}/>:tab==='mcp'?<McpManager a={a}/>:item?<ToolDetail a={a} item={item} checkEnvironment={()=>changeTab('environment')} back={()=>I(null)} addTbToWorkflow={addTbToWorkflow}/>:<>
  <div className="flex filters"><input className="grow" value={q} onChange={e=>Q(e.target.value)} placeholder={t('搜索工具、用途或文件格式','Search tools or formats')}/><select value={cat} onChange={e=>C(e.target.value)}><option value="">{t('所有分类','All categories')}</option>{groups.map(g=><option key={g.id} value={g.id}>{g[lang]} ({g.tools.length})</option>)}</select></div>
  {!a.plugins.available&&<div className="card flex wrap"><small className="grow">{t('安装 TBtools-II 后，可在此直接运行支持后台接口的 TBtools 插件。','Install TBtools-II to run compatible TBtools plugins here directly.')}</small><button onClick={()=>changeTab('packages')}>{t('查看插件包','View packages')}</button></div>}
  {groups.filter(g=>!cat||cat===g.id).map(g=>{const items=g.tools.filter(i=>JSON.stringify(i).toLowerCase().includes(q.toLowerCase()));return items.length?<div key={g.id}><h3>{g[lang]}</h3>{items.map(i=>{const ok=i.tbName?a.plugins.available:i.name==='genome-library'?true:a.info.tool_status?.available?.[i.name];return <button key={i.tbName||i.name} className="card wide" onClick={()=>{if(i.kind==='preview')return browse(a.cwd,async x=>set({text:await call('read',x)}));openItem(i)}}><div className="grow"><b>{i[lang]}</b>{(i.tbName?'tbtools-plugin':i.name)!==i[lang]&&<>　<code>{i.tbName?'tbtools-plugin':i.name}</code></>}{[['purpose',t('用途','Use')],['input',t('输入','Input')],['output',t('输出','Output')]].filter(([k])=>i[k+'_'+lang]).map(([k,title])=><div className="desc" key={k}><span>{title}</span>{i[k+'_'+lang]}</div>)}</div>{ok!=null&&<small className={'toolState'+(ok===false?' bad':'')}>{ok?t('可用','Ready'):t('缺少依赖','Missing')}</small>}<ChevronRight/></button>})}</div>:null})}
 </>}</div>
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
 const message=(store.drafts[store.sid]||'').replace(/^[@$][\w.-]*\s*/,'')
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
 effect(()=>{send('desktop_tbtools',{action:'list'})},[])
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
  const duration=a.prefs.motion===false||matchMedia('(prefers-reduced-motion: reduce)').matches?0:100
  const timer=setTimeout(()=>flow.fitView({padding:16,maxZoom:1,duration}),60)
  return ()=>clearTimeout(timer)
 },[nodesReady,rows,graphWidth,graphHeight,flow,a.prefs.motion])
 const sendDesign=()=>{if(!msg.trim()||a.designBusy||a.busy)return;send('desktop_design_turn',{message:msg+(board?'\n'+t('基于当前流程修订','Revise the existing design')+JSON.stringify(rows):'')});M('');set({designBusy:true})}
 const end=ref(null)
 effect(()=>{end.current?.scrollIntoView({block:'nearest'})},[data.discussion,a.designBusy])
 function add(step){const live=new Set(rows.map(x=>x.id));const parents=step.parents.filter(id=>live.has(id));save([...rows.map(x=>x.id==='report'?{...x,parents:[...x.parents,step.id]}:x),{...step,parents:parents.length?parents:rows.filter(x=>x.id!=='report').slice(-1).map(x=>x.id)}])}
 return <div className="designer"><section className="discuss col">
 <div className="flex"><h3 className="grow">{t('研究问题','Research question')}</h3></div>
 <div className="scroll grow">{!data.discussion?.length&&<p className="muted">{t('描述研究问题，或在右侧添加工具和步骤。','Describe a question or add tools and steps on the right.')}</p>}
 {data.discussion?.map((x,i)=><div className={'msg '+x.role} key={i}><RichText text={x.text} language={a.prefs.language}/></div>)}
 {data.questions?.map(x=><p key={x} className="muted">{x}</p>)}{a.designBusy&&<small className="pulse">{t('正在整理流程…','Preparing steps…')}</small>}<div ref={end}/></div>
 <div className="composer"><textarea rows={2} value={msg} onChange={e=>M(e.target.value)} onKeyDown={e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.nativeEvent.isComposing){e.preventDefault();sendDesign()}}} placeholder={t('例如，MADS-box 家族为何扩张？','Why did the MADS-box family expand?')}/><div className="flex"><small className="grow">{t('仅设计，不执行分析','Design only')}</small><Icon i={a.designBusy?Square:ArrowUp} cls="send" disabled={!a.designBusy&&!msg.trim()} label={t('发送','Send')} click={()=>a.designBusy?send('cancel_current_turn'):sendDesign()}/></div></div>
 </section>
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
 <small>{t("下一步由 AI 核对文件和工具。执行分析前仍需确认。","AI will check files and tools. Execution needs a separate confirmation.")}</small>
 <div className="flex end"><button onClick={async()=>err(t("已保存至 ","Saved to ")+await call("export",{version:1,name:board?.name||"",nodes:rows}))}><Download/>{t("导出","Export")}</button>
 <button className="primary" disabled={a.designBusy||a.busy||!a.ready} onClick={()=>ask('/workflow '+t('核对工作区文件，准备工作流并列出缺少的信息。','Check workspace files, prepare the workflow and identify missing information.')+'\n'+JSON.stringify({...data,discussion:undefined,reply:undefined,nodes:rows}))}>{t("让 AI 生成计划","Generate plan with AI")}<ArrowRight/></button></div></section>}
 <div className="flex wrap previewHead"><h3 className="grow clip" title={board?.name}>{board?.name||t('流程预览','Workflow preview')}</h3>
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
  F({...focus,tool:tool?.name||'',args:tool?.name==='tbtools-plugin'?'--plugin ':'',inputs:[],outputs:[],stdout:null,title:tool?.[t('zh','en')]||focus.title,detail:tool?.['purpose_'+t('zh','en')]||focus.detail})
 }}>
 <option value="">{t("自定义步骤（可选工具）","Custom step · optional tool")}</option>
 {a.catalog.groups.map(g=><optgroup key={g.id} label={g[t('zh','en')]}>{g.tools.filter(v=>v.kind==='command').map(v=><option value={v.name} key={v.name}>{v[t('zh','en')]} · {v.name}</option>)}</optgroup>)}
 </select>
 {focus.tool==='tbtools-plugin'&&<><select aria-label={t('选择 TBtools 插件','Select TBtools plugin')} value={tbPluginFromArgs(focus.args)} onChange={e=>F({...focus,args:setTbPluginArg(focus.args,e.target.value),title:e.target.value||focus.title})}><option value="">{t('选择具体 TBtools 插件…','Choose a TBtools plugin…')}</option>{(a.plugins.tools||[]).filter(x=>x.inputs>0).map(x=><option key={x.name} value={x.name}>{x.name}</option>)}</select><small>{t('参数格式：--plugin 名称 --input 输入文件（可多次） -o 新输出文件','Arguments: --plugin NAME --input FILE (repeatable) -o NEW_OUTPUT')}</small></>}<input autoFocus value={focus.title} placeholder={t('名称','Name')} onChange={e=>F({...focus,title:e.target.value})}/><textarea rows={3} value={focus.detail} placeholder={t('用途、输入和输出','Purpose, inputs and outputs')} onChange={e=>F({...focus,detail:e.target.value})}/>{focus.tool&&<>{focus.tool!=='tbtools-plugin'&&<input aria-label={t('标准输出文件','Stdout file')} placeholder={t('标准输出文件（可选）','Stdout file (optional)')} value={focus.stdout||''} onChange={e=>F({...focus,stdout:e.target.value||null})}/>}<textarea aria-label={t("工具参数","Arguments")} rows={2} placeholder={t("工具参数，可在生成计划时补充","Optional arguments")} value={focus.args||''} onChange={e=>F({...focus,args:e.target.value})}/><details onToggle={e=>{if(e.currentTarget.open)info('tools',focus.tool)}}><summary>{t('参数说明','Tool help')}</summary><pre>{a.info.tools?.name===focus.tool?a.info.tools.text:''}</pre></details></>}<small>{t('前置步骤','Dependencies')}</small>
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
    send('desktop_research',{...data,workspace:a.cwd,session:a.sid})
    if(close&&data.question)draft('')
    set({page:'chat',researchChat:null,researchMode:null})
   }}
   update={value=>set({researchDrafts:{...store.researchDrafts,[a.sid]:value}})}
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
  {label:t('添加到对话','Add to chat'),icon:FilePlus2,run:()=>compose(JSON.stringify(row.path))},
  {label:t('在终端打开','Open in terminal'),icon:TerminalIcon,run:()=>openTerminal('shell',row.folder?row.path:row.path.replace(/[\\/][^\\/]+$/,''))},
  {label:t('在文件管理器中显示','Reveal file'),icon:FolderOpen,run:()=>call('show',row.path)}
 ])
}
function views(){
 return registerViews({t,send,preview,menu:fileMenu,
  sessions:a=><Sidebar a={a}/>,chat:a=><Chat a={a}/>,trajectory:a=><Trajectory a={a}/>,
  plan:a=><Plan a={a}/>,parameters:()=> <Parameters/>,
  workflow:a=><div className="auto col"><ReactFlowProvider><Board key={a.sid+String(a.boardKey)} a={a}/></ReactFlowProvider></div>,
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
  if(store.error)set({error:''});else if(store.picker)set({picker:null});else if(store.text!=null)set({text:null});else if(store.search)set({search:false});else if(store.popup)set({popup:''});else if(store.menu)set({menu:''});else if(store.panel)nav('');else if(store.researchChat)set({researchChat:null});else return
  e.preventDefault();return
 }
 if(store.researchChat)return
 const cmd={chat:()=>openChat(),search:()=>set({search:true,searchDoc:e.target.ownerDocument}),settings:()=>nav('general'),sidebar:()=>dock.toggle('left'),panel:()=>dock.toggle('bottom'),auxiliary:()=>dock.toggle('right'),folder:()=>browse(store.cwd,p=>openChat(p),'folder'),terminal:()=>{const zone=dock.zoneOf('terminal');if(e.target.closest?.('.xterm')&&zone&&zone!=='center')dock.toggle(zone);else dock.open('terminal')}}
 if(cmd[id]){e.preventDefault();cmd[id]()}
 }
 const click=e=>{if(!e.target.closest('.meter,.toolbar')&&store.popup)set({popup:''});if(!e.target.closest('.project,.thread')&&store.menu)set({menu:''})}
 bindDocument=(doc,off=false)=>{
  if(off&&doc!==document){
   if(store.searchDoc===doc)set({search:false})
   if(store.contextMenu?.doc===doc)set({contextMenu:null})
  }
  const method=off?'removeEventListener':'addEventListener'
  doc[method]('keydown',key);doc[method]('mousedown',click)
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
 return <div className={'shell workbench '+theme+(mac?'mac':'')} style={{fontSize:(a.prefs.size||14)+'px'}}>
 {a.contextMenu&&createPortal(<ContextMenu menu={a.contextMenu}/>,a.contextMenu.doc.querySelector('.shell')||a.contextMenu.doc.body)}
 <Workbench {...{a,dock,showMenu,t,theme}} bind={(...args)=>bindDocument(...args)} search={e=>set({search:true,searchDoc:e.currentTarget.ownerDocument})} reconnect={()=>call('start')}/>
 {a.researchChat&&a.researchChat===a.sid&&<Modal cls="researchModal" close={()=>set({researchChat:null})}>
  <ResearchPanel a={a} close={()=>set({researchChat:null})}/></Modal>}
 {a.panel==='goals'?<Modal close={()=>nav('')} cls="workspaceModal goalModal">
  <div className="flex"><Target/><h2>{t('目标模式','Goal mode')}</h2><span className="grow clip muted" title={a.cwd}>{file(a.cwd)}</span><Icon i={X} label={t('关闭','Close')} click={()=>nav('')}/></div>
  <ProjectGoals key={a.cwd} a={a} t={t} send={send} modelPicker={<Effort a={a} chat/>}/>
 </Modal>:a.panel&&a.panel!=='workspace'&&<SettingsPanel a={a}/>}{a.panel==='workspace'&&<WorkspaceModal a={a}/>}{a.search&&createPortal(<Finder a={a}/>,a.searchDoc?.defaultView&&!a.searchDoc.defaultView.closed?a.searchDoc.querySelector('.shell'):document.querySelector('.shell'))}{a.picker&&<Picker a={a}/>}
 {a.text!=null&&<Modal cls="finder" close={()=>set({text:null})}><div className="flex"><b className="grow">{a.text.title}</b><button onClick={()=>set({text:null})}>{t('关闭','Close')}</button></div>{typeof a.text==='string'?<pre className="scroll">{a.text}</pre>:<div className="scroll msg paperView"><RichText text={a.text.markdown} language={a.prefs.language}/></div>}</Modal>}
 {a.error&&<div className="toast flex"><span>{a.error}</span><Icon i={X} label={t('关闭','Close')} click={()=>set({error:''})}/></div>}
 </div>
}

function FontSize({a}){
 const size=a.prefs.size||14
 const [value,V]=state(String(size))
 function apply(v){
  const n=/^\d+$/.test(v)?Math.min(24,Math.max(11,Number(v))):size
  V(String(n));pref({size:n})
 }
 return <div className="flex pixels"><button onClick={()=>apply(String(size-1))}>−</button>
 <input type="number" min={11} max={24} step={1} aria-label={t("字体大小","Font size")} value={value} onChange={e=>{const v=e.target.value;V(v);if(/^\d+$/.test(v)&&+v>=11&&+v<=24)pref({size:+v})}} onBlur={()=>apply(value)} onKeyDown={e=>{if(e.key==="Enter")e.currentTarget.blur()}}/><small>px</small>
 <button onClick={()=>apply(String(size+1))}>+</button><Icon i={RotateCcw} label={t("恢复默认","Reset")} click={()=>apply("14")}/></div>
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
  <div className="flex wrap wsActions"><button onClick={()=>nav('goals')}><Target/>{t('目标模式','Goal mode')}</button><button onClick={()=>{nav('');dock.open('files')}}><File/>{t('文件','Files')}</button>{['shell','tui'].map(mode=><button key={mode} onClick={()=>openTerminal(mode)}><TerminalIcon/>{mode==='shell'?t('新建终端','New terminal'):t('启动 oggi agents','Start oggi agents')}</button>)}<button onClick={()=>(nav(''),dock.open('plan'))}><AlignLeft/>{t('分析计划','Plan')}</button></div>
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
 const sw=(key,name,sub)=>row(name,sub,<input className="switch" type="checkbox" checked={key==='auto_title'?!!a.prefs[key]:a.prefs[key]!==false} onChange={e=>{pref({[key]:e.target.checked});if(key==='suggestions')send('desktop_suggestions',{enabled:e.target.checked});if(key==='auto_title')send('desktop_auto_title',{enabled:e.target.checked})}}/>)
 const sec=sections.find(s=>s[0]===k)
 return <Modal close={close} cls="settings"><div className="settingsnav scroll"><h2>{t('设置','Settings')}</h2>{sections.map(([key,I,zh,en]:any)=><button key={key} onClick={()=>{connectionView("list");nav(key)}} className={key===k?'active':''}><I/>{t(zh,en)}</button>)}</div>
 <section className="grow col"><div className="flex"><Icon i={ChevronLeft} label={t('返回','Back')} click={()=>k==='models'&&providerView!=='list'?connectionView('list'):k==='general'?close():nav('general')}/><h2 className="grow">{sec?t(sec[2],sec[3]):''}</h2>{k==='usage'&&<Icon i={RefreshCw} label={t('刷新','Refresh')} click={()=>set({reloadUsage:Date.now()})}/>}<Icon i={X} label={t('关闭','Close')} click={close}/></div><div className="settingsbody scroll" key={k}>
 {k==='general'&&<>
 <h3>{t('外观','Appearance')}</h3><div className="card">{row(t('外观','Theme'),t('选择应用的明暗外观','Choose a color scheme'),<Tabs pairs={[[false,<><Sun/>{t('浅色','Light')}</>],[true,<><Moon/>{t('深色','Dark')}</>],['auto',<><Monitor/>{t('跟随系统','System')}</>]]} value={a.prefs.dark??'auto'} change={dark=>pref({dark})}/>)}
 {row(t('语言','Language'),t('选择界面显示语言','Choose the interface language'),<Tabs pairs={[['en',t('英文','English')],['zh',t('简体中文','Simplified Chinese')]]} value={a.prefs.language||'zh'} change={language=>pref({language})}/>)}
 {sw('motion',t('界面动画','Interface animations'),t('切换页面和展开面板时使用轻微过渡','Animate navigation and panel transitions'))}
 {row(t('字体大小','Font size'),'11–24 px',<FontSize a={a}/>)}</div>
 <h3>{t('对话','Conversation')}</h3><div className="card">{sw('typing',t('逐字显示回答','Stream text'),'')}{sw('suggestions',t('下一步建议','Next steps'),t('根据近期对话提供可编辑的建议，不自动发送。','Use recent conversation to suggest drafts. Nothing is sent automatically.'))}{sw('auto_title',t('AI 自动命名','AI chat titles'),t('使用当前模型读取近期对话。手动命名的标题会保留。','Uses recent messages with the current model. Manual titles are preserved.'))}<Effort a={a}/></div>
 <small>oggi　3.3.0</small></>}
 {k==='usage'&&<Usage a={a}/>}{k==='models'&&<Connections a={a} t={t} send={send} pref={pref} nav={nav} changeView={connectionView} screen={providerView}/>}{k==='tools'&&<Tools a={a}/>}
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
