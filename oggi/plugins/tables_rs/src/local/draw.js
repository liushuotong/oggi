const all=Array.from($('select').options,x=>x.textContent),pick=$('#pick'),show=$('output')
let pool=all.slice(),timer
const index=()=>Math.floor(Math.random()*pool.length)
pick.onclick=()=>{
 if(!timer){timer=setInterval(()=>show.textContent=pool[index()],60);pick.textContent='停止';return}
 clearInterval(timer);timer=null
 const li=document.createElement('li')
 li.textContent=show.textContent=pool.splice(index(),1)[0]
 $('ol').append(li);pick.disabled=!pool.length;pick.textContent=pool.length?'继续':'已抽完'
}
$('#reset').onclick=()=>{clearInterval(timer);timer=null;pool=all.slice();pick.disabled=false;pick.textContent='开始';show.textContent='准备抽选';$('ol').replaceChildren()}
