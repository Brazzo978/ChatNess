'use strict';
(() => {
 let B, inspector, preview, serial=0;
 const views=new WeakMap(), expanded=new Map();
 const kinds=new Set(['phase','plan','search','read','limit','selection']);
 const make=(tag,cls='',text='')=>{
  const item=document.createElement(tag);if(cls)item.className=cls;
  if(text)item.textContent=text;return item;
 };
 function action(cls,fn,label){
  const button=make('button',cls);button.type='button';button.onclick=fn;
  if(label)button.setAttribute('aria-label',label);
  return button;
 }
 function safeURL(value){
  if(typeof value!=='string'||value.length>2048||!/^https?:\/\//i.test(value)||
     /[\s\u0000-\u001f\u007f\u202a-\u202e\u2066-\u2069\\<>"']/.test(value))return null;
  try{
   const url=new URL(value),host=url.hostname.replace(/\.$/,'');
   if(url.username||url.password||url.port==='0'||!host.includes('.')||
      /\.(?:local|localhost|internal)$/i.test(host)||
      /^(?:0|10|127|169\.254|172\.(?:1[6-9]|2\d|3[01])|192\.168)\./.test(host))return null;
   return url;
  }catch{return null}
 }
 function external(url,text){
  const a=make('a','',text);a.href=url.href;a.title=url.href;a.target='_blank';
  a.rel='noopener noreferrer nofollow';a.referrerPolicy='no-referrer';a.append(B.icon('external'));
  return a;
 }
 function model(m){
  const events=m.events||[],deep=m.research===true||events.some(e=>e.kind==='phase'||e.kind==='plan');
  const data={deep,extra:[],phase:[],plan:[],search:[],read:[],limit:[],selection:[],sources:new Map(),state:m.status};
  let index=0,invalid=0;
  const ambiguous=new Set();
  for(const event of events){
   if(event.kind==='workspace'||event.kind==='rich'||event.video)continue;
   if(kinds.has(event.kind)){data[event.kind].push(event);data.latest=event.kind;continue}
   if(event.kind!=='result'||!('url' in event)){data.extra.push(event);continue}
   data.latest='result';
   index++;
   // Only the original Web tool numbers results by arrival. Keep gaps on unsafe URLs.
   const n=event.n===undefined&&!deep?index:event.n,url=safeURL(event.url);
   if(!Number.isSafeInteger(n)||n<1||n>9999){invalid++;continue}
   if(ambiguous.has(n)||data.sources.has(n)||!url){
    data.sources.delete(n);ambiguous.add(n);invalid++;continue;
   }
   data.sources.set(n,{n,url,host:url.host.replace(/^www\./,''),title:event.label||url.hostname,
    full:event.full===true,excerpt:typeof event.excerpt==='string'?event.excerpt:''});
  }
  // An answer can identify a more useful passage than the initial query.
  // Never create a source, change its address or promote a search snippet.
  for(const event of data.selection){
   if(event.action!=='excerpts'||event.review!==true||!Array.isArray(event.excerpts))continue;
   for(const hit of event.excerpts.slice(0,8)){
    const row=data.sources.get(hit?.n);
    if(row?.full&&safeURL(hit.url)?.href===row.url.href&&typeof hit.excerpt==='string'&&
       hit.excerpt.trim()&&[...hit.excerpt].length<=420)row.excerpt=hit.excerpt;
   }
  }
  if(invalid)data.limit.push({label:'Alcune fonti hanno un indirizzo o una numerazione non validi e sono state escluse.'});
  data.rows=[...data.sources.values()].sort((a,b)=>a.n-b.n);
  data.readCount=data.rows.filter(row=>row.full).length;
  return data;
 }
 const count=(n,singular,plural)=>n+' '+(n===1?singular:plural);
 const totalText=data=>count(data.rows.length,'fonte','fonti');
 function provenance(data){
  const n=data.rows.length-data.readCount;
  return [data.readCount?count(data.readCount,'pagina consultata','pagine consultate'):'',
   n?count(n,'estratto di ricerca','estratti di ricerca'):''].filter(Boolean).join(' · ');
 }
 function phaseText(data){
  const phase=data.phase.at(-1),n=data.limit.length;
  if(data.state==='error')return 'Ricerca non completata';
  if(data.state==='stopped')return 'Ricerca interrotta';
  if(data.state==='streaming'){
   if(data.latest==='selection')return data.selection.at(-1).label;
   if(phase)return (Number.isInteger(phase.step)&&phase.step>=1&&phase.step<=4?phase.step+'/4 · ':'')+phase.label;
   return data.rows.length?'Preparazione della risposta':data.deep?'Preparazione del piano':'Ricerca in corso';
  }
  if(!data.rows.length)return 'Nessuna fonte disponibile';
  const reused=data.selection.some(e=>e.action==='reuse')&&!data.search.length&&!data.read.length;
  return (reused?'Fonti del turno precedente':provenance(data))+(n?' · '+count(n,'avviso','avvisi'):'');
 }
 function block(log,symbol,title,items,ordered=false){
  const row=make('div','research-step'),body=make('div');
  row.append(B.icon(symbol),body);body.append(make('b','',title));
  if(items?.length){
   const list=make(ordered?'ol':'ul');
   for(const item of items)list.append(make('li','',item.label));
   body.append(list);
  }
  log.append(row);return body;
 }
 function renderLog(view,d){
  const {log,turn}=view;
  const parts=document.createDocumentFragment();
  if(d.phase.length)block(parts,'refresh','Fasi della ricerca',d.phase,true);
  const scheduled=new Set(d.plan.map(item=>item.label));
  if(d.plan.length){
   const sent=new Set(d.search.map(item=>item.label));
   const plan=block(parts,'squarePen','Piano di ricerca',d.plan,true);
   for(const li of plan.querySelectorAll('li')){
    const started=sent.has(li.textContent),state=make('span','research-query',started?'Inviata':'Prevista');
    if(started)state.dataset.sent='';
    li.append(state);
   }
  }
  const extra=d.search.filter(item=>!scheduled.has(item.label));
  if(extra.length)block(parts,'search',d.plan.length?'Approfondimento sul web':'Ricerca sul web',extra);
  const links=new Set(d.rows.map(row=>row.url.href)),pending=d.read.filter(item=>!links.has(safeURL(item.url)?.href));
  if(pending.length){
   const body=block(parts,'file',d.state==='streaming'&&!d.rows.length?'Lettura delle pagine':'Altri tentativi di lettura');
   for(const item of pending){
    const url=safeURL(item.url);
    const line=make('div','event');line.append(url?external(url,item.label||url.hostname):make('span','',item.label));body.append(line);
   }
  }
  if(d.rows.length){
   const body=block(parts,'globe','Fonti raccolte');
   const note=make('p','research-note',provenance(d)+'.');
   if(d.readCount)note.append(' La lettura riguarda solo alcuni passaggi.');
   body.append(note);
   const list=make('details','research-links');
   list.open=log.querySelector('.research-links')?.open??expanded.get(turn)?.links??false;
   const summary=make('summary','','Elenco dei collegamenti');
   summary.onclick=e=>{
    e.preventDefault();list.open=!list.open;view.manual=true;
    remember(turn,{links:list.open,open:view.open});
   };
   list.append(summary);
   for(const src of d.rows){
    const line=make('div','event');line.append(make('span','','['+src.n+']'),external(src.url,src.title));list.append(line);
   }
   body.append(list);
  }
  if(d.selection.length)block(parts,'check','Controlli e verifiche',d.selection,true);
  if(d.limit.length)block(parts,'alert','Limiti della ricerca',d.limit).classList.add('research-warning');
  if(!parts.childElementCount)block(parts,'globe',phaseText(d));
  const active=log.contains(document.activeElement)?document.activeElement:null;
  log.replaceChildren(parts);
  if(active){
   const target=active.href?[...log.querySelectorAll('a')].find(el=>el.href===active.href):log.querySelector('summary');
   target?.focus({preventScroll:true});
  }
 }
 function remember(turn,state){
  expanded.set(turn,{...expanded.get(turn),...state});
  if(typeof turn==='string')B.storeActivity?.(turn,expanded.get(turn));
  if(expanded.size>150)expanded.delete(expanded.keys().next().value);
 }
 function createView(events,turn){
  const root=make('section','research-card'),bar=make('div','research-bar'),log=make('div','research-log');
  const label=make('span','research-label'),title=make('span','research-title'),phase=make('span','research-phase');
  phase.setAttribute('role','status');label.append(title,phase);
  const mark=make('span','research-emblem'),meter=make('div','research-meter');
  meter.setAttribute('aria-hidden','true');
  for(let i=0;i<4;i++)meter.append(make('span'));
  const toggle=action('research-toggle',()=>{
   view.open=!view.open;view.manual=true;
   remember(turn,{open:view.open});
   showLog(view);
  });
  const button=action('source-open',()=>open(view,button));button.setAttribute('aria-haspopup','dialog');
  log.id='research-log-'+(++serial);toggle.setAttribute('aria-controls',log.id);
  const hint=make('span','research-hint');
  toggle.append(mark,label,hint,B.icon('down'));bar.append(toggle,button);root.append(bar,meter,log);
  if(typeof turn==='string'&&!expanded.has(turn)){
   const saved=B.storeActivity?.(turn);
   if(saved&&typeof saved.open==='boolean')expanded.set(turn,saved);
  }
  const view={turn,events,root,log,title,phase,mark,meter,toggle,button,hint,manual:expanded.has(turn),open:expanded.get(turn)?.open};
  views.set(events,view);
  return view;
 }
 function showLog(view){
  view.hint.textContent=view.open?'Nascondi passaggi':'Mostra passaggi';
  view.toggle.title=view.hint.textContent;
  view.toggle.setAttribute('aria-expanded',String(view.open));view.log.hidden=!view.open;
 }
 function update(view,d){
  const {events,root,log,mark,title,phase,button}=view;
  view.data=d;root.dataset.state=d.state;
  const step=d.phase.at(-1)?.step;
  view.meter.hidden=!d.deep||d.state!=='streaming'||!(step>=1&&step<=4);
  [...view.meter.children].forEach((el,i)=>el.classList.toggle('reached',i<step));
  if(!view.manual){
   const active=d.deep&&d.state==='streaming'&&step<4&&(d.plan.length||d.search.length);
   view.open=!!(active||d.limit.length&&!d.rows.length);
  }
  showLog(view);
  title.textContent=d.deep?'Deep Research':d.search.length?'Ricerca web':d.rows.length?'Fonti e verifiche':'Attività';
  if(d.search.length>0&&d.state!=='streaming')title.append(make('span','research-count',' · '+count(d.search.length,'ricerca','ricerche')));
  const next=phaseText(d);if(phase.textContent!==next)phase.textContent=next;
  mark.replaceChildren(B.icon(d.deep?'search':'globe'));
  button.hidden=!d.rows.length;
  if(d.rows.length){
   const stack=make('span','source-stack');stack.setAttribute('aria-hidden','true');
   for(const host of [...new Set(d.rows.map(row=>row.host))].slice(0,3))stack.append(make('span','',host[0].toUpperCase()));
   button.replaceChildren(stack,totalText(d));button.setAttribute('aria-label','Consulta '+totalText(d));
  }
  const lines=d.extra.map(event=>{
   const line=make('div','event'),url=safeURL(event.url);
   line.append(B.icon(({file:'file',tool:'code',queue:'refresh',selection:'search'})[event.kind]||'check'),
    url?external(url,event.label):make('span','',event.label));return line;
  });
  if(!events.contains(root))events.replaceChildren(...lines,root);
  else{
   for(const child of [...events.children])if(child!==root)child.remove();
   events.prepend(...lines);
  }
  renderLog(view,d);
  if(inspector?.turn===view.turn){
   inspector.view=view;
   if(d.rows.length)renderSheet(inspector);else close();
  }
 }
 function originFor(src){
  const origin=make('span','source-origin');
  if(src.full)origin.dataset.read='';
  origin.append(B.icon(src.full?'file':'search'),src.full?'Passaggio della pagina':'Estratto del motore di ricerca');
  return origin;
 }
 function hidePreview(){
  if(!preview)return;
  const {anchor,tip,events,timer}=preview;preview=null;
  clearTimeout(timer);events.abort();anchor.removeAttribute('aria-describedby');tip.remove();
 }
 function positionPreview(){
  if(!preview)return;
  const {anchor,tip}=preview,r=anchor.getBoundingClientRect();
  if(!anchor.isConnected||r.bottom<=0||r.top>=innerHeight||r.right<=0||r.left>=innerWidth)return hidePreview();
  const gap=8,pad=10,below=innerHeight-r.bottom-gap-pad,above=r.top-gap-pad;
  tip.style.maxHeight=Math.max(0,above,below)+'px';
  const up=tip.offsetHeight>below&&above>below;
  tip.style.top=(up?r.top-gap-tip.offsetHeight:r.bottom+gap)+'px';
  tip.style.left=Math.max(pad,Math.min(innerWidth-tip.offsetWidth-pad,r.left+(r.width-tip.offsetWidth)/2))+'px';
 }
 function leavePreview(){
  if(!preview)return;
  clearTimeout(preview.timer);
  // Keep the text readable when the pointer crosses the gap to the preview.
  preview.timer=setTimeout(()=>{
   if(preview&&!preview.anchor.matches(':focus-visible,:hover')&&!preview.tip.matches(':hover'))hidePreview();
  },160);
 }
 function showPreview(anchor,src){
  if(inspector||!anchor.isConnected||preview?.anchor===anchor)return;
  hidePreview();
  const tip=make('div','source-preview'),site=make('div','source-domain',src.host);
  site.prepend(B.icon('globe'));
  const detail=make('div','source-preview-detail');
  detail.append(make('p','',src.excerpt||'Anteprima non disponibile per questa fonte.'),originFor(src));
  tip.id='source-preview-'+(++serial);tip.setAttribute('role','tooltip');
  tip.append(site,make('div','source-title',src.title),detail);
  const events=new AbortController(),{signal}=events;
  preview={anchor,tip,events};
  document.body.append(tip);anchor.setAttribute('aria-describedby',tip.id);
  tip.onpointerleave=leavePreview;
  document.addEventListener('keydown',e=>{
   if(e.key==='Escape'&&!e.isComposing){e.preventDefault();e.stopPropagation();hidePreview()}
  },{capture:true,signal});
  document.addEventListener('scroll',positionPreview,{capture:true,passive:true,signal});
  window.addEventListener('resize',positionPreview,{signal});
  window.addEventListener('blur',hidePreview,{signal});
  positionPreview();
 }
 function reference(view,src){
  const button=action('source-ref',()=>open(view,button,src.n),'Fonte '+src.n+' · '+src.title+' · '+src.host);
  button.dataset.source=String(src.n);button.setAttribute('aria-haspopup','dialog');
  button.textContent='['+src.n+']';
  button.onpointerenter=e=>{if(e.pointerType!=='touch')showPreview(button,src)};
  button.onpointerleave=leavePreview;
  button.onfocus=()=>{if(button.matches(':focus-visible'))showPreview(button,src)};
  button.onblur=()=>{if(preview?.anchor===button)hidePreview()};
  return button;
 }
 // Expand only ascending, entirely available ranges within the source budget.
 function* citations(text,sources){
  for(const match of text.matchAll(/\[([1-9]\d{0,3}(?:(?:[ \t]*,[ \t]*[1-9]\d{0,3})+|[ \t]*[-–][ \t]*[1-9]\d{0,3})?)\]/g)){
   const group=match[1];
   if(!/[-–]/.test(group)){yield {match,numbers:group.split(',').map(Number)};continue}
   const [first,last]=group.split(/[-–]/).map(Number);
   if(first>=last||last-first>=8)continue;
   const numbers=Array.from({length:last-first+1},(_,i)=>first+i);
   if(numbers.every(n=>sources.has(n)))yield {match,numbers};
  }
 }
 function cite(answer,view){
  if(!view.data.rows.length)return;
  const walker=document.createTreeWalker(answer,NodeFilter.SHOW_TEXT),matches=[];
  let text;
  while((text=walker.nextNode())){
   if(!text.data.includes('[')||text.parentElement.closest('pre,code,kbd,a,button,textarea,svg,math,.rich-math,.katex,annotation,[contenteditable]'))continue;
   matches.push(text);
  }
  for(const node of matches){
   const part=document.createDocumentFragment();let start=0;
   for(const {match,numbers} of citations(node.data,view.data.sources)){
    if(!numbers.some(n=>view.data.sources.has(n)))continue;
    part.append(node.data.slice(start,match.index));
    for(const n of numbers){
     const src=view.data.sources.get(n);
     part.append(src?reference(view,src):'['+n+']');
    }
    start=match.index+match[0].length;
   }
   if(start){part.append(node.data.slice(start));node.replaceWith(part)}
  }
 }
 function enhance(node,m,turnId){
  if(preview&&!preview.anchor.isConnected)hidePreview();
  const list=m.events||[];
  if(!m.research&&!list.some(e=>kinds.has(e.kind)||(e.kind==='result'&&'url' in e)))return false;
  const events=node.querySelector('.events'),answer=node.querySelector('.answer');
  const view=views.get(events)||createView(events,turnId??events);
  // The API appends events. Skip rebuilding the disclosure for every text delta.
  const signature=[m.status,m.research,list.length].join('/');
  if(view.list!==list){view.list=list;view.signature=null}
  if(signature!==view.signature||!events.contains(view.root)){
   const next=model(m);
   // A repeated number can invalidate an earlier citation even without new answer text.
   if(view.data)for(const button of answer.querySelectorAll('button.source-ref')){
    const n=Number(button.dataset.source),src=next.sources.get(n);
    if(src&&JSON.stringify(src)===JSON.stringify(view.data.sources.get(n)))continue;
    if(preview?.anchor===button)hidePreview();
    button.replaceWith(button.textContent);
   }
   view.signature=signature;update(view,next);
  }
  cite(answer,view);return true;
 }
 function entryFor(src){
  const entry=make('details','source-entry'),summary=make('summary'),identity=make('span','source-identity');
  entry.dataset.source=String(src.n);
  const badge=make('span','source-number',String(src.n)),origin=originFor(src);
  identity.append(make('span','source-domain',src.host),make('span','source-title',src.title),origin);
  summary.append(badge,identity,B.icon('down'));
  const detail=make('div','source-detail'),url=external(src.url,src.url.href);
  url.setAttribute('aria-label','Apri '+src.url.href+' in una nuova scheda');
  detail.append(make('p','',src.excerpt||'Anteprima non disponibile per questa fonte.'),url);
  entry.append(summary,detail);return entry;
 }
 function filterSheet(sheet){
  const query=sheet.input.value.toLocaleLowerCase().trim();let visible=0;
  for(const entry of sheet.results.children){
   entry.hidden=!!query&&!entry.textContent.toLocaleLowerCase().includes(query);
   if(!entry.hidden)visible++;
  }
  sheet.empty.hidden=!!visible;
  sheet.meta.textContent=query?count(visible,'risultato','risultati')+' su '+sheet.view.data.rows.length:provenance(sheet.view.data);
 }
 function renderSheet(sheet){
  const d=sheet.view.data;
  sheet.number.textContent=String(d.rows.length);sheet.filter.hidden=d.rows.length<5&&!sheet.input.value;
  // Retain native disclosure state, keyboard focus and reading position as results arrive.
  const alive=new Set(d.rows.map(row=>row.n));
  for(const [n,old] of sheet.entries)if(!alive.has(n)){old.node.remove();sheet.entries.delete(n)}
  for(const [i,src] of d.rows.entries()){
   const old=sheet.entries.get(src.n),key=JSON.stringify(src);
   if(old?.key===key)continue;
   const node=entryFor(src);
   if(src.n===sheet.selected)node.dataset.selected='';
   if(old){node.open=old.node.open;old.node.replaceWith(node)}
   else sheet.results.insertBefore(node,sheet.results.children[i]||null);
   sheet.entries.set(src.n,{key,node});
  }
  filterSheet(sheet);
 }
 function open(view,opener,selected){
  close();
  const dialog=make('dialog','source-sheet'),head=make('div','source-head'),line=make('div','source-line');
  const title=make('h2','','Fonti'),number=make('span'),dismiss=action('icon',()=>dialog.close(),'Chiudi fonti');
  title.id='source-title-'+(++serial);title.append(number);dialog.setAttribute('aria-labelledby',title.id);
  dismiss.append(B.icon('close'));line.append(B.icon('globe'),title,dismiss);
  const meta=make('p','source-meta'),filter=make('label','source-filter'),input=make('input');
  meta.setAttribute('role','status');input.type='search';input.autocomplete='off';input.placeholder='Cerca per titolo, sito o testo';
  input.setAttribute('aria-label','Cerca nelle fonti');filter.append(B.icon('search'),input);
  head.append(line,meta,filter);
  const body=make('div','source-results'),results=make('div'),empty=make('p','source-empty','Nessuna fonte corrisponde alla ricerca.');
  body.append(results,empty);dialog.append(head,body);
  const sheet={dialog,view,turn:view.turn,selected,number,meta,filter,input,results,empty,entries:new Map()};
  inspector=sheet;input.oninput=()=>filterSheet(sheet);renderSheet(sheet);
  dialog.addEventListener('keydown',e=>e.stopPropagation());
  dialog.addEventListener('click',e=>{
   if(e.target!==dialog)return;
   const r=dialog.getBoundingClientRect();
   if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom)dialog.close();
  });
  dialog.addEventListener('close',()=>{
   dialog.remove();
   if(inspector!==sheet)return;
   const replacement=selected&&sheet.view.events.closest('.message')?.querySelector('.source-ref[data-source="'+selected+'"]');
   (opener.isConnected?opener:replacement||sheet.view.button)?.focus({preventScroll:true});
   inspector=null;
  },{once:true});
  document.body.append(dialog);dialog.showModal();
  const item=sheet.entries.get(selected)?.node;
  if(item){
   item.open=true;item.querySelector('summary').focus({preventScroll:true});
   const bounds=item.getBoundingClientRect(),viewport=body.getBoundingClientRect();
   if(bounds.bottom>viewport.bottom-8||bounds.top<viewport.top)body.scrollTop+=bounds.top-viewport.top-10;
  }else dismiss.focus({preventScroll:true});
 }
 function close(){
  hidePreview();
  if(!inspector)return;
  const {dialog}=inspector;dialog.close();dialog.remove();inspector=null;
 }
 function reset(){close();expanded.clear()}
 window.StrataSources=Object.freeze({citations,init(bridge){B=bridge},rows(message){return model(message).rows},enhance,close,reset});
})();
