// The transcript stays flat for editing, history recall and session recovery.
// Only consecutive activity in the same turn shares a disclosure.
export function groupActivity(entries){
 const result=[]
 for(const [index,row] of entries.entries()){
  if(row.role!=='detail'){
   result.push({row,index})
   continue
  }
  if(row.kind==='thinking'&&row.status==='unavailable')continue
  const last=result.at(-1)
  if(last?.steps&&last.turn===row.turn)last.steps.push(row)
  else result.push({steps:[row],turn:row.turn,key:row.key})
 }
 return result
}

export function activityMode(value){
 return value==='compact'||value==='detailed'?value:'standard'
}

// A mounted group can become active again between consecutive tool calls.
export function startClock(setNow){
 const tick=()=>setNow(Date.now())
 tick()
 const timer=setInterval(tick,1000)
 return ()=>clearInterval(timer)
}

// Show a short excerpt, never infer a thought from output or from the answer.
export function previewLine(text){
 const tail=text.slice(-2048).trimEnd()
 const start=tail.lastIndexOf('\n')
 const line=tail.slice(start+1).trim().replace(/^#+\s+|^[-*]\s+|\*\*|`/g,'')
  .replace(/\$([^$\n]+)\$/g,'$1').replace(/\[([^\]]+)\]\([^)]+\)/g,'$1')
 return line.length>140?line.slice(0,140)+'…':line
}

export function describeActivity(steps){
 const files=new Set(),attention=[]
 let tools=0,thoughts=0,active=null,start=Infinity,end=0
 for(const row of steps){
  if(row.kind==='thinking')thoughts++
  else{
   tools++
   // Only count successful explicit file reads, not mentions in shell output.
   if(row.status==='completed'&&row.title?.startsWith('read_text ')){
    const path=row.title.slice(10).trim()
    if(path)files.add(path)
   }
  }
  if(row.status==='running')active=row
  else if(row.status!=='completed')attention.push(row)
  if(Number.isFinite(row.start)){
   start=Math.min(start,row.start)
   end=Math.max(end,row.start+(row.ms||0))
  }
 }
 // Use wall time for concurrent calls, not the sum of their durations.
 return {active,attention,tools,thoughts,files:files.size,start,
  ms:Number.isFinite(start)?Math.max(0,end-start):steps.length===1?steps[0].ms:null}
}

export function settleActivity(entries,turn,status,now=Date.now()){
 return entries.map(row=>{
  if(row.turn!==turn)return row
  if(row.streaming)return {...row,streaming:false}
  if(row.role!=='detail'||row.status!=='running')return row
  return {...row,status:status==='failed'?'failed':'cancelled',ms:Math.max(0,now-row.start)}
 })
}
