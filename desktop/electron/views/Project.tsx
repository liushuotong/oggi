import React,{useEffect,useState,useMemo} from 'react'
import {FolderOpen,RefreshCw} from 'lucide-react'
import {statusText} from '../workbench/language'
import {FileTree,basename} from '../components/FileTree'
const {call}=window.oggi
export function Preview({a,t,node}){
 const {path,cwd}=node.getConfig()
 const [data,D]=useState<any>()
 useEffect(()=>{
  let live=true
  D(null)
  if(cwd===a.cwd)call('preview',path,cwd).then(d=>{if(live)D(d)},e=>{if(live)D({error:e.message})})
  return ()=>{live=false}
 },[path,a.cwd])
 if(cwd!==a.cwd)return <small>{t('属于其他项目','From another project')} · {cwd}</small>
 return <div className="wbPanel col grow">
  <div className="flex"><small className="clip grow" title={path}>{path}</small>
   <button className="icon" onClick={()=>call('show',path)}><FolderOpen/></button></div>
  {data?.error|| (data?.binary?<small>{t('二进制文件','Binary file')} · {data.size} B</small>:
   <pre className="scroll grow">{data?.text}</pre>)}
  {data?.truncated&&<small>{t('仅预览前 256 KiB','Preview limited to 256 KiB')}</small>}
 </div>
}
export function GitView({a,t,preview}){
 const [files,filesSet]=useState([]),[selected,S]=useState<any>(),[result,R]=useState('')
 const [message,M]=useState(''),[revision,U]=useState(0),[busy,B]=useState(false)
 useEffect(()=>{
  let live=true
  call('git','changes',{cwd:a.cwd}).then(x=>{if(live)filesSet(x)},e=>{if(live)R(e.message)})
  return ()=>{live=false}
 },[a.cwd,revision])
 async function run(action,arg?){
  if(busy)return
  B(true)
  try{R(await call('git',action,{cwd:a.cwd,value:arg}));if(action==='commit')M('');S(null);U(x=>x+1)}
  catch(e){R(e.message)}finally{B(false)}
 }
 if(files===null)return <div className="wbPanel"><b>{t('版本控制','Git')}</b><p>{t('当前文件夹未使用版本控制，或未找到 Git。','The folder is not a Git repository or Git is unavailable.')}</p><button className="outline" onClick={()=>U(x=>x+1)}><RefreshCw/>{t('刷新','Refresh')}</button></div>
 const staged=f=>f.status[0]!==' '&&f.status[0]!=='?'&&f.status[0]!=='!'
 const picked=files.find(f=>f.path===selected?.path)
 return <div className="wbTree col grow">
  <div className="flex"><b className="clip grow">{basename(a.cwd)}</b>
   <button className="icon" onClick={()=>{R('');U(x=>x+1)}}><RefreshCw/></button></div>
  <div className="flex wrap">{['status','diff','log'].map(x=><button key={x} onClick={()=>run(x)}>{{status:t('状态','Status'),diff:t('差异','Diff'),log:t('提交记录','History')}[x]}</button>)}</div>
  {!files.length?<small className="grow">{t('没有未提交的改动','Working tree clean')}</small>:<FileTree root={a.cwd} t={t} entries={files} hidden remember={'git:'+a.cwd} onPick={(r,pin)=>{S(r.folder?null:r);if(!r.folder&&!r.status.includes('D'))preview(r.path,pin)}}/>}
  {picked&&<div className="flex wrap">
   {picked.status[1]!==' '&&<button disabled={busy} onClick={()=>run('stage',picked.path)}>{t('暂存','Stage')}</button>}
   {staged(picked)&&<button disabled={busy} onClick={()=>run('unstage',picked.path)}>{t('取消暂存','Unstage')}</button>}</div>}
  {result&&<pre className="scroll">{result}</pre>}
  <input placeholder={t('提交说明','Commit message')} value={message} onChange={e=>M(e.target.value)}/>
  <button className="outline" disabled={busy||!message.trim()||!files.some(staged)} onClick={()=>run('commit',message)}>{t('提交暂存内容','Commit staged')}</button>
 </div>
}

export function RunView({a,t,kind,preview,send}){
 const job=a.liveResearch?.workspace===a.cwd&&a.liveResearch?.session===a.sid?a.liveResearch:null
 const run=a.s.selected_run_id
 const [record,load]=useState<any>()
 const manifest=record?.run===run?record:null
 useEffect(()=>{
  if(kind!=='results'||!/^run-[\w-]+$/.test(run))return
  let live=true
  call('runFiles',{cwd:a.cwd,run}).then(x=>{if(live)load({...x,run})},e=>{if(live)load({run,error:e.message})})
  return ()=>{live=false}
 },[a.cwd,run,a.s.run_status,kind])
 const entries=useMemo(()=>{
  const names=new Set<string>()
  for(const step of manifest?.steps||[])if(step.status==='completed')
   for(const file of [...(step.outputs||[]),step.stdout])if(file)names.add(file)
  for(const file of job?.files||[])names.add('manuscripts/'+file)
  return Array.from(names,name=>({name,path:name,folder:false}))
 },[manifest,job])
 if(kind==='results')return <div className="wbTree col grow">
  <b>{t('本次分析','Analysis results')} · {entries.length}</b>
  {manifest?.error&&<small>{manifest.error}</small>}
  <FileTree t={t} root={a.cwd} entries={entries} hidden onPick={(r,pin)=>{if(!r.folder)preview(r.path,pin)}}/>
 </div>
 if(kind==='tasks')return <div className="wbPanel scroll">
  <h3>{t('当前会话','Current session')}</h3>
  <p>{a.busy?(a.stage?.message||t('运行中','Running')):t('空闲','Idle')}</p>
  {a.busy&&<button className="outline" onClick={()=>send('cancel_current_turn')}>{t('停止当前任务','Stop current turn')}</button>}
  {job&&<p>{job.stage} · {statusText(job.state,t)}</p>}
  {(a.steps||[]).map((step,i)=><div className="card" key={i}><small>{statusText(step.status,t)}</small><p>{step.label}</p></div>)}
 </div>
 const items=kind==='logs'?(a.runtimeEvents||[]).map(x=>JSON.stringify(x,null,2)):
   a.stream.filter(r=>r.role==='detail'&&r.kind!=='thinking').map(r=>[r.title,statusText(r.status,t),r.text].filter(Boolean).join('\n'))
 return <div className="wbPanel scroll">{items.length?items.map((x,i)=><pre key={i}>{x}</pre>):<small>{t('暂无记录','No records yet')}</small>}</div>
}
