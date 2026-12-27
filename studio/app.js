'use strict';
(() => {
const $ = id => document.getElementById(id);
const paths = {
 bell:'M18 8a6 6 0 0 0-12 0c0 6-2.5 6-2.5 9h17C20.5 14 18 14 18 8M10 21h4',
 settings:'M3 6h3m5 0h10M6 4v4h5V4zM3 17h10m5 0h3m-8-2v4h5v-4z',
 quote:'M10 6H5a2 2 0 0 0-2 2v5h5q0 4-4 5m17-12h-5a2 2 0 0 0-2 2v5h5q0 4-4 5',
 pin:'M8 3h8l-1 7 4 4v1H5v-1l4-4zM12 15v6',
 branch:'M6 3v12a4 4 0 1 0 4 4M6 9c5 0 12 0 12-6m-4 4 4-4 3 4',
 panel:'M5 4h14q2 0 2 2v12q0 2-2 2H5q-2 0-2-2V6q0-2 2-2M9 4v16',
 squarePen:'M12 4H6a3 3 0 0 0-3 3v11a3 3 0 0 0 3 3h11a3 3 0 0 0 3-3v-6M17 3a2.83 2.83 0 0 1 4 4L11 17l-5 1 1-5z',
 search:'M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 1 1 15 0M16 16l5 5',
 grid:'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z',
 external:'M6 18 18 6M6 6h12v12',down:'m6 9 6 6 6-6',
 keyboard:'M4 5h16q2 0 2 2v10q0 2-2 2H4q-2 0-2-2V7q0-2 2-2M6 9h.1m3.9 0h.1m3.9 0h.1m3.9 0h.1M6 12h.1m3.9 0h.1m3.9 0h.1m3.9 0h.1M8 15h8',
 sun:'M17 12a5 5 0 1 1-10 0 5 5 0 1 1 10 0M12 2v2m0 16v2M2 12h2m16 0h2M4.93 4.93l1.42 1.42m11.3 11.3 1.42 1.42M4.93 19.07l1.42-1.42m11.3-11.3 1.42-1.42',
 moon:'M20.8 13.3A9 9 0 0 1 10.7 3.2 9 9 0 1 0 20.8 13.3Z',
 more:'M5 12h.1M12 12h.1M19 12h.1',alert:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M12 8v5m0 3v.1',
 refresh:'M3 10a9 9 0 0 1 15.4-4.4L21 8M21 3v5h-5M21 14a9 9 0 0 1-15.4 4.4L3 16M3 21v-5h5',
 arrowDown:'M12 4v16m-7-7 7 7 7-7',arrowUp:'M12 20V4m-7 7 7-7 7 7',close:'M6 6l12 12M6 18 18 6',
 clip:'m20 11-8.3 8.3a5.7 5.7 0 1 1-8-8L13 2a4 4 0 0 1 5.7 5.7l-9.2 9.2a2.2 2.2 0 0 1-3.1-3.1l8.4-8.4',
 globe:'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M2 12h20M12 2c5.5 5.5 5.5 14.5 0 20C6.5 16.5 6.5 7.5 12 2Z',
 brain:'M12 5a3 3 0 0 0-6-.2A4 4 0 0 0 4 12a4 4 0 0 0 2.5 6.5A2.8 2.8 0 0 0 12 18V5a3 3 0 0 1 6-.2A4 4 0 0 1 20 12a4 4 0 0 1-2.5 6.5A2.8 2.8 0 0 1 12 18M6 5q0 3 2 3M4 12h2a2 2 0 0 1 2 2m10-9q0 3-2 3m4 4h-2a2 2 0 0 0-2 2',
 stop:'M7 5h10a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2Z',
 feather:'m3 21 12-12M6 18v-6l8-8a4.25 4.25 0 0 1 6 6l-3 3h-5l2 2-3 3Z',
 bulb:'M9 18h6m-5 3h4M8 15c0-3-3-3-3-7a7 7 0 0 1 14 0c0 4-3 4-3 7Z',
 code:'m7 6-6 6 6 6M17 6l6 6-6 6M14 4l-4 16',
 chart:'M4 4v16h16M8 15v-4m5 4V5m5 10V8',
 download:'M4 15v4q0 2 2 2h12q2 0 2-2v-4M12 3v12m-5-5 5 5 5-5',
 upload:'M4 15v4q0 2 2 2h12q2 0 2-2v-4M12 16V3m-5 5 5-5 5 5',
 trash:'M3 6h18M9 6V3h6v3M5 6l1 14q0 1 1 1h10q1 0 1-1l1-14M10 10v7m4-7v7',
 copy:'M10 8h9q2 0 2 2v9q0 2-2 2h-9q-2 0-2-2v-9q0-2 2-2M15 5V4q0-2-2-2H5Q3 2 3 4v9q0 2 2 2h.5',
 file:'M6 2h8l5 5v13q0 2-2 2H6q-2 0-2-2V4q0-2 2-2M14 2v6h5M8 12h7m-7 4h7',
 check:'m4 12 5 5L20 6'
};
function icon(name){
 const ns='http://www.w3.org/2000/svg',svg=document.createElementNS(ns,'svg'),path=document.createElementNS(ns,'path');
 for(const [k,v] of Object.entries({viewBox:'0 0 24 24',fill:name==='stop'?'currentColor':'none',stroke:'currentColor','stroke-width':name==='more'?3.2:1.75,'stroke-linecap':'round','stroke-linejoin':'round','aria-hidden':'true'}))svg.setAttribute(k,v);
 path.setAttribute('d',paths[name]||paths.alert);svg.append(path);return svg;
}
function el(tag,cls='',value=''){const node=document.createElement(tag);if(cls)node.className=cls;if(value)node.textContent=value;return node}
function button(label,symbol,action,cls='icon'){
 const b=el('button',cls);b.type='button';b.setAttribute('aria-label',label);b.title=label;b.append(icon(symbol));if(cls!=='icon')b.append(label);b.onclick=action;return b;
}
document.querySelectorAll('[data-icon]').forEach(n=>n.append(icon(n.dataset.icon)));
const prompt=$('prompt'),reader=$('reader'),mobile=matchMedia('(max-width:780px)');
const labels={none:'Disattivato',low:'Basso',medium:'Medio',high:'Alto',xhigh:'Molto alto'};
let me=null,chats=[],chat=null,stream=null,starting=false,follow=true,effort='',files=[],edit=false;
let pop,anchor,target,toastTimer,view=0,ended=false,readingState=false,offline=false,hydrated=false,selecting=false;
const cache=new Map(),sessionPrefix='strata.studio.';
function session(key,value){
 try{if(value===undefined)return sessionStorage.getItem(sessionPrefix+key);
 if(value===null)sessionStorage.removeItem(sessionPrefix+key);else sessionStorage.setItem(sessionPrefix+key,value)}catch{}
}
function clearSession(){try{Object.keys(sessionStorage).filter(k=>k.startsWith(sessionPrefix)).forEach(k=>sessionStorage.removeItem(k))}catch{}}
function key(){return me.user.user_id+'.'+(chat?.id||'new')}
function draft(){
 if(me&&!ended){session(key(),prompt.value||null);session(key()+'.mode',edit?'edit':null);cache.set(key(),{files,edit})}
}
function restore(){
 const state=cache.get(key());files=state?.files||[];edit=state?.edit??(session(key()+'.mode')==='edit'&&!!chat?.messages.length);
 $('editText').textContent=chat?.messages.at(-2)?.files?.length?'Modifica · riallega i file da conservare':'Modifica dell’ultimo messaggio';
 prompt.value=session(key())||'';updateFiles();sizing();
}
function notify(text){clearTimeout(toastTimer);$('toast').textContent=text;$('toast').hidden=false;toastTimer=setTimeout(()=>$('toast').hidden=true,3100)}
function fail(error){if(ended)return;$('failureText').textContent=error.message||error;$('failure').hidden=false}
function expire(){
 if(ended)return;ended=true;cancelSync();detach();uncertain.clear();window.StrataReport?.close();window.StrataReading?.reset();
 clearTimeout(filterTimer);++filterVersion;chats=[];target=null;
 for(const module of modules)module?.reset?.();
 document.querySelectorAll('dialog[open]').forEach(n=>n.close());clearSession();cache.clear();me=chat=stream=null;files=[];closePop();$('dialog').close();
 $('dialogText').textContent='';$('titleInput').value='';$('toast').textContent='';
 document.title='ChatNess';$('app').replaceChildren();$('toast').hidden=true;
 const panel=el('section','expired'),a=el('a','','Accedi di nuovo');a.href='/chat/';
 panel.append(el('h1','','Sessione scaduta'),el('p','','Per continuare, accedi di nuovo a Strata.'),a);document.body.append(panel);a.focus();
}
async function request(path,method='GET',body,signal){
 const headers={'X-Strata-Chat':'1'};if(me)headers['X-Strata-User']=String(me.user.user_id);
 const multipart=body instanceof FormData;
 if(body&&!multipart)headers['Content-Type']='application/json';
 let r;
 try{r=await fetch('/chat-api'+path,{method,headers,signal,credentials:'same-origin',cache:'no-store',redirect:'error',body:multipart?body:JSON.stringify(body)})}
 catch(e){if(signal?.aborted)throw e;throw Error('Connessione interrotta. Verifica la rete e riprova.')}
 if(r.status===401||ended){expire();throw Error('Sessione scaduta.')}
 if(!r.ok){
  const payload=await r.json().catch(()=>({}));const message=payload?.error?.message||payload?.error||'Richiesta non riuscita. Riprova.';
  if(r.status===403&&/identit|account.*cambiat|sessione/i.test(message))expire();
  const error=Error(message);error.status=r.status;throw error;
 }
 if(multipart)return r;
 return r.status===204?{}:r.json();
}
function path(id){return '/chats/'+encodeURIComponent(id)}
function uuid(){
 if(crypto.randomUUID)return crypto.randomUUID();
 const b=crypto.getRandomValues(new Uint8Array(16));b[6]=(b[6]&15)|64;b[8]=(b[8]&63)|128;
 return [...b].map((n,i)=>([4,6,8,10].includes(i)?'-':'')+n.toString(16).padStart(2,'0')).join('');
}
function draw(){
 const canvas=$('landscape'),ctx=canvas.getContext('2d'),light=document.documentElement.dataset.theme==='light';
 const w=560,h=129;ctx.setTransform(2,0,0,2,0,0);ctx.clearRect(0,0,w,h);
 // Each path is one contour of the same folded surface. Keep both edges transparent.
 const grad=ctx.createLinearGradient(0,0,w,0);
 const colors=light?['#32896500','#448756','#508e30','#288260','#32896500']:['#7cccb900','#7fcbad','#c5f78f','#71c790','#7cccb900'];
 [0,.24,.52,.76,1].forEach((p,i)=>grad.addColorStop(p,colors[i]));
 ctx.strokeStyle=grad;ctx.lineWidth=.85;
 const bell=(x,c,s)=>Math.exp(-((x-c)**2)/(s*s));
 for(let j=0;j<39;j++){
  const t=j/38;ctx.beginPath();
  for(let x=0;x<=w;x+=2){
   const y=86+24*t+6*Math.sin(x/54+3*t)
    -(28-15*t)*bell(x,146+52*t,52+12*t)
    -(72-50*t)*bell(x,255+76*t,55+25*t)
    -(41-16*t)*bell(x,365+38*t,46+18*t)
    +10*Math.sin(x/25+4*t)*bell(x,292,146);
   if(x===0)ctx.moveTo(x,y);else ctx.lineTo(x,y);
  }
  ctx.globalAlpha=.91-.64*t;ctx.stroke();
 }
 ctx.globalAlpha=1;
}
function theme(value){
 document.documentElement.dataset.theme=value;
 const dark=value==='dark',label='Attiva tema '+(dark?'chiaro':'scuro');
 $('theme').replaceChildren(icon(dark?'sun':'moon'));$('theme').title=label;$('theme').setAttribute('aria-label',label);draw();
 try{localStorage.setItem('strata.chat.theme',value)}catch{}
}
let initial='dark';try{if(localStorage.getItem('strata.chat.theme')==='light')initial='light'}catch{}
theme(initial);$('theme').onclick=()=>theme(document.documentElement.dataset.theme==='dark'?'light':'dark');
function syncDrawer(open=false){
 const app=$('app');app.classList.toggle('open',mobile.matches&&open);if(mobile.matches)app.classList.remove('collapsed');
 $('shade').hidden=!mobile.matches||!open;$('main').inert=mobile.matches&&open;
 $('drawerToggle').setAttribute('aria-expanded',String(mobile.matches?open:!app.classList.contains('collapsed')));
}
function openDrawer(){ $('app').classList.remove('collapsed');syncDrawer(true);if(mobile.matches)$('closeNav').focus() }
function closeDrawer(){if(!mobile.matches)$('app').classList.add('collapsed');syncDrawer();$('drawerToggle').focus()}
$('closeNav').onclick=$('shade').onclick=closeDrawer;$('drawerToggle').onclick=openDrawer;
mobile.onchange=()=>{syncDrawer();if(me)status()};syncDrawer();
function closePop(focus=false){
 if(!pop)return;pop.hidden=true;anchor.setAttribute('aria-expanded','false');if(focus)anchor.focus();pop=anchor=null;
}
function popup(id,source){
 if(id==='options')$('pinLabel').textContent=pinned.has(target.id)?'Rimuovi da In evidenza':'Metti in evidenza';
 const old=anchor;closePop();if(old===source)return;
 pop=$(id);anchor=source;anchor.setAttribute('aria-expanded','true');pop.hidden=false;
 const rect=source.getBoundingClientRect(),width=pop.offsetWidth,height=pop.offsetHeight;
 pop.style.left=Math.max(12,Math.min(innerWidth-width-12,rect.left))+'px';
 pop.style.top=Math.max(12,Math.min(innerHeight-height-12,rect.bottom+height+15<=innerHeight?rect.bottom+7:rect.top-height-7))+'px';
 pop.querySelector('button:not([hidden]):enabled')?.focus({preventScroll:true});
}
document.addEventListener('pointerdown',e=>{if(pop&&!pop.contains(e.target)&&!anchor.contains(e.target))closePop()});
window.addEventListener('resize',()=>{closePop();sizing()});
function status(){
 const m=me.model,t=me.tools,name=me.user.display_name||me.user.username;
 $('name').textContent=name;$('role').textContent=me.user.role==='admin'?'Amministratore':'Utente';
 $('avatar').textContent=name.trim().split(/\s+/).slice(0,2).map(p=>p[0]).join('').toUpperCase();
 $('preview').hidden=!me.preview;$('modelName').textContent=mobile.matches?m.name?.split(' · ')[0]||'Modello':m.name||'Modello';
 $('modelTitle').textContent=m.name||'Modello attivo';$('modelDetail').textContent=m.detail||(m.ready?'Pronto':'Non disponibile');
 $('capacity').textContent=m.total!=null&&m.free!=null?'Slot liberi · '+m.free+' su '+m.total:'';
 $('stateDot').classList.toggle('ok',m.ready&&!offline&&m.free!==0);
 $('model').title=$('modelDetail').textContent;
 $('notice').hidden=!connectionNote&&!offline&&m.ready&&m.free!==0;
 $('noticeText').textContent=connectionNote||(offline?'Il router non risponde. Aggiorna lo stato per riprovare.':m.detail||(m.free===0?'Tutti gli slot sono occupati.':'Il modello non è disponibile.'));
 $('searchInfo').hidden=!t.web;
 $('openWorkspace').hidden=!t.workspace||!window.StrataWorkspace;
 $('pickFiles').hidden=!t.extensions?.length;
 $('attachments').querySelector('details').hidden=$('pickFiles').hidden;
 $('attach').hidden=$('pickFiles').hidden&&$('openWorkspace').hidden;
 $('limits').textContent='Fino a '+t.max_files+' file, '+(t.max_bytes/1048576).toLocaleString('it-IT')+' MiB in totale'+(t.video?', oppure un video fino a '+(t.max_video_bytes/1048576)+' MiB.':'.');
 $('personalMenu').hidden=!window.StrataPersonal||!(t.personal_context||t.automations);
 $('formats').textContent=(t.extensions||[]).join(', ').toUpperCase();$('files').accept=(t.extensions||[]).map(s=>'.'+s).join(',');
 const options=m.efforts||[];if(!options.includes(effort))effort=options.includes('medium')?'medium':options[0]||'';
 $('effort').hidden=!effort;$('effortLabel').textContent=labels[effort]||effort;
 $('effort').title='Ragionamento · '+$('effortLabel').textContent;$('effort').setAttribute('aria-label',$('effort').title);
 controls();
}
async function refresh(){
 if(readingState||ended)return;readingState=true;
 try{
  const data=await bounded('/me');if(me&&me.user.user_id!==data.user.user_id){expire();return}
  if(!me&&session('owner')!==String(data.user.user_id)){clearSession();session('owner',String(data.user.user_id))}
  me=data;offline=false;status();if(!hydrated){
   window.StrataPersonal?.refresh();
   await listing();const id=session(me.user.user_id+'.active');
   await select(chats.find(c=>c.id===id)?.id||chats.find(c=>c.running)?.id||null,false)
  }
 }catch(e){if(!ended){offline=true;if(me)status();else{$('notice').hidden=false;$('noticeText').textContent=e.message;$('modelName').textContent='Connessione assente'}}}
 finally{readingState=false}
}
$('refresh').onclick=$('refreshModel').onclick=()=>{closePop();refresh()};
$('model').onclick=()=>me?popup('modelPanel',$('model')):refresh();
function researchDuration(seconds){
 const min=Math.floor(seconds/60),sec=seconds%60;
 return [min&&min+' min',sec&&sec+' s'].filter(Boolean).join(' ');
}
$('effort').onclick=()=>{
 $('efforts').replaceChildren(el('h2','','Ragionamento'));
 const budgets=me.tools.research_budgets;
 $('efforts').classList.toggle('ws-budgets',!!budgets);
 if(budgets)$('efforts').append(el('p','ws-effort-note','Tempo massimo di ricerca per livello'));
 for(const value of me.model.efforts){
  const b=button(labels[value]||value,value===effort?'check':'brain',()=>{effort=value;closePop(true);status()},value===effort?'selected':'option');
  const limit=budgets?.[value];
  if(limit&&[limit.quick,limit.deep].every(n=>Number.isSafeInteger(n)&&n>0)){
   const label=el('span','',labels[value]||value);
   label.append(el('small','','Rapida '+researchDuration(limit.quick)+' · Approfondita '+researchDuration(limit.deep)));
   b.lastChild.replaceWith(label);
  }
  $('efforts').append(b);
 }
 popup('efforts',$('effort'));
};
$('personalMenu').onclick=()=>{closePop();if(mobile.matches)closeDrawer();window.StrataPersonal?.open(me?.tools.personal_context?'context':'automations')};
$('attach').onclick=()=>popup('attachments',$('attach'));
$('openWorkspace').onclick=()=>{closePop(true);window.StrataWorkspace?.open()};
$('pickFiles').onclick=()=>{closePop(true);$('files').click()};
$('dismiss').onclick=()=>$('failure').hidden=true;
function fileTag(name){const node=el('div','file');node.append(icon('file'),el('span','',name));node.title=name;return node}
function updateFiles(){
 $('filesList').replaceChildren(...files.map((f,i)=>{
  const tag=fileTag(f.name);tag.append(el('small','',Math.ceil(f.size/1024)+' kB · pronto'),button('Rimuovi '+f.name,'close',()=>{files.splice(i,1);draft();updateFiles();prompt.focus()}));return tag;
 }));controls();
}
function addFiles(incoming){
 if(!me?.tools.extensions?.length||prompt.disabled||!incoming.length)return;const t=me.tools,next=[...files,...incoming];
 const video=next.some(f=>t.video_extensions?.includes(f.name.split('.').at(-1).toLowerCase())&&!f.type.startsWith('audio/'));
 if(next.length>(video?1:t.max_files)||next.reduce((n,f)=>n+f.size,0)>(video?t.max_video_bytes:t.max_bytes)){fail($('limits').textContent);return}
 const bad=next.find(f=>!t.extensions.includes(f.name.split('.').pop().toLowerCase())||!f.size);
 if(bad){fail('File vuoto o non supportato: '+bad.name+'. Formati ammessi: '+$('formats').textContent);return}
 $('failure').hidden=true;files=next;draft();updateFiles();prompt.focus();
}
$('files').onchange=e=>{addFiles([...e.target.files]);e.target.value=''};
$('composer').ondragover=e=>e.preventDefault();$('composer').ondrop=e=>{e.preventDefault();addFiles([...e.dataTransfer.files])};
prompt.onpaste=e=>{if(e.clipboardData.files.length){e.preventDefault();addFiles([...e.clipboardData.files])}};
let pinned=new Set(),documents=new Set(),matches=new Set(),filterTimer,filterVersion=0,searching=false;
async function filterHistory(){
 const version=++filterVersion,query=$('search').value.trim();
 try{
  const result=await bounded('/library',query?'POST':'GET',query?{query}:undefined);
  if(version!==filterVersion||ended)return;
  pinned=new Set(result.pinned);documents=new Set(result.documents);matches=new Set(result.matches);
 }catch(e){if(version===filterVersion&&query)fail(e)}
 if(version===filterVersion&&!ended){searching=false;history()}
}
function history(){
 // Do not expose selectable rows before restoring the active chat.
 if(ended||!hydrated)return;const list=$('history'),q=$('search').value.toLocaleLowerCase().trim(),now=new Date();
 const rows=chats.filter(c=>c.title.toLocaleLowerCase().includes(q)||matches.has(c.id));
 if(!q)rows.sort((a,b)=>Number(pinned.has(b.id))-Number(pinned.has(a.id)));
 const hasDocument=documents.has(chat?.id),item=chats.find(c=>c.id===chat?.id);
 $('openCanvas').classList.toggle('hasDoc',hasDocument);
 if(hasDocument&&item){chat.title=item.title;document.title=item.title+' · ChatNess'}
 $('welcome').querySelector('h1').textContent=hasDocument?chat.title:'Da dove iniziamo?';
 $('resumeDocument').hidden=!hasDocument;list.replaceChildren();
 let previous='';
 if(!rows.length)list.append(el('h2','group',q?'Risultati':'Cronologia'),el('p','',searching?'Ricerca in corso…':q?'Nessun risultato in chat e documenti.':'Le tue chat appariranno qui.'));
 for(const c of rows){
  const date=new Date(c.updated_at),days=Math.round((new Date(now).setHours(0,0,0,0)-date.setHours(0,0,0,0))/86400000);
  const group=q?'Risultati':pinned.has(c.id)?'In evidenza':days<=0?'Oggi':days===1?'Ieri':days<7?'Ultimi 7 giorni':days<30?'Ultimi 30 giorni':'Precedenti';
  if(group!==previous){list.append(el('h2','group',group));previous=group}
  const current=c.id===chat?.id,row=el('div','row'+(current?' active':'')),b=el('button','entry');
  if(c.running){const mark=el('i','live-turn');mark.setAttribute('aria-label','In corso');b.append(mark)}
  else if(documents.has(c.id))b.append(icon('file'));
  b.append(el('span','',c.title));b.title=(c.running?'In corso · ':'')+c.title;if(current)b.setAttribute('aria-current','page');
  b.onclick=()=>select(c.id);const menu=button('Opzioni per '+c.title,'more',()=>{target=c;popup('options',menu)});
  row.append(b,menu);list.append(row);
 }
}
$('search').oninput=()=>{
 clearTimeout(filterTimer);++filterVersion;matches.clear();searching=!!$('search').value.trim();history();
 if(searching)filterTimer=setTimeout(filterHistory,210);
};
let listVersion=0;
async function listing(){
 const version=++listVersion,data=await bounded('/chats');
 if(version!==listVersion||ended)return;
 chats=data.chats;history();await filterHistory();
}
$('pin').onclick=async()=>{
 const id=target.id,flag=!pinned.has(id);closePop(true);
 try{await request(path(id)+'/pin','POST',{pinned:flag});await filterHistory();notify(flag?'Chat in evidenza':'Chat rimossa da In evidenza')}
 catch(e){fail(e)}
};
async function branch(turn){
 if(!chat||starting||selecting)return;
 const id=chat.id;
 try{
  if(!await StrataCanvas.close()||chat?.id!==id)return;
  const fork=await request(path(id)+'/fork','POST',{turn});
  $('search').value='';await listing();if(chat?.id===id)await select(fork.id);
 }catch(e){fail(e)}
}
function current(c){
 hydrated=true;chat=c;session(me.user.user_id+'.active',c?.id||null);$('chatMenu').hidden=!c;
 document.title=(c?c.title+' · ':'')+'ChatNess';$('failure').hidden=true;follow=true;
 restore();history();render();watchChat();
}
async function select(id,focus=true){
 if(!me||starting||ended)return;
 closePop();if(mobile.matches)syncDrawer();const v=++view;selecting=true;controls();
 try{
 if(!await StrataCanvas.close()){if(v===view){selecting=false;controls()}return}
 if(v!==view||ended)return;
 StrataSources.close();window.StrataLab?.reset();window.StrataWorkspace?.reset();window.StrataInteractive?.reset();window.StrataVideo?.reset();
 const c=id?(stream?.chat.id===id?stream.chat:await bounded(path(id))):null;
 if(v!==view||ended)return;selecting=false;current(c);if(focus&&!mobile.matches)prompt.focus({preventScroll:true});
 }catch(e){if(v===view&&!ended){selecting=false;if(!hydrated){offline=true;status()}controls();fail(e)}}
}
function fresh(){if(!me)return;$('search').value='';$('search').oninput();select(null)}
$('newChat').onclick=$('quickNew').onclick=fresh;
$('chatMenu').onclick=()=>{target=chat;popup('options',$('chatMenu'))};
function busy(){return chat?.messages.at(-1)?.status==='streaming'}
function controls(){
 if(ended)return;const running=busy()||!!(stream&&stream.chat.id===chat?.id);
 prompt.disabled=!me||!hydrated||selecting||starting;
 for(const n of document.querySelectorAll('#suggestions button,#attach,#effort,#cancelEdit,#newChat,#quickNew,#openCanvas,#resumeDocument'))n.disabled=prompt.disabled;$('send').hidden=running;$('stop').hidden=!running;
 $('send').disabled=prompt.disabled||uncertain.has(chat?.id)||!me.model.ready||offline||(!prompt.value.trim()&&!files.length);
 $('editing').hidden=!edit;$('remaining').hidden=prompt.value.length<30000;
 $('remaining').textContent=String(32000-prompt.value.length);StrataComposer.sync();
}
function sizing(){if(ended)return;prompt.style.height='auto';prompt.style.height=(prompt.scrollHeight+1)+'px';controls()}
prompt.oninput=()=>{draft();sizing()};
document.querySelectorAll('[data-example]').forEach(b=>b.onclick=()=>{prompt.setRangeText(b.dataset.example,prompt.selectionStart,prompt.selectionEnd,'end');prompt.focus();prompt.oninput()});
function scroll(){if(follow&&!ended)reader.scrollTop=reader.scrollHeight}
reader.onscroll=()=>{follow=reader.scrollHeight-reader.scrollTop-reader.clientHeight<60;$('bottom').hidden=follow};
$('bottom').onclick=()=>{follow=true;scroll()};
function safeLink(raw){
 try{const url=new URL(raw);if(['http:','https:'].includes(url.protocol)&&!url.username&&!url.password)return url.href}catch{}
 return null;
}
async function copy(text){
 try{
  if(navigator.clipboard&&isSecureContext)await navigator.clipboard.writeText(text);
  else{const tmp=el('textarea','copybox');tmp.value=text;(document.querySelector('dialog:modal')||document.body).append(tmp);tmp.select();const ok=document.execCommand('copy');tmp.remove();if(!ok)throw Error()}
  notify('Copiato negli appunti');
 }catch{notify('Copia non disponibile. Seleziona il testo e copialo manualmente.')}
}
function markdown(node,text,streaming=false){
 if(!text){node.replaceChildren();return}
 try{
 // The temporary Markdown completion is for display only. Never persist it.
 if(streaming&&window.StrataRemend&&text.length<64000){
  try{text=StrataRemend(text,{linkMode:'text-only',htmlTags:false})}catch{}
 }
 const rich=window.StrataRichText?.parse(text);
 const clean=DOMPurify.sanitize(rich?.html??marked.parse(text,{gfm:true,breaks:true}),{RETURN_DOM_FRAGMENT:true,
  ALLOWED_TAGS:['p','br','strong','em','del','s','code','pre','blockquote','ul','ol','li','a','h1','h2','h3','h4','h5','h6','table','thead','tbody','th','tr','td','hr','b','i','sup','sub','kbd'],
  ALLOWED_ATTR:['href','title','class','start'],ALLOW_DATA_ATTR:false,ALLOW_ARIA_ATTR:false});
 for(const a of clean.querySelectorAll('a')){
  const href=safeLink(a.getAttribute('href'));if(!href){a.replaceWith(...a.childNodes);continue}
  a.href=href;a.rel='noopener noreferrer nofollow';a.target='_blank';a.title=href;
 }
 for(const pre of clean.querySelectorAll('pre')){
  const box=el('div','codebox'),head=el('div','codehead'),lang=pre.querySelector('code')?.className.match(/^language-([a-z0-9+.#_-]{1,30})$/i)?.[1];
  head.append(el('span','',lang||'Codice'),button('Copia codice','copy',()=>copy(pre.textContent),'copyCode'));
  pre.replaceWith(box);box.append(head,pre);pre.tabIndex=0;
 }
 for(const table of clean.querySelectorAll('table')){
  // Keep short alphanumeric identifiers legible without forcing prose to stay on one line.
  for(const cell of table.querySelectorAll('th,td')){
   const id=cell.textContent.trim();
   if(/^(?=[A-Za-z0-9._-]{5,16}$)(?=.*[a-z])(?=.*[0-9])[a-z0-9][a-z0-9._-]+$/i.test(id))cell.dataset.shortId='';
  }
  const wrap=el('div','tablewrap');wrap.tabIndex=0;table.replaceWith(wrap);wrap.append(table);
 }
 for(const item of clean.querySelectorAll('[class]:not(div):not(button)'))item.removeAttribute('class');
 rich?.enhance(clean,streaming);node.replaceChildren(clean);
 }catch{node.textContent=text}
}
function paint(node,m){
 const answer=node.querySelector('.answer');
 // Preserve the reader's position within wide code snippets and tables.
 const x=[...answer.querySelectorAll('pre,.tablewrap')].map(e=>e.scrollLeft);
 markdown(answer,m.content,m.status==='streaming');
 if(x.some(Boolean))answer.querySelectorAll('pre,.tablewrap').forEach((e,i)=>{if(x[i])e.scrollLeft=x[i]});
 node.classList.toggle('writing',m.status==='streaming');
 window.StrataInteractive?.paint(node,m,chat?.id);
 if(m.status!=='streaming'&&m.plain!==true){
  if(!node.querySelector('.si-plot'))window.StrataCharts?.enhance(answer,m);
  window.StrataLab?.enhance(answer,m);
 }
 window.StrataWorkspace?.paint(node,m,chat?.id);
 window.StrataVideo?.paint(node,m,chat?.id);
 if(!StrataSources.enhance(node,m,node.dataset.turnId)){
 const events=node.querySelector('.events');events.replaceChildren();
 for(const ev of m.events||[]){
  if(ev.kind==='workspace'||ev.kind==='rich'||ev.video)continue;
  const link=safeLink(ev.url),line=el('div','event'),label=el(link?'a':'span','',ev.label);
  if(link){label.href=link;label.target='_blank';label.rel='noopener noreferrer nofollow';label.title=link}
  line.append(icon(({search:'globe',tool:'code',result:'external',file:'file',queue:'refresh'})[ev.kind]||'check'),label);events.append(line);
 }
 }
 const reason=node.querySelector('.reason');reason.hidden=!m.reasoning;
 const body=reason.querySelector('p');
 if(body.textContent!==(m.reasoning||'')){
  const tail=body.scrollTop+body.clientHeight>=body.scrollHeight-28;
  body.textContent=m.reasoning||'';
  if(tail&&reason.open)body.scrollTop=body.scrollHeight;
 }
 reason.querySelector('.reason-name').textContent=m.status==='streaming'&&!m.content?'Ragionamento in corso':'Ragionamento';
 reason.querySelector('.reason-size').hidden=(m.reasoning||'').length<300;

 const s=node.querySelector('.status');s.className='status '+m.status;
 s.textContent=m.error||(m.status==='streaming'?(m.content?'Risposta in corso…':m.reasoning?'Ragionamento in corso…':'In attesa della risposta…'):m.status==='stopped'?'Risposta interrotta':m.status==='error'?'Generazione non riuscita':'');
 s.hidden=!s.textContent;s.classList.toggle('pending',m.status==='streaming');
}
function clarify(node,m,previous){
 const info=m.clarification;
 if(!info||!previous||!Array.isArray(info.choices))return;
 const form=el('form','clarify'),group=el('fieldset'),heading=el('legend','',info.question);
 group.append(heading);form.append(group);
 const choices=info.choices.slice(0,3),inputs=[];
 let selected=null;
 const custom=el('input','clarify-text');custom.type='text';custom.maxLength=280;
 custom.placeholder=choices.length?'Oppure scrivi un’altra risposta':'Scrivi la tua risposta';
 custom.setAttribute('aria-label','Risposta libera');custom.autocomplete='off';
 const bar=el('div','clarify-bar'),ok=el('button','clarify-ok','Conferma');
 ok.type='submit';ok.disabled=true;
 const hide=el('button','clarify-hide','Ignora');hide.type='button';
 hide.onclick=()=>{form.hidden=true;prompt.focus()};
 const ready=()=>{ok.disabled=!selected&&!custom.value.trim()};
 for(const item of choices){
  const row=el('label','clarify-choice'),radio=el('input');
  radio.type='radio';radio.name='answer';radio.value=item;
  radio.onchange=()=>{selected=item;custom.value='';ready()};
  inputs.push(radio);row.append(radio,el('span','',item));group.append(row);
 }
 custom.oninput=()=>{selected=null;for(const opt of inputs)opt.checked=false;ready()};
 group.append(custom);bar.append(hide,ok);form.append(bar);
 form.onsubmit=async e=>{
  e.preventDefault();
  const value=selected||custom.value.trim();
  if(!value||chat?.messages.at(-1)!==m||busy()||stream||starting||prompt.disabled)return;
  const text=info.replace&&previous.content.includes(info.replace)
    ?previous.content.replace(info.replace,()=>value)
    :previous.content.slice(0,2500)+'\nPrecisazione: '+value;
  if(prompt.value.trim()||files.length||edit){fail('Conserva o invia la bozza prima di confermare la scelta.');return}
  ok.disabled=true;prompt.value=text;prompt.oninput();await send('send');ready();
 };
 node.append(form);
}


function render(tailOnly=false){
 if(ended)return;const messages=chat?.messages||[],empty=!messages.length;
 $('main').classList.toggle('start',empty);$('welcome').hidden=!empty;reader.hidden=empty;
  $('bottom').hidden=empty||follow;
 const thread=$('thread'),top=reader.scrollTop;
 const start=tailOnly&&thread.childElementCount===messages.length?Math.max(0,messages.length-2):0;
 while(thread.childElementCount>start)thread.lastChild.remove();
 for(let i=start;i<messages.length;i++){
  const m=messages[i];
  const node=el('article','message '+m.role),tasks=el('div','tasks'),user=m.role==='user';
  node.dataset.turnId=chat.id+':'+i;node.setAttribute('aria-label',user?'Tu':'Strata');
  if(user){
   const row=el('div','fileRow');for(const file of m.files||[])row.append(fileTag(file));
   node.append(row);if(m.content)node.append(el('div','userText',m.content));
   if(i===messages.length-2&&!busy())tasks.append(button('Modifica messaggio','squarePen',()=>beginEdit(m)));
  }else{
   const author=el('div','author'),logo=el('img');logo.src='/chat/logo.svg';logo.alt='';author.append(logo,'Strata');
   const reason=el('details','reason'),summary=el('summary'),body=el('p');
   const reasonKey=key()+'.reason.'+i;
   const size=el('button','reason-size');size.type='button';
   const expand=full=>{
    reason.classList.toggle('reason-full',full);size.textContent=full?'Riduci':'Espandi tutto';
    size.setAttribute('aria-expanded',String(full));
   };
   const save=()=>session(reasonKey,reason.open?(reason.classList.contains('reason-full')?'full':'open'):null);
   const saved=session(reasonKey);reason.open=!!saved;expand(saved==='full');
   reason.ontoggle=()=>{if(reason.isConnected)save()};
   size.onclick=()=>{expand(!reason.classList.contains('reason-full'));save();if(!reason.classList.contains('reason-full'))summary.scrollIntoView({block:'nearest'})};
   summary.append(icon('brain'),el('span','reason-name','Ragionamento'),el('span','reason-hint'),icon('down'));
   body.tabIndex=0;reason.append(summary,body,size);
   const state=el('div','status');state.setAttribute('role','status');
   node.append(author,el('div','events'),reason,el('div','answer'),state);paint(node,m);
  }
  if(m.content&&m.status!=='streaming')tasks.append(button('Copia messaggio','copy',()=>copy(m.content)));
  if(!user&&m.content&&m.status!=='streaming'){
   if(m.clarification&&i===messages.length-1)clarify(node,m,messages[i-1]);
   if(!m.clarification&&m.research&&m.status==='done'&&window.StrataReport){
    const show=button('Apri rapporto','file',()=>StrataReport.open({message:m,title:chat.title,markdown,icon,opener:show}),'read-report');
    tasks.prepend(show);
   }
   tasks.append(button('Cita nella risposta','quote',()=>window.StrataReading?.quote(m.content)),
                button('Apri nell’area di scrittura','feather',()=>openCanvas(m.content)),
                button('Continua in una nuova chat','branch',()=>branch(Math.floor(i/2))));
  }
  if(!user&&!m.clarification&&i===messages.length-1&&!busy())tasks.append(button(m.status==='error'?'Riprova':'Rigenera risposta','refresh',()=>send('retry'),m.status==='error'?'again':'icon'));
  if(tasks.childElementCount)node.append(tasks);$('thread').append(node);
 }
 window.StrataReading?.index();sizing();if(tailOnly&&!follow)reader.scrollTop=top;else scroll();
}
function beginEdit(m){
 if(!edit){cache.set(key()+'.before',{value:prompt.value,files});session(key()+'.before',prompt.value||null)}
 edit=true;prompt.value=m.content;files=[];$('editText').textContent=m.files?.length?'Modifica · riallega i file da conservare':'Modifica dell’ultimo messaggio';
 updateFiles();draft();sizing();prompt.focus();
}
$('cancelEdit').onclick=()=>{
 const state=cache.get(key()+'.before');prompt.value=state?.value??session(key()+'.before')??'';files=state?.files||[];edit=false;cache.delete(key()+'.before');session(key()+'.before',null);updateFiles();draft();sizing();prompt.focus();
};
// The POST belongs to the server once accepted. Only /stop cancels generation.
// Losing the local reader always falls back to snapshots, never a second send.
let pending=null,syncTimer,syncRead,syncAgain=false,syncDelay=0,connectionNote='';
const uncertain=new Map();
function abortable(operation,signal){
 // A suspended webview may never settle a fetch even after abort().
 return Promise.race([operation,new Promise((_,reject)=>{
  const cancel=()=>reject(Error('Connessione interrotta.'));
  if(signal.aborted)cancel();else signal.addEventListener('abort',cancel,{once:true});
 })]);
}
async function bounded(url,method='GET',body,controller=new AbortController()){
 const timer=setTimeout(()=>controller.abort(),12000);
 try{return await abortable(request(url,method,body,controller.signal),controller.signal)}
 catch(e){if(controller.signal.aborted)throw Error('Connessione lenta. Riprova tra poco.');throw e}
 finally{clearTimeout(timer)}
}
function note(text=''){
 if(ended||connectionNote===text)return;
 connectionNote=text;if(me)status();
}
function cancelSync(){
 clearTimeout(syncTimer);syncAgain=false;
 if(syncRead){syncRead.cancelled=true;syncRead.abort()}
}
function detach(){
 const run=stream||pending;if(!run)return;
 run.controller.abort();run.source?.cancel().catch(()=>{});
}
function watchChat(){
 cancelSync();note();
 if(uncertain.has(chat?.id)||busy()&&stream?.chat!==chat)scheduleSync(0);
}
function scheduleSync(delay=1500){
 if(ended||document.hidden||!chat||starting||stream?.chat===chat)return;
 if(syncRead){syncAgain=true;return}
 clearTimeout(syncTimer);syncTimer=setTimeout(syncChat,delay);
}
function clearSent(submission){
 if(submission.retry||submission.chat!==chat||prompt.value!==submission.value||files!==submission.files||edit!==submission.edit)return;
 const before=edit?cache.get(key()+'.before'):null;
 prompt.value=before?.value??(edit?session(key()+'.before'):null)??'';
 files=before?.files||[];edit=false;cache.delete(key()+'.before');session(key()+'.before',null);draft();updateFiles();
}
function sameInteractiveReply(local,saved){
 // A terminal stream record can already have painted a working control. The
 // history response adds routing metadata and removes the event envelope.
 // Preserve the actual DOM node (focus, selection and pointer capture) only
 // for the same completed request with identical visible content.
 const a=local.messages.at(-1),b=saved.messages.at(-1);
 if(local.messages.length!==saved.messages.length||!a?.request_id||a.request_id!==b?.request_id||
    a.status!=='done'||b.status!=='done'||!a.events?.some(e=>e.kind==='rich')||
    a.clarification||b.clarification||a.error||b.error)return false;
 const u=local.messages.at(-2),v=saved.messages.at(-2);
 if(!u||!v||u.content!==v.content||JSON.stringify(u.files||[])!==JSON.stringify(v.files||[]))return false;
 const visible=({web,auto_web,presentation_hint,presentation_action,...m})=>
  JSON.stringify(Object.keys(m).sort().map(k=>[k,k==='events'?m.events.map(({type,...event})=>event):m[k]]));
 return visible(a)===visible(b);
}
async function syncChat(){
 if(syncRead||ended||document.hidden||!chat||starting||stream?.chat===chat)return;
 const c=chat,controller=syncRead=new AbortController(),submission=uncertain.get(c.id);
 let again=false,delay=1500;
 try{
  const saved=await bounded(path(c.id),'GET',undefined,controller);
  if(ended||controller.signal.aborted||chat!==c||stream?.chat===c||saved.id!==c.id)return;
  syncDelay=0;
  const last=saved.messages.at(-1),old=c.messages.at(-1);
  if(submission){
   const accepted=last?.request_id===submission.id||(!last?.request_id&&
    (saved.messages.length>submission.count||last?.status==='streaming')&&saved.messages.at(-2)?.content===submission.text);
   if(!accepted&&++submission.misses<4){again=true;return}
   uncertain.delete(c.id);
   if(accepted)clearSent(submission);
   else fail('Invio non confermato. Controlla la cronologia prima di riprovare. La bozza è conservata.');
   controls();
  }
  again=last?.status==='streaming';
  const sameTurn=old?.status==='streaming'&&again&&c.messages.length===saved.messages.length&&
   (!old.request_id||!last.request_id||old.request_id===last.request_id);
  if(sameTurn){
   // A saved checkpoint can trail the last NDJSON delta by a second.
   if(old.content.startsWith(last.content))last.content=old.content;
   if(old.reasoning?.startsWith(last.reasoning||''))last.reasoning=old.reasoning;
   if(old.events?.length>last.events?.length)last.events=old.events;
  }
  note();
  const changed=JSON.stringify(old)!==JSON.stringify(last)||saved.messages.length!==c.messages.length||submission;
  if(c.title!==saved.title){c.title=saved.title;document.title=c.title+' · ChatNess'}
  if(changed){
   if(!submission&&sameInteractiveReply(c,saved)){
    Object.assign(old,last);
    c.updated_at=saved.updated_at;
   }else if(sameTurn){
    c.messages[c.messages.length-1]=last;paint($('thread').lastChild,last);scroll();
   }else{
    chat=saved;render(old?.status==='streaming'&&saved.messages.length===c.messages.length);
   }
  }
  if(submission||!again&&changed){listing().catch(()=>{});refresh()}
 }catch(e){
  if(ended||chat!==c||controller.cancelled)return;
  if(e.status===404||e.status===403){uncertain.delete(c.id);note();fail(e);controls();return}
  if(controller.signal.aborted&&syncAgain)return;
  again=true;delay=syncDelay=Math.min(12000,syncDelay?syncDelay*2:1500);
  note('Connessione interrotta. Riprovo a sincronizzare la chat…');
 }finally{
  syncRead=null;
  if(syncAgain){syncAgain=false;scheduleSync(0)}
  else if(again)scheduleSync(delay);
 }
}
function setStream(run,event){
 if(run.controller.signal.aborted||stream!==run)return;
 const m=run.chat.messages.at(-1);
 switch(event.type){
  case 'delta':m.content+=event.text;break;
  case 'reasoning':m.reasoning=(m.reasoning||'')+event.text;break;
  case 'event':m.events.push(event);break;
  case 'error':m.error=event.error;break;
  case 'done':m.status=event.status;if(event.plain===true)m.plain=true;run.done=true;break;
 }
 if(!run.timer)run.timer=setTimeout(()=>{
  run.timer=null;if(!ended&&chat===run.chat&&stream===run){paint($('thread').lastChild,m);scroll()}
 },65);
}
async function consume(response,run){
 const source=run.source=response.body.getReader(),decoder=new TextDecoder();let data='';
 try{
  for(;;){
   const {value,done}=await source.read();if(run.controller.signal.aborted)return;run.activity=Date.now();data+=decoder.decode(value,{stream:!done});
   const lines=data.split('\n');data=done?'':lines.pop();
   for(const line of lines)if(line.trim())setStream(run,JSON.parse(line));
   if(done||run.done)break;
  }
  if(!run.done)throw Error('Flusso interrotto. Verifica la risposta salvata prima di riprovare.');
 }finally{source.releaseLock();run.source=null}
}
async function ensureChat(){
 if(chat)return;
 const oldKey=key(),c=await bounded('/chats','POST',{});chat=c;
 session(oldKey,null);session(oldKey+'.mode',null);cache.delete(oldKey);draft();session(me.user.user_id+'.active',c.id);
 $('chatMenu').hidden=false;chats.unshift(c);history();
}
async function openCanvas(text){
 if(!me||prompt.disabled||ended)return;
 try{
  if(!chat){
   starting=true;controls();
   try{await ensureChat()}finally{starting=false;controls()}
  }
  await StrataCanvas.open(text);
 }catch(e){fail(e)}
}
$('resumeDocument').onclick=$('openCanvas').onclick=()=>openCanvas();
let promptWidth=0;
new ResizeObserver(([entry])=>{
 const width=entry.contentRect.width;
 if(width&&width!==promptWidth&&!ended){promptWidth=width;requestAnimationFrame(sizing)}
}).observe(prompt);
async function send(mode){
 if(!me||prompt.disabled||starting||ended||busy()||uncertain.has(chat?.id))return;
 if(stream){fail('C’è già una risposta in corso. Apri la chat attiva per interromperla.');return}
 if(!me.model.ready||offline){fail('Modello non disponibile. Aggiorna lo stato del router.');return}
 const retry=mode==='retry',last=chat?.messages.at(-2),text=retry?last?.content:prompt.value.trim();
 if(!retry&&!text&&!files.length)return;
 const options=retry?chat.messages.at(-1):StrataComposer.getOptions();
 const lab=!!me.tools.workspace&&/^\/lab(?:\s|$)/.test(text||'');
 if(lab&&text==='/lab'){fail('Scrivi dopo /lab cosa vuoi creare o modificare.');prompt.focus();return}
 const research=!!options.research,style=options.style||'auto',useWeb=!retry&&!!me.tools.web&&!research;
 if(!retry&&research&&(!text||[...text].length>500)){fail('Per la ricerca scrivi una domanda tra 1 e 500 caratteri o disattiva la ricerca.');return}
 $('failure').hidden=true;cancelSync();note();starting=true;++view;controls();closePop();
 let run,accepted=false,issue,deadline;
 try{
  await ensureChat();
  const id=chat.id,form=new FormData();
  form.set('mode',mode);form.set('text',text||'');form.set('web',useWeb?'auto':'0');form.set('research',research&&!retry?'1':'0');form.set('style',style);form.set('request_id',uuid());
  if(effort)form.set('effort',effort);if(!retry)for(const file of files)form.append('files',file);
  run=pending={chat,controller:new AbortController(),activity:Date.now(),id:form.get('request_id'),text,retry,value:prompt.value,files,edit,count:chat.messages.length,misses:0};
  deadline=setTimeout(()=>run.controller.abort(),90000);
  const signal=run.controller.signal;
  const response=await abortable(request(path(id)+'/send','POST',form,signal),signal);
  clearTimeout(deadline);pending=null;if(ended)return;accepted=true;
  const user=retry?last:{role:'user',status:'done',content:text,files:files.map(f=>f.name)};
  if(mode!=='send')chat.messages.splice(-2);
  chat.messages.push(user,{role:'assistant',content:'',status:'streaming',events:[],research,style,request_id:run.id});
  clearSent(run);
  starting=false;stream=run;follow=true;$('stop').disabled=false;render();
  if(!mobile.matches&&document.activeElement===document.body&&!document.hidden)prompt.focus({preventScroll:true});
  listing().catch(()=>{});await consume(response,run);
 }catch(e){issue=e}
 finally{
  clearTimeout(deadline);starting=false;
  if(run){clearTimeout(run.timer);if(stream===run)stream=null;if(pending===run)pending=null}
  if(!ended){
   if(run&&!accepted&&(!issue?.status||issue.status>=500)){
    uncertain.set(run.chat.id,run);
    note('Verifico se il messaggio è arrivato…');
   }else if(!accepted&&issue)fail(issue);
   if(run&&chat===run.chat){
    if(accepted&&!run.done&&!offline)note('Recupero la risposta salvata…');
    if(run.done)render(true);
    if(accepted||uncertain.has(chat.id)||issue?.status===409)scheduleSync(0);
   }
   controls();if(!run||run.done||chat!==run.chat){listing().catch(()=>{});refresh()}
  }
 }
}
$('composer').onsubmit=e=>{e.preventDefault();send(edit?'edit':'send')};
$('stop').onclick=async()=>{
 if(!chat)return;$('stop').disabled=true;
 const c=chat;try{await bounded(path(c.id)+'/stop','POST',{});if(chat===c){notify('Interruzione richiesta');if(stream?.chat===c)detach();else scheduleSync(0)}}
 catch(e){fail(e)}finally{if(!ended)$('stop').disabled=false}
};
prompt.onkeydown=e=>{
 if(e.defaultPrevented)return;
 if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing&&!e.altKey&&!e.ctrlKey&&!e.metaKey){
  if(matchMedia('(pointer:coarse)').matches)return;e.preventDefault();if(!$('send').disabled)$('composer').requestSubmit();
 }
};
setInterval(()=>{
 if(!document.hidden&&stream&&Date.now()-stream.activity>20000)detach();
},3000);
setInterval(()=>{if(!document.hidden)refresh()},15000);
setInterval(()=>{if(!document.hidden&&me&&!busy()&&!stream&&['loading','busy'].includes(me.model.state))refresh()},3000);
function resume(){
 if(ended||document.hidden)return;
 refresh();
 if(stream||pending)detach();
 if(!chat)note();
 else if(!starting&&!selecting){
  if(syncRead?.signal.aborted)syncAgain=true;
  else scheduleSync(0);
 }
}
document.addEventListener('visibilitychange',()=>{if(document.hidden)cancelSync();else resume()});
window.addEventListener('pageshow',e=>{if(e.persisted)resume()});
window.addEventListener('online',resume);
navigator.connection?.addEventListener?.('change',resume);
window.addEventListener('offline',()=>{
 if(ended)return;
 cancelSync();detach();offline=true;
 if(me)note('Sei offline. La chat si aggiornerà al ritorno della rete.');
});
function showDialog(kind){
 const item=target,removing=kind==='delete',renaming=kind==='rename',help=kind==='help';
 closePop(true);
 $('dialogTitle').textContent=removing?'Eliminare questa chat?':renaming?'Rinomina chat':'Scorciatoie da tastiera';
 $('dialogText').textContent=removing?'«'+item.title+'» verrà eliminata insieme a messaggi, documento e versioni salvate.':renaming?'Scegli un titolo per ritrovarla nella cronologia.':'Usa ⌘ al posto di Ctrl su Mac.';
 const input=$('titleInput');input.hidden=!renaming;input.required=renaming;input.value=renaming?item.title:'';
 $('keys').hidden=!help;$('cancel').hidden=help;$('confirm').textContent=removing?'Elimina':renaming?'Salva':'Chiudi';
 $('confirm').classList.toggle('danger',removing);
 $('dialogForm').onsubmit=async e=>{
  e.preventDefault();if(renaming&&!input.value.trim()){input.focus();return}
  $('dialog').close();if(help)return;
  try{
   if(removing){
    if(item.id===chat?.id){if(!await StrataCanvas.close())return;StrataSources.close();window.StrataLab?.reset();window.StrataWorkspace?.reset();window.StrataInteractive?.reset();window.StrataVideo?.reset()}
    await request(path(item.id),'DELETE');const storageKey=me.user.user_id+'.'+item.id;
    session(storageKey,null);session(storageKey+'.mode',null);session(storageKey+'.before',null);session('canvas.'+JSON.stringify([me.user.user_id,item.id]),null);cache.delete(storageKey);cache.delete(storageKey+'.before');
    uncertain.delete(item.id);if(chat?.id===item.id)current(null);notify('Chat eliminata');
   }else{
    const title=input.value.trim();await request(path(item.id),'PATCH',{title});
    if(chat?.id===item.id){chat.title=title;document.title=title+' · ChatNess'}
    notify('Titolo salvato');
   }
   await listing();
  }catch(e){if(mobile.matches)syncDrawer();fail(e)}
 };
 $('dialog').showModal();(renaming?input:removing?$('cancel'):$('confirm')).focus();if(renaming)input.select();
}
$('cancel').onclick=()=>$('dialog').close();
$('rename').onclick=()=>showDialog('rename');$('delete').onclick=()=>showDialog('delete');
$('shortcuts').onclick=()=>showDialog('help');
$('export').onclick=async()=>{
 const item=target;closePop(true);
 try{
  const c=await request(path(item.id));const lines=['# '+c.title,''];
  for(const m of c.messages){
   lines.push('## '+(m.role==='user'?'Tu':'Strata'),'');
   for(const name of m.files||[])lines.push('Allegato: '+name,'');
   lines.push(m.content,'',...(window.StrataInteractive?.exportText(m)||[]));
   for(const event of m.events||[])if(safeLink(event.url))lines.push('- '+event.label+' — '+safeLink(event.url));
   if(m.status!=='done')lines.push('',m.error||({streaming:'Risposta in corso',stopped:'Risposta interrotta',error:'Errore'})[m.status]||'','');
  }
  const link=el('a'),url=URL.createObjectURL(new Blob([lines.join('\n')],{type:'text/markdown;charset=utf-8'}));
  link.href=url;link.download=c.title.replace(/[^\p{L}\p{N}_ -]/gu,'').trim().slice(0,80)+'.md';link.click();setTimeout(()=>URL.revokeObjectURL(url),2000);
 }catch(e){if(mobile.matches)syncDrawer();fail(e)}
};
for(const [title,keys] of [['Nuova chat','Ctrl + Maiusc + O'],['Cerca nelle chat','Ctrl + K'],['Scrivi un messaggio','Ctrl + J'],['Invia messaggio','Invio'],['Vai a capo','Maiusc + Invio'],['Domanda precedente o successiva','Alt + ↑ / ↓'],['Chiudi o interrompi','Esc'],['Scorciatoie','Ctrl + /']]){
 const row=el('div');row.append(el('span','',title),el('kbd','',keys));$('keys').append(row);
}
document.addEventListener('keydown',e=>{
 if(ended||e.defaultPrevented||e.isComposing||document.querySelector('dialog:modal')||e.target.closest?.('#strataCanvas'))return;
 if(e.key==='Escape'){
  if(pop)closePop(true);
  else if($('app').classList.contains('open'))closeDrawer();
  else if(edit)$('cancelEdit').click();
  else if(busy())$('stop').click();
  return;
 }
 if(pop&&['ArrowDown','ArrowUp'].includes(e.key)){
  e.preventDefault();const options=[...pop.querySelectorAll('button:not([hidden]):enabled')],i=options.indexOf(document.activeElement);
  options[(i+(e.key==='ArrowDown'?1:-1)+options.length)%options.length]?.focus();return;
 }
 if(!(e.ctrlKey||e.metaKey)||e.altKey)return;
 const key=e.key.toLowerCase();
 if(key==='k'){e.preventDefault();closePop();openDrawer();$('search').focus();$('search').select()}
 else if(key==='o'&&e.shiftKey){e.preventDefault();fresh()}
 else if(key==='j'){e.preventDefault();closePop();syncDrawer();prompt.focus()}
 else if(key==='/'){e.preventDefault();showDialog('help')}
});
document.addEventListener('focusin',e=>{if(pop&&!pop.contains(e.target)&&!anchor.contains(e.target))closePop()});
const modules=[window.StrataSources,window.StrataComposer,window.StrataCanvas,window.StrataLab,window.StrataWorkspace,window.StrataInteractive,window.StrataPersonal,window.StrataVideo];
const bridge={
 request:async(path,method,data,signal)=>{
  const result=await request(path,method,data,signal);
  if(method==='PUT'&&path.endsWith('/document'))listing().catch(fail);
  return result;
 },
 assist:async(body,signal)=>(await request('/assist','POST',body,signal)).text,
 fail,notify,icon,copy,markdown,openCanvas,openPrompts:()=>StrataComposer.openPrompts(),
 storeActivity:(turn,data)=>{
  if(!me)return;
  const id=me.user.user_id+'.activity.'+turn;
  if(data)return session(id,JSON.stringify({open:!!data.open,links:!!data.links}));
  try{return JSON.parse(session(id)||'null')}catch{return null}
 },
 chat:()=>chat,enabled:()=>!!me?.tools.workspace&&!ended,busy,
 insert:prefix=>{
  if(ended||prompt.disabled)return;
  const next=prefix+prompt.value.replace(/^\s*\/lab(?:\s+|$)/,'');
  if(next.length>prompt.maxLength){fail('La bozza è troppo lunga. Riducila per aggiungere il comando /lab.');return}
  prompt.value=next;prompt.oninput();prompt.focus();prompt.setSelectionRange(next.length,next.length);
 },
 tools:()=>me?.tools,getUser:()=>me?.user,getChatId:()=>chat?.id||null,getText:()=>prompt.value,
 setText:value=>{if(ended)return;prompt.value=value;prompt.oninput()},focus:()=>prompt.focus(),
 webAvailable:()=>!!me?.tools?.web,isBusy:()=>!!stream||starting||busy()
};
for(const module of modules)module?.init(bridge);
window.StrataReading?.init(bridge);
controls();refresh();
})();
