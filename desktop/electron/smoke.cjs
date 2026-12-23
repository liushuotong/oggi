// Run against a built dev desktop with Electron and an isolated HOME.
const { app, BrowserWindow, clipboard, ClipboardItem } = require('electron')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const assert = require('node:assert/strict')
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'oggi-render-'))
const pause = ms => new Promise(resolve=>setTimeout(resolve,ms))
if(process.env.OGGI_TEST_TEX_CACHE){
    fs.cpSync(process.env.OGGI_TEST_TEX_CACHE,path.join(tmp,'Library','Caches','TectonicProject.Tectonic'),{recursive:true})
}
process.env.HOME = tmp
process.env.USERPROFILE = tmp
process.env.XDG_CONFIG_HOME = path.join(tmp,'config')
process.env.XDG_STATE_HOME = path.join(tmp,'state')
delete process.env.CODEX_HOME
process.env.OGGI_AGENT_PROVIDER = 'api'
app.setPath('userData',tmp)
if(process.platform==='darwin')app.dock.hide()
const config=path.join(tmp,'config','oggi')
fs.mkdirSync(config,{recursive:true})
fs.mkdirSync(path.join(config,'skill-actions'),{recursive:true})
fs.writeFileSync(path.join(config,'skill-actions','demo-notes.json'),JSON.stringify({targets:{demo:{type:'ssh',host:'unreachable.invalid',actions:['状态','负载']}}}))
const sampleSkill=path.join(tmp,'.codex','skills','demo-notes')
fs.mkdirSync(sampleSkill,{recursive:true})
fs.writeFileSync(path.join(sampleSkill,'SKILL.md'),'---\nname: demo-notes\ndescription: 根据项目材料整理研究记录。\n---\nFollow the supplied outline.')
fs.writeFileSync(path.join(tmp,'SKILL.md'),'---\nname: local-example\ndescription: 用于准备本地项目摘要。\n---\nUse project sources only.')
fs.writeFileSync(path.join(tmp,'example-mcp.json'),JSON.stringify({mcpServers:{sample:{command:'example-not-executed'}}}))
fs.writeFileSync(path.join(config,'desktop.json'), JSON.stringify({language:'zh',dark:true,folder:tmp}))
let summaryCount=0,retained=false
const server=require('node:http').createServer((req,res)=>{
    let data=''
    req.on('data',chunk=>data+=chunk)
    req.on('end',()=>{
        if(req.method==='GET'&&req.url==='/v1/models'){
            res.writeHead(403,{'Content-Type':'application/json'})
            res.end(JSON.stringify({error:'private-detail'}))
            return
        }
        const packet=JSON.parse(data)
        const text=packet.messages.at(-1).content.includes('Research UI example')?'# Test manuscript [S1]':'wrong request'
        const system=packet.messages[0].content
        let body=text
        if(packet.messages.at(-1).content.includes('stream-demo')){
            assert(packet.stream)
            res.writeHead(200,{'Content-Type':'text/event-stream'})
            const part=(delta,finish_reason=null)=>res.write('data: '+JSON.stringify({choices:[{delta,finish_reason}]})+'\n\n')
            setTimeout(()=>part({reasoning_content:'正在核对两组数据的样本数量。'}),650)
            setTimeout(()=>part({reasoning_content:'\n第一组和第二组各有两条记录。'}),1700)
            setTimeout(()=>{part({content:JSON.stringify({action:'reply',text:'两组各有两条记录。'})},'stop');res.end('data: [DONE]\n\n')},2800)
            return
        }
        if(!system.startsWith('Summarize this conversation')&&packet.messages.at(-1).content.includes('compact-example')){
            res.writeHead(200,{'Content-Type':'application/json'})
            const call={id:'synthetic',type:'function',function:{name:'next_action',
              arguments:JSON.stringify({action:'reply',text:'示例结果：保留分组信息。'.repeat(40)})}}
            res.end(JSON.stringify({choices:[{message:{content:null,tool_calls:[call],reasoning_details:['test'.repeat(25000)]}}]}))
            return
        }
        if(system.startsWith('Summarize this conversation')){
            summaryCount++
            assert(!data.includes('reasoning_details'))
            body='保留分组信息，下一步检查样本数量。'
        }
        if(packet.messages.at(-1).content.includes('compact-followup')){
            retained=data.includes('historical_summary')&&data.includes('检查样本数量')&&!data.includes('reasoning_details')
            body='上下文验证完毕。'
        }
        if(system.includes('Propose exactly three'))body=JSON.stringify({ideas:['Q1','Q2','Q3'].map(id=>({id,question:id+' group variation',gap:'unknown',prior:'S1',alternative:'composition',prediction:'difference',falsifier:'equal',unit:'observation',test:'compare groups',requires:'S1'}))})
        if(system.includes('skeptical scientific editor'))body=JSON.stringify({selected:'Q1',reason:'descriptive comparison',reviews:['Q1','Q2','Q3'].map(id=>({id,decision:id==='Q1'?'pass':'reject',significance:'contrast',prior_art:'S1',discriminator:'group means',feasibility:'available',fatal_flaw:'',next_test:'group'}))})
        if(system.includes('Design an original scientific figure'))body=JSON.stringify({blocked:'No additional data'})
        if(system.includes('falsifiable hypothesis'))body=JSON.stringify({hypothesis:'不同分组的观测值是否存在差异？',falsifier:'控制混杂因素后差异消失',analysis:{source:'S1',kind:'group',x:'value',y:'group'}})
        if(system.includes('full working manuscript'))body='# 分组描述统计 [E1]'
        if(system.includes('Review independently')){
            const review=JSON.parse(packet.messages.at(-1).content)
            body=JSON.stringify({decision:review.round===1?'revise':'accept',issues:'补充样本量及研究局限',next:'核查分组'})
        }
        res.writeHead(200,{'Content-Type':'application/json'})
        setTimeout(()=>res.end(JSON.stringify({choices:[{message:{content:body}}],usage:{prompt_tokens:135,completion_tokens:42}})),500)
    })
})
server.listen(0,'127.0.0.1',()=>{
    fs.writeFileSync(path.join(config,'api.json'),JSON.stringify({provider:'openai',api_key:'',
        base_url:'http://127.0.0.1:'+server.address().port+'/v1',model:'offline'}))
    fs.writeFileSync(path.join(config,'api-active.json'),JSON.stringify('openai'))
    fs.writeFileSync(path.join(tmp,'sample.csv'),'group,value\nA,1\nA,3\nB,5\nB,7\n')
    fs.writeFileSync(path.join(tmp,'sample.txt'),'Research UI example')
})
app.on('browser-window-created',async (_,win)=>{
    win.hide()
    const js = code=>win.webContents.executeJavaScript(code)
    const failures=[]
    win.webContents.on('console-message',event=>{if(event.level==='error')failures.push(event.message)})
    win.webContents.once('did-finish-load',async ()=>{
        try{
            for(let i=0;i<100&&!await js("!!document.querySelector('.modelButton')&&!document.querySelector('.top button:not(.icon)')");i++)await pause(100)
            for(const label of ['自动化','准备工作流','返回编辑','自主研究','插件调用','定时任务','流程设计','准备工作流','新建对话','设置','用量统计','分析工具','多智能体','关闭','搜索','关闭']){
                const click = 'Array.from(document.querySelectorAll("button")).find(b=>b.innerText.trim()==='+JSON.stringify(label)+'||b.getAttribute("aria-label")==='+JSON.stringify(label)+')'
                for(let i=0;i<50&&!await js('Boolean('+click+')');i++)await pause(100)
                await js(click+'.click()')
                await pause(400)
                const content=await js('document.body.innerText')
                assert(content && !content.includes('页面未能显示'),label)
                if(label==='用量统计'){
                    assert.equal(await js('document.querySelectorAll(".heatLegend i").length'),5)
                    if(process.env.OGGI_QA_SHOT)fs.writeFileSync(process.env.OGGI_QA_SHOT+'.heat.png',(await win.webContents.capturePage()).resize({width:1050}).toPNG())
                }
                if(label==='自主研究')assert(await js("!!document.querySelector('.monitor')&&!document.querySelector('.monitor textarea')"))
                if(label==='准备工作流')assert(content.includes('工作流草案'))
            }
            const waitFor=async selector=>{
              for(let i=0;i<100;i++){
                if(await js('!!document.querySelector('+JSON.stringify(selector)+')'))return
                await pause(50)
              }
              throw Error('Not found: '+selector)
            }
            const click=async label=>{
                const button='Array.from(document.querySelectorAll("button")).find(b=>!b.disabled&&(b.innerText.trim()==='+JSON.stringify(label)+'||b.getAttribute("aria-label")==='+JSON.stringify(label)+'))'
                for(let i=0;i<70;i++){
                    if(await js('Boolean('+button+')'))return js(button+'.click()')
                    await pause(75)
                }
                throw Error('Control not ready: '+label)
            }
            await js("document.querySelector('.composer textarea').focus();document.execCommand('insertText',false,'Test question')")
            await click('添加')
            await pause(100)
            await click('自主研究')
            await pause(150)
            await click('材料与模型')
            await pause(400)
            assert.equal(await js("document.querySelector('.research textarea').value"),'Test question')
            await click('论文草稿')
            await click('English')
            await click('添加文件')
            await pause(400)
            await click('sample.txt')
            await pause(200)
            assert.equal(await js("document.querySelector('.researchPick select').value"),'legacy:openai')
            await js("document.querySelector('.research .primary').click()")
            for(let i=0;i<75&&!await js('document.querySelector(".msg h1")?.innerText==="Test manuscript [S1]"');i++)await pause(100)
            assert.equal(await js('document.querySelector(".msg h1")?.innerText'),'Test manuscript [S1]')
            assert.equal(fs.readdirSync(path.join(tmp,'manuscripts')).length,1)
            await js("document.querySelector('.composer textarea').focus();document.execCommand('insertText',false,'开始自主研究，比较 sample.csv 中两组的观测值，最多 2 轮。')")
            await click('发送')
            for(let i=0;i<40&&!await js("!!document.querySelector('.researchLink')");i++)await pause(100)
            await js("document.querySelector('.researchLink').click()")
            await pause(400)
            assert(await js("!!document.querySelector('.monitor .running')"))
            assert(!await js("!!document.querySelector('.monitor input,.monitor textarea')"))
            for(let i=0;i<250&&!await js("!!document.querySelector('.monitor .completed')");i++)await pause(100)
            assert(await js("document.querySelector('.monitor .jobStats')?.innerText.includes('2 / 2')"))
            assert(await js("!!document.querySelector('.monitor .completed')"))
            assert.equal(fs.readdirSync(path.join(tmp,'manuscripts')).filter(n=>n.endsWith('.svg')).length,3)
            await waitFor('.researchCharts img')
            if(process.env.OGGI_TEST_TEX_CACHE)assert.equal(fs.readdirSync(path.join(tmp,'manuscripts')).filter(n=>n.endsWith('-draft.pdf')).length,2)
            assert.equal(fs.readdirSync(path.join(tmp,'manuscripts')).filter(n=>n.endsWith('.tex')).length,2)
            if(process.env.OGGI_QA_SHOT)fs.writeFileSync(process.env.OGGI_QA_SHOT,(await win.webContents.capturePage()).resize({width:1060}).toPNG())
            await click('回到对话')
            await pause(350)
            assert(await js("document.querySelector('.transcript').innerText.includes('分组描述统计')"))
            await click('新建对话')
            await pause(350)
            const sendText=async text=>{
                await js("document.querySelector('.composer textarea').focus();document.execCommand('insertText',false,"+JSON.stringify(text)+")")
                await click('发送')
                await pause(350)
                for(let i=0;i<60&&await js("!!document.querySelector('.toolbar [aria-label=停止]')");i++)await pause(100)
            }
            await js("document.querySelector('.composer textarea').focus();document.execCommand('insertText',false,'stream-demo')")
            await click('发送')
            await waitFor('.pendingLine')
            assert(!await js('!!document.querySelector(".activity pre,.pendingLine pre,.pendingLine summary")'))
            await waitFor('.thought pre')
            assert(!await js('!!document.querySelector(".pendingLine")'))
            assert(await js('document.querySelector(".thought pre").textContent.includes("正在核对")'))
            const toggle=()=>js("document.querySelector('.thought button').click()")
            await toggle()
            await pause(1300)
            assert(!await js('!!document.querySelector(".thought pre")'))
            await toggle()
            await pause(120)
            assert(await js('document.querySelector(".thought pre").textContent.includes("第二组")'))
            if(process.env.OGGI_QA_SHOT){
                const rect=JSON.parse(await js("JSON.stringify(document.querySelector('.transcript').getBoundingClientRect().toJSON())"))
                const snap=await win.webContents.capturePage({x:Math.floor(rect.x),y:Math.floor(rect.y),width:Math.ceil(rect.width),height:Math.ceil(rect.height)})
                fs.writeFileSync(process.env.OGGI_QA_SHOT+'.activity.png',snap.toPNG())
            }
            await toggle()
            await waitFor('.msg.agent')
            await pause(500)
            assert.equal(await js('document.querySelectorAll(".thought").length'),1)
            await toggle()
            await pause(120)
            assert.equal(await js('document.querySelector(".thought pre").textContent'),'正在核对两组数据的样本数量。\n第一组和第二组各有两条记录。')
            await click('新建对话')
            await pause(450)
            assert(!await js("!!document.querySelector('.thought')"))
            await js("document.querySelector('.modelButton').click()")
            await waitFor('.effortCard .center button')
            await js("document.querySelector('.effortCard .center button').click()")
            await waitFor('.modelPicker .modelRow')
            assert(!await js("!!document.querySelector('.effortCard .track')"))
            await js("document.querySelector('.modelPicker [aria-label=返回]').click()")
            await waitFor('.effortCard .track')
            assert(!await js("!!document.querySelector('.modelPicker')"))
            const adjust=key=>js('document.querySelector(".effortCard .track").dispatchEvent(new KeyboardEvent("keydown",{key:'+JSON.stringify(key)+',bubbles:true}))')
            await adjust('End')
            await pause(600)
            assert(await js("document.querySelector('.modelButton small').innerText==='高'"))
            await js("document.querySelector('.effortCard .center button').click()")
            await waitFor('.modelPicker .modelRow[aria-pressed=true]')
            assert(!await js("!!document.querySelector('.modelPicker .track')"))
            await js("document.querySelector('.modelPicker .modelRow[aria-pressed=true]').click()")
            await waitFor('.effortCard .track')
            await adjust('ArrowLeft')
            await pause(550)
            assert(await js("document.querySelector('.modelButton small').innerText==='中'"))
            await adjust('Home')
            await pause(550)
            assert(await js("document.querySelector('.modelButton small').innerText==='默认'"))
            await js("document.querySelector('.modelButton').click()")
            await sendText('compact-example')
            await click('上下文')
            await pause(450)
            assert(await js("!!document.querySelector('.compactNow:not(:disabled)')"))
            assert(!await js("document.querySelector('.windowBar')!==null"))
            assert(!await js("document.querySelector('.meter').innerText.includes('100.0%')"))
            assert(!await js("!!document.querySelector('.toolbar [stroke-dasharray]')"))
            await click('设置上限')
            await pause(100)
            await js("document.querySelector('.limitEdit input').focus();document.execCommand('insertText',false,'128000')")
            await pause(100)
            await click('保存')
            await pause(150)
            assert(await js("!!document.querySelector('.windowBar')"))
            assert(await js("document.querySelector('.tokenTotal').innerText.includes('128,000')"))
            await click('立即压缩')
            for(let i=0;i<50&&!await js("!!document.querySelector('.compactStats button')");i++)await pause(100)
            assert.equal(summaryCount,1)
            assert(await js("!!document.querySelector('.compactStats button')"))
            assert(await js("document.querySelector('.transcript').innerText.includes('保留分组信息')"))
            assert(await js("document.querySelector('.metrics').innerText.includes('上下文摘要')"))
            assert(await js("document.querySelector('.metrics').innerText.includes('系统提示')"))
            assert(await js("document.querySelector('.compactNow').disabled"))
            await js("(()=>{const s=document.querySelector('.compactPanel select');s.value='local';s.dispatchEvent(new Event('change',{bubbles:true}))})()")
            await pause(250)
            assert(await js("document.querySelector('.compactStats').innerText.includes('模型摘要')"))
            assert.equal(summaryCount,1)
            if(process.env.OGGI_QA_SHOT){
                const rect=await js("JSON.stringify(document.querySelector('.meter').getBoundingClientRect().toJSON())")
                const {x,y,width,height}=JSON.parse(rect)
                const snap=await win.webContents.capturePage({x:Math.floor(x-8),y:Math.floor(y-8),width:Math.ceil(width+16),height:Math.ceil(height+16)})
                fs.writeFileSync(process.env.OGGI_QA_SHOT+'.context.png',snap.toPNG())
            }
            await click('手动上限')
            await pause(120)
            await click('清除')
            await pause(120)
            assert(!await js("!!document.querySelector('.windowBar')"))
            assert(!await js("!!document.querySelector('.toolbar [stroke-dasharray]')"))
            await click('查看摘要')
            await pause(300)
            assert(await js("document.querySelector('.modal').innerText.includes('检查样本数量')"))
            await click('关闭')
            await pause(250)
            await sendText('compact-followup')
            assert(retained)
            await click('设置')
            await pause(200)
            await click('插件与技能')
            await pause(250)
            await click('技能')
            await pause(250)
            await click('从 Codex 导入')
            await pause(200)
            await click('导入')
            await pause(200)
            assert(fs.existsSync(path.join(config,'skills','demo-notes','SKILL.md')))
            await click('安装本地技能')
            await pause(300)
            await click('SKILL.md')
            await pause(300)
            assert(fs.existsSync(path.join(config,'skills','local-example','SKILL.md')))
            if(process.env.OGGI_QA_SHOT)fs.writeFileSync(process.env.OGGI_QA_SHOT+'.skills.png',(await win.webContents.capturePage()).resize({width:1100}).toPNG())
            await click('MCP')
            await pause(180)
            await click('添加 MCP 服务')
            await pause(250)
            await click('example-mcp.json')
            await pause(220)
            await click('确认导入')
            await pause(220)
            assert(fs.existsSync(path.join(config,'mcp.json')))
            await click('模型与账户')
            await pause(300)
            assert(!await js("document.body.innerText.includes('Codex CLI')"))
            assert(!await js("!!document.querySelector('.conns [role=slider]')"))
            await js("document.querySelector('.pInfo').click()")
            await pause(120)
            win.webContents.send('event',{event_type:'model_choices',payload:{profile_id:'legacy:openai',models:['offline','secondary']}})
            await pause(150)
            await js("document.querySelector('.modelManage summary').click()")
            await click('删除模型 secondary')
            await pause(250)
            assert(!await js("document.querySelector('.modelManage').innerText.includes('secondary')"))
            await click('恢复模型列表')
            await pause(250)
            assert(await js("document.querySelector('.modelManage').innerText.includes('secondary')"))
            await click('删除供应商')
            await pause(150)
            await click('确认删除')
            await pause(300)
            assert.equal(await js("document.querySelectorAll('.providerCard').length"),0)
            await click('恢复内置连接')
            await pause(200)
            assert.equal(await js("document.querySelectorAll('.providerCard').length"),1)
            await click('添加供应商')
            await waitFor('.presetCustom')
            await js("document.querySelector('.presetCustom').click()")
            await waitFor('.pEditor .pSecret input')
            const fillField=async (selector,value)=>js('(()=>{const el=document.querySelector('+JSON.stringify(selector)+');el.focus();el.select();document.execCommand("insertText",false,'+JSON.stringify(value)+')})()')
            const baseField='.pEditor input[placeholder="https://example.com/v1"]'
            await fillField(baseField,'http://127.0.0.1:'+server.address().port)
            await fillField('.pSecret input','sample-key')
            await click('补上 /v1')
            assert(await js("document.querySelector('.pSecret input').value==='sample-key'"))
            await click('获取模型')
            await waitFor('.pEditor [role=status]')
            assert(await js("document.querySelector('.pEditor [role=status]').innerText.includes('HTTP 403')"))
            assert(!await js("document.body.innerText.includes('private-detail')"))
            await fillField(baseField,'http://localhost:1234/v1')
            assert(await js("document.querySelector('.pSecret input').value===''"))
            await click('取消')
            await pause(150)
            await click('关闭')
            await pause(150)
            await click('添加')
            await pause(120)
            await click('使用技能')
            await pause(230)
            await click('demo-notes')
            await pause(200)
            assert.equal(await js("document.querySelector('.composer textarea').value"),'@demo-notes ')
            await click('demo 负载')
            await pause(100)
            assert.equal(await js("document.querySelector('.composer textarea').value"),'@demo-notes demo 负载')
            await js("document.querySelector('.composer textarea').focus();document.execCommand('selectAll');document.execCommand('delete');true")
            const selectPlanCommand=async command=>{
                assert(!await js('document.querySelector(".toolbar").innerText.includes("规划")'))
                await js("document.querySelector('.composer textarea').focus();document.execCommand('insertText',false,'/')")
                await waitFor('.suggestions code')
                const options=await js("Array.from(document.querySelectorAll('.suggestions code'),c=>c.innerText).filter(x=>x.startsWith('/plan'))")
                assert.deepEqual(options,[command])
                await js("document.querySelector('.suggestions code').closest('button').click()")
                assert.equal(await js("document.querySelector('.composer textarea').value"),command)
                await click('发送')
                await waitFor(command==='/plan'?'.composer textarea[placeholder*="/plan off"]':'.composer textarea[placeholder*="描述任务"]')
            }
            await selectPlanCommand('/plan')
            await selectPlanCommand('/plan off')
            await selectPlanCommand('/plan')
            await sendText('@demo-notes demo 你可以连接一下尝试')
            await waitFor('.serverChecks')
            assert(await js('document.querySelector(".transcript").innerText.includes("尚未连接")'))
            await js('document.querySelector(".serverChecks .outline").click()')
            await pause(250)
            assert(await js('document.querySelector(".serverChecks").innerText.includes("demo · 状态")'))
            assert(!await js('document.querySelector(".transcript").innerText.includes("/plan off")'))
            await js('document.querySelector(".serverChecks button.icon").click()')
            await pause(100)
            const sample=[
                '[示例文献](https://example.org/paper?id=42)','', '**Table**','',
                '| # | Name | ID | Size |','|---:|---|---|---:|',
                ...Array.from({length:10},(_,i)=>'| '+(i+1)+' | Item | ID_'+i+' | 5 Mb |'),
                '', 'Inline $x^2$ and `code` or ``code with ` tick``.',
                '', '$$','\\frac{1}{2}','$$','','~~~python','print("$x$")','~~~'
            ].join('\n')
            const emit=(event_type,payload={})=>win.webContents.send('event',{event_type,payload})
            emit('transcript_reset')
            const summary={id:'public-summary',summary:true,model:'example',elapsed_ms:840}
            emit('thinking_delta',{...summary,text:'正在核对示例材料。'})
            await waitFor('.thought pre')
            assert.equal(await js("document.querySelector('.thought pre').textContent"),'正在核对示例材料。')
            emit('thinking_end',{...summary,status:'completed',text:'正在核对示例材料。'})
            await pause(180)
            assert(await js("document.querySelector('.thought button').innerText.includes('思考摘要')"))
            assert(!await js("!!document.querySelector('.thought pre')"))
            await js("document.querySelector('.thought button').click()")
            await waitFor('.thought pre')
            emit('transcript_reset')
            emit('transcript_delta',{restored:true,item:{role:'agent',text:sample}})
            await pause(450)
            for(const [selector,count] of [['thead th',4],['tbody tr',10],['strong',1],['p code',2],
                                          ['.katex',2],['.katex-display',1],['pre code',1],['pre .katex',0]]){
                assert.equal(await js('document.querySelectorAll(".msg '+selector+'").length'),count,selector)
            }
            assert(await js('!!document.querySelector(".nextChips button")'))
            await js('document.querySelector(".nextChips button").click()')
            await pause(150)
            assert(await js('document.querySelector(".composer textarea").value.includes("TSV")'))
            // Exercise the real renderer -> IPC -> system clipboard path.
            // Keep the original pasteboard only in memory, including image types.
            const snapshot=[]
            for(const item of await clipboard.read()){
                const fields={}
                for(const type of item.types)fields[type]=await item.getType(type)
                snapshot.push(new ClipboardItem(fields))
            }
            let lastCopy=null, copiedLink=''
            const verifyCopy=async expected=>{
                for(let n=0;n<30;n++){
                    const value=await clipboard.readText()
                    if(typeof expected==='string'?expected===value:expected.test(value)){
                        lastCopy=value
                        return value
                    }
                    await pause(50)
                }
                throw Error('Native clipboard readback did not match')
            }
            try{
            await js("document.querySelector('.tableCopy').click()")
            await verifyCopy(/^#\tName\tID\tSize\n1\tItem\tID_0\t5 Mb/)
            await js("document.querySelector('.codeHeader button').click()")
            await verifyCopy(/^print\("\$x\$"\)\s*$/)
            await js("document.querySelector('.msg .icon').click()")
            await verifyCopy(sample)
            const menu=async selector=>{
                await js('(()=>{const el=document.querySelector('+JSON.stringify(selector)+');const rect=el.getBoundingClientRect();return el.dispatchEvent(new MouseEvent("contextmenu",{bubbles:true,cancelable:true,clientX:rect.left+35,clientY:rect.top+12}))})()')
                await waitFor('.chatMenu')
                assert(await js("document.querySelector('.chatMenu').offsetWidth<300"))
            }
            await js("document.querySelector('.msg a.link').scrollIntoView({block:'center'});true")
            await pause(200)
            await menu('.msg a.link')
            await pause(260)
            assert(await js("document.querySelector('.chatMenu').innerText.includes('复制链接地址')"))
            if(process.env.OGGI_QA_SHOT)fs.writeFileSync(process.env.OGGI_QA_SHOT+'.menu.png',(await win.webContents.capturePage()).resize({width:1050}).toPNG())
            await click('复制链接地址')
            await pause(100)
            await verifyCopy('https://example.org/paper?id=42')
            await menu('.messageBody')
            await click('复制 Markdown')
            await pause(100)
            await verifyCopy(sample)
            await js("window.getSelection().selectAllChildren(document.querySelector('.messageBody strong'));true")
            await menu('.messageBody strong')
            await click('复制选中文字')
            await pause(120)
            await verifyCopy('Table')
            await menu('.messageBody strong')
            await click('引用到输入框')
            await pause(120)
            assert(await js("document.querySelector('.composer textarea').value.includes('> Table')"))
            await menu('.thread')
            await click('复制本机对话链接')
            await pause(100)
            copiedLink=await verifyCopy(/^oggi:\/\/chat\/[0-9a-f]{32}$/)
            console.log('Native clipboard verified: TSV, code, message, URL, Markdown, selection and chat link')
            }finally{
                if(lastCopy!==null&&await clipboard.readText()===lastCopy){
                    if(snapshot.length)await clipboard.write(snapshot)
                    else clipboard.clear()
                    console.log('Clipboard restored')
                }
            }
            await js("document.querySelector('.composer textarea').focus();document.execCommand('selectAll');document.execCommand('delete');true")
            await click('新建对话')
            await pause(300)
            await sendText(copiedLink)
            await pause(300)
            assert(await js("!!document.querySelector('.thread.active')"))
            assert.deepEqual(failures,[])
            console.log('Electron navigation OK')
        }catch(e){console.error(e);process.exitCode=1}
        finally{win.close()}
    })
})
app.on('quit',()=>{server.close();fs.rmSync(tmp,{recursive:true,force:true})})
require('./main.cjs')
