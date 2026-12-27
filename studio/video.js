'use strict';
window.StrataVideo = (() => {
  let bridge, viewer;
  const valid = value => typeof value === 'string' && /^[a-zA-Z0-9_-]{1,160}$/.test(value);
  const seconds = value => value.toLocaleString('it-IT', {maximumFractionDigits:3}) + ' s';
  function el(tag, cls, text = '') {
    const node = document.createElement(tag);
    node.className = cls;
    node.textContent = text;
    if (tag === 'button') node.type = 'button';
    return node;
  }
  function reset() {
    const old = viewer;
    viewer = null;
    if (!old) return;
    if (old.open) old.close();
    old.querySelector('img')?.removeAttribute('src');
    old.remove();
  }
  function open(chatId, turn, video, title, caption) {
    if (bridge.chat()?.id !== chatId) return;
    reset();
    const modal = viewer = el('dialog', 'video-viewer');
    modal.setAttribute('aria-label', title);
    const head = el('div', 'video-head');
    const info = el('div', 'video-info');
    info.append(el('strong', '', title), el('span', '', caption));
    const zoom = el('button', 'video-zoom', '1:1');
    zoom.setAttribute('aria-label', 'Mostra a dimensioni reali');
    zoom.setAttribute('aria-pressed', 'false');
    zoom.disabled = true;
    const close = el('button', 'icon');
    close.setAttribute('aria-label', 'Chiudi mosaico');
    close.append(bridge.icon('close'));
    close.onclick = reset;
    head.append(info, zoom, close);
    const stage = el('div', 'video-stage');
    const message = el('div', 'video-status', 'Caricamento del mosaico…');
    message.setAttribute('role', 'status');
    const image = el('img', '');
    const times = el('ol', 'video-times');
    times.hidden = true;
    times.setAttribute('aria-label', 'Tempi dei fotogrammi');
    video.timestamps.forEach((value, index) => {
      const item = el('li', '');
      item.append(el('span', '', String(index + 1).padStart(2, '0')), seconds(value));
      times.append(item);
    });
    image.alt = 'Fotogrammi in ordine di lettura. Tempi in secondi ' +
      video.timestamps.map(seconds).join(', ') + '.';
    image.hidden = true;
    image.decoding = 'async';
    image.referrerPolicy = 'no-referrer';
    image.onload = () => {
      if (viewer !== modal || bridge.chat()?.id !== chatId) return;
      image.hidden = false;
      times.hidden = false;
      message.hidden = true;
      zoom.disabled = false;
    };
    image.onerror = () => {
      if (viewer !== modal) return;
      message.textContent = 'Mosaico non disponibile. Riaprilo tra poco.';
    };
    zoom.onclick = () => {
      const actual = stage.classList.toggle('video-actual');
      zoom.setAttribute('aria-pressed', String(actual));
      zoom.textContent = actual ? 'Adatta' : '1:1';
      zoom.setAttribute('aria-label', actual ? 'Adatta alla finestra' : 'Mostra a dimensioni reali');
      stage.tabIndex = actual ? 0 : -1;
      stage.scrollTo(0, 0);
    };
    stage.append(message, image);
    modal.append(head, stage, times);
    modal.onclose = () => { if (viewer === modal) reset(); };
    modal.onclick = e => { if (e.target === modal) reset(); };
    document.body.append(modal);
    modal.showModal();
    close.focus({preventScroll:true});
    image.src = '/chat-api/chats/' + chatId + '/video/' + turn + '/' + video.n;
  }
  function paint(node, m, chatId) {
    const old = node.querySelector('.video-list');
    const events = Array.isArray(m.events) ? m.events : [];
    const items = [];
    if (valid(chatId)) for (const event of events) {
      const v = event?.video, turn = m.request_id || v?.turn;
      if (!v || !valid(turn) || !Number.isInteger(v.n) || v.n < 1 || v.n > 3 ||
          !Number.isInteger(v.frames) || v.frames < 1 || v.frames > 16 ||
          !Number.isFinite(v.step) || v.step <= 0 ||
          !Array.isArray(v.timestamps) || v.timestamps.length !== v.frames ||
          !v.timestamps.every(t => Number.isFinite(t) && t >= 0)) continue;
      items.push({turn, v});
    }
    if (!items.length) { old?.remove(); return; }
    const key = JSON.stringify([chatId, items]);
    if (old?.videoKey === key) return;
    const list = el('div', 'video-list');
    list.videoKey = key;
    for (const {turn, v} of items) {
      const title = 'Mosaico video' + (items.length > 1 ? ' ' + v.n : '');
      const caption = v.frames + (v.frames === 1 ? ' fotogramma' : ' fotogrammi') + ' · passo ' +
        seconds(v.step) + (v.capped ? ' · limite di 16' : '');
      const button = el('button', 'video-open');
      button.setAttribute('aria-haspopup', 'dialog');
      const info = el('span', 'video-info');
      info.append(el('strong', '', title), el('span', '', caption));
      button.append(bridge.icon('grid'), info, bridge.icon('external'));
      button.onclick = () => open(chatId, turn, v, title, caption);
      list.append(button);
    }
    if (old) old.replaceWith(list);
    else node.querySelector('.answer')?.after(list);
  }
  return {init(api) { bridge = api; }, paint, reset};
})();
