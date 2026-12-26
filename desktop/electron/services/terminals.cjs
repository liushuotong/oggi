// The PTY belongs to the application. Docking only changes the xterm host.
const {randomUUID}=require('node:crypto')

module.exports=function terminals({event,python,env}) {
  const sessions=new Map()
  function size(value) {
    if (!Number.isInteger(value) || value<1 || value>2000) throw Error('Invalid terminal size')
    return value
  }
  function request(action, data={}, cwd) {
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
        event('terminal',{id,exitCode,exited:true})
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
    for(const child of sessions.values()) {try{child.kill()}catch{}}
    sessions.clear()
  }
  return {request,close}
}
