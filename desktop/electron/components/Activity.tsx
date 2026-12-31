import React,{useLayoutEffect,useRef,useState} from 'react'
import {ChevronRight,CircleAlert} from 'lucide-react'
import {RichText} from '../RichText'
import {computerAction} from './ComputerUse'
import {describeActivity,previewLine,startClock} from './activityModel.mjs'

export function Duration({start,ms,running,t}){
 const [now,setNow]=useState(Date.now)
 useLayoutEffect(()=>{
  if(!running)return
  return startClock(setNow)
 },[running,start])
 const value=running?now-start:ms
 if(!Number.isFinite(value))return null
 const seconds=Math.max(0,Math.floor(value/1000)),minutes=Math.floor(seconds/60)
 const label=minutes?minutes+t(' 分 ','m ')+seconds%60+t(' 秒','s'):
  (running?seconds:(value/1000).toFixed(1))+t(' 秒','s')
 return <span className="duration">{label}</span>
}

function titleFor(row,t){
 if(row.kind==='thinking')return row.summary?t('思考摘要','Reasoning summary'):
  row.status==='running'?t('思考中','Thinking'):t('思考内容','Thinking')
 if(row.title?.startsWith('Computer Use · '))return t('电脑操作 · ','Computer Use · ')+computerAction(row.title.slice('Computer Use · '.length),t)
 const read=/^read_text (.+)$/.exec(row.title)
 if(read)return (row.status==='running'?t('正在读取 ','Reading '):t('读取 ','Read '))+read[1]
 return row.title||t('工具调用','Tool call')
}

function Step({row,detailed,t,language,single}){
 const [toggle,setToggle]=useState<boolean|null>(null)
 const body=useRef<HTMLDivElement>(null),follow=useRef(true)
 const thinking=row.kind==='thinking',running=row.status==='running'
 const attention=!running&&row.status!=='completed'
 const expanded=!!row.text&&(toggle??(single||detailed||attention))
 const status=({failed:t('失败','Failed'),cancelled:t('已取消','Cancelled'),blocked:t('受阻','Blocked'),
  waiting:t('等待确认','Waiting for confirmation'),permission:t('需要授权','Permission required'),
  approval:t('等待批准','Approval required'),confirmation:t('等待确认','Confirmation required'),
  pending:t('待确认','Pending'),running:t('运行中','Running')})[row.status]||row.status
 useLayoutEffect(()=>{
  if(body.current&&follow.current&&running)body.current.scrollTop=body.current.scrollHeight
 },[row.text,expanded,running])
 const title=titleFor(row,t)
 const label=<>
  {row.text&&<ChevronRight className={expanded?'down':''}/>}
  {attention&&<CircleAlert aria-hidden="true"/>}
  <span className="stepTitle" title={title}>{title}</span>
  {thinking&&row.model&&<small className="clip" title={row.model}>{row.model}</small>}
  {row.status!=='completed'&&<small>{status}</small>}
  <Duration start={row.start} ms={row.ms} running={running} t={t}/>
 </>
 return <div className={thinking?'thought':'toolStep'} data-attention={attention||undefined}>
  {!single&&(row.text?<button className="activityHead" aria-expanded={expanded} onClick={()=>setToggle(!expanded)}>{label}</button>:
   <div className="activityHead" role="status">{label}</div>)}
  {expanded&&<div className="stepBody scroll" tabIndex={0} ref={body} onScroll={e=>{
   const el=e.currentTarget
   follow.current=el.scrollHeight-el.scrollTop-el.clientHeight<40
  }}>
   {thinking?<div className="msg"><RichText text={row.text} language={language}/></div>:<pre>{row.text}</pre>}
   {row.truncated&&<small>{t('内容过长，已截断','Truncated')}</small>}
  </div>}
 </div>
}

export function ActivityGroup({steps,mode,t,language}){
 const [toggle,setToggle]=useState<boolean|null>(null)
 const detailed=mode==='detailed',expanded=toggle??detailed
 const {active,attention,tools,thoughts,files,start,ms}=describeActivity(steps)
 const counts=[]
 if(files)counts.push(t('已读取 '+files+' 个文件','Read '+files+(files===1?' file':' files')))
 if(tools)counts.push(t(tools+' 次操作',tools+(tools===1?' action':' actions')))
 const single=steps.length===1&&!attention.length
 const current=active||steps.at(-1)
 const title=active||single?titleFor(current,t):tools?
  (attention.length?t('执行记录','Activity'):t('已工作','Worked')):
  thoughts>1?t(thoughts+' 段思考',thoughts+' reasoning steps'):titleFor(current,t)
 const preview=active?.kind==='thinking'&&!expanded&&mode==='standard'?previewLine(active.text):''
 // A single warning remains visible even when its output is collapsed.
 if(steps.length===1&&attention.length)return <section className="activity" data-mode={mode}>
  <div className="activitySteps"><Step row={current} {...{t,language,detailed}} single={false}/></div>
 </section>
 const canExpand=steps.length>1||!!current.text
 const header=<>
   {canExpand&&<ChevronRight aria-hidden="true" className={expanded?'down':''}/>}
   <span className={'stepTitle'+(active?' pulse':'')} title={title}>{title}</span>
   {single&&expanded&&current.model&&<small className="clip">{current.model}</small>}
   <Duration start={start} ms={ms} running={!!active} t={t}/>
   {mode!=='compact'&&counts.map(value=><span className="activityCount" key={value}>{value}</span>)}
  </>
 return <section className="activity" data-mode={mode}>
  {canExpand?<button className="activityHead groupHead" aria-expanded={expanded} onClick={()=>setToggle(!expanded)}>{header}</button>:
   <div className="activityHead groupHead" role="status">{header}</div>}
  {preview&&<button className="activityPreview" onClick={()=>setToggle(true)}>{preview}</button>}
  {(expanded||!!attention.length)&&<div className="activitySteps">
   {(expanded?steps:attention).map(row=><Step key={row.key} {...{row,t,language,detailed,single}}/>)}
  </div>}
 </section>
}
