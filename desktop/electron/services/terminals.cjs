// The PTY belongs to the application. Docking only changes the xterm host.
const {randomUUID}=require('node:crypto')

module.exports=function terminals({event,python,env}) {
  const sessions=new Map()
  let closing=null,finish=null
  function size(value) {
    if (!Number.isInteger(value) || value<1 || value>2000) throw Error('Invalid terminal size')
    return value
  }
  function request(action, data={}, cwd) {
    if(closing)return
    if (action==='create') {
      if (data.cwd!==cwd) throw Error('Workspace changed')
      const id=randomUUID()
      const tui=data.kind==='tui'
      const bin=tui?python:process.platform==='win32'?'powershell.exe':process.env.SHELL||'/bin/sh'
      const args=tui?['-B','-m','oggi','agents','--link','--workspace',cwd]:[]
      const pty=require('node-pty')
      const child=pty.spawn(bin,args,{cwd:tui?cwd:data.dir||cwd,env:{...env,TERM:'xterm-256color'},name:'xterm-256color',
        cols:size(data.cols),rows:size(data.rows)})
      sessions.set(id,child)
      child.onData(text=>event('terminal',{id,text}))
      child.onExit(({exitCode})=>{
        sessions.delete(id)
        if(!closing)event('terminal',{id,exitCode,exited:true})
        if(!sessions.size)finish?.()
      })
      return {id,pid:child.pid}
    }
    const child=sessions.get(data.id)
    if (!child) return
    if (action==='input' && typeof data.text==='string') child.write(data.text)
    if (action==='resize') child.resize(size(data.cols),size(data.rows))
    if (action==='kill') child.kill()
  }
  function close(){
    if(closing)return closing
    // node-pty schedules native exit callbacks on the JS thread. Keep that
    // thread alive until those callbacks finish, including for hidden tabs.
    closing=new Promise(resolve=>{
      if(!sessions.size){resolve();return}
      const timeout=setTimeout(resolve,2000)
      finish=()=>{clearTimeout(timeout);resolve()}
    })
    for(const child of sessions.values()){try{child.kill()}catch{}}
    return closing
  }
  return {request,close}
}
