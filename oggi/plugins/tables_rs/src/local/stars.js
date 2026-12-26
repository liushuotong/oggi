const board=$('#board'),order=JSON.parse(board.dataset.order),buttons=[],stars=new Set(),seen=new Set(),flags=new Set()
board.style.cssText="display:grid;grid-template-columns:repeat(9,1fr);gap:4px;max-width:480px;background:#10293b;padding:14px;border-radius:16px"
let done=false,mark=false
function nearby(i){return order.filter(j=>j!==i&&Math.abs(i%9-j%9)<=1&&Math.abs(Math.floor(i/9)-Math.floor(j/9))<=1)}
function openTile(i){
 if(seen.has(i)||flags.has(i)||done)return
 if(!stars.size)order.filter(j=>j!==i&&!nearby(i).includes(j)).slice(0,10).forEach(j=>stars.add(j))
 if(stars.has(i)){done=true;stars.forEach(j=>{buttons[j].textContent='✦';buttons[j].style.color='#ffd675'});$('#status').textContent='遇到星点，重新试试。';return}
 seen.add(i)
 const n=nearby(i).filter(j=>stars.has(j)).length
 buttons[i].style.background='#e3f1eb';buttons[i].style.color=['#073747','#2871a2','#157751','#b0512c'][Math.min(n,3)]
 buttons[i].textContent=n||'·'
 if(seen.size===71){done=true;$('#status').textContent='探测完成，所有安全格都已揭开！';return}
 if(!n)nearby(i).forEach(openTile)
}
function flag(i){
 if(done||seen.has(i))return
 if(flags.has(i))flags.delete(i);else if(flags.size<10)flags.add(i)
 buttons[i].textContent=flags.has(i)?'⚑':''
}
function update(){if(!done)$('#status').textContent='已揭开 '+seen.size+' / 71　已标记 '+flags.size+' / 10'}
for(let i=0;i<81;i++){
 const el=document.createElement('button')
 el.style.cssText='aspect-ratio:1;padding:0;min-width:0;font-size:clamp(13px,3vw,20px);font-weight:bold;border-radius:5px'
 el.setAttribute('aria-label','格子 '+(i+1))
 el.onclick=()=>{if(mark)flag(i);else openTile(i);update()}
 el.oncontextmenu=e=>{e.preventDefault();flag(i);update()}
 buttons.push(el);board.append(el)
}
$('#flag').onclick=()=>{mark=!mark;$('#flag').textContent=mark?'切换到揭开':'标记模式'}
$('#again').onclick=()=>location.reload()
update()
