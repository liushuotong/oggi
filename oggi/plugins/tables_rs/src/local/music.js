function shuffleQueue(items,play,back){
 let deck=[],past=[],later=[],current
 function next(){
  if(!later.length&&!deck.length){
   deck=items.slice()
   for(let i=deck.length-1;i>0;i--){
    const j=Math.floor(Math.random()*(i+1))
    ;[deck[i],deck[j]]=[deck[j],deck[i]]
   }
   const end=deck.length-1
   if(end>0&&deck[end]===current)[deck[0],deck[end]]=[deck[end],deck[0]]
  }
  if(current!==undefined&&items.length>1){past.push(current);if(past.length>100)past.shift()}
  current=later.length?later.pop():deck.pop()
  back.disabled=!past.length
  play(current)
 }
 back.disabled=true
 back.onclick=()=>{
  if(!past.length)return
  later.push(current);current=past.pop();back.disabled=!past.length
  play(current)
 }
 return next
}
const player=$('audio'),nextLocal=$('#next'),caption=$('output')
let url,stopOnline=()=>{}
function release(){
 player.pause()
 if(url){URL.revokeObjectURL(url);url=null;player.removeAttribute('src');player.load()}
}
function local(song){
 stopOnline();release()
 const src=URL.createObjectURL(song)
 player.src=url=src
 caption.textContent=song.name
 player.play().catch(()=>{if(url===src)caption.textContent='无法播放 '+song.name+'，请检查文件或切换下一首。'})
}
$('#files').onchange=e=>{
 const songs=Array.from(e.target.files)
 if(!songs.length)return
 const next=shuffleQueue(songs,local,$('#back'))
 nextLocal.disabled=false
 nextLocal.onclick=player.onended=next
 next()
}
addEventListener('pagehide',release)
