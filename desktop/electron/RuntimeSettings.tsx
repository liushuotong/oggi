import React,{useEffect as effect,useState as state} from 'react'
import {Bot,Check,Inbox,Pause,Play,Plus,RefreshCw,Send,ShieldCheck,Target,Trash2} from 'lucide-react'

export function RuntimeSettings({a,t,send}){
 const [tab,T]=state('agents'),[target,X]=state('*'),[kind,K]=state('read'),[ruleEffect,E]=state('allow')
 const [objective,O]=state(''),[criterion,C]=state(''),[limit,L]=state(''),[message,M]=state(''),[selected,S]=state('')
 const d=a.runtime?.session===a.sid?a.runtime:null
 const refresh=(agent_id='')=>send('desktop_runtime',{action:'get',session:a.sid,agent_id})
 effect(()=>{if(a.sid)refresh()},[a.sid])
 const agents=d?.agents||[],goals=d?.goals||[],permissions=d?.permissions||{mode:'standard',rules:[]}
 const status=s=>({queued:t('排队','Queued'),running:t('运行中','Running'),paused:t('已暂停','Paused'),completed:t('已完成','Completed'),failed:t('失败','Failed'),active:t('进行中','Active'),blocked:t('已阻塞','Blocked'),reviewing:t('验收中','Reviewing'),complete:t('已完成','Complete')}[s]||s)
 const action=(payload)=>send('desktop_runtime',{session:a.sid,...payload})
 const selectAgent=id=>{S(id);refresh(id)}
 const verdict=goal=>goal.verdict&&typeof goal.verdict==='object'?goal.verdict:null
 return <section className="runtimePanel">
  <div className="flex"><h3 className="grow">{t('持久运行控制','Durable runtime')}</h3><button onClick={()=>refresh(selected)}><RefreshCw/>{t('刷新','Refresh')}</button></div>
  <small>{t('事件游标','Event cursor')} {a.runtimeCursor||0} · {t('未读','Unread')} {a.runtimeUnread||0}</small>
  <div className="tabs runtimeTabs">{[['agents',Bot,t('子代理','Subagents')],['inbox',Inbox,t('收件箱','Inbox')],['permissions',ShieldCheck,t('权限','Permissions')],['goals',Target,'Goal']].map(([key,I,label])=><button key={key} className={tab===key?'on':''} onClick={()=>T(key)}><I/>{label}</button>)}</div>
  {!d&&<div className="empty">{t('正在读取运行记录…','Loading runtime records…')}</div>}
  {d&&tab==='agents'&&<div className="runtimeList">
   {!agents.length&&<div className="empty">{t('当前对话还没有持久子代理。','No durable subagents in this chat yet.')}</div>}
   {agents.map(agent=><article className={'runtimeItem '+(selected===agent.id?'selected':'')} key={agent.id}>
    <button className="runtimeItemHead" onClick={()=>selectAgent(agent.id)}><b className="grow">{agent.task}</b><span className={'runtimeStatus '+agent.status}>{status(agent.status)}</span></button>
    <small>{agent.id} · {t('尝试','Attempt')} {agent.attempt+1}</small>
    {agent.report&&<p>{agent.report}</p>}{agent.error&&<p className="runtimeError">{agent.error}</p>}
    <div className="flex"><button disabled={a.busy||['queued','running'].includes(agent.status)} onClick={()=>action({action:'resume_agent',id:agent.id})}><Play/>{t('恢复','Resume')}</button></div>
   </article>)}
   {selected&&<form className="runtimeMessage" onSubmit={e=>{e.preventDefault();if(!message.trim())return;action({action:'send',agent_id:selected,body:message.trim(),message_id:crypto.randomUUID()});M('');setTimeout(()=>refresh(selected),100)}}>
    <label>{t('向选中的子代理发送消息','Message the selected subagent')}</label><div className="flex"><input className="grow" value={message} maxLength={16000} onChange={e=>M(e.target.value)} placeholder={t('运行中会于下一次模型请求前读取','Running agents read this before their next model request')}/><button className="primary"><Send/>{t('发送','Send')}</button></div>
    {d.selected_agent===selected&&<div className="runtimeMessages">{(d.agent_inbox||[]).map(row=><div key={row.message_id}><small>{row.sender} · {row.read_ms?t('已读','Read'):t('未读','Unread')}</small><p>{row.body}</p></div>)}</div>}
   </form>}
  </div>}
  {d&&tab==='inbox'&&<div className="runtimeList">
   <div className="flex"><small className="grow">{t('子代理完成或失败时会写入此处；断线后按事件游标同步。','Reports and failures arrive here and synchronize by event cursor after reconnecting.')}</small><button disabled={!d.inbox?.some(x=>!x.read_ms)} onClick={()=>action({action:'ack'})}><Check/>{t('全部已读','Mark all read')}</button></div>
   {!d.inbox?.length&&<div className="empty">{t('收件箱为空。','Inbox is empty.')}</div>}
   {(d.inbox||[]).map(row=><article className="runtimeItem" key={row.message_id}><div className="flex"><b className="grow">{row.sender}</b><span className="runtimeStatus">{row.kind}</span></div><p>{row.body}</p><small>{row.read_ms?t('已读','Read'):t('未读','Unread')}</small>{!row.read_ms&&<button onClick={()=>action({action:'ack',ids:[row.message_id]})}><Check/>{t('标为已读','Mark read')}</button>}</article>)}
  </div>}
  {d&&tab==='permissions'&&<>
   <div className="card"><label className="row flex"><span className="grow">{t('权限模式','Permission mode')}<small className="block">{t('只读模式始终拒绝执行；严格模式要求外部检索和委派先获允许。','Read-only always denies execution; strict mode reviews external reads and delegation.')}</small></span><select value={permissions.mode} onChange={e=>action({action:'set_permission_mode',mode:e.target.value})}><option value="standard">{t('标准','Standard')}</option><option value="read_only">{t('只读','Read only')}</option><option value="strict">{t('严格','Strict')}</option></select></label></div>
   <form className="runtimeRule" onSubmit={e=>{e.preventDefault();action({action:'add_permission_rule',action_kind:kind,target,effect})}}><div className="flex wrap"><select value={kind} onChange={e=>K(e.target.value)}><option value="read">{t('本地读取','Local read')}</option><option value="external">{t('外部读取','External read')}</option><option value="delegate">{t('委派','Delegate')}</option><option value="execute">{t('执行','Execute')}</option></select><input className="grow" value={target} onChange={e=>X(e.target.value)} aria-label={t('匹配目标','Target pattern')} placeholder={t('工具或路径，支持 * 通配符','Tool or path, with * wildcards')}/><select value={ruleEffect} onChange={e=>E(e.target.value)}><option value="allow">{t('允许','Allow')}</option><option value="review">{t('需确认','Review')}</option><option value="deny">{t('拒绝','Deny')}</option></select><button className="primary" disabled={!target.trim()}><Plus/>{t('添加规则','Add rule')}</button></div></form>
   <div className="runtimeList">{permissions.rules.map(rule=><div className="runtimeItem flex" key={rule.id}><code>{rule.action}</code><span className="grow break">{rule.target}</span><b>{status(rule.effect)==rule.effect?({allow:t('允许','Allow'),review:t('需确认','Review'),deny:t('拒绝','Deny')}[rule.effect]):status(rule.effect)}</b><button aria-label={t('删除权限规则','Delete permission rule')} onClick={()=>action({action:'remove_permission_rule',id:rule.id})}><Trash2/></button></div>)}</div>
  </>}
  {d&&tab==='goals'&&<>
   <form className="goalForm" onSubmit={e=>{e.preventDefault();const n=limit.trim()?Number(limit):null;action({action:'create_goal',objective:objective.trim(),criterion:criterion.trim(),turn_limit:n});O('');C('');L('')}}><label>{t('目标','Objective')}<textarea rows={2} maxLength={8000} value={objective} onChange={e=>O(e.target.value)} placeholder={t('要完成的具体结果','Concrete outcome to achieve')}/></label><label>{t('完成判据','Completion criterion')}<textarea rows={3} maxLength={8000} value={criterion} onChange={e=>C(e.target.value)} placeholder={t('逐项写明可验证的完成条件和证据','List verifiable completion conditions and evidence')}/></label><label>{t('轮数上限，留空为不限','Turn limit, empty for unlimited')}<input type="number" min={1} max={100000} value={limit} onChange={e=>L(e.target.value)}/></label><button className="primary" disabled={!objective.trim()||!criterion.trim()}><Plus/>{t('创建 Goal','Create Goal')}</button></form>
   <div className="runtimeList">{goals.map(goal=><article className="runtimeItem" key={goal.id}><div className="flex"><b className="grow">{goal.objective}</b><span className={'runtimeStatus '+goal.status}>{status(goal.status)}</span></div><p>{goal.criterion}</p><small>{goal.turns} / {goal.turn_limit??'∞'} {t('轮','turns')}</small>{typeof goal.verdict==='string'&&goal.verdict&&<p className="runtimeError">{goal.verdict}</p>}{verdict(goal)&&<div className="goalVerdict"><p>{verdict(goal).evidence}</p>{(verdict(goal).checks||[]).map((check,i)=><small className="block" key={i}>{check.passed?t('通过','Pass'):t('未通过','Open')} · {check.criterion} · {check.evidence}</small>)}</div>}<div className="flex wrap"><button disabled={a.busy||goal.status==='complete'||goal.status==='reviewing'} onClick={()=>action({action:'verify_goal',id:goal.id})}><Check/>{t('独立验收','Verify')}</button>{goal.status==='paused'||goal.status==='blocked'?<button onClick={()=>action({action:'goal_status',id:goal.id,status:'active'})}><Play/>{t('继续','Resume')}</button>:<button disabled={goal.status==='complete'} onClick={()=>action({action:'goal_status',id:goal.id,status:'paused'})}><Pause/>{t('暂停','Pause')}</button>}</div></article>)}</div>
  </>}
 </section>
}
