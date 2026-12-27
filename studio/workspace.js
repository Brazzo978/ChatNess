'use strict';
window.StrataWorkspace = (() => {
  let bridge, dialog, timer;
  const records = new WeakMap(), revisions = new Map();
  const valid = id => typeof id === 'string' && /^[a-zA-Z0-9_-]{1,160}$/.test(id);
  const current = () => bridge.chat()?.id ?? null;
  const path = id => '/chats/' + id + '/workspace';
  const date = new Intl.DateTimeFormat('it-IT', {day:'numeric', month:'short', hour:'2-digit', minute:'2-digit'});
  function el(tag, cls, label = '') {
    const n = document.createElement(tag);
    n.className = cls;
    n.textContent = label;
    return n;
  }
  function button(label, cls, action, icon) {
    const b = el('button', cls, label);
    b.type = 'button';
    if (icon) b.prepend(bridge.icon(icon));
    b.onclick = action;
    return b;
  }
  function size(bytes) {
    if (!Number.isSafeInteger(bytes) || bytes < 0) return '';
    const unit = bytes >= 1048576 ? 2 : bytes >= 1024 ? 1 : 0;
    return (bytes / 1024 ** unit).toLocaleString('it-IT', {maximumFractionDigits:1}) + [' B',' KiB',' MiB'][unit] + ' · ';
  }
  function files(items) {
    const out = new Map();
    if (Array.isArray(items)) for (const f of items) {
      if (!valid(f?.id) || typeof f.name !== 'string') continue;
      const name = f.name.replace(/[\u0000-\u001f\u007f-\u009f\u202a-\u202e\u2066-\u2069/\\]/g, '').trim();
      if (name && name !== '.' && name !== '..') out.set(f.id, {...f, name});
    }
    return out;
  }
  function row(chat, file, reuse) {
    const card = el('div', 'ws-card');
    const glyph = el('span', 'ws-glyph'), info = el('div','ws-info');
    glyph.append(bridge.icon('file'));
    const name = el('bdi','ws-name', file.name);
    name.title = file.name;
    info.append(name, el('span','ws-meta'));
    card.append(glyph, info);
    records.set(card, {chat, file, reuse});
    update(card);
    return card;
  }
  function update(card) {
    const {chat, file, reuse} = records.get(card);
    const key = chat + '/' + file.id;
    const latest = revisions.has(key) ? revisions.get(key) : file;
    const until = Number(latest?.expires_at) * 1000;
    const known = Number.isFinite(until) && until > 0 && until < 8.64e15;
    const available = known && until > Date.now() && chat === current() && bridge.enabled();
    const meta = card.querySelector('.ws-meta');
    const status = available ? 'Scade il ' + date.format(until) :
      known && until <= Date.now() ? 'Scaduto' : 'Non disponibile';
    meta.textContent = size(file.size) + status;
    card.classList.toggle('ws-unavailable', !available);
    const prev = card.querySelector('a');
    if (!available) {
      prev?.remove();
      card.querySelector('.ws-reuse')?.remove();
    }
    else if (!prev) {
      const link = el('a','ws-download');
      link.href = '/chat-api' + path(chat) + '/' + file.id;
      link.download = file.name;
      link.title = 'Scarica ' + file.name;
      link.setAttribute('aria-label', link.title);
      link.append(bridge.icon('download'));
      link.onclick = e => {
        if (!update(card)) {
          e.preventDefault();
          bridge.notify('File non disponibile. Controlla i file della chat.');
        }
      };
      if (reuse) {
        const use = button('Usa','ws-reuse', () => { if (update(card)) reuse(file.name); });
        use.setAttribute('aria-label','Usa ' + file.name + ' nella bozza');
        card.append(use);
      }
      card.append(link);
    }
    return available ? until : 0;
  }
  function refresh() {
    clearTimeout(timer);
    let next = Infinity;
    for (const card of document.querySelectorAll('.ws-card')) {
      if (records.has(card)) next = Math.min(next, update(card) || Infinity);
    }
    if (Number.isFinite(next)) timer = setTimeout(refresh, Math.min(2147483647, Math.max(50, next - Date.now())));
  }
  function paint(node, m, chatId) {
    const events = (Array.isArray(m.events) ? m.events : []).filter(e => e?.kind === 'workspace');
    let log = node.querySelector('.ws-log'), list = node.querySelector('.ws-files');
    if (!events.length || !bridge.enabled() || !valid(chatId)) {
      log?.remove(); list?.remove();
      return;
    }
    if (!log) {
      log = el('details','ws-log');
      const heading = el('summary','');
      heading.append(bridge.icon('code'), el('span',''), bridge.icon('down'));
      log.append(heading, el('ol',''));
      node.querySelector('.answer').before(log);
    }
    const last = events.at(-1);
    const running = m.status === 'streaming' && last.action !== 'finish';
    const signature = JSON.stringify([chatId, running, events]);
    if (log.wsSignature === signature) return;
    log.wsSignature = signature;
    log.querySelector('summary span').textContent = running ? last.label || 'Elaborazione in corso…' :
      'Spazio di lavoro · ' + events.length + (events.length === 1 ? ' operazione' : ' operazioni');
    log.querySelector('ol').replaceChildren(...events.map(e => el('li','',e.label || 'Elaborazione')));
    const outputs = files(events.flatMap(e => Array.isArray(e.files) ? e.files : []));
    if (!outputs.size) { list?.remove(); return; }
    if (!list) {
      list = el('div','ws-files');
      (node.querySelector('.status') || node.querySelector('.answer')).after(list);
    }
    list.replaceChildren(...Array.from(outputs.values(), f => row(chatId, f)));
    queueMicrotask(refresh);
  }
  function reset() {
    dialog?.close();
    dialog = null;
    clearTimeout(timer);
  }
  function open() {
    if (!bridge.enabled() || dialog?.open) return;
    const chat = current();
    const d = dialog = el('dialog','ws-dialog');
    d.setAttribute('aria-labelledby','ws-title');
    d.setAttribute('aria-describedby','ws-description');
    const header = el('div','ws-header'), title = el('h2','', 'File della chat');
    title.id = 'ws-title';
    const close = button('', 'icon', () => d.close(), 'close');
    close.setAttribute('aria-label','Chiudi');
    header.append(title, close);
    const intro = el('p','ws-intro','Solo tu puoi usare questi file in questa chat. Restano disponibili per 24 ore dall’ultima attività nello spazio di lavoro.');
    intro.id = 'ws-description';
    const status = el('div','ws-feedback'), list = el('div','ws-list'), footer = el('div','ws-footer');
    status.setAttribute('role','status');
    const create = button('Crea un file','ws-create', () => {
      if (!same()) return;
      d.close();
      bridge.insert('/lab ');
    }, 'squarePen');
    const clear = button('Svuota','ws-clear', confirmClear,'trash');
    clear.hidden = true;
    footer.append(clear,create);
    d.append(header,intro,status,list,footer);
    document.body.append(d);
    d.onclose = () => {
      if (dialog === d) dialog = null;
      d.remove();
    };
    d.showModal();
    function same() {
      if (dialog !== d || !d.open) return false;
      if (current() === chat && bridge.enabled()) return true;
      d.close();
      return false;
    }
    function reuse(name) {
      if (!same()) return;
      d.close();
      bridge.insert('/lab Usa il file ' + JSON.stringify(name) + '. ');
    }
    function sync(data) {
      for (const card of document.querySelectorAll('.ws-card')) {
        const record = records.get(card);
        if (record?.chat === chat) revisions.set(chat + '/' + record.file.id, data.get(record.file.id) || null);
      }
      for (const [id,f] of data) revisions.set(chat + '/' + id, f);
      list.replaceChildren(...Array.from(data.values(), f => row(chat,f,reuse)));
      status.textContent = data.size ? '' : 'Nessun file nello spazio di lavoro.';
      clear.hidden = !data.size;
      clear.disabled = bridge.busy();
      if (clear.disabled && data.size) status.textContent = 'Puoi svuotare lo spazio al termine della risposta.';
      refresh();
    }
    async function load() {
      if (!same()) return;
      if (!chat) { status.textContent = 'Chiedi a Strata di creare il primo file.'; return; }
      if (!valid(chat)) { status.textContent = 'Chat non disponibile.'; return; }
      status.textContent = 'Caricamento dei file…';
      try {
        const data = await bridge.request(path(chat));
        if (!Array.isArray(data?.files)) throw Error();
        if (same()) sync(files(data.files));
      } catch {
        if (!same()) return;
        status.replaceChildren('Impossibile caricare i file.',button('Riprova','ws-retry',load,'refresh'));
      }
    }
    function confirmClear() {
      if (!same() || bridge.busy()) return;
      const cancel = button('Annulla','ws-cancel', () => {
        status.textContent = '';
        footer.replaceChildren(clear,create);
        clear.focus();
      });
      const remove = button('Elimina tutti','ws-remove',async () => {
        if (!same() || bridge.busy()) return;
        cancel.disabled = remove.disabled = true;
        status.textContent = 'Eliminazione in corso…';
        try {
          await bridge.request(path(chat),'DELETE',{});
          if (!same()) return;
          sync(new Map());
          footer.replaceChildren(clear,create);
          status.textContent = 'Spazio di lavoro svuotato.';
          create.focus();
        } catch {
          if (!same()) return;
          status.textContent = 'Eliminazione non riuscita. Riprova.';
          cancel.disabled = remove.disabled = false;
          cancel.focus();
        }
      });
      status.textContent = 'Eliminare tutti i file di questa chat? Non potrai recuperarli.';
      footer.replaceChildren(cancel,remove);
      cancel.focus();
    }
    load();
  }
  return {init(api) { bridge = api; }, paint, open, reset};
})();
