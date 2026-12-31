import {shortcutAction} from './Shortcuts'
import React,{useEffect,useRef,useState} from 'react'
import {SlidersHorizontal,X} from 'lucide-react'
import {pipelineRequest} from './ResearchPipeline'

function NumberBox({value,onCommit,disabled=false,min=1,max=100000,placeholder='',label}){
 const [text,setText]=useState(value==null?'':String(value))
 const focused=useRef(false)
 useEffect(()=>{if(!focused.current)setText(value==null?'':String(value))},[value])
 const commit=()=>{
  focused.current=false
  if(disabled)return
  if(text.trim()===''){setText(value==null?'':String(value));return}
  const n=Number(text)
  if(Number.isInteger(n)&&n>=min&&n<=max){onCommit(n);setText(String(n))}
  else setText(value==null?'':String(value))
 }
 return <input type="number" inputMode="numeric" aria-label={label} min={min} max={max} disabled={disabled}
  placeholder={placeholder} value={disabled?'':text}
  onFocus={()=>{focused.current=true}}
  onChange={e=>{
   const raw=e.target.value
   setText(raw)
   if(disabled||raw.trim()==='')return
   const n=Number(raw)
   if(Number.isInteger(n)&&n>=min&&n<=max)onCommit(n)
  }}
  onBlur={commit}
  onKeyDown={e=>{if(e.key==='Enter'){e.preventDefault();e.currentTarget.blur()}}}/>
}

export function LimitFields({t,values,onChange,showBatches=true}){
 const limit=values.limit??null,minutes=values.minutes??null,budget=values.budget??null,qb=values.question_batches||2
 const [lastLimit,setLastLimit]=useState(limit||3)
 const [lastMinutes,setLastMinutes]=useState(minutes||30)
 const allOpen=limit===null&&minutes===null&&budget===null
 return <section className="ppLimitBox col" aria-label={t('循环与预算上限','Loop and budget limits')}>
  <div className="flex wrap"><b className="grow">{t('循环与预算上限','Loop and budget limits')}</b><small>{t('默认 3 轮 · 30 分钟','Default 3 rounds · 30 min')}</small></div>
  <div className="ppLimitRow">
   <div className="ppLimitLabel"><span>{t('迭代轮数上限','Iteration round cap')}</span><small>{t('每轮含提案、分析、写作与审稿','Proposal, analysis, writing and review per round')}</small></div>
   <div className="ppLimitControl">
    <div className="researchSegments"><button type="button" aria-pressed={limit!==null} onClick={()=>onChange({limit:lastLimit||3})}>{t('指定轮数','Fixed cap')}</button>
     <button type="button" aria-pressed={limit===null} onClick={()=>{if(limit!==null)setLastLimit(limit||3);onChange({limit:null})}}>{t('不限轮数','Unlimited')}</button></div>
    <NumberBox label={t('轮数上限数值','Round cap number')} value={limit} disabled={limit===null} min={1} max={100000}
     onCommit={n=>{setLastLimit(n);onChange({limit:n})}}/>
   </div>
  </div>
  <div className="ppLimitRow">
   <div className="ppLimitLabel"><span>{t('时间预算（分钟）','Time budget (minutes)')}</span><small>{t('累计运行时间达到后停止','Stops after cumulative run time')}</small></div>
   <div className="ppLimitControl">
    <div className="researchSegments"><button type="button" aria-pressed={minutes!==null} onClick={()=>onChange({minutes:lastMinutes||30})}>{t('指定时间','Fixed time')}</button>
     <button type="button" aria-pressed={minutes===null} onClick={()=>{if(minutes!==null)setLastMinutes(minutes||30);onChange({minutes:null})}}>{t('不限时间','Unlimited')}</button></div>
    <NumberBox label={t('分钟数','Minutes')} value={minutes} disabled={minutes===null} min={1} max={100000}
     onCommit={n=>{setLastMinutes(n);onChange({minutes:n})}}/>
   </div>
  </div>
  <div className="ppLimitRow">
   <div className="ppLimitLabel"><span>{t('Token 用量上限（可选）','Token usage cap (optional)')}</span><small>{t('仅作防失控保护，默认不限','Runaway guard only, unlimited by default')}</small></div>
   <div className="ppLimitControl">
    <button type="button" className={'ppLimitToggle'+(budget===null?' on':'')} aria-pressed={budget===null}
     onClick={()=>onChange({budget:budget===null?200000:null})}>{budget===null?t('当前不限 Token','Unlimited tokens'):t('设为不限 Token','Make unlimited')}</button>
    <NumberBox label={t('Token 用量上限数值','Token usage cap number')} value={budget} disabled={budget===null} min={1} max={1000000000000} placeholder={t('不限','Unlimited')}
     onCommit={n=>onChange({budget:n})}/>
   </div>
  </div>
  {showBatches&&<div className="ppLimitRow">
   <div className="ppLimitLabel"><span>{t('选题重提批次上限','Question batch cap')}</span><small>{t('选题未通过时补读新摘要的最大批次数','Max batches of fresh abstracts when questions are rejected')}</small></div>
   <div className="ppLimitControl">
    <span className="ppBatchHint">{t('默认 2 批','Default 2')}</span>
    <NumberBox label={t('选题批次上限','Question batch cap')} value={qb} min={1} max={50} onCommit={n=>onChange({question_batches:n})}/>
   </div>
  </div>}
  <small className="ppLimitHint">{allOpen
   ?t('轮数、时间和 Token 均未设上限：研究在审阅通过、审阅提出停止、连续两轮无新增证据或你手动暂停时结束。','All three budgets are unlimited: the study ends on review approval, a stop verdict, two evidence-stale rounds, or manual pause.')
   :t('不限轮数时仍受时间与可选 Token 上限、审稿终止意见与连续无新增证据保护约束；运行中可在监控页继续调整。','Unlimited rounds still respect time and optional token caps, stop verdicts and stale-evidence protection. Limits can be adjusted while running.')}</small>
 </section>
}

export function LimitEditorModal({a,t,job,info,onClose}){
 const [limit,setLimit]=useState(job.limit??null)
 const [minutes,setMinutes]=useState(job.minutes??null)
 const [budget,setBudget]=useState(job.budget??null)
 const [busy,setBusy]=useState(false)
 const [err,setErr]=useState('')

 useEffect(()=>{
  const key=e=>{if(shortcutAction(e,a.prefs.shortcuts)==='close'){e.stopPropagation();e.preventDefault();onClose()}}
  document.addEventListener('keydown',key,true)
  return ()=>document.removeEventListener('keydown',key,true)
 },[onClose,a.prefs.shortcuts])

 const values={limit,minutes,budget,question_batches:job.question_batches||2}
 const save=async(resume)=>{
  setBusy(true);setErr('')
  try{
   await pipelineRequest('set_limits',{workspace:a.cwd,job_id:job.id,limit,minutes,budget})
   info('research')
   onClose()
   if(resume&&job.session===a.sid)window.oggi.send('desktop_research',{
    action:'auto',message:'继续研究',job_id:job.id,session:job.session,workspace:a.cwd})
  }catch(e){setErr(e.message||String(e));setBusy(false)}
 }
 const resumable=['paused','failed','limit'].includes(job.state)&&job.session===a.sid
 return <div className="veil" onMouseDown={e=>{if(e.target===e.currentTarget)onClose()}}>
  <section className="modal ppEditorModal ppLimitModal" role="dialog" aria-modal="true" aria-label={t('调整轮数与预算上限','Adjust loop and budget limits')}>
   <header className="ppEditorHead"><div className="grow">
    <small className="muted">{t('第 ','Round ')}{job.round} {t('轮 · ','round · ')}{job.limit==null?t('当前轮数不限','currently unlimited'):t('上限 '+job.limit+' 轮','cap '+job.limit)}</small>
    <h3>{t('调整循环与预算上限','Loop and budget limits')}</h3></div>
    <button className="icon" aria-label={t('关闭','Close')} onClick={onClose}><X/></button></header>
   <div className="ppEditorBody scroll">
    <LimitFields t={t} showBatches={false} values={values} onChange={p=>{
     if('limit' in p)setLimit(p.limit)
     if('minutes' in p)setMinutes(p.minutes)
     if('budget' in p)setBudget(p.budget)
    }}/>
    <p className="ppHint">{job.state==='running'
     ?t('任务正在运行：保存后立即作用于后续检查点与下一轮判断，无需中断当前模型调用。调低预算后会在最近一次预算检查点停止。','Running job: new limits apply immediately at the next checkpoint and round check.')
     :job.state==='limit'
     ?t('任务因上限停止。调整对应上限后，可点击“保存并继续研究”从断点接着执行。','Adjust the limit that stopped the study, then choose Save & resume to continue from its checkpoint.')
     :t('保存后写入研究记录，继续研究时按新上限执行。','Saved to the study record and applied when resumed.')}</p>
    {job.state!=='limit'&&job.state!=='running'&&job.session!==a.sid&&<small className="muted">{t('继续执行需先回到发起该研究的对话。','Open the originating chat to resume this study.')}</small>}
    {err&&<div className="ppError" role="alert">{err}</div>}
   </div>
   <footer className="ppEditorFoot">
    <div className="grow"/>
    <button type="button" onClick={onClose}>{t('取消','Cancel')}</button>
    {resumable&&<button type="button" disabled={busy} onClick={()=>save(true)}>{t('保存并继续研究','Save & resume study')}</button>}
    <button type="button" className="primary" disabled={busy} onClick={()=>save(false)}><SlidersHorizontal/>{busy?t('正在保存…','Saving…'):t('保存上限','Save limits')}</button>
   </footer>
  </section>
 </div>
}
