"""Deterministic data candidates from the visible answer and the original question."""

from datetime import date
from decimal import Decimal, ROUND_HALF_UP, localcontext
import json
import re
import unicodedata


_LIMIT = 64_000
_SAFE_NUMBER = 9_007_199_254_740_991
_PIPE = re.compile(r"(?<!\\)(?:\\\\)*(\|)")
_DIVIDER = re.compile(r":?-+:?")
_FENCE = re.compile(r"^ {0,3}(?:(?:[-*+] |\d{1,9}[.)] ))?(`{3,}|~{3,})(.*)$")
_TICKS = re.compile(r"(?<![\\`])`+(?!`)")
_INDENT = re.compile(r"^(?: {4}| {0,3}\t)")
_BLOCK = re.compile(r"^(?:[><]|#{1,6}\s|[-*+]\s|\d{1,9}[.)]\s|(?:[-*_]\s*){3,}$)")
_HTML_BLOCK = re.compile(r"^\s*<(pre|code|script|style|textarea)\b", re.I)
_HTML_CONTAINER = re.compile(r"^ {0,3}</?[A-Za-z][A-Za-z0-9-]*(?:\s|/?>|$)")
_MARKUP = re.compile(r"[<>`*\\\[\]{}]|~~|(?<!\w)_(?!\s)|(?<!\s)_(?!\w)|"
                     r"&(?:\w+|#\w+);|(?:https?://|www\.)|[\w.%+-]+@[\w.-]+\.[A-Za-z]{2,}", re.I)
_TOTAL = re.compile(r"^(?:grand\s+total|(?:sub)?total[ies]?|tot\.|somma|sum|media|average|mean|"
                    r"complessiv[oa])(?=\W|$)", re.I)
_ID = re.compile(r"^(?:id\b|identificat\w*\b|codic[ei]\b|codes?\b|sku\b|"
                 r"cap\b|zip\b|postal code\b|ean\b|isbn\b|upc\b|gtin\b|"
                 r"serial(?:e| number)?\b|(?:part|model|ref(?:erence)?)\s+no\.?\b|"
                 r"port[ae]\b|ports?\b|rank\b|posizione\b|version\w*\b|"
                 r"anno\b|year\b|#|n\.?[°º.]?$|"
                 r"(?:numero|number)\s+(?:di serie|d[’']ordine|identificat\w*))", re.I)
_ARTICLE = re.compile(r"^(?:(?:i|il|lo|la|le|gli|the)\s+|l[’'])", re.I)
_MONTHS = (
    "gen gennaio jan january", "feb febbraio february", "mar marzo march",
    "apr aprile april", "mag maggio may", "giu giugno jun june", "lug luglio jul july",
    "ago agosto aug august", "set sett settembre sep sept september",
    "ott ottobre oct october", "nov novembre november", "dic dicembre dec december",
)
_DAYS = (
    "lun lunedì mon monday", "mar martedì tue tues tuesday", "mer mercoledì wed wednesday",
    "gio giovedì thu thur thurs thursday", "ven venerdì fri friday",
    "sab sabato sat saturday", "dom domenica sun sunday",
)
_DATE = re.compile(r"(?:19|20)[0-9]{2}(?:[-/](?:0[1-9]|1[0-2])(?:[-/](?:0[1-9]|[12][0-9]|3[01]))?)?")

# Recognize notation, never infer or convert its unit/scale from magnitude.
_MONEY = r"€|£|\$|¥|EUR|GBP|USD|JPY|CHF|CAD|AUD"
_UNIT = (rf"{_MONEY}|%|‰|°[CF]?|[kmMG]?Hz|[kM]?Wh?|[kM]?g|[ckm]?m[²³]?|"
         r"(?:km|m)/[hs]|[kMGTP]?i?[bB](?:/s)?|[kMG]bps|bps|[mµμ]?[sSlL]|"
         r"min(?:uti?)?|h|ore|giorn[oi]|days?|hours?|seconds?|minutes?|"
         r"fps|dB(?:A)?|Pa|kPa|mAh|Ah|V|A|kJ|J|pezzi|pcs|unità|units?")
_UNIT_ONLY = re.compile(rf"(?:{_UNIT})")
_HEADER_END = re.compile(r"(?:\(([^()]*)\)|\[([^\[\]]*)\])$")
_HEADER_TAIL = re.compile(rf"(?:^|[\s/])({_UNIT})$")
_QUANTITY = re.compile(
    rf"(?P<sign>[+−-])?\s*(?P<prefix>{_MONEY})?\s*(?P<inner>[+−-])?\s*"
    r"(?P<digits>[0-9][0-9.,'’ \u00a0\u2009\u202f]*[0-9]|[0-9]|[.,][0-9]+)"
    rf"\s*(?P<suffix>{_UNIT})?"
)

_LABEL_WORD = r"[^\W\d_][^\W_]*(?:[’'/-][^\W_]+)*"
_BARE_PAIR = re.compile(rf"({_DATE.pattern}|{_LABEL_WORD}(?:[ \t]+{_LABEL_WORD}){{0,4}})[ \t]+(.+)")
_EXPLICIT_PAIR = re.compile(
    rf"({_DATE.pattern}|{_LABEL_WORD}(?:[ \t]+(?:{_LABEL_WORD}|[0-9]+)){{0,5}})\s*:\s*(.+)"
)
_POINT_SEPARATOR = re.compile(rf"\s*(?:\||;|,(?=[ \t]+(?:[^\W\d_]|{_DATE.pattern}\s*:)))\s*")
_SENTENCE_END = re.compile(r"[.!?](?=[ \t]|$)")
_BULLET = re.compile(r"^(?:[-*+] |\d{1,9}[.)] )")

_MONTH_INDEX = {word: index for index, words in enumerate(_MONTHS, 1) for word in words.split()}
_DAY_INDEX = {word: index for index, words in enumerate(_DAYS, 1) for word in words.split()}
_YEAR = r"(?:19|20)[0-9]{2}"
_YEAR_TAIL = rf"(?:[ \t]+(?P<year>{_YEAR}))?"
_MONTH_PATTERN = "|".join(sorted(_MONTH_INDEX, key=len, reverse=True))
_DAY_PATTERN = "|".join(sorted(_DAY_INDEX, key=len, reverse=True))
_TREND_MONTH = re.compile(rf"(?P<month>{_MONTH_PATTERN}){_YEAR_TAIL}", re.I)
_TREND_QUARTER = re.compile(rf"(?:[qt][ \t]*|(?:trimestre|quarter)[ \t]+)(?P<quarter>[1-4]){_YEAR_TAIL}", re.I)
_TREND_WEEK = re.compile(rf"(?:settimana|week)[ \t]+(?P<week>[1-9]|[1-4][0-9]|5[0-3]){_YEAR_TAIL}", re.I)
_PERIOD_PATTERN = re.sub(r"\(\?P<\w+>", "(?:", "|".join(
    (_TREND_MONTH.pattern, _DAY_PATTERN, _TREND_QUARTER.pattern, _TREND_WEEK.pattern, _DATE.pattern)
))
_INLINE_QUANTITY = _QUANTITY.pattern.replace(r"\s", "[ \t\u00a0\u202f]")
_TREND_POINT = re.compile(
    rf"(?<![\w/.-])(?P<label>{_PERIOD_PATTERN})(?![\w/-])"
    r"(?:[ \t]*:[ \t]*|[ \t]+)(?P<words>(?:[^\W\d_]+(?:[’'][^\W\d_]+)?[ \t]+){0,6}?)"
    rf"(?P<amount>{_INLINE_QUANTITY})"
    r"(?=[ \t]*(?:$|[\r\n,;|!?]|\.(?![0-9])|(?:e|ed|and|poi)\b))",
    re.I,
)
_TREND_GAP = re.compile(
    r"\s*[,;|.]?\s*(?:[-*+]\s+)?(?:(?:e|ed|and|poi)\s+)?"
    r"(?:(?:a|ad|al|alla|il|in|nel|nello|on|at)\s+)?",
    re.I,
)
_UNCERTAIN = re.compile(r"\b(?:circa|quasi|tra|fra|forse|almeno|massimo|minimo|meno|"
                        r"oltre|approssimat\w*|stim\w*|about|around|approximately|"
                        r"euro|dollar\w*|sterlin\w*|yen)\b", re.I)


def _visible_lines(text):
    """Keep offsets and paragraph boundaries while omitting literal blocks."""
    if len(text) > _LIMIT:
        return []
    fence = None
    literal_close = None
    inline_ticks = None
    lines = []
    for raw in text.splitlines():
        line = raw.lstrip()
        marker = _FENCE.fullmatch(raw)
        if fence:
            if re.fullmatch(r" {0,3}" + re.escape(fence) + re.escape(fence[0]) + r"*[ \t]*", raw):
                fence = None
        elif literal_close:
            if literal_close.search(raw):
                literal_close = None
        elif marker:
            fence = marker[1]
            inline_ticks = None
        elif line in {"$$", r"\["}:
            close = "$$" if line == "$$" else r"\]"
            literal_close = re.compile(rf"^\s*{re.escape(close)}\s*$")
        elif line.startswith("<!--") or _HTML_BLOCK.match(raw) or _HTML_CONTAINER.match(raw):
            html = _HTML_BLOCK.match(raw)
            end = rf"</{html[1]}\s*>" if html else ("-->" if line.startswith("<!--") else r"^\s*$")
            literal_close = re.compile(end, re.I)
            if literal_close.search(raw):
                literal_close = None
        elif not _INDENT.match(raw) and not line.startswith(">"):
            if not line:
                inline_ticks = None
            ticks = _TICKS.findall(raw)
            if not inline_ticks:
                lines.append(raw)
            else:
                # Keep the row boundary so a Markdown table with inline code
                # cannot be mistaken for a shorter table.
                lines.append("\x00" + raw)
            for run in ticks:
                if inline_ticks is None:
                    inline_ticks = run
                elif inline_ticks == run:
                    inline_ticks = None
            continue
        lines.append("")
    return lines


def _cells(line):
    stops = [match.start(1) for match in _PIPE.finditer(line)]
    if not stops:
        return []
    boundaries = [-1, *stops, len(line)]
    if not line[:stops[0]].strip():
        boundaries.pop(0)
    if not line[stops[-1] + 1:].strip():
        boundaries.pop()
    return [line[start + 1:end].strip() for start, end in zip(boundaries, boundaries[1:])]


def _tables(lines):
    """Yield the full extent of GFM-looking tables, including unsupported ones."""
    start = 0
    while start + 1 < len(lines):
        header = _cells(lines[start])
        delimiter = _cells(lines[start + 1]) if header and not _BLOCK.match(lines[start].lstrip()) else []
        if not delimiter or not all(_DIVIDER.fullmatch(cell) for cell in delimiter):
            start += 1
            continue
        end = start + 2
        while end < len(lines) and lines[end].strip() and not _BLOCK.match(lines[end].lstrip()):
            end += 1
        yield start, end, header, delimiter, [_cells(line) for line in lines[start + 2:end]]
        start = end


def _plain(raw, *, header=False):
    text = raw.replace(r"\|", "|")
    markup = text
    if header:
        # A recognized unit in square brackets is literal unless it is a link
        # reference. The caller excludes reference definitions separately.
        markup = re.sub(rf"\[\s*(?:{_UNIT})\s*\]$", "", text)
    if (_MARKUP.search(markup) or text.count("$") > 1 or
            any(unicodedata.category(char) in {"Cc", "Cs"} or char in
                "\u061c\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069" for char in text)):
        return None
    return text


def _length(text):
    return len(text.encode("utf-16-le")) // 2


def _cell(value, *, header=False):
    # Markdown often emphasizes row labels or headers. Accept only a whole,
    # nonnumeric label. Citations, links and marked values still stay in the text.
    match = re.fullmatch(r"(\*\*|__)([^*_]+)\1", value)
    if (match and match[2] == match[2].strip() and any(c.isalpha() for c in match[2])
            and not any(c.isdigit() for c in match[2])):
        value = match[2]
    return _plain(value, header=header)


def _safe_table(header, delimiter, rows, has_reference_links):
    if (not 2 <= len(header) <= 12 or len(header) != len(delimiter) or not 2 <= len(rows) <= 100
            or any(len(row) != len(header) for row in rows)):
        return None
    header = [_cell(cell, header=not has_reference_links) for cell in header]
    if (any(not cell or _length(cell) > 160 for cell in header)
            or len({cell.casefold() for cell in header}) != len(header)):
        return None
    rows = [[_cell(cell) for cell in row] for row in rows]
    if any(cell is None or _length(cell) > 600 for row in rows for cell in row):
        return None
    if any(not row[0] for row in rows) or not any(any(row[1:]) for row in rows):
        return None
    return header, rows


def _quantity(raw):
    if len(raw) > 100:
        return None
    match = _QUANTITY.fullmatch(raw)
    if not match or (match["sign"] and match["inner"]) or (match["prefix"] and match["suffix"]):
        return None
    sign = (match["sign"] or match["inner"] or "").replace("−", "-")
    unit = match["prefix"] or match["suffix"] or ""
    digits = match["digits"].translate(str.maketrans("\u00a0\u2009\u202f’", "   '"))
    return sign, digits, unit


def _decimal(sign, digits, point):
    integer, found, fraction = digits.partition(point)
    if found and not re.fullmatch(r"[0-9]+", fraction):
        return None
    if not integer and found:
        integer = "0"
    if not re.fullmatch(r"(?:0|[1-9][0-9]*)", integer):
        group = "," if point == "." else "."
        separators = re.escape(group + " '")
        if not re.fullmatch(rf"[1-9][0-9]{{0,2}}(?P<group>[{separators}])[0-9]{{3}}"
                            r"(?:(?P=group)[0-9]{3})*", integer):
            return None
        integer = re.sub(rf"[{separators}]", "", integer)
    return Decimal(sign + integer + ("." + fraction if found else ""))


def _chart_number(value):
    if (abs(value) > _SAFE_NUMBER or (not value and value.is_signed()) or
            (value and abs(value) < Decimal("1e-12"))):
        return None
    # Interactive Studio shows at most 15 significant digits. Preserve the value
    # through JSON and the renderer without silently rounding it.
    if len(value.normalize().as_tuple().digits) > 15:
        return None
    number = int(value) if value == value.to_integral_value() else float(value)
    return number if Decimal(str(number)) == value else None


def _header_unit(label):
    ending = _HEADER_END.search(label)
    if ending:
        unit = (ending[1] or ending[2] or "").strip()
        return unit if _UNIT_ONLY.fullmatch(unit) else ""
    match = _HEADER_TAIL.search(label)
    # A trailing letter can be a model or variant name. Parentheses, brackets
    # and per-cell units express these one-letter units explicitly.
    return match[1] if match and (len(match[1]) > 1 or not match[1].isalpha()) else ""


def _decimal_series(header, raw):
    if _ID.match(header) or _TOTAL.match(header):
        return None
    quantities = [_quantity(cell) for cell in raw]
    if any(quantity is None for quantity in quantities):
        return None
    unit = _header_unit(header)
    units = {quantity[2] for quantity in quantities}
    if unit:
        if units - {unit, ""}:
            return None
    elif len(units) == 1:
        unit = units.pop()
        if unit and _HEADER_END.search(header):
            return None
    else:
        return None
    interpretations = set()
    for point in (".", ","):
        values = tuple(_decimal(sign, digits, point) for sign, digits, _ in quantities)
        if None not in values:
            interpretations.add(values)
    if len(interpretations) != 1:
        return None
    return interpretations.pop(), unit


def _series(header, raw):
    parsed = _decimal_series(header, raw)
    if not parsed:
        return None
    values, unit = parsed
    numbers = [_chart_number(value) for value in values]
    return (numbers, unit) if None not in numbers else None


def _is_ordered(keys):
    folded = [key.casefold() for key in keys]
    for calendar in (_MONTHS, _DAYS):
        indexes = {word: index for index, words in enumerate(calendar) for word in words.split()}
        if all(key in indexes for key in folded):
            order = [indexes[key] for key in folded]
            if all(a < b for a, b in zip(order, order[1:])) or all(a > b for a, b in zip(order, order[1:])):
                return True
    if all(_DATE.fullmatch(key) for key in keys) and len({len(key) for key in keys}) == 1:
        dates = [key.replace("/", "-") for key in keys]
        return dates == sorted(dates) or dates == sorted(dates, reverse=True)
    return False


def _chart(header, rows):
    if len(rows) < 3 or len(header) > 7:
        return None
    keys = [row[0] for row in rows]
    if (len({key.casefold() for key in keys}) != len(keys) or
            any(_length(key) > 160 or _TOTAL.match(key) for key in keys)):
        return None
    series = [_series(name, raw) for name, raw in zip(header[1:], zip(*(row[1:] for row in rows)))]
    if any(item is None for item in series):
        return None
    units = {item[1] for item in series}
    if len(units) > 1 or (len(series) > 1 and units == {""}):
        return None
    y_keys = [f"c{index}" for index in range(1, len(header))]
    axis = units.pop() or (header[1] if len(series) == 1 else "")
    return {
        "type": "chart", "chartType": "line" if _is_ordered(keys) else "bar", "xKey": "c0",
        "xAxisLabel": header[0], "yAxisLabel": axis,
        "series": [{"dataKey": key, "label": name} for key, name in zip(y_keys, header[1:])],
        "data": [{"c0": label, **dict(zip(y_keys, values))}
                 for label, values in zip(keys, zip(*(item[0] for item in series)))],
    }


def _table(header, rows):
    keys = [f"c{index}" for index in range(len(header))]
    return {
        "type": "table",
        "columns": [{"key": key, "label": name} for key, name in zip(keys, header)],
        "rows": [dict(zip(keys, row)) for row in rows],
    }


def _summary(header, rows, chart, origin):
    def joined(items, limit):
        text = " · ".join(items)
        return text if len(text) <= limit else text[:limit - 1] + "…"

    fields = joined(header, 82)
    samples = joined([" / ".join(row) for row in rows[:3]], 150)
    unit = chart["yAxisLabel"] if chart else ""
    summary = f"{origin}, {len(rows)} righe. Colonne {fields}. Esempi {samples}."
    if unit and unit != header[1]:
        summary += f" Unità {unit}."
    return summary[:320]


def _pair(raw):
    match = _EXPLICIT_PAIR.fullmatch(raw) or _BARE_PAIR.fullmatch(raw)
    if not match or _ID.match(match[1]) or not _quantity(match[2]):
        return None
    return [match[1], match[2]]


def _free_series(lines):
    pending = []
    heading = ""
    broken = False
    for raw in [*lines, ""]:
        line = re.sub(r"^#{1,6}\s+", "", _BULLET.sub("", raw.strip()))
        sentence = _SENTENCE_END.split(line, maxsplit=1)[0].strip()
        parts = _POINT_SEPARATOR.split(sentence)
        if len(parts) >= 3:
            if _plain(line) and not pending and not broken:
                name = heading
                pairs = [_pair(part) for part in parts]
                if pairs[0] is None and ":" in parts[0]:
                    name, _, first = parts[0].partition(":")
                    name = name.strip()
                    pairs[0] = _pair(first.strip())
                if all(pairs):
                    yield name, pairs
            pending = []
            heading = ""
            broken = False
            continue
        if _EXPLICIT_PAIR.fullmatch(sentence):
            pair = _pair(sentence) if _plain(line) else None
            if pair:
                pending.append(pair)
            else:
                broken = True
            continue
        if len(pending) >= 3 and not broken:
            yield heading, pending
        pending = []
        broken = False
        text = _plain(line)
        heading = text[:-1].strip() if text and text.endswith(":") else ""


def candidates(question: str, answer: str, refs=()) -> list[dict]:
    """Return up to four exact, schema-compatible alternatives for the selector.

    Inline placement is offered only for plain rectangular answer tables.
    Cited content stays in Markdown because individual cells have no citation
    field in the rich schema. The reference allowlist cannot change this.
    """
    answer_lines = _visible_lines(answer)
    has_reference_links = any(re.match(r"^ {0,3}\[[^\]]+\]:", line) for line in answer_lines)
    datasets = []
    for start, end, header, divider, rows in list(_tables(answer_lines)):
        answer_lines[start:end] = [""] * (end - start)
        table = _safe_table(header, divider, rows, has_reference_links)
        if table:
            datasets.append((*table, "table", "Tabella della risposta"))
        if len(datasets) == 4:
            break
    if not datasets:
        seen = set()
        question_lines = _visible_lines(question)
        for start, end, *_ in list(_tables(question_lines)):
            question_lines[start:end] = [""] * (end - start)
        for lines, origin in ((question_lines, "Dati della richiesta"), (answer_lines, "Dati della risposta")):
            for heading, rows in _free_series(lines):
                labels = tuple(row[0].casefold() for row in rows)
                if len(rows) > 100 or labels in seen or len(set(labels)) != len(labels):
                    continue
                if (_ID.match(_ARTICLE.sub("", heading)) or _length(heading) > 160 or
                        any(_length(label) > 160 for label, _ in rows)):
                    continue
                header = ["Periodo" if _is_ordered([row[0] for row in rows]) else "Categoria", heading or "Valore"]
                if not _series(header[1], [row[1] for row in rows]):
                    continue
                seen.add(labels)
                datasets.append((header, rows, None, origin))
                if len(datasets) == 4:
                    break
            if len(datasets) == 4:
                break

    primary = []
    alternatives = []
    for index, (header, rows, inline, origin) in enumerate(datasets, 1):
        chart = _chart(header, rows)
        summary = _summary(header, rows, chart, origin)
        table = _table(header, rows)
        for block, choices in ((chart, primary), (table, alternatives if chart else primary)):
            if block is None:
                continue
            kind = block["type"]
            block["id"] = f"data-{index}-{kind}"
            if len(json.dumps(block, ensure_ascii=False).encode("utf-8")) < _LIMIT:
                choices.append({"kind": kind, "block": block, "inline": inline, "summary": summary})
    return (primary + alternatives)[:4]


def _trend_periods(labels):
    parsed = []
    for label in labels:
        if _DATE.fullmatch(label):
            parts = label.replace("/", "-").split("-")
            try:
                stamp = date(*map(int, (parts + ["1", "1"])[:3]))
            except ValueError:
                return False
            parsed.append((f"date-{len(parts)}", stamp.toordinal()))
            continue
        token = label.casefold()
        for expression, kind, calendar in (
            (_TREND_MONTH, "month", _MONTH_INDEX), (_TREND_QUARTER, "quarter", None),
            (_TREND_WEEK, "week", None),
        ):
            match = expression.fullmatch(token)
            # "mar" could also be Tuesday if the other labels are weekdays.
            if not match or (calendar and token in _DAY_INDEX and all(k.casefold() in _DAY_INDEX for k in labels)):
                continue
            year = int(match["year"] or 0)
            period = calendar[match[kind]] if calendar else int(match[kind])
            if kind == "week" and year:
                try:
                    date.fromisocalendar(year, period, 1)
                except ValueError:
                    return False
            parsed.append((f"{kind}-{bool(year)}", 100 * year + period))
            break
        else:
            if token not in _DAY_INDEX:
                return False
            parsed.append(("day", _DAY_INDEX[token]))
    return len({kind for kind, _ in parsed}) == 1 and all(
        before < after for (_, before), (_, after) in zip(parsed, parsed[1:])
    )


def _trend_input(question):
    original = question.splitlines()
    lines = _visible_lines(question)
    if not lines or lines != original:
        return None
    tables = list(_tables(lines))
    if tables:
        if len(tables) != 1:
            return None
        start, end, header, divider, rows = tables[0]
        if len(header) != 2 or any(c.isdigit() for line in lines[:start] + lines[end:] for c in line):
            return None
        return _safe_table(header, divider, rows, has_reference_links=True)

    if any(_plain(_BULLET.sub("", line.strip())) is None for line in lines):
        return None
    prose = "\n".join(lines)
    points = list(_TREND_POINT.finditer(prose))
    if len(points) < 3:
        return None
    gaps = [prose[prev.end():next_point.start()] for prev, next_point in zip(points, points[1:])]
    if any(not _TREND_GAP.fullmatch(gap) for gap in gaps):
        return None
    before = prose[:points[0].start()]
    after = prose[points[-1].end():]
    if any(char.isdigit() for char in before + after) or (
            after.strip() and not after.lstrip().startswith((".", "!", "?"))):
        return None
    verbs = {" ".join(point["words"].casefold().split()) for point in points if point["words"].strip()}
    if len(verbs) > 1 or any(_UNCERTAIN.search(verb) for verb in verbs):
        return None
    return ["Periodo", "Valore"], [[point["label"], point["amount"].strip()] for point in points]


def _italian_number(value, *, signed=False):
    integer, _, fraction = format(abs(value), "f").partition(".")
    fraction = fraction.rstrip("0")
    sign = "−" if value < 0 else "+" if signed and value > 0 else ""
    formatted = f"{int(integer):,}".replace(",", ".")
    return sign + formatted + ("," + fraction if fraction else "")


def _display_value(value, unit, *, signed=False, rounded=False):
    qualifier = ""
    if rounded:
        exponent = min(-2, value.adjusted() - 1) if value else -2
        display = value.quantize(Decimal(1).scaleb(exponent), rounding=ROUND_HALF_UP)
        if display != value:
            qualifier = "circa "
        value = display
    separator = "" if unit in {"", "%", "‰"} else " "
    return qualifier + _italian_number(value, signed=signed) + separator + unit


def _period_range(start, end):
    if _DATE.fullmatch(start) and _DATE.fullmatch(end):
        return f"dal {start} al {end}"
    to = "ad" if end.casefold().startswith("a") else "a"
    return f"da {start} {to} {end}"


def _at_period(label):
    if re.fullmatch(_YEAR, label):
        return f"nel {label}"
    if _DATE.fullmatch(label):
        return f"il {label}"
    if label.casefold().split()[0] in _MONTH_INDEX:
        return f"{'ad' if label.casefold().startswith('a') else 'a'} {label}"
    if label.casefold() in _DAY_INDEX:
        return label
    return f"nel periodo {label}"


def _trend_text(labels, values, unit):
    start, end = values[0], values[-1]
    change = end - start
    step_unit = "p.p." if unit == "%" else unit
    if change:
        direction = "è salito" if change > 0 else "è sceso"
        initial = _at_period(labels[0])
        text = (f"{initial[0].upper()}{initial[1:]} il valore era {_display_value(start, unit)} "
                f"ed {direction} a {_display_value(end, unit)} {_at_period(labels[-1])}")
        delta = _display_value(change, step_unit, signed=True)
        # A nonpositive baseline does not provide a useful percent growth rate.
        if start > 0:
            percentage = _display_value(100 * change / start, "%", signed=True, rounded=True)
            delta += f", {percentage}"
        text += f" ({delta})"
    else:
        span = _period_range(labels[0], labels[-1])
        text = f"{span[0].upper()}{span[1:]} il valore è rimasto a {_display_value(start, unit)}"
    sentences = [text + "."]
    drops = [after - before for before, after in zip(values, values[1:])]
    strongest = min(drops)
    if strongest < 0:
        at = drops.index(strongest)
        sentences.append(
            f"La flessione più marcata è {_period_range(labels[at], labels[at + 1])} "
            f"({_display_value(strongest, step_unit)})."
        )
    average = sum(values) / len(values)
    peak = max(values)
    mean_text = _display_value(average, unit, rounded=True)
    maximum = f"Il massimo è {_display_value(peak, unit)} ({labels[values.index(peak)]})"
    above = peak - average
    if above:
        maximum += f", {_display_value(above, step_unit, rounded=True)} sopra la media di {mean_text}."
    else:
        maximum += f" e coincide con la media di {mean_text}."
    sentences.append(maximum)
    low = min(values)
    below = average - low
    if below > above:
        sentences.append(
            f"Lo scarto più ampio è a {labels[values.index(low)]}, "
            f"{_display_value(below, step_unit, rounded=True)} sotto la media."
        )
    return " ".join(sentences)


def trend_summary(question: str) -> dict | None:
    """Summarize one complete, unambiguous ascending time series supplied by the user."""
    data = _trend_input(question)
    if not data:
        return None
    header, rows = data
    labels = [row[0] for row in rows]
    if not 3 <= len(rows) <= 100 or not _trend_periods(labels):
        return None
    parsed = _decimal_series(header[1], [row[1] for row in rows])
    if not parsed:
        return None
    values, unit = parsed
    numbers = [_chart_number(value) for value in values]
    if None in numbers:
        return None
    value_label = f"Valore ({unit})" if unit else "Valore"
    chart = {
        "id": "data-trend-chart", "type": "chart", "chartType": "line", "xKey": "c0",
        "xAxisLabel": "Periodo", "yAxisLabel": unit or value_label,
        "series": [{"dataKey": "c1", "label": value_label}],
        "data": [{"c0": label, "c1": number} for label, number in zip(labels, numbers)],
    }
    markdown = "\n".join([
        f"| Periodo | {value_label} |", "| --- | ---: |",
        *(f"| {label} | {format(value, 'f')} |" for label, value in zip(labels, values)),
    ])
    with localcontext() as context:
        context.prec = 64
        text = _trend_text(labels, values, unit)
    return {"block": chart, "text": text, "markdown": markdown}
