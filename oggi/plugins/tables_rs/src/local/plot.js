const svg=$('svg'), initial=svg.cloneNode(true), note=$('#detail');
let drag=null;
const ns=svg.namespaceURI;
function position(label,x,y){
  const a=label.getBBox();
  x=Math.max(12,Math.min(x,1028-a.width));y=Math.max(58,Math.min(475,y));
  label.setAttribute('x',x);label.setAttribute('y',y);
  const id=label.dataset.point, circle=svg.querySelector('circle[data-point="'+id+'"]');
  let line=svg.querySelector('path[data-point="'+id+'"]');
  if(!line){
    line=document.createElementNS(ns,'path');
    line.dataset.point=id;line.setAttribute('stroke','#92a7ad');line.setAttribute('fill','none');
    label.before(line);
  }
  line.setAttribute('d','M'+circle.getAttribute('cx')+' '+circle.getAttribute('cy')+' L'+x+' '+(y-5));
}
svg.onpointerdown=e=>{
  if(!e.target.matches('text[data-point]'))return;
  const label=e.target;
  const p=new DOMPoint(e.clientX,e.clientY).matrixTransform(svg.getScreenCTM().inverse());
  drag={label,dx:p.x-Number(label.getAttribute('x')),dy:p.y-Number(label.getAttribute('y')),ptr:e.pointerId};
  label.setPointerCapture(e.pointerId);e.preventDefault();
};
svg.onpointermove=e=>{
  if(!drag||e.pointerId!==drag.ptr)return;
  const p=new DOMPoint(e.clientX,e.clientY).matrixTransform(svg.getScreenCTM().inverse());
  position(drag.label,p.x-drag.dx,p.y-drag.dy);
};
svg.onlostpointercapture=svg.onpointerup=svg.onpointercancel=e=>{if(drag && drag.ptr===e.pointerId)drag=null};
svg.onclick=e=>{
  if(!e.target.matches('circle'))return;
  const c=e.target,id=c.dataset.point;
  note.textContent=c.querySelector('title').textContent;
  const label=svg.querySelector('text[data-point="'+id+'"]');
  if(label){
    label.remove();svg.querySelector('path[data-point="'+id+'"]')?.remove();return;
  }
  const el=document.createElementNS(ns,'text');
  el.textContent=c.dataset.name || note.textContent;
  el.dataset.point=id;el.setAttribute('font-size',13);c.after(el);
  position(el,Number(c.getAttribute('cx'))+6,Number(c.getAttribute('cy'))-15);
};
$('#restore').onclick=()=>{drag=null;svg.replaceChildren(...initial.cloneNode(true).childNodes);note.textContent='已还原原始标注'};
$('#save').onclick=()=>{
  const copy=svg.cloneNode(true);
  for(const node of copy.querySelectorAll('[data-point]')){node.removeAttribute('data-point');node.removeAttribute('data-name')}
  const url=URL.createObjectURL(new Blob([new XMLSerializer().serializeToString(copy)],{type:'image/svg+xml'}));
  const a=document.createElement('a');a.href=url;a.download='plot.svg';a.click();setTimeout(()=>URL.revokeObjectURL(url),30000)
};
