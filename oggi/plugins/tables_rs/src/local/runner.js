const canvas=$('#trail'), ctx=canvas.getContext('2d'), courseData=JSON.parse(canvas.dataset.track);
const {speed,jump,course,finish}=courseData;
const ground=342, anchor=153;
let tick,launch,phase,passed,last,elapsed;
function state(next) {
  phase=next; canvas.dataset.phase=phase;
  $('#notice').textContent={ready:'准备出发',run:'送信途中',pause:'已暂停',lost:'碰到木栏了，再试一次吧',won:'信已送达'}[phase];
  $('#hold').disabled=!['run','pause'].includes(phase);
  $('#hold').textContent=phase==='pause'?'继续':'暂停';
  $('#go').textContent=phase==='run'?'跳跃':phase==='pause'?'继续':'出发';
  $('#letter').hidden=phase!=='won';
  $('#letter').style.whiteSpace='pre-wrap';
  elapsed=0;last=performance.now();
}
function reset(){tick=passed=0;launch=-100;state('ready');paint()}
function pause(){if(phase==='run')state('pause');else if(phase==='pause')state('run');paint()}
function action(){
  if(phase==='pause')return pause();
  if(phase!=='run'){reset();state('run')}
  else if(tick-launch>=jump.length-1)launch=tick;
}
function step(){
  tick++;
  const obstacle=course[passed];
  if(obstacle && tick>=obstacle.enter){
    if(launch<obstacle.first || launch>obstacle.last)return state('lost');
    if(tick>=obstacle.exit)passed++;
  }
  if(tick>=finish)state('won');
}
function rect(x,y,w,h,c){ctx.fillStyle=c;ctx.fillRect(x,y,w,h)}
function oval(x,y,rx,ry,c,r=0){
  ctx.beginPath();ctx.ellipse(x,y,rx,ry,r,0,2*Math.PI);ctx.fillStyle=c;ctx.fill()
}
function poly(points,color){
  ctx.beginPath();points.forEach(([x,y])=>ctx.lineTo(x,y));ctx.closePath();ctx.fillStyle=color;ctx.fill()
}
function text(s,x,y,size,color){ctx.font='bold '+size+'px system-ui';ctx.fillStyle=color;ctx.fillText(s,x,y)}
function dog(height){
  const step=tick*.33, body='#cb5c30', dark='#442e30', cream='#fff1d1';
  ctx.save();ctx.translate(anchor,ground-height-(height?0:Math.abs(Math.sin(step))*4));
  ctx.rotate(height?-.14*Math.cos((tick-launch)*Math.PI/48):0);
  oval(-32,-35,20,6,body,.45+.27*Math.sin(step));
  oval(-48,-43,7,5,cream,.45);
  for(let i=0;i<4;i++){
    const x=i<2?-15:16, a=height?(i<2?.8:-.8):.68*Math.sin(step+Math.PI*(i%2)+(i<2?0:1.8));
    ctx.save();ctx.translate(x,-22);ctx.rotate(a);rect(-4,0,9,19,i%2?body:'#94412c');oval(2,18,7,4,cream);ctx.restore();
  }
  oval(0,-30,31,17,body);oval(12,-24,16,10,cream);
  oval(24,-48,20,19,body);poly([[24,-59],[35,-77],[40,-54]],body);
  oval(36,-42,16,9,cream);oval(49,-46,5,4,dark);oval(31,-53,3,4,dark);
  oval(13,-52,8,15,dark,-.6+.1*Math.sin(step));
  rect(-18,-43,23,17,'#14565a');poly([[-18,-43],[5,-43],[-7,-33]],'#ffda88');
  ctx.restore()
}
function paint(){
  const offset=tick*speed, height=jump[tick-launch]||0;
  const sky=ctx.createLinearGradient(0,0,0,ground);sky.addColorStop(0,'#8cd1db');sky.addColorStop(1,'#ffedbb');
  rect(0,0,900,440,sky);oval(709,119,52,52,'#fff3b6');
  for(let i=0;i<3;i++){
    const x=((275+i*363-offset*.06)%1100+1100)%1100-90,y=75+i*31;
    oval(x,y,60,10,'#fff8dd');oval(x-12,y-10,26,17,'#fff8dd')
  }
  for(let i=-1;i<6;i++){
    const x=i*245-offset*.15%245;
    poly([[x-120,308],[x+80,136],[x+290,308]],'#73a5a1');
    poly([[x+35,175],[x+80,136],[x+133,179],[x+85,166],[x+64,183]],'#fff2cf')
  }
  for(let i=0;i<8;i++)oval(i*170-offset*.32%170,330,150,98+20*Math.sin(i),'#398474');
  rect(0,ground-9,900,115,'#aec75f');rect(0,ground,900,54,'#ebc482');rect(0,392,900,7,'#c59960');
  for(let i=0;i<18;i++)rect(i*59-offset%59,365+i%3*6,19,3,'#d8a969');
  const end=anchor+(finish-tick)*speed;
  if(end<960){rect(end,223,9,120,'#59413a');rect(end-20,219,73,44,'#b7352b');rect(end-10,233,49,5,'#ffdb9f')}
  for(const o of course){
    const x=anchor+(o.at-tick)*speed-o.w/2;
    if(x<-55||x>920)continue;
    rect(x,ground-o.h,o.w,o.h,'#804b32');rect(x+4,ground-o.h+3,o.w-8,o.h-6,'#c9783e');
    rect(x-3,ground-o.h,o.w+6,7,'#f6cd82');
  }
  oval(anchor,ground+4,36-height*.11,5,'#9e764970');dog(height);
  rect(30,25,840,7,'#ffffff88');rect(30,25,tick/finish*840,7,'#154f4e');
  text(passed+' / '+course.length+'  木栏',30,68,21,'#174443');
  if(phase!=='run'){
    rect(274,168,352,70,'#153b3de8');ctx.textAlign='center';
    text({ready:'点击出发',lost:'碰到木栏 · 点击重试',pause:'已暂停 · 点击继续',won:'送达！下方查看来信'}[phase],450,211,24,'#fff6d6');ctx.textAlign='start'
  }
}
function frame(now){
  if(phase==='run'){
    elapsed+=Math.min(100,Math.max(0,now-last));last=now;
    while(elapsed>=1000/60 && phase==='run'){elapsed-=1000/60;step()}
    paint()
  }
  requestAnimationFrame(frame)
}
$('#go').onclick=action; $('#hold').onclick=pause; $('#reset').onclick=reset;
canvas.onpointerdown=()=>{canvas.focus();action()};
document.addEventListener('keydown',e=>{
  if(e.code==='KeyP'&&!e.repeat)pause();
  if(['Space','ArrowUp'].includes(e.code)&&!(e.code==='Space'&&e.target.tagName==='BUTTON')){
    e.preventDefault();if(!e.repeat)action()
  }
});
document.addEventListener('visibilitychange',()=>{if(document.hidden&&phase==='run')pause()});
reset();requestAnimationFrame(frame)
