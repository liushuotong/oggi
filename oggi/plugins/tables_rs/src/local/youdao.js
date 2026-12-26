const lookup=document.createElement('a')
lookup.textContent='在有道词典查询 ↗';lookup.target='_blank';lookup.rel='noopener noreferrer'
$('#query').after(lookup)
function update(){
 const word=$('#query').value.trim()
 lookup.hidden=!word
 if(word)lookup.href='https://dict.youdao.com/result?word='+encodeURIComponent(word)+'&lang=en'
 else lookup.removeAttribute('href')
}
$('#query').addEventListener('input',update);update()
