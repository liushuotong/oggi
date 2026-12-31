import {test} from 'node:test'
import assert from 'node:assert/strict'
import {activityMode,groupActivity,describeActivity,previewLine,settleActivity,startClock} from './activityModel.mjs'

const step=(key,fields={})=>({key,role:'detail',kind:'execution_detail',turn:1,
 status:'completed',start:1000,ms:100,...fields})
test('a group resuming after a pause refreshes its clock before the first tick',t=>{
 let now=1000
 const times=[]
 t.mock.method(Date,'now',()=>now)
 const stop=startClock(value=>times.push(value))
 stop()
 now=5700
 const stopAgain=startClock(value=>times.push(value))
 stopAgain()
 assert.deepEqual(times,[1000,5700])
})
test('grouping leaves messages, notices, compaction and turn boundaries in place',()=>{
 const entries=[{role:'user'},step('a'),step('b'),{role:'agent',notice:true},step('c'),step('d',{turn:2}),
  {role:'compacted'},step('e',{turn:2}),{role:'agent'}]
 const groups=groupActivity(entries)
 assert.deepEqual(groups.map(x=>x.steps?.map(y=>y.key)??x.index),[0,['a','b'],3,['c'],['d'],6,['e'],8])
 assert.equal(entries[1].steps,undefined)
})
test('concurrent reads count each distinct successful file once and use elapsed wall time',()=>{
 const input=String.raw`read_text C:\研究\input table.tsv`
 const steps=[step('a',{title:input}),step('b',{title:input,start:1050}),step('c',{title:'read_text reads.tsv'}),
  step('d',{title:'read_text missing.tsv',status:'failed'}),step('e',{kind:'thinking',summary:true})]
 const view=describeActivity(steps)
 assert.deepEqual([view.files,view.tools,view.thoughts,view.ms],[2,4,1,150])
 assert.deepEqual(view.attention,[steps[3]])
})
test('absent summaries remain silent and previews contain only the latest line',()=>{
 assert.equal(groupActivity([step('x',{kind:'thinking',status:'unavailable'})]).length,0)
 assert.equal(previewLine('First line\r\n**Latest**\r\n'),'Latest')
 assert(previewLine('x'.repeat(20000)).length<=141)
 assert.equal(activityMode('invalid'),'standard')
})
test('ending a turn closes its timers without changing the next turn or pending approval',()=>{
 const rows=[step('a',{status:'running'}),step('b',{status:'permission'}),step('c',{turn:2,status:'running'})]
 const settled=settleActivity(rows,1,'failed',1250)
 assert.equal(settled[0].ms,250)
 assert.equal(settled[0].status,'failed')
 assert.equal(settled[1],rows[1])
 assert.equal(settled[2],rows[2])
 assert.deepEqual(describeActivity(settled).attention,settled.slice(0,2))
})
