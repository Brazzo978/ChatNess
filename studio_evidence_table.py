"""Give the planner a choice of projections over exact, attributable document fields."""
from dataclasses import dataclass
import json
import re
from urllib.parse import urlsplit

import studio_catalog as catalog
import studio_measurements
import studio_registry as registry
import studio_research as web
import studio_review as review


# Only column names and the user's question go to the selector. The reader, never
# the selector, supplies values, identifiers, display units, excerpts and links.
_SELECT = """Scegli una presentazione dei dati disponibili. Restituisci SOLO un oggetto JSON.
Le misure nell'elenco sono state lette separatamente per OGNI modello, con fonte per ogni dato.
Se la domanda chiede di confrontare soltanto queste misure in tabella, scegli
{"vista":"modelli"} per una riga per modello, o {"vista":"misure"} per una colonna per modello.
Gli interi in centimetri sono già arrotondati al centimetro. Le citazioni sono incluse.
Scegli {"vista":"sintesi"} se la domanda chiede anche altro, una valutazione o un consiglio,
calcoli, variazioni del programma o delle unità, altre colonne, se manca un dato,
se una colonna non interessa o se il formato sarebbe inappropriato. Non inventare campi."""

# A field label can be mentioned in either language, independently of the
# language of the source. These names also form a closed set of renderable cells.
_FIELDS = {
    "height": (r"altezz[ae]|heights?", "Altezza", "Height"),
    "width": (r"larghezz[ae]|widths?", "Larghezza", "Width"),
    "depth": (r"profondit[àa]|depths?", "Profondità", "Depth"),
    "length": (r"lunghezz[ae]|lengths?", "Lunghezza", "Length"),
    "water_per_cycle": (r"acqua|idric[oaie]|water", "Acqua per ciclo", "Water per cycle"),
    "energy_per_cycle": (r"energia|energetic[oaie]|energy|kwh", "Energia per ciclo", "Energy per cycle"),
}
_UNITS = {"water_per_cycle": {"L/ciclo": "L"}, "energy_per_cycle": {"kWh/ciclo": "kWh"}}
_DISTANCE = {"cm": "cm", "mm": "mm", "m": "m"}


@dataclass(frozen=True)
class Projection:
    question: str
    columns: tuple
    # (identifier, verified source number, URL, literal cells, original quotes)
    rows: tuple
    english: bool

    def choice(self):
        return [{"role": "system", "content": _SELECT},
                {"role": "user", "content": json.dumps({"domanda": self.question,
                 "colonne_disponibili": self.columns}, ensure_ascii=False)}]

    def render(self, orientation):
        def line(cells):
            return "| " + " | ".join(cells) + " |"

        if orientation == "modelli":
            header = ["Model" if self.english else "Modello", *self.columns]
            body = [[code, *[v + f" [{n}]" for v in values]]
                    for code, n, _, values, _ in self.rows]
        elif orientation == "misure":
            header = ["Measure" if self.english else "Misura", *[row[0] for row in self.rows]]
            body = [[name, *[values[i] + f" [{n}]" for _, n, _, values, _ in self.rows]]
                    for i, name in enumerate(self.columns)]
        else:
            return ""
        return "\n".join([line(header), line(["---"] * len(header)), *map(line, body)])

    def excerpts(self):
        # Show actual document spans in the citation popover. Avoid clipping a
        # measurement from the end of a long definition.
        result = []
        for _, n, url, _, quotes in self.rows:
            snippets = list(dict.fromkeys(" ".join(q.split()) for q in quotes))
            text = " … ".join(snippets)
            if len(text) > 420:
                text = max((q for q in snippets if len(q) <= 420), default="", key=len)
            if text:
                result.append({"n": n, "url": url, "excerpt": text})
        return result


def _columns(question):
    fields = []
    for key, (terms, _, _) in _FIELDS.items():
        match = re.search(r"\b(?:" + terms + r")\b", question, re.I)
        if match:
            fields.append((match.start(), key))
    return [key for _, key in sorted(fields)]


def prepare(question, sources, events):
    """Offer one unambiguous cross-document projection or defer to normal synthesis.

    Require an opened primary document per requested identifier. Do not mix
    regional variants, secondary PDFs, snippets or documents about several items.
    """
    if not question or len(question) > 1600 or len(sources) < 2:
        return None
    keys = _columns(question)
    if not keys:
        return None
    codes = web._product_codes(question)
    if not 2 <= len(codes) <= 6 or len(codes) != len(sources):
        return None
    owners = web._owners(question, codes)
    scope = registry.scope(question)
    if not owners or scope == "combined":
        return None
    # Conversion, scaling and different denominators belong to the full workflow.
    if re.search(r"(?i)\b(?:per|every|ogni)\s*\d|/\s*\d|\b(?:ml|cl|gal|wh|pollici|inches|feet)\b", question):
        return None
    lang_en = bool(re.search(r"(?i)\b(?:compare|give|show|table|please|per cycle|depth|width|height|length)\b", question))
    distances = set(re.findall(r"(?i)\b(?:m|cm|mm)\b", question.lower()))
    opened = {(e.get("n"), e.get("url")) for e in events
              if e.get("kind") == "result" and e.get("full") is True and type(e.get("n")) is int}
    rows, seen, headers = [], set(), None
    for code in codes:
        matches = [r for r in sources if web._exact_identifier(r.get("titolo", ""), code)]
        if len(matches) != 1:
            return None
        row = matches[0]
        n, url, text = row.get("numero"), row.get("url"), row.get("passaggi")
        if (type(n) is not int or n < 1 or not isinstance(url, str) or (n, url) not in opened
                or n in seen or url in seen or not isinstance(text, str) or len(text) > 16000
                or row.get("tipo_fonte") or any(web._exact_identifier(text, c) for c in codes if c != code)
                or not catalog._verified(text, code, owners[code])):
            return None
        try:
            link = urlsplit(url)
            if link.scheme != "https" or not link.hostname or link.username is not None:
                return None
            if catalog._registry(row):
                if scope == "manufacturer" or row.get("verifica_documento") != "".join(code):
                    return None
            elif scope == "registry" or not owners[code] or not web._is_brand(row, owners[code]):
                return None
        except ValueError:
            return None
        seen.update((n, url))
        fields = {m["key"]: m for m in studio_measurements.extract_measurements(text)}
        labels, values, evidence = [], [], []
        for k in keys:
            f = fields.get(k)
            if not f or f["unit"] not in _UNITS.get(k, _DISTANCE):
                return None
            if k not in _UNITS and distances and distances != {f["unit"]}:
                return None
            if not re.fullmatch(r"[0-9]{1,6}(?:[.,][0-9]{1,6})?", f["value"]):
                return None
            if (not f["quote"] or f["quote"] not in text or f["value"] not in f["quote"]
                    or re.search(r"(?i)\b(?:arrotond\w*|rounded)\b", question)
                    and re.search(r"[.,]", f["value"])):
                return None
            unit = _UNITS.get(k, _DISTANCE)[f["unit"]]
            labels.append(f"{_FIELDS[k][2 if lang_en else 1]} ({unit})")
            values.append(f["value"])
            evidence.append(f["quote"])
        if headers and headers != labels:
            return None
        headers = labels
        rows.append((web._identifier(question, code), n, url, tuple(values), tuple(evidence)))
    return Projection(question, tuple(headers), tuple(rows), lang_en)


def _requested_rows(question):
    """Keep explicit axes, independently of the order in which the source pages arrived."""
    if re.search(r"(?i)\b(?:non|senza|invece|anziché|not|instead|without)\b", question):
        return ""
    items = r"(?:modell[oi]|prodott[oi]|sigl[ae]|models?|products?|items?)"
    fields = r"(?:misur[ae]|caratteristic(?:a|he)|parametr[oi]|specific(?:a|he)|metrics?|measurements?|fields?)"
    rows = r"(?:rig(?:a|he)|rows?)"
    columns = r"(?:colonn[ae]|columns?)"
    orders = set()
    for labels, same, transposed in ((items, "modelli", "misure"), (fields, "misure", "modelli")):
        for axis, orientation in ((rows, same), (columns, transposed)):
            if (re.search(rf"(?i)\b{labels}\s+(?:(?:in|su|per|nelle|sulle|as|on|by)\s+)?{axis}\b", question)
                    or re.search(rf"(?i)\b{axis}\s+(?:per|for|per ogni|per ciascun[oa]?|for each)\s+{labels}\b", question)):
                orders.add(orientation)
    return orders.pop() if len(orders) == 1 else ""


def selected(raw, projection, sources):
    """Model output can select an orientation but cannot contribute any cell text."""
    try:
        choice = json.loads(raw)
    except (ValueError, TypeError, RecursionError):
        return ""
    if not isinstance(choice, dict) or set(choice) != {"vista"}:
        return ""
    if choice["vista"] not in ("modelli", "misure"):
        return ""
    report = projection.render(_requested_rows(projection.question) or choice["vista"])
    return report if report and not review.report_checks(report, sources) else ""
