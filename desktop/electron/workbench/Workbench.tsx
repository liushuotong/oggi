import React,{useEffect,useRef,useSyncExternalStore} from 'react'
import {Actions,Layout,Model} from 'flexlayout-react'
import {Columns2,PanelLeft,PanelRight,PanelBottom,MessagesSquare,FolderTree,GitBranch,ArrowRightLeft,ChevronsRight,RotateCcw,Maximize2,Minimize2,
  AppWindow,PanelTop,Ellipsis,Check,X} from 'lucide-react'
import 'flexlayout-react/style/light.css'
import './workbench.css'
import './motion.css'
import {flushSync} from 'react-dom'
import {layoutTranslator} from './language'
import {TerminalDark} from '../views/Terminal'
import {Chrome} from './Chrome'
import {zones} from './model.mjs'

const navigationIcons={sessions:MessagesSquare,files:FolderTree,git:GitBranch}

// Limit the snapshot to an explicit pane toggle. Dragging and live output stay synchronous.
export function togglePane(dock,zone){
 if(!document.startViewTransition||document.hidden||document.querySelector('.shell.still')||
    matchMedia('(prefers-reduced-motion: reduce)').matches)return dock.toggle(zone)
 const direction=dock.shown(zone)?'hide':'show'
 document.startViewTransition({
  types:['dock',direction+'-'+zone],
  update:()=>flushSync(()=>dock.toggle(zone))
 })
}

// FlexLayout memoizes tab renderers. Keep live data independent of geometry redraws.
const WorkspaceState=React.createContext<any>(null)
function PanelHost({node}){
 const {a,registry}=React.useContext(WorkspaceState)
 const view=registry[node.getComponent()]
 if(!view)return null
 const key=view.scope==='session'?a.cwd+'|'+a.sid:view.scope==='project'?a.cwd:'global'
 return <div className="wbView" data-visible={node.isVisible()} data-panel={node.getId()} key={key}>{view.render(a,node)}</div>
}

export function Workbench({a,dock,showMenu,t,bind,theme,reconnect,search,chooseProject}){
 useSyncExternalStore(dock.subscribe,dock.snapshot,dock.snapshot)
 const model=dock.model,registry=dock.registry
 const english=a.prefs.language==='en'
 const translate=React.useMemo(()=>layoutTranslator(english,registry),[english])
 const names={left:t('左侧栏','Left'),right:t('右侧栏','Right'),center:t('中央','Center'),bottom:t('底栏','Bottom')}
 const title=node=>node.getConfig()?.title||registry[node.getComponent()]?.title||node.getName()
 const icon={left:PanelLeft,right:PanelRight,center:Columns2,bottom:PanelBottom}
 const drag=useRef(null)
 useEffect(()=>{
  const flush=()=>dock.flush()
  window.addEventListener('beforeunload',flush)
  return ()=>window.removeEventListener('beforeunload',flush)
 },[dock])
 function tabMenu(node,e){
  if(node?.getType()!=='tab')node=node?.getSelectedNode?.()
  if(!node)return
  const id=node.getId(),group=node.getParent(),main=node.getLayoutId()===Model.MAIN_LAYOUT_ID
  const zone=dock.zoneOf(id)
  showMenu(e,[
   ...zones.filter(k=>zone!==k).map(k=>({label:t('移到','Move to ')+names[k],icon:icon[k],run:()=>dock.move(id,k)})),
   main?{label:t('移到独立窗口','Open in new window'),icon:AppWindow,run:()=>dock.detach(id)}:
    {label:t('放回主窗口','Return to main window'),icon:PanelTop,run:()=>dock.dock(id)},
   {label:group.isMaximized()?t('还原','Restore'):t('最大化','Maximize'),icon:Maximize2,
    run:()=>model.doAction(Actions.maximizeToggle(group.getId(),node.getLayoutId()))},
   {label:t('重置位置','Reset position'),icon:RotateCcw,run:()=>dock.move(id,registry[node.getComponent()].zone)},
   {label:t('关闭标签','Close tab'),icon:X,run:()=>model.doAction(Actions.deleteTab(id))}
  ])
 }
 function views(e){
  const groups=Object.entries(registry).filter(([k])=>k!=='preview')
  const toggle=(zone,zh,en)=>({
   label:(dock.shown(zone)?t('隐藏','Hide '):t('显示','Show '))+t(zh,en),
   icon:icon[zone],run:()=>togglePane(dock,zone)
  })
  showMenu(e,[toggle('right','右侧栏','right sidebar'),toggle('bottom','底栏','bottom panel'),...groups.map(([id,v]:[string,any])=>({
   label:v.title,icon:model.getNodeById(id)?.isVisible()?Check:icon[v.zone],run:()=>dock.open(id)
  })),{label:t('交换左右栏','Swap sidebars'),icon:ArrowRightLeft,run:()=>dock.swap()},
   {label:t('恢复默认布局','Reset layout'),icon:RotateCcw,run:()=>dock.reset()}])
 }
 function onDragStart(e){
  const id=e.target.closest?.('.flexlayout__tab_button')?.querySelector('[data-view]')?.dataset.view
  if(id)drag.current={id,screenX:e.screenX,screenY:e.screenY}
 }
 function onDragEnd(e){
  const start=drag.current;drag.current=null
  if(!start||e.dataTransfer.dropEffect!=='none'||!e.screenX&&!e.screenY)return
  const win=e.target.ownerDocument.defaultView
  const outside=e.screenX<win.screenX||e.screenY<win.screenY||e.screenX>=win.screenX+win.outerWidth||e.screenY>=win.screenY+win.outerHeight
  if(outside&&Math.hypot(e.screenX-start.screenX,e.screenY-start.screenY)>40)
   requestAnimationFrame(()=>dock.detach(start.id))
 }
 const popoutTheme=doc=>{
  doc.body.className='shell wbPop workbench '+theme
  doc.body.style.fontSize=(a.prefs.size||14)+'px'
 }
 useEffect(()=>{
  document.documentElement.lang=english?'en':'zh-CN'
  const docs=new Set<Document>()
  model.visitNodes(n=>{const doc=n.getDocument();if(doc&&doc!==document)docs.add(doc)})
  docs.forEach(doc=>{doc.documentElement.lang=document.documentElement.lang;popoutTheme(doc)})
 },[model,theme,a.prefs.size,english])
 return <WorkspaceState.Provider value={{a,registry}}><TerminalDark.Provider value={theme.startsWith('dark')}>
  <Chrome {...{a,dock,t,views,search,reconnect,chooseProject}} togglePane={togglePane}/>
  <div className="wbLayout grow" onDragStartCapture={onDragStart} onDragEndCapture={onDragEnd}>
   <Layout model={model} i18nTranslator={translate} icons={{maximize:<Maximize2/>,restore:<Minimize2/>,more:<ChevronsRight/>,close:<X/>}} supportsPopout popoutWindowName="oggi" popoutURL="popout.html"
    renderPopoutContent={({children,layout,popoutWindow})=>
     <div className="wbChild">
      <Chrome {...{a,dock,t,search,reconnect}} auxiliary={popoutWindow}
       views={e=>{
        const dest=model.getActiveTabset(layout.getLayoutId())||model.getFirstTabSet(model.getRootRow(layout.getLayoutId()))
        if(dest)tabMenu(dest,e)
       }}/>
      <div className="wbChildBody">{children}</div>
     </div>}
    onPopoutOpen={(layout,win,doc)=>{
     popoutTheme(doc);doc.title='oggi';bind(doc)
     const remember=()=>dock.rememberSize(layout.getLayoutId(),win)
     win.addEventListener('resize',remember)
     win.addEventListener('beforeunload',()=>{
      win.removeEventListener('resize',remember)
      remember();bind(doc,true)
     },{once:true})
    }}
    onAction={dock.action} onContextMenu={tabMenu}
    onRenderTab={(node,values)=>{
     const Glyph=navigationIcons[node.getComponent()]
     values.content=<span data-view={node.getId()} title={Glyph?title(node):undefined} className={Glyph?'wbNavTab':undefined}>
      {Glyph&&<Glyph aria-hidden="true"/>}{title(node)}
     </span>
    }}
    onRenderTabSet={(group,values)=>{
     const node=group.getSelectedNode()
     if(node)values.buttons.push(<button key="menu" title={t('模块操作','View actions')} className="icon wbActions"
      onPointerDown={e=>e.stopPropagation()} onClick={e=>tabMenu(node,e)}><Ellipsis/></button>)
    }}
    onTabSetPlaceHolder={()=> <button onClick={views}>{t('添加视图','Add view')}</button>}
    factory={node=><PanelHost node={node}/>}/>
  </div>
 </TerminalDark.Provider></WorkspaceState.Provider>
}
