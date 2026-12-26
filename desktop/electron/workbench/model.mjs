import {Model, Actions, DockLocation, Rect} from 'flexlayout-react'

export const zones=['left','center','right','bottom']
const options={tabEnableRename:false,tabEnableClose:false,tabEnablePopout:true,tabEnablePopoutIcon:false,
 tabEnableFloat:false,tabEnablePin:false,tabSetEnableClose:true,tabSetEnableCloseButton:false,tabSetEnableTabGroups:false,
 tabSetMinWidth:180,tabSetMinHeight:110,tabSetEnableActiveIcon:false,enableEdgeDock:true}
const tabs=n=>!n?[]:n.type==='tab'?[n]:(n.children||[]).flatMap(tabs)
const contains=(n,id)=>n && (n.id===id || n.children?.some(c=>contains(c,id)))
const group=(id,children,weight=100)=>({type:'tabset',id,weight,children,selected:0})
const location=(tree,id)=>tree.children.findIndex(c=>contains(c,id))
const mainId=Model.MAIN_LAYOUT_ID

// Only the layout tree and stable IDs are stored. No callbacks, file contents or PTYs.
export class Dock {
 constructor(registry,prefs,save){
  this.registry=registry
  this.save=save
  this.width=Math.min(520,Math.max(180,Number(prefs.sidebarWidth)||306))
  this.initialWidth=Math.max(900,globalThis.innerWidth||1190)
  this.listeners=new Set()
  this.subscribe=fn=>{this.listeners.add(fn);return ()=>this.listeners.delete(fn)}
  this.version=0
  this.snapshot=()=>this.version
  this.reset(false)
  if(prefs.layout?.version===1){
   try{
    const {tree,hidden,homes,slots}=structuredClone(prefs.layout)
    const ids=new Set()
    if(!tree.layout?.children?.length||!hidden||!slots||!homes)throw Error()
    const validate=n=>{
     if(!n?.id||ids.has(n.id))throw Error()
     ids.add(n.id)
     if(n.type==='tab'){
      if(n.component!=='preview')n.name='oggi.view.'+n.component
      if(!registry[n.component]||n.id!==n.component&&!n.id.startsWith(n.component+':'))throw Error()
     }else{
      if(!['tabset','row'].includes(n.type)||!Array.isArray(n.children))throw Error()
      n.children.forEach(validate)
     }
    }
    validate(tree.layout)
    Object.values(tree.subLayouts||{}).forEach(s=>validate(s.layout))
    Object.values(hidden).forEach(validate)
    this.hidden=hidden;this.slots=slots;this.homes=homes;this.sizes=prefs.layout.sizes||{}
    this.replace(tree,false)
   }catch{this.reset(false)}
  }
 }
 tab(id,kind=id,config){
  return {type:'tab',id,component:kind,name:kind==='preview'?config.title:'oggi.view.'+kind,config,enableClose:kind==='preview'}
 }
 defaults(zone){
  return Object.keys(this.registry).filter(k=>this.registry[k].zone===zone&&!this.registry[k].optional)
 }
 reset(publish=true){
  this.hidden={};this.homes={};this.sizes={};this.slots={left:'left',center:'center',right:'right',bottom:'bottom'}
  const make=(zone,weight)=>group(zone,this.defaults(zone).map(id=>this.tab(id)),weight)
  this.hidden.right=make('right',100*305/this.initialWidth)
  this.hidden.bottom=make('bottom',35)
  this.replace({layout:{type:'row',id:'root',children:[make('left',100*this.width/this.initialWidth),make('center',100-100*this.width/this.initialWidth)]}},publish)
 }
 replace(tree,publish=true){
  this.model?.removeChangeListener(this.changed)
  tree.global=options
  this.model=Model.fromJson(tree,this.model)
  this.model.addChangeListener(this.changed)
  if(publish)this.changed()
 }
 changed=action=>{
  this.version++
  for(const f of this.listeners)f()
  if(action?.adjusting)return
  clearTimeout(this.timer)
  this.timer=setTimeout(this.flush,140)
 }
 flush=()=>{
  clearTimeout(this.timer)
  this.save({version:1,tree:this.model.toJson(),hidden:this.hidden,slots:this.slots,homes:this.homes,sizes:this.sizes})
 }
 // The outer columns are physical. A split side moves with its whole subtree.
 branch(tree,zone){
  if(zone==='bottom')return this.model.getNodeById(this.slots.bottom)?.toJson()
  const root=tree.layout,center=location(root,this.slots.center)
  const i=location(root,this.slots[zone])
  if(i<0||zone!=='center'&&i===center)return
  return root.children[i]
 }
 shown(zone){
  const n=this.model.getNodeById(this.slots[zone])
  return n?.getLayoutId()===mainId
 }
 parked(id){return Object.keys(this.hidden).find(z=>contains(this.hidden[z],id))}
 zoneOf(id){
  const n=this.model.getNodeById(id)
  if(!n||n.getLayoutId()!==mainId)return this.parked(id)
  const tree=this.model.toJson()
  return ['bottom','left','right'].find(z=>contains(this.branch(tree,z),id))||'center'
 }
 insert(tree,zone,node){
  const root=tree.layout
  if(zone==='left'||zone==='right'){
   const center=root.children[location(root,this.slots.center)]
   if(center)center.weight=Math.max(25,(center.weight||100)-node.weight)
  }
  if(zone==='bottom'){
   const i=Math.max(0,location(root,this.slots.center))
   const mid=root.children[i]
   if(mid.type==='row')mid.children.push(node)
   else root.children[i]={type:'row',weight:mid.weight,children:[{...mid,weight:65},node]}
  }else if(zone==='left')root.children.unshift(node)
  else if(zone==='center')root.children.splice(location(root,this.slots.left)+1,0,node)
  else root.children.push(node)
 }
 reveal(zone,id){
  if(this.shown(zone))return
  const tree=this.model.toJson()
  let node=this.hidden[zone]
  if(!node){
   const keys=this.defaults(zone).filter(k=>!this.model.getNodeById(k)&&!this.parked(k))
   const groupId=crypto.randomUUID()
   this.slots[zone]=groupId
   node=group(groupId,keys.map(k=>this.tab(k)),zone==='bottom'?35:zone==='center'?50:25)
   // Keep an empty destination available as a drop target.
   if(!keys.length)node.enableDeleteWhenEmpty=false
  }
  delete this.hidden[zone]
  this.insert(tree,zone,node)
  this.replace(tree)
 }
 toggle(zone){
  if(!this.shown(zone))return this.reveal(zone)
  const tree=this.model.toJson()
  const node=this.branch(tree,zone)
  if(!node||tabs(node).length===tabs(tree.layout).length)return
  const prune=n=>{
   n.children=n.children.filter(c=>c.id!==node.id)
   for(const child of n.children)if(child.type==='row')prune(child)
  }
  prune(tree.layout)
  if(zone==='left'||zone==='right'){
   const center=tree.layout.children[location(tree.layout,this.slots.center)]
   if(center)center.weight=(center.weight||100)+node.weight
  }
  this.hidden[zone]=node
  this.replace(tree)
 }
 swap(){
  const tree=this.model.toJson(),list=tree.layout.children
  const left=this.branch(tree,'left'),right=this.branch(tree,'right')
  if(left&&right){
   const a=list.indexOf(left),b=list.indexOf(right)
   ;[list[a],list[b]]=[right,left]
  }else if(left)list.push(list.splice(list.indexOf(left),1)[0])
  else if(right)list.unshift(list.splice(list.indexOf(right),1)[0])
  for(const obj of [this.slots,this.hidden]){
   const a=obj.left,b=obj.right
   delete obj.left;delete obj.right
   if(a)obj.right=a
   if(b)obj.left=b
  }
  this.replace(tree)
 }
 activate(id){
  const node=this.model.getNodeById(id)
  if(!node)return
  const max=this.model.getMaximizedTabset(node.getLayoutId())
  if(max&&max!==node.getParent())this.model.doAction(Actions.maximizeToggle(max.getId(),node.getLayoutId()))
  this.model.doAction(Actions.selectTab(id))
  node.getWindow()?.focus()
 }
 open(id,kind=id,config){
  const zone=this.parked(id)||this.registry[kind].zone
  if(!this.model.getNodeById(id)){
   this.reveal(zone,id)
   if(!this.model.getNodeById(id)){
    const dest=this.model.getNodeById(this.slots[zone])||this.model.getFirstTabSet()
    this.model.doAction(Actions.addTab(this.tab(id,kind,config),dest.getId(),DockLocation.CENTER,-1,true))
    this.clean(dest.getId())
   }
  }
  this.activate(id)
 }
 clean(id){
  if(this.model.getNodeById(id)?.isEnableDeleteWhenEmpty?.()===false)
   this.model.doAction(Actions.updateNodeAttributes(id,{enableDeleteWhenEmpty:true}))
 }
 move(id,zone){
  this.reveal(zone,id)
  const dest=this.slots[zone]
  const n=this.model.getNodeById(id)
  if(!n)return
  if(n.getParent().getId()!==dest)this.model.doAction(Actions.moveNode(id,dest,DockLocation.CENTER,-1,true))
  this.clean(dest)
  this.activate(id)
 }
 rememberSize(layoutId,win){
  if(win.closed||win.outerWidth<360||win.outerHeight<260)return
  const selected=this.model.getActiveTabset(layoutId)?.getSelectedNode()
  const kind=selected?.getComponent()
  if(!kind)return
  this.sizes[kind]={width:win.outerWidth,height:win.outerHeight}
  clearTimeout(this.timer)
  this.timer=setTimeout(this.flush,160)
 }
 projectChanged(cwd){
  const stale=n=>n.type==='tab'&&n.component==='preview'&&n.config?.cwd!==cwd
  const prune=n=>{
   if(!n.children)return
   const selected=n.children[n.selected]
   n.children=n.children.filter(c=>!stale(c))
   if(selected)n.selected=Math.max(0,n.children.indexOf(selected))
   n.children.forEach(prune)
  }
  for(const branch of Object.values(this.hidden))prune(branch)
  const close=[]
  this.model.visitNodes(n=>{
   if(n.getType()==='tab'&&stale(n.toJson()))close.push(n.getId())
  })
  for(const id of close)this.model.doAction(Actions.deleteTab(id))
 }
 detach(id){
  const node=this.model.getNodeById(id)
  if(!node)return
  if(node.getLayoutId()===mainId)this.homes[id]={parent:node.getParent().getId(),zone:this.zoneOf(id)}
  this.model.doAction(Actions.popoutTab(id,'window'))
  const windowId=this.model.getNodeById(id)?.getLayoutId()
  const rect=this.model.toJson().subLayouts?.[windowId]?.rect
  if(rect){
   const kind=node.getComponent()
   const defaults={terminal:[860,520],workflow:[1020,720],research:[940,710],
    preview:[820,600],chat:[820,680],trajectory:[900,660],output:[800,480],logs:[800,480]}
   const [w,h]=defaults[kind]||[440,620]
   const saved=this.sizes[kind]
   const width=Number.isFinite(saved?.width)?Math.max(360,Math.min(8192,saved.width)):w
   const height=Number.isFinite(saved?.height)?Math.max(260,Math.min(8192,saved.height)):h
   this.model.doAction(Actions.moveFloat(windowId,new Rect(rect.x,rect.y,width,height)))
  }
 }
 dock(id){
  const node=this.model.getNodeById(id)
  if(!node)return
  const home=this.homes[id],parent=this.model.getNodeById(home?.parent)
  if(parent&&parent.getLayoutId()===mainId){
   this.model.doAction(Actions.moveNode(id,parent.getId(),DockLocation.CENTER,-1,true))
  }else this.move(id,home?.zone||this.registry[node.getComponent()].zone)
  delete this.homes[id]
 }
 action=action=>{
  if(action.type===Actions.CLOSE_POPOUT){
   const ids=[]
   if(!this.model.getRootRow(action.data.layoutId))return
   this.model.visitLayoutNodes(action.data.layoutId,n=>{if(n.getType()==='tab')ids.push(n.getId())})
   for(const id of ids)this.dock(id)
   return
  }
  return action
 }
}
