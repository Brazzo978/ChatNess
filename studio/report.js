'use strict';
(() => {
 let current;
 function make(tag,cls='',text=''){
  const node=document.createElement(tag);
  if(cls)node.className=cls;
  if(text)node.textContent=text;
  return node;
 }
 function action(label,fn,cls=''){
  const b=make('button',cls);b.type='button';b.onclick=fn;
  b.setAttribute('aria-label',label);return b;
 }
 const status=row=>row.full?'Passaggio della pagina':'Estratto di ricerca';
 const count=(n,singular,plural)=>n+' '+(n===1?singular:plural);
 const plain=text=>String(text).replace(/\s+/g,' ').trim();
 const escapeMD=text=>plain(text).replace(/[\\`*_{}[\]()<>#!|~]/g,'\\$&');

 function download(title,body,rows,limits,hasTitle){
  const lines=hasTitle?[]:['# '+escapeMD(title),''];
  lines.push(body,'','---','','## Fonti della ricerca','');
  if(!rows.length)lines.push('Nessuna fonte disponibile.','');
  for(const label of limits)lines.push('> '+escapeMD(label),'');
  for(const row of rows){
   lines.push('- ['+row.n+'] **'+escapeMD(row.title)+'** — '+status(row),
    '  <'+row.url.href+'>','');
   if(row.excerpt)lines.push('  > '+escapeMD(row.excerpt),'');
  }
  const link=make('a');
  link.href=URL.createObjectURL(new Blob([lines.join('\n')],{type:'text/markdown;charset=utf-8'}));
  link.download=(title.replace(/[^\p{L}\p{N}]+/gu,'-').slice(0,85).replace(/^-|-$/g,'')||'Rapporto')+'.md';
  document.body.append(link);link.click();link.remove();
  setTimeout(()=>URL.revokeObjectURL(link.href),30000);
 }
 function cite(body,sources,jump){
  const walker=document.createTreeWalker(body,NodeFilter.SHOW_TEXT),texts=[];
  while(walker.nextNode()){
   const node=walker.currentNode;
   if(node.data.includes('[')&&!node.parentElement.closest('a,button,code,pre,kbd,math,.rich-math,svg'))texts.push(node);
  }
  for(const node of texts){
   const fragment=document.createDocumentFragment();let offset=0;
   for(const {match,numbers} of window.StrataSources.citations(node.data,sources)){
    if(!numbers.some(n=>sources.has(n)))continue;
    fragment.append(node.data.slice(offset,match.index));
    for(const n of numbers){
     const source=sources.get(n);if(!source){fragment.append('['+n+']');continue}
     const {row,entry,back}=source;
     const ref=action('Fonte '+row.n+' · '+row.title,()=>{
      back.hidden=false;back.onclick=()=>jump(ref,'center');jump(entry);
     },'rp-ref');
     ref.textContent='['+n+']';ref.title=row.host+' · '+row.title;
     ref.setAttribute('aria-controls',entry.id);
     fragment.append(ref);
    }
    offset=match.index+match[0].length;
   }
   if(offset){fragment.append(node.data.slice(offset));node.replaceWith(fragment)}
  }
 }
 function close(){
  if(!current)return;
  const {dialog,opener,cleanup}=current;current=null;
  cleanup();dialog.close();dialog.remove();
  if(opener?.isConnected)opener.focus({preventScroll:true});
 }
 function open({message,title,markdown,icon,opener}){
  close();
  const body=make('div','answer rp-body');
  markdown(body,message.content);
  const first=body.firstElementChild,hasTitle=first?.tagName==='H1'&&!!plain(first.textContent);
  if(hasTitle){title=plain(first.textContent);first.remove()}
  title=plain(title||'Rapporto di ricerca')||'Rapporto di ricerca';
  // Reuse the chat inspector's URL checks and treatment of duplicate numbers.
  const rows=window.StrataSources.rows(message);
  const limits=(message.events||[]).filter(e=>e.kind==='limit'&&e.label).map(e=>e.label);
  const dialog=make('dialog','rp-view'),bar=make('div','rp-bar'),progress=make('progress','rp-progress');
  dialog.setAttribute('aria-labelledby','rp-heading');progress.setAttribute('aria-hidden','true');
  progress.max=1;progress.value=0;
  const brand=make('div','rp-brand'),logo=make('img');logo.src='/chat/logo.svg';logo.alt='';
  brand.append(logo,make('span','','Strata'));
  function control(label,short,symbol,fn){
   const button=action(label,fn,'rp-action');button.title=label;button.append(icon(symbol));
   if(short)button.append(make('span','',short));return button;
  }
  const nav=make('nav','rp-index'),toggle=control('Indice del rapporto','Indice','panel',()=>{
   const show=!nav.hasAttribute('data-open');menu(show);if(show)active.button.focus();
  });
  nav.id='rp-index';nav.setAttribute('aria-label','Indice del rapporto');
  toggle.classList.add('rp-toggle');toggle.setAttribute('aria-controls',nav.id);
  function menu(visible){
   nav.toggleAttribute('data-open',visible);toggle.setAttribute('aria-expanded',String(visible));
  }
  menu(false);
  const save=control('Scarica Markdown con le fonti','Markdown','download',()=>download(title,message.content,rows,limits,hasTitle));
  const print=control('Stampa o salva in PDF','Stampa / PDF','file',()=>window.print());
  const exit=control('Chiudi rapporto','','close',close);
  bar.append(brand,toggle,make('div','rp-space'),save,print,make('div','rp-divider'),exit);
  const scroll=make('div','rp-scroll'),grid=make('div','rp-grid'),paper=make('article','rp-paper');
  const top=make('div','rp-top'),heading=make('h1','',title),meta=make('div','rp-meta');
  heading.id='rp-heading';heading.tabIndex=-1;
  const origin=make('div','rp-label','Rapporto di ricerca');
  top.append(origin,heading,meta);paper.append(top,body);
  const references=make('section','rp-sources'),sources=new Map();
  const headingSources=make('h2','','Fonti della ricerca');
  references.append(headingSources);
  if(!rows.length)references.append(make('p','rp-note','Nessuna fonte disponibile.'));
  for(const label of limits)references.append(make('p','rp-note',label));
  const list=make('ol','rp-list');list.setAttribute('role','list');
  for(const row of rows){
   const entry=make('li','rp-item'),detail=make('div'),link=make('a','rp-link',row.title);
   entry.id='rp-source-'+row.n;entry.tabIndex=-1;entry.value=row.n;
   link.href=row.url.href;link.target='_blank';link.rel='noopener noreferrer nofollow';
   link.referrerPolicy='no-referrer';link.title=row.url.href;link.append(icon('external'));
   const provenance=make('div','rp-origin');
   provenance.append(make('span','',row.host),make('span','',status(row)));
   if(row.full)provenance.dataset.read='';
   const back=action('Torna alla citazione '+row.n,null,'rp-back');
   back.append(icon('arrowUp'),'Torna alla citazione');back.hidden=true;
   detail.append(provenance,link,make('p','rp-excerpt',row.excerpt||'Anteprima non disponibile.'),back);
   entry.append(make('span','rp-number','['+row.n+']'),detail);
   list.append(entry);sources.set(row.n,{row,entry,back});
  }
  references.append(list);paper.append(references);
  const entries=[];
  function jump(node,block='start'){
   menu(false);node.focus({preventScroll:true});
   if(node===heading)scroll.scrollTop=0;else node.scrollIntoView({block,behavior:'instant'});
   track();
  }
  const total=count(rows.length,'fonte','fonti'),sourceJump=action('Vai alle fonti della ricerca',()=>jump(headingSources),'rp-total');
  sourceJump.append(icon('globe'),total);
  const full=rows.filter(row=>row.full).length,short=rows.length-full;
  meta.append(sourceJump);
  if(full)meta.append(make('span','',count(full,'pagina consultata','pagine consultate')));
  if(short)meta.append(make('span','',count(short,'estratto di ricerca','estratti di ricerca')));
  nav.append(make('div','rp-label','Indice'));
  function section(target,label,nested=false){
   target.tabIndex=-1;
   const button=action(label,()=>jump(target),'rp-section');
   if(nested)button.classList.add('rp-sub');
   button.textContent=label;nav.append(button);entries.push({target,button});
  }
  section(heading,'Inizio');
  const headings=[...body.querySelectorAll('h1,h2,h3,h4,h5,h6')].filter(h=>plain(h.textContent));
  const mainLevel=headings.reduce((level,h)=>Math.min(level,Number(h.tagName[1])),6);
  for(const h of headings)section(h,plain(h.textContent),Number(h.tagName[1])>mainLevel);
  section(headingSources,'Fonti della ricerca');
  cite(body,sources,jump);
  let active;
  function track(){
   const range=scroll.scrollHeight-scroll.clientHeight;
   progress.value=range>0?scroll.scrollTop/range:1;
   let selected=entries[0];
   const threshold=scroll.getBoundingClientRect().top+64;
   if(range>0&&scroll.scrollTop>=range-1)selected=entries.at(-1);
   else for(const item of entries){
    if(item.target.getBoundingClientRect().top>threshold)break;
    selected=item;
   }
   if(active===selected)return;
   active?.button.removeAttribute('aria-current');active=selected;active.button.setAttribute('aria-current','location');
   if(!nav.contains(document.activeElement)){
    const b=active.button;
    if(b.offsetTop<nav.scrollTop||b.offsetTop+b.offsetHeight>nav.scrollTop+nav.clientHeight)
     nav.scrollTop=b.offsetTop-nav.clientHeight/2;
   }
  }
  grid.append(nav,paper);scroll.append(grid);dialog.append(bar,progress,scroll);
  // Chromium can clip a modal to one sheet. Print a normal-flow copy of just the article.
  let printable;
  function clearPrint(){printable?.remove();printable=null}
  function beforePrint(){
   clearPrint();printable=paper.cloneNode(true);printable.classList.add('rp-print');
   for(const element of printable.querySelectorAll('[id]'))element.removeAttribute('id');
   document.body.append(printable);
  }
  const resize=new ResizeObserver(track);
  current={dialog,opener,cleanup(){
   resize.disconnect();clearPrint();
   window.removeEventListener('beforeprint',beforePrint);window.removeEventListener('afterprint',clearPrint);
  }};
  window.addEventListener('beforeprint',beforePrint);window.addEventListener('afterprint',clearPrint);
  dialog.addEventListener('cancel',e=>{
   e.preventDefault();
   if(nav.hasAttribute('data-open')&&toggle.offsetWidth){menu(false);toggle.focus()}else close();
  });
  dialog.addEventListener('close',()=>{if(current?.dialog===dialog)close()});
  dialog.addEventListener('click',e=>{if(!nav.contains(e.target)&&!toggle.contains(e.target))menu(false)});
  dialog.addEventListener('focusin',e=>{if(!nav.contains(e.target)&&e.target!==toggle)menu(false)});

  scroll.addEventListener('scroll',track,{passive:true});
  document.body.append(dialog);dialog.showModal();exit.focus({preventScroll:true});
  resize.observe(paper);resize.observe(scroll);track();
 }
 window.StrataReport=Object.freeze({open,close});
})();
