import React,{useMemo} from 'react'
import {ChevronLeft,ChevronRight,FolderOpen} from 'lucide-react'

const pageSize=8

function catalogGroups(catalog){
 const variants=new Map()
 for(const {command,origin,preset} of catalog.plugins){
  if(!variants.has(command))variants.set(command,[])
  variants.get(command).push({origin,preset,plugin:true})
 }
 return catalog.groups.map(g=>({...g,tools:g.tools.filter(i=>i.name!=='mcp')
  .flatMap(item=>variants.get(item.name)?.map(variant=>({...item,...variant}))??[item])
 })).filter(g=>g.tools.length)
}

function Pager({page,total,go,t}){
 const pages=Math.ceil(total/pageSize)
 if(!total)return null
 const first=(page-1)*pageSize+1
 return <div className="flex wrap toolPager">
  <small className="grow" aria-live="polite">{first}–{Math.min(total,first+pageSize-1)} / {total}</small>
  {pages>1&&<>
   <button disabled={page===1} onClick={()=>go(page-1)}><ChevronLeft/>{t('上一页','Previous')}</button>
   <select aria-label={t('跳转页码','Go to page')} value={page} onChange={e=>go(Number(e.target.value))}>
    {Array.from({length:pages},(_,i)=><option key={i+1} value={i+1}>{i+1} / {pages}</option>)}
   </select>
   <button disabled={page===pages} onClick={()=>go(page+1)}>{t('下一页','Next')}<ChevronRight/></button>
  </>}
 </div>
}

export function ToolCatalog({catalog,available,filter,change,open,t}){
 const groups=useMemo(()=>catalogGroups(catalog),[catalog])
 const lang=t('zh','en'),{query,category,page}=filter
 const terms=query.toLowerCase().trim().split(/\s+/)
 const matches=groups.filter(g=>!category||category==='tbtools'||g.id===category).flatMap(group=>group.tools.filter(i=>{
  if(category==='tbtools'&&!i.plugin)return false
  const text=[i.name,i.zh,i.en,i.purpose_zh,i.purpose_en,i.input_zh,i.input_en,i.output_zh,i.output_en,
   group.zh,group.en,i.origin?.code,i.origin?.name,i.origin&&'#'+i.origin.row,i.plugin&&'TBtools Rust'].join(' ').toLowerCase()
  return terms.every(term=>text.includes(term))
 }).map(item=>({group,item})))
 const rows=matches.slice((page-1)*pageSize,page*pageSize)
 const pager=<Pager page={page} total={matches.length} go={page=>change({page})} t={t}/>
 return <>
  <div className="flex filters">
   <input className="grow" type="search" value={query} onChange={e=>change({query:e.target.value,page:1})} placeholder={t('搜索工具、插件编号、用途或文件格式','Search tools, plugin IDs, uses or formats')}/>
   <select aria-label={t('工具分类','Category')} value={category} onChange={e=>change({category:e.target.value,page:1})}>
    <option value="">{t('所有分类','All categories')}</option>
    <option value="tbtools">TBtools ({catalog.plugins.length})</option>
    {groups.map(g=><option key={g.id} value={g.id}>{g[lang]} ({g.tools.length})</option>)}
   </select>
  </div>
  {pager}
  <div className="toolRows">
   {!rows.length&&<div className="empty">{t('未找到匹配的工具','No matching tools')}</div>}
   {rows.map(({group,item:i},index)=>{
    const ok=i.name==='genome-library'?true:available?.[i.name]
    return <React.Fragment key={i.origin?.row??i.name}>
     {rows[index-1]?.group.id!==group.id&&<h3>{group[lang]}</h3>}
     <button className="card wide" data-command={i.name} data-row={i.origin?.row} onClick={()=>open(i)}>
      <div className="grow break">
       <div className="flex wrap"><b>{i[lang]}</b>{i.plugin&&<small className="toolOrigin">TBtools</small>}{i.name!==i[lang]&&<code>{i.name}</code>}</div>
       {i.origin&&<small className="block">{i.origin.code} · {i.origin.name}</small>}
       <div className="toolPurpose">{i['purpose_'+lang]}</div>
      </div>
      {ok!=null&&<small className={'toolState'+(ok?'':' bad')}>{ok?t('可用','Ready'):t('缺少依赖','Missing')}</small>}<ChevronRight/>
     </button>
    </React.Fragment>
   })}
  </div>
  {matches.length>pageSize&&pager}
 </>
}

export function formArgs(schema,values,quote){
 return schema.flatMap(({key,kind,default:def})=>{
  const value=values[key]
  if(kind==='bool')return value?['--'+key]:[]
  if(value==null||value===''||String(value)===String(def))return []
  return ['--'+key,quote(value)]
 }).join(' ')
}

export function NativeForm({item,values,update,pick,help,t}){
 const lang=t('zh','en')
 function render(field){
  const {key,kind,choices,default:def}=field
  const value=values[key]??def??'',title=field[lang]
  const attrs={'aria-label':title,'data-field':key}
  if(kind==='bool')return <label key={key}><input {...attrs} type="checkbox" checked={!!value} onChange={e=>update(key,e.target.checked)}/>{title}</label>
  return <div className="flex" key={key}>
   <span className="fieldname break">{title}</span>
   {choices?.length?<select className="grow" {...attrs} value={value} onChange={e=>update(key,e.target.value)}>
    {def==null&&<option value="">{t('请选择','Choose')}</option>}
    {choices.map(option=><option key={option} value={option}>{option}</option>)}
   </select>:<input {...attrs} className="grow" type={['int','float'].includes(kind)?'number':'text'} step={kind==='int'?1:'any'}
     value={value} placeholder={key==='output'?item['output_'+lang]:kind==='file'?t('工作区内文件路径','Workspace file path'):'--'+key}
     onChange={e=>update(key,e.target.value)}/>}
   {kind==='file'&&<button className="icon" aria-label={t('浏览','Browse')+' '+title} onClick={()=>pick(key)}><FolderOpen/></button>}
  </div>
 }
 const main=f=>f.default==null||Object.hasOwn(item.preset||{},f.key)
 const extra=item.fields.filter(f=>!main(f))
 return <div className="nativeForm col">
  {item.plugin&&<small>TBtools · Rust{item.origin&&' · '+item.origin.code+' · '+item.origin.name}</small>}
  <div className="break">{item['purpose_'+lang]}</div>
  <small className="break">{t('输入','Input')} · {item['input_'+lang]}<br/>{t('输出','Output')} · {item['output_'+lang]}</small>
  {item.fields.filter(main).map(render)}
  {extra.length>0&&<details><summary>{t('可选参数','Options')} ({extra.length})</summary><div className="col">{extra.map(render)}</div></details>}
  <details><summary>{t('命令说明','Command help')} · {item.name}</summary><pre className="toolHelp">{help}</pre></details>
 </div>
}
