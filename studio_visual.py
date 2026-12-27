"""Compose self-contained controls before writing prose. Unknown facts still use research."""
import asyncio
import copy
import json
import logging
import re

import studio_research as research
import studio_rich as rich

_LOG = logging.getLogger("strata-chat")

# Only suppress a regular answer for explicit construction with its own inputs.
_BUILD = re.compile(r"(?i)\b(?:disegn\w+|fammi|fai|mostra\w*|voglio|vorrei|prepara\w*|crea\w*|"
                    r"dammi|genera\w*|aggiungi|metti|costruisc\w*|provide|make|give me|create|draw|show|build)\b")
_CODE = re.compile(r"(?i)\b(?:html|react|css|javascript|python|mermaid|codice|code|script|how to|come si|"
                   r"scrivi|spiega\w*|descrivi|confront\w*|consigl\w*|why|perch[eé]|spendere|prezz\w*|"
                   r"ufficial\w*|download|scaricabile|allegato|file\s+(?:pdf|excel)|site:|e-?mail|password)\b|"
                   r"https?://|www\.|\x60|(?:^|\s)/\w+")
_FILE_OUTPUT = re.compile(r"(?i)\b(?:esport\w*|salv\w*|alleg\w*|genera\w*|produc\w*|export\w*|save|attach\w*)\b"
                          r"[^.;\n]{0,32}\b(?:file|pdf|csv|xlsx|excel|svg|png|json|zip)\b")
_CONTROL = re.compile(r"(?i)\b(?:configurator\w*|modul[oi]\s+(?:interattiv\w*|da compilare|compilabil\w*)|form|"
                      r"slider\w*|cursori?|radio button|checkbox|menu a (?:tendina|discesa)|camp[io] (?:di testo|input))\b")
_INLINE = re.compile(r"(?i)\b(?:in chat|qui|inline|interattiv\w*|interactive)\b")
_TITLE = re.compile(r"(?i)\b(?:titolo|title)\s*[:=]\s*([^.\n\r]{1,70})")
_PAIR = re.compile(r"([^\d|:<>\n,;=]{1,48}?)(?:\s*[:=]\s*|\s+)([-+]?\d{1,12}(?:[.,]\d{1,6})?)")
_LIST = re.compile(r"(?i)\b(?:includ\w*|con le seguenti|quest[ei]|seguenti|these|following|attivit[àa]|tasks?|passaggi)\b")
_PLOT = re.compile(r"(?i)\b(?:a line[ae]|line chart|line plot|andamento)\b")
_TABLE = re.compile(r"(?i)\b(?:tabell[ae]|tables?)\b")
_CONTROL_TYPES = ("form", "checklist", "diagram")
_PANEL_TYPES = ("chart", "table", *_CONTROL_TYPES)
_HEADING = (r"[ \t]*(?:(?:[-*]|\d{1,2}[.)])[ \t]+)?(?:\*\*)?(?:"
            + "|".join(f"(?P<{kind}>{rich._INTENTS[kind].pattern})" for kind in _PANEL_TYPES) + ")")
_SECTION = re.compile(r"(?:^|(?<=[.!?;])[ \t]+)" + _HEADING, re.I | re.M)
_INLINE_HEADING = re.compile(_HEADING, re.I)
_NODE = r"[^\W\d][\w.+-]{0,39}"
_NODE_LABEL = re.compile(
    rf"(?P<left>{_NODE})(?=\s*(?:→|->))|(?:→|->)(?P<right>\s*{_NODE})(?=\s*(?:[,.;\n]|\b(?:e|and)\b|$))", re.I)
_SAME_DATA = re.compile(r"(?i)\b(?:stessi dati|stesse serie|same (?:data|series))\b")
_HEADINGS = {"chart": "Grafico", "table": "Tabella", "form": "Configuratore",
             "checklist": "Checklist", "diagram": "Diagramma"}


def _inline_series(text, kinds):
    """Recognize a complete flat list in the request. Never deduce missing pairs."""
    if "chart" not in kinds or len(text) > 1600:
        return None
    match = _TITLE.search(text)
    title = match[1].strip(" «»\"“”") if match else None
    if match:
        text = text[:match.start()] + text[match.end():]
    pieces = re.split(r"(?i)(?:\bdati\b|\bvalori\b|\bdata\b)?\s*:\s*|\n", text.strip(" .!\t"))
    data = []
    for line in (text.partition(":")[2], "\n".join(pieces[1:]), text):
        points = []
        for pair in re.split(r"[,;]\s+(?=[^\d])|;|\n", line.strip(" .!\t\n")):
            item = _PAIR.fullmatch(pair.strip())
            if not item or not item[1].strip():
                break
            category, raw = item[1].strip(), item[2].replace(",", ".")
            if len(category.split()) > 4 or re.fullmatch(r"[+-]?[1-9]\d{0,2}\.\d{3}", raw):
                break
            number = float(raw) if "." in raw else int(raw)
            points.append({"category": category, "value": number})
        else:
            if 2 <= len(points) <= 100 and len({p["category"].casefold() for p in points}) == len(points):
                data = points
                break
    if not data:
        return None
    label = title or "Valore"
    chart = {"id": "plot", "type": "chart", "chartType": "line" if _PLOT.search(text) else "bar",
             "series": [{"label": label, "dataKey": "value"}], "xKey": "category", "data": data}
    if title:
        chart["caption"] = title
    blocks = [chart]
    if _TABLE.search(text):
        blocks.append({"id": "data", "type": "table", "rows": data,
                       "columns": [{"label": "Categoria", "key": "category"}, {"label": label, "key": "value"}]})
    return blocks


def _sections(text):
    """Find named clauses without tokenizing the supplied values or controls."""
    marks = list(_SECTION.finditer(text))
    colon = text.find(":")
    if colon >= 0 and not any(rich._INTENTS[kind].search(text, 0, colon) for kind in _PANEL_TYPES):
        first = _INLINE_HEADING.match(text, colon + 1)
        if first and (not marks or first.start() < marks[0].start()):
            marks.insert(0, first)
    sections = [(marker.lastgroup, marker.start(marker.lastgroup),
                 marks[i + 1].start() if i + 1 < len(marks) else len(text))
                for i, marker in enumerate(marks)]
    if marks and marks[0].start():
        end = marks[0].start()
        leading = [(kind, rich._INTENTS[kind].search(text, 0, end)) for kind in _PANEL_TYPES]
        leading = [(kind, match.start()) for kind, match in leading if match]
        if len(leading) == 1:
            kind, start = leading[0]
            clause = text[start:end].strip(" .;!?\t\r\n")
            if (kind == "chart" and _inline_series(clause, {kind})) or _controls(clause, {kind}):
                sections.insert(0, (kind, start, end))
    return sections


def _intent_text(text, sections):
    """Quoted-by-structure node names can coincide with search keywords."""
    spans = [(start, end) for kind, start, end in sections if kind == "diagram"]
    if not sections and rich._INTENTS["diagram"].search(text):
        spans = [(0, len(text))]
    chars = list(text)
    for start, end in spans:
        for match in _NODE_LABEL.finditer(text, start, end):
            first, last = match.span(match.lastgroup)
            chars[first:last] = " " * (last - first)
    return "".join(chars)


def _controls(text, kinds):
    wanted = set()
    if "checklist" in kinds and (":" in text or _LIST.search(text) or "\n" in text):
        wanted.add("checklist")
    if "diagram" in kinds and (_INLINE.search(text) or "→" in text or "->" in text or ":" in text):
        wanted.add("diagram")
    if ("form" in kinds and _CONTROL.search(text) and
            (":" in text or "," in text or " e " in text or len(re.findall(r"\d+", text)) > 1)):
        wanted.add("form")
    return wanted


def _panel_inputs(text, sections, kinds):
    order = [kind for kind, _, _ in sections]
    if len(order) != len(set(order)) or set(order) != kinds:
        return None
    clauses = {kind: text[start:end].strip(" .;!?\t\r\n") for kind, start, end in sections}
    for kind in order:
        if kind in _CONTROL_TYPES:
            clause = clauses[kind]
            if not _controls(clause, {kind}) or ":" in clause and not clause.partition(":")[2].strip(" *\t\r\n"):
                return None
    blocks = {}
    if "chart" in clauses:
        chart = _inline_series(clauses["chart"], {"chart"})
        if not chart:
            return None
        blocks["chart"] = chart[0]
    if "table" in clauses:
        table = None
        if blocks and _SAME_DATA.search(clauses["table"]):
            table = blocks["chart"]
        else:
            parsed = _inline_series(clauses["table"], {"chart"})
            if parsed:
                table = parsed[0]
        if not table:
            return None
        blocks["table"] = {"id": "data", "type": "table", "rows": table["data"],
                           "columns": [{"label": "Categoria", "key": "category"},
                                       {"label": table["series"][0]["label"], "key": "value"}]}
    controls = {kind: clauses[kind] for kind in order if kind in _CONTROL_TYPES}
    return order, blocks, controls


async def _compose(job, wanted, *, clauses=None):
    job.visual_attempted = True
    if clauses is None:
        await job.emit({"kind": "tool", "action": "compose", "label": "Preparo i controlli interattivi"})
    shadow = copy.copy(job)
    shadow.reply = {**job.reply, "events": []}
    if clauses is not None:
        shadow.text = "\n".join(clauses)
    captured = []

    async def accept(event):
        captured.append(event)

    shadow.emit = accept
    if not await rich.maybe_run(shadow, primary=wanted):
        return None
    if len(captured) != 1 or captured[0].get("kind") != "rich" or captured[0].get("action") != "render":
        return None
    return captured[0]["ui"]["blocks"]


async def _panel(job, order, by_kind, controls):
    if controls:
        composed = await _compose(job, set(controls), clauses=dict.fromkeys(controls.values()))
        if not composed or len(composed) != len(controls) or {b["type"] for b in composed} != set(controls):
            return None
        by_kind.update((b["type"], {**b, "id": "panel-" + b["type"]}) for b in composed)
    return [{"id": "panel", "type": "grid", "columns": 2, "children": [by_kind[kind] for kind in order]}]


def _outline(payload):
    """Build the accessible and exportable alternative only from validated fields."""
    def clean(value):
        if value is None:
            return "—"
        if isinstance(value, bool):
            return "Sì" if value else "No"
        return re.sub(r"([\\\x60*_<>\[\]|#])", r"\\\1", " ".join(str(value).split()))
    def content(block, kind):
        lines = []
        if kind == "form":
            if block.get("description"):
                lines.extend([clean(block["description"]), ""])
            for field in block["fields"]:
                options = field.get("options", ())
                value = next((o["label"] for o in options if o["value"] == field["value"]), field["value"])
                suffix = (" " + clean(field["unit"])) if field.get("unit") else ""
                limits = f' ({clean(field["min"])}–{clean(field["max"])})' if "min" in field else ""
                choices = " · Opzioni: " + ", ".join(clean(o["label"]) for o in options) if options else ""
                lines.append(f'- **{clean(field["label"])}** · {clean(value) or "—"}{suffix}{limits}{choices}')
        elif kind == "checklist":
            lines.extend(f'- [{"x" if item.get("checked") else " "}] {clean(item["label"])}' for item in block["items"])
        elif kind == "diagram":
            nodes = {n["id"]: clean(n["label"]) for n in block["nodes"]}
            for edge in block["edges"]:
                lines.append(f'- {nodes[edge["from"]]} → {nodes[edge["to"]]}' +
                             (f' ({clean(edge["label"])})' if edge.get("label") else ""))
            used = {e[k] for e in block["edges"] for k in ("from","to")}
            lines.extend("- " + name for n, name in nodes.items() if n not in used)
        elif kind in {"table", "chart"}:
            if kind == "chart":
                cols = [(block["xKey"], block.get("xAxisLabel", "Categoria"))] + [
                    (s["dataKey"], s["label"]) for s in block["series"]]
                rows = block["data"]
            else:
                cols = [(c["key"], c["label"]) for c in block["columns"]]
                rows = block["rows"]
            lines.extend(["| " + " | ".join(clean(col) for _, col in cols) + " |",
                          "|" + "---|" * len(cols)])
            lines.extend("| " + " | ".join(clean(row.get(k)) for k, _ in cols) + " |" for row in rows)
            if block.get("caption") and block["caption"] != block.get("title"):
                lines.extend(["", clean(block["caption"])])
        elif kind == "workspace":
            lines.append("I file disponibili in questa conversazione sono consultabili in **File della chat**.")
        return lines

    def walk(blocks, grouped=False):
        for block in blocks:
            kind = block["type"]
            if kind == "chart" and any(b["type"] == "table" and b["rows"] == block["data"] for b in blocks):
                continue
            heading = block.get("title") or (_HEADINGS.get(kind) if grouped else None)
            if heading:
                yield "**" + clean(heading) + "**"
                yield ""
            if kind in {"card", "grid", "row"}:
                yield from walk(block["children"], grouped or kind == "grid")
            else:
                yield from content(block, kind)
                yield ""

    return "\n".join(walk(payload["blocks"])).strip()


async def primary(job):
    """Use a single atomic event when it fully answers a self-contained request."""
    reply, text = job.reply, job.text
    if (not job.rich or not rich.enabled() or len(text) > rich.MAX_REQUEST or job.files
            or reply.get("research") or reply.get("web") and not reply.get("auto_web")
            or reply.get("style") not in {"auto", "chart"} or (job.parts and len(job.parts) > 1)
            or rich._already_handled(reply, reply["events"]) or not _BUILD.search(text)
            or _CODE.search(text) or _FILE_OUTPUT.search(text) or research._FRESH.search(text)
            or research._REQUEST_LOOKUP.search(text) or research._product_codes(text)):
        return False
    sections = _sections(text)
    intent = _intent_text(text, sections)
    if research._EXTERNAL.search(intent):
        return False
    kinds = rich._components(intent, reply.get("style"), set())
    if not _CONTROL.search(intent):
        kinds.discard("form")
    if not kinds:
        return False
    try:
        if len(sections) > 1:
            plan = _panel_inputs(text, sections, kinds)
            if not plan:
                return False
            order, by_kind, controls = plan
            blocks = await _panel(job, order, by_kind, controls)
        else:
            blocks = _inline_series(text, kinds)
            if kinds == {"workspace"} and not re.search(r"(?i)\b(?:elimina|rinomina|modifica|cancella|scarica|esporta|archivia)\b", text):
                blocks = [{"type": "workspace", "id": "workspace"}]
            wanted = _controls(text, kinds)
            if wanted and (blocks or kinds - wanted):
                return False
            if len(wanted) > 1:
                order = sorted(wanted, key=lambda kind: rich._INTENTS[kind].search(intent).start())
                blocks = await _panel(job, order, {}, dict.fromkeys(order, text))
            elif wanted:
                blocks = await _compose(job, wanted)
            elif kinds - {"chart", "table", "workspace"}:
                return False
        if not blocks:
            return False
        ui = rich.parse_payload(json.dumps({"version": rich.VERSION, "blocks": blocks}, ensure_ascii=False))
        alternate = _outline(ui)
    except Exception as exc:
        _LOG.info("Optional UI unavailable (%s)", type(exc).__name__)
        return False
    if not alternate:
        return False
    job.reply["web"] = False
    job.parts = [{"type": "text", "text": text}]
    if await asyncio.to_thread(job.db.progress, job.key, job.token, parts=job.parts):
        raise asyncio.CancelledError
    await job.emit({"kind": "rich", "action": "render", "label": "Risposta interattiva", "ui": ui, "fallback": True})
    await job.emit({"type": "delta", "text": alternate})
    return True
