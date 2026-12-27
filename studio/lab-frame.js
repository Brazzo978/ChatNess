'use strict';
(() => {
  // Both the embedding iframe and its HTTP policy require a unique opaque origin.
  if (self === parent || self.origin !== 'null' || !document.currentScript?.nonce) return;
  const {port1: control, port2} = new MessageChannel();
  const maxBytes = 16384;
  let worker, url, phase = 'waiting', remaining = maxBytes, timer;
  function end(kind, detail) {
    if (phase === 'done') return;
    phase = 'done';
    clearTimeout(timer);
    worker?.terminate();
    if (url) URL.revokeObjectURL(url);
    control.postMessage({kind, detail});
    control.close();
  }
  // This function is serialized into a dedicated worker. The program itself
  // is never interpolated into JS, HTML or a URL. Blob workers inherit the frame CSP.
  async function boot(load, createModule) {
    if (self.origin !== 'null' || typeof window !== 'undefined') throw Error('origin');
    self.onmessage = async ({data}) => {
      self.onmessage = null;
      let started = false;
      const send = self.postMessage.bind(self);
      try {
        const {code, wasm, zip, lock} = data;
        const root = 'https://pyodide.invalid/';
        // Pyodide expects two fetch Responses. Only serve the supplied buffers.
        // CSP connect-src 'none' also applies to the native fetch implementation.
        self.fetch = async input => {
          if (String(input) === root + 'pyodide.asm.wasm') return new Response(wasm, {headers:{'Content-Type':'application/wasm'}});
          if (String(input) === root + 'python_stdlib.zip') return new Response(zip);
          throw TypeError('Accesso alla rete disabilitato.');
        };
        const py = await load({
          indexURL: root, packageBaseUrl: root, createPyodideModule: createModule,
          lockFileContents: JSON.parse(new TextDecoder().decode(lock)),
          jsglobals: Object.create(null), stdin: () => undefined,
          stdout: () => {}, stderr: () => {}
        });
        let left = 16384;
        const write = bytes => {
          if (left > 0) {
            const piece = bytes.slice(0, left);
            left -= piece.byteLength;
            send({kind:'out', bytes:piece});
          }
          return bytes.byteLength;
        };
        py.setStdout({write});
        py.setStderr({write});
        started = true;
        send({kind:'running'});
        const result = py.runPython(code, {filename:'programma.py'});
        result?.destroy?.();
        send({kind:'finished'});
      } catch (error) {
        const detail = started ? String(error).slice(-4096) : '';
        send({kind:started ? 'error' : 'failed', detail});
      }
    };
  }
  function report({data}) {
    if (phase === 'starting' && data?.kind === 'running') {
      phase = 'running';
      timer = setTimeout(() => end('timeout'), 10000);
      control.postMessage({kind:'running'});
    } else if (phase === 'running' && data?.kind === 'out' && data.bytes instanceof Uint8Array) {
      const bytes = data.bytes.slice(0, remaining);
      remaining -= bytes.byteLength;
      control.postMessage({kind:'out', bytes});
      if (!remaining) end('limit');
    } else if (phase === 'running' && data?.kind === 'error') {
      end('error', typeof data.detail === 'string' ? data.detail.slice(-4096) : '');
    } else if (phase === 'running' && data?.kind === 'finished') {
      end('finished');
    } else {
      end('failed');
    }
  }
  control.onmessage = ({data}) => {
    if (data?.kind === 'stop') return end('stopped');
    if (phase !== 'waiting' || data?.kind !== 'start') return;
    phase = 'starting';
    try {
      const {parts:[module, asm, wasm, zip, lock], code} = data;
      // Chrome cannot load module workers from an opaque blob URL. Bundle
      // the pinned 314.0.3 ES modules as a single script, with imports disabled.
      const decode = new TextDecoder();
      const loader = decode.decode(module);
      const factory = decode.decode(asm);
      const initName = loader.match(/\b(\w+) as loadPyodide\b/)?.[1];
      const createName = factory.match(/export default (\w+);\s*$/)?.[1];
      if (!initName || !createName) throw Error();
      const source = [
        '"use strict"; self.importScripts = undefined; (() => {\n',
        factory.replaceAll('import.meta.url', 'self.location.href').replace(/export default \w+;\s*$/, ''),
        '\n', loader.replace(/export\{[^}]+\};/, ''), '\n;(',
        boot.toString(), ')(', initName, ',', createName, ');\n})();'
      ];
      url = URL.createObjectURL(new Blob(source, {type:'text/javascript'}));
      worker = new Worker(url, {type:'classic', name:'strata-python'});
      worker.onerror = event => { event.preventDefault(); end('failed'); };
      worker.onmessageerror = () => end('failed');
      worker.onmessage = report;
      worker.postMessage({code, wasm, zip, lock}, [wasm, zip, lock]);
    } catch { end('failed'); }
  };
  window.addEventListener('pagehide', () => end('stopped'), {once:true});
  parent.postMessage('strata-lab-ready', location.origin, [port2]);
})();

