const canvas=$('canvas'),ctx=canvas.getContext('2d'),img=$('img'),strokes=[]
let stroke
const point=e=>{const r=canvas.getBoundingClientRect();return [(e.clientX-r.left)*canvas.width/r.width,(e.clientY-r.top)*canvas.height/r.height]}
function render(){
 ctx.drawImage(img,0,0);ctx.lineCap=ctx.lineJoin='round';ctx.lineWidth=Math.max(2,canvas.width/260)
 for(const {color,pts} of strokes){ctx.strokeStyle=color;ctx.beginPath();ctx.moveTo(...pts[0]);for(const p of pts)ctx.lineTo(...p);ctx.stroke()}
}
function init(){canvas.width=img.naturalWidth;canvas.height=img.naturalHeight;render()}
if(img.complete&&img.naturalWidth)init();else img.onload=init
img.onerror=()=>canvas.replaceWith('无法解码图像')
canvas.onpointerdown=e=>{canvas.setPointerCapture(e.pointerId);stroke={color:$('input').value,pts:[point(e)]};strokes.push(stroke);render()}
canvas.onpointermove=e=>{if(stroke){stroke.pts.push(point(e));render()}}
canvas.onpointercancel=canvas.onpointerup=()=>stroke=null
$('#undo').onclick=()=>{strokes.pop();render()}
$('#reset').onclick=()=>{strokes.length=0;render()}
$('#save').onclick=()=>{const a=document.createElement('a');a.download='marked.png';a.href=canvas.toDataURL();a.click()}
