const {app,BrowserWindow}=require('electron')
const path=require('node:path'),fs=require('node:fs'),assert=require('node:assert/strict')
const {tmp,cleanup}=require('./smoke-profile.cjs')('workbench')
const cfg=path.join(tmp,'config/oggi')
Object.assign(process.env,{HOME:tmp,USERPROFILE:tmp,XDG_CONFIG_HOME:path.join(tmp,'config'),XDG_STATE_HOME:path.join(tmp,'state'),OGGI_AGENT_PROVIDER:'api'})
delete process.env.CODEX_HOME
app.setPath('userData',tmp)
app.dock?.hide()
const cwd=path.join(tmp,'demo')
fs.mkdirSync(cfg,{recursive:true})
fs.mkdirSync(path.join(cwd,'data/reads'),{recursive:true})
fs.writeFileSync(path.join(cwd,'data/reads/sample.txt'),'example preview')
const second=path.join(tmp,'second-project')
fs.mkdirSync(second)
const git=(...args)=>require('node:child_process').execFileSync('git',args,{cwd,encoding:'utf8'})
git('init','-q')
git('add','data/reads/sample.txt')
git('-c','user.name=Preview','-c','user.email=preview@example.invalid','-c','commit.gpgSign=false','commit','-qm','Initial sample')
fs.writeFileSync(path.join(cwd,'data/reads/sample.txt'),'example preview modified')
fs.writeFileSync(path.join(cfg,'desktop.json'),JSON.stringify({folder:cwd,projects:[second],language:'zh',dark:!process.env.OGGI_LIGHT}))
const delay=ms=>new Promise(r=>setTimeout(r,ms))
const failures=[]
app.on('browser-window-created',(_,w)=>{
 w.webContents.setBackgroundThrottling(false)
 w.webContents.on('console-message',e=>{if(e.level==='error'){failures.push(e.message);console.log('error',e.message)}})
})
app.once('browser-window-created',(_,win)=>{
 win.hide()
 const js=code=>win.webContents.executeJavaScript(code)
 const wait=async code=>{
  for(let i=0;i<60;i++){if(await js(code))return;await delay(100)}
  throw Error('Timed out: '+code)
 }
 const click=async selector=>{
  await wait('!!document.querySelector('+JSON.stringify(selector)+')')
  await js('document.querySelector('+JSON.stringify(selector)+').click()');await delay(200)
 }
 const text=async label=>{
  const exp='Array.from(document.querySelectorAll("button")).find(b=>b.innerText.trim()==='+JSON.stringify(label)+'&&b.getClientRects().length)'
  await wait('!!'+exp)
  await js(exp+'.click()');await delay(200)
 }
 const tab=id=>click('[data-view="'+id+'"]')
 // Git and Files can contain identically named rows while a dock is switching.
 // A hidden or stale row must never satisfy navigation or expansion assertions.
 const treeRow=async (panel,name,expanded)=>{
  const find=`Array.from(document.querySelectorAll('[data-panel="${panel}"] [role=treeitem]')).find(el=>
    el.getClientRects().length&&getComputedStyle(el).visibility==='visible'&&el.innerText.trim()===${JSON.stringify(name)})`
  await wait('!!'+find)
  if(expanded!==undefined)assert.equal(await js(find+'.getAttribute("aria-expanded")'),String(expanded),panel+' / '+name)
  else await js(find+'.click()')
 }
 const menu=async(id,action)=>{
  await js('document.querySelector(\'[data-view="'+id+'"]\').dispatchEvent(new MouseEvent("contextmenu",{bubbles:true,clientX:120,clientY:60}))')
  await text(action)
 }
 const checkEdge=async(w,name)=>{
  const rect=await w.webContents.executeJavaScript(`(()=>{
   const el=document.querySelector('.xterm-viewport')
   if(!el||!el.clientWidth||!el.clientHeight)throw Error('Missing terminal viewport')
   const r=el.getBoundingClientRect()
   return {x:Math.ceil(r.x)+2,y:Math.floor(r.bottom)-18,width:Math.floor(r.width)-6,height:18,
    viewport:getComputedStyle(el).backgroundColor,host:getComputedStyle(el.closest('.wbTerminal')).backgroundColor}
  })()`)
  assert.equal(rect.viewport,rect.host)
  const {x,y,width,height}=rect
  const shot=await w.webContents.capturePage({x,y,width,height})
  const pixels=shot.toBitmap(),wpx=shot.getSize().width
  let maxBlack=0,streak=0
  for(let i=0;i<pixels.length;i+=4){
   if(pixels[i]<5&&pixels[i+1]<5&&pixels[i+2]<5)streak++;else streak=0
   maxBlack=Math.max(maxBlack,streak)
  }
  assert(maxBlack<wpx/2,'Black bar at '+name)
  console.log(name,width,height,rect.viewport,'longest near-black run:',maxBlack)
  if(process.env.OGGI_SCREENSHOTS)fs.writeFileSync(path.join(process.env.OGGI_SCREENSHOTS,name+'.png'),shot.toPNG())
 }
 const capture=async name=>{
  if(process.env.OGGI_SCREENSHOTS)fs.writeFileSync(path.join(process.env.OGGI_SCREENSHOTS,name+'.png'),(await win.webContents.capturePage()).resize({width:1100}).toPNG())
 }
 win.webContents.once('did-finish-load',async()=>{
  try{
   await wait('!!document.querySelector("aside")')
   await delay(400)
   await capture('default')
   assert(await js(`(()=>{
    const input=document.querySelector('.chat>.composer')
    const height=input.getBoundingClientRect().height
    return height>=93&&height<=100&&getComputedStyle(input).borderRadius==='18px'
      &&!document.querySelector('.startActions,.contextAlert')
   })()`),'Unexpected empty composer layout')
   assert(await js(`(()=>{
    const r=document.querySelector('aside').getBoundingClientRect()
    const panes=document.querySelectorAll('.wbLayout .flexlayout__tabset_container,.wbLayout .flexlayout__tab')
    return r.left===0&&Math.abs(innerHeight-r.bottom)<1&&panes.length>0&&Array.from(panes).every(el=>{
     const style=getComputedStyle(el)
     return style.borderBottomLeftRadius==='0px'&&style.borderLeftWidth==='0px'
    })
   })()`),'Nested frame at the native window corner')
   await click('.goalToggle')
   await wait('!!document.querySelector(".goalModal .goalIcon")')
   await capture('goals')
   await click('.goalModal [aria-label=关闭]')
   const originalSize=win.getSize(),minimum=win.getMinimumSize()
   // Exercise a small Windows work area in logical pixels on all test hosts.
   try{
    win.setMinimumSize(760,480)
    win.setSize(760,480)
    await delay(300)
    await capture('compact')
    assert(await js(`(()=>{
     const top=document.querySelector('.top'),buttons=[...top.querySelectorAll('button')]
     const r=buttons.map(b=>b.getBoundingClientRect())
     const input=document.querySelector('.chat .composer').getBoundingClientRect()
     const greeting=document.querySelector('.welcome').getBoundingClientRect()
     return r.every((b,i)=>b.width>=20&&b.right<=innerWidth&&(!i||b.left>=r[i-1].right-1))
       &&input.top>=greeting.bottom&&innerHeight-input.bottom>=0&&innerHeight-input.bottom<=30
    })()`),'Overlapping title bar or misplaced chat composer')
   }finally{win.setMinimumSize(...minimum);win.setSize(...originalSize);await delay(250)}
   const verifyComposer=()=>js(`(()=>{
    const panel=document.querySelector('[data-panel=chat]'),bar=panel.querySelector('.toolbar')
    const styles=panel.style.width
    try{
     return [180,240,280,320,360,414,520,640,800].filter(width=>{
      panel.style.width=width+'px'
      const controls=Array.from(bar.querySelectorAll('button'),e=>e.getBoundingClientRect())
      const send=bar.querySelector('.send').getBoundingClientRect(),box=bar.getBoundingClientRect()
      const collides=controls.some((r,i)=>controls.slice(i+1).some(b=>Math.min(r.right,b.right)-Math.max(r.left,b.left)>1&&Math.min(r.bottom,b.bottom)-Math.max(r.top,b.top)>1))
      return collides || bar.scrollWidth>bar.clientWidth+1 || Math.abs(send.right-box.right)>1 ||
       controls.some(r=>r.width<20||r.left<box.left-1||r.right>box.right+1||
         (width>=320&&Math.abs(r.top+r.height/2-send.top-send.height/2)>1))
     })
    }finally{panel.style.width=styles}
   })()`)
   assert.deepEqual(await verifyComposer(),[])
   const emit=(event_type,payload={})=>win.webContents.send('event',{event_type,payload})
   const changeActivity=async mode=>{
    await text('设置')
    await js(`(()=>{const el=document.querySelector('.activityMode');el.value='${mode}';el.dispatchEvent(new Event('change',{bubbles:true}))})()`)
    await click('.settings [aria-label=关闭]')
    assert.equal(JSON.parse(fs.readFileSync(path.join(cfg,'desktop.json'))).activityMode,mode)
   }
   emit('transcript_reset')
   emit('desktop_history',{items:[{id:'a'.repeat(32),area:'active',path:fs.realpathSync(cwd),title:'跨项目多组学数据核对与注释版本比较'.repeat(8)}]})
   await wait('!!document.querySelector(".chatIntro .resumeChat")')
   await delay(200)
   await capture('resume')
   assert(await js('document.querySelector(".resumeChat").title.length>80'))
   await js('document.querySelector(".resumeChat").focus()')
   await delay(180)
   assert.equal(await js('getComputedStyle(document.querySelector(".dismissResume")).opacity'),'1')
   assert(await js(`(()=>{
    const intro=document.querySelector('.chatIntro'),link=intro.querySelector('.resumeChat'),label=link.querySelector('.clip')
    return intro.scrollWidth<=intro.clientWidth&&link.clientWidth<=30*parseFloat(getComputedStyle(link).fontSize)+1&&link.getBoundingClientRect().top>intro.querySelector('.welcome').getBoundingClientRect().bottom
     &&label.scrollWidth>label.clientWidth&&getComputedStyle(link).borderTopWidth==='0px'
   })()`),'Resume link must truncate below the greeting')
   const composerPosition=()=>js('(()=>{const r=document.querySelector(".chat>.composer").getBoundingClientRect();return [r.x,r.bottom,r.width]})()')
   const emptyPosition=await composerPosition()
   assert(await js('innerHeight-document.querySelector(".chat>.composer").getBoundingClientRect().bottom<=30'))
   emit('transcript_delta',{item:{role:'user',text:'检查两个样本表的分组是否一致。'}})
   const read={id:'file-a',title:'read_text C:\\项目\\counts.tsv'}
   emit('execution_detail',{...read,status:'running'})
   emit('execution_detail',{...read,status:'completed',output:'sample\tgroup\nA\t1',elapsed_ms:300})
   emit('execution_detail',{...read,id:'file-b',title:'read_text metadata.tsv',status:'completed',output:'A\t1',elapsed_ms:200})
   const note={id:'summary',summary:true,model:'demo',text:'**样本分组**\n\n比较 $n=2$ 个样本的分组标签。'}
   emit('thinking_delta',note)
   await wait('!!document.querySelector(".activityPreview")')
   assert.equal(await js('document.querySelectorAll(".activity").length'),1)
   assert(await js('document.querySelector(".groupHead").textContent.includes("已读取 2 个文件")'))
   assert.deepEqual(await composerPosition(),emptyPosition)
   await wait('getComputedStyle(document.querySelector(".chatIntro")).display==="none"')
   await capture('activity-standard')
   await changeActivity('compact')
   assert(!await js('!!document.querySelector(".activityPreview,.stepBody,.activityCount")'))
   await changeActivity('detailed')
   await wait('!!document.querySelector(".thought .katex")')
   assert.equal(await js('document.querySelectorAll(".toolStep pre").length'),2)
   assert.equal(await js('document.querySelector(".thought strong").textContent'),'样本分组')
   await capture('activity-detailed')
   emit('thinking_end',{...note,status:'completed',elapsed_ms:700})
   await changeActivity('standard')
   assert(!await js('!!document.querySelector(".activityPreview,.stepBody")'))
   await capture('activity-finished')
   emit('execution_detail',{id:'bad',title:'read_text missing.tsv',status:'failed',error:'找不到文件'})
   emit('execution_detail',{id:'approval',title:'write_file report.tsv',status:'permission'})
   await wait('document.querySelectorAll(".activity [data-attention]").length===2')
   assert(await js('document.querySelector(".activity").innerText.includes("找不到文件")'))
   await capture('activity-attention')
   emit('transcript_reset')
   await wait('!!document.querySelector(".welcome")')
   await click('.dismissResume')
   await wait('!document.querySelector(".resumeChat")')
   assert.deepEqual(await composerPosition(),emptyPosition)
   emit('desktop_history',{items:[]})
   await click('.toolLibrary')
   await wait('!!document.querySelector(".catalogPane .toolRows [data-command]")')
   await capture('catalog')
   await tab('chat')
   await text('设置')
   await capture('settings')
   assert(await js('Array.from(document.querySelectorAll(".settings input.switch")).every(x=>x.getAttribute("aria-label"))'))
   const delivery=()=>js('Array.from(document.querySelectorAll(".deliverySettings select"),el=>el.value)')
   assert.deepEqual(await delivery(),['default','default'])
   await js(`document.querySelectorAll('.deliverySettings select').forEach((el,i)=>{
    el.value=i?'queue':'next';el.dispatchEvent(new Event('change',{bubbles:true}))
   })`)
   await delay(150)
   const saved=JSON.parse(fs.readFileSync(path.join(cfg,'desktop.json')))
   assert.deepEqual([saved.chatDelivery,saved.researchDelivery],['next','queue'])
   await text('英文')
   assert.deepEqual(await delivery(),['next','queue'])
   await click('.settings [aria-label=Close]')
   await wait('document.documentElement.lang==="en"')
   const audit=async id=>{
    const unexpected=await js(`[...document.querySelectorAll('button,[role=tab],[aria-label],[placeholder],h2,h3,small,label,[title]')].filter(x=>x.getBoundingClientRect().width&&x.getBoundingClientRect().height).flatMap(e=>[e.innerText,e.title,e.placeholder,e.getAttribute('aria-label')]).filter(x=>typeof x==='string'&&(/[\u4e00-\u9fff]|oggi\\.view\\.|flexlayout\\.ui\\./.test(x))).map(x=>x.slice(0,80))`)
    assert.deepEqual(unexpected,[],id+' untranslated labels: '+unexpected.slice(0,6))
   }
   assert.deepEqual(await verifyComposer(),[])
   await capture('english')
   await audit('default')
   for(const id of ['trajectory','workflow','research','catalog','chat']){await tab(id);await audit(id);await capture(id+'-english')}
   await click('[aria-label="Views and layout"]');await text('Show right sidebar')
   await click('[aria-label="Views and layout"]');await text('Show bottom panel')
   // Toolbar panels must escape the narrow dock without crossing window edges.
   for(const selector of ['.modelButton','.composerTools>button:first-child','.contextEntry']){
    if(selector==='.contextEntry')await click('.modelButton')
    await click(selector)
    await wait('!!document.querySelector(".toolbarPopup")')
    assert(await js(`(()=>{
     const el=document.querySelector('.toolbarPopup'),r=el.getBoundingClientRect()
     return r.width>0 && r.height>0 && r.left>=0 && r.top>=0 && r.right<=innerWidth && r.bottom<=innerHeight &&
       getComputedStyle(el).animationName==='none' && document.elementFromPoint(r.left+12,r.top+12)?.closest('.toolbarPopup')===el
    })()`),selector+' popup clipped or animated')
    await click(selector==='.contextEntry'?'.modelButton':selector)
   }
   for(const id of ['plan','tasks','results','files','git','sessions']){await tab(id);await audit(id)}
   await tab('git')
   await treeRow('git','data');await treeRow('git','reads');await click('[data-panel=git] [role=treeitem][title$="sample.txt"]')
   await text('Stage')
   assert(git('diff','--cached','--name-only').includes('sample.txt'))
   await click('[data-panel=git] [role=treeitem][title$="sample.txt"]');await text('Unstage')
   assert.equal(git('diff','--cached','--name-only'),'')
   await tab('plan')
   await click('[aria-label="Views and layout"]')
   await audit('menu')
   await text('Reset layout')
   await text('Settings');await text('Simplified Chinese')
   await click('.settings [aria-label=关闭]')
   await tab('files')
   for(const folder of ['data','reads']){
    await treeRow('files',folder)
    await treeRow('files',folder,true)
   }
   await treeRow('files','sample.txt')
   await wait('document.body.innerText.includes("example preview")')
   await click('[aria-label="视图和布局"]');await text('显示右侧栏')
   await click('[aria-label="视图和布局"]');await text('显示底栏')
   await wait('!!document.querySelector(".xterm")')
   await delay(400)
   await capture('panels');await checkEdge(win,'bottom-edge')
   const pid=await js('document.querySelector(".wbTerminal button").dataset.terminal')
   assert(pid)
   assert.equal(await js('document.querySelector(".wbTerminal button").textContent'),'命令行')
   assert(!await js('document.querySelector(".wbTerminal").innerText.includes("TUI")'))
   assert.equal(await js('getComputedStyle(document.querySelector(".xterm-viewport")).backgroundColor'),process.env.OGGI_LIGHT?'rgb(255, 255, 255)':'rgb(24, 24, 24)')
   await click('[aria-label="新建终端"]')
   await wait('document.querySelectorAll(".wbTerminal [aria-label=终止终端]").length===2')
   await js("document.querySelector('.wbTerminal button.active').nextElementSibling.click()")
   await wait('document.querySelectorAll(".wbTerminal [aria-label=终止终端]").length===1')
   await click('[aria-label="视图和布局"]');await text('隐藏底栏')
   await click('[aria-label="视图和布局"]');await text('显示底栏')
   assert.equal(await js('document.querySelector(".wbTerminal button").dataset.terminal'),pid)
   await click('[aria-label="视图和布局"]');await text('交换左右栏')
   assert(await js('document.querySelector("[data-view=files]").getBoundingClientRect().x>innerWidth/2'))
   await menu('terminal','移到左侧栏')
   win.setSize(1080,700);await delay(420)
   await checkEdge(win,'narrow-edge');await capture('narrow')
   win.setSize(1190,802);await delay(240)
   await menu('terminal','移到独立窗口')
   await delay(700)
   const other=BrowserWindow.getAllWindows().find(w=>w!==win)
   assert(other,'Missing popout')
   assert(other.isResizable())
   await checkEdge(other,'child-edge')
   assert.deepEqual(other.getSize(),[860,520])
   const firstRows=await other.webContents.executeJavaScript('document.querySelector(".xterm-rows").children.length')

   if(process.env.OGGI_SCREENSHOTS)fs.writeFileSync(path.join(process.env.OGGI_SCREENSHOTS,'child.png'),(await other.webContents.capturePage()).toPNG())
   for(const [width,height] of [[510,340],[940,570],[590,404]]){
    other.setSize(width,height);await delay(180)
    assert.deepEqual(other.getSize(),[width,height])
    const rowCount=()=>other.webContents.executeJavaScript('document.querySelector(".xterm-rows").children.length')
    for(let attempt=0;attempt<15&&height===340&&await rowCount()>=firstRows;attempt++)await delay(50)
    console.log('terminal resize',height,'rows',await rowCount(),'initial rows',firstRows)
    if(height===340)assert(await rowCount()<firstRows)
    await checkEdge(other,'edge-'+width)
   }
   other.close();await delay(600);assert(other.isDestroyed())
   assert.equal(await js('document.querySelector(".wbTerminal button")?.dataset.terminal'),pid)
   await menu('terminal','移到独立窗口');await delay(600)
   const again=BrowserWindow.getAllWindows().find(w=>w!==win)
   assert.deepEqual(again.getSize(),[590,404])
   await checkEdge(again,'restored-edge')
   again.close();await delay(400)
   await tab('workflow');await click('[aria-label="添加步骤"]')
   await wait('!!document.querySelector(".parameterHost .editor")')
   await capture('workflow')
   await js(`(()=>{const e=document.querySelector('.editor input[placeholder=名称]');e.focus();document.execCommand('insertText',false,'retain-me')})()`)
   await menu('parameters','关闭标签')
   await text('编辑参数')
   assert.equal(await js('document.querySelector(".editor input[placeholder=名称]").value'),'retain-me')

   assert(await js('document.querySelector(".graph").clientHeight>document.querySelector(".designer").clientHeight*0.5'))
   await click('.discussOpen')
   await capture('discussion')
   assert(await js('document.querySelector(".discuss").getBoundingClientRect().bottom<=document.querySelector(".preview").getBoundingClientRect().top||document.querySelector(".discuss").getBoundingClientRect().right<=document.querySelector(".preview").getBoundingClientRect().left'))
   await click('[aria-label="收起讨论"]')
   await wait('!document.querySelector(".discuss")')
   for(const id of ['sessions','files','git','chat','trajectory','workflow','research','tasks','results','plan','logs','output']){
    await tab(id)
    const black=await js(`[...document.querySelectorAll('.wbView *')].filter(e=>e.getBoundingClientRect().width>80 && e.clientHeight>3&&getComputedStyle(e).backgroundColor==='rgb(0, 0, 0)').map(e=>e.className)`)
    assert.deepEqual(black,[],id+' black background: '+black)
   }
   await click('[aria-label="视图和布局"]');await text('恢复默认布局')
   await wait('!!document.querySelector("aside")')
   await delay(400)
   assert.equal(JSON.parse(fs.readFileSync(path.join(cfg,'desktop.json'))).layout.version,1)
   await tab('files')
   await treeRow('files','data',true)
   await treeRow('files','reads',true)
   await treeRow('files','sample.txt')
   await wait('document.body.innerText.includes("example preview")')
   await click('.wbSearch')
   await wait('!!document.querySelector(".finder .result")')
   await js(`Array.from(document.querySelectorAll('.finder .result')).find(x=>x.innerText.includes('second-project')).click()`)
   await wait('document.querySelector(".projectButton").innerText.includes("second-project")')
   // Use a nested workspace with a staged file outside the displayed folder.
   const outside=path.join(tmp,'outside.txt')
   fs.writeFileSync(outside,'unrelated')
   const gitRoot=(...args)=>require('node:child_process').execFileSync('git',args,{cwd:tmp,encoding:'utf8'})
   gitRoot('init','-q')
   fs.writeFileSync(path.join(second,'inside.txt'),'shown')
   gitRoot('add','outside.txt','second-project/inside.txt')
   const location=fs.realpathSync(second)
   const message=await js(`window.oggi.call('git','commit',{cwd:${JSON.stringify(location)},value:'must not commit'}).then(()=>'unexpected',e=>e.message)`)
   assert.match(message,/项目外|outside this project/)
   assert.equal(gitRoot('diff','--cached','--name-only').trim(),'outside.txt\nsecond-project/inside.txt')
   assert(!await js('!!document.querySelector("[data-view=preview]")'))
   await click('[aria-label="视图和布局"]');await text('显示底栏')
   await wait('!!document.querySelector(".wbTerminal [data-terminal]")')
   assert.notEqual(await js('document.querySelector(".wbTerminal [data-terminal]").dataset.terminal'),pid)
   await click('.wbSearch')
   await js(`Array.from(document.querySelectorAll('.finder .result')).find(x=>x.innerText.includes('demo')).click()`)
   await wait('document.querySelector(".projectButton").innerText.includes("demo")')
   await wait('document.querySelector(".wbTerminal [data-terminal]")?.dataset.terminal==='+JSON.stringify(pid))
   assert.deepEqual(failures,[])
   console.log('Workbench passed')
   app.once('quit',cleanup)
   app.quit()
  }catch(e){
   console.error(e)
   console.log(await js('document.body.innerText.slice(0,500)'))
   await capture('failure')
   app.once('quit',()=>process.exit(1))
   app.quit()
  }
 })
})
if(process.env.OGGI_UI_BUNDLE)app.setAppPath(process.env.OGGI_UI_BUNDLE)
require(process.env.OGGI_UI_BUNDLE?path.resolve(process.env.OGGI_UI_BUNDLE,'main.cjs'):'./main.cjs')
