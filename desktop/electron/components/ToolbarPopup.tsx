import React,{useLayoutEffect,useRef} from 'react'
import {createPortal} from 'react-dom'

// Anchor to the button in its own window, outside the dock's clipped content.
export function ToolbarPopup({anchor,align='end',className,label,children}){
 const box=useRef<HTMLDivElement>(null)
 const doc=anchor?.ownerDocument
 useLayoutEffect(()=>{
  const el=box.current,win=doc?.defaultView
  if(!el||!win||!anchor)return
  function position(){
   const rect=anchor.getBoundingClientRect()
   el.hidden=!rect.width||!rect.height
   if(el.hidden)return
   const x=align==='start'?rect.left:rect.right-el.offsetWidth
   const roomAbove=rect.top-16,roomBelow=win.innerHeight-rect.bottom-16
   const above=roomAbove>=el.scrollHeight+2||roomAbove>=roomBelow
   el.style.maxHeight=Math.max(0,above?roomAbove:roomBelow)+'px'
   el.style.left=Math.max(8,Math.min(win.innerWidth-el.offsetWidth-8,x))+'px'
   el.style.top=(above?rect.top-el.offsetHeight-8:rect.bottom+8)+'px'
  }
  position()
  const observer=new win.ResizeObserver(position)
  for(const node of [el,anchor,anchor.closest('.composer'),anchor.closest('.wbView')])if(node)observer.observe(node)
  const chat=anchor.closest('.chat')
  chat?.addEventListener('scroll',position)
  win.addEventListener('resize',position)
  return ()=>{
   observer.disconnect()
   chat?.removeEventListener('scroll',position)
   win.removeEventListener('resize',position)
  }
 },[anchor,doc,align])
 if(!doc)return null
 return createPortal(<div ref={box} className={'toolbarPopup scroll '+className} role="dialog" aria-label={label}>{children}</div>,doc.querySelector('.shell')||doc.body)
}
