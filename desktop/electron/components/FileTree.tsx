import React,{useEffect,useState,useRef,useMemo} from 'react'
import {ChevronRight,ChevronDown,File,Folder,FolderOpen,ArrowUp,FolderPlus,RefreshCw,ChevronsDownUp,Trash2} from 'lucide-react'

import {dragPath} from './PathDrop'
const api=window.oggi
export const basename=(path:string)=>path.split(/[\\/]/).filter(Boolean).pop()||path
type Entry={path:string,name:string,folder:boolean,status?:string,label?:string}
type TreeProps={
 root:string,t:Function,mode?:string,entries?:Entry[],filter?:string,hidden?:boolean,
 action?:(entry:Entry)=>React.ReactNode,refresh?:number,remember?:string,selected?:string,onPick:(entry:Entry,pin?:boolean)=>void,
 onMenu?:(e:React.MouseEvent,entry:Entry)=>void,onCursor?:(entry:Entry)=>void,collapse?:number
}
const memories=new Map<string,{expanded:Set<string>,scroll:number}>()

// Virtualized tree for directories and sparse lists (Git, artifacts, attachments).
export function FileTree({root,t,mode='file',entries,filter='',hidden=false,refresh=0,remember,selected,onPick,onMenu,onCursor,action,collapse=0}:TreeProps){
 const memory=useMemo(()=>{
  if(remember&&memories.has(remember))return memories.get(remember)!
  const item={expanded:new Set<string>(),scroll:0}
  if(remember)memories.set(remember,item)
  return item
 },[root,remember])
 const [expanded,expand]=useState(memory.expanded)
 const [cache,update]=useState<Record<string,Entry[]>>({})
 const [errors,error]=useState<Record<string,string>>({})
 const [cursor,focus]=useState('')
 useEffect(()=>{if(onCursor)focus('')},[filter,hidden])
 const [viewport,measure]=useState({top:memory.scroll,height:500})
 const host=useRef<HTMLDivElement>(null)
 const ruler=useRef<HTMLDivElement>(null)
 const [rowHeight,setRowHeight]=useState(23)
 const pending=useRef(new Set<string>())
 const generation=useRef(0)
 const index=useMemo(()=>{
  if(!entries)return null
  const result=new Map<string,Map<string,Entry>>([[root,new Map()]])
  for(const item of entries){
   let parent=root
   const parts=item.name.split(/[\\/]/).filter(Boolean)
   parts.forEach((name,i)=>{
    const leaf=i===parts.length-1
    const path=leaf?item.path:parent+'/'+name
    result.get(parent)!.set(path,leaf?{...item,name}:{name,path,folder:true})
    if(!leaf&&!result.has(path))result.set(path,new Map())
    parent=path
   })
  }
  return result
 },[root,entries])
 useEffect(()=>{
  const el=host.current!
  const gauge=ruler.current!
  const obs=new ResizeObserver(()=>{
   measure(v=>({...v,height:el.clientHeight||v.height}))
   if(gauge.offsetHeight)setRowHeight(gauge.offsetHeight)
  })
  obs.observe(el)
  obs.observe(gauge)
  return ()=>obs.disconnect()
 },[])
 useEffect(()=>{
  expand(memory.expanded);focus('')
  return ()=>{generation.current++}
 },[memory])
 useEffect(()=>{
  if(collapse){memory.expanded=new Set();expand(memory.expanded)}
 },[collapse])
 useEffect(()=>{
  pending.current.clear();update({});error({});generation.current++
 },[root,refresh])
 async function load(path:string){
  if(pending.current.has(path))return
  const token=generation.current
  pending.current.add(path)
  try{
   const data=await api.call('dir',path)
   if(token===generation.current)update(prev=>({...prev,[path]:data.items}))
  }catch(e){
   if(token===generation.current)error(prev=>({...prev,[path]:String(e)}))
  }finally{if(token===generation.current)pending.current.delete(path)}
 }
 const {rows,missing}=useMemo(()=>{
  const rows:Array<Entry&{level:number,open:boolean,note?:string}>=[],missing:string[]=[]
  function walk(path:string,level:number){
   const items=index?Array.from(index.get(path)?.values()||[]):cache[path]
   if(!items){
    if(!errors[path])missing.push(path)
    rows.push({path:path+'/',name:'',note:errors[path]||t('读取中…','Loading…'),level,open:false,folder:false})
    return
   }
   for(const item of items){
    if(!hidden&&item.name.startsWith('.'))continue
    if(!item.folder&&(mode==='folder'||mode==='skill'&&item.name!=='SKILL.md'))continue
    if(filter&&!item.name.toLowerCase().includes(filter.toLowerCase())&&(!item.folder||mode==='folder'&&!expanded.has(item.path)))continue
    const open=expanded.has(item.path)
    rows.push({...item,level,open})
    if(item.folder&&open)walk(item.path,level+1)
   }
  }
  walk(root,0)
  return {rows,missing}
 },[root,index,cache,errors,expanded,filter,hidden,mode,t])
 useEffect(()=>{if(!index)missing.forEach(load)},[rows,refresh])
 useEffect(()=>{
  const el=host.current!
  if(memory.scroll&&el.scrollHeight>=memory.scroll+el.clientHeight)el.scrollTop=memory.scroll
 },[memory,rows.length])
 function toggle(row){
  const next=new Set(expanded)
  if(row.open)next.delete(row.path);else next.add(row.path)
  memory.expanded=next;expand(next)
 }
 function choose(row,pin=false){
  if(!row||row.note)return
  focus(row.path)
  if(row.folder)toggle(row)
  onPick(row,pin)
 }
 const first=Math.max(0,Math.min(Math.floor(viewport.top/rowHeight)-8,rows.length-Math.ceil(viewport.height/rowHeight)-8))
 return <div className="fileTree scroll grow" role="tree" aria-label={root} tabIndex={0} ref={host}
   onScroll={e=>{const top=e.currentTarget.scrollTop;memory.scroll=top;measure(v=>({...v,top}))}}
   onKeyDown={e=>{
    const i=rows.findIndex(x=>x.path===cursor),row=rows[i]
    let j=i
    if(e.key==='ArrowDown')j=Math.min(rows.length-1,i+1)
    else if(e.key==='ArrowUp')j=i<0?rows.length-1:Math.max(0,i-1)
    else if(e.key==='Home')j=0
    else if(e.key==='End')j=rows.length-1
    else if(e.key==='Enter')choose(row,true)
    else if(e.key==='ArrowRight'&&row?.folder){if(!row.open)choose(row);else j++}
    else if(e.key==='ArrowLeft'&&row){if(row.open)choose(row);else while(j>=0&&rows[j].level>=row.level)j--}
    else return
    e.preventDefault()
    const step=j>i?1:-1
    while(rows[j]?.note)j+=step
    if(j!==i&&rows[j]){
     focus(rows[j].path)
     onCursor?.(rows[j])
     const el=host.current!
     el.scrollTop=Math.max((j+1)*rowHeight-el.clientHeight,Math.min(el.scrollTop,j*rowHeight))
    }
   }}>
  <div ref={ruler} className="treeRowGauge" aria-hidden="true"/>
  {!rows.length&&<small>{t('没有匹配的文件','No matching files')}</small>}
  <div style={{height:rows.length*rowHeight,position:'relative'}}>
   {rows.slice(first,first+Math.ceil(viewport.height/rowHeight)+16).map((row,i)=>{
    const Arrow=row.open?ChevronDown:ChevronRight,Kind=row.folder?(row.open?FolderOpen:Folder):File
    return <React.Fragment key={row.path}><button title={row.note||row.path} role="treeitem" tabIndex={-1} aria-level={row.level+1}
      aria-expanded={row.folder?row.open:undefined} aria-selected={row.path===(cursor||selected)}
      style={{top:(first+i)*rowHeight,height:rowHeight,paddingLeft:"min("+(6+row.level*14)+"px,42%)",paddingRight:action&&!row.folder?30:5}} disabled={!!row.note}
      onClick={e=>{if(e.detail>1&&row.folder)return;choose(row,e.detail>1)}}
      draggable={!!onMenu&&!row.note} onDragStart={e=>dragPath(e,row.path)}
      onContextMenu={e=>onMenu?.(e,row)}>
      {row.note?<small className="clip">{row.note}</small>:<>
       {row.level>0&&<span className="wbGuides" style={{width:row.level*14,maxWidth:"38%"}}/>}
       {row.folder?<Arrow/>:<span style={{width:14}}/>}<Kind/><span className="clip grow">{row.label||row.name}</span>
       {row.status&&<code>{row.status}</code>}</>}
     </button>
     {action&&!row.folder&&!row.note&&<div className="treeAction" style={{top:(first+i)*rowHeight,height:rowHeight}}>{action(row)}</div>}
    </React.Fragment>
   })}
  </div>
 </div>
}

export function TreePicker({a,t,select,close}){
 const mode=a.picker.mode
 const [root,setRoot]=useState(a.picker.path),[path,P]=useState(root),[folder,F]=useState(root)
 const [filter,Q]=useState(''),[hidden,H]=useState(false),[name,N]=useState(null),[remove,R]=useState(false)
 const [refresh,U]=useState(0)
 const request=useRef(0)
 const location=useRef<HTMLInputElement>(null)
 const [failure,fail]=useState('')
 React.useLayoutEffect(()=>()=>{request.current++},[])
 function updatePath(value){
  request.current++;P(value);R(false);N(null);fail('')
 }
 function chooseFolder(value){
  F(value);updatePath(value)
  requestAnimationFrame(()=>{if(location.current)location.current.scrollLeft=location.current.scrollWidth})
 }
 async function go(target,confirm=false){
  const id=++request.current
  fail('')
  try{
   const dir=await api.call('dir',await target)
   if(id!==request.current)return
   if(confirm)return select(dir.path)
   setRoot(dir.path);chooseFolder(dir.path);Q('');U(x=>x+1)
  }catch(e){if(id===request.current)fail(t('无法打开该目录，请检查路径。','Cannot open this directory. Check the path.'))}
 }
 return <div className="col grow">
  <div className="flex"><button aria-label={t('上一级','Parent')} onClick={()=>go(folder+'/..')}><ArrowUp/></button>
   <button onClick={()=>go(a.home)}>~</button><input ref={location} className="grow" aria-label={t("目录路径","Folder path")} title={path} value={path} onChange={e=>updatePath(e.target.value)} onKeyDown={e=>{if(e.key==='Enter'&&!e.nativeEvent.isComposing&&path.trim()){e.preventDefault();go(path)}}}/>
   <button disabled={!path.trim()} onClick={()=>go(path)}>{t('前往','Go')}</button></div>
  {failure&&<small role="alert">{failure}</small>}
  <div className="flex"><input className="grow" placeholder={t('筛选文件','Filter files')} value={filter} onChange={e=>{Q(e.target.value);chooseFolder(root)}}/>
   <label><input type="checkbox" checked={hidden} onChange={e=>{H(e.target.checked);chooseFolder(root)}}/>{t('隐藏文件','Hidden files')}</label>
   <button disabled={path!==folder} onClick={()=>N('')}><FolderPlus/>{t('新建文件夹','New folder')}</button>
   {folder!==root&&path===folder&&<button title={t('移到废纸篓','Trash folder')} onClick={()=>R(true)}><Trash2/></button>}</div>
  {name!=null&&<form className="flex" onSubmit={e=>{e.preventDefault();go(api.call('mkdir',folder,name))}}><input className="grow" autoFocus required value={name} onChange={e=>N(e.target.value)}/><button>{t('创建','Create')}</button></form>}
  {remove&&<div className="flex"><span className="clip grow">{folder}</span><button onClick={()=>R(false)}>{t('取消','Cancel')}</button>
   <button onClick={()=>{R(false);go(api.call('trash',folder).then(()=>root))}}>{t('确认移到废纸篓','Confirm move to trash')}</button></div>}
  <FileTree key={root} {...{root,t,mode,filter,hidden,refresh}} selected={folder}
   onCursor={row=>chooseFolder(row.folder?row.path:row.path.slice(0,-row.name.length-1)||root)}
   onPick={row=>{
   if(row.folder)chooseFolder(row.path);else select(row.path)
  }}/>
  <div className="flex end"><small className="clip grow" title={folder}>{folder}</small>
   <button onClick={close}>{t('取消','Cancel')}</button>
   {mode!=='file'&&<button className="primary" disabled={!path.trim()} onClick={()=>path===folder?select(folder):go(path,true)}>{mode==='skill'?t('安装此文件夹中的技能','Install from folder'):t('使用此目录','Use folder')}</button>}</div>
 </div>
}

export function Explorer({a,t,preview,menu}){
 const [refresh,U]=useState(0),[collapse,C]=useState(0),[hidden,H]=useState(false),[filter,Q]=useState('')
 return <div className="wbTree col grow">
  <div className="flex"><b className="clip grow" title={a.cwd}>{basename(a.cwd)}</b>
   <button className="icon" title={t('刷新','Refresh')} onClick={()=>U(x=>x+1)}><RefreshCw/></button>
   <button className="icon" title={t('全部折叠','Collapse all')} onClick={()=>C(x=>x+1)}><ChevronsDownUp/></button></div>
  <div className="flex"><input className="grow" placeholder={t('筛选文件','Filter files')} value={filter} onChange={e=>Q(e.target.value)}/>
   <label><input type="checkbox" checked={hidden} onChange={e=>H(e.target.checked)}/>{t('隐藏','Hidden')}</label></div>
  <FileTree key={a.cwd} root={a.cwd} remember={a.cwd} {...{t,refresh,collapse,hidden,filter}} onMenu={menu}
   onPick={(r,pin)=>{if(!r.folder)preview(r.path,pin)}}/>
 </div>
}
