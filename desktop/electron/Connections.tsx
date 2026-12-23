import React, {useState, useEffect, useRef} from 'react'
import {Plug, ChevronUp as ChevronUpIcon, Check, ChevronDown, ChevronRight, Copy, Eye, EyeOff, GripVertical, Pencil, Plus, Search, Server, Trash2, X, RefreshCw, Star} from 'lucide-react'
import './connections.css'
import openai from '@lobehub/icons-static-svg/icons/openai.svg'
import claude from '@lobehub/icons-static-svg/icons/claude.svg'
import deepseek from '@lobehub/icons-static-svg/icons/deepseek.svg'
import gemini from '@lobehub/icons-static-svg/icons/gemini.svg'
import qwen from '@lobehub/icons-static-svg/icons/qwen.svg'
import kimi from '@lobehub/icons-static-svg/icons/kimi.svg'
import zhipu from '@lobehub/icons-static-svg/icons/zhipu.svg'
import zai from '@lobehub/icons-static-svg/icons/zai.svg'
import openrouter from '@lobehub/icons-static-svg/icons/openrouter.svg'
import groq from '@lobehub/icons-static-svg/icons/groq.svg'
import mistral from '@lobehub/icons-static-svg/icons/mistral.svg'
import xai from '@lobehub/icons-static-svg/icons/xai.svg'
import siliconcloud from '@lobehub/icons-static-svg/icons/siliconcloud.svg'
import volcengine from '@lobehub/icons-static-svg/icons/volcengine.svg'
import ollama from '@lobehub/icons-static-svg/icons/ollama.svg'
import lmstudio from '@lobehub/icons-static-svg/icons/lmstudio.svg'
import vllm from '@lobehub/icons-static-svg/icons/vllm.svg'
import nvidia from '@lobehub/icons-static-svg/icons/nvidia.svg'
import together from '@lobehub/icons-static-svg/icons/together.svg'
const marks={openai,claude,deepseek,gemini,qwen,kimi,zhipu,zai,openrouter,groq,mistral,xai,siliconcloud,volcengine,ollama,lmstudio,vllm,nvidia,together}

type Template={id:string,name:string,base:string,group:string,protocol:string,model:string,aliases:string,regions:string[]}
function preset(id:string,name:string,base:string,group='cloud',protocol='openai',model='',aliases='',regions:string[]=[]):Template {
  return {id,name,base,group,protocol,model,aliases,regions}
}
const custom=preset('custom','', '', 'custom')
const templates=[
  custom,
  preset('deepseek','DeepSeek','https://api.deepseek.com','cloud','pi:deepseek','deepseek-flash','深度求索'),
  preset('openai','OpenAI','https://api.openai.com/v1','cloud','openai','','GPT'),
  preset('claude','Anthropic','https://api.anthropic.com/v1','cloud','anthropic','','Claude'),
  preset('gemini','Gemini','https://generativelanguage.googleapis.com/v1beta/openai','cloud','openai','','Google 谷歌'),
  preset('qwen','Qwen','https://dashscope.aliyuncs.com/compatible-mode/v1','cloud','openai','','通义千问 阿里 百炼 DashScope',['https://dashscope-intl.aliyuncs.com/compatible-mode/v1']),
  preset('kimi','Kimi','https://api.moonshot.cn/v1','cloud','openai','','Moonshot 月之暗面',['https://api.moonshot.ai/v1']),
  preset('zhipu','智谱 GLM','https://open.bigmodel.cn/api/paas/v4','cloud','openai','','BigModel'),
  preset('zai','Z.ai','https://api.z.ai/api/paas/v4','cloud','openai','','GLM'),
  preset('volcengine','Volcengine','https://ark.cn-beijing.volces.com/api/v3','cloud','openai','','火山引擎 方舟 豆包'),
  preset('mistral','Mistral','https://api.mistral.ai/v1'),
  preset('xai','xAI','https://api.x.ai/v1','cloud','responses','','Grok'),
  preset('openrouter','OpenRouter','https://openrouter.ai/api/v1','gateway'),
  preset('siliconcloud','SiliconFlow','https://api.siliconflow.cn/v1','gateway','openai','','硅基流动',['https://api.siliconflow.com/v1']),
  preset('groq','Groq','https://api.groq.com/openai/v1','gateway'),
  preset('nvidia','NVIDIA','https://integrate.api.nvidia.com/v1','gateway'),
  preset('together','Together AI','https://api.together.ai/v1','gateway'),
  preset('ollama','Ollama','http://localhost:11434/v1','local'),
  preset('lmstudio','LM Studio','http://localhost:1234/v1','local'),
  preset('vllm','vLLM','http://localhost:8000/v1','local')
]
const protocolNames={openai:'OpenAI · Chat Completions',responses:'OpenAI · Responses',anthropic:'Anthropic · Messages','pi:deepseek':'DeepSeek · Chat Completions'}
function matches(row){
  if(row.provider==='chatgpt')return {id:'openai',name:row.label,group:'account'}
  return templates.find(x=>x!==custom&&[x.base,...x.regions].includes(row.base_url))||custom
}
function Mark({id}){
  return <span className="pMark">{marks[id]?<img alt="" draggable={false} src={marks[id]}/>:<Server/>}</span>
}
const modelIDs=(x,extra=[])=>[...new Set([x.default_model,x.model,x.saved_model,...x.models||[],...extra].filter(m=>m&&!x.removed_models?.includes(m)))]
function Button({icon:I,text,click,disabled=false}){
 return <button type="button" className="icon" title={text} aria-label={text} disabled={disabled} onClick={click}><I/></button>
}

const docs={
 deepseek:'https://api-docs.deepseek.com/',
 openai:'https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create',
 claude:'https://platform.claude.com/docs/en/manage-claude/api-keys',
 gemini:'https://ai.google.dev/gemini-api/docs/openai',
 qwen:'https://help.aliyun.com/zh/model-studio/base-url',
 kimi:'https://platform.kimi.com/docs/get-your-api-key',
 zhipu:'https://docs.bigmodel.cn/cn/guide/start/quick-start',
 zai:'https://docs.z.ai/api-reference/introduction',
 volcengine:'https://docs.volcengine.com/docs/ark/chat-api',
 mistral:'https://docs.mistral.ai/resources/migration-guides',
 xai:'https://docs.x.ai/developers/rest-api-reference/inference/responses'
}
function groupName(group,t){
 return {cloud:t('官方直连','Direct'),gateway:t('推理平台','Platforms'),local:t('本地服务','Local'),custom:t('自定义','Custom'),account:t('账户','Account')}[group]
}
function TemplateGrid({t,onPick,close}){
 const [search,query]=useState(''),[group,choose]=useState('cloud')
 const byGroup=['cloud','gateway','local']
 const visible=templates.filter(x=>x.group===group&&[x.id,x.name,x.base,...x.regions,x.aliases].join(' ').toLowerCase().includes(search.trim().toLowerCase()))
 const hints={
   cloud:t('直连厂商 API。使用百炼或火山方舟时，请核对具体模型的提供方。','Direct vendor APIs. Check the model publisher on Alibaba Cloud or Volcengine.'),
   gateway:t('请求会发送到所选平台。平台可能托管模型或转发至其他服务。','Requests go to this platform, which may host models or route to other services.'),
   local:t('默认连接本机端口。请先启动相应服务。','Start the local server before connecting to its default port.')
 }
 return <div className="conns">
  <div className="flex"><h2 className="grow">{t('添加供应商','Add provider')}</h2><button onClick={close}>{t('取消','Cancel')}</button></div>
  <div className="presetSearch"><Search/><input placeholder={t('搜索当前分类的供应商或域名','Search this category by provider or host')} value={search} onChange={e=>query(e.target.value)}/>{search&&<Button icon={X} text={t('清空','Clear')} click={()=>query('')}/>}</div>
  <div className="flex"><div className="pTabs">{byGroup.map(k=><button key={k} aria-pressed={group===k} className={group===k?'on':''} onClick={()=>{choose(k);query('')}}>{groupName(k,t)}</button>)}</div><small className="grow"/><small>{visible.length} {t('个预设','presets')}</small></div>
  <small>{hints[group]}</small>
  <div className="presetGrid">{visible.map(x=><button key={x.id} onClick={()=>onPick(x)} title={x.base}><Mark id={x.id}/><span className="presetIdentity"><b>{x.name}</b><small>{new URL(x.base).host}</small></span></button>)}</div>
  {!visible.length&&<p className="empty">{t('当前分类没有匹配项','No matches in this category')}</p>}
  <button className="presetCustom" onClick={()=>onPick(custom)}><Mark id="custom"/><span className="grow"><b>{t('自定义供应商','Custom provider')}</b><small className="block">{t('使用自己的接口地址，选择兼容协议','Connect your own endpoint using a compatible API')}</small></span><ChevronRight/></button>
 </div>
}

function discoveryMessage(t,result){
 const code=result.status
 if(code){
  const advice={
   401:t('身份验证失败，请检查密钥是否填写、是否有效。','Authentication failed. Check the API key.'),
   403:t('服务商或网关拒绝访问。请核对模型列表权限和服务商的访问限制。','Access denied. Check model list permissions and gateway restrictions.'),
   404:t('找不到模型列表，请核对接口路径是否需要 /v1。','Models endpoint not found. Check whether the base URL needs /v1.'),
   429:t('请求受限，请检查额度或稍后再试。','Check your quota or try again later.')
  }
  return 'HTTP '+code+' · '+(advice[code]||(code>=300&&code<400?t('接口要求跳转，请直接填写目标地址。','Redirect blocked. Enter the final URL.'):t('模型列表请求失败。','Model list request failed.')))
 }
 if(!result.error)return t('接口返回的模型列表为空，可手动填写模型 ID。','The list is empty. Enter a model ID manually.')
 return ({
  tls:t('TLS 连接失败，请检查证书和域名。','TLS error. Check the certificate and hostname.'),
  dns:t('无法解析域名，请核对接口地址。','Cannot resolve the host. Check the URL.'),
  timeout:t('请求模型列表超时。','Model list request timed out.'),
  network:t('无法连接到服务商，请检查网络和端口。','Connection failed. Check the network and port.'),
  format:t('接口未返回可解析的模型列表，请核对协议和地址。','Unexpected model list format. Check the protocol and URL.')
 })[result.reason]||t('未能读取模型列表，可手动填写模型 ID。','Model list unavailable. Enter IDs manually.')
}

function endpointOrigin(base){
 try{
  const url=new URL(base)
  if(/^https?:$/.test(url.protocol)&&!url.username&&!url.password&&!url.search&&!url.hash)return url.origin
 }catch{}
 return ''
}

function Editor({t,send,a,initial,template,back,close}){
 const [data,D]=useState(initial)
 const [show,E]=useState(false),[clear,Clear]=useState(false)
 const [entry,M]=useState(''),[query,Q]=useState(''),[response,R]=useState<any>(null)
 const [loading,L]=useState(false),[saving,S]=useState(false),[issue,I]=useState('')
 const ticket=useRef('')
 const originalError=useRef(a.connectionError)
 const direct=template.group==="cloud"
 const managed=data.provider.startsWith('pi:')
 const origin=endpointOrigin(data.base_url)
 const suggestV1=template.id==='custom'&&origin&&new URL(data.base_url).pathname==='/'&&data.provider!=='anthropic'
 function editBase(base_url){
   const keep=origin&&endpointOrigin(base_url)===origin
   changed({base_url,api_key:keep?data.api_key:''})
   if(!keep&&data.api_key)I(t('接口来源已变，已清空密钥，请重新输入。','Endpoint origin changed. Re-enter the key.'))
 }
 const removed=!!initial.has_key&&(data.provider!==initial.provider||data.base_url.trim().replace(/\/+$/,'')!==initial.base_url)
 const retain=!!initial.id&&!!initial.has_key&&!clear&&!removed&&!data.api_key
 const changed=(changes)=>{
   const endpointChange='provider' in changes||'base_url' in changes||'api_key' in changes
   I('')
   if(endpointChange){ticket.current='';L(false);R(null)}
   D({...data,...changes})
 }
 useEffect(()=>{
   if(!a.profilePreview||a.profilePreview.request!==ticket.current)return
   L(false);R(a.profilePreview)
 },[a.profilePreview])
 useEffect(()=>{if(a.connectionError&&a.connectionError!==originalError.current){S(false);I(a.connectionError.message)}},[a.connectionError])
 const models=data.models as string[]
 const model=data.model.trim()
 const add=(ids)=>{
   const next=[...new Set([...models,...ids.map(v=>v.trim()).filter(Boolean)])]
   changed({models:next,model:model||next[0]||''});M('')
 }
 const remove=(id)=>{
   const next=models.filter(v=>v!==id)
   changed({models:next,model:model===id?next[0]||'':model})
 }
 function payload(){
   return {id:data.id||'',label:data.label.trim(),provider:data.provider,base_url:data.base_url.trim(),api_key:retain?null:data.api_key.trim(),model,models:[...new Set([model,...models].filter(Boolean))]}
 }
 function validate(saving){
   if(!data.label.trim()&&saving)return t('请填写供应商名称','Enter a provider name')
   if(!managed){
     try{
      const u=new URL(data.base_url)
      if(!['https:','http:'].includes(u.protocol)||u.username||u.password||u.search||u.hash)throw Error()
      if(u.protocol==='http:'&&data.api_key&&!['localhost','127.0.0.1','[::1]'].includes(u.hostname))return t('带密钥的远程接口需要 HTTPS','Use HTTPS for remote API keys')
     }catch{return t('请填写完整的接口地址','Enter a valid API base URL')}
   }
   if(removed&&!data.api_key&&!clear)return t('接口已变动，请重新填写密钥，或选择无需密钥。','Endpoint changed. Re-enter your key or choose no key.')
   if(data.provider==='pi:deepseek'&&!data.api_key&&!retain)return t('请填写密钥','Enter the API key')
   if(saving&&!model&&!entry.trim())return t('请选择或填写默认模型','Choose or enter a default model')
   return ''
 }
 function fetchModels(){
   const message=validate(false)
   if(message){I(message);return}
   ticket.current=crypto.randomUUID()
   R(null);L(true);I('');send('desktop_profile_preview',{...payload(),request:ticket.current})
 }
 function save(){
   const message=validate(true)
   if(message){I(message);return}
   const p=payload()
   const more=entry.split(/[,，\n]/).map(x=>x.trim()).filter(Boolean)
   p.models=[...new Set([...p.models,...more])]
   p.model=p.model||p.models[0]
   S(true);send('desktop_save_profile',p)
 }
 const list=response?.models||[]
 const options=list.filter(x=>x.toLowerCase().includes(query.toLowerCase()))
 const proto=(provider)=>changed({provider,api_key:'',base_url:provider==='pi:deepseek'?'https://api.deepseek.com':data.base_url})
 const field=(title,children)=><div className="pField"><span>{title}</span><div>{children}</div></div>
 return <div className="conns pEditor">
  <div className="flex">

   <h2 className="grow">{initial.id?t('编辑供应商','Edit provider'):t('添加供应商','Add provider')}</h2>
   <button onClick={back} className="presetName"><Mark id={template.id}/>{template.name||t('自定义','Custom')}<ChevronDown/></button>
  </div>
  <div className="pGroup">
   {field(t('名称','Name'),<input autoFocus={template.id==='custom'} placeholder={t('例如，实验室模型服务','Example: Lab inference server')} value={data.label} onChange={e=>changed({label:e.target.value})}/>)}
   {field(t('接口协议','API format'),<select value={data.provider} onChange={e=>proto(e.target.value)}>
    {Object.entries(protocolNames).filter(([id])=>!id.startsWith('pi:')||template.id==='deepseek').map(([id,name])=><option key={id} value={id}>{name}</option>)}
    {managed&&data.provider!=='pi:deepseek'&&<option value={data.provider}>{data.provider}</option>}
   </select>)}
   {field(t('接口地址','Base URL'),<>
    <input readOnly={managed||direct} placeholder="https://example.com/v1" value={data.base_url} onChange={e=>editBase(e.target.value)}/>
    {suggestV1&&<div className="endpointSource"><small>{t('当前请求 /models，部分服务需要 /v1/models。','Using /models. Some services require /v1/models.')}</small>
     <button type="button" onClick={()=>editBase(origin+'/v1')}>{t('补上 /v1','Add /v1')}</button></div>}
    {template.regions?.length>0&&<div className="pRegions">{[template.base,...template.regions].map((v,i)=><button key={v} className={data.base_url===v?'active':''} onClick={()=>changed({base_url:v,api_key:''})}>{i?t('国际','Global'):t('中国大陆','Mainland China')}</button>)}</div>}
    {direct&&<div className="endpointSource"><small>{t("官方地址已固定","Official endpoint locked")}</small>
     <button type="button" onClick={()=>window.oggi.call("external",data.base_url==="https://api.moonshot.ai/v1"?"https://platform.kimi.ai/docs/get-your-api-key":docs[template.id])}>{t("官方文档","Vendor docs")} ↗</button>
    </div>}
    {template.group==="gateway"&&<small className="block">{t("此连接使用推理平台，可能经过第三方服务。","This endpoint uses a platform that may route through third parties.")}</small>}
   </>)}
   {field(t('密钥','API key'),<><div className="pSecret"><input type={show?'text':'password'} disabled={clear} autoComplete="off" spellCheck={false} placeholder={retain?t('已保存，留空保留','Keep stored key'):(template.group==='local'||template.id==='custom'?t('本地服务可留空','Optional for local services'):t('输入 API 密钥','Enter API key'))} value={data.api_key} onChange={e=>changed({api_key:e.target.value})}/><Button icon={show?EyeOff:Eye} click={()=>E(!show)} text={t('显示或隐藏密钥','Show or hide key')}/></div>
   {initial.has_key&&!managed&&<label className="pCheck"><input type="checkbox" checked={clear} onChange={e=>{Clear(e.target.checked);changed({api_key:''})}}/>{t('无需密钥，移除原密钥','No key, remove existing key')}</label>}</>)}
  </div>
  <div className="flex"><h3 className="grow">{t('模型配置','Models')}</h3><button className="outline" disabled={loading||saving} onClick={fetchModels}><RefreshCw className={loading?'spinning':''}/>{loading?t('正在获取','Loading'):t('获取模型','Fetch models')}</button></div>
  <div className="pGroup">
   {field(t('默认模型','Default model'),<input list="provider-options" value={data.model} placeholder={t('输入模型 ID 或从列表选择','Enter model ID or pick from list')} onChange={e=>changed({model:e.target.value})}/>)}
   <datalist id="provider-options">{[...new Set([...models,...list])].map(x=><option key={x} value={x}/>)}</datalist>
   {field(t('其他模型','More models'),<div className="flex"><input className="grow" placeholder={t('多个模型 ID 用逗号分隔','Comma-separated model IDs')} value={entry} onChange={e=>M(e.target.value)} onKeyDown={e=>{if(e.key==='Enter'){e.preventDefault();add(entry.split(/[,，]/))}}}/><Button icon={Plus} text={t('加入列表','Add models')} disabled={!entry.trim()} click={()=>add(entry.split(/[,，]/))}/></div>)}
   {(models.length>0||model)&&<div className="pTags">{[...new Set([model,...models].filter(Boolean))].map(id=><span key={id} className={id===model?'default':''}><button title={t('设为默认模型','Set as default')} onClick={()=>changed({model:id,models:[...new Set([...models,model].filter(Boolean))]})}>{id===model&&<Star/>}{id}</button><Button icon={X} text={t('移除','Remove')} click={()=>remove(id)}/></span>)}</div>}
   {response&&(list.length?<><div className="presetSearch"><Search/><input className="grow" value={query} onChange={e=>Q(e.target.value)} placeholder={t('筛选模型','Filter models')}/><small>{list.length} · {response.elapsed} ms</small></div>
    <div className="scroll pOptions">{options.map(id=><label key={id}><input type="checkbox" checked={model===id||models.includes(id)} onChange={e=>e.target.checked?add([id]):remove(id)}/>{id}</label>)}</div></>:<small role="status" className="warning">{discoveryMessage(t,response)}</small>)}
  </div>
  <div className="pFooter flex">{issue?<span className="grow warning">{issue}</span>:<small className="grow">{t('保存在本机','Saved locally')}</small>}<button onClick={close}>{t('取消','Cancel')}</button><button className="primary" onClick={save} disabled={saving||a.busy||!a.ready}>{saving?t('保存中…','Saving…'):t('保存','Save')}</button></div>
 </div>
}
export function Connections({a,t,send,pref,nav,changeView,screen}){
 const [query,Q]=useState(''),[editing,D]=useState(null)
 const [remove,R]=useState(''),[drag,G]=useState(''),[expand,B]=useState('')
 const [checking,H]=useState('')
 useEffect(()=>{H('')},[a.discovery])
 const before=useRef(a.profiles)
 const items=a.profiles?.items||[], order=a.prefs.connectionOrder||[]
 const rank=id=>order.includes(id)?order.indexOf(id):order.length
 const sorted=items.slice().sort((x,y)=>rank(x.id)-rank(y.id))
 const rows=sorted.filter(x=>[x.label,x.base_url,x.provider,...modelIDs(x,a.available?.[x.id])].join(' ').toLowerCase().includes(query.trim().toLowerCase()))
 function view(k){R('');changeView(k);document.querySelector('.settingsbody')?.scrollTo(0,0)}
 useEffect(()=>{
  if(before.current!==a.profiles&&a.profiles?.notice==='saved'){view('list');Q('');B(a.profiles.saved_id)}
  before.current=a.profiles
 },[a.profiles])
 function pick(template,source=null,copy=false){
  const next=source?{...source,id:copy?'':source.id,model:source.default_model||source.saved_model||source.model,models:source.models||[],
    label:source.label+(copy?t(' 副本',' copy'):''),api_key:'',has_key:!copy&&source.has_key}:
    {label:template.name,provider:template.protocol,base_url:template.base,model:template.model,api_key:'',models:[]}
  D({template,initial:next});view('edit')
 }
 if(screen==='select')return <TemplateGrid t={t} onPick={pick} close={()=>view('list')}/>
 if(screen==='edit')return <Editor {...editing} t={t} a={a} send={send} close={()=>view('list')} back={()=>view('select')}/>
 function reorder(target){
  if(!drag||target===drag||query)return
  const ids=sorted.map(x=>x.id)
  const at=ids.indexOf(target)
  ids.splice(ids.indexOf(drag),1);ids.splice(at,0,drag)
  G('');pref({connectionOrder:ids})
 }
 return <section className="conns">
  <div className="flex"><h2 className="grow">{t('供应商','Providers')} <small>{items.length}</small></h2>
   {!!a.profiles?.removed&&<button disabled={a.busy} onClick={()=>send('desktop_restore_profiles',{})}>{t('恢复内置连接','Restore linked accounts')}</button>}
   <button className="primary" onClick={()=>view('select')}><Plus/>{t('添加供应商','Add provider')}</button>
  </div>
  <div className="presetSearch"><Search/><input className="grow" placeholder={t('搜索供应商、地址或模型','Search providers, endpoints or models')} value={query} onChange={e=>Q(e.target.value)}/>{query&&<Button icon={X} text={t('清空','Clear')} click={()=>Q('')}/>}</div>
  <div className="providerList">{rows.map(x=>{
    const template=matches(x)
    const ids=modelIDs(x,a.available?.[x.id])
    const details=expand===x.id
    const check=a.discovery?.[x.id]
    const fetch=()=>{H(x.id);B(x.id);send("desktop_profile_models",{id:x.id})}
    return <article key={x.id} className={'providerCard '+(x.is_default?'current':'')} onDragOver={e=>e.preventDefault()} onDrop={e=>{e.preventDefault();reorder(x.id)}}>
     <div className="pLine">
      <span className="grip" title={t('拖动排序','Drag to reorder')} draggable={!query} onDragStart={e=>{G(x.id);e.dataTransfer.setData('text/plain',x.id)}} onDragEnd={()=>G('')}><GripVertical/></span>
      <Mark id={template.id}/>
      <button className="pInfo" onClick={()=>B(details?'':x.id)} aria-expanded={details}>
       <span className="flex"><b className="clip">{x.label}</b>{x.is_default&&<small className="pBadge"><Check/>{t('默认供应商','Default provider')}</small>}{x.active&&!x.is_default&&<small>{t('当前对话','This chat')}</small>}</span>
       <span className="pSub"><span>{groupName(template.group,t)} · </span><span className="clip">{x.default_model||t('本机默认模型','Local default')}</span><ChevronDown/></span>
      </button>
      <div className="actions">
       {<Button icon={checking===x.id?RefreshCw:Plug} text={t('检测模型接口','Check models endpoint')} disabled={!!checking} click={fetch}/>}
       {x.provider!=='chatgpt'&&<Button icon={Copy} text={t('复制配置（不含密钥）','Duplicate without key')} click={()=>pick(template,x,true)}/>}
       {x.editable&&<Button icon={Pencil} text={t('编辑','Edit')} click={()=>pick(template,x)}/>}
       <Button disabled={a.busy} icon={Trash2} text={t('删除供应商','Delete provider')} click={()=>R(x.id)}/>
       {(x.is_default?<Button icon={details?ChevronUpIcon:ChevronDown} text={t('详情','Details')} click={()=>B(details?'':x.id)}/>:<button disabled={a.busy} className="outline" onClick={()=>send('desktop_switch_profile',{id:x.id})}>{t('启用','Use')}</button>)}
      </div>
     </div>
     {remove===x.id&&<div className="flex pConfirm"><span className="grow">{x.editable?t('删除此连接及其本机密钥？','Delete profile and its saved key?'):t('从桌面移除，保留本机账户和命令行配置。','Remove from desktop only. Keep local credentials.')}</span><button onClick={()=>R('')}>{t('取消','Cancel')}</button><button className="primary" onClick={()=>{send('desktop_delete_profile',{id:x.id,confirmed:true});R('')}}>{t('确认删除','Remove')}</button></div>}
     {details&&<div className="pDetails">{x.base_url&&<small className="break">{protocolNames[x.provider]||x.provider}　{x.base_url}</small>}
      {<div className="flex">
       <label className="grow"><span>{t('默认模型','Default model')}</span>
       <select className="grow" disabled={a.busy||!ids.length} value={x.default_model||''} onChange={e=>send('desktop_default_model',{id:x.id,model:e.target.value})}>
       {!x.default_model&&ids.length>0&&<option disabled value="">{t("请选择","Select")}</option>}
       {ids.length?ids.map(m=><option key={m}>{m}</option>):<option>{t('获取模型后选择','Fetch models first')}</option>}</select></label>
       <button disabled={!!checking} onClick={fetch}><RefreshCw className={checking===x.id?'spinning':''}/>{t('获取模型','Fetch models')}</button>
      </div>}
      <details className="modelManage"><summary>{t('管理模型','Manage models')} · {ids.length}</summary>
       <div className="scroll">{ids.map(m=><div className="flex" key={m}>
        <span className="grow break">{m}</span>
        {m===x.default_model||x.active&&m===x.model?<small>{m===x.default_model?t('默认','Default'):t('当前','In use')}</small>:
        <Button icon={Trash2} text={t('删除模型','Remove model')+' '+m} disabled={a.busy} click={()=>send('desktop_remove_model',{id:x.id,model:m})}/>}
       </div>)}</div>
       <small>{t('删除仅影响本机列表。请先切换默认或当前模型再删除。','Switch current or default models before removing them locally.')}</small>
       {!!x.removed_models?.length&&<button onClick={()=>send('desktop_remove_model',{id:x.id,restore:true})}>{t('恢复模型列表','Restore model list')}</button>}
      </details>
      {checking===x.id?<small>{t("正在获取模型…","Fetching models…")}</small>:check&&<small>{check.error||!check.models.length?discoveryMessage(t,check):t('模型接口可用','Models endpoint available')+' · '+check.models.length+t(' 个模型',' models')+' · '+check.elapsed+' ms'}</small>}
      {!x.editable&&<small>{x.provider==='chatgpt'?t('使用本机登录状态','Uses local sign-in'):t('来自命令行配置，复制后可独立编辑。','From CLI configuration. Duplicate to edit separately.')}</small>}
     </div>}
    </article>
  })}</div>
  {!rows.length&&<p className="empty">{t('没有匹配的供应商','No matching providers')}</p>}
  <div className="card"><button className="row flex" onClick={()=>nav('usage')}>{t('用量统计','Usage')}<ChevronRight/></button></div>
 </section>
}
