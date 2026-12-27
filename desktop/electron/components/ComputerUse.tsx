import React,{useEffect,useState} from 'react'
import {Activity,ArrowUpRight,Check,ChevronRight,Globe,MousePointer2,Monitor,Pause,RefreshCw,Settings2,Square,X} from 'lucide-react'
import './computer-use.css'

const {call,platform}=window.oggi
export function computerAction(op,t){
 const rows={open:['打开','Open'],observe:['读取窗口','Inspect'],click:['点击','Click'],type:['输入','Type'],
  scroll:['滚动','Scroll'],drag:['拖动','Drag'],select:['选择','Select'],wait:['等待','Wait'],
  key:['按键','Key'],list:['查看应用','List apps'],windows:['查看窗口','List windows'],back:['后退','Back'],
  forward:['前进','Forward'],close:['释放窗口','Release'],upload:['上传文件','Upload'],
  screenshot:['截图','Capture'],status:['检查状态','Status']}
 return rows[op]?t(...rows[op]):t('电脑操作','Computer Use')
}
const control=(a,command)=>call('computerControl',{command,session:a.sid,workspace:a.cwd})
function stateName(s,t){
 if(s.paused)return t('已接管','User control')
 if(s.busy)return computerAction(s.steps.at(-1)?.op,t)
 if(s.active)return t('正在处理','Working')
 if(s.steps.at(-1)?.status==='failed')return t('操作未完成','Action failed')
 return t('最近操作','Last action')
}
function Controls({a,t,s}){
 return <>
  {s.backend==='browser'&&s.open&&<button onClick={()=>control(a,'show')}><ArrowUpRight/>{t('显示网页','Show browser')}</button>}
  {s.active&&<button onClick={()=>control(a,'stop')}><Pause/>{t('接管','Take over')}</button>}
 </>
}

export function ComputerStrip({a,t,inspect}){
 const s=a.computer
 const [hidden,hide]=useState(false)
 useEffect(()=>{if(s?.active)hide(false)},[s?.active])
 if(!s||s.session!==a.sid||s.workspace!==a.cwd||!s.steps?.length||hidden||a.prefs.computerUse===false||!s.backend)return null
 const Icon=s.backend==='browser'?Globe:Monitor
 return <div className="cuStrip flex" aria-live="polite">
  <button className="grow" onClick={inspect} title={t('查看电脑操作','Inspect Computer Use')}>
   {s.preview?<img src={s.preview} alt=""/>:<Icon/>}
   <span className="clip"><b>{t('电脑操作','Computer Use')}</b> · {stateName(s,t)}{s.title&&' · '+s.title}</span>
   <ChevronRight/>
  </button>
  <Controls {...{a,t,s}}/>
  {!s.active&&<button className="icon" title={t('隐藏操作栏','Dismiss toolbar')} aria-label={t('隐藏操作栏','Dismiss toolbar')} onClick={()=>hide(true)}><X/></button>}
 </div>
}

export function ComputerPanel({a,t,settings}){
 const s=a.computer
 const active=s&&s.workspace===a.cwd&&s.session===a.sid&&s.steps?.length
 return <div className="cuRoom col">
  <div className="flex wrap">
   <b className="grow clip">{active?stateName(s,t):t('使用方法','How to use')}</b>
   {active&&<Controls {...{a,t,s}}/>}
   <button onClick={settings}><Settings2/>{t('设置','Settings')}</button>
  </div>
  {active?<div className="cuReview scroll">
   {s.preview&&<figure><img src={s.preview} alt={s.title||t('目标窗口','Target window')}/>
     <figcaption>{s.title}</figcaption></figure>}
   <div className="flex"><Activity/><strong>{t('本轮操作','Actions this turn')}</strong>
    <span className="grow"/>{s.open&&<button onClick={()=>control(a,'close')}><Square/>{t('结束控制','Release')}</button>}
   </div>
   {[...s.steps].reverse().map((step,i)=><div key={step.started+'-'+i} className={'cuStep '+step.status}>
     <b>{computerAction(step.op,t)}</b><span>{step.message||''}{step.files?.length?' · '+step.files.join(', '):''}</span>
     {step.status==='running'?<small>{t('进行中','Running')}</small>:step.status==='failed'?<small>{t('失败','Failed')}</small>:
      <small>{(step.ms/1000).toFixed(1)} s <Check/></small>}
   </div>)}
  </div>:<div className="cuHelp">
   <MousePointer2/>
   <h3>{a.prefs.computerUse===false?t('电脑操作已关闭','Computer Use is off'):t('在对话中直接描述任务','Describe your task in chat')}</h3>
   <p>{t('例如，打开项目中的 HTML 报告，筛选样本，导出 CSV 并核对行数。','For example, open a project HTML report, filter samples, export CSV and check the row count.')}</p>
   {!a.s.automatic&&<small>{t('当前项目未启用自动执行。','Automatic execution is off in this project.')}</small>}
  </div>}
 </div>
}

export function ComputerSettings({a,t,pref}){
 const [system,info]=useState<any>(null),[pending,wait]=useState(false),[issue,fail]=useState('')
 async function check(permission?){
  if(pending)return
  wait(true);fail('')
  try{info(await call('computerSystem',permission))}
  catch(e){fail(e.message||String(e))}
  finally{wait(false)}
 }
 const enabled=a.prefs.computerUse!==false
 useEffect(()=>{if(enabled&&platform==='darwin')check()},[enabled])
 function toggle(key,title,description,defaultOn=true){
  return <label className="row flex"><span className="grow">{title}<small className="block">{description}</small></span>
   <input aria-label={title} type="checkbox" className="switch" checked={a.prefs[key]??defaultOn} onChange={e=>pref({[key]:e.target.checked})}/>
  </label>
 }
 return <div className="cuSettings">
  <div className="card">
   {toggle('computerUse',t('启用电脑操作','Enable Computer Use'),t('在项目对话中操作独立浏览器和支持的本地应用。规划模式不会执行操作。','Use an isolated browser and supported apps from chat. Planning mode never acts.'))}
   {enabled&&<>
    {toggle('computerPreview',t('显示操作预览','Action preview'),t('每步完成后在本机显示窗口缩略图。','Show a local thumbnail after each step.'))}
    {toggle('computerVision',t('允许视觉模型查看截图','Allow visual models to see captures'),t('仅在模型请求时发送目标窗口截图。关闭后使用控件和文字。','Only send the target window image when requested. Turn off to use controls and text.'))}
    {toggle('computerShow',t('自动显示浏览器窗口','Show browser automatically'),t('关闭时仍能在操作栏打开网页。','When off, use the toolbar to reveal the page.'),false)}
   </>}
  </div>
  {enabled&&platform==='darwin'&&<section className="card">
   <div className="flex"><b className="grow">{t('Mac 应用','Mac apps')}</b>
    <button disabled={pending} onClick={()=>check()}><RefreshCw/>{t('刷新状态','Refresh')}</button></div>
   {issue&&<p role="alert">{issue}</p>}
   {system?.available===false&&<p>{t('当前安装包缺少 Mac 辅助程序。','The Mac helper is missing.')}</p>}
   {system?.available&&['accessibility','screenCapture'].map(key=><div className="flex row" key={key}>
    <span className="grow">{key==='accessibility'?t('辅助功能','Accessibility'):t('屏幕录制','Screen Recording')}</span>
    {system[key]?<small><Check/>{t('已允许','Allowed')}</small>:<button disabled={pending} onClick={()=>check(key)}>{t('申请系统权限','Request system access')}</button>}
   </div>)}
   {system?.sessionLocked&&<small>{t('屏幕已锁定。','Screen is locked.')}</small>}
   <small>{t('独立浏览器不需要上述权限。鼠标或键盘接管目标窗口时，当前自动操作会停止。','The isolated browser needs neither permission. Interacting with the target window stops automation.')}</small>
  </section>}
 </div>
}
