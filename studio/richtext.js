'use strict';
(() => {
 // Marked consumes code spans, fences, links and escapes before scanning their contents.
 // Only a per-render placeholder crosses the app's normal Markdown sanitizer.
 const displayOpen = /^(?:\$\$|\\\[)/;
 const delimiters = {'$$':'$$', '$':'$', '\\(':'\\)', '\\[':'\\]'};
 const maxTex = 4096;
 function formula(src, block) {
  const offset = block ? src.match(/^ {0,3}/)[0].length : 0;
  const open = src.slice(offset,offset+2);
  const left = Object.hasOwn(delimiters,open) ? open : open[0] === '$' ? '$' : '';
  if (!left || (block && !displayOpen.test(left))) return;
  const start = offset + left.length, right = delimiters[left];
  if (left === '$' && /\s/.test(src[start])) return;
  const limit = Math.min(src.length,start + maxTex + 1);
  for (let i=start;i<limit;i++) {
   if (left === '$' && src[i] === '\n') return;
   if (src.startsWith(right,i)) {
    const end = i + right.length;
    // Keep prices such as "$5 e $10" and shell variables as plain text.
    if (left === '$' && (/\s/.test(src[i-1]) || /[\d$]/.test(src[end]))) return;
    let length = end;
    if (block) {
     const tail = /^[ \t]*(?:\n|$)/.exec(src.slice(end));
     if (!tail) return;
     length += tail[0].length;
    }
    const tex = src.slice(start,i).trim();
    if (!tex) return;
    return {type:block?'richDisplay':'richInline',raw:src.slice(0,length),
            source:src.slice(offset,end),tex,display:displayOpen.test(left)};
   }
   if (src[i] === '\\') i++;
  }
 }

 function typeset(fragment, expressions) {
  let remaining = 12000, count = 0;
  for (const tag of fragment.querySelectorAll('i[title]')) {
   const token = expressions.get(tag.title);
   if (!token) continue;
   const {tex,display,source} = token;
   if (tag.closest('pre,code,kbd') || ++count > 96 || (remaining -= tex.length) < 0) {
    tag.replaceWith(source);
    continue;
   }
   const span = document.createElement('span');
   span.className = 'rich-math' + (display ? ' rich-display' : '');
   span.dir = 'ltr';
   try {
    // KaTeX creates DOM and accessible MathML itself. Never allow model-provided
    // markup, URLs, external resources or macros shared across expressions.
    katex.render(tex,span,{displayMode:display,output:'htmlAndMathml',trust:false,
      strict:'error',throwOnError:true,maxSize:12,maxExpand:250,macros:{}});
    if (display) span.tabIndex = 0;
    tag.replaceWith(span);
   } catch {
    tag.replaceWith(source);
   }
  }
 }

 function highlight(fragment, streaming) {
  if (!window.hljs) return;
  let remaining = streaming ? 4000 : 48000;
  for (const code of fragment.querySelectorAll('.codebox > pre > code:only-child')) {
   const lang = code.parentElement.previousElementSibling?.firstElementChild?.textContent.toLowerCase();
   if (!lang || lang === 'codice' || code.childElementCount) continue;
   const language = ({'c#':'csharp','c++':'cpp','ps1':'powershell','pwsh':'powershell',
                      'jsx':'javascript','tsx':'typescript','zsh':'bash'})[lang] || lang;
   const text = code.textContent;
   if (typeof language !== 'string' || !hljs.getLanguage(language) || text.length > 24000 || text.length > remaining) continue;
   remaining -= text.length;
   try {
    const result = hljs.highlight(text,{language,ignoreIllegals:true});
    const tokens = DOMPurify.sanitize(result.value,{RETURN_DOM_FRAGMENT:true,
      ALLOWED_TAGS:['span'],ALLOWED_ATTR:['class'],ALLOW_DATA_ATTR:false,ALLOW_ARIA_ATTR:false});
    // Copy, execution and export must still see exactly the original source.
    if (tokens.textContent !== text) continue;
    code.replaceChildren(tokens);
    code.classList.add('rich-code');
   } catch { /* An unsupported grammar must never hide the source. */ }
  }
 }

 function parse(text) {
  const expressions = new Map(), options = {gfm:true,breaks:true};
  let parser = marked;
  if (window.katex && /\$|\\[(\[]/.test(text)) {
   const nonce = crypto.getRandomValues(new Uint32Array(4)).join('-');
   function renderer(token) {
    const id = 'formula-'+nonce+'-'+expressions.size;
    expressions.set(id,token);
    return '<i title="'+id+'"></i>' + (token.type === 'richDisplay' ? '\n' : '');
   }
   parser = new marked.Marked({extensions:[
    {name:'richDisplay',level:'block',renderer,
     start(src){const i=src.search(/\n {0,3}(?:\$\$|\\\[)/);if(i>=0)return i+1},
     tokenizer(src){return formula(src,true)}},
    {name:'richInline',level:'inline',renderer,
     start(src){const i=src.search(/\$|\\[(\[]/);if(i>=0)return i},
     tokenizer(src){return formula(src,false)}}
   ]});
  }
  return {html:parser.parse(text,options),enhance(fragment,streaming=false){
   if (expressions.size) typeset(fragment,expressions);
   highlight(fragment,streaming);
  }};
 }
 window.StrataRichText = Object.freeze({parse});
})();
