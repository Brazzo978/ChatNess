'use strict';
(() => {
const $ = id => document.getElementById(id);
function el(tag, cls, text) {
  const node=document.createElement(tag);
  if(cls) node.className=cls;
  if(text!=null) node.textContent=text;
  return node;
}
const glyphs={
  research:'M21 11.9a9 9 0 1 1-18 0 9 9 0 1 1 18 0ZM15.8 8.1l-2.45 5.25L8.1 15.8l2.5-5.2zM12 3v1.7M21 12h-1.7M12 21v-1.7M3 12h1.7',
  library:'M4 4v16M8 4v16M12 6v14M15 5l3-1 4 15-3 1z',
  improve:'M4.6 20.7a1.8 1.8 0 0 1-2.5-2.55L12.3 7.9l2.55 2.55zM9.6 10.6l2.55 2.55M18.5 2l.9 2.6L22 5.5l-2.6.9-.9 2.6-.9-2.6-2.6-.9 2.6-.9zM5 3v5M2.5 5.5h5M18 14v6m-3-3h6',
  auto:'M3 7h3m4 0h11M3 17h11m4 0h3M10 7a2 2 0 1 1-4 0 2 2 0 1 1 4 0ZM18 17a2 2 0 1 1-4 0 2 2 0 1 1 4 0Z',
  chart:'M4 3v17h17M8 16v-5m5 5V5m5 11V8',
  writing:'M3 21l4.8-1 12-12a2.8 2.8 0 0 0-4-4l-12 12L3 21Zm10.5-14.5 4 4M13 21h8',
  code:'M7 6l-6 6 6 6m10-12 6 6-6 6M14 4l-4 16',
  note:'M5 3h10l4 4v14H5zM14 3v5h5M8 12h8m-8 4h6',
  audio:'M3 10v4m4-8v12m5-15v18m5-14v10m4-7v4',
  study:'M2 8l10-5 10 5-10 5zM6 10v7q6 5 12 0v-7m4-2v8',
  plan:'M9 5h12M9 12h12M9 19h12M2 5l1 1 2-2m-3 8 1 1 2-2m-3 8 1 1 2-2',
  mail:'M3 5h18v14H3zM3 6l9 7 9-7',
  compare:'M3 7h18m-4-4 4 4-4 4M21 17H3m4-4-4 4 4 4',
  plus:'M12 5v14M5 12h14', close:'M6 6l12 12m0-12L6 18', down:'M6 9l6 6 6-6',
  back:'M20 12H4m7-7-7 7 7 7', arrow:'M5 12h14m-6-6 6 6-6 6',
  check:'M4 12l5 5L20 6', save:'M6 3h12v18l-6-4-6 4z',
  search:'M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 0 1 15 0ZM16 16l5 5',
  remove:'M3 6h18M9 6V3h6v3M5 6l1 14h12l1-14M10 10v7m4-7v7',
  undo:'M3 5v6h6M3 11l4-4a8 8 0 1 1 0 11'
};
function icon(name) {
  const ns='http://www.w3.org/2000/svg',svg=document.createElementNS(ns,'svg'),path=document.createElementNS(ns,'path');
  for(const [k,v] of Object.entries({viewBox:'0 0 24 24',fill:'none',stroke:'currentColor','stroke-width':1.7,'stroke-linecap':'round','stroke-linejoin':'round','aria-hidden':'true'})) svg.setAttribute(k,v);
  path.setAttribute('d',glyphs[name]);svg.append(path);return svg;
}
function btn(label, glyph, click, cls='pc-btn', iconOnly=false) {
  const b=el('button',cls);b.type='button';b.onclick=click;
  if(glyph) b.append(icon(glyph));
  if(iconOnly){b.title=label;b.setAttribute('aria-label',label)}
  else b.append(el('span','',label));
  return b;
}
const library=[
  ['Confronta due alternative','Valuta costi, benefici e compromessi','compare','Ricerca',
   'Confronta {{Prima opzione}} e {{Seconda opzione}} per {{Obiettivo}}. In una tabella metti in evidenza i criteri decisivi, i costi e i compromessi. Quale sceglieresti nel mio caso? Spiega cosa potrebbe farti cambiare idea.'],
  ['Dai forma ai dati','Un grafico e i risultati da ricordare','chart','Dati',
   'Rappresenta {{Indicatore}} in un grafico adatto ai dati che ti fornisco. Indica unità e periodo, evidenzia anomalie e riassumi il risultato in due frasi. Se mancano dati, chiedimeli prima di procedere.'],
  ['Scrivi un’email','Adatta il tono a chi la leggerà','mail','Scrittura',
   'Scrivi un’email a {{Destinatario}} per {{Obiettivo}}. Usa un tono {{Tono}}, proponi un oggetto breve e chiudi con una richiesta precisa. Lascia tra parentesi i dettagli che devo completare.'],
  ['Rivedi il codice','Individua errori e prepara i test','code','Codice',
   'Esamina il codice in {{Linguaggio}} che ti fornisco. Mi interessa in particolare {{Aspetto da verificare}}. Ordina i problemi per impatto, mostra un caso che li riproduca e proponi una correzione minima con test.'],
  ['Verifica una notizia','Risali alle fonti e controlla le date','research','Ricerca',
   'Verifica questa affermazione: {{Affermazione}}. Cerca la fonte originale e un riscontro indipendente. Per ogni prova indica data e link. Distingui quello che è confermato, smentito o ancora incerto.'],
  ['Approfondisci un tema','Esplora una domanda da più prospettive','research','Ricerca',
   'Approfondisci {{Domanda}} con attenzione a {{Contesto}}. Usa fonti primarie e confronta le conclusioni con prove contrarie. Apri con una risposta breve, poi riporta evidenze, limiti e link alle fonti consultate.'],
  ['Interroga un documento','Trova i passaggi che danno la risposta','note','Ricerca',
   'Nei documenti che allego cerca una risposta a questa domanda: {{Domanda}}. Per ogni punto indica file, pagina o sezione quando disponibili. Distingui i fatti dalle interpretazioni e segnala eventuali lacune.'],
  ['Dal foglio alla sintesi','Controlla la qualità di CSV ed Excel','chart','Dati',
   'Analizza il foglio che allego per capire {{Obiettivo}}. Verifica prima colonne, dati mancanti e duplicati. Mostra una tabella di riepilogo, spiega il calcolo principale e segnala i limiti del campione.'],
  ['Spiega una variazione','Scomponi le differenze tra due periodi','chart','Dati',
   'Confronta {{Indicatore}} tra {{Periodo iniziale}} e {{Periodo finale}} usando i dati forniti. Mostra differenze assolute e percentuali per gruppo. Segnala le basi pari a zero e distingui correlazioni e ipotesi causali.'],
  ['Prepara un verbale','Raccogli decisioni e prossime attività','audio','Scrittura',
   'Trasforma le note o la trascrizione che allego in un verbale sintetico. Separa decisioni, punti in sospeso e azioni. Per ogni azione riporta responsabile e scadenza solo quando espliciti. Segnala le parti incerte.'],
  ['Rendi più chiaro un testo','Conserva i fatti e alleggerisci le frasi','writing','Scrittura',
   'Riscrivi il testo per {{Pubblico}} con un tono {{Tono}}. Conserva nomi, date, cifre e significato. Riduci le ripetizioni, spiega i termini tecnici e metti subito in evidenza il punto principale.'],
  ['Dal progetto alla scaletta','Costruisci il filo di una presentazione','plan','Scrittura',
   'Prepara una presentazione di {{Durata}} su {{Argomento}} per {{Pubblico}}. Apri con un esempio concreto. Per ogni slide proponi un titolo che esprima il messaggio, un elemento visivo e una breve nota per chi parla.'],
  ['Scrivi una funzione','Definisci prima il comportamento atteso','code','Codice',
   'Scrivi una funzione in {{Linguaggio}} che {{Comportamento atteso}}. Esplicita le ipotesi sugli input, mostra un esempio d’uso e includi test per il caso normale, i limiti e gli errori.'],
  ['Trova la causa di un errore','Parti dal sintomo e isola il problema','code','Codice',
   'In {{Ambiente}} ottengo questo errore: {{Errore}}. Il risultato atteso è {{Risultato}}. Elenca in ordine di probabilità le possibili cause e suggerisci una verifica ripetibile e non distruttiva per ciascuna.'],
  ['Impara con un esempio','Passa dalla spiegazione alla pratica','study','Studio',
   'Spiegami {{Argomento}} partendo da ciò che so: {{Livello di partenza}}. Usa un esempio quotidiano, poi fammi una domanda per verificare se ho capito. Aspetta la mia risposta prima di proseguire.'],
  ['Organizza lo studio','Pianifica ripassi e prove di verifica','plan','Studio',
   'Crea un piano di studio su {{Argomento}} dal {{Data di inizio}} al {{Data di fine}}. Posso dedicare {{Tempo al giorno}} al giorno. Distribuisci esercizi e ripassi nel tempo disponibile e concludi con una prova di verifica.','studyPlan']
].map(([title,description,glyph,category,body,form])=>({title,description,glyph,category,body,form}));
const fields=/\{\{\s*([\p{L}\p{N}][\p{L}\p{N} _’'\-]{0,47})\s*\}\}/gu;
function variables(body) {return [...new Set(Array.from(body.matchAll(fields),m=>m[1].trim()))]}
function fold(text) {return text.normalize('NFD').replace(/\p{M}/gu,'').toLocaleLowerCase('it-IT').trim()}

const styles=[
  ['auto','Auto','auto','Strata sceglie come rispondere'],
  ['chart','Grafico','chart','Dati in tabella e grafico, quando possibile'],
  ['write','Scrittura','writing','Testo rifinito e pronto da usare'],
  ['code','Codice','code','Soluzione tecnica con esempi e test']
];
const samples={
  'Prima opzione':'es. Treno','Seconda opzione':'es. Auto','Obiettivo':'Cosa vuoi ottenere?',
  'Indicatore':'es. Vendite mensili per area','Destinatario':'es. Il responsabile del progetto',
  'Tono':'es. Diretto e cordiale','Linguaggio':'es. Python','Aspetto da verificare':'es. Gestione delle date',
  'Contesto':'es. Italia, ultimi due anni','Pubblico':'A chi ti rivolgi?', 'Argomento':'Cosa vuoi approfondire?',
  'Tempo disponibile':'es. 30 minuti al giorno','Durata':'es. 3 settimane','Livello di partenza':'es. Conosco le basi'
};
let B, prompt, research, mode, book, improve, notice, undoRow, menu, slash, modal;
let owner, chatId, options, prior, selected, matches, token, ticket=0, controller;
let category, query, saved, loadError, loading, loadId=0;
const byChat=new Map();
const sessionOK=()=>B && owner!=null && String(B.getUser()?.user_id)===owner;
const usable=()=>sessionOK() && !prompt.disabled;
const limit=()=>prompt.maxLength>0?prompt.maxLength:32000;
function init(bridge) {
  B=bridge;prompt=$('prompt');
  prompt.placeholder='Scrivi un messaggio o usa / per i comandi';
  const tools=$('toolbar');
  book=btn('Libreria prompt','library',openPrompts,'tool',true);book.id='promptLibrary';
  book.setAttribute('aria-haspopup','dialog');book.append(el('span','','Prompt'));
  improve=btn('Migliora prompt con IA','improve',enhance,'tool',true);improve.id='improvePrompt';
  improve.setAttribute('aria-haspopup','dialog');
  research=btn('Deep Research','research',toggleResearch,'tool');research.id='research';
  research.title='Deep Research · ricerca approfondita sul web';research.setAttribute('aria-label','Deep Research');
  research.setAttribute('aria-describedby','researchNote');
  $('attach').after(research);
  mode=btn('',null,toggleMenu,'tool');mode.id='responseMode';mode.setAttribute('aria-controls','responseChoices');
  mode.setAttribute('aria-expanded','false');
  // Prompt templates remain available through + and /prompt.
  $('effort').before(tools.querySelector('.spacer'));
  $('remaining').before(mode,improve);
  initTools();
  notice=el('div','pc-note','Deep Research invia al motore esterno la domanda (massimo 500 caratteri) e le ricerche derivate. File e cronologia restano esclusi.');
  notice.id='researchNote';notice.hidden=true;notice.setAttribute('role','status');tools.after(notice);
  undoRow=el('div','pc-undo');undoRow.hidden=true;
  const message=el('span','','Prompt migliorato');message.setAttribute('role','status');
  undoRow.append(message,btn('Ripristina bozza','undo',restoreOriginal),btn('Nascondi azione','close',discardUndo,'icon',true));
  prompt.before(undoRow);
  const suggestions=$('suggestions');suggestions.replaceChildren();
  for(const item of library.slice(0,4)) {
    const caption={compare:'Confronta opzioni',chart:'Visualizza dati',mail:'Scrivi un’email',code:'Rivedi il codice'};
    const card=btn(caption[item.glyph],item.glyph,()=>compose(item),'pc-suggest');
    card.dataset.symbol=item.glyph;card.setAttribute('aria-haspopup','dialog');
    suggestions.append(card);
  }
  modal=el('dialog','pc-dialog');modal.id='promptStudio';modal.setAttribute('aria-labelledby','pcTitle');
  modal.addEventListener('cancel',e=>{e.preventDefault();dismiss()});
  modal.addEventListener('keydown',e=>e.stopPropagation());
  menu=el('section','popup pc-popup');menu.id='responseChoices';menu.hidden=true;
  menu.setAttribute('aria-label','Formato della risposta');
  slash=el('div','pc-popup pc-slash');slash.id='slashMenu';slash.hidden=true;
  slash.setAttribute('role','listbox');slash.setAttribute('aria-label','Comandi rapidi');
  document.body.append(modal,menu,slash);
  prompt.addEventListener('input',commands);
  prompt.addEventListener('keydown',commandKey,true);
  prompt.addEventListener('compositionend',commands);
  prompt.addEventListener('click',()=>{if(!slash.hidden)commands()});
  prompt.addEventListener('blur',hideCommands);
  document.addEventListener('pointerdown',outside,true);
  document.addEventListener('focusin',outside,true);
  document.addEventListener('keydown',menuKey,true);
  window.addEventListener('resize',reposition);
  window.visualViewport?.addEventListener('resize',reposition);
  document.addEventListener('scroll',followAnchor,true);
  sync();
}
// Keep the app's attachment picker, permission checks and popup focus handling.
function initTools(){
  const attach=$('attach'),panel=$('attachments'),details=panel.querySelector('details');
  attach.replaceChildren(icon('plus'));
  attach.title='Allega file e apri strumenti';attach.setAttribute('aria-label',attach.title);
  panel.setAttribute('aria-label','File e strumenti');
  panel.querySelector('h2').textContent='File e strumenti';
  details.querySelector('summary').textContent='Formati e limiti dei file';
  details.querySelector('summary').after($('limits'),$('formats'));
  const actions=[
    ['Libreria prompt','library',book],
    ['Ricerca approfondita','research',research],
    ['Formato della risposta','auto',mode],
    ['Area di scrittura','note',null]
  ];
  for(const [name,glyph,target] of actions){
    const row=btn(name,glyph,()=>{
      if(!usable())return;
      // Let the owner close the popup before handing off focus.
      attach.click();attach.focus({preventScroll:true});
      if(target)target.click();else B.openCanvas();
    },'pc-action');
    row.dataset.action=target?.id||'canvas';
    if(target===research)row.lastChild.append(el('small','','Deep Research · confronta più fonti'));
    if(target===book)row.setAttribute('aria-haspopup','dialog');
    details.before(row);
  }
  attach.addEventListener('click',()=>{
    for(const row of panel.querySelectorAll('.pc-action')){
      if(row.dataset.action==='canvas')continue;
      const target=$(row.dataset.action);
      if(!target)continue;
      row.hidden=target.hidden;
      if(target===research)row.setAttribute('aria-pressed',target.getAttribute('aria-pressed'));
      if(target===mode)row.querySelector('span').textContent='Formato · '+styles.find(s=>s[0]===options.style)[1];
    }
    details.open=false;
  },true);
  details.addEventListener('toggle',()=>{
    if(panel.hidden)return;
    const top=attach.getBoundingClientRect().top-panel.offsetHeight-7;
    panel.style.top=Math.max(12,Math.min(innerHeight-panel.offsetHeight-12,top))+'px';
    if(details.open)details.scrollIntoView({block:'nearest'});
  });
  panel.addEventListener('keydown',e=>{
    if(!['ArrowDown','ArrowUp','Home','End'].includes(e.key))return;
    e.stopPropagation();e.preventDefault();
    const rows=[...panel.querySelectorAll('button:not([hidden]):enabled,summary')],i=rows.indexOf(document.activeElement);
    const n=e.key==='Home'?0:e.key==='End'?rows.length-1:(i+(e.key==='ArrowDown'?1:-1)+rows.length)%rows.length;
    rows[n].focus();
  });
}
function reset() {
  if(!B) return;
  dismiss();closeMenu();hideCommands();discardUndo();byChat.clear();
  owner=null;chatId=undefined;options=null;query='';category='';saved=null;loadError=null;loading=false;loadId++;
}
function sync() {
  if(!B) return;
  const user=B.getUser()?.user_id;
  if(user==null){if(owner!=null)reset();for(const n of [research,mode,book,improve])n.disabled=true;improve.hidden=research.hidden=notice.hidden=true;return}
  if(owner!==String(user)){reset();owner=String(user)}
  const id=B.getChatId();
  if(chatId!==id || !options) {
    if(chatId===null && id!=null){
      if(options?.research&&!byChat.has(id))byChat.set(id,options);
      byChat.delete(null);
    }
    chatId=id;closeMenu();hideCommands();dismiss();discardUndo();
    options=byChat.get(id) || {style:'auto',research:false};
    byChat.set(id,options);
  }
  research.hidden=!B.webAvailable();
  if(research.hidden)options.research=false;
  research.setAttribute('aria-pressed',String(options.research));
  notice.hidden=!options.research;
  const current=styles.find(s=>s[0]===options.style)||styles[0];
  if(mode.dataset.style!==current[0]){
    mode.dataset.style=current[0];mode.title='Risposta · '+current[1];mode.setAttribute('aria-label','Formato risposta · '+current[1]);
    mode.replaceChildren(icon(current[2]),el('span','',current[0]==='auto'?'Formato':current[1]),icon('down'));
  }
  for(const n of [research,mode,book,improve])n.disabled=prompt.disabled;
  improve.hidden=!prompt.value.trim();
  improve.disabled=prompt.disabled||B.isBusy();
  improve.title=improve.disabled?'Attendi la fine della risposta per migliorare il prompt':'Migliora prompt con IA';
  if(prior&&prior.after!==B.getText())discardUndo();
  if(prompt.disabled){closeMenu();hideCommands()}
}
function getOptions(){return {research:!!options?.research,style:options?.style||'auto'}}
function toggleResearch(){
  if(!usable()||research.hidden)return;
  options.research=!options.research;
  sync();B.focus();
}
function chooseStyle(id){
  if(!usable())return;
  options.style=id;sync();closeMenu();B.focus();
}
function outside(e) {
  if(!menu.hidden&&!menu.contains(e.target)&&!mode.contains(e.target))closeMenu();
  if(!slash.hidden&&e.target!==prompt&&!slash.contains(e.target))hideCommands();
}
function position(panel,source) {
  const box=source.getBoundingClientRect(),vp=window.visualViewport;
  const x=vp?.offsetLeft||0,y=vp?.offsetTop||0,w=vp?.width||innerWidth,h=vp?.height||innerHeight;
  const above=box.top-y-16,below=y+h-box.bottom-16;
  const up=above>=Math.min(panel.scrollHeight,300)||above>below;
  panel.style.maxHeight=Math.min(380,Math.max(108,up?above:below))+'px';
  panel.style.left=Math.max(x+10,Math.min(x+w-panel.offsetWidth-10,box.left))+'px';
  panel.style.top=Math.max(y+8,Math.min(y+h-panel.offsetHeight-8,up?box.top-panel.offsetHeight-7:box.bottom+7))+'px';
}
function reposition(){
  if(!menu.hidden)position(menu,mode);
  if(!slash.hidden)position(slash,prompt);
}
function followAnchor(e){if(e.target===$('work')||e.target===document)reposition()}
function closeMenu(focus=false){
  if(menu.hidden)return;
  menu.hidden=true;mode.setAttribute('aria-expanded','false');if(focus)mode.focus();
}
function toggleMenu(){
  if(!menu.hidden){closeMenu(true);return}
  if(!usable())return;
  hideCommands();menu.replaceChildren(el('h2','','Formato della risposta'));
  for(const [id,title,glyph,description] of styles) {
    const b=btn(title,glyph,()=>chooseStyle(id),'pc-choice');
    b.lastChild.append(el('small','',description));
    b.setAttribute('aria-pressed',String(id===options.style));
    if(id===options.style)b.append(icon('check'));
    menu.append(b);
  }
  menu.append(btn('Apri area di scrittura','note',()=>{closeMenu(true);B.openCanvas()},'pc-open'));
  mode.setAttribute('aria-expanded','true');menu.hidden=false;position(menu,mode);
  menu.querySelector('[aria-pressed=true]').focus({preventScroll:true});
}
function menuKey(e) {
  if(menu.hidden||e.isComposing)return;
  if(e.key==='Escape'){e.preventDefault();e.stopPropagation();closeMenu(true);return}
  if(!['ArrowDown','ArrowUp','Home','End'].includes(e.key))return;
  e.preventDefault();e.stopPropagation();
  const buttons=[...menu.querySelectorAll('button')],i=buttons.indexOf(document.activeElement);
  const n=e.key==='Home'?0:e.key==='End'?buttons.length-1:(i+(e.key==='ArrowDown'?1:-1)+buttons.length)%buttons.length;
  buttons[n].focus();
}
function discardUndo(){prior=null;undoRow.hidden=true}
function restoreOriginal(){
  if(!usable()||!prior||prior.after!==B.getText())return;
  const {before}=prior;discardUndo();B.setText(before);B.focus();
}
function hideCommands() {
  slash.hidden=true;slash.replaceChildren();prompt.removeAttribute('aria-activedescendant');
  prompt.removeAttribute('aria-controls');prompt.removeAttribute('aria-autocomplete');token=null;matches=[];
}
function commands(evt) {
  hideCommands();
  if(evt?.isComposing||!usable()||prompt.selectionStart!==prompt.selectionEnd)return;
  const tail=prompt.value.slice(0,prompt.selectionEnd).match(/(?:^|\n)(\/[a-z]*)$/i);
  if(!tail||prompt.selectionEnd!==prompt.value.length)return;
  token=tail[1];const key=token.slice(1).toLowerCase(),draft=prompt.value.slice(0,-token.length).trim();
  const choices=[
    ['prompt','Libreria prompt','library',openPrompts],
    ['ricerca',options.research?'Disattiva Deep Research':'Deep Research','research',toggleResearch,!research.hidden],
    ['grafico','Rispondi con un grafico','chart',()=>chooseStyle('chart')],
    ['scrivi','Modalità scrittura','writing',()=>chooseStyle('write')],
    ['codice','Modalità codice','code',()=>chooseStyle('code')],
    ['canvas','Apri area di scrittura','note',()=>B.openCanvas()],
    ['migliora','Migliora prompt con IA','improve',enhance,!B.isBusy()],
    ['salva','Salva un prompt personale','save',()=>editTemplate()],
    ['auto','Formato automatico','auto',()=>chooseStyle('auto')],
    ['confronta',library[0].title,'compare',()=>compose(library[0])],
    ['email',library[2].title,'mail',()=>compose(library[2])],
    ['verbale',library[9].title,'audio',()=>compose(library[9])],
    ['spiega',library[14].title,'study',()=>compose(library[14])],
    ['studio',library[15].title,'plan',()=>compose(library[15])],
    ['file','Allega file','plus',()=>$('pickFiles').click(),!$('attach').hidden]
  ];
  if(draft)choices.unshift(...choices.splice(6,2));
  matches=choices.filter(([command,,,,visible])=>visible!==false&&command.startsWith(key));
  if(!matches.length){hideCommands();return}
  for(const [i,[command,title,glyph]] of matches.entries()){
    const item=el('div','pc-command');item.id='pcCommand'+i;item.setAttribute('role','option');
    item.append(icon(glyph),el('span','',title),el('small','','/'+command));
    item.onpointerdown=e=>e.preventDefault();
    item.onclick=()=>runCommand(i);slash.append(item);
  }
  slash.hidden=false;prompt.setAttribute('aria-controls',slash.id);prompt.setAttribute('aria-autocomplete','list');
  position(slash,prompt);selectCommand(0);
}
function selectCommand(i){
  selected=i;
  [...slash.children].forEach((row,n)=>row.setAttribute('aria-selected',String(n===selected)));
  prompt.setAttribute('aria-activedescendant',slash.children[i].id);slash.children[i].scrollIntoView({block:'nearest'});
}
function runCommand(i) {
  if(!usable()||!token||!prompt.value.endsWith(token))return;
  const action=matches[i][3],text=prompt.value.slice(0,-token.length);
  hideCommands();B.setText(text);action();
}
function commandKey(e){
  if(slash.hidden||e.isComposing)return;
  if(['Enter','Tab','ArrowDown','ArrowUp','Escape'].includes(e.key)&&!e.altKey&&!e.ctrlKey&&!e.metaKey&&!e.shiftKey){
    e.preventDefault();e.stopImmediatePropagation();
    if(e.key==='Escape')hideCommands();
    else if(e.key==='Enter'||e.key==='Tab')runCommand(selected);
    else selectCommand((selected+(e.key==='ArrowDown'?1:-1)+matches.length)%matches.length);
  } else if(['ArrowLeft','ArrowRight','End','Home','Enter','Tab'].includes(e.key))hideCommands();
}

function dismiss(){
  ++ticket;controller?.abort();controller=null;
  if(modal.open)modal.close();modal.replaceChildren();
}
function screen(title,glyph,back=null) {
  ++ticket;controller?.abort();controller=null;closeMenu();hideCommands();
  const head=el('div','pc-head'),main=el('div','pc-main'),foot=el('div','pc-foot');
  const h=el('h2','',title);h.id='pcTitle';
  head.append(back?btn('Indietro','back',back,'icon',true):icon(glyph),h,btn('Chiudi','close',dismiss,'icon',true));
  modal.replaceChildren(head,main,foot);
  if(!modal.open)modal.showModal();
  modal.scrollTop=0;return {main,foot,head,id:ticket};
}
function field(name,control) {
  const box=el('label','pc-field');box.append(el('span','',name),control);return box;
}
function errorBox(){
  const p=el('p','pc-error');p.setAttribute('role','alert');return p;
}
function attention(node){node.focus({preventScroll:true})}
function openPrompts(){
  if(!usable())return;
  category='Tutti';query='';showLibrary(true);
}
function showLibrary(refresh=false,focusTitle=null) {
  const {main,foot,head}=screen('Libreria prompt','library');
  const filters=el('div','pc-filters'),input=el('input'),searchBox=el('label','pc-search');
  input.type='search';input.autocomplete='off';input.placeholder='Cerca un prompt';input.value=query;
  input.setAttribute('aria-label','Cerca prompt');searchBox.append(icon('search'),input);
  const tabs=el('div','pc-tabs');tabs.setAttribute('role','group');tabs.setAttribute('aria-label','Filtra i prompt');
  const groups=['Tutti','I miei',...new Set(library.map(p=>p.category))];
  for(const name of groups) {
    const b=btn(name,name==='I miei'?'save':null,()=>{
      category=name;drawList();b.scrollIntoView({block:'nearest',inline:'nearest'});
    },'pc-tab');tabs.append(b);
  }
  filters.append(searchBox,tabs);head.after(filters);
  main.classList.add('pc-library');
  const count=el('span','pc-count');count.setAttribute('role','status');
  foot.append(count,btn('Nuovo prompt','plus',()=>editTemplate(),'pc-btn pc-primary'));
  function drawList() {
    if(!main.isConnected)return;
    for(const [i,b] of [...tabs.children].entries())b.setAttribute('aria-pressed',String(groups[i]===category));
    const q=fold(query),personal=(saved||[]).map(p=>({...p,category:'I miei',glyph:'save',description:p.body}));
    const items=[...personal,...library].filter(p=>(category==='Tutti'||p.category===category)&&fold(p.title+' '+p.description+' '+p.body).includes(q));
    main.replaceChildren();main.scrollTop=0;
    count.textContent=items.length+' prompt';
    if(loading&&(category==='I miei'||category==='Tutti'))main.append(el('p','pc-wide pc-help','Carico i prompt personali…'));
    if(loadError&&(category==='I miei'||category==='Tutti')){
      const row=el('div','pc-wide pc-error');row.setAttribute('role','alert');
      row.append(el('span','',loadError),btn('Riprova',null,load,'pc-btn'));main.append(row);
    }
    if(!items.length&&(!['Tutti','I miei'].includes(category)||(!loading&&!loadError))) {
      const empty=el('div','pc-wide pc-empty');
      empty.append(icon(q?'search':'save'),el('strong','',q?'Nessun risultato':'Crea il tuo primo prompt'),
        el('p','pc-help',q?'Prova con un’altra parola o scegli Tutti.':'Salva una bozza o scrivi un modello con campi da compilare.'));
      main.append(empty);
    }
    for(const item of items) {
      const card=el('button','pc-card');card.type='button';card.dataset.symbol=item.glyph;
      const title=el('strong','',item.title),copy=el('span','pc-card-info');
      copy.append(title,el('small','',item.description));card.title=item.title;
      card.append(icon(item.glyph),copy);card.onclick=()=>compose(item,true);main.append(card);
      if(focusTitle===item.title){attention(card);card.scrollIntoView({block:'nearest'});focusTitle=null}
    }
  }
  async function load(){
    const requestId=++loadId;loading=true;loadError=null;drawList();
    try{
      const data=await B.request('/prompts');
      if(requestId===loadId&&sessionOK())saved=data.prompts;
    } catch(e){if(requestId===loadId)loadError=e.message}
    finally{if(requestId===loadId){loading=false;drawList()}}
  }
  input.oninput=()=>{query=input.value;drawList()};
  if(refresh||!saved||loading)load();else drawList();
  if(!matchMedia('(pointer:coarse)').matches&&!main.contains(document.activeElement))attention(input);
  tabs.querySelector('[aria-pressed=true]')?.scrollIntoView({block:'nearest',inline:'nearest'});
}
function studyControls(){
  const start=new Date(),end=new Date(start);end.setDate(end.getDate()+20);
  function dateControl(date){
    const input=el('input');input.type='date';
    input.value=[date.getFullYear(),String(date.getMonth()+1).padStart(2,'0'),String(date.getDate()).padStart(2,'0')].join('-');
    return input;
  }
  const time=el('select');
  for(const label of ['15 minuti','30 minuti','45 minuti','1 ora','1 ora e 30 minuti','2 ore'])time.add(new Option(label,label));
  time.value='30 minuti';
  return new Map([['Data di inizio',dateControl(start)],['Data di fine',dateControl(end)],['Tempo al giorno',time]]);
}
function compose(item,fromLibrary=false) {
  if(!usable())return;
  const original=B.getText(),{main,foot}=screen(item.title,item.glyph,fromLibrary?()=>showLibrary(false,item.title):null);
  const names=variables(item.body),inputs=new Map(),error=errorBox();
  const presets=item.form==='studyPlan'?studyControls():new Map();
  const preview=el('div','pc-preview');preview.tabIndex=0;preview.setAttribute('role','region');preview.setAttribute('aria-label','Anteprima del prompt');
  const dateFormat=new Intl.DateTimeFormat('it-IT',{dateStyle:'long',timeZone:'UTC'});
  function displayValue(name){
    const input=inputs.get(name);
    return input.type==='date'&&input.valueAsDate?dateFormat.format(input.valueAsDate):input.value.trim();
  }
  function validDates(){
    if(!presets.size)return true;
    const start=presets.get('Data di inizio'),end=presets.get('Data di fine');
    end.min=start.value;
    const valid=!end.validity.rangeUnderflow;
    end.setAttribute('aria-invalid',String(!valid));
    if(!valid)error.textContent='Scegli una data di fine uguale o successiva a quella di inizio.';
    return valid;
  }
  const submit=btn(original.trim()?'Aggiungi alla bozza':'Inserisci nel messaggio','arrow',insert,'pc-btn pc-primary');
  function text(){return item.body.replace(fields,(all,name)=>displayValue(name.trim())||all)}
  function showPreview(){
    const rich=document.createDocumentFragment();let pos=0;
    for(const match of item.body.matchAll(fields)){
      const name=match[1].trim(),value=displayValue(name);
      rich.append(item.body.slice(pos,match.index),el('mark',value?'pc-filled':'',value||name));pos=match.index+match[0].length;
    }
    rich.append(item.body.slice(pos));preview.replaceChildren(rich);error.textContent='';validDates();
  }
  function insert() {
    for(const control of inputs.values())if(!control.value.trim()){error.textContent='Completa i campi per inserire il prompt.';control.focus();return}
    if(!validDates()){presets.get('Data di fine').focus();return}
    const result=text()+(original.trim()?'\n\n'+original:'');
    if(result.length>limit()){error.textContent='Il testo supera il limite di '+limit()+' caratteri. Accorcia la bozza o i campi.';return}
    if(!usable()||B.getText()!==original){error.textContent='La bozza è cambiata. Riapri il prompt per usare il testo aggiornato.';return}
    dismiss();B.setText(result);
    if(options.style==='auto'&&item.glyph==='chart')chooseStyle('chart');
    B.focus();
  }
  if(names.length) {
    const form=el('form','pc-fields');form.autocomplete='off';form.onsubmit=e=>{e.preventDefault();insert()};
    for(const name of names){
      const input=presets.get(name)||el('input');
      if(!presets.has(name)){input.placeholder=samples[name]||'Inserisci un valore';input.maxLength=2000}
      input.required=true;input.oninput=showPreview;
      if(!presets.has(name))input.onkeydown=e=>{if(e.key==='Enter'&&!e.isComposing){e.preventDefault();const next=[...inputs.values()][names.indexOf(name)+1];if(next)next.focus();else insert()}};
      inputs.set(name,input);form.append(field(name,input));
    }
    if(presets.size)form.classList.add('pc-study');
    main.append(form,el('div','pc-label','Anteprima'));
  }
  main.append(preview);showPreview();
  if(item.glyph==='research'&&!options.research)main.append(el('p','pc-help',research.hidden?'La ricerca sul web non è disponibile per questo account.':'Strata cerca le fonti automaticamente. Per un rapporto più esteso scegli Deep Research.'));
  if(item.glyph==='chart'&&options.style==='auto')main.append(el('p','pc-help','Formato Grafico. Puoi cambiarlo prima dell’invio.'));
  if(original.trim())main.append(el('p','pc-help','Il testo della bozza verrà mantenuto sotto il prompt.'));
  main.append(error);
  if(item.id)foot.append(btn('Modifica','writing',()=>editTemplate(item)));
  else foot.append(btn('Libreria','library',()=>showLibrary(false,item.title)));
  foot.append(submit);attention(inputs.values().next().value||submit);
}
function editTemplate(item=null) {
  if(!usable())return;
  const back=()=>item?compose(item,true):showLibrary();
  const {main,foot,id}=screen(item?'Modifica prompt':'Nuovo prompt','save',back);
  const title=el('input'),body=el('textarea'),help=el('p','pc-help','Usa {{Argomento}} per creare un campo compilabile. Lo stesso nome userà sempre lo stesso valore.');
  const error=errorBox(),count=el('small','pc-count'),save=btn('Salva prompt','save',()=>write(false),'pc-btn pc-primary');
  title.maxLength=100;title.value=item?.title||'';title.placeholder='Un nome per ritrovarlo';title.autocomplete='off';
  body.rows=7;body.maxLength=8000;body.value=item?.body??B.getText();body.placeholder='Spiegami {{Argomento}} con un esempio concreto.';
  function update(){
    count.textContent=body.value.length.toLocaleString('it-IT')+' / 8.000';
    error.textContent=body.value.length>8000?'La bozza è troppo lunga. Riduci il testo qui per salvarlo.':'';
  }
  body.oninput=update;update();
  main.append(field('Titolo',title),field('Prompt',body),help,count,error);
  if(item)foot.append(btn('Elimina','remove',confirmRemove,'pc-btn pc-danger'));
  else foot.append(btn('Annulla',null,back));
  foot.append(save);attention(title);
  function confirmRemove(){
    foot.replaceChildren(btn('Annulla',null,()=>{foot.replaceChildren(btn('Elimina','remove',confirmRemove,'pc-btn pc-danger'),save);attention(save)}),
      btn('Conferma eliminazione','remove',()=>write(true),'pc-btn pc-danger'));
    attention(foot.firstChild);
  }
  async function write(remove){
    const data={title:title.value.trim(),body:body.value.trim()};
    if(!remove&&(!data.title||!data.body||data.body.length>8000)){
      error.textContent='Inserisci un titolo e un prompt da 1 a 8.000 caratteri.';(!data.title?title:body).focus();return;
    }
    for(const b of foot.children)b.disabled=true;
    title.disabled=body.disabled=true;
    try{
      await B.request('/prompts'+(item?'/'+encodeURIComponent(item.id):''),remove?'DELETE':item?'PATCH':'POST',remove?undefined:data);
      if(!sessionOK()||id!==ticket)return;
      category='I miei';query='';showLibrary(true,remove?null:data.title);
    } catch(e) {
      if(id===ticket){error.textContent=e.message;for(const b of foot.children)b.disabled=false;title.disabled=body.disabled=false}
    }
  }
}

function enhance() {
  if(!usable()||B.isBusy())return;
  const before=B.getText(),{main,foot,id}=screen('Migliora prompt','improve'),error=errorBox();
  const draft=el('textarea'),result=el('textarea'),progress=el('div','pc-progress');
  draft.rows=5;draft.value=before;draft.readOnly=!!before.trim();draft.placeholder='Scrivi cosa vorresti chiedere…';
  result.rows=7;result.maxLength=limit();progress.setAttribute('role','status');
  const label=field('Bozza originale',draft),proposed=field('Proposta modificabile',result);
  proposed.hidden=true;
  const cancel=btn('Annulla',null,()=>{dismiss();B.focus()});
  const run=btn('Migliora con IA','improve',generate,'pc-btn pc-primary');
  const accept=btn('Usa proposta','check',()=>{
    if(!result.value.trim()||result.value.length>limit()){error.textContent='Verifica la lunghezza della proposta.';result.focus();return}
    if(!usable()||B.getText()!==before){error.textContent='La bozza è cambiata. Copia la proposta prima di chiudere.';return}
    const after=result.value.trim();dismiss();B.setText(after);prior={before,after};undoRow.hidden=false;B.focus();
  },'pc-btn pc-primary');
  const help=el('p','pc-help','Strata riceve solo il testo della bozza, senza file né cronologia.');
  main.append(label,help,progress,proposed,error);foot.append(cancel,run);
  if(before.trim())generate();else attention(draft);
  async function generate(){
    if(!draft.value.trim()||draft.value.length>24000){error.textContent='Inserisci un testo da 1 a 24.000 caratteri.';draft.focus();return}
    progress.textContent='Sto rielaborando la bozza…';error.textContent='';run.disabled=true;draft.readOnly=true;
    controller=new AbortController();const {signal}=controller;attention(cancel);
    try {
      const improved=await B.assist({action:'improve',text:draft.value},signal);
      if(id!==ticket||signal.aborted||!sessionOK())return;
      if(!improved?.trim())throw Error('Il modello non ha proposto un testo. Riprova.');
      progress.textContent='';proposed.hidden=false;help.hidden=true;result.value=improved;
      foot.replaceChildren(cancel,accept);attention(accept);
    } catch(e) {
      if(id!==ticket||signal.aborted)return;
      progress.textContent='';error.textContent=e.message;run.disabled=false;draft.readOnly=!!before.trim();attention(run);
    } finally {if(id===ticket)controller=null}
  }
}
window.StrataComposer={init,getOptions,sync,openPrompts,reset};
})();
