// Progressive enhancement of sanitized GFM tables. No data leaves this document.
(() => {
'use strict';
const NS='http://www.w3.org/2000/svg';
const icons={
 bar:'M4 20V10h3v10zM10.5 20V4h3v16zM17 20v-7h3v7z',
 line:'M3 17 9 9l5 4 7-9',
 area:'M3 19v-5l6-8 5 5 7-7v15z',
 ring:'M10 3a9 9 0 1 0 11 11h-5a4 4 0 1 1-6-6zM14 3v5a4 4 0 0 1 2 2h5a9 9 0 0 0-7-7z',
 table:'M3 5h18v14H3zM3 10h18M3 14.5h18M10 10v9',
 download:'M4 15v4h16v-4M7 10l5 5 5-5M12 15V3',
 expand:'M4 9V4h5M15 4h5v5M20 15v5h-5M9 20H4v-5',
 close:'M6 6l12 12M6 18 18 6'
};
const names={bar:'Barre',line:'Linee',area:'Area',ring:'Ciambella',table:'Tabella'};
function element(tag,cls='',text){
 const node=document.createElement(tag);
 if(cls)node.className='sc-'+cls;
 if(text!=null)node.textContent=text;
 return node;
}
function svg(tag,attrs={},text){
 const node=document.createElementNS(NS,tag);
 for(const k in attrs)node.setAttribute(k,attrs[k]);
 if(text!=null)node.textContent=text;
 return node;
}
function icon(type){
 const node=svg('svg',{viewBox:'0 0 24 24',fill:'none',stroke:'currentColor','stroke-width':1.75,'stroke-linecap':'round','stroke-linejoin':'round','aria-hidden':true});
 node.append(svg('path',{d:icons[type]}));
 return node;
}
function label(node,text){node.title=text;node.setAttribute('aria-label',text)}
function button(text,symbol,action){
 const b=element('button','button');b.type='button';label(b,text);
 if(symbol)b.append(icon(symbol));
 b.addEventListener('click',action);return b;
}
const tidy=text=>text.trim().replace(/\s+/g,' ');
const short=(text,n)=>text.length>n?text.slice(0,Math.max(1,n-1))+'…':text;
const money={EUR:'€',EURO:'€',USD:'$',GBP:'£',JPY:'¥'};
const unitName=text=>money[text.toUpperCase()]||text;
const headerUnit=/(?:^|[\s/])([€£$¥%]|EUR|GBP|USD|JPY|°[CF]|m?s|[kMGTP]?i?[bB](?:\/s)?|[kmMG]?Hz|[kM]?Wh?|[kM]?g|[ckm]?m[²³]?|km\/h|[mµ]?l|min|fps)$/;
function header(name){
 const bracket=name.match(/[([]\s*([^()[\]]+?)\s*[)\]]$/);
 return unitName(bracket?.[1]||name.match(headerUnit)?.[1]||'');
}
// A single dot followed by three digits defaults to Italian grouping except
// for values below one. A decimal dot elsewhere in the column disambiguates it.
function readNumber(raw,dotDecimal,commaGrouping){
 if(/^(?:[-–—…]|n\/?a|n\.?\s?d\.?|null|nessun dato)?$/i.test(raw))return null;
 let text=raw.replace(/\u2212/g,'-');
 const accounting=/^\(.+\)$/.test(text);
 if(accounting)text=text.slice(1,-1).trim();
 const m=text.match(/^([+-]?)\s*(€|£|\$|¥|EUR|GBP|USD|JPY)?\s*([+-]?)\s*((?:\d[\d.,'’ ]*|[.,]\d+)(?:[eE][+-]?\d+)?)\s*([%‰€£$¥°µμ\p{L}][\p{L}µμ/²³·°%‰\d.-]{0,15})?$/u);
 if(!m||(m[1]&&m[3])||(accounting&&(m[1]||m[3]))||(m[2]&&m[5]))return false;
 let number=m[4].trim();
 if(/[ '’]/.test(number)){
  if(!/^\d{1,3}([ '’]\d{3})+([,.]\d+)?$/.test(number))return false;
  number=number.replace(/[ '’]/g,'');
 }
 if(commaGrouping&&/^[1-9]\d{0,2},\d{3}$/.test(number))number=number.replace(',','');
 else if(/^\d{1,3}(,\d{3})+\.\d+$/.test(number))number=number.replaceAll(',','');
 else if(/^\d{1,3}(,\d{3}){2,}$/.test(number))number=number.replaceAll(',','');
 else if(/^\d{1,3}(\.\d{3})+,\d+$/.test(number)||/^\d{1,3}(\.\d{3}){2,}$/.test(number)||(!dotDecimal&&/^[1-9]\d{0,2}\.\d{3}$/.test(number)))number=number.replaceAll('.','');
 if(!/^(?:\d+(?:[,.]\d+)?|[,.]\d+)(?:[eE][+-]?\d+)?$/.test(number))return false;
 const value=Number(number.replace(',','.'))*(accounting||m[1]==='-'||m[3]==='-'?-1:1);
 if(!Number.isFinite(value)||Math.abs(value)>Number.MAX_SAFE_INTEGER||(value!==0&&Math.abs(value)<1e-12))return false;
 return {value,unit:unitName(m[2]||m[5]||'')};
}
function extract(table){
 if(table.tHead?.rows.length!==1||table.tBodies.length!==1||table.rows.length<3||table.rows.length>121||
    table.querySelector('table,br,del,s,sup,sub')||table.rows[0].cells.length>12)return;
 const [headers,...rows]=[...table.rows].map(row=>[...row.cells].map(cell=>tidy(cell.textContent)));
 if(headers.length<2||headers.some(h=>!h||h.length>100)||new Set(headers).size!==headers.length||
    rows.some(row=>row.length!==headers.length||!row[0]||row.some(v=>v.length>150)))return;
 const labels=rows.map(row=>row[0]);
 if(new Set(labels).size!==labels.length)return;
 const series=[];
 for(let col=1;col<headers.length;col++){
  const name=headers[col],raw=rows.map(row=>row[col]);
  if(/^(?:id|codice|cap|sku|anno|year|n[.°]?|rank|posizione|#)$/i.test(name))continue;
  // Read ambiguous 1,000 / 1.000 using evidence from the whole column.
  // A grouped decimal (2,500.00) and repeated grouping also establish the locale.
  // If neither convention is clear, keep the Italian default.
  const english=raw.some(v=>/(?:^|[^\d.,])(?:0\.\d+|\d+\.(?:\d{1,2}|\d{4,})|\d{1,3}(?:,\d{3})+(?:\.\d+|,\d{3}))(?:$|[^\d.,])/.test(v));
  const italian=raw.some(v=>/(?:^|[^\d.,])(?:0,\d+|\d+,(?:\d{1,2}|\d{4,})|\d{1,3}(?:\.\d{3})+(?:,\d+|\.\d{3}))(?:$|[^\d.,])/.test(v));
  const parsed=raw.map(v=>readNumber(v,english,english&&!italian)),valid=parsed.filter(Boolean);
  if(parsed.includes(false)||valid.length<2)continue;
  const units=new Set(valid.map(item=>item.unit).filter(Boolean)),hint=header(name);
  if(units.size>1||(hint&&units.size&&!units.has(hint)))continue;
  const unit=valid.find(item=>item.unit)?.unit||hint;
  const values=parsed.map(item=>item?.value??null);
  series.push({name,unit,values,raw,index:series.length});
 }
 if(!series.length||series.length>6)return;
 const time=/^(?:data|mese|anno|periodo|ora|giorno|settimana|trimestre|semestre|tempo|date|month|year|week|time|day)\b/i.test(headers[0])||labels.every(v=>/^(?:19|20)\d{2}([-/]\d\d?){0,2}$/.test(v));
 return {headers,rows,labels,series,time,hasNotes:series.length<headers.length-1||!!table.querySelector('a')};
}
function canRing({labels,series,time}){
 if(time||series.length!==1||labels.length>8||labels.some(v=>/^(?:totale?|subtotale?|somma|media|average|mean)\b/i.test(v)))return false;
 const {unit,values}=series[0];
 return values.every(v=>v!==null&&v>=0)&&values.filter(v=>v>0).length>1&&
     (unit!=='%'||Math.abs(values.reduce((a,b)=>a+b,0)-100)<0.05);
}
function download(name,mime,contents){
 const url=URL.createObjectURL(new Blob([contents],{type:mime})),a=element('a');
 a.href=url;a.download='strata-'+name;a.click();setTimeout(()=>URL.revokeObjectURL(url),30000);
}
function csv({headers,rows}){
 const quote=value=>{
  // CSV quoting alone does not neutralize spreadsheet formulas.
  if(/^[\s\p{Cf}]*[=+\-@＝＋－＠]/u.test(value)&&!/^[-+]?\d+(?:[.,]\d+)?$/.test(value))value="'"+value;
  return '"'+value.replaceAll('"','""')+'"';
 };
 download('dati.csv','text/csv;charset=utf-8','\ufeff'+[headers,...rows].map(row=>row.map(quote).join(';')).join('\r\n'));
}
const compact=new Intl.NumberFormat('it-IT',{notation:'compact',maximumFractionDigits:2});
const decimal=new Intl.NumberFormat('it-IT',{maximumSignificantDigits:6});
function format(value){
 const n=Math.abs(value);
 if(n>=1e12||n>0&&n<1e-4)return value.toExponential(1).replace('.',',');
 return (n>=1e5?compact:decimal).format(value);
}
const color=i=>'var(--sc-color'+i+')';
const addText=(s,x,y,txt,size=12,anchor='middle',fill='var(--weak)')=>
 s.append(svg('text',{x,y,fill,'font-size':size,'text-anchor':anchor},txt));
function scale(series){
 const values=series.flatMap(s=>s.values.filter(v=>v!=null));
 const minimum=Math.min(0,...values),maximum=Math.max(0,...values);
 const rough=(maximum-minimum||1)/4,order=10**Math.floor(Math.log10(rough));
 const step=[1,2,2.5,5,10].find(n=>n*order>=rough)*order;
 const lo=Math.floor(minimum/step),hi=Math.ceil(maximum/step)||(!minimum?4:0);
 return Array.from({length:hi-lo+1},(_,i)=>(i+lo)*step);
}
function pointText(s,i){
 const raw=s.raw[i];
 return s.values[i]===null?'Dato mancante':raw+(s.unit&&!raw.includes(s.unit)&&!s.name.includes(s.unit)&&!/[€£$¥]|EUR|USD|GBP|JPY/.test(raw)?' '+s.unit:'');
}

let serial=0;
function cartesian(s,w,h,mode,labels,series){
 const ticks=scale(series),size=w<400?11:12;
 const x0=12+Math.max(...ticks.map(tick=>format(tick).length))*size*.66;
 const x1=w-10,y0=15,y1=h-34;
 const step=(x1-x0)/labels.length;
 const x=i=>x0+(i+.5)*step;
 const y=value=>y1-(value-ticks[0])/(ticks.at(-1)-ticks[0])*(y1-y0);
 for(const tick of ticks){
  s.append(svg('line',{x1:x0,x2:x1,y1:y(tick),y2:y(tick),stroke:tick?'var(--line)':'var(--border)','stroke-dasharray':tick?'4 4':'none'}));
  addText(s,x0-9,y(tick)+4,format(tick),size,'end');
 }
 const maxLength=Math.min(13,Math.max(...labels.map(v=>v.length)));
 const labelSpace=Math.max(35,Math.ceil(maxLength*size*.62)+9);
 const stride=Math.max(1,Math.ceil(labelSpace/step));
 for(let i=0;i<labels.length;i+=stride){
  const n=Math.max(3,Math.floor((step*stride-8)/(.62*size)));
  const text=short(labels[i],Math.min(maxLength,n));
  const half=text.length*size*.32;
  addText(s,Math.min(w-half-1,Math.max(x(i),half+1)),h-9,text,size);
 }
 const overlay=svg('g',{visibility:'hidden','data-cursor':''});
 const cursor=svg('line',{y1:y0,y2:y1,stroke:'var(--weak)','stroke-dasharray':'3 4','stroke-width':1});
 overlay.append(cursor);
 for(const [index,item] of series.entries()){
  const {values}=item,ink=color(item.index);
  if(mode==='bar'){
   const width=Math.min(52,step*.73/series.length),gap=Math.min(width*.14,3);
   values.forEach((v,i)=>{
    if(v===null||v===0)return;
    const left=x(i)+width*(index-series.length/2)+gap/2,right=left+width-gap;
    const top=y(v),bottom=y(0),r=Math.min((right-left)/2,Math.abs(top-bottom)/2,5);
    const near=top+Math.sign(v)*r;
    s.append(svg('path',{d:'M'+left+' '+bottom+'V'+near+'Q'+left+' '+top+' '+(left+r)+' '+top+'H'+(right-r)+'Q'+right+' '+top+' '+right+' '+near+'V'+bottom+'Z',fill:ink}));
   });
   continue;
  }
  const id='sc-fill-'+(++serial);
  if(mode==='area'){
   const gradient=svg('linearGradient',{id,x1:0,x2:0,y1:0,y2:1});
   for(const [offset,alpha] of [[0,.31],[1,.035]])gradient.append(svg('stop',{offset,'stop-color':ink,'stop-opacity':alpha}));
   s.append(gradient);
  }
  // Start a new path after each missing observation. No interpolation across gaps.
  let start=0;
  while(start<values.length){
   if(values[start]===null){start++;continue}
   let end=start,path='M'+x(start)+' '+y(values[start]);
   while(end+1<values.length&&values[end+1]!==null){end++;path+='L'+x(end)+' '+y(values[end])}
   if(mode==='area')s.append(svg('path',{d:path+'V'+y(0)+'H'+x(start)+'Z',fill:'url(#'+id+')'}));
   s.append(svg('path',{d:path,fill:'none',stroke:ink,'stroke-width':2.6,'stroke-linecap':'round','stroke-linejoin':'round'}));
   if(step>16||start===end)for(let i=start;i<=end;i++){
    s.append(svg('circle',{cx:x(i),cy:y(values[i]),r:3.6,fill:ink,stroke:'var(--panel)','stroke-width':1.6}));
   }
   start=end+1;
  }
 }
 s.append(overlay);
 return {
  hit:(px)=>Math.max(0,Math.min(labels.length-1,Math.floor((px-x0)/step))),
  mark(i){
   overlay.replaceChildren(cursor);
   overlay.setAttribute('visibility',i<0?'hidden':'visible');
   cursor.setAttribute('x1',x(i));cursor.setAttribute('x2',x(i));
   if(i>=0&&mode!=='bar')for(const item of series)if(item.values[i]!==null)
    overlay.append(svg('circle',{cx:x(i),cy:y(item.values[i]),r:5.5,stroke:'var(--panel)',fill:color(item.index),'stroke-width':2}));
   return x(i);
  }
 };
}
function ring(s,w,h,labels,series){
 const values=series[0].values,total=values.reduce((a,b)=>a+b,0);
 const cx=w/2,cy=h/2,r=Math.min(cx,cy)*.72;
 const segments=[],angles=[];
 let angle=0;
 for(const [i,v] of values.entries()){
  const start=angle;angle+=v/total*2*Math.PI;
  angles.push(angle);
  if(!v)continue;
  const point=a=>(cx+Math.sin(a)*r)+' '+(cy-Math.cos(a)*r);
  const gap=Math.min(.015,(angle-start)*.1);
  const path=svg('path',{d:'M'+point(start+gap)+'A'+r+' '+r+' 0 '+(angle-start-gap*2>Math.PI?1:0)+' 1 '+point(angle-gap),fill:'none',stroke:color(i),'stroke-width':r*.42});
  segments[i]=path;s.append(path);
 }
 const amount=format(total)+(series[0].unit?' '+series[0].unit:'');
 addText(s,cx,cy-7,'Totale',12);
 addText(s,cx,cy+18,amount,Math.min(21,Math.floor(r*2/amount.length)),'middle','var(--text)');
 return {
  hit(px,py){
   const a=(Math.atan2(px-cx,cy-py)+2*Math.PI)%(2*Math.PI);
   return angles.findIndex(end=>a<end);
  },
  mark(i){
   segments.forEach((path,index)=>path.setAttribute('opacity',i<0||index===i?1:.4));
   return i<0?cx:cx+Math.sin(((angles[i-1]||0)+angles[i])/2)*r;
  }
 };
}
function exportSvg(source,title,keys){
 const clone=source.cloneNode(true),w=source.viewBox.baseVal.width,h=source.viewBox.baseVal.height;
 clone.querySelector('[data-cursor]')?.remove();
 clone.querySelectorAll('path[opacity]').forEach(p=>p.removeAttribute('opacity'));
 const width=Math.max(620,w+52),height=h+75+22*keys.length;
 const out=svg('svg',{width,height,viewBox:'0 0 '+width+' '+height,'font-family':'DM Sans, Arial, sans-serif'});
 out.append(svg('rect',{width,height,fill:'var(--panel)'}));
 addText(out,24,31,short(title,Math.floor(width/11)-4),17,'start','var(--text)');
 const plot=svg('g',{transform:'translate('+(width-w)/2+' 42)'});
 plot.append(...clone.childNodes);out.append(plot);
 keys.forEach(({text,ink},i)=>{
  const y=h+65+22*i;
  out.append(svg('circle',{cx:29,cy:y-4,r:4,fill:ink}));
  addText(out,41,y,short(text,Math.floor(width/8)-8),13,'start','var(--text)');
 });
 const css=getComputedStyle(source);
 for(const node of out.querySelectorAll('*'))for(const attr of [...node.attributes]){
  const m=attr.value.match(/^var\((--[\w-]+)\)$/);
  if(m)node.setAttribute(attr.name,css.getPropertyValue(m[1]).trim());
 }
 download('grafico.svg','image/svg+xml;charset=utf-8',new XMLSerializer().serializeToString(out));
}
function mount(wrap,data,requested){
 const {labels,series,headers}=data;
 const title=series.map(item=>item.name).join(' · ')+' per '+headers[0];
 const initial=data.time&&labels.length>2?'line':'bar';
 const card=element('section','card'),body=element('div','body'),dialog=element('dialog','dialog');
 card.setAttribute('aria-label','Dati per '+headers[0]);dialog.setAttribute('aria-label',title);
 const toolbar=element('div','toolbar'),types=element('div','types'),legend=element('div','legend');
 const figure=element('div','figure'),plot=element('div','plot'),tip=element('div','tip');
 const foot=element('div','foot'),info=element('span','info'),modes=new Map();
 const main=element('div','main'),keybox=element('div','keys');
 let mode=requested||!data.hasNotes?initial:'table',active=series.filter(item=>item.unit===series[0].unit);
 let pos=0,graph,chart,keys=[],width=0;
 types.setAttribute('role','group');types.setAttribute('aria-label','Visualizzazione');
 for(const type of ['bar','line','area','ring','table']){
  if(type==='ring'&&!canRing(data))continue;
  const b=button(names[type],type,()=>{mode=type;update()});
  modes.set(type,b);types.append(b);
 }
 const saveCSV=button('Scarica dati CSV','download',()=>csv(data));saveCSV.append('CSV');
 const saveSVG=button('Scarica grafico SVG','download',()=>exportSvg(graph,active.map(acronym).join(' · ')+' per '+headers[0],keys));saveSVG.append('SVG');
 const expand=button('Ingrandisci','expand',()=>{
  if(dialog.open){dialog.close();return}
  card.style.height=card.offsetHeight+'px';dialog.append(body);
  label(expand,'Chiudi vista ingrandita');expand.replaceChildren(icon('close'));
  dialog.showModal();expand.focus();render();
 });
 dialog.addEventListener('keydown',event=>event.stopPropagation());
 dialog.addEventListener('close',()=>{
  card.prepend(body);card.style.height='';label(expand,'Ingrandisci');expand.replaceChildren(icon('expand'));
  render();expand.focus({preventScroll:true});
 });
 dialog.addEventListener('click',event=>{if(event.target===dialog)dialog.close()});
 toolbar.append(types,expand);foot.append(info,saveCSV,saveSVG);
 plot.tabIndex=0;
 for(const [attr,value] of Object.entries({role:'slider','aria-label':'Esplora i dati con le frecce','aria-valuemin':1,'aria-valuemax':labels.length}))plot.setAttribute(attr,value);
 tip.setAttribute('aria-hidden',true);tip.hidden=true;
 figure.append(plot,tip);main.append(legend,figure,keybox);
 wrap.replaceWith(card);card.append(body,dialog);body.append(toolbar,main,wrap,foot);
 const dots=(ink)=>{const dot=element('span','dot');dot.style.backgroundColor=ink;return dot};
 function acronym(item){return item.name+(item.unit&&!header(item.name)?' ('+item.unit+')':'')}
 const toggles=series.map(item=>{
  const b=button(acronym(item),null,()=>{
   if(active.includes(item)){
    if(active.length>1)active=active.filter(s=>s!==item);
    else return;
   }else if(active[0].unit!==item.unit)active=[item];
   else active=series.filter(s=>s===item||active.includes(s));
   update();
  });
  b.append(dots(color(item.index)),element('span','name',acronym(item)));
  if(series.length===1)b.tabIndex=-1;
  legend.append(b);return b;
 });
 function readings(i){
  return active.map(s=>({ink:mode==='ring'?color(i):color(s.index),text:acronym(s)+' · '+pointText(s,i)}));
 }
 function aria(){
  plot.setAttribute('aria-valuenow',pos+1);
  plot.setAttribute('aria-valuetext',labels[pos]+', '+readings(pos).map(d=>d.text).join(', '));
 }
 function show(i){
  if(!chart||i<0)return;
  pos=i;aria();
  const x=chart.mark(i);tip.replaceChildren(element('strong','category',labels[i]));
  for(const entry of readings(i)){
   const row=element('span','value');row.append(dots(entry.ink),element('span','raw',entry.text));tip.append(row);
  }
  tip.hidden=false;
  tip.style.left=Math.max(0,Math.min(width-tip.offsetWidth,x>width/2?x-tip.offsetWidth-12:x+12))+'px';
 }
 function hide(){tip.hidden=true;chart?.mark(-1)}
 function render(){
  if(mode==='table'||!plot.clientWidth)return;
  width=plot.clientWidth;
  const height=plot.clientHeight;
  graph=svg('svg',{viewBox:'0 0 '+width+' '+height,'aria-hidden':true,'font-family':'inherit'});
  chart=mode==='ring'?ring(graph,width,height,labels,active):cartesian(graph,width,height,mode,labels,active);
  plot.replaceChildren(graph);aria();
  if(plot.matches(':focus-visible'))show(pos);else hide();
 }
 function update(){
  const table=mode==='table',donut=mode==='ring';wrap.hidden=!table;main.hidden=table;saveSVG.hidden=table;
  for(const [key,b] of modes){
   b.setAttribute('aria-pressed',mode===key);
   if(b.lastChild.nodeType===3)b.lastChild.remove();
   if(key===mode)b.append(names[key]);
  }
  for(const [i,b] of toggles.entries()){
   const selected=active.includes(series[i]);
   b.setAttribute('aria-pressed',selected);b.setAttribute('aria-disabled',selected&&active.length===1);
   b.title=acronym(series[i])+(selected?'':series[i].unit!==active[0].unit?' · Cambia scala':' · Mostra serie');
  }
  const item=active[0];
  const total=donut?item.values.reduce((a,b)=>a+b,0):0;
  keys=donut?labels.map((v,i)=>{
   const share=(item.values[i]/total).toLocaleString('it-IT',{style:'percent',maximumFractionDigits:1});
   return {text:v+' · '+pointText(item,i)+(item.unit==='%'?'':' ('+share+')'),ink:color(i)};
  }):active.map(s=>({text:acronym(s),ink:color(s.index)}));
  legend.classList.toggle('sc-ring',donut);
  keybox.hidden=!donut;keybox.replaceChildren();
  if(donut)keys.forEach(({text,ink},i)=>{
   const key=button(text,null,()=>show(i));
   key.addEventListener('blur',hide);key.append(dots(ink),element('span','name',text));keybox.append(key);
  });
  legend.classList.toggle('sc-single',series.length===1);
  info.textContent=headers[0]+' · '+labels.length+' righe';info.title=info.textContent;
  hide();render();
 }
 function hover(event){
  if(!chart)return;
  const rect=plot.getBoundingClientRect();
  show(chart.hit(event.clientX-rect.left,event.clientY-rect.top));
 }
 plot.addEventListener('pointermove',e=>{if(e.pointerType!=='touch')hover(e)});
 plot.addEventListener('pointerdown',hover);
 plot.addEventListener('pointerleave',e=>{if(e.pointerType!=='touch'&&!plot.matches(':focus-visible'))hide()});
 plot.addEventListener('focus',()=>show(pos));plot.addEventListener('blur',hide);
 plot.addEventListener('keydown',event=>{
  const {key}=event;
  const next={ArrowLeft:pos-1,ArrowDown:pos-1,ArrowRight:pos+1,ArrowUp:pos+1,Home:0,End:labels.length-1};
  if(key==='Escape'&&!tip.hidden){event.preventDefault();event.stopPropagation();hide();return}
  if(!Object.hasOwn(next,key))return;
  event.preventDefault();show(Math.min(labels.length-1,Math.max(0,next[key])));
 });
 update();
 new ResizeObserver(render).observe(plot);
}
function enhance(answer,message={}){
 if(message.plain===true||message.status==='streaming'||message.role==='user')return;
 // A rejected inline table must stay readable, including links, citations
 // and any extra cells the proposed chart did not represent.
 if(message.events?.some?.(e=>e?.kind==='rich'&&e.action==='render'&&e.automatic===true&&e.inline==='table'))return;
 for(const wrap of [...answer.querySelectorAll('.tablewrap')].slice(0,8)){
  if(wrap.closest('.sc-card,.si-root'))continue;
  const table=wrap.querySelector(':scope > table');
  if(!table)continue;
  const data=extract(table);
  if(data)mount(wrap,data,message.style==='chart');
 }
}
window.StrataCharts=Object.freeze({enhance,extract});
})();
