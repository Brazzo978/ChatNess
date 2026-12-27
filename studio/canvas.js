'use strict';
(() => {
  const paths = {
    paper: 'M6 3h8l5 5v13H5V3h1m8 0v6h5M9 13h6m-6 4h4',
    history: 'M3 11a9 9 0 1 1 2 7M3 5v6h6m3-4v5l3 2',
    copy: 'M9 8h10a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H9a2 2 0 0 1-2-2V10a2 2 0 0 1 2-2ZM3 16V4a2 2 0 0 1 2-2h10',
    download: 'M4 16v4h16v-4M12 3v12m-5-5 5 5 5-5',
    expand: 'M4 9V4h5M15 4h5v5M20 15v5h-5M9 20H4v-5',
    shrink: 'M9 4v5H4m11-5v5h5m0 6h-5v5M4 15h5v5',
    close: 'M6 6l12 12M6 18 18 6',
    send: 'M12 19V5m-6 6 6-6 6 6',
    stop: 'M6 6h12v12H6z',
    heading: 'M4 5v14M14 5v14M4 12h10M18 14l2-1v6',
    bold: 'M6 4h7a4 4 0 0 1 0 8H6zM6 12h8a4 4 0 0 1 0 8H6z',
    italic: 'M10 4h9M5 20h9M15 4 9 20',
    list: 'M4 6h.5m4.5 0h11M4 12h.5m4.5 0h11M4 18h.5m4.5 0h11',
    code: 'm7 7-5 5 5 5m10-10 5 5-5 5M14 4l-4 16',
    add: 'M5 12h14M12 5v14',
    insert: 'M3 4h18v13H8l-5 4zm5 6h8m-4-4v8',
    sparkle: 'M9 5C8 11 7 12 2 13c5 1 6 2 7 8 1-6 2-7 7-8-5-1-6-2-7-8zm9-3c-.4 3-1 4-4 4 3 .5 3.6 1 4 4 .5-3 1-3.5 4-4-3 0-3.5-1-4-4z',
    check: 'm4 12 5 5L20 6',
    down: 'm7 10 5 5 5-5',
    shorten: 'M3 6h18M3 12h12M3 18h7',
    lengthen: 'M3 6h7M3 12h12M3 18h18',
    proof: 'M4 13 8 4l4 9M6 10h4M10 17l3 3 8-9'
  };

  function element(tag, text, cls) {
    const node = document.createElement(tag);
    if (text) node.textContent = text;
    if (cls) node.className = cls;
    return node;
  }
  function icon(id) {
    const ns = 'http://www.w3.org/2000/svg';
    const svg = document.createElementNS(ns, 'svg'), path = document.createElementNS(ns, 'path');
    svg.setAttribute('viewBox','0 0 24 24');
    svg.setAttribute('aria-hidden','true');
    path.setAttribute('d', paths[id]);
    if (id === 'bold') path.setAttribute('stroke-width', '2.7');
    svg.append(path);
    return svg;
  }
  function button(label, symbol, fn, cls = 'cv-icon', visible = false) {
    const node = element('button', '', cls);
    node.type = 'button';
    node.title = label;
    node.setAttribute('aria-label', label);
    if (symbol) node.append(icon(symbol));
    if (visible) node.append(element('span', label));
    node.onclick = fn;
    return node;
  }
  function build() {
    const panel = element('dialog');
    panel.id = 'strataCanvas';
    panel.setAttribute('aria-labelledby', 'cvHeading');
    // Static structure only. Documents, instructions and model output are untrusted.
    panel.innerHTML = `
      <div class="cv-head">
        <div class="cv-brand"><b id="cvHeading">Composizione</b><span id="cvSave"></span></div>
        <div id="cvTools"></div>
      </div>
      <div id="cvError" role="alert" hidden></div>
      <div id="cvNotice" role="status" hidden></div>
      <div id="cvDocument">
        <div class="cv-bar">
          <div class="cv-switch">
            <button type="button" id="cvEdit" aria-pressed="true">Scrivi</button>
            <button type="button" id="cvRead" aria-pressed="false">Anteprima</button>
          </div>
          <div id="cvFormat" role="group" aria-label="Formattazione Markdown"></div>
        </div>
        <div class="cv-sheet">
          <textarea id="cvText" aria-label="Documento Markdown" placeholder="Inizia a scrivere o descrivi qui sotto cosa creare…" spellcheck="true" autocomplete="off"></textarea>
          <div id="cvPreview" class="answer" tabindex="0" role="region" aria-label="Anteprima Markdown" hidden></div>
        </div>
        <div class="cv-foot">
          <div class="cv-meta"><span id="cvCount"></span><span id="cvScope"></span></div>
          <div id="cvAssistant">
            <div id="cvActions" role="group" aria-label="Modifica con Strata"></div>
            <form id="cvAsk" autocomplete="off">
              <textarea rows="1" id="cvPrompt" aria-label="Istruzioni per Strata"></textarea>
            </form>
          </div>
        </div>
      </div>
      <div id="cvReview" hidden>
        <div class="cv-caption"><h2 id="cvQuestion" tabindex="-1"></h2><p id="cvDescription"></p></div>
        <div id="cvItems" tabindex="0" role="region" aria-labelledby="cvQuestion"></div>
        <div id="cvDecision"></div>
      </div>`;
    return panel;
  }

  let B, active;
  const narrow = matchMedia('(max-width: 960px)');
  const editorLimit = 100000;
  const alive = s => active === s;
  const dirty = s => s.ready && s.text.value !== s.data.text;
  const length = str => [...str].length;

  function layout(s) {
    if (!alive(s)) return;
    const modal = narrow.matches || s.expanded;
    const {app, panel} = s;
    if (!narrow.matches && innerWidth < 1260 && !app.classList.contains('collapsed')) {
      app.classList.add('collapsed');
      app.querySelector('#drawerToggle')?.setAttribute('aria-expanded', 'false');
      s.folded = true;
    }
    app.classList.toggle('cv-side', !modal);
    if (!panel.open || panel.matches(':modal') !== modal) {
      const focused = panel.contains(document.activeElement) ? document.activeElement : null;
      if (panel.open) panel.close();
      if (modal) panel.showModal();
      else panel.show();
      focused?.focus({preventScroll:true});
    }
    const label = s.expanded ? 'Affianca alla chat' : 'Schermo intero';
    s.expand.setAttribute('aria-label', label);
    s.expand.title = label;
    s.expand.replaceChildren(icon(s.expanded ? 'shrink' : 'expand'));
  }

  function discardPanel(s, refocus) {
    active = null;
    clearTimeout(s.timer);
    clearTimeout(s.noticeTimer);
    s.job?.abort();
    s.listeners.abort();
    s.panel.close();
    s.panel.remove();
    s.app.classList.remove('cv-side');
    if (s.folded && innerWidth > 780) {
      s.app.classList.remove('collapsed');
      s.app.querySelector('#drawerToggle')?.setAttribute('aria-expanded', 'true');
    }
    if (refocus && s.prev?.isConnected) s.prev.focus({preventScroll:true});
  }
  async function close() {
    const s = active;
    if (!s) return true;
    if (s.closing) return s.closing;
    if (s.conflict) {
      error(s, 'Risolvi il conflitto prima di chiudere. Puoi anche scaricare la tua copia.');
      return false;
    }
    s.closing = (async () => {
      s.text.readOnly = true;
      s.panel.inert = true;
      if (s.ready && !await save(s)) {
        s.panel.inert = false;
        s.text.readOnly = !!s.job;
        s.closing = null;
        if (s.conflict) s.get('Question').focus();
        else s.get('Error').querySelector('button')?.focus();
        return false;
      }
      if (alive(s)) discardPanel(s, true);
      return true;
    })();
    return s.closing;
  }
  function reset() {
    // Called on identity changes only. Clear recovery copies of closed documents too.
    try {
      for (const key of Object.keys(sessionStorage)) {
        if (key.startsWith('strata.studio.canvas.')) sessionStorage.removeItem(key);
      }
    } catch {}
    if (active) discardPanel(active, false);
  }
  function error(s, message = '', retry) {
    if (!alive(s)) return;
    const box = s.get('Error');
    box.replaceChildren(element('span', message));
    box.hidden = !message;
    if (retry) box.append(button('Riprova', null, retry, 'cv-link', true));
  }
  function announce(s, message) {
    const notice = s.get('Notice');
    clearTimeout(s.noticeTimer);
    notice.textContent = message;
    notice.hidden = false;
    s.noticeTimer = setTimeout(() => notice.hidden = true, 2800);
  }
  function failedSave(s, message) {
    if (!alive(s)) return;
    error(s, message, () => save(s));
    s.get('Error').append(button('Scarica e chiudi', null, () => {
      // Preserve the recovery copy as well, even if downloads are blocked.
      backup(s);
      download(s);
      discardPanel(s, true);
    }, 'cv-link', true));
  }
  function backup(s) {
    try {
      if (dirty(s) || s.writing)
        sessionStorage.setItem(s.key, JSON.stringify({text:s.text.value, version:s.data.version}));
      else sessionStorage.removeItem(s.key);
    } catch { /* The tab still warns before leaving with unsaved edits. */ }
  }
  function status(s, message) {
    s.get('Save').textContent = message || (s.writing ? 'Salvataggio…' :
      dirty(s) ? 'Modifiche in attesa' : s.data.version ? 'Salvato · v' + s.data.version : 'Nuovo documento');
  }
  function edited(s) {
    backup(s);
    status(s);
    update(s);
    clearTimeout(s.timer);
    if (dirty(s)) s.timer = setTimeout(() => save(s), 1900);
  }
  // Serialize writes. An edit made while PUT is in flight must survive its response.
  async function save(s) {
    clearTimeout(s.timer);
    while (s.writing) {
      if (!await s.writing) return false;
    }
    if (!alive(s) || s.conflict || !s.ready) return false;
    if (!dirty(s)) return true;
    const text = s.text.value;
    if (length(text) > editorLimit) {
      failedSave(s, 'Il documento supera 100.000 caratteri. Riducilo per salvarlo sul server.');
      return false;
    }
    status(s, 'Salvataggio…');
    s.writing = (async () => {
      try {
        const data = await B.request(s.path, 'PUT', {text, version:s.data.version});
        if (!alive(s)) return false;
        s.data = data;
        error(s);
        return true;
      } catch (e) {
        if (!alive(s)) return false;
        if (e.status === 409) {
          try {
            const latest = await B.request(s.path);
            if (!alive(s)) return false;
            if (latest.text === s.text.value || latest.text === text) { s.data = latest; return true; }
            conflict(s, latest);
            return false;
          } catch (readError) { e = readError; }
        }
        failedSave(s, 'Documento non salvato. ' + e.message);
        return false;
      } finally {
        if (alive(s)) {
          s.writing = null;
          backup(s);
          status(s);
          update(s);
        }
      }
    })();
    return s.writing;
  }
  function update(s) {
    const text = s.text.value;
    const selected = !s.preview && s.text.selectionStart !== s.text.selectionEnd;
    if (s.counted !== text) {
      const words = text.match(/[\p{L}\p{N}]+(?:[’'-][\p{L}\p{N}]+)*/gu)?.length || 0;
      s.get('Count').textContent = words.toLocaleString('it-IT') + (words === 1 ? ' parola' : ' parole');
      s.counted = text;
    }
    const size = selected ? length(text.slice(s.text.selectionStart,s.text.selectionEnd)) : 0;
    const scope = selected ? 'Selezione · ' + size.toLocaleString('it-IT') + ' car.' : text ? 'Intero documento' : '';
    if (s.get('Scope').textContent !== scope) s.get('Scope').textContent = scope;
    s.prompt.placeholder = selected ? 'Come modifico la selezione?' : text ? 'Chiedi una modifica a Strata…' : 'Descrivi cosa vuoi scrivere…';
    s.get('Actions').hidden = !text.trim();
    s.get('Assistant').classList.toggle('cv-running', !!s.job);
    s.text.readOnly = !!s.job || !!s.closing;
    s.prompt.disabled = !!s.job;
    s.send.disabled = !s.job && !s.prompt.value.trim();
    s.get('Format').inert = !!s.job;
    s.get('Actions').inert = !!s.job;
    s.history.disabled = !s.ready || !!s.job || s.conflict || !s.get('Review').hidden;
    s.add.disabled = s.history.disabled;
    s.insert.disabled = s.history.disabled || !text.trim();
    s.copy.disabled = s.download.disabled = !text;
  }
  function preview(s, show) {
    s.preview = show;
    s.get('Read').setAttribute('aria-pressed', String(show));
    s.get('Edit').setAttribute('aria-pressed', String(!show));
    s.get('Format').hidden = show;
    s.text.hidden = show;
    const view = s.get('Preview');
    view.hidden = !show;
    if (show) {
      if (s.text.value) B.markdown(view, s.text.value);
      else view.replaceChildren(element('p', 'Scrivi qualcosa per vederne l’anteprima.', 'cv-empty'));
    } else {
      view.replaceChildren();
      s.text.focus({preventScroll:true});
    }
    update(s);
  }

  function format(s, type) {
    const el = s.text;
    const start = el.selectionStart, end = el.selectionEnd;
    const selected = el.value.slice(start, end);
    const mark = {italic:'_',bold:'**',code:'`'}[type];
    let a = start, value, offset;
    if (mark) {
      value = mark + (selected || 'testo') + mark;
      offset = mark.length;
    } else {
      a = el.value.lastIndexOf('\n', start - 1) + 1;
      const prefix = type === 'heading' ? '# ' : '- ';
      value = (el.value.slice(a, end) || (type === 'heading' ? 'Titolo' : 'Voce'))
        .split('\n').map(line => prefix + line).join('\n');
      offset = prefix.length;
    }
    el.focus();
    el.setSelectionRange(a, end);
    // Keep the native textarea undo stack where supported.
    if (!document.execCommand('insertText', false, value)) el.setRangeText(value, a, end, 'end');
    el.setSelectionRange(a + offset, a + value.length - (mark?.length || 0));
    edited(s);
  }

  function documentView(s, focus = true) {
    s.get('Review').hidden = true;
    s.get('Items').replaceChildren();
    s.get('Decision').replaceChildren();
    s.get('Document').hidden = false;
    update(s);
    if (focus) (s.preview ? s.get('Preview') : s.text).focus({preventScroll:true});
  }
  function review(s, title, description, cancel, accept, fn) {
    s.get('Document').hidden = true;
    s.get('Review').hidden = false;
    s.get('Question').textContent = title;
    s.get('Description').textContent = description;
    const items = s.get('Items');
    items.classList.remove('cv-compare');
    items.replaceChildren();
    items.scrollTop = 0;
    const bar = s.get('Decision');
    bar.replaceChildren(button(cancel, null, () => documentView(s), 'cv-btn', true));
    if (fn) bar.append(button(accept, 'check', fn, 'cv-btn cv-primary', true));
    s.get('Question').focus({preventScroll:true});
    update(s);
    return items;
  }
  function block(parent, title, text, proposal = false) {
    const box = element('section', '', 'cv-block' + (proposal ? ' cv-proposed' : ''));
    box.append(element('h3', title), element('div', text || 'Documento vuoto'));
    parent.append(box);
  }
  function conflict(s, latest) {
    clearTimeout(s.timer);
    error(s);
    s.conflict = true;
    const local = s.text.value;
    const finish = keep => {
      s.conflict = false;
      s.data = latest;
      error(s);
      replace(s, keep ? local : latest.text);
    };
    const items = review(s, 'Due versioni del documento', 'Il documento è cambiato altrove. Confronta le copie prima di scegliere quale tenere.', 'Usa quella sul server', 'Salva la mia copia', () => finish(true));
    s.get('Decision').firstChild.onclick = () => finish(false);
    block(items, 'Sul server · v' + latest.version, latest.text);
    block(items, 'La mia copia', local, true);
  }
  function replace(s, value, start = 0, end = 0) {
    documentView(s, false);
    s.text.value = value;
    s.text.setSelectionRange(start, end);
    preview(s, false);
    edited(s);
    save(s);
  }
  function compare(s, {title, help, before, after, accept, apply}) {
    const items = review(s, title, help, 'Scarta', accept, apply);
    if (before) block(items, 'Originale', before);
    block(items, 'Proposta', after, true);
    if (before && before.length + after.length > 900) {
      items.classList.add('cv-compare');
      for (const section of items.children) {
        section.tabIndex = 0;
        section.setAttribute('aria-label', section.firstChild.textContent);
      }
    }
  }
  function loadAnswer(s, text) {
    if (typeof text !== 'string' || text === s.text.value) return;
    if (!s.text.value) { replace(s, text); return; }
    const items = review(s, 'Aprire la risposta?', 'Questo documento contiene già del testo. Puoi aggiungere la risposta in fondo o sostituire il contenuto.', 'Annulla', 'Aggiungi', () => replace(s, s.text.value + '\n\n' + text));
    const bar = s.get('Decision');
    bar.insertBefore(button('Sostituisci', null, () => replace(s, text), 'cv-btn', true), bar.lastChild);
    block(items, 'Documento attuale', s.text.value);
    block(items, 'Risposta', text, true);
  }
  async function showHistory(s) {
    if (!await save(s) || !alive(s) || s.conflict) return;
    const entries = [...s.data.versions].sort((a,b) => b.version - a.version);
    const items = review(s, 'Versioni', 'Ultime 12 versioni salvate. Il ripristino crea una nuova versione.', 'Torna al documento');
    if (!entries.length) items.append(element('p', 'Le versioni appariranno dopo la prima modifica.', 'cv-empty'));
    for (const entry of entries) {
      const current = entry.version === s.data.version;
      const time = new Date(entry.updated_at).toLocaleString('it-IT', {day:'2-digit',month:'short',hour:'2-digit',minute:'2-digit'});
      const row = element('button', '', 'cv-revision');
      row.type = 'button';
      row.append(element('b', 'v' + entry.version + (current ? ' · Attuale' : '')), element('time', time), element('span', entry.text.trim().slice(0,160) || 'Documento vuoto'));
      row.disabled = current;
      row.onclick = () => {
        const target = review(s, 'Versione ' + entry.version, time, 'Tutte le versioni', 'Ripristina', () => replace(s, entry.text));
        s.get('Decision').firstChild.onclick = () => showHistory(s);
        block(target, 'Contenuto salvato', entry.text, true);
      };
      items.append(row);
    }
  }

  function stop(s) {
    s.job?.abort();
    s.job = null;
    s.send.replaceChildren(icon('send'));
    s.send.setAttribute('aria-label', 'Chiedi a Strata');
    s.send.title = 'Chiedi a Strata';
    s.get('Notice').hidden = true;
    update(s);
  }
  async function assist(s, action, instruction = '') {
    if (s.job || !s.ready || s.closing || !s.get('Review').hidden) return;
    if (B.isBusy()) return error(s, 'Attendi la fine della risposta in chat prima di chiedere una modifica.');
    const input = s.text, base = input.value;
    const selection = !s.preview && input.selectionStart !== input.selectionEnd;
    const start = selection ? input.selectionStart : 0, end = selection ? input.selectionEnd : base.length;
    const text = base.slice(start, end);
    if (!text.trim() && (action !== 'custom' || selection)) return error(s, 'Scegli un passaggio che contenga del testo.');
    if (length(text) > 24000) return error(s, 'Seleziona un passaggio di massimo 24.000 caratteri.');
    if (length(instruction) > 1000) return error(s, 'Riduci le istruzioni a 1.000 caratteri.');
    error(s);
    const job = s.job = new AbortController();
    s.send.replaceChildren(icon('stop'));
    s.send.setAttribute('aria-label', 'Interrompi modifica');
    s.send.title = 'Interrompi modifica';
    clearTimeout(s.noticeTimer);
    const notice = s.get('Notice');
    notice.hidden = false;
    notice.textContent = 'Strata sta preparando una proposta…';
    update(s);
    s.send.focus({preventScroll:true});
    try {
      if (!await save(s) || s.job !== job) return;
      const result = await B.assist({action, text, instruction}, job.signal);
      if (!alive(s) || s.job !== job || job.signal.aborted || s.conflict) return;
      if (!result?.trim()) return error(s, 'Strata ha restituito un testo vuoto. Riprova.');
      if (text === result) return error(s, 'Strata non ha suggerito cambiamenti.');
      const next = base.slice(0, start) + result + base.slice(end);
      if (length(next) > editorLimit) return error(s, 'La proposta supera il limite del documento. Prova con un passaggio più breve.');
      compare(s, {
        title: text ? 'Modifica proposta' : 'Prima bozza',
        help: selection ? 'La modifica riguarda solo il testo selezionato.' : 'La proposta riguarda l’intero documento.',
        before: text, after: result, accept: 'Accetta',
        apply: () => {
          if (input.value !== base) return error(s, 'Il testo è cambiato. Scarta la proposta e riprova.');
          s.prompt.value = '';
          const caret = start + result.length;
          replace(s, next, caret, caret);
        }
      });
    } catch (e) {
      if (alive(s) && !job.signal.aborted && s.job === job) error(s, e.message);
    } finally { if (alive(s) && s.job === job) stop(s); }
  }
  async function insert(s) {
    const before = B.getText();
    const text = (before ? before + '\n\n' : '') + s.text.value;
    if (text.length > 32000) return error(s, 'La bozza della chat supererebbe 32.000 caratteri. Copia un passaggio o scarica il documento.');
    if (await close() && B.getChatId() === s.id) {
      if (B.getText() !== before) return B.notify('La bozza della chat è cambiata. Il documento è salvato, puoi inserirlo di nuovo.');
      B.setText(text);
      B.focus();
    }
  }
  function download(s) {
    const link = element('a');
    link.download = (s.text.value.trim().split('\n')[0].replace(/[^\p{L}\p{N}_ -]/gu,'').trim().slice(0,70) || 'Composizione') + '.md';
    link.href = URL.createObjectURL(new Blob([s.text.value], {type:'text/markdown;charset=utf-8'}));
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 2000);
  }
  function bind(s) {
    const {get, panel, text, prompt} = s;
    panel.querySelector('.cv-head').prepend(icon('paper'));
    get('Scope').title = 'Seleziona un passaggio in Scrivi per modificare solo quello.';
    get('Scope').setAttribute('aria-live', 'polite');
    s.history = button('Versioni', 'history', () => showHistory(s));
    s.add = button('Nuovo documento', 'add', () => {
      if (!text.value) return preview(s, false);
      review(s, 'Ripartire da zero?', 'La versione attuale resterà nella cronologia del documento.', 'Annulla', 'Nuovo documento', async () => {
        if (await save(s) && alive(s)) replace(s, '');
      });
    });
    s.copy = button('Copia documento', 'copy', async () => {
      await B.copy(text.value);
      if (alive(s) && panel.matches(':modal')) announce(s, document.getElementById('toast')?.textContent || 'Copia richiesta');
    });
    s.download = button('Scarica Markdown', 'download', () => download(s));
    s.expand = button('Schermo intero', 'expand', () => { s.expanded = !s.expanded; layout(s); }, 'cv-icon cv-expand');
    get('Tools').append(s.add, s.history, s.copy, s.download, s.expand, button('Chiudi composizione', 'close', close));
    get('Read').onclick = () => preview(s, true);
    get('Edit').onclick = () => preview(s, false);
    for (const [type, label] of [['heading','Titolo'],['bold','Grassetto'],['italic','Corsivo'],['list','Elenco'],['code','Codice']]) {
      get('Format').append(button(label, type, () => format(s, type)));
    }
    text.oninput = () => { error(s); edited(s); };
    text.onselect = text.onkeyup = text.onclick = text.onselectionchange = () => update(s);
    const tone = element('label', '', 'cv-tone');
    const select = element('select');
    select.setAttribute('aria-label', 'Cambia tono');
    for (const value of ['Tono', 'Professionale', 'Informale', 'Diretto', 'Empatico', 'Persuasivo']) select.add(new Option(value, value));
    select.options[0].disabled = true;
    select.onchange = () => {
      const tone = select.value;
      select.selectedIndex = 0;
      assist(s, 'tone', 'Usa un tono ' + tone.toLowerCase() + '.');
    };
    tone.append('Tono', icon('down'), select);
    const actions = get('Actions');
    for (const [id,label,mark] of [['correct','Correggi','proof'],['shorten','Accorcia','shorten'],['expand','Espandi','lengthen']]) {
      actions.append(button(label, mark, () => assist(s, id), 'cv-btn', true));
    }
    actions.append(tone);
    s.insert = button('Inserisci in chat', 'insert', () => insert(s), 'cv-btn cv-insert', true);
    panel.querySelector('.cv-meta').append(s.insert);
    s.send = button('Chiedi a Strata', 'send', null, 'cv-icon cv-send');
    s.send.type = 'submit';
    const ask = get('Ask');
    ask.prepend(icon('sparkle'));
    ask.append(s.send);
    ask.onsubmit = e => {
      e.preventDefault();
      if (s.job) stop(s);
      else if (prompt.value.trim()) assist(s, 'custom', prompt.value.trim());
    };
    prompt.oninput = () => update(s);
    prompt.onkeydown = e => {
      if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
        e.preventDefault();
        if (prompt.value.trim()) ask.requestSubmit();
      }
    };
    panel.oncancel = e => { e.preventDefault(); close(); };
    panel.onkeydown = e => {
      if (e.isComposing) return;
      e.stopPropagation();
      if (e.key === 'Escape') {
        e.preventDefault();
        if (s.job) stop(s);
        else if (!get('Review').hidden && !s.conflict) documentView(s);
        else close();
      }
      if (!(e.ctrlKey || e.metaKey)) return;
      const key = e.key.toLowerCase();
      if (key === 's') { e.preventDefault(); if (s.ready) save(s); }
      if (e.target === text && !text.readOnly && (key === 'b' || key === 'i')) { e.preventDefault(); format(s, key === 'b' ? 'bold' : 'italic'); }
    };
    const opts = {signal:s.listeners.signal};
    window.addEventListener('resize', () => layout(s), opts);
    window.addEventListener('beforeunload', e => {
      if (dirty(s) || s.writing) { e.preventDefault(); e.returnValue = true; }
    }, opts);
    document.addEventListener('visibilitychange', () => {
      if (document.hidden && dirty(s)) save(s);
    }, opts);
  }

  async function load(s, answer) {
    error(s);
    status(s, 'Caricamento…');
    try {
      const data = await B.request(s.path);
      if (!alive(s)) return;
      s.ready = true;
      s.data = data;
      s.text.value = data.text;
      s.get('Document').inert = false;
      let draft;
      try { draft = JSON.parse(sessionStorage.getItem(s.key)); } catch {}
      if (typeof draft?.text === 'string' && draft.text !== data.text) {
        s.text.value = draft.text;
        if (draft.version !== data.version) { status(s, 'Verifica la bozza'); conflict(s, data); return; }
        edited(s);
        announce(s, 'Bozza recuperata da questa scheda');
      } else backup(s);
      status(s);
      update(s);
      if (!narrow.matches) s.text.focus({preventScroll:true});
      if (answer !== undefined && answer !== s.text.value && dirty(s) && !await save(s)) return;
      if (alive(s)) loadAnswer(s, answer);
    } catch (e) {
      if (!alive(s)) return;
      status(s, 'Non disponibile');
      error(s, e.message, () => load(s, answer));
    }
  }
  async function open(answer) {
    if (active && !await close()) return;
    if (active) return;
    const id = B.getChatId(), user = B.getUser();
    if (!id || !user) return;
    const panel = build(), get = suffix => panel.querySelector('#cv' + suffix);
    const s = active = {
      id, path: '/chats/' + encodeURIComponent(id) + '/document',
      key: 'strata.studio.canvas.' + JSON.stringify([user.user_id, id]),
      panel, get, text:get('Text'), prompt:get('Prompt'), prev:document.activeElement,
      listeners:new AbortController(), app:document.getElementById('app'),
      ready:false, expanded:false, preview:false, conflict:false
    };
    s.app.append(panel);
    bind(s);
    get('Document').inert = true;
    update(s);
    layout(s);
    await load(s, answer);
  }
  window.StrataCanvas = {init(bridge) { B = bridge; }, open, close, reset};
})();
