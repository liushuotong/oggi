import React,{useState,useLayoutEffect,useSyncExternalStore,useRef,useContext,createContext} from 'react'
import {Terminal} from '@xterm/xterm'
import {FitAddon} from '@xterm/addon-fit'
import {Plus,X} from 'lucide-react'

export const TerminalDark=createContext(false)
const terminalTheme=dark=>dark?{
 background:'#181818',foreground:'#eee',cursor:'#eee',cursorAccent:'#181818',selectionBackground:'#515151'
}:{
 background:'#ffffff',foreground:'#202020',cursor:'#202020',cursorAccent:'#ffffff',
 selectionBackground:'#d1e5fb',black:'#202020',brightBlack:'#555555',red:'#b42318',
 green:'#18753a',blue:'#195cb1',magenta:'#803399',cyan:'#006974',yellow:'#895500',
 brightBlue:'#195cb1',brightGreen:'#18753a',brightCyan:'#006974',brightYellow:'#895500',
 brightRed:'#b42318',brightMagenta:'#803399',white:'#525252',brightWhite:'#202020'
}
const call=(action,data)=>window.oggi.call('term',action,data)
const handles=new Map(),projects=new Map(),early=new Map()
const listeners=new Set<()=>void>()
let revision=0,creating=0
const subscribe=fn=>{listeners.add(fn);return ()=>listeners.delete(fn)}
const refresh=()=>{revision++;listeners.forEach(fn=>fn())}

function project(cwd){
 if(!projects.has(cwd))projects.set(cwd,{list:[],active:null})
 return projects.get(cwd)
}
export function receiveTerminal(msg){
 const handle=handles.get(msg.id)
 if(!handle){
  if(creating)early.set(msg.id,[...(early.get(msg.id)||[]),msg])
  return
 }
 if(msg.exited){
  handle.exited=true;handle.exitCode=msg.exitCode;refresh()
 }else handle.term.write(msg.text)
}
export async function launch(cwd,kind='shell',dir=cwd){
 const p=project(cwd)
 creating++;p.pending=(p.pending||0)+1;p.started=true
 try{
  const {id,pid}=await call('create',{cwd,dir,kind,cols:80,rows:24})
  const term=new Terminal({fontSize:13,scrollback:10000})
  const fit=new FitAddon()
  term.loadAddon(fit)
  const host=document.createElement('div')
  host.className='termHost'
  const h={id,pid,kind,term,fit,host,dir,exited:false}
  term.onData(text=>{if(!h.exited)call('input',{id,text})})
  handles.set(id,h);p.list.push(h);p.active=id
  for(const msg of early.get(id)||[])receiveTerminal(msg)
  early.delete(id)
 }finally{
  p.pending--;creating--;if(!creating)early.clear()
  refresh()
 }
}
function kill(p,h){
 if(!h.exited)call('kill',{id:h.id})
 handles.delete(h.id);h.term.dispose();p.list=p.list.filter(x=>x!==h)
 if(p.active===h.id)p.active=p.list.at(-1)?.id
 refresh()
}
export function TerminalView({a,t,owner}){
 useSyncExternalStore(subscribe,()=>revision)
 const p=project(a.cwd),h=handles.get(p.active)
 const el=useRef<HTMLDivElement>(null)
 const dark=useContext(TerminalDark)
 const fontSize=Math.max(11,(a.prefs.size||14)-1)
 const language=a.prefs.language
 const [issue,report]=useState('')
 const create=()=>{report('');launch(a.cwd).catch(()=>report(t('无法启动终端，请检查命令行环境。','Could not start a shell. Check the terminal environment.')))}
 useLayoutEffect(()=>{
  if(!p.started)create()
  if(!h)return
  const box=el.current!
  h.term.options.theme=terminalTheme(dark)
  h.term.options.fontSize=fontSize
  Terminal.strings.promptLabel=t('终端输入','Terminal input')
  Terminal.strings.tooMuchOutput=t('输出过多，请向上滚动查看。','Scroll up to read earlier output.')
  box.appendChild(h.host)
  const win=owner||box.ownerDocument.defaultView
  let raf=0
  const fit=()=>{
   if(!box.clientWidth||!box.clientHeight)return
   if(!h.term.element)h.term.open(h.host)
   h.term.textarea?.setAttribute('aria-label',Terminal.strings.promptLabel)
   h.fit.fit()
   const {cols,rows}=h.term
   if(!h.exited&&(h.cols!==cols||h.rows!==rows)){
    h.cols=cols;h.rows=rows;call('resize',{id:h.id,cols,rows})
   }
  }
  const schedule=()=>{
   win.cancelAnimationFrame(raf)
   raf=win.requestAnimationFrame(fit)
  }
  const obs=new win.ResizeObserver(schedule)
  win.addEventListener('resize',schedule)
  obs.observe(box)
  fit();schedule();h.term.element&&h.term.focus()
  return ()=>{obs.disconnect();win.removeEventListener('resize',schedule);win.cancelAnimationFrame(raf);h.host.remove()}
 },[h,p,dark,fontSize,language,owner])
 return <div className="wbTerminal col grow" style={{'--term-bg':terminalTheme(dark).background} as React.CSSProperties}>
  <div className="flex">
   <div className="flex grow scroll">{p.list.map(x=><div key={x.id} className="flex">
    <button className={x===h?'active':''} data-terminal={x.id} title={x.dir+' · '+t('进程号 ','Process ID ')+x.pid} onClick={()=>{p.active=x.id;refresh()}}>{x.kind==='tui'?'oggi agents':t('命令行','Shell')}{p.list.filter(y=>y.kind===x.kind).length>1?' '+(p.list.filter(y=>y.kind===x.kind).indexOf(x)+1):''}{x.exited?' · '+t('已退出','Exited')+' ('+x.exitCode+')':''}</button>
    <button className="icon" aria-label={x.exited?t('关闭终端标签','Close terminal tab'):t('终止终端','Terminate terminal')} title={x.exited?t('关闭终端标签','Close terminal tab'):t('终止终端','Terminate terminal')} onClick={()=>kill(p,x)}><X/></button>
   </div>)}</div>
   <button className="icon" title={t('新建终端','New terminal')} aria-label={t('新建终端','New terminal')} onClick={()=>create()}><Plus/></button>

  </div>
  {issue&&<small>{issue}</small>}
  {!h&&!p.pending&&<button onClick={()=>create()}>{t('新建终端','New terminal')}</button>}
  <div className="termBox grow" ref={el}/>
 </div>
}
