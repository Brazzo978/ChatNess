"""Traceable decimal conversions on explicit values in a single document."""
from decimal import Decimal
import re
import unicodedata

_VALUE = r"(?<![\d.,+-])(\d{1,5}(?:[.,]\d{1,6})?)"
_LENGTH = re.compile(_VALUE + r"\s*(mm|cm)\b", re.I)
_RATIO = re.compile(r"(?i)\b(kwh|wh|mah|litri|litres|grammi|grams|kg)\s*(?:/\s*|per\s+)([1-9]\d{0,3})\s+"
                    r"(cicl[oi]|cycles?|giorn[oi]|days?|ore|hours?|unità|units?|pezzi|items?)\b")
_PERIOD = {"ciclo":r"cicl[oi]s?|cycles?|(?:betriebs)?zyklus|zykl[eu]n", "giorno":"giorn[oi]|days?", "ora":"or[ae]|hours?",
           "unità":"unità|units?", "pezzo":"pezz[oi]|items?"}


def _fmt(number):
    return format(number.normalize(),"f")


def facts(question, row):
    body = unicodedata.normalize("NFKC",row.get("passaggi") or "")
    if not body:
        return []
    # Reconnect words hyphenated across lines by PDF extraction. Keep ranges intact.
    body = re.sub(r"(?<=[A-Za-zÀ-ÿ])-\s+(?=[a-zà-ÿ])","",body)
    facts = []
    def add(source, op, value, unit, title):
        raw = Decimal(source.replace(",", "."))
        factor = Decimal(value)
        answer = raw * factor if op == "*" else raw / factor
        entry = (title, f"{_fmt(raw)} {op} {value} = {_fmt(answer)}",f"{_fmt(answer)} {unit}")
        if entry not in facts:
            facts.append(entry)

    if re.search(r"(?i)\b(?:dimension\w*|misur\w*|larghezz\w*|altezz\w*|profondit\w*|lunghezz\w*|size|width|depth|length|height|mm|cm)\b",question):
        for m in _LENGTH.finditer(body):
            unit = m[2].lower()
            target, op = ("cm","/") if unit == "mm" else ("mm","*")
            if re.fullmatch(r"[1-9]\d{0,2}[.,]\d{3}",m[1]):
                continue
            add(m[1],op,"10",target,m[1]+" "+unit)
            if len(facts) >= 10:
                break
    for goal in list(_RATIO.finditer(question))[:3]:
        unit, scale, period = goal.groups()
        family = next((v for v in _PERIOD.values() if re.fullmatch(v,period,re.I)),None)
        if not family:
            continue
        label = r"\b" + re.escape(unit) + r"\s*(?:/\s*|(?:per|por|pro|par)\s+)(?:" + family + r")\b"
        values = {m[1] for m in re.finditer(_VALUE + r"\s*" + label, body, re.I)}
        # A structured regulatory PDF can contain the long definition before its numeric value.
        # Only trust one decimal on a bounded span ending at the next field; no other decimal may intervene.
        if body.startswith("PDF · ") and row.get("verifica_documento"):
            for m in re.finditer(label, body, re.I):
                scope = body[m.end():m.end()+260]
                match = re.match(r"(?:\s*[:=]\s*|(?:(?!\d[.,]\d|PDF · |[=<>%]).){1,235}?[.]\s+)"
                                 r"(\d{1,4}[.,]\d{1,6})\s+(?=[A-ZÀ-Ü])", scope)
                if match:
                    values.add(match[1])
        values = {v.replace(",",".") for v in values}
        if len(values) == 1:
            raw = values.pop()
            add(raw, "*", scale, f"{unit}/{scale} {period}", f"{raw} {unit} per unità")
    return facts


def enrich(question, rows):
    """Keep local derivations separate from the source passages shown to the reader."""
    count = 0
    for row in rows:
        values = facts(question, row)
        if values:
            row["calcoli"] = [expression for _,expression,_ in values]
            row["conversioni_locali"] = [{"originale": a, "calcolato": b} for a,_,b in values]
            count += len(values)
    return count
