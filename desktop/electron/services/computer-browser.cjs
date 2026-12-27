/*
 * Adapted from MoonshotAI/kimi-code @ 52368f0, apps/desktop/src/main/browser/
 * browser-input.ts, browser-page.ts, browser-control.ts and downloads.ts
 * MIT License
 *
 * Copyright (c) 2026 Moonshot AI
 *
 * Permission is hereby granted, free of charge, to any person obtaining a copy
 * of this software and associated documentation files (the "Software"), to deal
 * in the Software without restriction, including without limitation the rights
 * to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
 * copies of the Software, and to permit persons to whom the Software is
 * furnished to do so, subject to the following conditions:
 *
 * The above copyright notice and this permission notice shall be included in all
 * copies or substantial portions of the Software.
 *
 * THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
 * IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
 * FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
 * AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
 * LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
 * OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
 * SOFTWARE.
 */
'use strict'
const { BrowserWindow, nativeImage } = require('electron')
const { randomUUID } = require('node:crypto')
const { extname, join, resolve, relative, isAbsolute, sep, basename } = require('node:path')
const { pathToFileURL, fileURLToPath } = require('node:url')
const { closeSync, fstatSync, lstatSync, mkdirSync, openSync, unlinkSync, realpathSync, statSync } = require('node:fs')
const { setTimeout: delay } = require('node:timers/promises')
const browserDOM = require('./computer-dom.cjs')

const namedKeys = {
  Enter: ['Enter', 13, '\r'], Tab: ['Tab', 9], Backspace: ['Backspace', 8],
  Escape: ['Escape', 27], Delete: ['Delete', 46], Insert: ['Insert', 45],
  Home: ['Home', 36], End: ['End', 35], PageUp: ['PageUp', 33], PageDown: ['PageDown', 34],
  ArrowLeft: ['ArrowLeft', 37], ArrowUp: ['ArrowUp', 38],
  ArrowRight: ['ArrowRight', 39], ArrowDown: ['ArrowDown', 40],
  ' ': ['Space', 32, ' '],
};
const aliases = {
  Esc: 'Escape', Space: ' ', Spacebar: ' ', Return: 'Enter',
  Left: 'ArrowLeft', Up: 'ArrowUp', Right: 'ArrowRight', Down: 'ArrowDown',
};
async function sendClick(send, point, button, clickCount) {
    for(let count = 1; count <= clickCount; count += 1){
        try {
            await send('Input.dispatchMouseEvent', {
                type: 'mousePressed',
                ...point,
                button,
                clickCount: count
            });
        } finally{
            await send('Input.dispatchMouseEvent', {
                type: 'mouseReleased',
                ...point,
                button,
                clickCount: count
            });
        }
    }
}
function setAutomaticDownloadPath(item, directory, safeName) {
    const filename = safeName;
    const extension = extname(filename);
    const stem = filename.slice(0, filename.length - extension.length);
    mkdirSync(directory, {
        recursive: true
    });
    let destination = join(directory, filename);
    let descriptor;
    for(let index = 1;; index += 1){
        try {
            descriptor = openSync(destination, 'wx', 0o600);
            break;
        } catch (error) {
            if (error.code !== 'EEXIST') throw error;
            destination = join(directory, `${stem} (${index})${extension}`);
        }
    }
    const reservation = fstatSync(descriptor);
    closeSync(descriptor);
    const release = ()=>{
        try {
            const current = lstatSync(destination);
            if (current.ino === reservation.ino && current.dev === reservation.dev && current.size === 0) unlinkSync(destination);
        } catch (error) {
            if (error.code !== 'ENOENT') throw error;
        }
    };
    try {
        item.setSavePath(destination);
        item.once('done', (_event, state)=>{
            if (state !== 'completed') release();
        });
        return destination;
    } catch (error) {
        release();
        throw error;
    }
}

// Session isolation and an error-resilient serial operation queue follow the
// DeepSeek Harness browser-use runtime. Only this predeclared command set can
// reach Chromium. There is no listening port, preload, page IPC or caller JS.
const operations=new Set('open observe click type key scroll drag select upload wait back forward screenshot close'.split(' '))
const inputs=new Set('click type key scroll drag select upload'.split(' '))
const maxDownload=64*1024*1024
const secretPattern=/\b(?:sk[-_][\w-]{12,}|gh[pousr]_[\w-]{12,}|github_pat_[\w-]{12,}|Bearer\s+[\w.+/=-]{6,})|(?:password|passwd|api[ _-]?key|private[ _-]?key|access[ _-]?token|refresh[ _-]?token|secret|密码|密钥|验证码)\s*["']?\s*[:=：]\s*["']?[^\s"',;<]+|-----BEGIN [^-]*PRIVATE KEY-----/i
const stale='Browser snapshot is stale. Observe the page again before acting.'
const takeoverError='BROWSER_USER_TAKEOVER: user control is active. Stop until the next user turn.'

function requireValid(test,message){
  if(!test)throw Error(message)
}
function safeURL(url){
  const parsed=new URL(url)
  parsed.hash=''
  for(const k of [...parsed.searchParams.keys()]){
    if(/pass|key|sig|secret|token|auth|code|credential|session/i.test(k))parsed.searchParams.delete(k)
  }
  return secretPattern.test(parsed.href)?parsed.origin:parsed.href.slice(0,1500)
}
function publicPage(value){
  if(typeof value==='string')return secretPattern.test(value)?'[redacted]':value
  if(Array.isArray(value))return value.map(publicPage)
  if(value&&typeof value==='object')return Object.fromEntries(Object.entries(value).map(([key,v])=>[key,publicPage(v)]))
  return value
}
function localURL(raw,root){
  const url=new URL(raw)
  if(url.protocol==='https:'||url.protocol==='http:'){
    requireValid(!url.username&&!url.password,'Credentials in browser addresses are not allowed.')
    return url.href
  }
  requireValid(url.protocol==='file:'&&!url.hostname,'Only HTTP(S) pages and local workspace files are supported.')
  const path=realpathSync(fileURLToPath(url))
  const rel=relative(root,path)
  requireValid(rel&&!isAbsolute(rel)&&!rel.split(sep).some(part=>part.startsWith('.'))&&statSync(path).isFile(),
    'Choose a regular, non-hidden file inside this workspace.')
  requireValid(!/(?:^|[._-])(credentials?|passwd|password|secret|api[_-]?key|private[_-]?key)(?:[._-]|$)|\.(?:pem|key|p12|pfx|keystore)$/i.test(basename(path)),
    'This local file is protected.')
  const target=pathToFileURL(path)
  target.search=url.search
  target.hash=url.hash
  return target.href
}
function deadline(work,ms,reason){
  let timer
  const timeout=new Promise((_,reject)=>{timer=setTimeout(()=>reject(Error(reason)),ms)})
  return Promise.race([work,timeout]).finally(()=>clearTimeout(timer))
}
function point(x,y,snapshot){
  requireValid(Number.isFinite(x)&&Number.isFinite(y)&&x>=0&&y>=0&&x<snapshot.width&&y<snapshot.height,'Coordinates are outside the viewport.')
  return {x,y}
}
function filePath(file){
  requireValid(typeof file==='string'&&isAbsolute(file)&&!file.includes('\0'),'A user-selected absolute file path is required.')
  const info=lstatSync(file)
  requireValid(info.isFile()&&realpathSync(file)===file&&!info.isSymbolicLink(),'File upload requires a regular file without links.')
  return file
}
function maskedPNG(data,view,masks){
  const bitmap=nativeImage.createFromBuffer(Buffer.from(data,'base64'))
  requireValid(!bitmap.isEmpty(),'Could not capture the browser window.')
  // Input coordinates and the PNG always use the same CSS viewport, even on Retina.
  const {width,height}=view
  const bytes=bitmap.resize({width,height}).toBitmap()
  requireValid(bytes.length===width*height*4,'Inconsistent browser image size.')
  for(const box of masks){
    const left=Math.max(0,Math.floor(box.x)-4),right=Math.min(width,Math.ceil(box.x+box.width)+4)
    const bottom=Math.min(height,Math.ceil(box.y+box.height)+4)
    for(let y=Math.max(0,Math.floor(box.y)-4);y<bottom;y++)
      bytes.fill(Buffer.from([38,38,38,255]),4*(y*width+left),4*(y*width+right))
  }
  return nativeImage.createFromBitmap(bytes,{width,height}).toPNG().toString('base64')
}

module.exports=function createBrowser({workspace,show=true,onTakeover}){
  const root=realpathSync(workspace)
  let win=null,paused=false,last=null,serial=Promise.resolve(),generation=0
  const worlds=new WeakMap()
  const textViews=new Map()
  let injecting=null,allowDownload=false,downloadResult=[],notice=''
  const pending=new Set()
  const isOpen=()=>!!win&&!win.isDestroyed()
  const target=()=>isOpen()?win:null
  function takeover(){
    if(paused)return
    paused=true
    last=null
    generation++
    onTakeover?.()
  }
  function close(){
    const old=target()
    generation++
    win=null
    paused=false
    last=null
    allowDownload=false
    for(const item of pending)item.cancel()
    pending.clear()
    downloadResult=[]
    textViews.clear()
    notice=''
    if(old)old.destroy()
  }
  function guard(w,version){
    requireValid(!paused,takeoverError)
    requireValid(w===target()&&generation===version,'Browser window was closed or the request was cancelled.')
  }
  function start(){
    const w=new BrowserWindow({title:'oggi · Browser',show:false,useContentSize:true,width:1120,height:760,
      autoHideMenuBar:true,acceptFirstMouse:true,backgroundColor:'#ffffff',
      webPreferences:{partition:'oggi-browser-'+randomUUID(),sandbox:true,contextIsolation:true,
        nodeIntegration:false,nodeIntegrationInSubFrames:false,webviewTag:false,webSecurity:true,
        allowRunningInsecureContent:false,disableDialogs:true,navigateOnDragDrop:false,
        backgroundThrottling:false,spellcheck:false,disableHtmlFullscreenWindowResize:true}})
    win=w
    const wc=w.webContents,ses=wc.session
    wc.setAudioMuted(true)
    wc.setWindowOpenHandler(()=>{notice='A popup was blocked. Navigate to the web address in this window.';return {action:'deny'}})
    ses.setPermissionCheckHandler(()=>false)
    ses.setPermissionRequestHandler((_wc,_permission,callback)=>callback(false))
    ses.setDevicePermissionHandler(()=>false)
    wc.on('will-attach-webview',e=>e.preventDefault())
    wc.on('login',(e,_details,_auth,callback)=>{e.preventDefault();callback()})
    wc.on('select-client-certificate',(e,_url,_list,callback)=>{e.preventDefault();callback()})
    const allow=(url,document=false)=>{
      if(!url)return false
      if(textViews.has(url))return true
      if(!document&&/^(?:data:|blob:|about:blank$)/i.test(url))return true
      try{
        const href=localURL(url,root)
        if(href.startsWith('file:')&&wc.getURL().startsWith('http')&&!document)return false
        return true
      }catch{return false}
    }
    for(const event of ['will-frame-navigate','will-redirect'])wc.on(event,e=>{
      if(!allow(e.url,true)||(e.url.startsWith('file:')&&!wc.getURL().startsWith('file:'))){
        e.preventDefault()
        notice='Blocked a navigation outside the allowed browser scope.'
      }
    })
    ses.webRequest.onBeforeRequest((details,callback)=>{
      const document=['mainFrame','subFrame'].includes(details.resourceType)
      callback({cancel:!allow(details.url,document)})
    })
    const download=(e,item)=>{
      if(!allowDownload||paused||target()!==w){e.preventDefault();return}
      allowDownload=false
      try{
        const folder=join(root,'Downloads')
        mkdirSync(folder,{recursive:true,mode:0o700})
        requireValid(realpathSync(folder)===folder&&!lstatSync(folder).isSymbolicLink(),'Unsafe download directory.')
        const name=basename(item.getFilename()).replace(/[\\/:*?"<>|\x00-\x1f]/g,'_').replace(/^\.+/,'')
        requireValid(name.length<=170&&/\.(csv|tsv|txt|json|pdf|png|jpe?g|xlsx|zip|gz)$/i.test(name)&&!secretPattern.test(name),'Unsupported download name.')
        requireValid(item.getTotalBytes()<=maxDownload,'Download exceeds 64 MiB.')
        const destination=setAutomaticDownloadPath(item,folder,name)
        pending.add(item)
        item.on('updated',()=>{if(item.getReceivedBytes()>maxDownload)item.cancel()})
        item.once('done',(_,state)=>{
          pending.delete(item)
          if(w!==target())return
          if(state==='completed')downloadResult.push({path:destination,bytes:item.getReceivedBytes()})
          else notice='Download failed or was cancelled.'
        })
      }catch(error){e.preventDefault();notice='Download blocked. Check the file type, size and workspace folder.'}
    }
    ses.on('will-download',download)
    wc.on('before-input-event',(_e,input)=>{
      if(input.type==='keyDown'&&!(injecting?.type?.toLowerCase().endsWith('keydown')&&input.key===injecting.key))takeover()
    })
    wc.on('before-mouse-event',(_e,mouse)=>{
      if(!['mouseDown','mouseWheel'].includes(mouse.type))return
      const expected=mouse.type==='mouseDown'?'mousePressed':'mouseWheel'
      if(injecting?.type!==expected||Math.abs(injecting.x-mouse.x)>1||Math.abs(injecting.y-mouse.y)>1)takeover()
    })
    wc.on('did-start-navigation',e=>{if(e.isMainFrame)last=null})
    wc.on('did-navigate',()=>worlds.delete(wc))
    wc.on('render-process-gone',()=>worlds.delete(wc))
    w.on('closed',()=>{
      ses.removeListener('will-download',download)
      ses.webRequest.onBeforeRequest(null)
      if(win===w){win=null;takeover()}
    })
    if(show)w.showInactive()
    return w
  }

  async function execute(request,version){
    const {op,ref}=request
    requireValid(operations.has(op),'Unsupported browser operation.')
    requireValid(version===generation,'Browser request expired.')
    if(op==='close'){close();return {closed:true}}
    if(op==='observe'&&request.resume===true)paused=false
    requireValid(!paused,takeoverError)
    let address
    if(op==='open'){
      const raw=request.url
      requireValid(typeof raw==='string'&&raw.length<=8192&&raw.length>0,'A bounded browser URL is required.')
      try{address=localURL(/^[a-z]+:/i.test(raw)&&!isAbsolute(raw)?raw:pathToFileURL(resolve(root,raw)).href,root)}
      catch{throw Error('Only HTTP(S) addresses or regular files under this workspace are available.')}
    }
    const w=target()||(op==='open'?start():null)
    requireValid(w,'Open a browser page first.')
    const wc=w.webContents
    const check=()=>guard(w,version)
    const send=async(method,params={})=>{
      const release=['mouseReleased','keyUp','dragCancel'].includes(params.type)||
        (method==='Input.setInterceptDrags'&&!params.enabled)
      if(!release)check()
      if(method.startsWith('Input.'))injecting=params
      try{
        const result=await deadline(wc.debugger.sendCommand(method,params),10000,method+' did not respond. Observe before retrying.')
        check()
        return result
      }finally{if(injecting===params)injecting=null}
    }
    async function dom(command,handle=false){
      if(!worlds.has(wc)){
        const {frameTree}=await send('Page.getFrameTree')
        const context=await send('Page.createIsolatedWorld',{frameId:frameTree.frame.id,worldName:'oggi-browser'})
        worlds.set(wc,context.executionContextId)
      }
      const executionContextId=worlds.get(wc)
      const {result,exceptionDetails}=await send('Runtime.callFunctionOn',{executionContextId,
        functionDeclaration:browserDOM.toString(),arguments:[{value:command}],returnByValue:!handle})
      requireValid(!exceptionDetails,'Page state unavailable. Observe again.')
      if(handle){
        requireValid(result?.subtype==='node'&&result.objectId,'A current file input ref is required.')
        return result.objectId
      }
      requireValid(result?.value&&!result.value.error,result?.value?.error||'Cannot inspect this page.')
      return result.value
    }
    async function settle(){
      await delay(90)
      for(let i=0;wc.isLoadingMainFrame()&&i<160;i++){check();await delay(50)}
      check()
      requireValid(!wc.isLoadingMainFrame(),'The page is still loading. Observe again.')
    }
    async function observe(){
      const snapshot=randomUUID()
      const {masks,exhausted,...raw}=await dom({op:'observe',snapshot})
      const result=publicPage(raw)
      const preview=textViews.get(wc.getURL())
      result.url=safeURL(preview?.source||wc.getURL())
      if(preview){
        result.title=preview.title
        result.truncated=!!(result.truncated||preview.truncated)
      }
      if(request.screenshot===true||op==='screenshot'){
        if(exhausted||secretPattern.test(JSON.stringify(raw))){
          result.screenshotUnavailable='Sensitive content or incomplete privacy scan.'
        }else{
          const {data}=await send('Page.captureScreenshot',{format:'png',fromSurface:true,captureBeyondViewport:false})
          await dom({op:'capture',snapshot})
          result.png=maskedPNG(data,raw,masks)
        }
      }
      result.downloads=downloadResult.splice(0)
      if(pending.size)result.downloading=true
      if(notice){result.notice=notice;notice=''}
      last={snapshot,width:raw.width,height:raw.height}
      return result
    }
    if(op==='open'){
      last=null
      if(!wc.debugger.isAttached()){
        // On macOS an initially hidden window has no live renderer until first navigation.
        await deadline(wc.loadURL('about:blank'),5000,'Could not initialize browser renderer.')
        check()
        wc.debugger.attach('1.3')
      }
      await send('Page.setInterceptFileChooserDialog',{enabled:true})
      await send('Emulation.setFocusEmulationEnabled',{enabled:true})
      if(address.startsWith('file:')&&request.local_text){
        const {content,truncated}=request.local_text
        requireValid(typeof content==='string'&&content.length<=24000,'Invalid project text preview.')
        const data='data:text/plain;charset=utf-8;base64,'+Buffer.from(content).toString('base64')
        textViews.set(data,{source:address,title:basename(fileURLToPath(address)),truncated})
        if(textViews.size>12)textViews.delete(textViews.keys().next().value)
        address=data
        allowDownload=false
      }
      try{await deadline(wc.loadURL(address),20000,'Navigation timed out.')}
      catch(error){
        check()
        // An HTTP attachment aborts navigation before the Chromium download
        // event is delivered. Report its actual path without submitting twice.
        if(['ERR_ABORTED','ERR_FAILED'].includes(error.code)&&allowDownload)await delay(250)
        check()
        requireValid(!allowDownload&&(pending.size||downloadResult.length||notice),'Could not open this page. Check the address and connection.')
      }
    }else if(op==='wait'){
      const seconds=request.seconds??(request.text?10:1)
      requireValid(Number.isFinite(seconds)&&seconds>=0&&seconds<=30,'Wait duration must be between 0 and 30 seconds.')
      const end=Date.now()+seconds*1000
      while(true){
        check()
        if(request.text&&!wc.isLoadingMainFrame()){
          const data=await dom({op:'observe',snapshot:randomUUID()})
          if(data.text.includes(request.text)||data.elements.some(el=>el.name.includes(request.text)))break
        }
        if(Date.now()>=end){
          requireValid(!request.text,'Timed out waiting for the requested text. Observe again.')
          break
        }
        await delay(Math.min(100,end-Date.now()))
      }
    }else if(op==='back'||op==='forward'){
      requireValid(last&&request.snapshot===last.snapshot,stale)
      await dom({op:'capture',snapshot:last.snapshot})
      const history=wc.navigationHistory
      requireValid(op==='back'?history.canGoBack():history.canGoForward(),'No matching history entry.')
      if(op==='back')history.goBack()
      else history.goForward()
    }else if(inputs.has(op)){
      const view=last
      requireValid(view&&request.snapshot===view.snapshot,stale)
      requireValid(!ref||typeof ref==='string'&&/^e[1-9]\d{0,2}$/.test(ref),'Invalid browser element ref.')
      const cmd={op,ref,snapshot:view.snapshot,replace:request.replace!==false}
      if(['type','select'].includes(op)){
        requireValid(typeof request.text==='string'&&request.text.length<=16000&&!secretPattern.test(request.text),'Invalid or protected browser text.')
        if(op==='select')cmd.text=request.text
      }
      if(!ref&&['click','drag','scroll'].includes(op)){
        const defaults=op==='scroll'
        Object.assign(cmd,point(request.x??(defaults?view.width/2:null),request.y??(defaults?view.height/2:null),view))
      }
      if(op==='drag')cmd.end=point(request.to_x,request.to_y,view)
      if(op==='upload'){
        requireValid(ref,'Choose a file input by ref.')
        const file=filePath(request.file)
        const objectId=await dom(cmd,true)
        try{await send('DOM.setFileInputFiles',{objectId,files:[file]})}
        finally{await send('Runtime.releaseObject',{objectId}).catch(()=>{})}
      }else{
        const result=await dom(cmd)
        if(op==='type'||op==='key'){
          await dom({...cmd,guard:true})
          if(op==='type'&&request.text.length)await send('Input.insertText',{text:request.text})
          else if(op==='key'||cmd.replace){
            const raw=op==='key'?request.key:'Backspace'
            const key=Object.hasOwn(aliases,raw)?aliases[raw]:raw
            requireValid(typeof key==='string'&&Object.hasOwn(namedKeys,key),'Unsupported browser key.')
            const [code,windowsVirtualKeyCode,text]=namedKeys[key]
            const parts={key,code,windowsVirtualKeyCode}
            try{await send('Input.dispatchKeyEvent',{...parts,type:text?'keyDown':'rawKeyDown',text:text||''})}
            finally{await send('Input.dispatchKeyEvent',{...parts,type:'keyUp'})}
          }
        }else if(op==='click')await sendClick(send,result.point,'left',request.double?2:1)
        else if(op==='drag')await drag(wc.debugger,send,result.point,cmd.end)
        else if(op==='scroll'){
          const {direction='down',amount=450}=request
          requireValid(Number.isFinite(amount)&&amount>0&&amount<=10000&&['up','down','left','right'].includes(direction),'Invalid scroll direction or amount.')
          const deltaX=direction==='left'?-amount:direction==='right'?amount:0
          const deltaY=direction==='up'?-amount:direction==='down'?amount:0
          await send('Input.dispatchMouseEvent',{type:'mouseWheel',...result.point,deltaX,deltaY})
        }
      }
    }
    if(!['observe','screenshot','wait'].includes(op)||wc.isLoadingMainFrame())await settle()
    for(let i=0;i<100&&pending.size;i++){check();await delay(50)}
    return observe()
  }
  function perform(request){
    const version=generation
    const task=serial.then(async()=>{
      allowDownload=['click','key','open'].includes(request.op)
      try{return await execute(request,version)}
      finally{allowDownload=false}
    })
    serial=task.catch(()=>{})
    return task
  }
  return {perform,close,isOpen,target}
}

// Kimi's eased mouse path covers pointer gestures. For an HTML5 draggable,
// follow Playwright's crDragDrop lifecycle using the intercepted Chromium data.
// Keep the drag inside this page, without allowing synthetic file drops.
async function drag(connection,send,from,to){
  let lastPoint=from,data=null,entered=false,dropped=false
  const intercept=(_event,method,params)=>{
    if(method==='Input.dragIntercepted'){
      const items=params.data.items.filter(item=>/^text\//.test(item.mimeType))
      data={items,dragOperationsMask:params.data.dragOperationsMask}
    }
  }
  const event=async(type,point)=>send('Input.dispatchDragEvent',{type,...point,data})
  connection.on('message',intercept)
  try{
    await send('Input.setInterceptDrags',{enabled:true})
    await send('Input.dispatchMouseEvent',{type:'mouseMoved',...from})
    await send('Input.dispatchMouseEvent',{type:'mousePressed',...from,button:'left',buttons:1,clickCount:1})
    for(let step=1;step<=16;step++){
      const ratio=1-Math.pow(1-step/16,3)
      const point={x:from.x+(to.x-from.x)*ratio,y:from.y+(to.y-from.y)*ratio}
      if(data){
        if(!entered){await event('dragEnter',point);entered=true}
        await event('dragOver',point)
      }else{
        await send('Input.dispatchMouseEvent',{type:'mouseMoved',...point,button:'left',buttons:1})
      }
      lastPoint=point
      await delay(16)
    }
    await delay(100)
    if(data&&entered){await event('drop',lastPoint);dropped=true}
  }finally{
    connection.removeListener('message',intercept)
    if(data&&!dropped)await event('dragCancel',lastPoint).catch(()=>{})
    try{
      if(!data)await send('Input.dispatchMouseEvent',{type:'mouseReleased',...lastPoint,button:'left',buttons:0,clickCount:1})
    }finally{await send('Input.setInterceptDrags',{enabled:false}).catch(()=>{})}
  }
}
