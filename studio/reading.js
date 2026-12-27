'use strict';
(() => {
 let B,reader,thread,rail,ask,floating='',questions=[],active=-1,tick=0;
 const selection=()=>window.getSelection();
 function hide(){ask.hidden=true;floating=''}
 function quote(value){
  const input=document.getElementById('prompt');
  if(!input||input.disabled||!value?.trim())return;
  const draft=B.getText(),text=value.trim().split('\n').map(line=>'> '+line).join('\n')+'\n\n'+draft;
  if(text.length>input.maxLength){B.fail('Il passaggio è troppo lungo. Seleziona un testo più breve da citare.');return}
  selection()?.removeAllRanges();hide();B.setText(text);B.focus();
  input.setSelectionRange(text.length,text.length);input.scrollTop=input.scrollHeight;
 }
 function show(){
  hide();
  const sel=selection();
  if(!sel||sel.isCollapsed||!sel.rangeCount||document.querySelector('dialog[open]')||!thread.isConnected)return;
  const range=sel.getRangeAt(0),start=range.startContainer;
  const box=(start.nodeType===1?start:start.parentElement)?.closest('.answer');
  if(!box||!thread.contains(box)||!box.contains(range.endContainer)||box.closest('.writing'))return;
  const text=sel.toString().trim();if(!text)return;
  const rect=range.getBoundingClientRect(),frame=reader.getBoundingClientRect();
  if(rect.bottom<frame.top||rect.top>frame.bottom||rect.width<1)return;
  floating=text;ask.hidden=false;
  ask.style.left=Math.max(8,Math.min(innerWidth-ask.offsetWidth-8,rect.left+(rect.width-ask.offsetWidth)/2))+'px';
  ask.style.top=Math.max(frame.top+2,Math.min(frame.bottom-ask.offsetHeight-2,
    rect.top-frame.top>ask.offsetHeight+10?rect.top-ask.offsetHeight-7:rect.bottom+7))+'px';
 }
 function mark(){
  tick=0;if(!questions.length||!reader.isConnected)return;
  const top=reader.getBoundingClientRect().top+42;
  let i=questions.length-1;
  if(reader.scrollTop+reader.clientHeight<reader.scrollHeight-3){
   while(i>0&&questions[i].getBoundingClientRect().top>top)i--;
  }
  if(active===i)return;
  rail.children[active]?.removeAttribute('aria-current');active=i;
  rail.children[i]?.setAttribute('aria-current','location');
 }
 function jump(i){
  if(!questions.length)return;
  const node=questions[Math.max(0,Math.min(questions.length-1,i))];
  reader.scrollTop+=node.getBoundingClientRect().top-reader.getBoundingClientRect().top-12;
  if(!matchMedia('(prefers-reduced-motion: reduce)').matches)
   node.querySelector('.userText')?.animate([{boxShadow:'0 0 0 2px var(--tint)'},{boxShadow:'0 0 0 2px transparent'}],{duration:680});
 }
 function index(){
  hide();questions=[...thread.querySelectorAll('.message.user')];active=-1;rail.replaceChildren();
  rail.hidden=questions.length<3;
  if(!rail.hidden)questions.forEach((node,i)=>{
   const label=(node.querySelector('.userText')?.textContent||'Allegato').replace(/\s+/g,' ').slice(0,108);
   const item=document.createElement('button'),hint=document.createElement('span');
   item.type='button';item.setAttribute('aria-label','Domanda '+(i+1)+' · '+label);
   hint.textContent=label;item.append(hint);item.onclick=()=>jump(i);rail.append(item);
  });
  if(!tick)tick=requestAnimationFrame(mark);
 }
 function init(bridge){
  B=bridge;reader=document.getElementById('reader');thread=document.getElementById('thread');
  rail=document.createElement('nav');rail.id='turnMap';rail.hidden=true;
  rail.setAttribute('aria-label','Domande in questa chat');reader.after(rail);
  ask=document.createElement('button');ask.id='askSelection';ask.hidden=true;
  ask.type='button';ask.append(B.icon('quote'),'Chiedi a Strata');
  ask.onpointerdown=e=>e.preventDefault();ask.onclick=()=>quote(floating);
  document.getElementById('main').append(ask);
  reader.addEventListener('scroll',()=>{hide();if(!tick)tick=requestAnimationFrame(mark)},{passive:true});
  document.addEventListener('selectionchange',show);
  window.addEventListener('resize',hide);
  document.addEventListener('keydown',e=>{
   if(e.defaultPrevented||!reader.isConnected||document.querySelector('dialog[open]')||e.isComposing)return;
   if(e.key==='Escape'&&!ask.hidden){hide();selection()?.removeAllRanges();e.preventDefault();return}
   if(!e.altKey||e.ctrlKey||e.metaKey||!['ArrowUp','ArrowDown'].includes(e.key)||!questions.length||
     e.target.closest('input,textarea,[contenteditable],#strataCanvas')||reader.closest('[inert]'))return;
   e.preventDefault();mark();jump(active+(e.key==='ArrowDown'?1:-1));
  },true);
 }
 function reset(){hide();questions=[];rail.replaceChildren();rail.hidden=true}
 window.StrataReading={init,quote,index,reset};
})();
