'use strict';
window.StrataLab = (() => {
  // Pyodide 314.0.3 from the same gateway. Revalidate the bundle and its
  // offline bootstrap before changing any of these Subresource Integrity pins.
  const runtime = [
    ['pyodide.mjs', 'XPxG9dy68qFvJuI2P0QYc+tCR2JgnMA9sA1qKs5NAOU='],
    ['pyodide.asm.mjs', 'Gpd1Qn726KuqfbiOzgUVQi0YhpFa5ckJN3ZBDIZd/Y0='],
    ['pyodide.asm.wasm', '5/j6w2+L8RCFMJy8XIKbPsMFfBi/HXOwWmdBYS1jzb8='],
    ['python_stdlib.zip', 'REx3Df11oyCX/Ap9XBQT/TFAYB9Jw6Hy6a8DdvzRJLQ='],
    ['pyodide-lock.json', '6E80xBW5/uTtmEy683AQspTemTt1u6oqGY3xf2k9eM4=']
  ];
  const limit = 24000;
  let bridge, active;
  function element(tag, cls, text) {
    const node = document.createElement(tag);
    node.className = cls;
    if (text) node.textContent = text;
    return node;
  }
  function button(cls, label, icon) {
    const b = element('button', cls);
    b.type = 'button';
    if (icon) b.append(bridge.icon(icon));
    b.append(label);
    return b;
  }
  async function files(signal) {
    return Promise.all(runtime.map(async ([name, digest]) => {
      const r = await fetch('/pyodide/' + name, {
        credentials:'omit', mode:'same-origin', redirect:'error', referrerPolicy:'no-referrer',
        integrity:'sha256-' + digest, signal
      });
      if (!r.ok) throw Error();
      return r.arrayBuffer();
    }));
  }
  function open(source) {
    if (active) return;
    const dialog = element('dialog', 'lab-dialog');
    const title = element('h2', '', 'Esegui Python');
    title.id = 'lab-title';
    dialog.setAttribute('aria-labelledby', title.id);
    const head = element('div', 'lab-head');
    const close = button('lab-dismiss', '', 'close');
    close.setAttribute('aria-label', 'Chiudi e cancella la sessione Python');
    close.title = 'Chiudi';
    head.append(bridge.icon('code'), title, close);
    const intro = element('p', 'lab-intro', 'Controlla il codice prima di eseguirlo. Gira nel browser, senza rete o accesso ai tuoi file. Ogni avvio riparte da zero.');
    intro.id = 'lab-info';
    dialog.setAttribute('aria-describedby', intro.id);
    const tools = element('div', 'lab-row');
    const label = element('label', '', 'Codice');
    const editor = element('textarea', 'lab-editor');
    editor.id = label.htmlFor = 'lab-code';
    editor.value = source;
    editor.spellcheck = false;
    editor.autocapitalize = 'off';
    editor.setAttribute('autocomplete', 'off');
    editor.setAttribute('autocorrect', 'off');
    editor.setAttribute('wrap', 'soft');
    editor.dir = 'ltr';
    const restore = button('lab-restore', 'Ripristina', 'refresh');
    tools.append(label, restore);
    const note = element('p', 'lab-note', 'Python 3.14 · Libreria standard · 10 s · Output 16 KiB');
    const result = element('section', 'lab-result');
    const output = element('pre', 'lab-output');
    output.tabIndex = 0;
    output.setAttribute('aria-label', 'Output del programma');
    const outLabel = element('div', 'lab-row', 'Output');
    result.append(outLabel, output);
    result.hidden = true;
    const footer = element('div', 'lab-foot');
    const status = element('div', 'lab-status');
    status.setAttribute('role', 'status');
    status.setAttribute('aria-atomic', 'true');
    const run = button('lab-run', 'Conferma ed esegui');
    const stop = button('lab-stop', 'Interrompi', 'stop');
    stop.hidden = true;
    footer.append(status, run, stop);
    dialog.append(head, intro, tools, editor, note, result, footer);
    document.body.append(dialog);

    let task;
    function state(label, kind = '') {
      status.textContent = label;
      status.dataset.kind = kind;
    }
    function sync() {
      const tooLong = editor.value.length > limit;
      run.disabled = !!task || tooLong || !editor.value.trim();
      restore.disabled = !!task || editor.value === source;
      editor.setAttribute('aria-invalid', String(tooLong));
      if (tooLong) state('Riduci il codice a 24.000 caratteri.', 'error');
      else if (!editor.value.trim()) state('Inserisci del codice.');
    }
    function edited() {
      result.hidden = true;
      output.textContent = '';
      state('Modifiche valide solo qui.');
      sync();
    }
    function dispose() {
      if (!task) return;
      clearTimeout(task.timer);
      task.abort.abort();
      task.port?.postMessage({kind:'stop'});
      task.port?.close();
      task.frame.remove();
      task = null;
    }
    function exit() {
      if (active !== exit) return;
      active = null;
      dispose();
      if (dialog.open) dialog.close();
      editor.value = '';
      output.textContent = '';
      dialog.remove();
    }
    function finish(kind, detail) {
      if (!task) return;
      const back = document.activeElement === stop;
      const final = {
        stopped:'Esecuzione interrotta.', timeout:'Tempo scaduto dopo 10 s.',
        limit:'Raggiunti 16 KiB. Esecuzione interrotta.',
        finished:'Esecuzione completata.', error:'Errore nel programma.',
        failed:'Python non disponibile. Riprova o verifica il runtime locale.',
        slow:'Avvio non riuscito entro 45 s. Riprova.'
      };
      output.append(task.decoder.decode());
      if (kind === 'error' && detail) {
        const first = detail.indexOf('  File "programma.py"');
        const message = first < 0 ? detail : detail.slice(first);
        output.append((output.textContent ? '\n' : '') + message.trimEnd());
      }
      if (!output.textContent && kind === 'finished') output.textContent = 'Nessun output. Usa print() per mostrare un risultato.';
      result.hidden = !output.textContent;
      dispose();
      stop.hidden = true;
      editor.readOnly = false;
      run.hidden = false;
      state(final[kind] || final.failed, kind === 'finished' ? 'ok' : kind === 'stopped' ? '' : 'error');
      sync();
      if (back) run.focus({preventScroll:true});
    }
    function start() {
      sync();
      if (run.disabled || active !== exit) return;
      const frame = element('iframe', 'lab-frame');
      frame.hidden = true;
      frame.title = 'Sessione Python isolata';
      frame.setAttribute('sandbox', 'allow-scripts');
      frame.referrerPolicy = 'no-referrer';
      frame.src = '/chat/lab-frame.html';
      const code = editor.value;
      const current = task = {frame, abort:new AbortController(), decoder:new TextDecoder()};
      const signal = task.abort.signal;
      result.hidden = true;
      output.textContent = '';
      run.hidden = editor.readOnly = restore.disabled = true;
      stop.hidden = false;
      stop.focus({preventScroll:true});
      state('Preparazione di Python…', 'busy');
      task.timer = setTimeout(() => finish('slow'), 45000);
      window.addEventListener('message', async event => {
        if (current !== task || task.port || event.source !== frame.contentWindow ||
            event.origin !== 'null' || event.data !== 'strata-lab-ready' || event.ports.length !== 1) return;
        const port = task.port = event.ports[0];
        port.onmessageerror = () => { if (task === current) finish('failed'); };
        port.onmessage = ({data}) => {
          if (current !== task) return;
          if (data.kind === 'running') {
            clearTimeout(task.timer);
            task.timer = setTimeout(() => finish('timeout'), 10000);
            state('In esecuzione…', 'busy');
          } else if (data.kind === 'out') {
            result.hidden = false;
            output.append(task.decoder.decode(data.bytes, {stream:true}));
          } else finish(data.kind, data.detail);
        };
        try {
          const parts = await files(signal);
          if (current === task) port.postMessage({kind:'start', code, parts}, parts);
        } catch { if (current === task) finish('failed'); }
      }, {signal});
      dialog.append(frame);
    }
    active = exit;
    close.onclick = exit;
    dialog.onclose = exit;
    dialog.oncancel = event => { event.preventDefault(); exit(); };
    run.onclick = start;
    stop.onclick = () => finish('stopped');
    editor.oninput = edited;
    restore.onclick = () => { editor.value = source; edited(); editor.focus(); };
    state('Le modifiche restano qui.');
    sync();
    dialog.showModal();
    close.focus({preventScroll:true});
  }
  function enhance(answer, message) {
    if (!bridge || message?.status !== 'done' || message.role !== 'assistant') return;
    for (const head of answer.querySelectorAll('.codebox > .codehead')) {
      if (head.querySelector('.lab-open') || !/^(?:python3?|py)$/i.test(head.firstElementChild?.textContent || '')) continue;
      const code = head.nextElementSibling?.querySelector(':scope > code');
      if (!code?.textContent.trim()) continue;
      const show = button('lab-open', 'Esegui');
      show.title = 'Controlla ed esegui il codice Python';
      show.setAttribute('aria-haspopup', 'dialog');
      show.onclick = () => open(code.textContent);
      head.insertBefore(show, head.querySelector('button'));
    }
  }
  function reset() { active?.(); }
  window.addEventListener('pagehide', reset);
  return {init(B) { bridge = B; }, enhance, reset};
})();
