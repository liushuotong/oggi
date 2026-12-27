import React,{useEffect,useRef,useState} from 'react'
import {RefreshCw,Undo2} from 'lucide-react'
import './turn-changes.css'

export function TurnChanges({a,t,send}){
 const [items,setItems]=useState<any[]>([])
 const [selected,select]=useState<number|null>(null)
 const [detail,show]=useState<any>(null)
 const [confirm,ask]=useState(false)
 const [pending,wait]=useState(false)
 const [error,report]=useState('')
 const latest=useRef('')
 const row=items.find(x=>x.id===selected)
 function request(action,id?:number){
  latest.current=crypto.randomUUID()
  wait(true);ask(false);report('')
  if(action!=='undo')show(null)
  send('desktop_changes',{action,id,request:latest.current,session:a.sid,workspace:a.cwd})
 }
 function open(id:number){
  select(id);request('diff',id)
 }
 useEffect(()=>{request('list')},[a.sid,a.cwd])
 useEffect(()=>{
  const p=a.changes
  if(!p||p.request!==latest.current||p.session!==a.sid||p.workspace!==a.cwd)return
  wait(false)
  if(p.error){report(p.error);return}
  if(p.items){
   setItems(p.items)
   const current=p.items.find(x=>x.id===selected)||p.items[0]
   if(current)open(current.id)
   else select(null)
  }
  if(p.detail)show(p.detail)
 },[a.changes])
 const undoAllowed=row&&detail?.current&&!row.undone&&!pending&&!error&&!a.busy&&!a.designBusy
 return <div className="turnChanges col">
  <div className="flex">
   <small className="grow">{t('按轮汇总对话中直接编辑的文本文件。命令和工作流的输出不在撤销范围内。','Text edits by turn. Shell and workflow outputs are excluded from undo.')}</small>
   <button className="icon" title={t('刷新','Refresh')} aria-label={t('刷新改动','Refresh changes')} disabled={pending} onClick={()=>request('list')}><RefreshCw/></button>
  </div>
  {error&&<div role="alert" className="break">{error}</div>}
  {!items.length&&!error&&<div className="muted">{pending?t('读取中…','Loading…'):t('此会话暂无文本改动','No text edits in this chat')}</div>}
  {!!items.length&&<div className="changeBrowser">
   <div className="scroll">
    {items.map((entry,i)=><React.Fragment key={entry.id}>
     {entry.turn!==items[i-1]?.turn&&<small className="turnLabel">{t('第 ','Turn ')}{entry.number}{t(' 轮','')}</small>}
     <button className={selected===entry.id?'active':''} title={entry.path} aria-pressed={selected===entry.id}
       disabled={pending} onClick={()=>open(entry.id)}>
      <span className="clip grow" dir="auto">{entry.path}</span>
      <small>{entry.undone?t('已撤销','Undone'):entry.created?t('新增','New'):t('修改','Edit')}</small>
     </button>
    </React.Fragment>)}
   </div>
   {row&&<div className="col">
    <b className="clip" title={row.path}>{row.path}</b>
    {pending&&!detail&&<span className="muted">{t('读取中…','Loading…')}</span>}
    {detail?.id===row.id&&<>
     <pre className="scroll grow" tabIndex={0} aria-label={t('文件差异','File diff')}>
      {detail.diff?detail.diff.split('\n').map((line,i)=>
       <span key={i} className={line.startsWith('+')?'ins':line.startsWith('-')?'del':line.startsWith('@@')?'muted':''}>{line}{'\n'}</span>):
       t('空文件','Empty file')}
     </pre>
     {detail.truncated&&<small>{t('文件较大，显示部分差异。撤销会恢复整个文件。','Partial preview. Undo affects the whole file.')}</small>}
     {row.undone?<small role="status">{t('本轮对该文件的改动已撤销。','Edits to this file were undone.')}</small>:
      !detail.current?<small>{t('文件已有后续改动或已移走，撤销已停用。','File changed or moved since this turn. Undo disabled.')}</small>:
      (a.busy||a.designBusy)?<small>{t('任务结束后可撤销。','Undo is available after the task finishes.')}</small>:
      confirm?<div className="flex wrap end">
       <small className="grow">{row.created?t('将删除本轮新建的文件。','Remove the file created in this turn?'):t('将恢复到本轮首次编辑之前。','Restore the file to its state before this turn?')}</small>
       <button onClick={()=>ask(false)}>{t('取消','Cancel')}</button>
       <button className="primary" disabled={!undoAllowed} onClick={()=>request('undo',row.id)}>{t('确认撤销','Confirm undo')}</button>
      </div>:<div className="flex end">
       <button className="outline" disabled={!undoAllowed} onClick={()=>ask(true)}><Undo2/>{t('撤销此文件的改动','Undo file edits')}</button>
      </div>}
    </>}
   </div>}
  </div>}
 </div>
}
