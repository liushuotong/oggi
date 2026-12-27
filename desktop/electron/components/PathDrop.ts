import {useEffect,useRef,useState} from 'react'

// FileList is readable only at drop time. A path from an internal drag must
// also match the object that started it in this renderer.
const pathType='application/x-oggi-local-path'
let dragged=''
export function dragPath(e,path){
 dragged=path
 e.dataTransfer.effectAllowed='copy'
 e.dataTransfer.setData(pathType,path)
 e.currentTarget.addEventListener('dragend',()=>{dragged=''},{once:true})
}
export function acceptsPaths(data:DataTransfer){
 return !!data&&(data.types.includes('Files')||!!dragged&&data.types.includes(pathType))
}
function paths(data:DataTransfer){
 if(dragged&&data.getData(pathType)===dragged)return [dragged]
 return Array.from(data.files,f=>window.oggi.filePath(f)).filter(Boolean)
}
export function usePathDrop(receive:(paths:string[])=>void,disabled=false,onEnter?:()=>void){
 const [active,highlight]=useState(false)
 const host=useRef<HTMLDivElement>(null)
 const leaveFrame=useRef<number|null>(null)
 function cancelLeave(){
  if(leaveFrame.current!==null)host.current?.ownerDocument.defaultView?.cancelAnimationFrame(leaveFrame.current)
  leaveFrame.current=null
 }
 function reset(){cancelLeave();highlight(false)}
 useEffect(()=>{
  const element=host.current,doc=element?.ownerDocument,win=doc?.defaultView
  if(!active||!win)return
  if(disabled){reset();return}
  function outside(e:DragEvent){if(!e.composedPath().includes(element))reset()}
  function escape(e:KeyboardEvent){if(e.key==='Escape'){e.stopPropagation();reset()}}
  win.addEventListener('blur',reset)
  win.addEventListener('keydown',escape,true)
  doc.addEventListener('dragover',outside,true)
  doc.addEventListener('dragend',reset,true)
  doc.addEventListener('drop',reset,true)
  doc.addEventListener('visibilitychange',reset)
  return ()=>{
   if(leaveFrame.current!==null)win.cancelAnimationFrame(leaveFrame.current)
   leaveFrame.current=null
   win.removeEventListener('blur',reset)
   win.removeEventListener('keydown',escape,true)
   doc.removeEventListener('dragover',outside,true)
   doc.removeEventListener('dragend',reset,true)
   doc.removeEventListener('drop',reset,true)
   doc.removeEventListener('visibilitychange',reset)
  }
 },[active,disabled])
 function over(e){
  if(!acceptsPaths(e.dataTransfer)||!e.currentTarget.contains(e.target))return
  e.preventDefault();e.stopPropagation()
  e.dataTransfer.dropEffect=disabled?'none':'copy'
  cancelLeave()
  if(!disabled&&!active){highlight(true);onEnter?.()}
 }
 function leave(e){
  if(e.relatedTarget?.nodeType&&e.currentTarget.contains(e.relatedTarget))return
  // Chromium can emit a leave with a null target when moving between children.
  cancelLeave()
  leaveFrame.current=e.currentTarget.ownerDocument.defaultView.requestAnimationFrame(reset)
 }
 function drop(e){
  reset()
  if(!acceptsPaths(e.dataTransfer)||!e.currentTarget.contains(e.target))return
  e.preventDefault();e.stopPropagation()
  if(!disabled)receive(paths(e.dataTransfer))
 }
 return {active:active&&!disabled,events:{ref:host,onDragEnter:over,onDragOver:over,onDragLeave:leave,onDrop:drop}}
}
