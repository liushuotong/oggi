import React,{useEffect,useState,useRef} from 'react'
import {ArrowDown,ArrowUp,Bell,Check,ChevronRight,Clock,File,Folder,Pencil,Trash2,X,Zap} from 'lucide-react'
import {basename} from './FileTree'
const api=window.oggi

// Traverse submitted user messages only from an empty composer. Leave the
// textarea's native caret navigation alone once the recalled draft is edited.
export function useInputHistory(entries,value,refs,box,restore){
 const history=useRef(null)
 function reset(){history.current=null}
 function key(e){
  if(e.shiftKey||e.ctrlKey||e.metaKey||e.altKey||e.nativeEvent.isComposing)return false
  if(!['ArrowUp','ArrowDown'].includes(e.key))return false
  let current=history.current
  if(current&&(current.value!==value||current.refs!==refs)){reset();return false}
  if(!current){
   if(value||refs.length||e.key!=='ArrowUp')return false
   const rows=entries.filter(x=>x.role==='user'&&x.historyIndex!=null&&!x.notice).reverse()
   if(!rows.length)return false
   current={rows,index:-1}
  }
  e.preventDefault()
  current.index=Math.max(-1,Math.min(current.rows.length-1,current.index+(e.key==='ArrowUp'?1:-1)))
  const restored=restore(current.rows[current.index])
  history.current=current.index===-1?null:{...current,value:restored.text,refs:restored.refs}
  requestAnimationFrame(()=>box.current?.setSelectionRange(restored.text.length,restored.text.length))
  return true
 }
 return {reset,key}
}

export function useMentions(a,d,box,accept){
 const [token,change]=useState(null),[rows,list]=useState([]),[index,focus]=useState(0),[partial,limit]=useState(false)
 const [loading,wait]=useState(false),[failed,fail]=useState(false)
 const menu=useRef(null),current=useRef(null)
 const reset=()=>{current.current=null;change(null);list([]);wait(false)}
 function atCaret(el,part){
  return el&&el.value===part.value&&el.selectionStart===part.end&&el.selectionEnd===part.end
 }
 function move(e){
  const part=current.current,el=e.currentTarget
  if(part&&el.value===part.value&&!atCaret(el,part))reset()
 }
 useEffect(()=>{
  const el=box.current
  el?.addEventListener('selectionchange',move)
  return ()=>el?.removeEventListener('selectionchange',move)
 },[box])
 function match(el){
  const head=el.value.slice(0,el.selectionStart)
  const start=head.lastIndexOf('#')
  if(start<0||el.selectionStart!==el.selectionEnd)return reset()
  // A Chinese sentence can run straight into a reference. Leave C#, URLs,
  // Markdown headings and text on earlier lines alone.
  if(start>0&&!/[\s\p{Script=Han}，。；：（【(,:\[]$/u.test(head.slice(0,start)))return reset()
  let query=head.slice(start+1)
  if(/^\s|[\r\n\t]/.test(query)||query.length>1024)return reset()
  if(query.startsWith('"')||query.startsWith("'")){
   const quote=query[0]
   query=query.slice(1)
   if(query.endsWith(quote))query=query.slice(0,-1)
   if(query.includes(quote))return reset()
  }
  const next={query,start,end:head.length,value:el.value}
  current.current=next
  change(next);focus(0);list([]);limit(false);wait(true);fail(false)
 }
 useEffect(()=>{
  if(!token)return
  if(token.value!==d)return reset()
  let alive=true
  const timer=setTimeout(async()=>{
   try{
    const result=await api.call('matches',a.cwd,token.query)
    if(alive&&current.current===token){list(result.items);limit(result.truncated)}
   }catch{
    if(alive&&current.current===token)fail(true)
   }finally{if(alive&&current.current===token)wait(false)}
  },100)
  return ()=>{alive=false;clearTimeout(timer)}
 },[token,d,a.cwd])
 useEffect(()=>{menu.current?.querySelector('[aria-selected=true]')?.scrollIntoView({block:'nearest'})},[index,rows])
 function choose(item){
  if(!item||!token||token!==current.current||d!==token.value||!atCaret(box.current,token))return reset()
  accept(item,d.slice(0,token.start)+d.slice(token.end))
  const at=token.start
  reset()
  requestAnimationFrame(()=>{box.current?.focus();box.current?.setSelectionRange(at,at)})
 }
 function key(e){
  const part=current.current
  if(!part||e.nativeEvent.isComposing||e.shiftKey)return false
  if(!atCaret(e.currentTarget,part)){reset();return false}
  if(e.key==='Escape')reset()
  else if(e.key==='Enter'&&(loading||part!==token||failed||!rows.length)){
   // Never let Enter fall through to the chat submit handler during lookup.
   if(!loading&&part===token)reset()
  }
  else if(!rows.length||part!==token||e.ctrlKey||e.metaKey||e.altKey)return false
  else if(e.key==='ArrowUp'||e.key==='ArrowDown')focus((index+(e.key==='ArrowUp'?-1:1)+rows.length)%rows.length)
  else if(e.key==='Enter'||e.key==='Tab')choose(rows[index])
  else return false
  e.preventDefault();return true
 }
 return {match,key,reset,rows,menu,token,loading,failed,index,choose,partial}
}
export function Mentions({m,t}){
 if(!m.token)return null
 return <div className="scroll suggestions pathMatches" role="listbox" aria-label={t('引用项目文件','Reference project files')} aria-busy={m.loading} ref={m.menu}>
  {m.rows.map((r,i)=><button key={r.path} title={r.path} role="option" tabIndex={-1} aria-selected={i===m.index} onMouseDown={e=>e.preventDefault()} onClick={()=>m.choose(r)}>
   {r.folder?<Folder/>:<File/>}<span className="clip">{r.label}</span>
  </button>)}
  {m.loading?<small>{t('正在查找…','Searching…')}</small>:m.failed?<small>{t('查找失败，请重试','Search failed. Try again.')}</small>:m.partial?<small>{t('仅显示部分结果，请缩小范围','Partial results. Refine the search.')}</small>:!m.rows.length?<small>{t('没有找到匹配项','No matches')}</small>:null}
 </div>
}

function QueueEditor({item,action,t}){
 const [text,write]=useState(item.editing)
 const save=()=>{if(text.trim())action('edit',{message:text})}
 return <div className="flex queueEditor">
  <textarea className="grow" aria-label={t('编辑排队消息','Edit queued message')} autoFocus value={text}
    onChange={e=>{write(e.target.value);action('preview',{message:e.target.value})}}
    onKeyDown={e=>{
     if(e.nativeEvent.isComposing)return
     if(e.key==='Escape'){action('cancel');e.preventDefault()}
     if(e.key==='Enter'&&!e.shiftKey){save();e.preventDefault()}
    }}/>
  {queueButton(Check,t('保存排队消息','Save queued message'),save,!text.trim())}
  {queueButton(X,t('取消编辑并保留原文','Cancel edit and keep original'),()=>action('cancel'))}
  {queueButton(Trash2,t('撤回排队消息','Withdraw queued message'),()=>action('remove'))}
 </div>
}
function queueButton(Icon,label,fn,disabled=false){
 return <button className="icon" aria-label={label} title={label} disabled={disabled} onClick={fn}><Icon/></button>
}
function QueueItem({item,t,send,first,last}){
 const action=(action,extra={})=>send({id:item.id,action,...extra})
 if(item.editing!=null)return <QueueEditor {...{item,action,t}}/>
 return <div className="flex">
  <span className="grow clip" title={item.message}>{item.steer&&<b>{t('纠偏 · ','Steer · ')}</b>}{item.message}</span>
  {item.images?.length>0&&<small>{item.images.length}{t(' 张截图',' screenshots')}</small>}
  {!item.steer&&!item.images?.length&&!item.references?.length&&!/^\s*[/@$]/.test(item.message)&&queueButton(Zap,t('改为立即纠偏','Steer now'),()=>action('steer'))}
  {queueButton(ArrowUp,t('上移','Move up'),()=>action('up'),first)}
  {queueButton(ArrowDown,t('下移','Move down'),()=>action('down'),last)}
  {queueButton(Pencil,t('编辑排队消息','Edit queued message'),()=>action('hold'))}
  {queueButton(X,t('撤回排队消息','Withdraw queued message'),()=>action('remove'))}
 </div>
}
export function InputQueue({a,t,send}){
 const rows=a.queue||[]
 if(!rows.length)return null
 return <section className="inputQueue scroll" aria-label={t('消息队列','Message queue')}>
  <small>{rows[0].editing!=null?t('编辑中，队列已暂停','Editing · Queue paused'):t('待发送','Pending')} · {rows.length}</small>
  {rows.map((item,i)=><QueueItem key={item.id} item={item} t={t} first={!i||rows[i-1].steer!==item.steer} last={i===rows.length-1||rows[i+1].steer!==item.steer}
    send={data=>send('desktop_queue',{workspace:a.cwd,session:a.sid,...data})}/>)}
 </section>
}

export function TaskInbox({a,t,visit,discard}){
 const [confirm,setConfirm]=useState('')
 const tasks=Object.values(a.tasks||{}).sort((x:any,y:any)=>y.time-x.time)
 const drafts=Object.entries(a.draftPaths||{}).filter(([id])=>a.drafts[id]||a.references[id]?.length)
 const status={running:t('进行中','Running'),waiting:t('等待回复','Needs attention'),planned:t('草案已生成','Draft ready'),completed:t('已完成','Completed'),failed:t('失败','Failed'),cancelled:t('已取消','Cancelled'),interrupted:t('已中断','Interrupted')}
 return <div className="scroll taskInbox">
  {!!drafts.length&&<><h3>{t('未发送的草稿','Unsent drafts')}</h3>
   {drafts.map(([id,entry]:[string,any])=><div key={id} className="flex">
    <button className="grow clip" onClick={()=>visit(entry)}><Pencil/><small>{basename(entry.path)}</small><span className="clip">{a.drafts[id]||t('附件','Attachments')}</span></button>
    <button className="icon" aria-label={t('移除草稿','Remove draft')} onClick={()=>discard(entry.id,entry.path)}><Trash2/></button>
   </div>)}</>}
  <h3>{t('近期任务','Recent tasks')}</h3>
  {!tasks.length&&<small>{t('暂无任务','No recent tasks')}</small>}
  {tasks.map((r:any)=><section key={JSON.stringify([r.path,r.id])} className={'taskRow '+r.status}>
   <div className="flex">
    <button className="grow clip" onClick={()=>visit(r)} title={r.path}>
     {r.unread?<Bell/>:<Clock/>}<b>{status[r.status]}</b>
     <span className="clip">{basename(r.path)}</span><small>{new Date(r.time).toLocaleString(a.prefs.language==='en'?'en-GB':'zh-CN',{timeZone:'Asia/Shanghai',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hour12:false})}</small><ChevronRight/>
    </button>
    {r.status!=='running'&&!r.dismissed&&<button className="icon" aria-label={t('移除任务提醒','Dismiss notification')} onClick={()=>api.call('taskRead',{id:r.id,path:r.path},true)}><X/></button>}
    {r.dismissed&&r.status!=='running'&&(confirm===JSON.stringify([r.path,r.id,r.time])?
      <><button onClick={()=>setConfirm('')}>{t('取消','Cancel')}</button>
       <button onClick={()=>{setConfirm('');api.call('discardRecovery',{id:r.id,path:r.path,time:r.time})}}>{t('确认丢弃全部待恢复消息','Discard all recoverable messages')}</button></>:
      <button className="icon" aria-label={t('丢弃待恢复消息','Discard recoverable messages')} onClick={()=>setConfirm(JSON.stringify([r.path,r.id,r.time]))}><Trash2/></button>)}
   </div>
   <div className="clip" title={r.message}>{r.message||r.phase||t('后台操作','Background action')}</div>
   {r.status==='interrupted'&&<small>{t('上次退出时任务仍在运行，请核对已完成的操作后继续。','Interrupted at shutdown. Check completed actions before resuming.')}</small>}
   {(['interrupted','failed'].includes(r.status)||r.research&&r.status==='waiting')&&r.message&&<button onClick={()=>visit(r,{message:r.research?'继续研究':r.message,images:r.images,references:r.references})}>{t('恢复到输入框','Restore to composer')}</button>}
   {[...(r.backlog||[]),...(r.status!=='running'?r.queue||[]:[])].map((item,i)=><button className="clip" key={i} onClick={()=>visit(r,{...item,message:item.research?'继续研究':item.editing??item.message})}>{item.status==='failed'?t('恢复失败消息','Recover failed input'):item.status==='interrupted'?t('恢复中断消息','Recover interrupted input'):item.status==='waiting'?t('查看待回复消息','Review pending question'):t('恢复排队消息','Restore queued input')} · {item.editing??item.message}</button>)}
  </section>)}
 </div>
}
