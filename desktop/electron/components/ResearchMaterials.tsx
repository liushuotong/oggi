import React,{useEffect,useRef,useState} from 'react'
import {FilePlus2,FolderOpen,FolderPlus,X} from 'lucide-react'
import {usePathDrop} from './PathDrop'
import {pipelineRequest} from '../ResearchPipeline'

type Material={path:string,label:string,size:number,external:boolean,visual:boolean,selected:boolean}
const sizeLabel=(bytes:number)=>bytes>=1000000?(bytes/1000000).toFixed(2)+' MB':bytes>=1000?(bytes/1000).toFixed(1)+' KB':bytes+' B'

// Project browsing, native multi-select, composer references and drops all enter here.
// Directory scans produce metadata only. A user must select files before submission.
export function useMaterials(a,t,draft,change,auto){
 const [items,show]=useState<Material[]>([])
 const composerPaths:string[]=(a.references?.[a.inputKey]||[]).map(x=>x.path)
 const composerKey=JSON.stringify(composerPaths)
 const [pending,wait]=useState(()=>!!(composerPaths.length||draft.materialRoots?.length||draft.files.length))
 const [notice,setNotice]=useState('')
 const [error,setError]=useState('')
 const generation=useRef(0)
 const current=useRef({draft,change})
 current.current={draft,change}

 // Keep picker roots separately from chat imports and checked files. A directory
 // can be reopened without promoting its contents to individually attached files.
 async function add(input:string|string[],initial=false,review=false){
  const token=++generation.current
  wait(true)
  try{
   const added:string[]=initial?[]:Array.isArray(input)
    ?(await window.oggi.call('references',input)).map(item=>item.path)
    :(await window.oggi.call('pickReferences',input)).map(item=>item.path)
   if(token!==generation.current||(!initial&&!added.length))return
   setNotice('');setError('')
   const saved=current.current.draft
   const seen=new Set<string>(saved.seenReferences||[])
   const ignored=new Set<string>(review?composerPaths:saved.ignoredReferences||[])
   const ignoredReferences=composerPaths.filter(x=>ignored.has(x))
   const imports=composerPaths.filter(x=>!ignored.has(x))
   const previousRoots=saved.materialRoots??saved.files.filter(path=>!seen.has(path))
   const materialRoots=[...new Set<string>([...added,...(review?[]:previousRoots)])]
   const paths=[...new Set([...materialRoots,...imports])]
   const result=paths.length?await pipelineRequest('sources',{session:a.sid,workspace:a.cwd,paths}):{materials:[]}
   if(token!==generation.current)return
   const rows:Material[]=result.materials
   if(review&&!rows.length)throw Error(t('请检查稿件路径、格式和大小。','Check the manuscript path, format and size.'))
   const available=new Set(rows.map(x=>x.path))
   const direct=new Set(rows.filter(x=>x.selected).map(x=>x.path))
   // A removed chat file can still be listed under a manually added parent.
   // It remains a candidate there, without inheriting the old auto-selection.
   const origins=new Set(paths)
   const prior=review?[]:current.current.draft.files.filter(path=>available.has(path)&&(!seen.has(path)||origins.has(path)))
   // Only a newly imported direct file or a deliberate re-add defaults to checked.
   const fresh=[...added,...imports.filter(path=>!seen.has(path))].filter(path=>direct.has(path))
   const files=[...new Set([...prior,...fresh])]
   show(rows)
   current.current.change({files,materialRoots,seenReferences:composerPaths,ignoredReferences,
    ...(!initial?{materialFilter:''}:{}),
    ...(review?{action:'review',question:t('审阅稿件的论证、统计与证据缺口。','Review the reasoning, statistics and evidence gaps.')}:{}),
   })
   const notes=[]
   if(result.truncated)notes.push(t('目录过大，仅列出部分文件。请缩小目录。','Partial listing. Choose a smaller directory.'))
   if(result.skipped)notes.push(t('已跳过隐藏、链接、无权限、超限或格式不符的项目，共 ','Skipped hidden, linked, inaccessible, oversized or incompatible items: ')+result.skipped)
   if(paths.length&&!rows.length)notes.push(t('没有可用材料。','No supported sources.'))
   setNotice(notes.join(' '))
  }catch(e){
   if(token===generation.current)setError(e.message||String(e))
  }finally{
   if(token===generation.current)wait(false)
  }
 }
 useEffect(()=>{
  if(composerPaths.length||draft.materialRoots?.length||draft.files.length||draft.seenReferences)add([],true)
  return ()=>{generation.current++}
 },[a.sid,a.cwd,composerKey])
 const selected=new Set<string>(draft.files)
 let text=0,visual=0
 for(const item of items){
  if(selected.has(item.path)){
   if(item.visual)visual+=item.size
   else text+=item.size
  }
 }
 let problem=''
 if(!auto&&visual)problem=t('请取消勾选图片和 PDF，或切换至自主迭代。','Deselect images and PDFs or switch to Research cycle.')
 else if(text>96000)problem=t('文本总量超过 96 KB，请减少所选材料。','Selected text exceeds 96 KB.')
 else if(visual>256000000)problem=t('图片和 PDF 总量超过 256 MB，请分批添加。','Images and PDFs exceed 256 MB total.')
 const clear=()=>{
  generation.current++
  show([]);setNotice('');setError('');wait(false)
  change({files:[],materialRoots:[],materialFilter:'',seenReferences:composerPaths,ignoredReferences:composerPaths})
 }
 const review=(name:string)=>add([a.cwd+'/manuscripts/'+name],false,true)
 return {items,selected,text,visual,pending,notice,error,problem,add,clear,review,query:draft.materialFilter||''}
}

export function ResearchMaterials({a,t,browse,change,auto,materials}){
 const {items,selected,text,visual,pending,notice,error,problem,add,clear}=materials
 const query=materials.query
 const drop=usePathDrop(paths=>add(paths),pending)
 const matches:Material[]=items.filter(item=>item.label.toLocaleLowerCase().includes(query.trim().toLocaleLowerCase()))
 const allowed=matches.filter(item=>auto||!item.visual)
 const all=allowed.length>0&&allowed.every(item=>selected.has(item.path))
 const toggle=(rows:Material[],on:boolean)=>{
  const next=new Set(selected)
  rows.forEach(row=>on?next.add(row.path):next.delete(row.path))
  change({files:[...next]})
 }
 return <div className={'researchMaterials col'+(drop.active?' activeDrop':'')} aria-busy={pending} {...drop.events}>
  <div className="flex wrap">
   <b className="grow">{drop.active?t('松开添加材料','Drop to add sources'):t('研究材料','Sources')}</b>
   <button disabled={pending} onClick={()=>browse(a.cwd,path=>add([path]))}><FolderOpen/>{t('项目文件','Project files')}</button>
  </div>
  <div className="flex wrap">
   <button className="outline" disabled={pending} onClick={()=>add('file')}><FilePlus2/>{t('添加文件','Add files')}</button>
   <button className="outline" disabled={pending} onClick={()=>add('folder')}><FolderPlus/>{t('添加文件夹','Add folders')}</button>
   {(!!items.length||!!error||!!notice)&&<button disabled={pending} onClick={clear}><X/>{t('清空','Clear')}</button>}
  </div>
  <small>{pending?t('正在读取文件列表…','Reading file list…'):t('可直接拖入文件或目录。目录中的文件需勾选后才会发送。','Drop files or folders here. Select files from folders before sending.')}</small>
  {!!items.length&&<>
    <div className="flex">
     <input className="grow" type="search" aria-label={t('筛选材料','Filter sources')} value={query}
      onChange={e=>change({materialFilter:e.target.value})} placeholder={t('按名称、路径或扩展名筛选','Filter by name, path or extension')}/>
     <button disabled={pending||!allowed.length} onClick={()=>toggle(allowed,!all)}>
      {all?t('取消全选','Deselect'):t('全选','Select all')} · {allowed.length}
     </button>
    </div>
    <div className="materialRows scroll">
     {!matches.length&&<small>{t('没有匹配的材料','No matching sources')}</small>}
     {matches.map(row=><label key={row.path} title={row.path}>
      <input type="checkbox" checked={selected.has(row.path)} disabled={pending||(!auto&&row.visual&&!selected.has(row.path))}
       onChange={e=>toggle([row],e.target.checked)}/>
      {row.external&&<small>{t('项目外','External')}</small>}
      <span className="clip grow"><bdi>{row.label}</bdi></span>
      <small>{sizeLabel(row.size)}</small>
     </label>)}
    </div>
    <small aria-live="polite">{t('已选 ','Selected ')}{selected.size} / {items.length} · {t('文本 ','Text ')}{sizeLabel(text)} / 96 KB
     {(auto||visual>0)&&<> · {t('图片和 PDF ','Images and PDFs ')}{sizeLabel(visual)} / 256 MB</>}
    </small>
  </>}
  {notice&&<small role="status">{notice}</small>}
  {error&&<small role="alert">{error}</small>}
  {problem&&<small role="alert">{problem}</small>}
 </div>
}
