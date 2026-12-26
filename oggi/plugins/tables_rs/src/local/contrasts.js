'use strict';
const $=id=>document.getElementById(id);
const [alpha,effect,initial,data]=JSON.parse($('data').textContent);
const names=['上调','下调','未达阈值','缺失'],colors=['#ba4b29','#2167ac','#869b9f'];
const groups=new Map();
for(const [group,id,fc,p] of data){
  if(!groups.has(group))groups.set(group,[]);
  groups.get(group).push({id,fc,p});
}
const keys=Array.from(groups.keys()).sort();
for(const key of keys)$('group').add(new Option(key,key));
$('total').textContent=keys.length+' 个对比组 · '+data.length+' 条记录';
let current=[], counts=[], page=0, valid=false;
const category=(r,a,e)=>r.fc===null||r.p===null?3:r.p>a||Math.abs(r.fc)<e||r.fc===0?2:r.fc<0?1:0;
function row(parent,values){
  const tr=parent.insertRow();
  for(const value of values){
    const td=tr.insertCell();
    if(value instanceof Node)td.append(value);
    else td.textContent=value??'NA';
  }
  return tr;
}
function download(name,body,type){
  const a=document.createElement('a');
  a.href=URL.createObjectURL(new Blob([body],{type}));
  a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(a.href),3000);
}
function tsv(name,lines){
  const field=x=>{
    const s=String(x??'NA');
    return /["\t\n\r]/.test(s)?'"'+s.replaceAll('"','""')+'"':s;
  };
  download(name,lines.map(line=>line.map(field).join('\t')).join('\n')+'\n','text/tab-separated-values;charset=utf-8');
}
$('summary').onclick=()=>tsv('counts.tsv',[['contrast','up','down','other','missing'],...counts]);
$('tsv').onclick=()=>tsv('results.tsv',[['contrast','id','log2FoldChange','padj','category'],...current.map(r=>[$('group').value,r.id,r.fc,r.p,names[r.cat]])]);
$('svg').onclick=()=>download('volcano.svg',new XMLSerializer().serializeToString($('plot')),'image/svg+xml');
function table(){
  const pages=Math.max(1,Math.ceil(current.length/50));
  $('rows').replaceChildren();
  for(const r of current.slice(page*50,page*50+50)){
    row($('rows'),[r.id,r.fc,r.p,names[r.cat]]);
  }
  $('page').textContent=(page+1)+' / '+pages;
  $('n').textContent='筛选结果 · '+current.length+' 条';
  $('prev').disabled=page===0;$('next').disabled=page+1>=pages;
}
$('prev').onclick=()=>{page--;table()};
$('next').onclick=()=>{page++;table()};
function draw(all,a,e){
  const plot=$('plot');
  plot.replaceChildren();
  function add(tag,attrs,text){
    const el=document.createElementNS(plot.namespaceURI,tag);
    for(const [k,v] of Object.entries(attrs))el.setAttribute(k,v);
    if(text!==undefined)el.textContent=text;
    plot.append(el);return el;
  }
  const label=(x,y,text,anchor='middle')=>add('text',{x,y,'text-anchor':anchor,'font-size':13,fill:'#365760','font-family':'system-ui'},text);
  let xmax=Math.max(e,1), floor=1, zeros=false;
  for(const r of all)if(r.cat!==3){
    xmax=Math.max(xmax,Math.abs(r.fc));
    if(r.p===0)zeros=true;else floor=Math.min(floor,r.p);
  }
  const zero=Math.max(2,1-Math.log10(floor));
  const ymax=Math.max(1,a?-Math.log10(a):0,zeros?zero:-Math.log10(floor));
  const x=f=>350+f/xmax*280, y=p=>350-(p?-Math.log10(p):zero)/ymax*284;
  const short=n=>Number(n.toPrecision(4));
  add('rect',{width:660,height:408,fill:'white'});
  const title=$('group').value+' · padj ≤ '+a+' · |log₂FC| ≥ '+e;
  add('title',{},title);
  label(12,21,title.slice(0,78),'start');
  label(12,48,'−log₁₀(padj)','start'); label(350,400,'log₂FC');
  for(let i=0;i<=4;i++){
    const yy=350-71*i;
    add('line',{x1:70,x2:630,y1:yy,y2:yy,stroke:'#dde6e6'});
    label(60,yy+4,short(ymax*i/4),'end');
    label(70+i*140,372,short(xmax*((i-2)/2)));
  }
  const guide={stroke:'#55777d','stroke-dasharray':'5 5'};
  for(const pos of new Set([x(-e),x(e)]))add('line',{x1:pos,x2:pos,y1:66,y2:350,...guide});
  if(a>0)add('line',{x1:70,x2:630,y1:y(a),y2:y(a),...guide});
  const points=document.createDocumentFragment();
  let shown=0;
  for(const r of current){
    if(r.cat===3)continue;
    shown++;
    const el=document.createElementNS(plot.namespaceURI,'circle');
    el.setAttribute('cx',x(r.fc));el.setAttribute('cy',y(r.p));
    el.setAttribute('r',current.length>3000?2:4);
    el.setAttribute('fill',colors[r.cat]);el.setAttribute('opacity',0.78);
    const tip=document.createElementNS(plot.namespaceURI,'title');
    tip.textContent=r.id+' · log₂FC '+r.fc+' · padj '+r.p+' · '+names[r.cat];
    el.append(tip);points.append(el);
  }
  plot.append(points);
  if(!shown)label(350,205,'当前筛选没有可绘制的记录');
  $('info').textContent=shown+' 个点 · 点击查看记录';
  $('note').textContent='缺失值仅列入表格。'+(zeros?'校正 P 值为 0 的点显示在高度 '+short(zero)+'，导出表保留 0。':'');
  $('svg').disabled=!shown;
}
$('plot').onclick=ev=>{if(ev.target.localName==='circle')$('info').textContent=ev.target.textContent};
function filter(){
  if(!valid)return;
  const all=groups.get($('group').value),cat=Number($('cat').value),q=$('q').value.toLowerCase();
  current=all.filter(r=>(cat===-1||cat===r.cat)&&r.id.toLowerCase().includes(q));
  const order=$('sort').value;
  current.sort((u,v)=>order==='id'?u.id.localeCompare(v.id):order==='fc'?
    Math.abs(v.fc??0)-Math.abs(u.fc??0)||Number(u.fc===null)-Number(v.fc===null):(u.p??2)-(v.p??2));
  page=0;table();draw(all,$('p').valueAsNumber,$('fc').valueAsNumber);
  $('tsv').disabled=current.length===0;
  for(const btn of $('groups').querySelectorAll('button'))btn.classList.toggle('active',btn.textContent===$('group').value);
}
function update(){
  valid=$('p').validity.valid&&$('fc').validity.valid;
  $('err').textContent=valid?'':'校正 P 值需在 0 至 1 之间，绝对变化需在 0 至 10¹⁰⁰ 之间。';
  for(const el of document.querySelectorAll('.grid,main>section:last-child'))el.style.display=valid?'':'none';
  if(!valid)return;
  const a=$('p').valueAsNumber,e=$('fc').valueAsNumber;
  $('groups').replaceChildren();counts=[];
  for(const key of keys){
    const bins=[0,0,0,0];
    for(const r of groups.get(key)){
      r.cat=category(r,a,e);
      bins[r.cat]++;
    }
    const totals=a===alpha&&e===effect?initial[key]:bins;
    counts.push([key,...totals]);
    const btn=document.createElement('button');
    btn.textContent=key;
    btn.onclick=()=>{$('group').value=key;filter()};
    row($('groups'),[btn,...totals]);
  }
  filter();
}
function reset(){
  $('p').value=alpha;$('fc').value=effect;$('group').selectedIndex=0;
  $('cat').selectedIndex=0;$('q').value='';$('sort').selectedIndex=0;update();
}
$('reset').onclick=reset;
for(const key of ['group','cat','sort','q'])$(key).oninput=filter;
for(const key of ['p','fc'])$(key).oninput=update;
reset();
