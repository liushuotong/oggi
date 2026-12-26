{
const image=$('#chart'),picker=$('#figure'),status=$('#notice'),png=$('#png')
function size(){
  const scale=Number($('#scale').value)
  return [image.naturalWidth*scale,image.naturalHeight*scale]
}
function refresh(){
  const [w,h]=size()
  png.disabled=!w||!h||Math.max(w,h)>16384||w*h>24000000
  status.textContent='PNG 尺寸 '+w+' × '+h+' 像素'+(png.disabled?'。尺寸超限，请降低倍率或下载 SVG。':'。打印时可选择横向或纵向。')
}
function choose(){
  const option=picker.selectedOptions[0]
  png.disabled=$('#printChart').disabled=true
  status.textContent='正在载入'
  image.alt=option.text
  image.src=$('#vector').href=option.value
  $('#vector').download=option.dataset.file
}
image.onload=()=>{$('#printChart').disabled=false;refresh()}
image.onerror=()=>{status.textContent='无法预览，可下载原始 SVG。'}
picker.onchange=choose
$('#scale').onchange=()=>{if(image.complete&&image.naturalWidth)refresh()}
$('#printChart').onclick=()=>window.print()
png.onclick=()=>{
  if(png.disabled)return
  const canvas=document.createElement('canvas')
  const name=$('#vector').download.replace(/\.svg$/,'.png')
  const [w,h]=size()
  canvas.width=w;canvas.height=h
  try{
    const ctx=canvas.getContext('2d')
    ctx.fillStyle='white';ctx.fillRect(0,0,w,h)
    ctx.drawImage(image,0,0,w,h)
    canvas.toBlob(blob=>{
      if(!blob){status.textContent='导出失败，请降低倍率。';return}
      const link=document.createElement('a')
      link.download=name;link.href=URL.createObjectURL(blob);link.click()
      setTimeout(()=>URL.revokeObjectURL(link.href),5000)
    },'image/png')
  }catch{status.textContent='浏览器无法导出，请下载原始 SVG。'}
}
choose()
}
