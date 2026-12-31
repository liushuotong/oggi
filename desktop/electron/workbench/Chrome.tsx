import React from 'react'
import {Search,ChevronDown,PanelTopOpen,Folder,Blocks} from 'lucide-react'

// All title-bar glyphs share one 16px grid, aligned edges and stroke width.
export function LayoutIcon({side,shown=false}){
 return <svg aria-hidden="true" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1" strokeLinejoin="round">
  {side==='menu'?<>
   <rect x="1.5" y="1.5" width="4.5" height="13" rx="1"/>
   <rect x="9" y="1.5" width="5.5" height="5" rx="1"/>
   <rect x="9" y="9.5" width="5.5" height="5" rx="1"/>
  </>:<>
   <rect x="1.5" y="1.5" width="13" height="13" rx="1.8"/>
   {side==='left'&&<path d="M6.5 1.5v13H3.3a1.8 1.8 0 0 1-1.8-1.8V3.3a1.8 1.8 0 0 1 1.8-1.8Z" fill={shown?'currentColor':'none'}/>}
   {side==='right'&&<path d="M9.5 1.5v13h3.2a1.8 1.8 0 0 0 1.8-1.8V3.3a1.8 1.8 0 0 0-1.8-1.8Z" fill={shown?'currentColor':'none'}/>}
   {side==='bottom'&&<path d="M1.5 10h13v2.7a1.8 1.8 0 0 1-1.8 1.8H3.3a1.8 1.8 0 0 1-1.8-1.8Z" fill={shown?'currentColor':'none'}/>}
  </>}
 </svg>
}

export function Chrome({a,dock,t,views,search,reconnect,chooseProject,togglePane,auxiliary=null}){
 const title=a.threads.find(x=>x.id===a.sid&&x.path===a.cwd)?.title
 const project=a.cwd.split(/[\\/]/).filter(Boolean).pop()||a.cwd
 const toggle=(side,zh,en)=>{
  const shown=dock.shown(side)
  const label=(shown?t('隐藏','Hide '):t('显示','Show '))+t(zh,en)
  return <button className="icon" aria-label={label} title={label} aria-pressed={shown} onClick={()=>togglePane(dock,side)}>
   <LayoutIcon side={side} shown={shown}/>
  </button>
 }
 return <header className="top drag">
  {!auxiliary&&<div className="wbLeading">
   {toggle('left','侧栏','sidebar')}
   <button className="projectButton" title={a.cwd} aria-label={t('切换项目','Switch project')+' · '+project} onClick={chooseProject}>
    <Folder/><span className="clip">{project}</span><ChevronDown/>
   </button>
  </div>}
  <button className="wbSearch icon" onClick={search} title={a.cwd} aria-label={t('搜索会话或项目','Search chats and projects')}>
   <Search/>{auxiliary&&<span className="clip">{project}</span>}
   <span className="clip grow">{title||t('搜索会话或项目','Search chats and projects')}</span>
  </button>
  <div className="wbControls">
   {auxiliary?<><button className="icon" title={t('视图和布局','Views and layout')} aria-label={t('视图和布局','Views and layout')} onClick={views}><LayoutIcon side="menu"/></button>
    <button className="icon" title={t('放回主窗口','Return to main window')} aria-label={t('放回主窗口','Return to main window')} onClick={()=>auxiliary.close()}><PanelTopOpen/></button></>:<>
   {!a.ready&&<button className="reconnect" onClick={reconnect}>{t('重新连接','Reconnect')}</button>}
   {a.steps?.length>0&&<button className="wbCount" onClick={()=>dock.open('plan')}>{t('计划','Plan')} · {a.steps.length}</button>}
   <button className="toolLibrary" aria-label={t('工具库','Tools')} title={t('工具库','Tools')} onClick={()=>dock.open('catalog')}><Blocks/>{t('工具库','Tools')}</button>
   <button className="icon" title={t('视图和布局','Views and layout')} aria-label={t('视图和布局','Views and layout')} onClick={views}><LayoutIcon side="menu"/></button>
   </>}
  </div>
 </header>
}
