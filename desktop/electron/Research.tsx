import React,{useEffect,useState} from 'react'
import {ArrowUpRight,ChevronDown,Plus,ClipboardCheck,FilePlus2,FileText,FlaskConical,Folder,FolderOpen,Lightbulb,RefreshCw,ScrollText,SlidersHorizontal,Workflow,X} from 'lucide-react'
import './research.css'
import {FileTree} from './components/FileTree'
import {ResearchMaterials,useMaterials} from './components/ResearchMaterials'
import {ResearchPipeline,pipelineRequest} from './ResearchPipeline'
import {LimitFields,LimitEditorModal} from './ResearchLimits'
import {ResearchImage} from './RichText'

const filename=(path:string)=>path.split(/[\\/]/).pop()

function modelOptions(a,state){
 const entries=(a.profiles?.items||[]).map(x=>({
  ...x,choices:[...new Set([x.model,x.default_model,x.saved_model,...(x.models||[]),...(a.available?.[x.id]||[])])]
    .filter(m=>m&&!x.removed_models?.includes(m))
 }))
 if(state.antigravity)entries.unshift({id:'antigravity',label:'Antigravity',
   choices:a.info.research_models?.models?.length?a.info.research_models.models:[state.antigravity]})
 return entries
}

function Team({a,t,info,send,draft,change,entries,team}){
 const [loading,Load]=useState('')
 useEffect(()=>{Load('')},[a.info.research_models,a.discovery])
 const setTeam=(i,pick)=>{
  if(i===0)return change({author:pick})
  const reviewers=draft.reviewers.slice()
  if(pick)reviewers[i-1]=pick
  else reviewers.splice(i-1,1)
  change({reviewers})
 }
 const selected=pick=>team.some(x=>x.id===pick.id&&x.model===pick.model)
 const next=entries.flatMap(x=>x.choices.map(model=>({id:x.id,model}))).find(p=>!selected(p))
 return <section className="card researchTeam col">
  <div className="flex"><b className="grow">{t('模型分工','Writing team')}</b>
   <button disabled={!next||team.length>=7} onClick={()=>change({reviewers:[...draft.reviewers,next]})}>
    <Plus/>{t('添加审阅','Add reviewer')}</button></div>
  {team.map((pick,i)=>{
   const entry=entries.find(x=>x.id===pick.id)
   const agy=pick.id==='antigravity'
   const choices=[...new Set([...(entry?.choices||[]),pick.model])]
   const role=i?t('审阅 ','Review ')+i:t('主笔','Lead')
   const providerLabel=entry?.label||(pick.id==='current'?t('当前对话','Current chat'):t('未连接','Unavailable'))
   return <div className="researchPick" key={i}>
    <div className="researchPickHead"><small className="grow">{role}</small>
     {entry&&<button className="icon" aria-label={t('获取模型','Load models')} title={t('获取模型','Load models')} disabled={!!loading}
      onClick={()=>{Load(pick.id);agy?info('research_models'):send('desktop_profile_models',{id:pick.id})}}>
      <RefreshCw className={loading===pick.id?'loadingModels':''}/></button>}
     {i>0&&<button className="icon" aria-label={t('移除审阅','Remove reviewer')} title={t('移除审阅','Remove reviewer')} onClick={()=>setTeam(i,null)}><X/></button>}
    </div>
    <div className="researchPickSelects">
     <div className="researchSelect"><span title={providerLabel}>{providerLabel}</span><ChevronDown/>
      <select value={pick.id} aria-label={role+t('供应商',' provider')} onChange={e=>{
       const x=entries.find(v=>v.id===e.target.value)
       const model=x.choices.find(m=>!selected({id:x.id,model:m}))??x.choices[0]
       setTeam(i,{id:x.id,model})
      }}>
       {!entry&&<option value={pick.id}>{pick.id==='current'?t('当前对话','Current chat'):t('连接已移除','Unavailable')}</option>}
       {entries.map(x=><option key={x.id} value={x.id}>{x.label}</option>)}
      </select></div>
     <div className="researchSelect"><span title={pick.model||t('默认模型','Default model')}>{pick.model||t('默认模型','Default model')}</span><ChevronDown/>
      <select aria-label={role+t('模型',' model')} value={pick.model} title={pick.model} onChange={e=>setTeam(i,{id:pick.id,model:e.target.value})}>
       {choices.map(m=><option key={m} value={m}>{m||t('默认模型','Default model')}</option>)}
      </select></div>
    </div>
   </div>
  })}
  {a.info.research_models?.models?.length===0&&<small>{t('获取失败，请检查 Antigravity 登录状态。','Check Antigravity sign-in.')}</small>}
  {team.length>1&&<div className="flex wrap"><small className="grow">{t('审阅意见分别保存，主笔负责修订。','Lead drafts and revises after independent review.')}</small>
    {team.length>2&&<div className="researchSegments">{[[false,t('串行','Serial')],[true,t('并行','Parallel')]].map(([key,name])=>
      <button key={name} aria-pressed={draft.parallel===key} onClick={()=>change({parallel:key})}>{name}</button>)}</div>}
  </div>}
 </section>
}

export function Research({a,t,info,send,browse,close,sendTask,update,view,reveal,openPipeline}){
 const options=[
  ['auto',RefreshCw,t('自主迭代','Research cycle')],
  ['outline',Lightbulb,t('研究设计','Study design')],
  ['start',FlaskConical,t('假设检验','Test a hypothesis')],
  ['draft',FileText,t('论文草稿','Manuscript')],
  ['review',ClipboardCheck,t('稿件审阅','Review')]
 ]
 const draft={action:'auto',question:'',reviewers:[],parallel:true,files:[],history:false,run:'',data:'',query:'',limit:3,minutes:30,budget:null,question_batches:2,workflow_id:'',language:t('zh','en'),...a.researchDrafts?.[a.inputKey]}
 const change=patch=>update({...draft,...patch})
 const [replace,Replace]=useState(false)
 const [reason,Reason]=useState('')
 const [selected,Select]=useState('')
 const [decision,Decide]=useState('')
 const [draftBusy,setDraftBusy]=useState(false)
 const [draftErr,setDraftErr]=useState('')
 const previewVersion=React.useRef(0)
 useEffect(()=>()=>{previewVersion.current++},[a.sid,a.cwd])
 const state=a.info.research?.workspace===a.cwd?a.info.research:{}
 const entries=modelOptions(a,state)
 const active=entries.find(x=>x.active)
 const author=draft.author||{id:active?.id||'current',model:active?.model||''}
 const team=[author,...draft.reviewers]
 const duplicate=new Set(team.map(p=>JSON.stringify([p.id,p.model]))).size!==team.length
 const missing=team.some(p=>p.id!=='current'&&!entries.some(e=>e.id===p.id))
 const runs=state.runs||[]
 const run=runs.find(r=>r.run_id===selected)
 const completed=runs.filter(r=>r.state==='completed')
 const test=draft.action==='start'
 const direct=a.s.automatic&&!a.s.plan_mode
 const hasPlan=!!a.steps?.length
 const name=options.find(x=>x[0]===draft.action)[2]
 const hasRun=completed.some(x=>x.run_id===draft.run)
 const auto=draft.action==='auto'
 const canWrite=auto||draft.action==='outline'||hasRun||draft.files.length>0
 const materials=useMaterials(a,t,draft,change,auto)
 const locked=a.busy||a.designBusy||!a.ready||!!a.attaching[a.inputKey]||!!a.submitting[a.inputKey]
 const formLocked=locked||draftBusy||(!test&&(materials.pending||!!materials.problem||!!materials.error))
 const add=()=>browse(a.cwd,path=>change({data:path}))
 const {composerQuestion,seenReferences,ignoredReferences,materialRoots,materialFilter,...submission}=draft
 const request={...submission,...(materials.items.length||seenReferences?{source_references:draft.files}:{}),author,parallel:team.length>2&&draft.parallel,run:hasRun?draft.run:'',replace}
 const runAction=(action,extra,title)=>sendTask({action,replace,...extra,message:title,execute:direct})
 const start=()=>{
  const message=auto?draft.question.trim()||t('根据所选材料自主研究','Research the selected materials'):name+' · '+draft.question.trim()
  sendTask({...request,message,execute:direct})
 }
 const refresh=()=>info('research')
 useEffect(()=>{refresh();send('desktop_profiles');send('desktop_workflows',{action:'list'});info('research_pipeline')},[a.cwd,a.sid])
 const pstats=a.info.research_pipeline?.workspace===a.cwd?a.info.research_pipeline.stats:null
 const canAuto=!!(draft.question.trim()||draft.files.length||hasRun||draft.workflow_id)&&!duplicate&&!missing
 const previewFlow=async()=>{
  const version=++previewVersion.current
  setDraftBusy(true);setDraftErr('')
  try{
   const message=draft.question.trim()||t('根据所选材料自主研究','Research the selected materials')
   const res=await pipelineRequest('draft',{...request,action:'draft',message,workspace:a.cwd,session:a.sid})
   if(version===previewVersion.current)openPipeline?.(res.active_draft?.draft_id||'')
  }catch(e){if(version===previewVersion.current)setDraftErr(e.message||String(e))}
  finally{if(version===previewVersion.current)setDraftBusy(false)}
 }
 return <section className="research scroll">
  <div className="flex researchTitle"><h2 className="grow">{t('自主研究','Research')}</h2>
   <small className="clip" title={a.cwd}><Folder/>{filename(a.cwd)}</small>
   <button className="icon" title={t('刷新记录','Refresh')} onClick={refresh}><RefreshCw/></button>
   {close&&<button className="icon" aria-label={t('关闭','Close')} onClick={close}><X/></button>}
  </div>
  <div className="researchModes">{options.map(([id,I,label]:any)=>
      <button key={id} aria-pressed={draft.action===id} onClick={()=>change({action:id})}><I/>{label}</button>)}</div>
  <div className="researchGrid">
   <div className="col">
    <section className="card col researchForm">
     <div className="flex"><b className="grow">{test?t('要检验的假设','Hypothesis'):t('研究问题与要求','Question and instructions')}</b>
      {!test&&<div className="researchSegments" role="group" aria-label={t('输出语言','Language')}>
       {['zh','en'].map(language=><button key={language} aria-pressed={draft.language===language}
        onClick={()=>change({language})}>{language==='zh'?'中文':'English'}</button>)}
      </div>}
     </div>
     <textarea rows={5} value={draft.question} maxLength={4000} onChange={e=>change({question:e.target.value})}
       placeholder={auto?t('研究方向、参考论文、目标期刊或迭代轮数。选择材料后可留空。','Topic, journal, papers or round limit. Optional with sources.'):test?t('描述预测目标、比较对象和预期差异','Describe the outcome and comparison'):draft.action==='review'?t('例如，检查结论是否超出了数据能支持的范围','Check which claims exceed the evidence'):t('描述你希望回答的问题，或指定要撰写的章节','Describe your research question or the sections to write')}/>
     {test?<><label>{t('检索词','Search terms')}<input className="grow" value={draft.query} placeholder={t('可选，英文关键词','Optional English keywords')} onChange={e=>change({query:e.target.value})}/></label>
      <button className="outline selfStart" onClick={add}><FilePlus2/>{filename(draft.data)||t('选择项目数据表','Select project table')}</button>
      <small>{t('需要 CSV 或 TSV，包含 40–4000 行完整且独立的观测。研究引擎使用单独配置的作者和审阅模型。','Use CSV or TSV with 40–4,000 complete independent observations. The research engine uses separately configured author and reviewer models.')}</small>
      {state.configured===false&&<small>{t('未找到 research.json。可先用当前对话模型完成研究设计。','No research.json found. Study design is available with the current model.')}</small>}
     </>:<>
      <ResearchMaterials {...{a,t,browse,change,auto,materials}}/>
      {completed.length>0&&<select aria-label={t('引用研究','Include study')} value={hasRun?draft.run:''} onChange={e=>change({run:e.target.value})}><option value="">{t('引用已完成的研究（可选）','Include completed research (optional)')}</option>{completed.map(x=><option key={x.run_id} value={x.run_id}>{x.question}</option>)}</select>}
      {auto&&<small>{t('自主迭代还支持 PDF、PNG 和 JPEG。单份上限 32 MB，合计 256 MB。','For research cycles, add PDFs, PNGs or JPEGs up to 32 MB each and 256 MB total.')}</small>}
      <small>{t('支持 Markdown、TXT、TSV、CSV、JSON、BibTeX 和 LaTeX，文本合计 96 KB。','Use Markdown, TXT, TSV, CSV, JSON, BibTeX or LaTeX. Up to 96 KB of text in total. Writing and review require sources or a completed study.')}</small>
      <label><input type="checkbox" checked={draft.history} onChange={e=>change({history:e.target.checked})}/>{t('附上最近 6 条对话的节选','Include excerpts from up to six recent messages')}</label>

      {duplicate&&<small role="alert">{t('每个角色请选择不同的模型。','Choose a different model for each role.')}</small>}
      {missing&&<small role="alert">{t('连接已移除，请重新选择模型。','Select an available model.')}</small>}
      {!canWrite&&<small>{t('请选择项目材料或已完成的研究。','Choose sources or a completed study.')}</small>}
      {auto&&<LimitFields t={t} values={draft} onChange={change}/>}
      <div className="researchNote"><small>{t('所选模型会收到要求和材料。各版文稿保存在项目的 manuscripts 目录。','All selected models receive the request and sources. Versions are saved under manuscripts.')}</small></div>
     </>}
     {auto&&<div className="researchNote col ppPreStartNote">
      <div className="flex wrap"><b className="grow">{t('流程与技能','Pipeline & step skills')}</b>
       {pstats&&<small className="muted">{pstats.steps_with_skills} {t('步已绑技能 · ','bound · ')}{pstats.steps_customized} {t('步自定义','custom')}</small>}
       <button type="button" onClick={()=>openPipeline&&openPipeline('')}><Workflow/>{t('配置流程与技能','Flow & skills')}</button>
      </div>
      <label>{t('分析工作流','Analysis workflow')}<select aria-label={t('分析工作流','Analysis workflow')} value={draft.workflow_id} onChange={e=>change({workflow_id:e.target.value})}><option value="">{t('不附加工作流','No workflow')}</option>{(a.workflows||[]).map(w=><option key={w.id} value={w.id}>{w.name}</option>)}</select></label>
      <small>{t('启动时使用当前流程。可先预览各步骤的技能与验收条件。','Start with the current flow or preview step skills and checks first.')}</small>
     </div>}
     {auto&&draftErr&&<div className="ppError" role="alert">{draftErr}</div>}
     {hasPlan&&test&&<label><input type="checkbox" checked={replace} onChange={()=>Replace(!replace)}/>{t('替换当前待审计划','Replace the pending plan')}</label>}
     <div className="researchActions">
     {auto?<>
      <button className="primary" onClick={start} disabled={formLocked||!canAuto}>
       {a.s.plan_mode?t('保存研究草案','Save research draft'):t('启动自主研究','Start research')}<ArrowUpRight/></button>
      <button className="outline" onClick={previewFlow} disabled={formLocked||!canAuto}>
       {draftBusy?t('正在生成预览…','Building preview…'):t('预览流程','Preview flow')}</button>
     </>:<button className="primary" onClick={start} disabled={formLocked||(!draft.question.trim()&&!(auto&&(draft.files.length||hasRun)))||(test?(!draft.data||!state.configured||hasPlan&&!replace):!canWrite||duplicate||missing)}>
      {test?direct?t('运行假设检验','Run hypothesis test'):t('在项目对话中预览计划','Preview in project chat'):t('在项目对话中生成','Generate in project chat')+' · '+(team.length===1?1:team.length+1)+t(' 次调用',' calls')}<ArrowUpRight/></button>}
     </div>
    </section>
   </div>
   <div className="col">
    {!test&&<Team {...{a,t,info,send,draft,change,entries,team}}/>}
    <div className="card col researchList">
     <div className="flex"><ScrollText/><b className="grow">{t('研究记录','Research history')}</b><small>{runs.length}</small></div>
     {a.info.research?.error&&<small>{a.info.research.error}</small>}
     {!runs.length&&<small>{t('本项目暂无研究记录。完成的研究可作为论文材料。','Completed studies in this project can be used as sources.')}</small>}
     {runs.map(x=><button key={x.run_id} className={'researchRow '+(x===run?'active':'')} onClick={()=>{Select(x.run_id);Decide('')}}>
       <span>{x.question}</span><small>{x.state} · {x.stage}</small></button>)}
     {run&&<><small className="break">{run.run_id}</small><select value={decision} onChange={e=>Decide(e.target.value)}>
      <option value="">{t('选择操作','Choose action')}</option>
      {[['report','查看报告'],['audit','核查证据'],['status','任务状态'],['usage','用量统计'],['continue','继续研究'],['retry','重试'],['pause','暂停'],['approve','批准'],['reject','拒绝'],['cancel','取消研究']].map(([k,zh])=><option key={k} value={k}>{t(zh,k)}</option>)}</select>
      {decision&&<input value={reason} onChange={e=>Reason(e.target.value)} placeholder={t('操作理由','Reason')}/>}
      {hasPlan&&<label><input type="checkbox" checked={replace} onChange={()=>Replace(!replace)}/>{t('替换当前待审计划','Replace pending plan')}</label>}
      <button disabled={locked||!decision||hasPlan&&!replace||(!['continue','report','audit','status','usage'].includes(decision)&&!reason.trim())}
       onClick={()=>runAction(decision,{run:selected,reason},run.question+' · '+decision)}>{direct?t('执行所选操作','Run action'):t('在对话中预览','Preview in chat')}</button>
     </>}
    </div>
    {state.projects?.length>0&&<div className="card col researchList"><b>{t('已注册研究','Registered projects')}</b>
      {state.projects.map(x=><button key={x.id} disabled={locked||hasPlan&&!replace} onClick={()=>runAction('project',{project:x.id},x.question)}>{x.id} · {x.kind}<ArrowUpRight/></button>)}
      {hasPlan&&<label><input type="checkbox" checked={replace} onChange={()=>Replace(!replace)}/>{t('替换当前待审计划','Replace pending plan')}</label>}
    </div>}
    {state.warning&&<small>{t('请检查研究注册文件和清单路径。','Check the research registry and manifest paths.')}</small>}
    <div className="card col researchList"><div className="flex"><FileText/><b>{t('项目文稿','Manuscripts')}</b></div>
      {!state.documents?.length&&<small>{t('研究设计、草稿和审阅意见会显示在这里。','Outlines, drafts and reviews appear here.')}</small>}
      {state.documents?.map(n=><div key={n} className="flex"><button title={n} className="clip grow" onClick={()=>view(n)}>{n}</button>
        <button className="icon" title={t('定位文件','Reveal file')} onClick={()=>reveal(n)}><FolderOpen/></button>
        <button className="icon" title={t('用于审阅','Review')} disabled={materials.pending||draftBusy} onClick={()=>materials.review(n)}><ClipboardCheck/></button></div>)}
    </div>
   </div>
  </div>
 </section>
}

const statusNames={
 running:['进行中','Running'],completed:['已完成','Completed'],limit:['达到上限','Limit reached'],
 failed:['调用中断','Interrupted'],blocked:['等待证据','Evidence needed'],paused:['已暂停','Paused'],cancelled:['已取消','Cancelled']
}
function clock(ts){
 return new Date(ts*1000).toLocaleTimeString('zh-CN',{timeZone:'Asia/Shanghai',hour12:false})
}
export function ResearchProgress({a,t,info,jump,view,reveal,browse,changeView}){
 const [choice,Choose]=useState('')
 const [editLimits,setEditLimits]=useState(false)
 const [now,Tick]=useState(Date.now())
 const data=a.info.research?.workspace===a.cwd?a.info.research:{}
 const jobs=[...(data.cycles||[])]
 const latest=a.liveResearch
 if(latest?.workspace===a.cwd){
  const at=jobs.findIndex(x=>x.id===latest.id)
  if(at<0||latest.updated>=jobs[at].updated){
   if(at>=0)jobs.splice(at,1)
   jobs.unshift(latest)
  }
 }
 const job=jobs.find(x=>x.id===choice)||jobs.find(x=>x.session===a.sid)||jobs[0]
 const live=job?.state==='running'
 useEffect(()=>{info('research')},[a.cwd])
 useEffect(()=>{
  if(!live)return
  const timer=setInterval(()=>Tick(Date.now()),1000)
  return ()=>clearInterval(timer)
 },[live])
 const elapsed=Math.floor((job?.elapsed||0)+(live?Math.max(0,now/1000-job.updated):0))
 const title=x=>t(...(statusNames[x]||[x,x]))
 const events=job?.events||[]
 const timeline=events.filter(x=>x.model==null).slice().reverse()
 const images=(job?.files||[]).filter(n=>n.endsWith('.png'))
 const plates=images.filter(n=>/-Fig\d+(?:-v\d+)?\.png$/.test(n))
 const [round,chooseRound]=useState('')
 const pdfs=job?.files?.filter(n=>/-draft(?:-v\d+)?\.pdf$/.test(n))||[]
 const versions=[...new Set(pdfs.map(n=>n.split('-')[2]))].sort().reverse()
 const current=versions.includes(round)?round:versions[0]
 const figures=(plates.length?plates:images).filter(n=>!current||n.split('-')[2]===current)
 const openPDF=n=>window.oggi.call('researchPDF',n)
 const versionLabel=r=>r==='supp'?t('补充分析','Supplement'):t('第 '+Number(r.slice(1))+' 轮','Round '+Number(r.slice(1)))
 const discovery=job?.files?.some(n=>n.endsWith('-landscape.md'))
 const outputs=(job?.files||[]).filter(n=>!images.includes(n.replace(/\.(svg|pdf)$/i,'.png')))
 const viewMode=a.researchViewMode||(job?'timeline':'flow')
 const currentPdf=current?pdfs.filter(n=>n.split('-')[2]===current).at(-1):''
 const overviewCard=job&&<section className="card overview">
  <div className="flex wrap"><span className={'jobState '+job.state}>{title(job.state)}</span>
   <b className="grow break">{job.stage}</b><button disabled={a.busy&&job.session!==a.sid} onClick={()=>jump(job.session)}>{t('回到对话','Open chat')}<ArrowUpRight/></button>
  </div>
  <p>{job.goal||t('根据所选材料提出假设','Discover hypotheses from sources')}</p>
  {discovery&&<div className="flex wrap studyPapers">{outputs.filter(n=>/-(landscape|mechanisms|questions-\d+)\.md$/.test(n)).map(n=>
    <button className="outline" key={n} onClick={()=>view(n)}><FileText/>{n.endsWith('-landscape.md')?t('检索范围','Sources'):n.endsWith('-mechanisms.md')?t('机制与反例','Mechanisms'):t('选题审核 ','Review ')+n.match(/questions-(\d+)/)?.[1]}</button>)}</div>}
  <div className="jobStats">{[[t('迭代轮次','Round'),job.limit==null?job.round+' / ∞':job.round+' / '+job.limit],[t('运行时间','Elapsed'),Math.floor(elapsed/60)+t(' 分 ','m ')+elapsed%60+t(' 秒','s')],[t('模型调用','Calls'),job.calls],['Tokens',job.tokens.toLocaleString()+(job.budget?' / '+job.budget.toLocaleString():'')]].map(([name,value])=><div key={name}><small>{name}</small><b>{value}</b></div>)}</div>
  <div className="jobLimitBar flex wrap"><small className="grow">{t('上限：','Limits: ')}{job.limit==null?t('轮数不限','unlimited rounds'):t('最多 '+job.limit+' 轮','max '+job.limit+' rounds')}{' · '}{job.minutes==null?t('时间不限','unlimited time'):t(job.minutes+' 分钟',job.minutes+' min')}{' · '}{job.budget?t(job.budget.toLocaleString()+' tokens',job.budget.toLocaleString()+' tokens'):t('Token 不限','unlimited tokens')}</small>
   <button onClick={()=>setEditLimits(true)}><SlidersHorizontal/>{t('调整上限','Adjust limits')}</button></div>
  {!!job.unknown&&<small>{job.unknown}{t(' 次调用未报告完整用量',' calls without usage')}</small>}
 </section>
 const modelCard=job&&<section className="card col"><b>{t('模型进度','Model activity')}</b>
  {job.models.map((label,i)=>{
   const ev=events.findLast(x=>x.model===i)
   return <div className="actor" key={i}><small>{i?t('审阅 ','Reviewer ')+i:t('主笔','Lead')}</small><span>{label}</span>
     <small>{ev?ev.stage+' · '+(live||ev.detail!=='运行中'?ev.detail:title(job.state)):t('等待中','Waiting')}</small></div>
  })}</section>
 const figuresCard=job&&figures.length>0&&<section className="card col researchCharts"><b>{t('论文图件','Figures')} · {figures.length}</b>
  {figures.map((name,i)=><div key={name}>
   <ResearchImage name={name} alt={'Figure '+(i+1)}/>
   <div className="flex"><small className="grow">{t('图 ','Fig. ')}{i+1}</small>
   {['pdf','svg','png'].map(ext=><button key={ext} onClick={()=>ext==='pdf'?openPDF(name.replace(/png$/,ext)):reveal(name.replace(/png$/,ext))}>{ext.toUpperCase()}</button>)}</div>
  </div>)}</section>
 const outputsCard=job&&<section className="card col researchList"><b>{t('分析与文稿','Outputs')} · {outputs.length}</b>
  {!job.files.length&&<small>{t('生成后可在这里查看。','Files appear here as they are saved.')}</small>}
  {!!outputs.length&&<div className="materialTree outputsTree"><FileTree root={a.cwd+'/manuscripts'} t={t} hidden remember={'artifacts:'+a.cwd+job.id}
   entries={outputs.slice().reverse().map(n=>({name:n,path:n,folder:false,label:n.replace(/^research-[a-f0-9]+-supp-/,t('补充分析 · ','Supplement · ')).replace(/-code-review.md$/,t('-代码复核','-Code review')).replace(/^research-[a-f0-9]+-r0?(\d+)-/,t('第 $1 轮 · ','Round $1 · ')).replace('landscape.md',t('文献筛选','Study selection')).replace('mechanisms.md',t('机制与反例','Mechanisms')).replace(/prior-art-(\d+)\.md$/,t('独立查新 $1','Prior art $1')).replace(/questions-(\d+).md$/,t('选题审核 $1','Question review $1')).replace('draft.pdf',t('论文 PDF','Manuscript PDF')).replace('draft.tex',t('LaTeX 源文件','LaTeX source')).replace('draft.md',t('工作稿','Draft')).replace('review.md',t('审阅意见','Review'))}))}
   onPick={({path:n,folder})=>{if(!folder)n.endsWith('.md')?view(n):n.endsWith('.pdf')?openPDF(n):reveal(n)}}
   action={r=><button className="icon" onClick={()=>reveal(r.path)} title={t('定位文件','Show in folder')}><FolderOpen/></button>}/></div>}</section>
 return <>
 <section className="research scroll monitor">
  <header className="flex researchTitle"><h2 className="grow">{t('自主研究','Research')}</h2>
   <small title={a.cwd} className="clip"><Folder/>{filename(a.cwd)}</small>
   <button className="icon" title={t('刷新进度','Refresh')} onClick={()=>info('research')}><RefreshCw/></button>
  </header>
  {jobs.length>1&&<div className="flex wrap jobSwitch">{jobs.map(j=><button className={job===j?'active':''} key={j.id} title={j.goal} onClick={()=>Choose(j.id)}>
   <span className="clip">{j.goal||t('项目研究','Project study')}</span><small>{title(j.state)}</small></button>)}</div>}
  {a.info.research?.error&&<small>{a.info.research.error}</small>}
  <div className="ppViewBar"><div className="researchSegments">
   <button aria-pressed={viewMode==='timeline'} onClick={()=>changeView&&changeView('timeline')}>{t('迭代时间线','Activity timeline')}</button>
   <button aria-pressed={viewMode==='flow'} onClick={()=>changeView&&changeView('flow')}>{t('流程与技能','Flow & skills')}</button>
  </div>
   {viewMode==='flow'&&!job&&<button className="outline" onClick={()=>jump(a.sid)}>{t('返回项目对话','Back to chat')}<ArrowUpRight/></button>}
  </div>
  {job&&overviewCard}
  {viewMode==='flow'?<>
   <ResearchPipeline a={a} t={t} job={job} view={view} reveal={reveal} browse={browse} onGoChat={(id=a.sid)=>jump(id)}/>
   {job&&<div className="researchGrid ppBottomGrid"><div className="col">{modelCard}{outputsCard}</div><div className="col">{figuresCard}</div></div>}
  </>:!job?<div className="researchBlank"><FlaskConical/><h2>{t('暂无自主研究任务','No research runs yet')}</h2>
   <p>{t('在项目对话里说明研究目标、参考论文或目标期刊。这里会显示每轮进度。','Describe your goal in project chat. Follow each round here.')}</p>
   <button className="outline" onClick={()=>jump(a.sid)}>{t('返回项目对话','Back to chat')}<ArrowUpRight/></button></div>:
   <>
    {current&&<section className="flex card plateVersion">
     <b className="grow">{t('论文与图版','Manuscript and figures')}</b>
     <select aria-label={t('选择文稿版本','Manuscript version')} value={current} onChange={e=>chooseRound(e.target.value)}>
      {versions.map(v=><option key={v} value={v}>{versionLabel(v)}</option>)}
     </select>
     <button className="primary" onClick={()=>openPDF(currentPdf)}>{t('打开 PDF','Open PDF')}</button>
     <button onClick={()=>reveal(currentPdf.replace(/pdf$/,'tex'))}>LaTeX</button>
    </section>}
    <div className="researchGrid">
     <section className="card col timeline"><b>{t('迭代记录','Activity')}</b>
      {timeline.map((ev,i)=><div key={timeline.length-i} className="event"><div className="flex"><small>{t('第 ','Round ')}{ev.round}{t(' 轮','')}</small>
       <b className="grow">{ev.stage}</b><small>{clock(ev.time)}</small></div>
       {ev.detail&&<p>{ev.detail}</p>}</div>)}
     </section>
     <div className="col">{outputsCard}{modelCard}{figuresCard}</div>
    </div>
   </>}
  {!!data.runs?.length&&<section className="card col studyProgress"><b>{t('假设检验记录','Hypothesis tests')}</b>{data.runs.map(x=><div className="flex" key={x.run_id}><span className="grow break">{x.question}</span><small>{x.state} · {x.stage}</small></div>)}</section>}
 </section>
 {editLimits&&job&&<LimitEditorModal a={a} t={t} job={job} info={info} onClose={()=>setEditLimits(false)}/>}
 </>
}
