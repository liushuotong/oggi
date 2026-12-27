import React,{useEffect,useState as state} from 'react'
import {ArrowLeft,Bot,Check,ChevronRight,Inbox,Pause,Play,Plus,RefreshCw,Send,ShieldCheck,Trash2,Users} from 'lucide-react'

export function ExecutionSettings({a,t,send}){
 const runtime=a.execution?.session===a.sid&&a.execution?.workspace===a.cwd?a.execution:null
 const options=runtime?.execution_options
 const open=runtime?.mode==='open'
 const action=payload=>send('desktop_runtime',{session:a.sid,workspace:a.cwd,...payload})
 useEffect(()=>{if(a.sid)action({action:'get_execution_options'})},[a.sid,a.cwd])
 if(!options)return null
 const save=changes=>action({action:'set_execution_options',options:changes})
 const automatic=open&&options.auto_execute
 const limit=(name,label,min,max,disabled=false)=><label className="row flex">
  <span className="grow">{label}<small className="block">{min}–{max}</small></span>
  <input type="number" required min={min} max={max} disabled={disabled} aria-label={label} style={{width:'7em'}}
   key={name+options[name]} defaultValue={options[name]}
   onKeyDown={e=>{if(e.key==='Enter')e.currentTarget.blur()}}
   onBlur={e=>{
    const input=e.currentTarget
    if(!input.checkValidity())input.value=String(options[name])
    else if(input.valueAsNumber!==options[name])save({[name]:input.valueAsNumber})
   }}/>
 </label>
 const title=t('自动执行分析计划','Run analysis plans automatically')
 return <>
  <h3>{t('当前项目的执行设置','Execution in this project')}</h3>
  <div className="card">
   <label className="row flex"><span className="grow">{title}<small className="block">{open?
    t('普通对话可直接写文件、执行系统命令和运行计划。规划模式仍保留草稿。','Allow chat to write files, run shell commands and execute plans. Planning mode keeps drafts.'):
    t('如需自动执行，请在多智能体的权限页选择完全开放。','To enable automatic execution, select Full access in Agents → Permissions.')}</small></span>
    <input className="switch" type="checkbox" aria-label={title} checked={automatic} disabled={!open} onChange={e=>save({auto_execute:e.target.checked})}/>
   </label>
   {limit('max_auto_fix',t('每轮自动修复次数上限','Maximum repairs per turn'),0,100,!automatic)}
   {limit('max_tool_steps',t('每轮工具调用上限','Maximum tool calls per turn'),1,1000)}
  </div>
 </>
}

export function RuntimeSettings({a,t,send,multi=null}){
 const [tab,T]=state('agents'),[target,X]=state('*'),[kind,K]=state('read'),[ruleEffect,E]=state('allow')
 const [message,M]=state(''),[selected,S]=state('')
 const d=a.runtime?.session===a.sid&&a.runtime?.workspace===a.cwd?a.runtime:null
 const refresh=(agent_id='')=>send('desktop_runtime',{action:'get',session:a.sid,workspace:a.cwd,agent_id})
 useEffect(()=>{if(a.sid)refresh()},[a.sid,a.cwd])
 const agents=d?.agents||[],permissions=d?.permissions||{mode:'open',rules:[]}
 const status=s=>({queued:t('排队','Queued'),running:t('运行中','Running'),paused:t('已暂停','Paused'),completed:t('已完成','Completed'),failed:t('失败','Failed'),active:t('进行中','Active'),blocked:t('已阻塞','Blocked'),reviewing:t('验收中','Reviewing'),complete:t('已完成','Complete')}[s]||s)
 const action=(payload)=>send('desktop_runtime',{session:a.sid,workspace:a.cwd,...payload})
 const selectAgent=id=>{S(id);refresh(id)}
 const kinds={read:t('本地读取','Local read'),external:t('外部读取','External read'),delegate:t('委派','Delegate'),execute:t('执行','Execute')}
 return <section className="runtimePanel">
  <div className="runtimeTabsBar"><div className="tabs runtimeTabs">{[['agents',Bot,t('子代理','Subagents')],['multi',Users,t('并行模型','Multi-model')],['permissions',ShieldCheck,t('权限','Permissions')],['inbox',Inbox,t('收件箱','Inbox')]].map(([key,I,label])=><button key={key} className={tab===key?'on':''} onClick={()=>T(key)}><I/>{label}</button>)}</div></div>
  {tab==='multi'&&multi}
  {tab==='inbox'&&<ConversationInbox a={a} t={t} send={send}/>}
  {['agents','permissions'].includes(tab)&&<>
  <div className="flex"><small className="runtimeMeta grow">{tab==='agents'?t('当前对话','Current chat'):t('当前项目','Current project')}</small><button className="selfStart" onClick={()=>refresh(selected)}><RefreshCw/>{t('刷新','Refresh')}</button></div>
  {!d&&<div className="empty">{t('正在读取运行记录…','Loading runtime records…')}</div>}
  {d&&tab==='agents'&&<div className="runtimeList">
   {!agents.length&&<div className="empty">{t('当前对话暂无子代理。','No subagents in this chat yet.')}</div>}
   {agents.map(agent=><article className={'runtimeItem '+(selected===agent.id?'selected':'')} key={agent.id}>
    <button className="runtimeItemHead" onClick={()=>selectAgent(agent.id)}><b className="grow">{agent.task}</b><span className={'runtimeStatus '+agent.status}>{status(agent.status)}</span></button>
    <small>{agent.id} · {t('尝试','Attempt')} {agent.attempt+1}</small>
    {agent.report&&<p>{agent.report}</p>}{agent.error&&<p className="runtimeError">{agent.error}</p>}
    <div className="flex"><button disabled={a.busy||['queued','running'].includes(agent.status)} onClick={()=>action({action:'resume_agent',id:agent.id})}><Play/>{t('恢复','Resume')}</button></div>
   </article>)}
   {selected&&<form className="runtimeMessage" onSubmit={e=>{e.preventDefault();if(!message.trim())return;action({action:'send',agent_id:selected,body:message.trim(),message_id:crypto.randomUUID()});M('')}}>
    <label>{t('向选中的子代理发送消息','Message the selected subagent')}</label><div className="flex"><input className="grow" value={message} maxLength={16000} onChange={e=>M(e.target.value)} placeholder={t('运行中会于下一次模型请求前读取','Running agents read this before their next model request')}/><button className="primary"><Send/>{t('发送','Send')}</button></div>
    {d.selected_agent===selected&&<div className="runtimeMessages">{(d.agent_inbox||[]).map(row=><div key={row.message_id}><small>{row.sender} · {row.read_ms?t('已读','Read'):t('未读','Unread')}</small><p>{row.body}</p></div>)}</div>}
   </form>}
  </div>}
  {d&&tab==='permissions'&&<>
   <div className="card"><label className="row flex"><span className="grow">{t('权限模式','Permission mode')}{permissions.mode!=='open'&&<small className="block">{t('只读模式禁止执行。严格模式要求外部检索和委派先获允许。','Read-only blocks execution. Strict mode requires approval for external reads and delegation.')}</small>}</span>
    <select aria-label={t('权限模式','Permission mode')} value={permissions.mode} onChange={e=>action({action:'set_permission_mode',mode:e.target.value})}>
     <option value="open">{t('完全开放','Full access')}</option><option value="standard">{t('标准','Standard')}</option><option value="read_only">{t('只读','Read only')}</option><option value="strict">{t('严格','Strict')}</option>
    </select>
   </label></div>
   {permissions.mode!=='open'&&<>
   <form className="runtimeRule" onSubmit={e=>{e.preventDefault();action({action:'add_permission_rule',action_kind:kind,target:target.trim(),effect:ruleEffect})}}><div className="flex wrap"><select value={kind} onChange={e=>K(e.target.value)}><option value="read">{t('本地读取','Local read')}</option><option value="external">{t('外部读取','External read')}</option><option value="delegate">{t('委派','Delegate')}</option><option value="execute">{t('执行','Execute')}</option></select><input className="grow" value={target} onChange={e=>X(e.target.value)} aria-label={t('匹配目标','Target pattern')} placeholder={t('工具或路径，支持 * 通配符','Tool or path, with * wildcards')}/><select value={ruleEffect} onChange={e=>E(e.target.value)}><option value="allow">{t('允许','Allow')}</option><option value="review">{t('需确认','Review')}</option><option value="deny">{t('拒绝','Deny')}</option></select><button className="primary" disabled={!target.trim()}><Plus/>{t('添加规则','Add rule')}</button></div></form>
   <div className="runtimeList">{permissions.rules.map(rule=><div className="runtimeItem flex" key={rule.id}><span>{kinds[rule.action]||rule.action}</span><span className="grow break">{rule.target}</span><b>{status(rule.effect)==rule.effect?({allow:t('允许','Allow'),review:t('需确认','Review'),deny:t('拒绝','Deny')}[rule.effect]):status(rule.effect)}</b><button aria-label={t('删除权限规则','Delete permission rule')} onClick={()=>action({action:'remove_permission_rule',id:rule.id})}><Trash2/></button></div>)}</div>
   </>}
  </>}
  </>}
 </section>
}

function ConversationInbox({a,t,send}){
 const [chat,select]=state('')
 const reply=a.conversationInbox
 const data=reply?.workspace===a.cwd&&reply?.session===a.sid?reply:null
 const request=(action,extra={})=>send('desktop_runtime',{action,session:a.sid,workspace:a.cwd,...extra})
 const refresh=()=>chat?request('inbox_open',{chat}):request('inbox_list')
 useEffect(()=>{if(a.sid)refresh()},[a.sid,a.cwd,chat,a.runtimeUnread])
 const selected=data?.chats.find(row=>row.id===chat)
 return <section className="conversationInbox col">
  <div className="flex wrap">
   {chat&&<button className="icon" aria-label={t('返回对话列表','Back to conversations')} onClick={()=>select('')}><ArrowLeft/></button>}
   <h3 className="grow clip" title={selected?.title}>{chat?(selected?.title||t('当前对话','Current chat')):t('收件箱','Inbox')}</h3>
   <button className="icon" aria-label={t('刷新','Refresh')} onClick={refresh}><RefreshCw/></button>
  </div>
  {!data||chat&&data.chat!==chat?<small role="status">{t('正在读取消息…','Loading messages…')}</small>:!chat?
   <div className="inboxList">{data.chats.map(row=><button className="card wide" key={row.id} onClick={()=>select(row.id)}>
    <span className="grow">
     <b className="clip" title={row.title}>{row.title||t('当前对话','Current chat')}</b>
     <span className="desc"><span>{t('消息','Messages')}</span>{row.total?
      t((row.total-row.errors)+' 条报告 · '+row.errors+' 条运行错误',(row.total-row.errors)+' reports · '+row.errors+' errors'):
      t('暂无报告或运行错误','No reports or errors yet')}</span>
    </span>
    {row.unread>0?<small className="toolState">{row.unread} {t('条未读','unread')}</small>:row.total>0?<small className="toolState">{t('已读','Read')}</small>:null}
    <ChevronRight/>
   </button>)}</div>:<>
   {!!selected?.unread&&<div className="flex end"><button onClick={()=>request('inbox_ack',{chat})}><Check/>{t('全部已读','Mark all read')}</button></div>}
   <div className="inboxList">
    {!data.messages.length&&<div className="card empty"><Inbox/><small>{t('这段对话暂无消息。','No messages in this conversation.')}</small></div>}
    {data.messages.map(row=><article className="card" key={row.message_id}>
     <div className="flex wrap"><b className="grow">{row.kind==='error'?t('运行错误','Run error'):t('子代理报告','Subagent report')}</b>
      {!row.read_ms&&<button onClick={()=>request('inbox_ack',{chat,ids:[row.message_id]})}><Check/>{t('标为已读','Mark read')}</button>}</div>
     <p>{row.body}</p>
    </article>)}
   </div>
  </>}
 </section>
}

export function ProjectGoals({a,t,send,modelPicker}){
 const [objective,O]=state(''),[criterion,C]=state(''),[limit,L]=state('')
 const [machineType,MT]=state('file_exists'),[machinePath,MP]=state('')
 const goals=a.runtime?.session===a.sid&&a.runtime?.workspace===a.cwd?a.runtime.goals:null
 const action=payload=>send('desktop_runtime',{session:a.sid,workspace:a.cwd,...payload})
 const refresh=()=>action({action:'get'})
 useEffect(()=>{if(a.sid)refresh()},[a.sid,a.cwd])
 const labels={active:t('进行中','Active'),paused:t('已暂停','Paused'),blocked:t('已达轮数上限','Turn limit reached'),reviewing:t('验收中','Reviewing'),complete:t('已完成','Complete')}
 const checks={file_exists:t('文件存在','File exists'),file_sha256:t('文件校验值匹配','File checksum matches'),run_completed:t('最近一次运行已完成','Latest project run completed')}
 const needsModel=a.s.model_mode==='api'&&!a.s.model_id
 const current=goals?.find(g=>['active','reviewing','blocked'].includes(g.status))
 const create=e=>{
  e.preventDefault()
  const check=machineType==='run_completed'?{type:machineType}:{type:machineType,path:machinePath.trim()}
  action({action:'create_goal',objective:objective.trim(),criterion:criterion.trim(),turn_limit:limit?Number(limit):null,machine_checks:[check]})
 }
 useEffect(()=>{if(current){O('');C('');L('');MP('')}},[current?.id])
 return <section className="projectGoals">
  <div className="flex"><small className="grow">{t('本项目的所有对话共享目标和轮数。暂停后可创建其他目标。','All chats in this project share one goal and turn count. Pause it to start another.')}</small>
   <button className="icon" aria-label={t('刷新','Refresh')} onClick={refresh}><RefreshCw/></button></div>
  {!goals?<small role="status">{t('正在读取目标…','Loading goals…')}</small>:!current&&
   <form className="goalForm card" onSubmit={create}>
    <label>{t('项目目标','Project objective')}<textarea rows={2} maxLength={8000} value={objective} onChange={e=>O(e.target.value)} placeholder={t('要完成的具体结果','Concrete outcome to achieve')}/></label>
    <label>{t('验收标准','Acceptance criteria')}<textarea rows={3} maxLength={8000} value={criterion} onChange={e=>C(e.target.value)} placeholder={t('逐项写明完成条件和证据','List the requirements and evidence')}/></label>
    <div><label htmlFor="goalCheck">{t('本地验收','Local check')}</label><div className="goalMachine flex wrap">
     <select id="goalCheck" value={machineType} onChange={e=>MT(e.target.value)}><option value="file_exists">{checks.file_exists}</option><option value="run_completed">{checks.run_completed}</option></select>
     {machineType==='file_exists'&&<input className="grow" maxLength={1024} aria-label={t('验收文件','Evidence file')} value={machinePath} onChange={e=>MP(e.target.value)} placeholder={t('文件相对项目目录的路径','File path relative to the project')}/>}
    </div></div>
    <div className="flex wrap"><label className="flex goalLimit">{t('轮数上限','Turn limit')}<input type="number" min={1} max={100000} placeholder={t('不限','Unlimited')} value={limit} onChange={e=>L(e.target.value)}/></label>
     <div className="grow"/><button className="primary" disabled={a.busy||!objective.trim()||!criterion.trim()||(machineType==='file_exists'&&!machinePath.trim())}><Plus/>{t('创建目标','Create goal')}</button></div>
   </form>}
  {goals?.some(g=>g.status!=='complete')&&(needsModel?
   <details className="card goalModel"><summary>{t('选择验收模型','Choose a review model')}</summary>{modelPicker}</details>:
   <small className="block break">{t('验收使用当前对话模型','Review uses the current chat model')} · {a.s.model_id||t('默认模型','Default model')}</small>)}
  <div className="runtimeList">{goals?.map(goal=>{
   const verdict=typeof goal.verdict==='object'?goal.verdict:null
   const stopped=['paused','blocked'].includes(goal.status)
   const other=current&&current.id!==goal.id
   return <article className="card goalItem" key={goal.id}>
    <div className="flex"><b className="grow break">{goal.objective}</b><small className={'toolState runtimeStatus '+goal.status}>{labels[goal.status]}</small></div>
    <p>{goal.criterion}</p>
    <small>{goal.turns} / {goal.turn_limit??'∞'} {t('轮','turns')}</small>
    <small className="block break">{t('本地验收','Local check')} · {goal.machine_checks?.length?goal.machine_checks.map(x=>checks[x.type]+(x.path?' · '+x.path:'')).join(' / '):t('未配置','Not configured')}</small>
    {typeof goal.verdict==='string'&&goal.verdict&&<p className="runtimeError">{goal.verdict}</p>}
    {verdict&&<div className="goalVerdict"><p>{verdict.evidence}</p>
     {[...(verdict.machine_checks||[]),...(verdict.checks||[])].map((check,i)=><small className="block break" key={i}>{check.passed?t('通过','Passed'):t('未通过','Failed')} · {check.criterion||checks[check.type]} · {check.evidence}</small>)}
    </div>}
    {goal.status!=='complete'&&goal.status!=='reviewing'&&<div className="flex wrap goalActions">
     {!goal.machine_checks?.length?<button disabled={a.busy} onClick={()=>action({action:'set_goal_checks',id:goal.id,machine_checks:[{type:'run_completed'}]})}><Check/>{t('按最近一次运行验收','Use latest completed run')}</button>:
      <button disabled={a.busy||!!other||needsModel} onClick={()=>action({action:'verify_goal',id:goal.id})}><Check/>{t('独立验收','Verify')}</button>}
     {stopped&&<button disabled={a.busy||!!other} onClick={()=>action({action:'goal_status',id:goal.id,status:'active'})}><Play/>{t('继续','Resume')}</button>}
     {goal.status!=='paused'&&<button disabled={a.busy} onClick={()=>action({action:'goal_status',id:goal.id,status:'paused'})}><Pause/>{t('暂停','Pause')}</button>}
    </div>}
   </article>
  })}</div>
 </section>
}
