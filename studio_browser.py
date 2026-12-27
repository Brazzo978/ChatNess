"""Read-only public browser captures with optional gestures on a disconnected copy."""
import asyncio
import json
import re
from urllib.parse import urlsplit

import studio_api as api
import studio_artifacts
import studio_labnet
import studio_research
import studio_render
import studio_tools
import studio_vm

_SCREEN = re.compile(r"(?i)\b(?:screenshot|schermata|cattura\s+(?:la\s+)?pagina|istantanea\s+(?:del|di)|screen\s*shot)\b")
_DO = re.compile(r"(?i)\b(?:clic\w+|click|apri\s+(?:la\s+)?(?:scheda|sezione|tendina|tab)|compila\w*|riempi\w*|espandi\w*|seleziona\w*|digita\w*|fill)\b")
_NO = re.compile(r"(?i)\b(?:come (?:fare|si fa|ottenere)|spiega\w* come|how to|non (?:fare|creare)|senza (?:fare |creare )?screenshot)\b")


async def _steps(job, text):
    if not _DO.search(text):
        return []
    raw = await job.plan([
        {"role": "system", "content": """Estrai solo gesti esplicitamente richiesti. Rispondi con un oggetto JSON
{"actions":[{"kind":"click","label":"testo esatto"},{"kind":"fill","label":"etichetta esatta","value":"valore esatto"}]}.
Copia alla lettera etichette e valori dalla richiesta. Massimo quattro gesti sulla pagina locale offline.
È possibile solo espandere una scheda/pannello o compilare un campo. Vietati invio, login, pagamento,
azioni esterne, credenziali o scritture sul sito. Se manca un'etichetta o il gesto è vietato usa {"actions":[]}."""},
        {"role": "user", "content": text[:2400]}])
    try:
        steps = json.loads(raw.strip().removeprefix("\x60\x60\x60json").removesuffix("\x60\x60\x60").strip())["actions"]
        if not isinstance(steps, list) or not 1 <= len(steps) <= 4:
            raise ValueError
        for step in steps:
            if not isinstance(step, dict) or step["kind"] not in ("click", "fill"):
                raise ValueError
            fields = ["label", "value"] if step["kind"] == "fill" else ["label"]
            if any(not isinstance(step[k], str) or not step[k].strip() or step[k] not in text for k in fields):
                raise ValueError
        return steps
    except (ValueError, KeyError, TypeError, AttributeError):
        raise api.Failure("Indica il testo esatto della scheda da aprire o del campo da compilare. Il browser non può inviare moduli.") from None


async def maybe_run(job):
    text = job.text.strip()
    if not (_SCREEN.search(text) and "://" in text) or job.files or _NO.search(text):
        return False
    if not studio_vm.enabled():
        raise api.Failure("Il browser isolato non è disponibile.", 503)
    web = (job.reply.get("web") or job.reply.get("research")) and studio_tools.capabilities(job.profile)["web"]
    import studio_workspace
    existing = await asyncio.to_thread(studio_artifacts.list_files, job.db, job.key)
    private = {studio_workspace._fold(row["name"]) for row in existing}
    urls = studio_workspace._public_urls(text, [], bool(web), private)
    if len(urls) != 1 or studio_research._NO_WEB.search(text):
        raise api.Failure("Per la cattura serve un solo indirizzo HTTPS pubblico, senza credenziali e con accesso web.")
    url = urls[0]
    gestures = await _steps(job, text)
    job.reply.update(workspace=True, web=True)
    job.parts = [{"type": "text", "text": text}]
    if await asyncio.to_thread(job.db.progress, job.key, job.token, api.encode(job.reply), parts=job.parts):
        raise asyncio.CancelledError
    await job.emit({"kind": "workspace", "action": "start", "label": "Apro il browser isolato"})
    try:
        raw = await studio_labnet.Reader(urls, job.emit).get(1)
        if len(raw) > 512*1024 or not re.search(rb"(?i)<(?:!doctype\s+html|html|head|body)\b", raw[:8192]):
            raise ValueError
        html = raw.decode("utf-8-sig", "replace")
        result = await studio_render.capture(url, html, gestures)
        png = result["png"]
        if not png.startswith(b"\x89PNG\r\n\x1a\n") or len(png)>2*1024**2:
            raise ValueError
        for step in result["actions"]:
            await job.emit({"kind": "workspace", "action": "run", "label": "Copia locale · " + step[:110]})
    except (OSError, EOFError, TimeoutError, RuntimeError, ValueError, KeyError):
        raise api.Failure("Impossibile acquisire la pagina o completare il gesto richiesto. Sono supportate pagine HTML pubbliche e leggere, senza login.") from None
    host = urlsplit(url).hostname
    data = await asyncio.to_thread(studio_artifacts.store, job.db, job.key, job.token, [("schermata-" + host[:90] + ".png", png)])
    await job.emit({"kind": "workspace", "action": "finish", "label": "Schermata pronta", "files": data})
    note = "Ho eseguito i gesti su una copia locale scollegata, senza inviare dati al sito. " if gestures else ""
    await job.emit({"type": "delta", "text": note + "Ho acquisito la pagina di **" + host + "**. Elementi ospitati su altri domini potrebbero mancare."})
    return True
