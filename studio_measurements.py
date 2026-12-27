"""Extract individually quoted measurements from technical text."""

from decimal import Decimal
import re


_MAX_QUOTE = 400
_PAGE_MARKER = re.compile(
    r"^[ \t]*(?:PDF[ \t]*·[ \t]*(?:Pagina|Page)[ \t]+(?P<pdf>\d+)[ \t]*[—–-][ \t]*"
    r"|(?:Pagina|Page)[ \t]+(?P<plain>\d+)[ \t]*(?=\r?$))|\f",
    re.IGNORECASE | re.MULTILINE,
)
_SPLIT_WORD = re.compile(r"(?<=[^\W\d_])(?:[-‐]\s+|\u00ad\s*)(?=[^\W\d_])")

_DIMENSIONS = {
    "profondità": ("depth", "Profondità"),
    "profondita": ("depth", "Profondità"),
    "depth": ("depth", "Profondità"),
    "altezza": ("height", "Altezza"),
    "height": ("height", "Altezza"),
    "larghezza": ("width", "Larghezza"),
    "width": ("width", "Larghezza"),
    "lunghezza": ("length", "Lunghezza"),
    "length": ("length", "Lunghezza"),
}
_DIMENSION = re.compile(r"\b(?:" + "|".join(_DIMENSIONS) + r")\b", re.IGNORECASE)
_DIMENSION_GROUP = re.compile(r"\b(?:dimensioni|misure|dimensions|measurements)\b", re.IGNORECASE)
_LENGTH = r"(?:mm|cm|m|millimetr[oi]|centimetr[oi]|metr[oi]|millimet(?:re|er)s?|centimet(?:re|er)s?|met(?:re|er)s?)"
_LENGTH_UNITS = {
    "mm": "mm", "mill": "mm",
    "cm": "cm", "cent": "cm",
    "m": "m", "metr": "m", "mete": "m",
}
_CM_PER_UNIT = {"mm": Decimal("0.1"), "cm": Decimal("1"), "m": Decimal("100")}

_WATER = re.compile(r"\b(?:consumo\s+(?:(?:di\s+|dell['’]\s*|d['’]\s*)?acqua|idrico)|water\s+consumption)\b", re.IGNORECASE)
_ENERGY = re.compile(r"\b(?:consumo\s+(?:(?:di\s+|dell['’]\s*|d['’]\s*)?energia|energetico)|energy\s+consumption)\b", re.IGNORECASE)
_PER_CYCLE = r"\s*(?:/\s*|per\s+)(?:ciclo|cycle)"
_RATIO_FIELDS = (
    (_WATER, r"(?:l|litr[oi]|lit(?:re|er)s?)" + _PER_CYCLE, "water_per_cycle", "Consumo d’acqua", "L/ciclo"),
    (_ENERGY, r"kwh" + _PER_CYCLE, "energy_per_cycle", "Consumo di energia", "kWh/ciclo"),
)

_VALUE = re.compile(r"\s*(?:[:=|]\s*)?(?P<number>[0-9]+(?:[.,][0-9]+)?)(?![0-9]|[.,][0-9])")
_AMBIGUOUS_TAIL = re.compile(
    r"\s*(?:[,;/−±+–—×-]\s*[0-9]|(?:to|a|o|or|and|e|x)\s+[0-9]|[0-9])",
    re.IGNORECASE,
)
_ROW_END = re.compile(r"(?:[ \t]*(?:[\r\n.,;|)]|$)|\s+(?=[A-ZÀ-ÖØ-Þ][^\W\d_]))")
_OTHER_UNIT = re.compile(
    rf"\s*(?:{_LENGTH}|l|litr[oi]|lit(?:re|er)s?|kwh|wh|kg|g|inches?|ft|feet)(?!\w)",
    re.IGNORECASE,
)
_GROUP_SEPARATOR = re.compile(r"[\s,:;|]+")
_DEFINITION_START = re.compile(
    r"\s*(?:[,(\u2013\u2014-]\s*)?(?:con|per|usando|secondo|with|for|using|based\s+on)\b",
    re.IGNORECASE,
)
_DEFINITION_END = re.compile(r"\.(?=\s+[0-9])")
_PROGRAM_REFERENCE = re.compile(
    r"\b(?:programm[ae][a-z]*|program|cycle|ciclo)\s+(?:[a-z][\w-]*\s+)?[0-9]+(?:\s*[-–]\s*[0-9]+)?\b",
    re.IGNORECASE,
)
_DEFINITION_BREAK = re.compile(r"[0-9:;!?=<>%|]")


def _unit_patterns(unit):
    return (
        re.compile(rf"\s*(?:\(\s*|\[\s*|in\s+)?({unit})(?![\w/])(?:\s*[\])])?", re.IGNORECASE),
        re.compile(rf"\s*({unit})(?!\w|\s*/)", re.IGNORECASE),
    )


_LENGTH_PATTERNS = _unit_patterns(_LENGTH)
_RATIO_PATTERNS = tuple((label, _unit_patterns(unit), key, display, canonical)
                        for label, unit, key, display, canonical in _RATIO_FIELDS)


def _sections(passage):
    """Keep contiguous fragments of a page together and track header positions."""
    start = 0
    page = None
    headers = []
    for marker in _PAGE_MARKER.finditer(passage):
        next_page = marker["pdf"] or marker["plain"]
        if next_page is not None and next_page == page:
            headers.append((marker.start() - start, marker.end() - start))
            continue
        if start < marker.start():
            yield passage[start:marker.start()], headers, page is not None
        start = marker.end()
        page = next_page
        headers = []
    if start < len(passage):
        yield passage[start:], headers, page is not None


def _reading_text(raw, headers):
    """Match on dehyphenated text and preserve source indices for quotations."""
    positions = []
    start = 0
    for head, tail in headers:
        positions.extend(range(start, head))
        start = tail
    positions.extend(range(start, len(raw)))
    visible = "".join(raw[index] for index in positions)
    cleaned = []
    source_indices = []
    start = 0
    for split in _SPLIT_WORD.finditer(visible):
        cleaned.append(visible[start:split.start()])
        source_indices.extend(positions[start:split.start()])
        start = split.end()
    cleaned.append(visible[start:])
    source_indices.extend(positions[start:])
    return "".join(cleaned), source_indices


def _length_unit(raw):
    raw = raw.lower()
    return _LENGTH_UNITS[raw[:4]]


def _value_after(body, start, unit_patterns, normalize_unit, group_unit=None):
    before_unit, after_unit = unit_patterns
    declared = before_unit.match(body, start)
    if declared:
        start = declared.end()
        declared_unit = normalize_unit(declared[1])
    else:
        declared_unit = group_unit
    number = _VALUE.match(body, start)
    if not number:
        return None
    # Prevent a malformed decimal or range from being shortened to one endpoint.
    end = number.end()
    suffix = after_unit.match(body, end)
    suffix_unit = normalize_unit(suffix[1]) if suffix else None
    if declared_unit and suffix_unit and declared_unit != suffix_unit:
        return None
    unit = suffix_unit or declared_unit
    if not unit:
        return None
    if suffix:
        end = suffix.end()
    if _AMBIGUOUS_TAIL.match(body, end):
        return None
    if not suffix:
        if _OTHER_UNIT.match(body, end):
            return None
        if not _ROW_END.match(body, end):
            next_label = _GROUP_SEPARATOR.match(body, end)
            if not (next_label and _DIMENSION.match(body, next_label.end())):
                return None
    return number["number"], unit, end


def _dimension_rows(body):
    for label in _DIMENSION.finditer(body):
        match = _value_after(body, label.end(), _LENGTH_PATTERNS, _length_unit)
        if match:
            yield label.start(), *_DIMENSIONS[label[0].lower()], *match
    for group in _DIMENSION_GROUP.finditer(body):
        declared = _LENGTH_PATTERNS[0].match(body, group.end())
        if not declared:
            continue
        unit = _length_unit(declared[1])
        end = declared.end()
        # A group unit applies only to the uninterrupted chain of dimension rows.
        while end - group.start() < _MAX_QUOTE:
            separator = _GROUP_SEPARATOR.match(body, end)
            label = _DIMENSION.match(body, separator.end()) if separator else None
            if label is None:
                break
            match = _value_after(body, label.end(), _LENGTH_PATTERNS, _length_unit, unit)
            if not match:
                break
            end = match[-1]
            yield group.start(), *_DIMENSIONS[label[0].lower()], *match


def _ratio_rows(body, pdf):
    for label_pattern, unit_patterns, key, display, unit in _RATIO_PATTERNS:
        def canonical_unit(_):
            return unit

        for label in label_pattern.finditer(body):
            match = _value_after(body, label.end(), unit_patterns, canonical_unit)
            if match:
                yield label.start(), key, display, *match
                continue
            if not pdf:
                continue
            declared = unit_patterns[0].match(body, label.end())
            introduction = _DEFINITION_START.match(body, declared.end()) if declared else None
            if not introduction:
                continue
            # A PDF value cell can follow one or two sentences defining the measure.
            # Accept a terminal cell after the definition, never a program number within it.
            end = _DEFINITION_END.search(body, introduction.end(), label.start() + _MAX_QUOTE)
            if not end:
                continue
            definition = body[introduction.start():end.start()]
            text = _PROGRAM_REFERENCE.sub("", definition)
            if (definition.count(".") > 1 or _DEFINITION_BREAK.search(text)
                    or _DIMENSION.search(text) or _WATER.search(text) or _ENERGY.search(text)):
                continue
            match = _value_after(body, end.end(), unit_patterns, canonical_unit, unit)
            if match:
                yield label.start(), key, display, *match


def extract_measurements(passage: str) -> list[dict[str, str]]:
    """Return one fact per unambiguous supported field, with a verbatim source quote."""
    facts = {}
    seen_values = {}
    for raw, headers, pdf in _sections(passage):
        body, indices = _reading_text(raw, headers)
        rows = [*_dimension_rows(body), *_ratio_rows(body, pdf)]
        for start, key, label, value, unit, end in sorted(rows):
            quote = raw[indices[start]:indices[end - 1] + 1]
            if len(quote) > _MAX_QUOTE:
                continue
            magnitude = Decimal(value.replace(",", ".")) * _CM_PER_UNIT.get(unit, 1)
            seen_values.setdefault(key, set()).add(magnitude)
            if key not in facts or len(quote) < len(facts[key]["quote"]):
                facts[key] = {"key": key, "label": label, "unit": unit, "value": value, "quote": quote}
    return [fact for key, fact in facts.items() if len(seen_values[key]) == 1]
