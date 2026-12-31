import React from 'react'
import {Explorer} from '../components/FileTree'
import {Preview,GitView,RunView} from '../views/Project'
import {TerminalView} from '../views/Terminal'

export function registerViews({t,send,preview,menu,sessions,chat,catalog,trajectory,workflow,research,scheduled,plan,parameters}){
 const view=(zh,en,zone,scope,render,optional=false)=>({title:t(zh,en),zone,scope,render,optional})
 const run=kind=>a=><RunView {...{a,t,preview,kind,send}}/>
 return {
  sessions:view('会话','Sessions','left','global',sessions),
  files:view('文件','Files','left','project',a=><Explorer {...{a,t,preview,menu}}/>),
  git:view('版本控制','Git','left','project',a=><GitView {...{a,t,preview}}/>),
  chat:view('对话','Chat','center','session',chat),
  trajectory:view('轨迹','Trajectory','center','session',trajectory),
  workflow:view('工作流','Workflow','center','session',workflow),
  research:view('自主研究','Research','center','session',research),
  catalog:view('工具库','Tools','center','session',catalog,true),
  scheduled:view('定时任务','Scheduled tasks','center','project',scheduled,true),
  preview:view('预览','Preview','center','project',(a,node)=><Preview {...{a,t,node}}/>,true),
  plan:view('计划','Plan','right','session',plan),
  tasks:view('任务','Tasks','right','session',run('tasks')),
  results:view('结果','Results','right','session',run('results')),
  parameters:view('参数','Parameters','right','session',parameters,true),
  terminal:view('终端','Terminal','bottom','project',(a,node)=><TerminalView a={a} t={t} owner={node.getWindow()}/>),
  output:view('输出','Output','bottom','session',run('output')),
  logs:view('日志','Logs','bottom','session',run('logs'))
 }
}
