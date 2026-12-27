const {contextBridge,ipcRenderer,webUtils}=require('electron')
contextBridge.exposeInMainWorld('oggi',{
 filePath:file=>webUtils.getPathForFile(file),
 call:(name,...args)=>ipcRenderer.invoke('request',name,...args),
 send:(command_type,payload={})=>ipcRenderer.send('chat',{command_type,payload}),
 on:fn=>{const handler=(_,data)=>fn(data);ipcRenderer.on('event',handler);return ()=>ipcRenderer.removeListener('event',handler)},
 platform:process.platform
})
