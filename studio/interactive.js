'use strict';
// Strata Rich UI 1.0. Only registered controls can write to local state.
// The original snapshot stays immutable. No form values go to Web Storage.
window.StrataInteractive = (() => {
  let host, serial = 0, generation = 0;
  const states = new Map(), pending = new Set(), mounted = new WeakMap();
  const finite = Number.isFinite;
  const own = (o,k) => Object.prototype.hasOwnProperty.call(o,k);
  const el = (tag, cls='', value='') => {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    n.textContent = value;
    return n;
  };
  function button(label, fn, symbol, iconOnly=false) {
    const n = el('button',iconOnly ? 'si-icon' : 'si-btn', iconOnly ? '' : label);
    n.type='button';
    n.onclick=fn;
    if (symbol) n.prepend(host.icon(symbol));
    if (iconOnly) { n.title=label; n.setAttribute('aria-label', label); }
    return n;
  }
  function section(title,...tools) {
    const box = el('section','si-box');
    const bar = el('div','si-head');
    const h = el('h3','',title);
    h.id='si-title-'+(++serial);
    box.setAttribute('aria-labelledby',h.id);
    bar.append(h,...tools);
    box.append(bar);
    return box;
  }
  function note(text) { return el('p','si-note',text); }
  function fallback() {
    const n=note('Visualizzazione non disponibile.');
    n.classList.add('si-fallback');
    return n;
  }
  function status() {
    const n=el('div','si-note');
    n.setAttribute('role','status');
    return n;
  }
  function saveFile(filename, type, content) {
    const link=el('a');
    link.download=filename;
    link.href=URL.createObjectURL(new Blob([content],{type}));
    link.click();
    setTimeout(()=>URL.revokeObjectURL(link.href),30000);
  }
  const numbers = new Intl.NumberFormat('it-IT',{maximumSignificantDigits:15});
  const display = v => v == null ? '—' : typeof v==='number' ? numbers.format(v) :
    typeof v==='boolean' ? v ? 'Sì' : 'No' : v;
  const units = (v,u) => display(v)+(u ? ' '+u : '');
  function estimate({fileSizeGB,speedMbps,efficiency}) {
    const mbps=speedMbps*efficiency/100;
    const raw=fileSizeGB*8000/mbps, seconds=Math.round(raw);
    const duration=[Math.floor(seconds/3600)+' h', Math.floor(seconds/60)%60+' min', seconds%60+' s'];
    return {duration:raw<1?'< 1 s':duration.slice(seconds>=3600?0:seconds>=60?1:2).join(' '),
      seconds, rate:(mbps/8).toLocaleString('it-IT',{minimumFractionDigits:2, maximumFractionDigits:mbps<1?8:3})+' MB/s'};
  }
  // One state record per rendered turn and block. A new snapshot of a given
  // block supersedes its defaults. The key never comes from a field label.
  function stateFor(ctx,b,defaults) {
    const key = JSON.stringify([ctx.chatId,ctx.turn,b.id]);
    const signature=JSON.stringify(b);
    let s = states.get(key);
    if (!s || s.signature!==signature) s={signature,...defaults};
    states.delete(key);
    states.set(key,s);
    if (states.size>300) states.delete(states.keys().next().value);
    return s;
  }
  function reset() {
    generation++;
    for (const controller of pending) controller.abort();
    pending.clear();
    states.clear();
  }
  function summary(f,value) {
    if (f.options) return f.options.find(o=>o.value===value)?.label || '—';
    return units(value,f.unit);
  }
  function fieldReading(f,value) {
    if(f.type==='checkbox')return f.label+' · '+display(value);
    if(f.unit||f.options)return summary(f,value);
    const suffix=f.label.match(/[(\[]([^\[\]()]{1,24})[)\]]\s*$/);
    if(suffix)return units(value,suffix[1]);
    return f.label+' '+display(value);
  }
  function controls(ctx,b) {
    const download=b.type==='widget';
    const fields=download ? [
      {id:'fileSizeGB',type:'slider',label:'Dimensione del file',unit:'GB',min:0.001,max:10000,step:1,domain:[1,1000]},
      {id:'speedMbps',type:'slider',label:'Velocità di rete',unit:'Mbps',min:0.1,max:100000,step:10,domain:[10,2500]},
      {id:'efficiency',type:'slider',label:'Efficienza',unit:'%',min:1,max:100,step:1,domain:[50,100]}
    ].map(f=>({...f,value:b.props[f.id]})) : b.fields;
    const defaults=()=>Object.fromEntries(fields.map(f=>[f.id,f.value]));
    const s=stateFor(ctx,b,{values:defaults()});
    const resetButton=button('Ripristina valori',()=>{s.values=defaults(); for(const set of setters)set(); update();},'refresh',true);
    const title=download ? 'Tempo di download' : b.title || 'Configurazione';
    const box=section(title,resetButton);
    if (b.description) box.append(note(b.description));
    const setters=[], nums=[], area=el('div','si-fields'), result=el('output','si-output');
    result.setAttribute('aria-live','polite');
    result.setAttribute('aria-atomic','true');
    const send=button('Inserisci nella bozza',()=>{
      if (!current(ctx,box) || host.isBusy?.()) { host.notify('Attendi il completamento della risposta.'); return; }
      const previous=host.getText();
      const text=previous+(previous.length?'\n\n':'')+'Configurazione · '+title+'\n'+
        fields.map(f=>f.label+': '+(summary(f,s.values[f.id])||'—')).join('\n');
      if(text.length>32000) { host.notify('La bozza è troppo lunga. Riduci il testo e riprova.'); return; }
      host.setText(text);
      host.focus();
    },'squarePen');
    const invalid=()=>nums.some(input=>!input.validity.valid);
    function update() {
      send.disabled=invalid();
      if(invalid()) { result.replaceChildren(note('Controlla i valori indicati.')); return; }
      if(download) {
        const d=estimate(s.values);
        const value=el('strong','si-time',d.duration);
        value.dataset.seconds=String(d.seconds);
        result.replaceChildren(value,el('span','si-rate',d.rate+' effettivi'));
        return;
      }
      const rows=fields.filter(f=>s.values[f.id]!=='' && f.type!=='text')
        .map(f=>fieldReading(f,s.values[f.id]));
      result.textContent=rows.length?rows.join(' · '):'Pronto per la bozza';
    }
    for (const f of fields) {
      const row=el('div','si-control');
      const set=v=>{s.values[f.id]=v;update();};
      const label=el('label','si-label',f.label);
      const id='si-input-'+(++serial);
      label.htmlFor=id;
      if(f.type==='slider'||f.type==='number'){
        const top=el('div','si-top'), group=el('div','si-num'), num=el('input');
        Object.assign(num,{id,type:'number',min:f.min,max:f.max,step:download?'any':f.step,required:true});
        num.inputMode='decimal';
        num.setAttribute('aria-label',units(f.label,f.unit));
        num.title='Da '+display(f.min)+' a '+units(f.max,f.unit)+(download?'':', passo '+display(f.step));
        nums.push(num);
        group.append(num);
        if(f.unit)group.append(el('span','',f.unit));
        top.append(label,group);
        row.append(top);
        const range=el('input','si-range');
        if(f.type==='slider'){
          Object.assign(range,{type:'range',min:f.min,max:f.max,step:f.step});
          range.setAttribute('aria-label',f.label);
          row.append(range);
        }
        const err=note(num.title);
        err.hidden=true;err.id=id+'-help';
        err.classList.add('si-invalid');
        num.setAttribute('aria-describedby',err.id);
        row.append(err);
        // Keep common values easy to reach. Entering a larger or smaller
        // number widens only this slider, without moving its ends mid-drag.
        const domain=()=>{
          if(!download)return;
          const v=s.values[f.id];
          const min=v<f.domain[0]?f.min:f.domain[0];
          const max=v>f.domain[1]?Math.min(f.max,Math.ceil(v/f.step)*f.step):f.domain[1];
          const steps=[f.step,1,.1,.01,.001,.0001,.00001,.000001];
          const aligned=n=>Math.abs(n-Math.round(n))<1e-8;
          const step=steps.find(n=>aligned((v-min)/n)&&aligned((max-min)/n))||'any';
          Object.assign(range,{min,max,step});
        };
        const sync=()=>{
          num.setAttribute('aria-invalid',String(!num.validity.valid));
          err.hidden=num.validity.valid;
          range.value=s.values[f.id];
          range.setAttribute('aria-valuetext',units(s.values[f.id],f.unit));
          range.style.setProperty('--pos',(Number(range.value)-Number(range.min))/(Number(range.max)-Number(range.min))*100+'%');
        };
        range.oninput=()=>{num.value=range.value; set(range.valueAsNumber);sync();};
        num.oninput=()=>{if(num.validity.valid){set(num.valueAsNumber);domain();}else update();sync();};
        setters.push(()=>{num.value=s.values[f.id];domain();sync();});
      } else if (f.type==='radio') {
        const group=el('fieldset','si-options');
        group.append(el('legend','si-label',f.label));
        for(const opt of f.options){
          const l=el('label'), radio=el('input');
          Object.assign(radio,{type:'radio',name:id,value:opt.value});
          radio.onchange=()=>{if(radio.checked)set(opt.value);};
          setters.push(()=>{radio.checked=opt.value===s.values[f.id];});
          l.append(radio,el('span','',opt.label));group.append(l);
        }
        row.append(group);
      } else {
        const input=el(f.type==='select'?'select':'input','si-entry');
        input.id=id;
        if(f.type==='select')for(const o of f.options)input.add(new Option(o.label,o.value));
        else input.type=f.type;
        const check=f.type==='checkbox';
        if(check){ label.prepend(input); row.append(label); }
        else {row.append(label,input);}
        if(f.type==='text'){
          input.maxLength=240;
          input.placeholder=f.placeholder||'';
          input.autocomplete='off';
        }
        setters.push(()=>{input[check?'checked':'value']=s.values[f.id];});
        input.oninput=()=>set(check?input.checked:input.value);
      }
      area.append(row);
    }
    for (const set of setters)set();
    update();
    box.append(area);
    if(download)box.append(result,note('GB decimali e velocità costante. La durata reale può variare.'));
    else {
      if(fields.some(f=>f.type!=='text'))box.append(result);
      if(fields.some(f=>f.type==='text'))box.append(note('Evita password e dati sensibili.'));
      // Fixed wording makes the local action unambiguous, regardless of submitLabel.
      box.append(send);
    }
    return box;
  }
  function checklist(ctx,b) {
    const defaults=()=>b.items.map(i=>!!i.checked);
    const s=stateFor(ctx,b,{checked:defaults()});
    const count=status(), inputs=[];
    const box=section(b.title||'Attività',count,button('Ripristina checklist',()=>{
      s.checked=defaults();update();
    },'refresh',true));
    const meter=el('progress','si-meter');
    meter.max=b.items.length;
    meter.setAttribute('aria-label','Attività completate');
    box.append(meter);
    function update() {
      inputs.forEach((v,i)=>{v.checked=s.checked[i];});
      meter.value=s.checked.filter(Boolean).length;
      count.textContent=meter.value+' / '+meter.max;
    }
    b.items.forEach((item,i)=>{
      const row=el('label','si-tick'), input=el('input');
      input.type='checkbox';
      input.onchange=()=>{s.checked[i]=input.checked;update();};
      inputs.push(input);
      row.append(input,el('span','',item.label));box.append(row);
    });
    update();
    return box;
  }

  const collator=new Intl.Collator('it-IT',{numeric:true,sensitivity:'base'});
  const tabular=b=>b.type==='table'?b.columns:
    [{key:b.xKey,label:b.xAxisLabel||b.xKey},...b.series.map(v=>({key:v.dataKey,label:v.label}))];
  function csv(columns,rows) {
    const cell=v=>{
      let value=v==null?'':String(v);
      if(typeof v==='string' && /^[\s\u0000-\u001f]*[=+\-@＝＋－＠]/u.test(value))value="'"+value;
      return '"'+value.replaceAll('"','""')+'"';
    };
    return '\uFEFF'+[columns.map(c=>c.label),...rows.map(r=>columns.map(c=>r[c.key]))]
      .map(row=>row.map(cell).join(';')).join('\r\n');
  }
  function table(ctx,b,embedded=false) {
    const columns=tabular(b), raw=b.rows||b.data;
    const s=stateFor(ctx,b,{sort:null,direction:1,page:0,query:''});
    const pageSize=10;
    let rows;
    const save=button('Esporta CSV',()=>saveFile('strata-dati.csv','text/csv;charset=utf-8',csv(columns,rows)),'download',true);
    const box=embedded?el('div','si-embedded'):section('Tabella',save);
    const toolbar=el('div','si-tabletools'), search=el('input','si-entry');
    search.type='search'; search.placeholder='Filtra righe'; search.value=s.query; search.maxLength=120;
    search.setAttribute('aria-label','Filtra righe');
    search.oninput=()=>{s.query=search.value; s.page=0;update();};
    toolbar.append(search);
    if(embedded)toolbar.append(save);
    const wrapper=el('div','si-scroll'), t=el('table'), head=t.createTHead().insertRow(), body=t.createTBody();
    wrapper.tabIndex=0;
    wrapper.setAttribute('role','region');
    wrapper.setAttribute('aria-label','Tabella scorrevole');
    t.setAttribute('aria-label',b.caption||'Dati');
    const headers=columns.map(c=>{
      const th=el('th');
      th.scope='col';
      const sort=button(c.label,()=>{
        s.direction=s.sort===c.key ? -s.direction : 1;
        s.sort=c.key;s.page=0;update();
      });
      const arrow=el('span');arrow.setAttribute('aria-hidden','true');
      sort.append(arrow);th.append(sort);head.append(th);
      return {th,arrow,c};
    });
    const footer=el('div','si-pager'), report=status(),
      prev=button('Pagina precedente',()=>{s.page--;update();},'arrowUp',true),
      next=button('Pagina successiva',()=>{s.page++;update();},'arrowDown',true);
    footer.append(report,prev,next);
    wrapper.append(t);
    if(!embedded && b.caption)box.append(note(b.caption));
    box.append(toolbar,wrapper,footer);
    function update() {
      const query=s.query.trim().toLocaleLowerCase('it-IT');
      rows=raw.filter(r=>!query||columns.some(c=>display(r[c.key]).toLocaleLowerCase('it-IT').includes(query)));
      for(const {th,arrow,c} of headers){
        if(c.key===s.sort)th.setAttribute('aria-sort',s.direction>0?'ascending':'descending');
        else th.removeAttribute('aria-sort');
        arrow.textContent=c.key===s.sort?(s.direction>0?'↑':'↓'):'↕';
      }
      if(s.sort)rows.sort((a,b)=>{
        const x=a[s.sort], y=b[s.sort];
        if(x==null||y==null)return (x==null)-(y==null);
        return (finite(x)&&finite(y)?x-y:collator.compare(display(x),display(y)))*s.direction;
      });
      const start=s.page*pageSize, end=Math.min(start+pageSize,rows.length);
      body.replaceChildren(...rows.slice(start,end).map(r=>{
        const row=el('tr');
        for(const c of columns)row.append(el('td',finite(r[c.key])?'si-numeric':'',display(r[c.key])));
        return row;
      }));
      save.disabled=!rows.length;
      prev.hidden=next.hidden=rows.length<=pageSize;
      prev.disabled=!start;next.disabled=end>=rows.length;
      report.textContent=rows.length?(start+1)+'–'+end+' di '+rows.length:'Nessuna riga trovata';
    }
    update();
    return box;
  }
  function svg(tag,attrs) {
    const node=document.createElementNS('http://www.w3.org/2000/svg',tag);
    for(const [k,v] of Object.entries(attrs))node.setAttribute(k,v);
    return node;
  }
  function chart(ctx,b) {
    const {series,data,xKey}=b;
    const s=stateFor(ctx,b,{sort:null,direction:1,page:0,query:'',mode:b.chartType,
      visible:series.map(()=>true),index:data.length-1,showTable:false});
    const tabs=el('div','si-tabs');
    const line=button('Linee',()=>mode('line')), bar=button('Barre',()=>mode('bar'));
    tabs.append(line,bar);
    const single=ctx.inline&&series.length===1;
    const name=single?series[0].label:'Grafico';
    const title=ctx.inline&&(!b.yAxisLabel||b.yAxisLabel.length<=10)
      ?name+(b.yAxisLabel&&!name.includes(b.yAxisLabel)?' ('+b.yAxisLabel+')':'')
      :b.yAxisLabel||name;
    const box=section(title,tabs);
    const legend=el('div','si-legend'), read=el('div','si-read');
    const frame=el('div','si-frame'), keys=el('div','si-x'), axis=el('div','si-axis');
    const plot=el('div','si-plot'), graphics=svg('svg',{viewBox:'0 0 360 160',preserveAspectRatio:'none','aria-hidden':'true'});
    const cursor=el('div','si-cursor'), scrub=el('input','si-scrub');
    Object.assign(scrub,{type:'range',min:0,max:data.length-1,step:1,value:s.index});
    scrub.setAttribute('aria-label','Esplora i punti del grafico');
    scrub.oninput=()=>{s.index=scrub.valueAsNumber;readPoint();};
    const labels=series.map((v,i)=>{
      const label=button(v.label,()=>{
        if(s.visible[i]&&s.visible.filter(Boolean).length===1)return;
        s.visible[i]=!s.visible[i];draw();
      });
      const dot=el('span','si-dot');
      dot.style.backgroundColor='var(--si-'+i+')';label.prepend(dot);legend.append(label);
      return label;
    });
    if(series.length===1){labels[0].disabled=true;}
    plot.append(graphics,cursor,scrub);
    frame.append(axis,plot,keys);
    if(!single||!title.includes(name))box.append(legend);
    box.append(frame);
    if(b.xAxisLabel)box.append(el('div','si-x-title',b.xAxisLabel));
    box.append(read);
    const details=el('details','si-details');
    details.open=s.showTable;
    details.ontoggle=()=>{s.showTable=details.open;};
    details.append(el('summary','','Dati del grafico'),table(ctx,b,true));
    if(b.caption)box.append(note(b.caption));
    box.append(details);
    function mode(m){s.mode=m;draw();}
    function x(i) {
      return (s.mode==='bar'||data.length===1?(i+.5)/data.length:i/(data.length-1))*360;
    }
    function readPoint() {
      const row=data[s.index];
      const values=series.map((v,i)=>s.visible[i]?v.label+' '+display(row[v.dataKey]):'').filter(Boolean);
      read.replaceChildren(el('strong','',display(row[xKey])),el('span','',values.join(' · ')));
      cursor.style.left=x(s.index)/3.6+'%';
      scrub.setAttribute('aria-valuetext',display(row[xKey])+', '+values.join(', '));
    }
    plot.onpointermove=e=>{
      if(e.pointerType!=='mouse'||e.buttons)return;
      const rect=plot.getBoundingClientRect();
      const p=Math.max(0,Math.min(1,(e.clientX-rect.left)/rect.width));
      s.index=Math.min(data.length-1,s.mode==='bar'?Math.floor(p*data.length):Math.round(p*(data.length-1)));
      scrub.value=s.index;
      readPoint();
    };
    function draw() {
      const active=series.map((v,i)=>i).filter(i=>s.visible[i]);
      const values=active.flatMap(i=>data.map(r=>r[series[i].dataKey])).filter(finite);
      const bars=s.mode==='bar';
      line.setAttribute('aria-pressed',String(!bars));bar.setAttribute('aria-pressed',String(bars));
      labels.forEach((v,i)=>{
        v.setAttribute('aria-pressed',String(s.visible[i]));
        v.setAttribute('aria-disabled',String(active.length===1 && s.visible[i]));
      });
      let lo=Math.min(0,...values), hi=Math.max(0,...values);
      if(hi===lo)hi=1;
      const raw=(hi-lo)/4, base=10**Math.floor(Math.log10(raw));
      const step=base*[1,2,2.5,5,10].find(v=>v*base>=raw);
      if(finite(step)&&step>0){lo=Math.floor(lo/step)*step;hi=Math.ceil(hi/step)*step;}
      const y=v=>160*(1-(v-lo)/(hi-lo));
      const ticks=step>0?Math.round((hi-lo)/step):4;
      graphics.replaceChildren(); axis.replaceChildren(); keys.replaceChildren();
      for(let i=0;i<=ticks;i++){
        const py=i*160/ticks;
        const v=Number((hi-(hi-lo)*i/ticks).toPrecision(10));
        const label=el('span','',v!==0&&(Math.abs(v)<.001||Math.abs(v)>=10000)?v.toExponential(1):display(v));
        label.style.top=py/1.6+'%';
        axis.append(label);
        graphics.append(svg('line',{x1:0,x2:360,y1:py,y2:py,stroke:v===0?'var(--border)':'var(--line)','stroke-dasharray':v===0?'none':'3 4'}));
      }
      const n=Math.min(data.length,5);
      for(let i=0;i<n;i++){
        const k=n===1?0:Math.round((data.length-1)*i/(n-1));
        const label=el('span','',display(data[k][xKey]));
        label.title=label.textContent;
        label.style.left=x(k)/3.6+'%';
        if(n===1)label.style.transform='translateX(-50%)';
        keys.append(label);
      }
      active.forEach((i,j)=>{
        const color='var(--si-'+i+')', key=series[i].dataKey;
        const bw=360/data.length*.78/active.length;
        let path='',connected=false;
        data.forEach((row,k)=>{
          const v=row[key];
          if(v==null){connected=false;return;}
          if(bars){
            graphics.append(svg('rect',{x:x(k)+(j-active.length/2)*bw,y:Math.min(y(v),y(0)),
              width:bw*.94,height:Math.abs(y(v)-y(0)),rx:Math.min(bw/5,3),fill:color}));
          }else{
            path+=(connected?'L':'M')+x(k)+' '+y(v);
            connected=true;
            if(data.length<=24 || (data[k-1]?.[key]==null&&data[k+1]?.[key]==null))
              graphics.append(svg('circle',{cx:x(k),cy:y(v),r:3.5,fill:color,stroke:'var(--panel)','stroke-width':1.5}));
          }
        });
        if(path)graphics.append(svg('path',{d:path,stroke:color,fill:'none','stroke-width':2.2,'vector-effect':'non-scaling-stroke','stroke-linejoin':'round'}));
      });
      readPoint();
    }
    draw();
    return box;
  }

  // Layer adjacent DAG levels. For cycles and long cross-links show the
  // explicit connections instead of obscuring nodes with crossing paths.
  function diagram(b) {
    const box=section(b.title||'Diagramma');
    const names=new Map(b.nodes.map(n=>[n.id,n.label]));
    const remaining=new Set(names.keys()), levels=[], depth=new Map();
    while(remaining.size){
      const ids=[...remaining].filter(id=>!b.edges.some(e=>e.to===id&&remaining.has(e.from)));
      if(!ids.length)break;
      for(const id of ids){depth.set(id,levels.length);remaining.delete(id);}
      levels.push(ids);
    }
    const graph=!remaining.size && levels.every(a=>a.length<=3) &&
      b.edges.every(e=>depth.get(e.to)-depth.get(e.from)===1);
    if(graph) {
      const flow=el('div','si-flow');
      for(const [index,ids] of levels.entries()) {
        const previous=levels[index-1], row=el('div','si-level');
        if(previous){
          const wires=svg('svg',{viewBox:'0 0 300 38',preserveAspectRatio:'none','aria-hidden':'true'});
          for(const edge of b.edges.filter(e=>ids.includes(e.to))){
            const x1=300*(previous.indexOf(edge.from)+.5)/previous.length, x2=300*(ids.indexOf(edge.to)+.5)/ids.length;
            wires.append(svg('path',{d:'M'+x1+' 0V10 Q'+x1+' 19 '+(x1+(x2-x1)*.12)+' 19 H'+(x2-(x2-x1)*.12)+' Q'+x2+' 19 '+x2+' 28 V36 m-4 -5 4 5 4 -5',
              stroke:'var(--tint)',fill:'none','stroke-width':1.5,'vector-effect':'non-scaling-stroke'}));
          }
          flow.append(wires);
        }
        for(const [i,id] of ids.entries()){
          const slot=el('div'), node=el('span','',names.get(id));
          node.style.setProperty('--tone',index===0?'var(--weak)':'var(--si-'+i%6+')');
          slot.append(node);row.append(slot);
        }
        flow.append(row);
      }
      box.append(flow);
    }
    if(b.edges.length){
      const list=el('div','si-edges');
      for(const edge of b.edges) {
        const pair=el('div'), label=el('span','si-arrow',edge.label?edge.label+' →':'→');
        pair.append(el('span','',names.get(edge.from)),label,el('span','',names.get(edge.to)));
        list.append(pair);
      }
      if(!graph||b.edges.some(e=>e.label))box.append(list);
      else {
        const details=el('details','si-details');
        details.append(el('summary','','Collegamenti'),list);box.append(details);
      }
    }
    if(!graph){
      const isolated=b.nodes.filter(n=>!b.edges.some(e=>[e.from,e.to].includes(n.id)));
      if(isolated.length)box.append(note('Senza collegamenti · '+isolated.map(n=>n.label).join(', ')));
    }
    return box;
  }
  function current(ctx,box) {
    return ctx.generation===generation && box.isConnected && host.chat()?.id===ctx.chatId;
  }
  function workspace(ctx) {
    const box=section('File di questa chat'), feedback=status(), list=el('ul','si-files');
    const enabled=()=>host.enabled?.() && typeof ctx.chatId==='string' && /^[a-zA-Z0-9_-]{1,160}$/.test(ctx.chatId);
    if(!enabled()) {box.classList.add('si-fallback');box.append(note('Spazio di lavoro non disponibile.'));return box;}
    const fetchButton=button('Mostra file',async ()=>{
      if(!current(ctx,box)||!enabled())return;
      fetchButton.disabled=true;
      list.replaceChildren();
      feedback.textContent='Caricamento dei file…';
      const abort=new AbortController();
      pending.add(abort);
      try{
        const data=await host.request('/chats/'+encodeURIComponent(ctx.chatId)+'/workspace','GET',undefined,abort.signal);
        if(!current(ctx,box)||!enabled())return;
        if(!Array.isArray(data?.files))throw Error();
        const files=data.files.filter(f=>typeof f?.name==='string' && f.name.trim() &&
          finite(f.expires_at) && f.expires_at*1000>Date.now());
        for(const f of files.slice(0,100)){
          const row=el('li'), name=el('bdi','',f.name.replace(/[\u0000-\u001f\u007f\u202a-\u202e\u2066-\u2069]/g,'').slice(0,255));
          const until=new Date(f.expires_at*1000);
          row.append(host.icon('file'),name,el('span','si-note','Scade il '+until.toLocaleString('it-IT',{dateStyle:'short',timeStyle:'short'})));
          list.append(row);
        }
        feedback.textContent=files.length?'Elenco aggiornato alle '+new Date().toLocaleTimeString('it-IT'):
          data.files.length?'Nessun file ancora disponibile.':'Nessun file in questa chat.';
        fetchButton.replaceChildren(host.icon('refresh'),'Aggiorna elenco');
      }catch(e){
        if(!current(ctx,box)||abort.signal.aborted)return;
        feedback.textContent=[403,404,410].includes(e.status)?'Spazio di lavoro scaduto o non accessibile.':'Impossibile leggere i file. Riprova.';
      }finally{
        pending.delete(abort);
        fetchButton.disabled=false;
      }
    },'file');
    box.append(fetchButton,feedback,list);
    return box;
  }
  function sources(events) {
    const index=new Map(), seen=new Set();
    for(const ev of events){
      if(ev?.kind!=='result'||!Number.isSafeInteger(ev.n)||ev.n<1||ev.n>9999)continue;
      if(seen.has(ev.n)){index.delete(ev.n);continue;}
      seen.add(ev.n);
      if(typeof ev.url!=='string'||ev.url.length>2048||!/^https?:\/\//i.test(ev.url)||
        /[\s\u0000-\u001f\u007f\u202a-\u202e\u2066-\u2069\\<>"']/.test(ev.url))continue;
      try{
        const url=new URL(ev.url), name=url.hostname.replace(/\.$/,'');
        if(url.username||url.password||url.port==='0'||!name.includes('.')||
          /\.(?:local|localhost|internal)$/i.test(name)||
          /^(?:0|10|127|169\.254|172\.(?:1[6-9]|2\d|3[01])|192\.168)\./.test(name))continue;
        index.set(ev.n,{url:url.href,domain:url.host.replace(/^www\./,''),
          label:typeof ev.label==='string'?ev.label.slice(0,260):'',full:ev.full===true,
          excerpt:typeof ev.excerpt==='string'?ev.excerpt.slice(0,600):''});
      }catch{}
    }
    return index;
  }
  function links(ctx,b) {
    const list=el('div','si-links');
    for(const n of b.sourceRefs){
      const src=ctx.sources.get(n), link=el('a','', '['+n+'] '+src.domain);
      Object.assign(link,{href:src.url,target:'_blank',referrerPolicy:'no-referrer',rel:'nofollow noreferrer noopener',title:src.url});
      link.append(host.icon('external'));
      if(b.type==='sources'){
        const row=el('div','si-source');
        row.append(link,el('strong','',src.label));
        if(src.excerpt)row.append(note((src.full?'Dalla pagina · ':'Estratto della ricerca · ')+src.excerpt));
        list.append(row);
      }else list.append(link);
    }
    return list;
  }
  function markdown(text) {
    const node=el('div','si-markdown');
    if(!window.DOMPurify||!window.marked){node.textContent=text;return node;}
    const tokens=marked.lexer(text,{gfm:true,breaks:true});
    marked.walkTokens(tokens,token=>{
      if(['html','image','link'].includes(token.type)) {
        token.type='text';
        token.text=token.raw;
        delete token.tokens;
      }
    });
    // No href, src, id, class, ARIA, data or other model-supplied attributes.
    node.append(DOMPurify.sanitize(marked.parser(tokens),{
      RETURN_DOM_FRAGMENT:true, ALLOW_DATA_ATTR:false, ALLOW_ARIA_ATTR:false,
      ALLOWED_TAGS:['p','br','strong','em','del','code','pre','blockquote','ul','ol','li','h1','h2','h3','h4','h5','h6','hr'],
      ALLOWED_ATTR:[]
    }));
    return node;
  }

  // Mirrors studio_rich.schema(), including its semantic checks. Validate
  // before selecting a renderer, even for messages reopened from history.
  const object=o=>!!o && typeof o==='object' && !Array.isArray(o) && Object.getPrototypeOf(o)===Object.prototype;
  const shape=(obj,required,optional={})=>object(obj)&&Object.keys(required).every(k=>own(obj,k))&&
    Object.entries(obj).every(([k,v])=>own(required,k)?required[k](v):own(optional,k)&&optional[k](v));
  const array=(test,max,min=1)=>a=>Array.isArray(a)&&a.length>=min&&a.length<=max&&a.every(test);
  const unique=a=>new Set(a).size===a.length;
  const string=(max,empty=false)=>s=>typeof s==='string' && (empty||!!s.trim()) && [...s].length<=max &&
    !/[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f-\u009f\ud800-\udfff\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]/u.test(s);
  const num=n=>finite(n)&&Math.abs(n)<=Number.MAX_SAFE_INTEGER;
  const bool=v=>typeof v==='boolean';
  const id=v=>typeof v==='string'&&/^[a-zA-Z0-9_-]{1,64}$/.test(v)&&!own(Object.prototype,v)&&v!=='prototype';
  const label=string(160), desc=string(600), unit=string(32), scalar=v=>num(v)||label(v);
  function field(f) {
    if(!object(f))return false;
    const valid=(props,extra)=>shape(f,{id,label,type:label,...props},extra);
    switch(f.type){
      case 'number':case 'slider': {
        if(!valid({value:num,min:num,max:num,step:num},{unit}))return false;
        const {value,min,max,step}=f, steps=(max-min)/step;
        const aligned=x=>Math.abs(x-Math.round(x))<=1e-8;
        return step>=1e-9&&min<=value&&value<=max&&steps>=1-1e-8&&steps<=10000+1e-8&&aligned(steps)&&aligned((value-min)/step);
      }
      case 'checkbox':return valid({value:bool});
      case 'radio':case 'select':
        return valid({value:string(80),options:array(o=>shape(o,{value:string(80),label}),12,2)})&&
          unique(f.options.map(o=>o.value))&&f.options.some(o=>o.value===f.value);
      case 'text':return valid({value:string(240,true)},{placeholder:label});
      default:return false;
    }
  }
  function validBlock(b,refs) {
    if(!object(b))return false;
    const sourceRefs=values=>array(n=>Number.isSafeInteger(n)&&refs.has(n),12)(values)&&unique(values);
    const valid=(props,extra)=>shape(b,{id,type:label,...props},extra);
    const children=array(()=>true,12);
    const listed=(test,max)=>items=>array(test,max)(items)&&unique(items.map(i=>i.id));
    const exact=(row,keys)=>object(row)&&Object.keys(row).length===keys.length&&keys.every(k=>own(row,k));
    switch(b.type){
      case 'card':return valid({children},{title:label});
      case 'grid':return valid({children,columns:v=>[1,2,3].includes(v)});
      case 'row':return valid({children});
      case 'text':return valid({content:string(2000)},{emphasis:v=>['normal','strong','muted'].includes(v)});
      case 'markdown':return valid({content:string(2000)})&&
        !/<\s*[!?/A-Za-z]|!\[|\]\s*\(|^\s{0,3}\[[^\]\n]+\]:|\b(?:https?:\/\/|www\.|javascript\s*:|vbscript\s*:|data\s*:|file\s*:)/im.test(b.content);
      case 'metric':return valid({label,value:scalar},{unit,description:desc,sourceRefs});
      case 'sources':return valid({sourceRefs},{title:label});
      case 'workspace':return valid({});
      case 'preview':return valid({content:string(6000)},{title:label,language:s=>string(30)(s)&&/^[A-Za-z0-9+.#_-]+$/.test(s),sourceRefs});
      case 'form':return valid({fields:listed(field,12)},{title:label,description:desc,submitLabel:label});
      case 'checklist':return valid({items:listed(i=>shape(i,{id,label:string(512)},{checked:bool}),24)},{title:label});
      case 'widget':{
        const between=(low,high)=>v=>num(v)&&v>=low&&v<=high;
        return valid({component:v=>v==='download_calculator',
          props:p=>shape(p,{fileSizeGB:between(.001,10000),speedMbps:between(.1,100000),efficiency:between(1,100)})});
      }
      case 'diagram':{
        if(!valid({nodes:listed(n=>shape(n,{id,label}),24),
          edges:array(e=>shape(e,{from:id,to:id},{label}),40,0)},{title:label,sourceRefs}))return false;
        const ids=new Set(b.nodes.map(n=>n.id));
        return b.edges.every(e=>ids.has(e.from)&&ids.has(e.to))&&unique(b.edges.map(e=>e.from+':'+e.to));
      }
      case 'table':{
        const cell=v=>num(v)||bool(v)||v===null||string(600,true)(v);
        if(!valid({columns:array(c=>shape(c,{key:id,label}),12),rows:array(object,100)},{caption:desc,sourceRefs}))return false;
        const keys=b.columns.map(c=>c.key);
        return unique(keys)&&b.rows.every(r=>exact(r,keys)&&Object.values(r).every(cell));
      }
      case 'chart':{
        if(!valid({chartType:v=>['line','bar'].includes(v),xKey:id,series:array(o=>shape(o,{dataKey:id,label}),6),
          data:array(object,120)},{xAxisLabel:label,yAxisLabel:label,caption:desc,sourceRefs}))return false;
        const keys=b.series.map(v=>v.dataKey), all=[b.xKey,...keys];
        return unique(all)&&unique(b.data.map(r=>r[b.xKey]))&&
          b.data.every(r=>exact(r,all)&&scalar(r[b.xKey])&&keys.every(k=>num(r[k])||r[k]===null))&&
          keys.every(k=>b.data.some(r=>r[k]!==null));
      }
      default:return false;
    }
  }
  function snapshot(m) {
    if(m?.role!=='assistant'||m.plain===true||!Array.isArray(m.events))return null;
    const events=m.events.filter(e=>e?.kind==='rich'&&e.action==='render');
    if(!events.length)return null;
    // Replay of an identical SSE event is idempotent. Only one snapshot
    // may supply a turn's UI. Invalid siblings get an inert fallback.
    const automatic=events.every(e=>e.automatic===true);
    if(automatic&&m.status==='streaming')return null;
    const inline=automatic?events[0].inline:undefined;
    const unavailable=automatic?null:{invalid:true};
    try {
      const ui=events[0].ui, json=JSON.stringify(ui);
      if(!json||json.length>65536||new TextEncoder().encode(json).length>65536||
        events.some(e=>e.ui!==ui&&JSON.stringify(e.ui)!==json)||
        !shape(ui,{version:v=>v==='1.0',blocks:array(()=>true,40,0)}))return unavailable;
      const refs=sources(m.events), taken=new Set();
      let count=0;
      function visit(b,depth){
        if(depth>4||++count>40)throw Error();
        if(id(b?.id)){
          if(taken.has(b.id))throw Error();
          taken.add(b.id);
        }
        const nested=Array.isArray(b?.children)?b.children.map(c=>visit(c,depth+1)):null;
        if(!validBlock(b,refs))return null;
        return nested?{...b,children:nested}:b;
      }
      const blocks=ui.blocks.map(b=>visit(b,1));
      if(automatic&&(blocks.length!==1||!blocks[0]||events.some(e=>e.inline!==inline)))return null;
      const formAnswer=automatic&&!inline&&blocks.length===1&&blocks[0]?.type==='form'&&events.every(e=>e.direct===true);
      const textAlternative=(!automatic||formAnswer)&&events.every(e=>e.fallback===true)&&!!m.content?.trim();
      return {blocks,refs,json,textAlternative,inline,signature:JSON.stringify([json,[...refs],textAlternative,automatic,inline])};
    }catch{return unavailable;}
  }
  function build(ctx,b) {
    if(!b)return fallback();
    try {
      let box;
      switch(b.type) {
        case 'row':case 'grid':case 'card':
          box=b.type==='card'?(b.title?section(b.title):el('div','si-box')):el('div','si-layout');
          if(b.type!=='card')box.style.setProperty('--cols',b.columns||Math.min(b.children.length,3));
          for(const child of b.children)box.append(build(ctx,child));
          return box;
        case 'text':return b.content==='Visualizzazione non disponibile.'?fallback():el('p','si-text si-'+(b.emphasis||'normal'),b.content);
        case 'markdown':return markdown(b.content);
        case 'widget':case 'form':return controls(ctx,b);
        case 'checklist':return checklist(ctx,b);
        case 'workspace':return workspace(ctx);
        case 'diagram':box=diagram(b);break;
        case 'chart':box=chart(ctx,b);break;
        case 'table':box=table(ctx,b);break;
        case 'metric':
          box=el('div','si-box si-metric');
          box.append(el('span','si-note',b.label),el('strong','',units(b.value,b.unit)));
          if(b.description)box.append(note(b.description));
          break;
        case 'sources':box=section(b.title||'Fonti');break;
        case 'preview':{
          box=section(b.title||'Anteprima',button('Copia contenuto',()=>host.copy(b.content),'copy',true));
          const pre=el('pre',b.language?'si-code':'si-prose',b.content);
          pre.tabIndex=0;
          if(b.language)box.append(note(b.language));
          box.append(pre);break;
        }
        default:return fallback();
      }
      if(b.sourceRefs)box.append(links(ctx,b));
      return box;
    } catch { return fallback(); }
  }
  function outline(b) {
    if(!b)return ['Visualizzazione non disponibile.'];
    if(b.children)return [b.title,...b.children.flatMap(outline)].filter(Boolean);
    switch(b.type){
      case 'text':case 'markdown':case 'preview':return [b.title,b.content].filter(Boolean);
      case 'metric':return [b.label+' · '+units(b.value,b.unit),b.description].filter(Boolean);
      case 'chart':case 'table':{
        const cols=tabular(b);
        return [b.caption,b.yAxisLabel,cols.map(c=>c.label).join(' | '),...(b.data||b.rows).map(row=>
          cols.map(c=>display(row[c.key])).join(' | '))].filter(Boolean);
      }
      case 'widget':{
        const {fileSizeGB,speedMbps,efficiency}=b.props;
        return ['Download · '+fileSizeGB+' GB · '+speedMbps+' Mbps · '+efficiency+'% · '+estimate(b.props).duration];
      }
      case 'form':return [b.title||'Configurazione',...b.fields.map(f=>f.label+' · '+summary(f,f.value))];
      case 'checklist':return [b.title||'Attività',...b.items.map(i=>(i.checked?'[x] ':'[ ] ')+i.label)];
      case 'diagram':{
        const names=new Map(b.nodes.map(n=>[n.id,n.label]));
        return [b.title||'Diagramma',...b.nodes.filter(n=>!b.edges.some(e=>e.from===n.id||e.to===n.id)).map(n=>n.label),
          ...b.edges.map(e=>[names.get(e.from),e.label,names.get(e.to)].filter(Boolean).join(' → '))];
      }
      case 'sources':return [b.title||'Fonti',b.sourceRefs.map(n=>'['+n+']').join(' ')];
      case 'workspace':return ['Elenco dei file della chat disponibile su richiesta.'];
    }
    return [];
  }
  function exportText(m) {
    const snap=snapshot(m);
    if(!snap?.blocks?.length||snap.inline)return [];
    // Keep an exported Markdown transcript inert, including preview content.
    return ['',...snap.blocks.flatMap(outline).flatMap(line=>String(line).split(/\r?\n/).map(x=>'    '+x)),''];
  }
  // Compare both the sanitized DOM and the source. GFM checkboxes are stripped
  // by DOMPurify, while marked can pad or truncate malformed table rows.
  function matchesTable(wrap,raw,b) {
    const table=wrap.querySelector(':scope > table'), columns=tabular(b), rows=b.rows||b.data;
    if(!table||table.rows.length!==rows.length+1||table.querySelector('td *:not(strong),th *:not(strong)'))return false;
    const lines=raw.split('\n');
    if(lines.length!==rows.length+2||lines.some(line=>
      line.trim().replace(/^\||\|$/g,'').replace(/\\\|/g,'').split('|').length!==columns.length))return false;
    const cells=[...table.rows].map(r=>[...r.cells].map(c=>c.textContent.trim()));
    if(cells.some(r=>r.length!==columns.length)||columns.some((c,j)=>cells[0][j]!==c.label))return false;
    const parsed=b.type==='chart'?window.StrataCharts?.extract(table):null;
    return rows.every((r,i)=>columns.every(({key,label},j)=>{
      const v=r[key], text=cells[i+1][j];
      if(typeof v==='string'||typeof v==='boolean')return text===display(v);
      if(v===null)return /^(?:—|–|-)?$/.test(text);
      if(text===String(v)||text===display(v))return true;
      const series=parsed?.series[j-1];
      if(!series||series.name!==label||series.values[i]!==v)return false;
      const unit=series.unit;
      return !unit||label.includes(unit)||b.yAxisLabel===unit||
        ({EUR:'€',USD:'$',GBP:'£',JPY:'¥'})[b.yAxisLabel]===unit;
    }));
  }
  function flowTargets(node,raw,b,hits) {
    if(b.nodes.length<2||b.edges.length!==b.nodes.length-1||
      !b.nodes.slice(1).every((n,k)=>b.edges.some(e=>e.from===b.nodes[k].id&&e.to===n.id&&!e.label)))return;
    const lines=raw.split('\n'), parts=[[]];
    for(const child of node.childNodes){
      if(child.nodeName==='BR')parts.push([]);
      else parts.at(-1).push(child);
    }
    if(parts.length!==lines.length)return;
    parts.forEach((part,index)=>{
      const text=part.map(c=>c.textContent).join('').trim(), labels=text.split(/\s*(?:→|->|⇒)\s*/);
      if(part.some(c=>c.nodeType!==3)||text!==lines[index].trim()||/[\[\]]/.test(text)||
        labels.length!==b.nodes.length||labels.some((v,k)=>v!==b.nodes[k].label))return;
      hits.push({raw:text,replace(root){
        const paragraph=groups=>{
          const p=el('p');
          groups.forEach((group,j)=>{if(j)p.append(el('br'));p.append(...group);});
          return p;
        };
        const before=index?paragraph(parts.slice(0,index)):null;
        const after=index+1<parts.length?paragraph(parts.slice(index+1)):null;
        node.replaceWith(...[before,root,after].filter(Boolean));
        return ()=>{
          node.replaceChildren(...paragraph(parts).childNodes);
          before?.remove();after?.remove();root.replaceWith(node);
        };
      }});
    });
  }
  function inlineTarget(answer,m,snap) {
    if(!answer||!m.content||!window.marked?.lexer)return;
    const b=snap.blocks[0], kind=snap.inline;
    const spec=kind==='list'&&b.type==='checklist'?['list','ul,ol']:
      kind==='table'&&['table','chart'].includes(b.type)?['table','.tablewrap']:
      kind==='flow'&&b.type==='diagram'?['paragraph','p']:null;
    if(!spec)return;
    try {
      const tokens=marked.lexer(m.content,{gfm:true,breaks:true}).filter(t=>t.type===spec[0]);
      const nodes=[...answer.children].filter(n=>n.matches(spec[1]));
      if(tokens.length!==nodes.length)return;
      const hits=[];
      nodes.forEach((node,i)=>{
        const token=tokens[i], raw=token.raw.trim();
        if(kind==='flow')return flowTargets(node,raw,b,hits);
        if(node.querySelector('a,button,code,sup,sub,br,del,s,img,svg')||/[\[\]<>]/.test(
          kind==='list'?raw.replace(/^\s*(?:[-*+]|\d+[.)])\s+\[[ xX]\]\s+/gm,''):raw))return;
        if(kind==='list'){
          const items=[...node.children];
          if(items.length!==b.items.length||token.items.length!==items.length||
            items.some((li,k)=>li.tagName!=='LI'||li.querySelector('ul,ol,pre,blockquote')||
              li.textContent.trim()!==b.items[k].label||!!token.items[k].checked!==!!b.items[k].checked))return;
        }else if(!matchesTable(node,raw,b))return;
        hits.push({raw,replace(root){node.replaceWith(root);return ()=>root.replaceWith(node);}});
      });
      if(hits.length===1)return hits[0];
    }catch{ /* Keep the complete sanitized answer on parser or schema drift. */ }
  }
  function paint(node,m,chatId) {
    const snap=snapshot(m);
    const previous=mounted.get(node), answer=node.querySelector('.answer');
    const turn=m.id??m.request_id??node.dataset.turnId??host.chat()?.messages?.indexOf(m);
    const same=previous&&previous.generation===generation&&previous.chatId===chatId&&previous.turn===turn&&
      previous.signature===snap?.signature&&previous.content===m.content&&previous.message===m;
    if(previous&&answer?.contains(previous.root)){
      if(same)return;
      previous.restore?.();
    }
    const target=snap?.inline?inlineTarget(answer,m,snap):null;
    if(!snap||snap.blocks?.length===0||(snap.inline&&!target)){
      if(previous?.controlsAnswer&&answer)answer.hidden=false;
      previous?.root.remove();mounted.delete(node);return;
    }
    if(previous&&previous.generation===generation&&previous.chatId===chatId&&previous.turn===turn&&
      previous.signature===snap.signature&&previous.root.parentNode===node)return;
    if(previous?.controlsAnswer&&answer)answer.hidden=false;
    if(same&&target){previous.restore=target.replace(previous.root);return;}
    const root=el('div','si-root');
    let controlsAnswer=false;
    const ctx={chatId,turn,sources:snap.refs,generation,inline:snap.inline};
    if(snap.invalid)root.append(fallback());
    else {
      for(const b of snap.blocks)root.append(build(ctx,b));
      const valid=items=>items.every(b=>b&&(!b.children||valid(b.children)));
      if(valid(snap.blocks)) {
        const save=button('Esporta dati JSON',()=>saveFile('strata-risposta.json','application/json',snap.json),'download');
        save.classList.add('si-export');
        save.title='Esporta i dati originali della risposta';
        const footer=el('div','si-footer');
        if(target){
          const state=stateFor(ctx,{id:'$original',raw:target.raw},{expanded:false});
          const original=el('pre','si-original',target.raw);
          original.id='si-original-'+(++serial);
          original.tabIndex=0;
          const toggle=button('',()=>{state.expanded=!state.expanded;sync();});
          const sync=()=>{
            original.hidden=!state.expanded;
            toggle.textContent=state.expanded?'Nascondi testo originale':'Mostra testo originale';
            toggle.setAttribute('aria-expanded',String(state.expanded));
          };
          toggle.setAttribute('aria-controls',original.id);
          toggle.classList.add('si-alt');
          sync();footer.append(toggle);root.append(original);
        }
        if(snap.textAlternative&&answer&&!root.querySelector('.si-fallback')){
          const state=stateFor(ctx,{id:'$alternative',json:snap.json},{expanded:false});
          const toggle=button('',()=>{state.expanded=!state.expanded;sync();});
          const sync=()=>{
            answer.hidden=!state.expanded;
            toggle.textContent=state.expanded?'Nascondi versione testuale':'Mostra versione testuale';
            toggle.setAttribute('aria-expanded',String(state.expanded));
          };
          controlsAnswer=true;
          if(!answer.id)answer.id='si-answer-'+(++serial);
          toggle.setAttribute('aria-controls',answer.id);
          toggle.classList.add('si-alt');
          sync();
          footer.append(toggle);
        }
        footer.append(save);root.append(footer);
      }
    }
    previous?.root.remove();
    let restore;
    if(target){
      if(root.querySelector('.si-fallback')){mounted.delete(node);return;}
      restore=target.replace(root);
    }else (answer||node.lastElementChild)?.after(root);
    mounted.set(node,{root,generation,chatId,turn,controlsAnswer,restore,signature:snap.signature,content:m.content,message:m});
  }
  return Object.freeze({init(api){host=api;},paint,exportText,reset});
})();
