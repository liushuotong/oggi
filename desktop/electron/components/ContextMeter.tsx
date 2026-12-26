import React,{useLayoutEffect,useState,useRef} from 'react'
import {createPortal} from 'react-dom'
import {ChevronDown,ChevronRight} from 'lucide-react'

const assumedLimit=1_000_000
const fmt=(n:number)=>n.toLocaleString('en-US')
function units(n:number){
 if(n>=1e6)return +(n/1e6).toFixed(2)+'M'
 if(n>=1000)return +(n/1000).toFixed(1)+'K'
 return fmt(n)
}

export function contextUsage(a){
 const data=a.info.context
 const v=data&&data.session===a.sid&&data.workspace===a.cwd&&data.model===a.s.model_id?data:{}
 const counts=v.breakdown||{}
 const total=v.used_tokens??0
 const active=a.profiles?.active
 const profile=a.profiles?.items?.find(x=>x.id===active)
 const manual=a.prefs.contextWindows?.[v.meter_key]
 const model=a.s.model_id
 const reported=v.limit||(profile?.active&&profile.model===model?(a.discovery?.[active]?.windows?.[model]??profile?.windows?.[model]):null)
 const known=manual||reported
 const limit=Number.isSafeInteger(known)&&known>0?known:assumedLimit
 return {v,counts,total,limit,manual,reported,estimated:!known}
}

// The request fitter reserves the final fifth for the reply and tokenization error.
export function budget(limit:number,preferred:number){
 const max=Math.floor(limit*.8)
 const min=max>=400000?400000:Math.floor(limit*.4)
 const low=min*100/limit
 const percent=Math.max(low,Math.min(80,Number.isFinite(preferred)?preferred:80))
 const tokens=Math.max(1,Math.min(max,Math.max(min,Math.round(limit*percent/100))))
 return {min,low,percent,tokens}
}

export function ContextMeter({a,t,pref,send,info,anchor}){
 const {v,counts,total,limit,manual,reported,estimated}=contextUsage(a)
 const [edit,E]=useState(false),[value,V]=useState('')
 const [draft,D]=useState<number|null>(null)
 const box=useRef<HTMLDivElement>(null)
 const doc=anchor?.ownerDocument||document
 const capacity=budget(limit,draft??a.prefs.compactPercent)
 const free=Math.max(0,capacity.tokens-total)
 const buffer=Math.max(0,limit-Math.max(total,capacity.tokens))
 const ready=!!v.breakdown
 const locked=!a.ready||a.busy||a.designBusy||a.compacting||!v.can_compact
 const record=v.compaction
 const pct=(n:number)=>n===0?'0%':n/limit<.001?'<0.1%':(100*n/limit).toFixed(1)+'%'
 const parts=[
  ['system',t('系统提示词','System prompt'),'#999999'],
  ['definitions',t('工具定义','Tool definitions'),'#b398c5'],
  ['user',t('用户消息','User messages'),'#489fef'],
  ['reminders',t('系统提醒','System reminders'),'#d8b646'],
  ['assistant',t('模型回答','Model responses'),'#55b9bf'],
  ['results',t('工具结果','Tool results'),'#ee883f'],
  ...(counts.summary?[['summary',t('上下文摘要','Context summary'),'#9b92e0']]:[])
 ]
 const items=[...parts.map(([id,label,color])=>({id,label,color,n:counts[id]||0})),
  {id:'free',label:t('可用空间','Free space'),color:'var(--hi)',n:free},
  {id:'buffer',label:t('自动压缩缓冲','Auto-compact buffer'),color:'var(--hi)',n:buffer}]
 useLayoutEffect(()=>{
  const el=box.current,win=doc.defaultView
  if(!el||!anchor||!win)return
  const position=()=>{
   const r=anchor.getBoundingClientRect()
   const left=Math.max(8,Math.min(win.innerWidth-el.offsetWidth-8,r.right-el.offsetWidth+54))
   el.style.left=left+'px'
   el.style.top=Math.max(8,Math.min(win.innerHeight-el.offsetHeight-8,r.top-el.offsetHeight-10))+'px'
  }
  position()
  const obs=new win.ResizeObserver(position)
  obs.observe(el);obs.observe(anchor)
  win.addEventListener('resize',position)
  return ()=>{obs.disconnect();win.removeEventListener('resize',position)}
 },[anchor,doc])
 function save(reset=false){
  const contextWindows={...a.prefs.contextWindows}
  if(reset)delete contextWindows[v.meter_key]
  else if(valid)contextWindows[v.meter_key]=Number(value)
  else return
  pref({contextWindows});E(false);D(null)
 }
 const valid=/^\d+$/.test(value)&&Number(value)>0&&Number(value)<=1e9
 const percent=+capacity.percent.toFixed(2)+'%'
 const commit=next=>{D(null);pref({compactPercent:next})}
 const compact=method=>send('desktop_compact',{session:a.sid,model_id:a.s.model_id,method})
 const editTitle=(manual?t('手动上限','Manual limit'):estimated?t('估算上限','Estimated limit'):t('模型上限','Model limit'))+' · '+fmt(limit)
 return createPortal(<div ref={box} role="dialog" aria-label={t('上下文','Context')} className="meter scroll">
  <div className="meterHeading">
   <b>{t('上下文','Context')}</b>
   <button className="editLimit" aria-expanded={edit} title={editTitle} disabled={!v.meter_key}
    onClick={()=>{E(!edit);V(String(limit))}}>
    <span className="tokenTotal">{ready?t('已用 '+pct(total)+' · 共 ',pct(total)+' used · '):'— · '}{estimated?'≈':''}{units(limit)}</span>
    <ChevronDown/>
   </button>
  </div>
  {edit&&<form className="limitEdit" onSubmit={e=>{e.preventDefault();save()}}>
    <small>{v.model} · {editTitle}</small>
    <div className="flex"><input autoFocus className="grow" aria-label={t('模型上下文上限','Model context limit')} inputMode="numeric" value={value} onChange={e=>V(e.target.value.trim())}/>
    {manual&&<button type="button" onClick={()=>save(true)}>{t('清除','Clear')}</button>}
    <button type="submit" className="primary" disabled={!valid}>{t('保存','Save')}</button></div>
    {!reported&&<small>{t('模型未报告容量，可在这里填写实际上限。','The model did not report its window. Enter its actual capacity here.')}</small>}
  </form>}
  <div className="windowBar" aria-hidden="true">{ready&&items.filter(x=>x.n).map(({id,n,color})=>
   <i key={id} className={id} style={{flexGrow:n,backgroundColor:color}}/>)}</div>
  <div className="metrics">{items.map(({id,n,label,color})=>
   <div className={'meterRow '+id} key={id} title={ready?fmt(n):undefined}>
    <i className={id} style={{backgroundColor:color}}/><span>{label}</span><span>{ready?'~'+units(n):'—'}</span><span>{ready?pct(n):'—'}</span>
   </div>)}</div>
  <section className="compactPanel">
   <label className="meterHeading"><span>{t('自动压缩阈值','Auto-compact at')}</span>
    <output title={fmt(capacity.tokens)}>{percent} · {units(capacity.tokens)}</output>
   </label>
   <input type="range" aria-label={t('自动压缩阈值','Auto-compact at')} min={capacity.low} max={80} step="any"
    aria-valuetext={percent+' · '+fmt(capacity.tokens)} value={capacity.percent} disabled={!ready||capacity.low>=80}
    style={{'--fill':(100*(capacity.percent-capacity.low)/(80-capacity.low||1))+'%'} as React.CSSProperties}
    onChange={e=>{
     const raw=Number(e.currentTarget.value)
     const next=raw<=capacity.low+.05?capacity.low:Math.max(capacity.low,Math.round(raw))
     if(e.currentTarget.matches(':active'))D(next);else commit(next)
    }}
    onPointerUp={()=>{if(draft!==null)commit(draft)}} onPointerCancel={()=>D(null)}
    onBlur={()=>{if(draft!==null)commit(draft)}}/>
   <div className="compactActions">
    <button className="compactNow" disabled={locked||!a.s.model_id||!['api','chatgpt'].includes(a.s.model_mode)}
     title={t('调用模型生成摘要，会消耗用量。','Generate a summary using model tokens.')} onClick={()=>compact('model')}>{t('模型压缩','Model summary')}</button>
    <button className="compactNow" disabled={locked} onClick={()=>compact('local')}
     title={t('本机整理历史，不调用模型。','Trim locally without calling a model.')}>{t('本地精简','Trim locally')}</button>
   </div>
   {a.compacting?<small role="status">{t('正在压缩…','Compacting…')}</small>:record&&<div className="compactStats" role="status">
    <small>{record.automatic?t('上次自动压缩','Last auto-compaction'):t('上次手动压缩','Last manual compaction')} · {record.method==='model'?t('模型压缩','Model summary'):t('本地精简','Local trim')}</small>
    {record.summary&&<button onClick={()=>info('context_summary')}>{record.summary_end!=null?t('此前摘要','Prior summary'):t('查看摘要','View summary')}<ChevronRight/></button>}
   </div>}
  </section>
 </div>,doc.querySelector('.shell')||doc.body)
}
