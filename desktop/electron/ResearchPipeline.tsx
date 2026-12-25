import {shortcutAction} from './Shortcuts'
import React,{useEffect,useMemo,useState} from 'react'
import {ArrowRight,ArrowUpRight,Check,ChevronDown,ChevronRight,Copy,Download,FileText,Play,Plug,Plus,RefreshCw,Save,Trash2,Upload,Workflow,X} from 'lucide-react'

let seq=0
const pending=new Map<string,{resolve:(v:any)=>void,reject:(e:any)=>void,timer:any}>()

export function handlePipelineEvent(p){
 const req=p?.request
 if(!req||!pending.has(req))return
 const item=pending.get(req)
 pending.delete(req)
 clearTimeout(item.timer)
 if(p.error)item.reject(Error(p.error))
 else item.resolve(p)
}

export function pipelineRequest(action:string,payload:any={}){
 const request=`rpl-${Date.now().toString(36)}-${++seq}`
 return new Promise<any>((resolve,reject)=>{
  const timer=setTimeout(()=>{pending.delete(request);reject(Error('请求超时，请检查后台连接。'))},30000)
  pending.set(request,{resolve,reject,timer})
  window.oggi.send('desktop_research_pipeline',{action,request,...payload})
 })
}

const call=(name,...args)=>window.oggi.call(name,...args)

function defaultCfg(){
 return {skills:[],instruction:'',output_format:'default',required_fields:[],must_include:[],must_avoid:[],max_retries:1,enabled:true}
}
function effCfg(overrides,sid){
 return {...defaultCfg(),...((overrides?.steps||{})[sid]||{})}
}
function shortSkill(ref){
 if(ref.includes('/')||ref.includes('\\')){
  const parts=ref.replace(/\\/g,'/').split('/').filter(Boolean)
  const last=parts[parts.length-1]||ref
  return last==='SKILL.md'?(parts[parts.length-2]||last):last
 }
 return ref
}
function hasChecks(cfg){
 return !!(cfg.instruction||cfg.required_fields.length||cfg.must_include.length||cfg.must_avoid.length||cfg.output_format!=='default')
}

const statusLabel=(status,t,job)=>{
 switch(status){
  case 'running':return t('运行中','Running')
  case 'completed':return t('已完成','Done')
  case 'skipped':return t('已跳过','Skipped')
  case 'paused':return t('已暂停','Paused')
  case 'failed':return t('未通过','Failed')
  default:return job&&job.state!=='running'?t('未触发','Not reached'):t('待执行','Pending')
 }
}
const actorLabel=(actor,t)=>({
 lead:t('主笔','Lead'),reviewers:t('审阅模型','Reviewers'),coordinator:t('本地协调器','Local coordinator'),mixed:t('模型与本地协作','Model + local')
}[actor]||actor)

function TagField({label,hint,items,onChange,placeholder,t}){
 const [text,setText]=useState('')
 const add=()=>{
  const parts=text.split(/[,，、\n]/).map(x=>x.trim()).filter(Boolean)
  if(!parts.length)return
  const next=[...items]
  for(const p of parts)if(!next.includes(p))next.push(p)
  onChange(next.slice(0,32))
  setText('')
 }
 return <div className="ppField">
  <label>{label}<small>{hint}</small></label>
  <div className="ppTagBox">
   {items.map(x=><span className="ppTag" key={x}>{x}<button type="button" aria-label={'移除 '+x} onClick={()=>onChange(items.filter(v=>v!==x))}><X/></button></span>)}
  </div>
  <div className="ppInline">
   <input value={text} placeholder={placeholder} onChange={e=>setText(e.target.value)}
    onKeyDown={e=>{if(e.key==='Enter'){e.preventDefault();add()}}}/>
   <button type="button" onClick={add}>{t('添加','Add')}</button>
  </div>
 </div>
}

function StepEditor({a,t,spec,stepId,baseOverrides,mode,draft,job,skillInfo,suggestions,onClose,onSaved,browse,view,reveal}){
 const initial=effCfg(baseOverrides,stepId)
 const [form,setForm]=useState(()=>({...initial,
  skills:[...initial.skills],required_fields:[...initial.required_fields],
  must_include:[...initial.must_include],must_avoid:[...initial.must_avoid]}))
 const [skillInput,setSkillInput]=useState('')
 const [err,setErr]=useState('')
 const [saving,setSaving]=useState(false)
 const [preview,setPreview]=useState('')
 const [previewSkills,setPreviewSkills]=useState([])
 const [previewBusy,setPreviewBusy]=useState(false)
 const [alsoDefault,setAlsoDefault]=useState(false)
 const patch=p=>setForm(f=>({...f,...p}))

 useEffect(()=>{
  const key=e=>{if(shortcutAction(e,a.prefs.shortcuts)==='close'){e.stopPropagation();e.preventDefault();onClose()}}
  document.addEventListener('keydown',key,true)
  return ()=>document.removeEventListener('keydown',key,true)
 },[onClose,a.prefs.shortcuts])

 const addSkill=raw=>{
  const parts=String(raw||'').split(/[,，\n]/).map(x=>x.trim()).filter(Boolean)
  if(!parts.length)return
  const next=[...form.skills]
  for(const p of parts)if(!next.includes(p))next.push(p)
  if(next.length>8){setErr('每个小步骤最多绑定 8 个技能');return}
  setErr('')
  patch({skills:next})
  setSkillInput('')
 }
 const moveSkill=(i,d)=>{
  const next=[...form.skills]
  const j=i+d
  if(j<0||j>=next.length)return
  const [v]=next.splice(i,1);next.splice(j,0,v)
  patch({skills:next})
 }
 const groups=[
  [t('已安装技能','Installed skills'),suggestions.filter(s=>s.kind==='user')],
  [t('内置技能','Built-in skills'),suggestions.filter(s=>s.kind==='builtin')],
  [t('Codex 技能（可直接按名绑定）','Codex skills'),suggestions.filter(s=>s.kind==='codex')],
  [t('项目技能','Project skills'),suggestions.filter(s=>s.kind==='project')],
  [t('其他来源','Other'),suggestions.filter(s=>!['user','builtin','codex','project'].includes(s.kind))],
 ].filter(g=>g[1].length)
 const resolvedInfo=skillInfo?.[stepId]?.skills||[]
 const descFor=ref=>resolvedInfo.find(x=>x.ref===ref)?.description||suggestions.find(x=>x.name===ref)?.description||''
 const artifacts=(job?.step_artifacts?.[stepId]||[]).slice(-20).reverse()

 const runPreview=async()=>{
  setPreviewBusy(true);setErr('')
  try{
   const res=await pipelineRequest('preview_step',{workspace:a.cwd,step_id:stepId,config:form})
   setPreview(res.preview?.prompt_preview||'')
   setPreviewSkills(res.preview?.skills||[])
  }catch(e){setErr(e.message||String(e))}
  finally{setPreviewBusy(false)}
 }
 const save=async()=>{
  setSaving(true);setErr('')
  const next={version:1,steps:{...(baseOverrides?.steps||{}),[stepId]:form}}
  try{
   let res
   if(mode==='draft'&&draft){
    res=await pipelineRequest('update_draft',{workspace:a.cwd,draft_id:draft.draft_id,config:next})
    if(alsoDefault)await pipelineRequest('save',{workspace:a.cwd,config:next})
   }else{
    res=await pipelineRequest('save',{workspace:a.cwd,config:next})
   }
   onSaved(res,mode)
   onClose()
  }catch(e){setErr(e.message||String(e));setSaving(false)}
 }

 return <div className="veil" onMouseDown={e=>{if(e.target===e.currentTarget)onClose()}}>
  <section className="modal ppEditorModal" role="dialog" aria-modal="true" aria-label={t(spec.title_zh,spec.title_en)}>
   <header className="ppEditorHead">
    <div className="grow">
     <small className="muted">{stepId} · {actorLabel(spec.actor,t)}{spec.optional?t(' · 可选步骤',' · Optional'):t(' · 核心步骤',' · Core')}</small>
     <h3>{t(spec.title_zh,spec.title_en)}</h3>
    </div>
    <button className="icon" aria-label={t('关闭','Close')} onClick={onClose}><X/></button>
   </header>
   <div className="ppEditorBody scroll">
    {mode==='draft'&&<div className="ppNotice">{t('当前编辑流程草案。保存后会生成新的审批令牌，需重新点击“批准并启动”。','Editing a draft. Saving issues a new approval token for review.')}</div>}
    <section className="ppSection">
     <div className="flex"><Plug/><b className="grow">{t('绑定 Skills（仅作用于本小步骤）','Bound skills (this substep only)')}</b><small className="muted">{form.skills.length} / 8</small></div>
     <p className="ppHint">{t('默认留空则不加载任何技能。绑定的 SKILL.md 正文只注入本小步骤；模型按需申请 references/assets 文本参考文件，经本地只读与凭据校验后补发；技能脚本永远不会被执行。','Empty means no skills are loaded. SKILL.md bodies are injected only into this substep; models request reference text on demand and local code reads it safely. Skill scripts never run.')}</p>
     {!!form.skills.length&&<div className="ppSkillRows">
      {form.skills.map((ref,i)=><div className="ppSkillRow" key={ref}>
       <span className="ppSkillOrder">{i+1}</span>
       <div className="grow break"><b>{shortSkill(ref)}</b>{ref!==shortSkill(ref)&&<small className="block muted">{ref}</small>}
        {descFor(ref)&&<small className="block muted">{descFor(ref)}</small>}</div>
       <button type="button" disabled={i===0} onClick={()=>moveSkill(i,-1)} title={t('上移','Move up')}>↑</button>
       <button type="button" disabled={i===form.skills.length-1} onClick={()=>moveSkill(i,1)} title={t('下移','Move down')}>↓</button>
       <button type="button" className="icon" aria-label={t('移除技能 ','Remove skill ')+ref} onClick={()=>patch({skills:form.skills.filter(x=>x!==ref)})}><X/></button>
      </div>)}
     </div>}
     <div className="ppInline">
      <input aria-label={t('技能名称或路径输入','Skill name or path input')} value={skillInput} placeholder={t('输入技能名，或技能文件夹 / SKILL.md 路径','Skill name, folder or SKILL.md path')} onChange={e=>setSkillInput(e.target.value)}
       onKeyDown={e=>{if(e.key==='Enter'){e.preventDefault();addSkill(skillInput)}}}/>
      <button type="button" onClick={()=>addSkill(skillInput)} disabled={!skillInput.trim()}><Plus/>{t('添加','Add')}</button>
     </div>
     <div className="ppInline ppPickRow">
      <select className="grow" aria-label={t('选择技能','Select skill')} value="" onChange={e=>{if(e.target.value)addSkill(e.target.value)}}>
       <option value="">{t('从已安装 / Codex / 项目技能中选择…','Pick from installed / Codex / project skills…')}</option>
       {groups.map(([label,items]:any)=><optgroup key={label} label={label}>{items.map((s:any)=><option key={s.name} value={s.name} title={s.description}>{s.name}{s.resources?' ('+s.resources+')':''}</option>)}</optgroup>)}
      </select>
      <button type="button" onClick={()=>browse(a.cwd,p=>addSkill(p),'file')}><FileText/>{t('浏览 SKILL.md','Browse SKILL.md')}</button>
     </div>
    </section>

    <section className="ppSection">
     <b>{t('输出与行为硬限制（本地代码逐条检查）','Hard output and behavior limits (checked locally)')}</b>
     <div className="ppHint">{t('未通过本地检查的回答不会进入缓存或传给下游；系统带着具体错误反馈要求模型重写。重试次数用完后暂停研究，调整本页配置后继续即可。','Rejected answers are never cached or passed downstream. After retries are exhausted the study pauses so you can adjust and resume.')}</div>
     <div className="ppGrid2">
      {spec.optional?<label className="ppCheck"><input type="checkbox" checked={form.enabled} onChange={e=>patch({enabled:e.target.checked})}/>{t('启用此可选步骤（仍受适用条件约束）','Enable optional step (conditions still apply)')}</label>:
       <div className="ppLocked">{t('核心步骤与独立审阅关卡不可关闭','Core and review gates cannot be disabled')}</div>}
      <div className="ppField">
       <label>{t('输出格式校验','Output format check')}</label>
       <select value={form.output_format} onChange={e=>patch({output_format:e.target.value})}>
        <option value="default">{t('默认（按任务提示词，不额外拒收）','Default (no extra format rejection)')}</option>
        <option value="json">{t('必须是可解析 JSON 对象','Must be a valid JSON object')}</option>
        <option value="markdown">{t('Markdown 正文（拒绝 JSON 信封）','Markdown prose (reject JSON envelope)')}</option>
        <option value="text">{t('非空文本','Non-empty text')}</option>
       </select>
      </div>
     </div>
     <div className="ppField">
      <label>{t('附加限制与要求','Extra instructions and constraints')}<small>{t('追加到本小步骤末尾的 <user_constraints>，不能覆盖安全、证据与独立审阅底线','Sent in user_constraints; safety and review independence still take precedence')}</small></label>
      <textarea rows={4} maxLength={6000} value={form.instruction} onChange={e=>patch({instruction:e.target.value})}
       placeholder={t('例如：只讨论已给定的对照组；不得把相关性写成因果；结论必须逐条对应证据编号……','e.g. Restrict to supplied controls; never state correlation as causation; tie each claim to evidence IDs…')}/>
     </div>
     <TagField t={t} label={t('JSON 必填非空字段','Required non-empty JSON fields')} hint={t('要求 JSON 对象包含这些字段且值非空，支持 a.b 嵌套路径','Top-level or a.b nested fields that must exist and be non-empty')} items={form.required_fields}
      onChange={v=>patch({required_fields:v})} placeholder={t('例如 hypothesis, falsifier','e.g. hypothesis, falsifier')}/>
     <div className="ppGrid2">
      <TagField t={t} label={t('必含关键词','Must include')} hint={t('不区分大小写；全部出现才通过','Case-insensitive; all must appear')} items={form.must_include} onChange={v=>patch({must_include:v})} placeholder={t('例如 falsifier / 对照组','e.g. falsifier')}/>
      <TagField t={t} label={t('禁含关键词','Must avoid')} hint={t('不区分大小写；出现任意一个即拒收','Case-insensitive; any match is rejected')} items={form.must_avoid} onChange={v=>patch({must_avoid:v})} placeholder={t('例如 保证了显著性','e.g. guaranteed significant')}/>
     </div>
     <div className="ppField">
      <label>{t('校验失败重试次数','Retries after validation failure')}<small>{t('仅在有上述硬检查失败时使用；未配置硬检查时不会多调用模型','Only used when a hard check fails; never adds calls otherwise')}</small></label>
      <select value={form.max_retries} onChange={e=>patch({max_retries:Number(e.target.value)})}>{[0,1,2,3].map(n=><option key={n} value={n}>{n} {t('次','retries')}</option>)}</select>
     </div>
    </section>

    <section className="ppSection">
     <b>{t('内置契约与不可覆盖规则（只读）','Built-in contract and non-overridable rules')}</b>
     <small className="block muted">{t('适用条件','Conditions')}：{t(spec.condition_zh||'满足流程条件时运行',spec.condition_en||'Runs when pipeline conditions are met')}</small>
     <small className="block muted">{t('输入','Inputs')}：{spec.inputs_zh}　→　{t('输出','Outputs')}：{spec.outputs_zh}</small>
     <ul className="ppRules">{(spec.invariants_zh||[]).map((r,i)=><li key={i}>{r}</li>)}</ul>
    </section>

    {artifacts.length>0&&<section className="ppSection">
     <b>{t('本小步骤产出文件','Step output files')}</b>
     <div className="ppArtifacts">{artifacts.map(n=><div className="flex" key={n}><FileText/>
      <span className="grow break" title={n}>{n}</span>
      {n.endsWith('.md')||n.endsWith('.json')?<button type="button" onClick={()=>view(n)}>{t('查看','View')}</button>:null}
      {n.endsWith('.pdf')?<button type="button" onClick={()=>call('researchPDF',n)}>{t('PDF','PDF')}</button>:null}
      <button type="button" onClick={()=>reveal(n)}>{t('定位','Locate')}</button>
     </div>)}</div>
    </section>}

    <section className="ppSection">
     <div className="flex"><b className="grow">{t('查看模型实际收到的技能与约束','Preview exact prompt block')}</b>
      <button type="button" disabled={previewBusy} onClick={runPreview}><RefreshCw className={previewBusy?'loadingModels':''}/>{t('生成预览','Preview')}</button></div>
     <small className="block muted">{t('预览包含本页未保存的编辑内容；实际请求前还会在最前面加上全局安全规则 _RULES。','Includes unsaved edits. Runtime prepends global safety rules _RULES before this block.')}</small>
     {previewSkills.length>0&&<small className="block muted">{previewSkills.map(s=>`${s.name} (${s.chars} 字符, ${s.resources.length} 个参考文件)`).join(' · ')}</small>}
     {preview&&<pre className="ppPreview scroll">{preview}</pre>}
    </section>

    {err&&<div className="ppError" role="alert">{err}</div>}
   </div>
   <footer className="ppEditorFoot">
    {mode==='draft'&&<label className="ppCheck"><input type="checkbox" checked={alsoDefault} onChange={e=>setAlsoDefault(e.target.checked)}/>{t('同时设为项目默认','Also set as project default')}</label>}
    <div className="grow"/>
    <button type="button" onClick={()=>patch({...defaultCfg(),enabled:true})}>{t('填入默认','Reset form')}</button>
    <button type="button" onClick={onClose}>{t('取消','Cancel')}</button>
    <button type="button" className="primary" disabled={saving} onClick={save}><Save/>{saving?t('正在校验并保存…','Validating…'):mode==='draft'?t('保存到草案并刷新令牌','Save to draft & refresh token'):t('保存到项目配置','Save to project')}</button>
   </footer>
  </section>
 </div>
}

export function ResearchPipeline({a,t,job,view,reveal,browse,onGoChat}){
 const initial=a.info.research_pipeline?.workspace===a.cwd?a.info.research_pipeline:null
 const [data,setData]=useState(initial)
 const [draft,setDraft]=useState(null)
 const [loadErr,setLoadErr]=useState('')
 const [editing,setEditing]=useState('')
 const [ioMode,setIoMode]=useState('')
 const [jsonText,setJsonText]=useState('')
 const [ioErr,setIoErr]=useState('')
 const [ioBusy,setIoBusy]=useState(false)
 const [confirmReset,setConfirmReset]=useState(false)
 const [confirmDrop,setConfirmDrop]=useState(false)
 const [draftBusy,setDraftBusy]=useState(false)
 const [draftErr,setDraftErr]=useState('')
 const [exitDraft,setExitDraft]=useState(false)

 useEffect(()=>{
  let alive=true
  pipelineRequest('get',{workspace:a.cwd}).then(res=>{if(alive){setData(res);setLoadErr('')}}).catch(e=>{if(alive)setLoadErr(e.message||String(e))})
  return ()=>{alive=false}
 },[a.cwd])

 useEffect(()=>{
  const ext=a.info.research_pipeline
  if(ext?.workspace===a.cwd)setData(ext)
 },[a.info.research_pipeline,a.cwd])

 useEffect(()=>{
  if(!a.researchDraftOpen)return
  let alive=true
  setExitDraft(false)
  pipelineRequest('get',{workspace:a.cwd,draft_id:a.researchDraftOpen}).then(res=>{
   if(!alive)return
   setData(res)
   if(res.active_draft?.state==='draft')setDraft(res.active_draft)
  }).catch(()=>{})
 },[a.researchDraftOpen,a.cwd])

 const spec=data?.spec
 const stepMap=useMemo(()=>{
  const m={};for(const s of (spec?.steps||[]))m[s.id]=s;return m
 },[spec])

 const inDraft=!!(draft&&draft.state==='draft'&&!exitDraft)
 const overrides=inDraft?draft.overrides:(data?.config||{version:1,steps:{}})
 const stats=(inDraft?draft.stats:data?.stats)||{steps_total:24,steps_with_skills:0,steps_customized:0,disabled:0}

 const branchActive=(stageId,bid)=>{
  if(!job)return false
  if(stageId==='question'){
   if(bid==='approved')return !!job.approved_question
   if(bid==='question-stop')return job.state==='blocked'&&!job.has_draft&&(job.audit_batches||0)>0
   if(bid==='re-propose')return !job.approved_question&&(job.audit_batches||0)>0&&job.state==='running'
  }
  if(stageId==='iterate'){
   if(bid==='accept')return job.state==='completed'&&!job.discovery
   if(bid==='review-stop')return !!job.has_draft&&(job.state==='limit'||job.state==='blocked')
   if(bid==='revise')return !!job.has_draft&&!job.discovery&&(job.state==='paused'||(job.state==='running'&&job.round>1))
  }
  return false
 }

 const openDraft=async id=>{
  setDraftErr('')
  try{
   const res=await pipelineRequest('get',{workspace:a.cwd,draft_id:id})
   setData(res);setExitDraft(false)
   if(res.active_draft?.state==='draft')setDraft(res.active_draft)
  }catch(e){setDraftErr(e.message||String(e))}
 }

 const approve=()=>{
  if(!inDraft||draftBusy)return
  setDraftBusy(true);setDraftErr('')
  window.oggi.send('desktop_research',{action:'approve_draft',draft_id:draft.draft_id,token:draft.approval_token,
   session:draft.session,workspace:a.cwd,message:t('批准并启动自主研究','Approve and start research')})
  setDraftBusy(false)
  setExitDraft(true)
 }

 const discard=async()=>{
  setDraftBusy(true);setDraftErr('')
  try{await pipelineRequest('discard_draft',{workspace:a.cwd,draft_id:draft.draft_id});setDraft(null);setConfirmDrop(false)}
  catch(e){setDraftErr(e.message||String(e))}
  finally{setDraftBusy(false)}
 }

 const refreshToken=async()=>{
  setDraftBusy(true);setDraftErr('')
  try{
   const res=await pipelineRequest('update_draft',{workspace:a.cwd,draft_id:draft.draft_id,config:draft.overrides})
   setData(res);setDraft(res.active_draft)
  }catch(e){setDraftErr(e.message||String(e))}
  finally{setDraftBusy(false)}
 }

 const resetAll=async()=>{
  if(!confirmReset){setConfirmReset(true);return}
  setConfirmReset(false)
  try{
   if(inDraft){
    const res=await pipelineRequest('update_draft',{workspace:a.cwd,draft_id:draft.draft_id,config:{version:1,steps:{}}})
    setData(res);setDraft(res.active_draft)
   }else{
    const res=await pipelineRequest('reset',{workspace:a.cwd})
    setData(res)
   }
  }catch(e){setLoadErr(e.message||String(e))}
 }

 const applyImport=async()=>{
  setIoBusy(true);setIoErr('')
  try{
   const parsed=JSON.parse(jsonText)
   if(inDraft){
    const res=await pipelineRequest('update_draft',{workspace:a.cwd,draft_id:draft.draft_id,config:parsed})
    setData(res);setDraft(res.active_draft)
   }else{
    const res=await pipelineRequest('save',{workspace:a.cwd,config:parsed})
    setData(res)
   }
   setIoMode('')
  }catch(e){setIoErr(e.message||String(e))}
  finally{setIoBusy(false)}
 }

 const saveDraftAsDefault=async()=>{
  setDraftBusy(true);setDraftErr('')
  try{const res=await pipelineRequest('save',{workspace:a.cwd,config:draft.overrides});setData(res)}
  catch(e){setDraftErr(e.message||String(e))}
  finally{setDraftBusy(false)}
 }

 if(!spec)return <section className="card col ppLoading">
  <Workflow/><p>{loadErr||t('正在读取流程契约与技能目录…','Loading pipeline contracts and skills…')}</p>
  {loadErr&&<button onClick={()=>location.reload()}>{t('刷新页面','Reload')}</button>}
 </section>

 const pendingDrafts=data?.drafts||[]

 return <div className="ppFlow col">
  <div className="ppToolbar card">
   <div className="ppStats">
    <span className="ppPill">{stats.steps_total} {t('个小步骤','substeps')}</span>
    <span className={'ppPill '+(stats.steps_with_skills?'ok':'')}>{t('绑定技能','skills bound')}: {stats.steps_with_skills}</span>
    <span className={'ppPill '+(stats.steps_customized?'info':'')}>{t('自定义限制','custom rules')}: {stats.steps_customized}</span>
    {stats.disabled>0&&<span className="ppPill">{t('关闭可选步','disabled')}: {stats.disabled}</span>}
    <span className="ppPill mutedPill">{inDraft?t('当前显示：待批准草案','Showing: draft'):t('当前显示：项目默认配置','Showing: project defaults')}</span>
   </div>
   <div className="flex wrap ppTools">
    {!!pendingDrafts.length&&!inDraft&&<select className="ppDraftSelect" aria-label={t('打开待批准草案','Open pending draft')} value="" onChange={e=>{if(e.target.value)openDraft(e.target.value)}}>
      <option value="">{t('打开待批准草案…','Open pending draft…')}</option>
      {pendingDrafts.map(d=><option key={d.draft_id} value={d.draft_id}>{d.goal.slice(0,36)}</option>)}
     </select>}
    <button onClick={()=>{setJsonText(JSON.stringify({version:1,steps:overrides.steps||{}},null,2));setIoErr('');setIoMode('export')}}><Download/>{t('导出 JSON','Export')}</button>
    <button onClick={()=>{setJsonText(JSON.stringify({version:1,steps:{}},null,2));setIoErr('');setIoMode('import')}}><Upload/>{t('导入 JSON','Import')}</button>
    {confirmReset?<><button onClick={()=>setConfirmReset(false)}>{t('取消','Cancel')}</button><button className="danger" onClick={resetAll}>{t('确认清空全部配置','Confirm clear all')}</button></>:
     <button onClick={resetAll}><Trash2/>{inDraft?t('草案清空','Clear draft'):t('重置全部','Reset all')}</button>}
   </div>
  </div>

  {inDraft&&<section className="card ppDraftBanner">
   <div className="flex wrap"><span className="jobState">{t('待批准 · 尚未调用模型','Awaiting approval · no model calls yet')}</span>
    <b className="grow">{t('流程草案审批','Research flow approval')}</b><small>{t('令牌','Token')} <code>{draft.approval_token.slice(0,12)}…</code></small></div>
   <p>{draft.goal}</p>
   {draft.workflow&&<details open><summary>{t('运行分析工作流','Run analysis workflow')} · {draft.workflow.name}</summary><pre>{draft.workflow.commands.join('\n')}</pre></details>}
   <div className="ppDraftMeta">
    <span>{draft.limit==null?t('轮数不限','Unlimited rounds'):draft.limit+' '+t('轮上限','rounds max')} · {draft.minutes==null?t('时间不限','unlimited time'):draft.minutes+' '+t('分钟','min')}{draft.budget?' · '+draft.budget.toLocaleString()+' tokens':' · Token 不限'}</span>
    <span>{t('绑定技能的步骤','steps with skills')}：{draft.stats.steps_with_skills} · {t('自定义限制','customized')}：{draft.stats.steps_customized}</span>
   </div>
   <small className="muted">{t('批准令牌绑定当前目标、材料快照、模型端点、小步骤配置以及技能文件哈希。批准前或批准后修改技能文件都不会被静默采用；草案有变动需重新确认。','Token binds goal, source snapshot, model endpoints, step config and live skill hashes. Any change invalidates this approval.')}</small>
   <div className="flex wrap ppDraftActions">
    <button className="primary" disabled={draftBusy||a.busy} onClick={approve}><Play/>{t('批准并启动研究','Approve & start')}</button>
    <button disabled={draftBusy} onClick={saveDraftAsDefault}><Save/>{t('另存为项目默认配置','Save as project default')}</button>
    <button onClick={()=>{setDraft(null);setExitDraft(true)}}>{t('暂不显示','Hide banner')}</button>
    {confirmDrop?<><button onClick={()=>setConfirmDrop(false)}>{t('取消','Cancel')}</button><button onClick={discard}>{t('确认删除草案','Confirm delete')}</button></>:
     <button disabled={draftBusy} onClick={()=>setConfirmDrop(true)}><Trash2/>{t('删除草案','Delete draft')}</button>}
   </div>
  </section>}
  {draftErr&&<div className="ppError" role="alert">{draftErr}
   {draftErr.includes('已变化')&&inDraft&&<button onClick={refreshToken} disabled={draftBusy}>{t('按当前技能与配置重新生成令牌','Re-issue token for current files')}</button>}
  </div>}
  {inDraft&&job&&<div className="ppNotice flex"><span className="grow">{t('正在查看草案预览。下方卡片状态为最近一次运行记录；草案配置已应用到所有步骤卡片。','Showing draft bindings over the latest run status.')}</span><button onClick={onGoChat}>{t('回到对话','Open chat')}</button></div>}

  {spec.stages.map((stage,si)=>{
   if(job?.discovery&&stage.id==='iterate')return <div className="ppStage ppStageSkipped" key={stage.id}>
    <div className="ppStageHead"><span className="ppStageNum">{si+1}</span><div className="grow"><h3>{t(stage.title_zh,stage.title_en)}</h3>
     <small>{t('本次为独立选题模式（/discover）：候选问题通过初审即完成，不进入实验与写作。','Discovery mode (/discover) stops after question approval and does not run experiments or writing.')}</small></div></div>
   </div>
   return <React.Fragment key={stage.id}>
    {si>0&&<div className="ppDownArrow"><ChevronDown/></div>}
    <section className={'ppStage'+(job&&stageContainsActive(stage,job)?' stageLive':'')} data-stage={stage.id}>
     <header className="ppStageHead">
      <span className="ppStageNum">{si+1}</span>
      <div className="grow"><h3>{t(stage.title_zh,stage.title_en)}</h3><small>{t(stage.summary_zh,stage.summary_en)}</small></div>
      <div className="ppStageMeta">
       {stage.id==='iterate'&&job&&!job.discovery&&<span className="ppPill">{t('第 ','Round ')}{job.round}{job.limit==null?' / ∞':` / ${job.limit}`}{t(' 轮','')}</span>}
       {stage.id==='question'&&job&&(job.audit_batches||0)>0&&<span className="ppPill">{t('已审 ','Reviewed ')}{job.audit_batches}{t(' 批',' batches')}</span>}
       {stage.id==='question'&&job?.approved_question&&<span className="ppPill ok">{t('已批准选题','Question approved')}</span>}
      </div>
     </header>
     <div className="ppBands">
      {stage.bands.map((band,bi)=>{
       const cols=band.columns||[]
       return <div className={'ppBand'+(band.parallel?' parallel':'')} key={band.id}>
        {(stage.bands.length>1||band.title_zh)&&<div className="ppBandTitle"><b>{t(band.title_zh,band.title_en)}</b>
         {band.parallel&&<span className="ppParallelTag">∥ {t('并行分支','Parallel branches')}</span>}
         {cols.length>1&&<small className="muted">{band.parallel?t('两条支线共同汇入论文写作','Both branches feed writing'):t('从左到右依次衔接','Left to right')}</small>}
        </div>}
        <div className="ppLanes">
         {cols.map((lane,li)=><React.Fragment key={li}>
          {li>0&&<div className={'ppLaneArrow'+(band.parallel?' par':'')}><ArrowRight/></div>}
          <div className="ppLane">
           {lane.map((sid,wi)=><React.Fragment key={sid}>
            {wi>0&&<div className="ppLaneDown"><ChevronDown/></div>}
            {renderStepCard(sid,job,overrides,data,t,(id)=>setEditing(id))}
           </React.Fragment>)}
          </div>
         </React.Fragment>)}
        </div>
       </div>
      })}
     </div>
     {!!stage.branches?.length&&stepMap[stage.branches[0].step_id]&&<div className="ppGateRow">
      <div className="ppLaneDown"><ChevronDown/></div>
      {renderStepCard(stage.branches[0].step_id,job,overrides,data,t,(id)=>setEditing(id))}
     </div>}
     {!!stage.branches?.length&&<div className="ppBranchWrap">
      <div className="ppBranchLine"/>
      <div className="ppBranches">
       {stage.branches.map(br=>{
        const active=branchActive(stage.id,br.id)
        const target=stepMap[br.loop_to]
        return <div key={br.id} role="button" tabIndex={0} onClick={()=>setEditing(br.step_id)}
         onKeyDown={e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();setEditing(br.step_id)}}}
         className={'ppBranch tone-'+br.tone+(active?' on':'')}>
         <div className="flex"><span className="ppDot"/><b className="grow">{t(br.label_zh,br.label_en)}</b><PencilHint t={t}/></div>
         <small>{t(br.detail_zh,br.detail_en)}</small>
         {br.loop_to&&<span className="ppLoop">↺ {t('回到','Back to')}：{target?t(target.title_zh,target.title_en):br.loop_to}</span>}
        </div>
       })}
      </div>
     </div>}
     {job?.approved_question&&stage.id==='question'&&<div className="ppApprovedQ">
      <small className="muted">{t('当前获批问题','Approved question')}</small>
      <p>{job.approved_question.question}</p>
     </div>}
    </section>
   </React.Fragment>
  })}

  {editing&&stepMap[editing]&&<StepEditor a={a} t={t} spec={stepMap[editing]} stepId={editing}
   baseOverrides={overrides} mode={inDraft?'draft':'project'} draft={inDraft?draft:null} job={job}
   skillInfo={inDraft?draft.skill_info:data?.skill_info} suggestions={data?.suggestions||[]}
   onClose={()=>setEditing('')}
   onSaved={(res,m)=>{
    setData(res)
    if(m==='draft'&&res.active_draft)setDraft(res.active_draft)
   }}
   browse={browse} view={view} reveal={reveal}/>}

  {ioMode&&<div className="veil" onMouseDown={e=>{if(e.target===e.currentTarget)setIoMode('')}}>
   <section className="modal ppEditorModal ppIOModal" role="dialog">
    <header className="ppEditorHead"><h3 className="grow">{ioMode==='export'?t('导出流程与 Skills 配置','Export pipeline & skills config'):t('导入流程与 Skills 配置','Import pipeline & skills config')}</h3>
     <button className="icon" aria-label={t('关闭','Close')} onClick={()=>setIoMode('')}><X/></button></header>
    <div className="ppEditorBody scroll">
     <p className="ppHint">{inDraft?t('JSON 应用到当前草案；保存后令牌会刷新。','JSON applies to the open draft and refreshes its token.'):t('JSON 保存到项目 .oggi/research-pipeline.json，下一次自主研究或继续研究时生效。','Saved to .oggi/research-pipeline.json and used by new or resumed studies.')}</p>
     <textarea className="ppJsonArea" rows={16} value={jsonText} readOnly={ioMode==='export'} onChange={e=>setJsonText(e.target.value)} spellCheck={false}/>
     {ioErr&&<div className="ppError" role="alert">{ioErr}</div>}
    </div>
    <footer className="ppEditorFoot"><div className="grow"/>
     {ioMode==='export'?<button className="primary" onClick={()=>call('copyText',jsonText)}><Copy/>{t('复制 JSON','Copy JSON')}</button>:
      <button className="primary" disabled={ioBusy} onClick={applyImport}>{ioBusy?t('校验中…','Validating…'):t('校验并导入','Validate & import')}</button>}
    </footer>
   </section>
  </div>}
 </div>
}

function PencilHint({t}){
 return <small className="muted">{t('点击编辑','Edit')}</small>
}

function stageContainsActive(stage,job){
 const active=job?.active_step
 if(!active)return false
 for(const b of stage.bands||[])for(const col of b.columns||[])if(col.includes(active))return true
 return false
}

const kindShort=(kind,t)=>({model:t('模型','Model'),local:t('本地','Local'),hybrid:t('混合','Hybrid'),gate:t('关卡','Gate')}[kind]||kind)

function renderStepCard(sid,job,overrides,data,t,open){
 const spec=(data?.spec?.steps||[]).find(s=>s.id===sid)
 if(!spec)return null
 const cfg=effCfg(overrides,sid)
 const st=job?.step_states?.[sid]||{}
 const status=st.status||'pending'
 const running=status==='running'&&job?.state==='running'
 const skills=cfg.skills||[]
 const missing=(data?.skill_info?.[sid]?.missing||[]).length
 const files=job?.step_artifacts?.[sid]?.length||0
 const badges=[]
 if(cfg.output_format!=='default')badges.push({default:'',json:'JSON',markdown:'MD',text:'Text'}[cfg.output_format])
 if(cfg.required_fields?.length)badges.push(t('必填 ','Req ')+cfg.required_fields.length)
 if(cfg.must_include?.length)badges.push(t('必含 ','Must ')+cfg.must_include.length)
 if(cfg.must_avoid?.length)badges.push(t('禁含 ','No ')+cfg.must_avoid.length)
 if(cfg.instruction)badges.push(t('附加规则','Custom text'))
 if(!cfg.enabled)badges.push(t('已关闭','Disabled'))

 return <div role="button" tabIndex={0} aria-label={t(spec.title_zh,spec.title_en)} onClick={()=>open(sid)}
  onKeyDown={e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();open(sid)}}}
  className={'ppStep st-'+status+(!cfg.enabled?' disabledStep':'')}>
  <div className="ppStepTop">
   <span className={'ppStatus st-'+status}><i/>{statusLabel(status,t,job)}</span>
   <span className="grow"/>
   <span className="ppKind">{kindShort(spec.kind,t)}</span>
  </div>
  <b className="ppStepTitle">{t(spec.title_zh,spec.title_en)}</b>
  <p className="ppStepSummary">{t(spec.summary_zh,spec.summary_en)}</p>
  <div className="ppSkillArea">
   {skills.length?<div className="ppChips">{skills.map(r=><span className="ppSkillChip" key={r} title={r}><Plug/><span className="ppChipText">{shortSkill(r)}</span></span>)}</div>:
    <span className="ppEmptySkill"><Plus/>{t('绑定 Skills','Add skills')}</span>}
  </div>
  <div className="ppMetaRow">
   <span>{actorLabel(spec.actor,t)}{st.round?t(' · R',' · R')+st.round:''}</span>
   {missing>0&&<span className="ppMissing">{t('技能缺失','Missing skill')}</span>}
   {!!files&&<span>{t('产物 ','Files ')}{files}</span>}
  </div>
  {(badges.length>0||spec.optional)&&<div className="ppBadges">
   {spec.optional&&<span className="ppBadge opt">{t('可选','Optional')}</span>}
   {badges.map(b=><span className="ppBadge" key={b}>{b}</span>)}
  </div>}
 </div>
}
