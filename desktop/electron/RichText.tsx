import React,{memo,useEffect,useRef,useState} from 'react'
import Markdown,{defaultUrlTransform} from 'react-markdown'
import remarkGfm from 'remark-gfm'
import remarkMath from 'remark-math'
import rehypeKatex from 'rehype-katex'
import {Check, Copy, CornerDownLeft, History, Lightbulb, X} from 'lucide-react'
import 'katex/dist/katex.min.css'
import './rich-text.css'

// Preserve literal delimiters in code. Normalize TeX syntax before Markdown
// treats the backslashes in \( and \[ as punctuation escapes.
export function mathSource(text:string){
 if(!/\\[(\[]|\$\$/.test(text))return text
 const chunks:string[]=[]
 let fence='',plain=''
 const flush=()=>{
  if(!plain)return
  chunks.push(plain.replace(/(`+)[^\n]*?\1|\\\(([\s\S]*?)\\\)|\\\[([\s\S]*?)\\\]|^ *\$\$([^\n]+?)\$\$ *$/gm,
    (raw,_code,inline,block,single)=>{
     if(_code)return raw
     if(inline!=null)return '$'+inline+'$'
     return '\n$$\n'+(block??single).trim()+'\n$$\n'
    }))
  plain=''
 }
 for(const line of text.split(/(?<=\n)/)){
  const marker=/^ {0,3}(`{3,}|~{3,})/.exec(line)?.[1]
  if(fence){
   chunks.push(line)
   if(marker?.startsWith(fence)&&line.trim()===marker)fence=''
  }else if(marker||/^(?: {4}|\t)/.test(line)){
   flush();chunks.push(line);fence=marker||''
  }else plain+=line
 }
 flush()
 return chunks.join('')
}

export async function copyText(text,language){
 try{
  await window.oggi.call('copyText',text)
 }catch{
  throw new Error(language==='en'?'Could not copy to the system clipboard.':'复制失败，请检查系统剪贴板后重试。')
 }
}

function Table({children,language}){
 const table=useRef<HTMLTableElement>(null)
 const [done,setDone]=useState(false)
 const copy=async()=>{
  if(!table.current)return
  const text=Array.from(table.current.rows,row=>Array.from(row.cells,cell=>{
    const cloned=cell.cloneNode(true) as HTMLElement
    cloned.querySelectorAll('.katex').forEach(node=>node.replaceWith(node.querySelector('annotation')?.textContent||''))
    return (cloned.textContent||'').replace(/[\t\r\n]+/g,' ').trim()
  }).join('\t')).join('\n')
  await copyText(text,language)
  setDone(true);setTimeout(()=>setDone(false),1600)
 }
 const label=language==='en'?(done?'Copied':'Copy table'):(done?'已复制':'复制表格')
 return <div className="dataBlock">
  <div className="scroll tableViewport" tabIndex={0}>
   <table ref={table}>{children}</table>
  </div>
  <button className="tableCopy" onClick={copy} title={label}>{done?<Check/>:<Copy/>}{label}</button>
 </div>
}
function CodeBlock({children,language}){
 const el=useRef<HTMLPreElement>(null)
 const [done,D]=useState(false)
 const lang=React.isValidElement(children)?String(children.props.className||'').match(/language-([^ ]+)/)?.[1]:''
 return <div className="codePanel">
  <div className="codeHeader"><small>{lang|| (language==='en'?'Code':'代码')}</small>
   <button onClick={async()=>{await copyText(el.current?.textContent||'',language);D(true);setTimeout(()=>D(false),1600)}}>
    {done?<Check/>:<Copy/>}{language==='en'?(done?'Copied':'Copy code'):(done?'已复制':'复制代码')}
   </button></div>
  <pre className="scroll" ref={el}>{children}</pre>
 </div>
}

const researchAsset=/^research-[a-f0-9]{10}-(?:r\d+-(?:E\d+(?:-sensitivity)?|Fig\d+(?:-v2)?|draft)|supp-(?:F\d+|Fig\d+|draft))\.(png|svg|pdf|json)$/
export function ResearchImage({name,alt}){
 const [data,show]=useState('')
 useEffect(()=>{
  let active=true
  show('')
  if(researchAsset.test(name)&&name.endsWith('.png')){
   window.oggi.call('researchImage',name).then(value=>{if(active)show(value)}).catch(()=>{})
  }
  return ()=>{active=false}
 },[name])
 return data?<img className="researchImage" src={data} alt={alt} loading="lazy"/>:null
}
const plugins=[remarkGfm,remarkMath]
const renderers:any=[[rehypeKatex,{trust:false,strict:'ignore',maxExpand:500,maxSize:12,errorColor:'currentColor'}]]
export const RichText=memo(function RichText({text,typing=false,language}){
 const structured=/\|[^\n]*\||\$|\\[(\[]|^`{3}|^~{3}/m.test(text)
 const animate=typing&&!structured&&text.length<5000
 const [count,N]=useState(animate?1:text.length)
 useEffect(()=>{
  if(!animate||count>=text.length)return
  const timer=setInterval(()=>N(old=>{
   const next=old+Math.max(1,Math.ceil((text.length-old)/35))
   if(next>=text.length)clearInterval(timer)
   return next
  }),18)
  return ()=>clearInterval(timer)
 },[text,animate])
 return <Markdown skipHtml urlTransform={url=>/^oggi:\/\/chat\/[a-f0-9]{32}\/?$/i.test(url)?url:defaultUrlTransform(url)} remarkPlugins={plugins} rehypePlugins={renderers} components={{
  pre:({children})=><CodeBlock language={language}>{children}</CodeBlock>,
  table:({children})=><Table language={language}>{children}</Table>,
  img:({src,alt})=><ResearchImage name={src||''} alt={alt}/>,
  a:({children,href})=>href&&researchAsset.test(href)?<button className="link" onClick={()=>href.endsWith('.pdf')?window.oggi.call('researchPDF',href):window.oggi.call('show','manuscripts/'+href)}>{children}</button>:href&&/^(https?:\/\/|oggi:\/\/chat\/)/i.test(href)?<a className="link" href={href} onClick={e=>{
    e.preventDefault()
    if(/^oggi:/i.test(href))document.dispatchEvent(new CustomEvent('oggi-open-chat',{detail:href}))
    else window.oggi.call('external',href)
  }} title={href}>{children}</a>:<span>{children}</span>
 }}>{mathSource(animate?text.slice(0,count):text)}</Markdown>
})

function localSteps(a,t){
 const messages=a.stream.filter(x=>x.role!=='detail'&&x.role!=='compacted').slice(-6)
 const answer=messages.at(-1)?.text||''
 const context=messages.map(m=>m.text).join('\n')
 const suggestions=[]
 if(a.steps?.length){
  suggestions.push(t('核对这份计划还缺哪些输入','Check which inputs are missing from this plan'))
 }
 if(/\|[^\n]*\n[\t |:-]*---/.test(answer)){
  suggestions.push(t('把上表整理成 TSV 格式','Format the table above as TSV'))
 }
 if(/RefSeq|GCF_|GCA_|基因组库|genome library/i.test(context)){
  if(/属级|属间|属分布|属上|分散|genera|diversity/i.test(answer))
   suggestions.push(t('按属去重，再比较候选物种','Compare candidates after keeping one species per genus'))
  suggestions.push(t('核对候选组装的版本和注释','Check assembly versions and annotations'))
 }else if(/工作流|workflow|流程图/i.test(context)){
  suggestions.push(t('把讨论整理成工作流草案','Turn our discussion into a draft workflow'))
 }else if(/论文|文献|article|paper|doi\b/i.test(context)){
  suggestions.push(t('列出关键结论对应的原文证据','Match each key claim to its source'))
 }else if(/error|failed|失败|报错/i.test(answer)){
  suggestions.push(t('先定位失败的步骤和原因','Identify the failing step and its cause'))
 }
 return suggestions.slice(0,2)
}

export function NextSteps({a,t,accept,resume}){
 const [hidden,hide]=useState('')
 if(a.prefs.suggestions===false||!a.ready||a.busy||a.drafts[a.inputKey]||a.popup||a.picks?.length)return null
 const previous=!a.stream.length&&a.threads.find(r=>r.area==='active'&&!r.completed&&r.path===a.cwd&&r.id!==a.sid)
 const key=a.sid+':'+a.stream.length+':'+(previous?.id||'')
 if(hidden===key)return null
 if(previous)return <div className="nextSteps"><button className="resumeChip" onClick={()=>resume(previous.path,previous.id)}><History/><span className="clip">{t('继续上次对话','Resume chat')} · {previous.title}</span></button><button aria-label={t('隐藏','Hide')} onClick={()=>hide(key)}><X/></button></div>
 if(!a.stream.length||a.stream.at(-1)?.role==='user')return null
 const normalize=text=>text.trim().replace(/[\s。！？.?！!]+$/g,'').toLowerCase()
 const asked=new Set(a.stream.filter(x=>x.role==='user').slice(-6).map(x=>normalize(x.text||'')))
 const choices=(a.nextSteps?.length?a.nextSteps:localSteps(a,t)).filter(text=>!asked.has(normalize(text)))
 if(!choices.length)return null
 return <div className="nextSteps">
  <Lightbulb/><small>{t('下一步','Next')}</small>
  <div className="nextChips">{choices.map(value=><button key={value} title={value} onClick={()=>accept(value)}>{value}<CornerDownLeft/></button>)}</div>
  <button aria-label={t('隐藏建议','Dismiss suggestions')} onClick={()=>hide(key)}><X/></button>
 </div>
}
