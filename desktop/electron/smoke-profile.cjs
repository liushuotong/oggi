// Chromium may still write Preferences and Session Storage after app's quit event.
// A short-lived Node process can remove the successful test profile after exit.
'use strict'
const fs=require('node:fs'), path=require('node:path'), os=require('node:os')
const {spawn}=require('node:child_process')
const {setTimeout:delay}=require('node:timers/promises')
const base=fs.realpathSync(os.tmpdir())
const identity=dir=>{
 const s=fs.lstatSync(dir,{bigint:true})
 return s.isDirectory()?s.dev+'-'+s.ino:null
}

module.exports=function profile(name){
 if(!/^[a-z-]+$/.test(name))throw Error('Invalid test name')
 if(process.env.OGGI_SCREENSHOTS){
  try{fs.mkdirSync(process.env.OGGI_SCREENSHOTS,{recursive:true})}
  catch(err){
   console.warn('Skipping test captures:',err.message)
   delete process.env.OGGI_SCREENSHOTS
  }
 }
 const tmp=fs.mkdtempSync(path.join(base,'oggi-'+name+'-'))
 const id=identity(tmp)
 let scheduled=false
 function cleanup(){
  if(scheduled)return
  scheduled=true
  const warn=err=>console.warn('Kept test profile',tmp,err.message)
  try{
   const child=spawn(process.execPath,[__filename,String(process.pid),path.basename(tmp),id],{
    env:{...process.env,ELECTRON_RUN_AS_NODE:'1'},stdio:'ignore',detached:true,windowsHide:true
   })
   child.on('error',warn)
   child.unref()
  }catch(err){warn(err)}
 }
 return {tmp,cleanup}
}

async function afterExit(pid,name,id){
 if(!Number.isSafeInteger(pid)||pid<1||!/^oggi-[a-z-]+-[a-zA-Z0-9]{6}$/.test(name))return
 const dir=path.join(base,name)
 for(let n=0;n<100;n++){
  try{process.kill(pid,0)}catch(err){
   if(err.code!=='ESRCH')return
   await delay(250)
   if(id&&identity(dir)===id)
    await fs.promises.rm(dir,{recursive:true,force:true,maxRetries:8,retryDelay:100})
   return
  }
  await delay(100)
 }
}
if(require.main===module)
 afterExit(Number(process.argv[2]),process.argv[3],process.argv[4]).catch(()=>{process.exitCode=1})
