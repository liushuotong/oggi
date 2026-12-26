import {test} from 'node:test'
import assert from 'node:assert/strict'
import {Actions,DockLocation} from 'flexlayout-react'
import {Dock} from './model.mjs'
const registry=Object.fromEntries(Object.entries({
 left:['sessions','files','git'],center:['chat','workflow'],right:['plan','tasks'],bottom:['terminal','logs']
}).flatMap(([zone,ids])=>ids.map(id=>[id,{zone,title:id}])))
function create(layout){
 const dock=new Dock(registry,{layout},s=>{dock.saved=JSON.parse(JSON.stringify(s))})
 return dock
}
function visible(dock){
 const ids=[]
 dock.model.visitNodes(n=>{if(n.getType()==='tab')ids.push(n.getId())})
 return ids.sort()
}
test('swapping twice preserves sidebar width, tab order, active tab and a hidden side',()=>{
 const d=create()
 d.open('files')
 d.model.doAction(Actions.adjustWeights('root',[31,69]))
 d.swap()
 assert.equal(d.zoneOf('files'),'right')
 assert.equal(d.model.getNodeById(d.slots.right).getWeight(),31)
 d.toggle('left')
 d.swap()
 assert.equal(d.zoneOf('files'),'left')
 assert.equal(d.zoneOf('plan'),'right')
 d.toggle('left');d.toggle('left')
 assert.equal(d.model.getNodeById(d.slots.left).getSelectedNode().getId(),'files')
 assert.equal(d.model.getNodeById(d.slots.left).getWeight(),31)
})
test('whole split side swaps and survives a restart, parked tabs can be revealed by id',()=>{
 const d=create()
 d.open('terminal');d.open('plan')
 d.model.doAction(Actions.moveNode('files','left',DockLocation.BOTTOM,-1))
 d.swap()
 assert.equal(d.zoneOf('files'),'right')
 d.toggle('right')
 d.flush()
 const next=create(d.saved)
 assert.equal(next.parked('files'),'right')
 next.open('files')
 assert.deepEqual(visible(next),Object.keys(registry).sort())
 assert.equal(next.zoneOf('files'),'right')
})
test('move a single tab with other groups open, remove last tab, re-create destination',()=>{
 const d=create()
 d.open('terminal');d.open('plan')
 d.move('terminal','right');d.move('logs','right')
 assert(!d.shown('bottom'))
 d.move('terminal','bottom')
 assert.equal(d.zoneOf('terminal'),'bottom')
 assert.equal(d.zoneOf('logs'),'right')
 assert.deepEqual(visible(d),Object.keys(registry).sort())
})
test('both sides can stay hidden with bottom visible',()=>{
 const d=create()
 d.open('terminal')
 d.toggle('left')
 assert.equal(d.zoneOf('terminal'),'bottom')
 d.toggle('bottom')
 d.toggle('right')
 d.toggle('left')
 d.toggle('bottom')
 assert.deepEqual(visible(d),Object.keys(registry).sort())
})
test('invalid and duplicate tab IDs fall back to a usable workspace',()=>{
 const d=create()
 d.flush()
 const bad=d.saved
 bad.tree.layout.children[0].children[0].id='chat'
 assert.deepEqual(visible(create(bad)),visible(d))
})
test('leaving a project closes its previews even when the sidebar is hidden',()=>{
 const d=new Dock({...registry,preview:{zone:'center',title:'Preview',optional:true}},{},()=>{})
 d.open('preview','preview',{path:'/one/file',cwd:'/one',title:'file'})
 d.open('preview:pin','preview',{path:'/one/pinned',cwd:'/one',title:'pinned'})
 d.move('preview','left')
 d.toggle('left')
 assert.equal(d.parked('preview'),'left')
 d.projectChanged('/two')
 d.toggle('left')
 assert.deepEqual(visible(d),visible(create()))
})
test('user can move all default bottom tabs away and still reveal a drop target',()=>{
 const d=create()
 d.open('terminal')
 d.move('terminal','left')
 d.move('logs','left')
 assert(!d.shown('bottom'))
 d.toggle('bottom')
 assert(d.shown('bottom'))
 d.move('logs','bottom')
 assert.equal(d.zoneOf('logs'),'bottom')
 assert.equal(d.zoneOf('terminal'),'left')
})
