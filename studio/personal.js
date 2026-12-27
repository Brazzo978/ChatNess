'use strict';
window.StrataPersonal = (() => {
  const repeats = {none:'Una volta', daily:'Ogni giorno', weekly:'Ogni settimana'};
  const kinds = {reminder:'Promemoria', prompt:'Bozza di messaggio'};
  const zones = [...new Set([Intl.DateTimeFormat().resolvedOptions().timeZone, 'UTC', 'Europe/Rome',
    ...(Intl.supportedValuesOf?.('timeZone') || [])])];
  let api, dialog, panel, status, bell, account, timer, section, snapshot, contextTab, tasksTab;
  let generation = 0, version = 0, busy = false, dirty = false, polling = false;
  const user = () => api.getUser()?.user_id;
  const available = feature => !api.tools || !!api.tools()?.[feature];
  const active = token => token === generation && account != null && account === user();
  const taskPath = task => '/automations/' + encodeURIComponent(task.id);
  function node(tag, cls, text) {
    const n = document.createElement(tag);
    if (cls) n.className = 'per-' + cls;
    if (text) n.textContent = text;
    return n;
  }
  function button(label, action, cls, symbol) {
    const b = node('button', cls, label);
    b.type = 'button';
    if (symbol) b.prepend(api.icon(symbol));
    b.onclick = action;
    return b;
  }
  function field(text, control) {
    const label = node('label','field',text);
    label.append(control);
    return label;
  }
  function picker(options, value) {
    const select = node('select');
    for (const [k,v] of Object.entries(options)) select.add(new Option(v,k));
    select.value = value;
    return select;
  }
  function editor(value, placeholder, rows) {
    const input = node('textarea');
    Object.assign(input,{value,placeholder,rows,maxLength:2000,required:true,dir:'auto'});
    const count = node('span','count');
    input.oninput = () => {
      count.textContent = input.value.length + ' / 2000';
      input.setCustomValidity(input.value.trim() ? '' : 'Inserisci un testo.');
    };
    input.oninput();
    return {input,count};
  }
  function message(text = '', error = false) {
    status.textContent = text;
    status.classList.toggle('per-error',error);
    if (error) status.scrollIntoView({block:'nearest'});
  }
  function badge(count) {
    if (!bell) return;
    bell.hidden = !count;
    const label = count === 1 ? '1 avviso da leggere' : count + ' avvisi da leggere';
    bell.title = label;
    bell.setAttribute('aria-label',label);
    const counter = bell.querySelector('[data-due-count]');
    if (counter) counter.textContent = count || '';
  }
  function leave() {
    return !busy && (!dirty || confirm('Vuoi scartare le modifiche non salvate?'));
  }
  function close() {
    ++version;
    dirty = busy = panel.inert = false;
    section = '';
    dialog.close();
    panel.replaceChildren();
    message();
  }
  function reset() {
    ++generation;
    clearTimeout(timer);
    account = snapshot = null;
    polling = false;
    if (dialog) close();
    badge(0);
  }
  function init(bridge) {
    api = bridge;
    dialog = node('dialog','dialog');
    dialog.setAttribute('aria-label','Preferenze personali e attività');
    const bar = node('div','bar');
    contextTab = button('Contesto personale',()=>open('context'));
    tasksTab = button('Attività',()=>open('automations'));
    const exit = button('',()=>{ if (leave()) close(); },'close','close');
    exit.setAttribute('aria-label','Chiudi');
    bar.append(contextTab,tasksTab,exit);
    panel = node('div','panel');
    status = node('p','status');
    status.setAttribute('role','status');
    dialog.append(bar,panel,status);
    dialog.oncancel = e => { e.preventDefault(); if (leave()) close(); };
    document.body.append(dialog);
    bell = document.getElementById('personalDue');
    if (bell) bell.onclick = openDue;
    document.addEventListener('visibilitychange',()=>{ if (!document.hidden) refresh(); });
    window.addEventListener('pageshow',()=>{ if (account != null) refresh(); });
    window.addEventListener('online',refresh);
  }
  function schedule() {
    clearTimeout(timer);
    if (account == null || !available('automations')) return;
    const next = snapshot?.automations.map(t=>Date.parse(t.next_at)).filter(n=>n>Date.now()) || [];
    const wait = Math.min(60000,...next.map(n=>n-Date.now()+500));
    timer = setTimeout(refresh,Math.max(1000,wait));
  }
  function accept(data) {
    const old = snapshot;
    snapshot = data;
    badge(data.due.length);
    if (data.due.length && !dialog.open && data.due.some(item =>
      !old?.due.some(t=>t.id===item.id && t.occurrence_at===item.occurrence_at))) {
      api.notify(data.due.length === 1 ? 'Hai un avviso nelle attività.' : 'Hai ' + data.due.length + ' avvisi nelle attività.');
    }
    schedule();
  }
  async function refresh() {
    if (account !== user()) { reset(); account = user(); }
    if (account == null || !available('automations') || document.hidden || polling || busy) return;
    const token = generation, view = version;
    polling = true;
    try {
      const data = await api.request('/automations');
      if (!active(token) || view !== version) return;
      const changed = JSON.stringify(snapshot) !== JSON.stringify(data);
      accept(data);
      if (changed && section === 'automations') list();
    } catch (e) {
      if (active(token) && view === version && section === 'automations') message(e.message,true);
    } finally {
      if (active(token)) { polling = false; schedule(); }
    }
  }
  function show(view,...nodes) {
    section = view;
    dirty = false;
    contextTab.setAttribute('aria-pressed',String(view === 'context'));
    tasksTab.setAttribute('aria-pressed',String(view !== 'context'));
    panel.replaceChildren(...nodes);
    panel.scrollTop = 0;
    message();
  }
  async function open(view = 'context') {
    if (account !== user()) { reset(); account = user(); }
    if (account == null || !leave()) return;
    contextTab.hidden = !available('personal_context');
    tasksTab.hidden = !available('automations');
    if (contextTab.hidden && tasksTab.hidden) return;
    const context = (view === 'context' && !contextTab.hidden) || tasksTab.hidden;
    const token = generation, current = ++version;
    show(context ? 'context' : 'loading',node('p','hint','Caricamento…'));
    if (!dialog.open) dialog.showModal();
    (context ? contextTab : tasksTab).focus();
    try {
      const data = await api.request(context ? '/personal-context' : '/automations');
      if (!active(token) || current !== version) return;
      if (context) contextForm(data);
      else { accept(data); list(); }
    } catch (e) {
      if (!active(token) || current !== version) return;
      panel.replaceChildren(button('Riprova',()=>open(view),'secondary','refresh'));
      message(e.message,true);
    }
  }
  function openDue() { return open('automations'); }
  async function change(path,method,payload,success) {
    if (busy) return;
    const token = generation;
    ++version;
    busy = true;
    panel.inert = true;
    message('Salvataggio…');
    try {
      const result = await api.request(path,method,payload);
      if (!active(token)) return;
      dirty = false;
      busy = false;
      panel.inert = false;
      if (path === '/personal-context') contextForm(result);
      else await open('automations');
      if (active(token) && dialog.open && !status.textContent) message(success);
    } catch (e) {
      if (active(token)) message(e.message,true);
    } finally {
      if (active(token)) { panel.inert = busy = false; schedule(); }
    }
  }
  function contextForm(data) {
    const form = node('form','form');
    const {input,count} = editor(data.text,'Ad esempio, lavoro su Windows e preferisco esempi in PowerShell.',6);
    const enabled = node('input');
    enabled.type = 'checkbox';
    enabled.checked = data.enabled;
    const toggle = node('label','toggle','Usa il contesto nelle risposte finali');
    toggle.prepend(enabled);
    const remove = button('Elimina',()=>{
      if (confirm('Eliminare il contesto personale salvato per questo account?'))
        change('/personal-context','DELETE',undefined,'Contesto eliminato.');
    },'danger','trash');
    remove.hidden = !data.text;
    const actions = node('div','actions');
    const save = button('Salva',null,'primary');
    save.type = 'submit';
    actions.append(remove,save);
    form.append(node('h2',null,'Contesto personale'),
      node('p','hint','Scrivi ciò che vuoi far sapere al modello. Il contesto vale per tutte le chat di questo account.'),
      field('Informazioni e preferenze',input),count,toggle,
      node('p','hint','ChatNess usa solo ciò che inserisci qui. Non crea memorie automatiche e non invia il contesto ai motori di ricerca.'),actions);
    form.oninput = () => { dirty = input.value !== data.text || enabled.checked !== data.enabled; message(); };
    form.onsubmit = e => {
      e.preventDefault();
      change('/personal-context','PUT',{text:input.value.trim(),enabled:enabled.checked},
        enabled.checked ? 'Contesto salvato e attivo.' : 'Contesto salvato e disattivato.');
    };
    show('context',form);
  }
  function timestamp(iso,timezone) {
    return new Intl.DateTimeFormat('it-IT',{dateStyle:'medium',timeStyle:'short',timeZone:timezone}).format(new Date(iso));
  }
  function draft(task) {
    if (api.isBusy?.()) return message('Attendi la fine della risposta prima di aprire la bozza.',true);
    const previous = api.getText();
    const text = previous ? previous + '\n\n' + task.text : task.text;
    if (text.length > (document.getElementById('prompt')?.maxLength || 32000))
      return message('La bozza è troppo lunga. Riduci il testo nella chat e riprova.',true);
    api.setText(text);
    close();
    api.focus();
    api.notify('Bozza pronta. Controllala e premi Invia per confermare.');
  }
  function row(task,due) {
    const card = node('article','item');
    const done = !due && !task.paused && !task.next_at;
    const when = due ? task.occurrence_at : task.next_at;
    const pending = snapshot.due.some(item=>item.id === task.id);
    const state = due ? '' : task.paused ? 'In pausa · ' : done ? 'Completata · ' : pending ? 'Da leggere · ' : 'Prossima · ';
    const time = when ? timestamp(when,task.timezone) : task.scheduled_at.replace('T',' ');
    const text = node('p','text',task.text);
    text.dir = 'auto';
    card.append(node('b','kind',kinds[task.kind] + ' · ' + repeats[task.recurrence]),text,
      node('p','hint',state + time + ' · ' + task.timezone));
    const actions = node('div','actions');
    if (due) {
      if (task.kind === 'prompt') actions.append(button('Apri bozza',()=>draft(task),'primary','squarePen'));
      actions.append(button('Segna come letto',()=>change(taskPath(task)+'/dismiss','POST',
        {occurrence_at:task.occurrence_at},'Avviso letto.'),'secondary','check'));
    } else {
      actions.append(button('Modifica',()=>taskForm(task),'secondary'));
      if (!done) actions.append(button(task.paused ? 'Riprendi' : 'Pausa',()=>change(taskPath(task),'PATCH',
        {paused:!task.paused},task.paused ? 'Attività ripresa.' : 'Attività in pausa.'),'secondary'));
      actions.append(button('Elimina',()=>{
        if (confirm('Eliminare questa attività e i suoi avvisi?'))
          change(taskPath(task),'DELETE',undefined,'Attività eliminata.');
      },'danger'));
    }
    card.append(actions);
    return card;
  }
  function list() {
    const {due,automations} = snapshot;
    const top = node('div','top');
    const add = button('Nuova attività',()=>taskForm(),'primary','squarePen');
    add.disabled = automations.length >= 40;
    top.append(node('h2',null,'Attività'),add);
    const content = [top,node('p','hint','Gli avvisi appaiono qui, anche al rientro. Le bozze richiedono sempre la tua conferma in chat.')];
    if (due.length) content.push(node('h3','due','Da leggere · ' + due.length),...due.map(t=>row(t,true)));
    if (automations.length) content.push(node('h3',null,'Tutte le attività · ' + automations.length + '/40'),...automations.map(t=>row(t,false)));
    else content.push(node('p','empty','Non hai ancora programmato attività.'));
    show('automations',...content);
    if (add.disabled) message('Hai raggiunto il limite. Elimina un’attività per aggiungerne un’altra.');
  }
  function taskForm(task) {
    const form = node('form','form');
    const kind = picker(kinds,task?.kind || 'reminder');
    const {input,count} = editor(task?.text || '','Che cosa vuoi ricordare?',3);
    const when = node('input');
    when.type = 'datetime-local';
    when.required = true;
    const later = new Date(Date.now()+3600000);
    when.value = task?.scheduled_at || new Date(+later-later.getTimezoneOffset()*60000).toISOString().slice(0,16);
    const repeat = picker(repeats,task?.recurrence || 'none');
    const tz = task?.timezone || zones[0];
    const zone = picker(Object.fromEntries([...zones,tz].map(z=>[z,z.replaceAll('_',' ')])),tz);
    const grid = node('div','grid');
    grid.append(field('Data e ora di inizio',when),field('Ripeti',repeat));
    const actions = node('div','actions');
    const save = button(task ? 'Salva' : 'Programma',null,'primary');
    save.type = 'submit';
    actions.append(button('Annulla',()=>{ if (leave()) list(); },'secondary'),save);
    const hint = node('p','hint');
    kind.onchange = () => {
      hint.textContent = kind.value === 'prompt' ? 'Apri il messaggio in chat quando arriva l’avviso. Solo tu puoi inviarlo.' :
        'Riceverai l’avviso in ChatNess. Se sei assente, troverai l’ultima scadenza al rientro.';
      input.placeholder = kind.value === 'prompt' ? 'Scrivi un messaggio da rivedere in chat…' : 'Che cosa vuoi ricordare?';
    };
    kind.onchange();
    form.append(node('h2',null,task ? 'Modifica attività' : 'Nuova attività'),field('Tipo',kind),hint,
      field('Testo',input),count,grid,field('Fuso orario',zone),actions);
    form.oninput = () => { dirty = true; message(); };
    form.onsubmit = e => {
      e.preventDefault();
      const data = {kind:kind.value,text:input.value.trim(),scheduled_at:when.value,timezone:zone.value,recurrence:repeat.value};
      if (task) for (const k of Object.keys(data)) if (data[k] === task[k]) delete data[k];
      if (!Object.keys(data).length) return list();
      change(task ? taskPath(task) : '/automations',task ? 'PATCH' : 'POST',data,task ? 'Attività aggiornata.' : 'Attività programmata.');
    };
    show('edit',form);
    kind.focus();
  }
  return {init,open,openDue,refresh,reset};
})();
