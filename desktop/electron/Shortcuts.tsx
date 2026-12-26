import React,{useState} from 'react'
import {RotateCcw} from 'lucide-react'

const mac=window.oggi.platform==='darwin'
const primary=mac?'Meta':'Control'
const commands=[
 ['chat','新建对话','New chat','N'],
 ['search','搜索','Search','F'],
 ['settings','设置','Settings',','],
 ['folder','打开文件夹并新建对话','Open folder in new chat','O'],
 ['sidebar','侧边栏','Sidebar','B'],
 ['panel','底栏','Bottom panel','J'],
 ['auxiliary','右侧栏','Right sidebar','Alt+B'],
 ['terminal','终端','Terminal','`'],
 ['close','关闭浮层或弹窗','Close popover or dialog','Escape']
]
const defaults=Object.fromEntries(commands.map(([id,,,key])=>[id,key==='Escape'?key:id==='auxiliary'&&mac?'Alt+Meta+B':primary+'+'+key]))
const modifiers=['Control','Alt','Shift','Meta']
const names={Control:mac?'⌃':'Ctrl',Meta:mac?'⌘':'Win',Alt:mac?'⌥':'Alt',Shift:mac?'⇧':'Shift',Escape:'Esc',Space:'Space',ArrowUp:'↑',ArrowDown:'↓',ArrowLeft:'←',ArrowRight:'→'}
const display=key=>key.split('+').map(k=>names[k]||k).join(mac?'':'+')
const punctuation={Comma:',',Period:'.',Slash:'/',Backquote:'`',Minus:'-',Equal:'=',BracketLeft:'[',BracketRight:']',Backslash:'\\',Semicolon:';',Quote:"'"}
function chord(e){
 if(e.isComposing||e.keyCode===229||modifiers.includes(e.key))return ''
 const key=punctuation[e.code]||(/^Key[A-Z]$|^Digit[0-9]$/.test(e.code)?e.code.at(-1):e.code==='Space'?'Space':e.key.length===1?e.key.toUpperCase():e.key)
 if(!key||key==='+'||key==='Dead'||key==='Unidentified')return ''
 return [e.ctrlKey&&'Control',e.altKey&&'Alt',e.shiftKey&&'Shift',e.metaKey&&'Meta',key].filter(Boolean).join('+')
}
function bindings(saved){
 const next={...defaults}
 for(const id of Object.keys(next))if(typeof saved?.[id]==='string'&&saved[id])next[id]=saved[id]
 return next
}
export function shortcutAction(e,saved){
 const key=chord(e)
 if(!key)return
 const keys=bindings(saved)
 return Object.keys(keys).find(id=>keys[id]===key)
}

export function ShortcutSettings({a,t,pref}){
 const [recording,record]=useState(''),[error,report]=useState('')
 const keys=bindings(a.prefs.shortcuts)
 const changed=commands.some(([id])=>keys[id]!==defaults[id])
 function capture(e,id){
  if(recording!==id)return
  e.stopPropagation()
  if(e.key==='Tab')return
  e.preventDefault()
  if(e.repeat||e.nativeEvent.isComposing)return
  const key=chord(e)
  if(!key)return
  if(key==='Escape'&&id!=='close'){record('');report('');return}
  if(!e.ctrlKey&&!e.metaKey&&!/^F([1-9]|1[0-9]|2[0-4])$/.test(key)&&key!=='Escape'){
   report(t('请加上 '+(mac?'⌘ 或 ⌃':'Ctrl')+'，或使用功能键。','Use a modifier or a function key.'));return
  }
  if((e.ctrlKey||e.metaKey)&&/^(r|q|w|h|m|z|x|c|v|a|tab|space|arrowup|arrowdown|arrowleft|arrowright|f4|f5|f11|f12)$/i.test(key.split('+').at(-1))||['F5','F11','F12'].includes(key)){
   report(t('此组合为系统或编辑操作保留。','Reserved for system or editing actions.'));return
  }
  const conflict=commands.find(([other])=>other!==id&&keys[other]===key)
  if(conflict){report(t('此快捷键已用于','Already assigned to ')+t(conflict[1],conflict[2]));return}
  pref({shortcuts:{...keys,[id]:key}})
  record('');report('')
 }
 return <section className="shortcutSettings">
  <div className="flex"><small className="grow">{t('点击右侧按键，再按下新的组合键。','Click a shortcut and press the new keys.')}</small>
   <button disabled={!changed} onClick={()=>{pref({shortcuts:{}});record('');report('')}}><RotateCcw/>{t('恢复默认','Reset defaults')}</button></div>
  <div className="card">{commands.map(([id,zh,en])=>{
   const active=recording===id
   return <div className="shortcutRow" key={id}>
    <span>{t(zh,en)}</span>
    <button data-shortcut={id} aria-label={t('修改快捷键 · ','Change shortcut · ')+t(zh,en)} aria-pressed={active}
     onClick={()=>{record(active?'':id);report('')}} onBlur={()=>{record('');report('')}}
     onKeyDown={e=>capture(e,id)}>
     {active?t('请按键…','Press keys…'):<kbd>{display(keys[id])}</kbd>}
    </button>
    {active&&error&&<small role="alert">{error}</small>}
   </div>
  })}</div>
 </section>
}
