"""Conservative, bounded checks for a Deep Research report. No I/O or model access."""
from collections import Counter
import json
import re
import unicodedata

# These forms match the numbered references understood by the browser.
_REF = re.compile(r"(?<!\\)\[([0-9]{1,4}(?:(?:[ \t]*,[ \t]*[0-9]{1,4})+|[ \t]*[-–][ \t]*[0-9]{1,4})?)\]")
_LITERAL = re.compile(
    r"(?<![\\\x60])(?P<ticks>\x60+)(?!\x60)[^\n]{0,4096}?(?<!\x60)(?P=ticks)(?!\x60)"
    r"|!?\[(?:\\.|[^\[\]\\\n]|\[[^\[\]\n]*\]){0,512}\]\((?:\\.|[^()\\\n]|\([^()\n]*\)){0,2048}\)"
    r"|<(?P<literal_tag>a|code|kbd)\b[^<>\n]{0,512}>[^\n]{0,2048}?</(?P=literal_tag)[ \t]*>"
    r"|https?://[^\s|<>]+",
    re.I,
)
_FENCE = re.compile(r"^ {0,3}(\x60{3,}|~{3,})")
_INDENTED_CODE = re.compile(r"^(?: {4}| {0,3}\t)")
_ONLY_REF = re.compile(r"^[\s.,*;:–—-]*$")
_NUM = re.compile(r"(?<!\w)\d+(?:[.,]\d+)?")
_TABLE_NUM = re.compile(r"(?<!\w)[+−-]?(?:[1-9]\d{0,2}(?:[ \u00a0\u2009\u202f]\d{3}(?!\d))+|\d+|[.,]\d+)"
                        r"(?:[.,]\d+)*")
_TABLE_GROUPS = (
    (re.compile(r"-?[1-9]\d{0,2}(?:\.\d{3})+(?:,\d+)?"), "."),
    (re.compile(r"-?[1-9]\d{0,2}(?:,\d{3})+(?:\.\d+|,\d{3})"), ","),
    (re.compile(r"-?[1-9]\d{0,2}(?: \d{3})+(?:[.,]\d+)?"), " "),
)
_TABLE_DECIMAL = re.compile(r"-?(?:\d+(?:[.,]\d+)?|[.,]\d+)")
_TABLE_PIPE = re.compile(r"(?<!\\)(?:\\\\)*(\|)")
_TABLE_SEPARATOR = re.compile(r":?-{1,}:?")
_TABLE_FOOTERS = {"fonte", "fonti", "riferimento", "riferimenti", "source", "sources", "reference", "references"}
_TABLE_EMPTY = {
    "n/d", "n/a", "nd", "na", "n.d", "n.a", "non disponibile", "non dichiarato", "non specificato",
    "dato non disponibile", "dato non verificato", "not available", "not reported", "not specified",
}
_TABLE_OMITTED = "*Ho omesso la tabella perché le fonti non confermano dati sufficienti.*"
_REFERENCE_LINK = re.compile(r"!?(\[[^\[\]\\\n]{1,512}\])(\[[^\[\]\\\n]{0,512}\])")
_UNSAFE_EDIT = re.compile(r"(?i)(?:[\x00-\x1f\x7f-\x9f\ud800-\udfff\u202a-\u202e\u2066-\u2069<>\\\x60]|"
                          r"https?:|www\.|\]\(|!\[|[a-z][\w+.-]*://|(?:^|\s)#{1,6}\s)")
_REVIEW_LIMIT = 14000


def web_sources(parts, events):
    """Only take numbered rows created by this turn's reader, never a user or file part."""
    emitted = {(ev.get("n"), ev.get("url")) for ev in events if ev.get("kind") == "result" and ev.get("url")}
    found = {}
    for part in parts[1:]:
        text = part.get("text", "")
        if not text.startswith(("\n\nRicerca approfondita.", "\n\nFonti del turno corrente.")):
            continue
        try:
            rows = json.loads(text.rsplit("\n", 1)[-1])["fonti"]
            for row in rows:
                n = row["numero"]
                if type(n) is int and (n, row["url"]) in emitted:
                    found[n] = row
        except (ValueError, KeyError, TypeError, RecursionError):
            continue
    prompt_values = _quantities(parts[0].get("text", "")) if parts else set()
    for ev in events:
        if ev.get("kind") != "tool" or ev.get("action") != "calculate":
            continue
        expression, result = ev.get("expression"), ev.get("value")
        if not isinstance(expression,str) or not isinstance(result,str):
            continue
        for row in found.values():
            if _quantities(expression) & _quantities(_source_text(row)):
                row.setdefault("calcoli", []).append(expression + " = " + result)
                # Retain only operands explicitly supplied for this turn. These
                # may explain a local total, never a fact attributed to the site.
                inputs = prompt_values & _quantities(expression)
                if inputs:
                    row["input_calcolo"] = sorted(set(row.get("input_calcolo", ())) | inputs)
    return [found[n] for n in sorted(found)]


# Only explicit per-report ceilings. Quoted examples, approximate targets and
# conflicting limits are deliberately left to the normal instructions.
_WORD_LIMIT = re.compile(
    r"(?i)(?<![\w-])(?:al\s+massimo|massimo|max\.?|non\s+(?:più|piu)\s+di|non\s+superare(?:\s+le)?"
    r"|entro(?:\s+le)?|at\s+most|no\s+more\s+than|maximum(?:\s+of)?)"
    r"\s*:?\s*([1-9][0-9]{0,3})\s+(?:parole|words)\b"
    r"(?!\s+(?:(?:a|al|alla|per)\s+(?:minuto|secondo|frase|sezione|paragrafo|punto|pagina|riga"
    r"|ogni|ciascun[oa]?|section|item|minute|page|paragraph|sentence)|ciascun[oa]?|ognun[oa]|each|every|in\s+ogni)\b)")
_QUOTED = re.compile(r'«[^»]*»|“[^”]*”|"[^"\n]*"')


def word_limit(question):
    if not isinstance(question,str) or len(question)>500 or "\x60\x60\x60" in question or "~~~" in question:
        return None
    plain = _QUOTED.sub(" ",_LITERAL.sub(" ",question))
    matches = {int(m[1]) for m in _WORD_LIMIT.finditer(plain)}
    return next(iter(matches)) if len(matches)==1 else None


def word_count(report):
    """Count readable words in prose, headings and cells, excluding citation chips."""
    clean = re.sub(r"!?\[([^\]\n]{0,512})\]\([^)\n]{0,2048}\)",r"\1",report)
    clean = _REF.sub(" ",clean)
    return sum(bool(re.search(r"[^\W_]", item)) for item in clean.split())


def _source_text(row):
    return "\n".join(row.get(k, "") or "" for k in ("titolo", "passaggi", "estratto"))


def _quantities(text, *, table=False):
    # Treat equivalent decimal punctuation, Unicode fractions and trailing zeros alike.
    text = re.sub(r"(\d)\s*([½¼¾])", lambda m: m[1] + {"½":".5", "¼":".25", "¾":".75"}[m[2]], text)
    out = set()
    for match in (_TABLE_NUM if table else _NUM).finditer(text):
        value = match[0]
        if table:
            value = re.sub(r"[\u00a0\u2009\u202f]", " ", value).replace("−", "-").lstrip("+")
            for pattern, separator in _TABLE_GROUPS:
                if pattern.fullmatch(value):
                    value = value.replace(separator, "")
                    break
            if not _TABLE_DECIMAL.fullmatch(value):
                # Preserve version numbers, dotted dates and malformed groupings
                # as complete tokens. Individual components cannot prove a figure.
                out.add(value)
                continue
            if value.lstrip("-").startswith((".", ",")):
                value = ("-0" + value[1:]) if value.startswith("-") else "0" + value
        v = value.replace(",", ".")
        if "." in v:
            v = v.rstrip("0").rstrip(".")
        out.add(v)
    return out


def _ids(match):
    group = match[1]
    if re.search(r"\b0", group):
        return {0}
    if "-" in group or "–" in group:
        left, right = map(int, re.split("[-–]", group))
        return set(range(left, right + 1)) if left < right < left + 8 else {0}
    return set(map(int, group.split(",")))


def _records(draft, *, keep_terms=False):
    fence = None
    for i, raw in enumerate(draft.splitlines(), 1):
        marker = _FENCE.match(raw)
        if marker:
            if not fence:
                fence = marker[1]
            elif marker[1].startswith(fence) and not raw[marker.end():].strip():
                fence = None
            continue
        if not fence and not _INDENTED_CODE.match(raw) and raw.strip():
            # Keep short inline names as subjects in the semantic review.
            # Quantitative checks still ignore all code, links and URLs.
            def retain(match):
                text = match[0]
                return text if keep_terms and text.startswith("\x60") and len(text)<=180 else ""
            line = re.sub(r"^\s*(?:\d+[.)]\s+|[-*+]\s+)", "", _LITERAL.sub(retain, raw))
            if line.strip():
                yield i, line


def _distinct_refs(line):
    """Collapse identical neighboring citations without rewriting code or links."""
    if line.count("[") < 2:
        return line
    masked = _mask_literals(line)
    prior = None
    spans = []
    for current in _REF.finditer(masked):
        if prior and current[0]==prior[0] and not line[prior.end():current.start()].strip():
            spans.append((prior.end(),current.end()))
        prior = current
    if not spans:
        return line
    parts, start = [], 0
    for a,b in spans:
        parts.append(line[start:a])
        start = b
    return "".join(parts)+line[start:]


def _mask_literals(text):
    def reference_link(match):
        # Two adjacent numbered citations are legitimate. A Markdown reference
        # link with a descriptive label cannot prove a quantity.
        return match[0] if _REF.fullmatch(match[1]) and _REF.fullmatch(match[2]) else " " * len(match[0])

    plain = _LITERAL.sub(lambda match: " " * len(match[0]), text)
    return _REFERENCE_LINK.sub(reference_link, plain)


def _table_parts(line):
    """Find cell boundaries while preserving whitespace and escaped pipes."""
    stops = [m.start(1) for m in _TABLE_PIPE.finditer(line)]
    if not stops:
        return []
    plain = _mask_literals(line)
    if any(plain[i] != "|" for i in stops):
        return []
    bounds = [-1, *stops, len(line)]
    if not line[:stops[0]].strip():
        bounds.pop(0)
    if not line[stops[-1] + 1:].strip():
        bounds.pop()
    return [(a + 1, b) for a, b in zip(bounds, bounds[1:])]


def _table_candidates(lines, eligible):
    """Yield complete top-level Markdown table blocks with their original offsets."""
    def candidate(index):
        line = lines[index].lstrip()
        return index + 1 in eligible and "|" in line and not re.match(r"(?:[#><]|[-*+]\s|\d+[.)]\s)", line)

    index = 0
    while index + 1 < len(lines):
        first = index
        index += 1
        if not (candidate(first) and candidate(index)):
            continue
        separator = _table_parts(lines[index])
        if len(separator) < 2 or not all(_TABLE_SEPARATOR.fullmatch(lines[index][a:b].strip()) for a, b in separator):
            continue
        index += 1
        while index < len(lines) and candidate(index):
            index += 1
        spans = [_table_parts(line) for line in lines[first:index]]
        # A non-rectangular table may be rendered with cells discarded or added.
        # Do not expand citations or guess which value belongs to which header.
        regular = all(len(row) == len(separator) for row in spans)
        yield first, index, spans, regular


def _citation_ids(matches):
    return set().union(*(_ids(match) for match in matches))


def _header_cites(cell):
    # One explicit citation group identifies a column. Distinct groups separated
    # by text could refer to different parts of a compound label.
    plain = _mask_literals(cell)
    matches = list(_REF.finditer(plain))
    if any(cell[left.end():right.start()].strip(" ,;\t") for left, right in zip(matches, matches[1:])):
        return ()
    return matches


def _is_table_footer(line, parts):
    a, b = parts[0]
    return line[a:b].strip("*_ \t").casefold() in _TABLE_FOOTERS


def _table_columns(lines, first, end, spans, known):
    """Find explicit header/footer citations, rejecting conflicts in the same column."""
    header = [_header_cites(lines[first][a:b]) for a, b in spans[0]]
    footer = end > first + 2 and _is_table_footer(lines[end - 1], spans[-1])
    entries = [lines[end - 1][a:b] for a, b in spans[-1][1:]] if footer else []
    usable_footer = footer and all(not _REF.sub("", entry).strip(" ,;\t") for entry in entries)
    foot = [(), *(list(_REF.finditer(entry)) for entry in entries)] if usable_footer else [()] * len(header)
    inherited = []
    for head, tail in zip(header, foot):
        head_ids, tail_ids = _citation_ids(head), _citation_ids(tail)
        if head_ids and tail_ids and head_ids != tail_ids:
            usable_footer = False
            inherited.append(())
        elif not (head_ids | tail_ids) <= known:
            usable_footer = False
            inherited.append(())
        else:
            inherited.append(head or tail)
    return inherited, footer, usable_footer


def _table_data(cell, *, plain_only=False):
    masked = _mask_literals(cell)
    clean = _REF.sub("", masked).strip(" \t*_~.,;:")
    return (clean.casefold() not in _TABLE_EMPTY and bool(re.search(r"[^\W_]", clean))
            or not plain_only and masked != cell)


def _edit_cells(line, changes):
    for a, b, text in reversed(changes):
        cell = line[a:b]
        left, right = len(cell) - len(cell.lstrip()), len(cell.rstrip())
        line = line[:a + left] + text + line[a + right:]
    return line


def column_sources(draft, sources):
    """Make column references available to the same checks as inline citations."""
    if "|" not in draft or len(draft)>_REVIEW_LIMIT:
        return draft
    known = {row["numero"] for row in sources}
    eligible = {i for i,_ in _records(draft,keep_terms=True)}
    lines = draft.splitlines()
    changed = False
    for first, end, spans, regular in _table_candidates(lines, eligible):
        if not regular:
            continue
        inherited, footer, drop_footer = _table_columns(lines, first, end, spans, known)
        expanded = False
        needs_footer = False
        body_end = end - 1 if footer else end
        for i in range(first + 2, body_end):
            changes = []
            for (a, b), cites in zip(spans[i - first], inherited):
                cell = lines[i][a:b]
                if not cites or _REF.search(_mask_literals(cell)):
                    continue
                if r"\|" not in cell and _table_data(cell, plain_only=True):
                    changes.append((a, b, cell.strip() + " " + " ".join(match[0] for match in cites)))
                elif _table_data(cell):
                    needs_footer = True
            if changes:
                lines[i] = _edit_cells(lines[i], changes)
                expanded = True
        if expanded and drop_footer and not needs_footer:
            lines[end - 1] = None
        changed |= expanded
    return "\n".join(line for line in lines if line is not None) if changed else draft


def _trim_blank_lines(text):
    lines = text.split("\n")
    first = next((i for i, line in enumerate(lines) if line.strip()), len(lines))
    last = len(lines)
    while last > first and not lines[last - 1].strip():
        last -= 1
    return "\n".join(lines[first:last])


def clean_report(draft):
    # A bibliography pasted by the model is not a citation for a preceding claim.
    prose = dict(_records(draft))
    detached = {i for i,line in prose.items()
                if _REF.search(line) and _ONLY_REF.fullmatch(_REF.sub("", line))}
    return _trim_blank_lines("\n".join(_distinct_refs(line) if i in prose else line
                                      for i,line in enumerate(draft.splitlines(), 1) if i not in detached))


def _results(row, *, table=False):
    """Only the value after '=' is a new quantity proved by a calculation."""
    return _quantities(" ".join(c.rsplit("=", 1)[1] for c in row.get("calcoli", ()) if "=" in c), table=table)


def _formula(text):
    # A displayed equation may repeat an input which is absent from the source.
    # Require the entire arithmetic token sequence in order, including its result.
    if "=" not in text or len(text) > 720:
        return None
    plain = text.strip().rstrip(".").replace("×", "*").replace("÷", "/").replace("−", "-")
    plain = re.sub(r"(?<=\d)\s*[^\W\d_]{1,5}(?=\s*(?:[*/+=()-]|$))", "", plain)
    plain = re.sub(r"[\s€$£%]", "", plain.replace(",", "."))
    if not re.fullmatch(r"[0-9.()+*/-]+=-?[0-9.]+", plain):
        return None
    return plain


def _claims(line, matches, *, original=None):
    """Group adjacent citations within the current prose line or cell."""
    original = line if original is None else original
    start = 0
    ids = set()
    for pos, match in enumerate(matches):
        ids.update(_ids(match))
        if pos + 1 < len(matches) and not original[match.end():matches[pos + 1].start()].strip(" ,;\t"):
            continue
        yield _REF.sub("", line[start:match.start()]), ids
        start = match.end()
        ids = set()


def _table_cell_issue(cell, text, matches, inherited, numbers, formulas):
    def supported(claim, ids):
        return (_quantities(claim, table=True) <= set().union(*(numbers[n] for n in ids))
                or _formula(claim) in set().union(*(formulas[n] for n in ids)))

    if matches:
        claims = list(_claims(text, matches, original=cell))
        for claim, ids in claims:
            if not ids <= numbers.keys():
                return "riferimento inesistente o intervallo non valido"
            if not supported(claim, ids):
                return "quantità non riscontrata nelle fonti citate"
        tail = text[matches[-1].end():]
        if _quantities(tail, table=True):
            prefix = _REF.sub("", text[:matches[-1].end()])
            if not (len(claims) == 1 and _ONLY_REF.fullmatch(prefix) and supported(tail, claims[0][1])):
                return "dato numerico dopo l'ultimo riferimento"
    elif not supported(text, inherited):
        return ("quantità non riscontrata nelle fonti citate" if inherited else "dato numerico senza fonte")
    return ""


def _table_review(lines, first, end, spans, regular, numbers, formulas):
    """Check cells independently, with no inheritance for unrecognized layouts."""
    problems, edits = [], {}
    cited = has_data = False
    if regular:
        inheritance, footer, _ = _table_columns(lines, first, end, spans, numbers.keys())
    else:
        inheritance, footer = (), False
    for index in range(first, end):
        if index == first + 1 and end > first + 1:
            continue  # Separator line of a recognized block.
        line = lines[index]
        row = spans[index - first]
        if not row:
            # Do not interpret pipes inside code or link destinations as columns.
            # We can still check visible cells of an opaque row without editing it.
            row = _table_parts(_mask_literals(line))
        changes = []
        for col, (a, b) in enumerate(row):
            cell = line[a:b]
            text = _mask_literals(cell)
            matches = list(_REF.finditer(text))
            inherited = _citation_ids(inheritance[col]) if regular else set()
            label = regular and (index == first or footer and index == end - 1
                                 or col == 0 and not inherited and not matches)
            if label:
                if any(not _ids(match) <= numbers.keys() for match in matches):
                    problems.append((index + 1, "riferimento inesistente o intervallo non valido"))
                    cleaned = cell
                    for match in reversed(matches):
                        cleaned = cleaned[:match.start()] + cleaned[match.end():]
                    changes.append((a, b, cleaned.strip() or "—"))
                continue
            problem = _table_cell_issue(cell, text, matches, inherited, numbers, formulas)
            if problem:
                problems.append((index + 1, problem))
                changes.append((a, b, "—"))
            elif _table_data(cell):
                if not regular or col != 0 or inheritance[0]:
                    has_data = True
                    cited |= bool(matches or inherited)
        if regular and changes:
            edits[index] = _edit_cells(line, changes)

    if (regular and not has_data) or (not regular and problems):
        problems.append((first + 1, "dati insufficienti nella tabella"))
        edits = dict.fromkeys(range(first, end))
        edits[first] = _TABLE_OMITTED
        cited = False
    return problems, edits, cited


def _issues(draft, sources, *, table_edits=None):
    numbers = {row["numero"]: _quantities(_source_text(row)) | _results(row) for row in sources}
    formulas = {row["numero"]: {_formula(c) for c in row.get("calcoli", ())} - {None} for row in sources}
    derived = set().union(*(_results(row) for row in sources))
    computed = set().union(*formulas.values())

    def unsupported_local(text):
        values = _quantities(text)
        if not values or _formula(text) in computed:
            return False
        inputs = set().union(*(set(row.get("input_calcolo", ())) for row in sources if values & _results(row)))
        return bool(values - derived - inputs)

    cited = False
    records = dict(_records(draft))
    lines = draft.splitlines()
    tables = {}
    table_lines = set()
    if "|" in draft:
        table_numbers = {row["numero"]: _quantities(_source_text(row), table=True) | _results(row, table=True)
                         for row in sources}
        for first, end, spans, regular in _table_candidates(lines, records):
            tables[first + 1] = _table_review(lines, first, end, spans, regular, table_numbers, formulas)
            table_lines.update(range(first + 1, end + 1))
        # Malformed standalone pipe rows also must not lend a citation to an
        # adjacent cell. They have no reliable column attribution or edit span.
        for i in records.keys() - table_lines:
            raw = lines[i - 1]
            if raw.lstrip().startswith("|") and raw.rstrip().endswith("|"):
                tables[i] = _table_review(lines, i - 1, i, [_table_parts(raw)], False, table_numbers, formulas)
                table_lines.add(i)
    for i, line in records.items():
        if i in tables:
            problems, edits, table_cited = tables[i]
            cited |= table_cited
            if table_edits is not None:
                table_edits.update(edits)
            yield from problems
        if i in table_lines:
            continue
        if line.lstrip().startswith("#"):
            continue
        matches = list(_REF.finditer(line))
        if _ONLY_REF.fullmatch(_REF.sub("", line)):
            continue
        if not matches:
            if unsupported_local(line) and not re.fullmatch(r"[ |:_-]+", line):
                yield i, "dato numerico senza fonte"
            continue
        cited = True
        for claim, ids in _claims(line, matches):
            if not ids.issubset(numbers):
                yield i, "riferimento inesistente o intervallo non valido"
            else:
                values = _quantities(claim)
                if (values and not values.issubset(set().union(*(numbers[n] for n in ids)))
                        and _formula(claim) not in set().union(*(formulas[n] for n in ids))):
                    yield i, "quantità non riscontrata nelle fonti citate"
        if unsupported_local(line[matches[-1].end():]):
            yield i, "dato numerico dopo l'ultimo riferimento"
    if not cited:
        yield 0, "nessuna fonte collegata al testo"


def report_checks(draft, sources):
    """These are signals for review, not proof of factual truth or falsehood."""
    return list(dict.fromkeys(f"Riga {i}: {issue}" for i, issue in _issues(draft, sources)))[:16]


def _statements(draft):
    statements = []
    for i, line in _records(draft,keep_terms=True):
        if line.lstrip().startswith("#") or re.fullmatch(r"[ |:_-]+", line):
            continue
        for sentence in re.split(r"(?<=[.!?])\s+(?=[A-ZÀ-Ü*])",line.strip()):
            if sentence and not _ONLY_REF.fullmatch(_REF.sub("",sentence)):
                statements.append({"riga":i,"testo":sentence})
    return statements


def review_input(draft, sources):
    """No full chat, files, prompt, credentials, previous reasoning or retrieval controls."""
    if len(draft) > _REVIEW_LIMIT:
        return None
    lines = _statements(draft)
    if not lines or len(lines) > 85:
        return None
    # Match the order of the review instructions. Source material comes first,
    # then the statements to compare with that evidence.
    return {"fonti": [{"n": r["numero"], "titolo": r["titolo"], "passaggio": r.get("passaggi") or r["estratto"]}
                      for r in sources],
            "frasi": lines, "controlli": report_checks(draft, sources),
            "calcoli_locali": list(dict.fromkeys(c for row in sources for c in row.get("calcoli", ())))}


def _norm(s):
    text = " ".join(unicodedata.normalize("NFKC", s).casefold().replace("’","'").split())
    # HTML text nodes around a link can leave a space before a comma or
    # a full stop. Never join digits, erase punctuation or change word boundaries.
    return re.sub(r"(?<=[^\W\d_]) ([,.;:!?])(?= |$)", r"\1", text)


def _quote_supported(quote, passage):
    """Check verbatim evidence. Two excerpts require a literal omission and the same order."""
    excerpt, text = _norm(quote), _norm(passage)
    if len(excerpt) < 15:
        return False
    if excerpt in text:
        return True
    parts = re.split(r"\s*(?:\[\.\.\.\]|\.{3,4})\s*",excerpt)
    if len(parts) != 2 or any(len(p)<15 or sum(ch.isalpha() for ch in p)<6 for p in parts):
        return False
    first=text.find(parts[0])
    return first >= 0 and text.find(parts[1],first+len(parts[0])) >= 0


def _grounded_extension(before, after, quote):
    """A fact check cannot silently append an unsupported qualifier to intact text.

    Replacements still go through the two semantic checks. If the editor merely
    extends the existing phrase, require a content word or value from its quote.
    Citations and Markdown punctuation do not count as added facts.
    """
    def words(value):
        return re.findall(r"\w+", _norm(_REF.sub("", value)))

    original, proposed = words(before), words(after)
    if not original or proposed[:len(original)] != original:
        return True
    extra = proposed[len(original):]
    if not extra:
        return True
    anchors = {w for w in extra if len(w) >= 3 or w.isdecimal()} or set(extra)
    return bool(anchors.intersection(words(quote)))


def apply_review(draft, sources, raw):
    """Return only the admissible changes for callers evaluating candidate edits."""
    return checked_revision(draft, sources, raw)[:3]


def checked_revision(draft, sources, raw, *, anchors=None):
    """Edit only uniquely located fragments with a quotation traceable to a cited source."""
    try:
        data = json.loads(raw.strip().removeprefix("\x60\x60\x60json").removesuffix("\x60\x60\x60").strip())
        edits = data["correzioni"]
        if not isinstance(edits, list) or len(edits) > 5:
            raise ValueError
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
        return draft, 0, False, ()
    lines = draft.splitlines()
    known = {r["numero"]: r for r in sources}
    statements = _statements(draft)
    verdicts = data.get("esiti")
    if (not statements or not isinstance(verdicts, list) or len(verdicts) != len(statements)
            or not all(value in ("ok","errore","incerto") for value in verdicts)):
        return draft, 0, False, ()
    complete = "incerto" not in verdicts
    flagged = {i for i,v in enumerate(verdicts) if v=="errore"}
    permitted = {item["riga"] for item in statements}
    count = 0
    for edit in edits:
        if not isinstance(edit, dict):
            continue
        i, n, before, after, quote = (edit.get(k) for k in ("riga","fonte","prima","dopo","prova"))
        if (type(i) is not int or i not in permitted or type(n) is not int or n not in known
                or not all(isinstance(s, str) for s in (before,after,quote))
                or not 4 <= len(before.strip()) <= 750 or not 4 <= len(after.strip()) <= 800
                or before == after or not 15 <= len(quote.strip()) <= 300
                or _UNSAFE_EDIT.search(after) or "\n" in before or "|" in before + after
                or lines[i-1].count(before) != 1):
            continue
        raw_line = lines[i-1]
        at = raw_line.index(before)
        if any(m.start()<at+len(before) and m.end()>at for m in _LITERAL.finditer(raw_line)):
            continue
        row = known[n]
        if (not _quote_supported(quote, row.get("passaggi") or row["estratto"])
                or not _grounded_extension(before, after, quote)):
            continue
        index = next((idx for idx,item in enumerate(statements) if item["riga"] == i and before in item["testo"]), None)
        if index not in flagged:
            continue
        sentence = _distinct_refs(statements[index]["testo"].replace(before,after,1))
        line = _distinct_refs(lines[i-1].replace(before, after, 1))
        if line == lines[i-1] or len(line) > len(lines[i-1]) + 320 or report_checks(sentence, sources):
            continue
        refs = set().union(*(_ids(m) for m in _REF.finditer(_LITERAL.sub("", sentence))))
        earlier = _LITERAL.sub("",statements[index]["testo"])
        old_refs = set().union(*(_ids(m) for m in _REF.finditer(earlier))) & known.keys()
        if len(old_refs)>1 and not old_refs.issubset(refs):
            # One quoted source cannot justify dropping the other side of a comparison.
            continue
        if n not in refs or _quantities(_REF.sub("", after)) - _quantities(_REF.sub("", before)) - _quantities(quote):
            continue
        if anchors is not None:
            anchors.setdefault(n, []).append(quote)
        lines[i-1] = line
        statements[index]["testo"] = sentence
        flagged.discard(index)
        count += 1
    # Rejected proposed replacements must not turn a positive error verdict into
    # a confirmed sentence. Only aligned, explicit verdicts can enter this list.
    unresolved = tuple((statements[j]["riga"], statements[j]["testo"]) for j in sorted(flagged))
    return "\n".join(lines), count, complete and not flagged and count == len(edits), unresolved


def _variants(draft, revised):
    previous, proposal = draft.splitlines(), revised.splitlines()
    if len(previous) != len(proposal):
        return []
    table_rows = set()
    if "|" in draft:
        eligible = {i for i, _ in _records(draft)}
        for first, end, parts, regular in _table_candidates(previous, eligible):
            if regular and end > first + 2:
                body_end = end - 1 if _is_table_footer(previous[end - 1], parts[-1]) else end
                table_rows.update(range(first + 3, body_end + 1))
    changes = []
    for n,(a,b) in enumerate(zip(previous,proposal),1):
        if a == b:
            continue
        def spans(line):
            starts = [0]+[m.end() for m in re.finditer(r"(?<=[.!?])\s+(?=[A-ZÀ-Ü*])",line)]
            return [(i,line[i:j].rstrip()) for i,j in zip(starts,starts[1:]+[len(line)])]
        left, right = spans(a), spans(b)
        if n in table_rows or len(left)!=len(right) or a.lstrip().startswith("|"):
            changes.append((n, 0, a, b, n in table_rows))
        else:
            changes.extend((n, i, old, new, False) for (i,old),(_,new) in zip(left,right) if old!=new)
    return changes


def confirmation_input(draft, revised, sources, *, anchors=None):
    """Offer closed choices only. Never identify the author's or reviewer's version."""
    changes = _variants(draft,revised)
    if not 1 <= len(changes) <= 5:
        return None
    details = review_input(draft,sources)
    if not details:
        return None
    changed = {n for n, _, _, _, _ in changes}
    context = "\n".join(line for i,line in _records(draft,keep_terms=True) if i not in changed)
    refs = set()
    for _, _, a, b, _ in changes:
        for m in _REF.finditer(_LITERAL.sub("",a+" "+b)):
            refs.update(_ids(m))
    pairs = [{"A":min(a,b), "B":max(a,b)} for _, _, a, b, _ in changes]
    rows = [r for r in details["fonti"] if r["n"] in refs]
    if not anchors:
        return {"confronti":pairs, "contesto":context[:4200], "fonti":rows,
                "calcoli_locali":details["calcoli_locali"]}
    # Let the second pass see the entire paragraph containing each accepted
    # quotation, not a model's summary of it or the previous verdict. When
    # a proof straddles paragraphs, keep the full excerpt and its conditions.
    for row in rows:
        quotes = anchors.get(row["n"], ())
        if not quotes:
            continue
        passages = row["passaggio"].splitlines()
        selected = [s for s in passages if any(_quote_supported(q, s) for q in quotes)]
        if all(any(_quote_supported(q, s) for s in selected) for q in quotes):
            row["passaggio"] = "\n".join(selected)
    return {"fonti":rows, "confronti":pairs, "calcoli_locali":details["calcoli_locali"]}


def _omit_disputed(previous, proposal, *, table=False):
    if table:
        before, after = _table_parts(previous), _table_parts(proposal)
        if before and len(before) == len(after):
            edits = [(a, b, "—") for (a, b), (c, d) in zip(before, after)
                     if previous[a:b].strip() != proposal[c:d].strip()]
            return _edit_cells(previous, edits)
    if previous.lstrip().startswith("|"):
        return "| Dati non verificati " + "|" * max(1,previous.count("|")-1)
    # Retain complete statements shared by the two versions.
    splitter = r"(?<=[.!?])\s+(?=[A-ZÀ-Ü*])"
    shared = set(re.split(splitter,proposal))
    kept = [v for v in re.split(splitter,previous) if v in shared and _REF.search(_LITERAL.sub("",v))]
    return " ".join(kept) or "*Ho omesso un passaggio che non ho potuto confermare.*"


_NEGATION = re.compile(r"\b(?:non|mai|nessun[ao]?|nessuno|senza|né|not|never|no|none|without|neither|nor)\b|n['’]t\b", re.I)


def _negations(text):
    return len(_NEGATION.findall(_LITERAL.sub("", text)))


def _confirmed_variant(item, a, b, known):
    if not isinstance(item,dict):
        return None
    n, proof = item.get("fonte"),item.get("prova")
    if type(n) is not int or n not in known or not isinstance(proof,str) or not 15<=len(proof.strip())<=300:
        return None
    row=known[n]
    if not _quote_supported(proof,row.get("passaggi") or row["estratto"]):
        return None
    versions = {"A":min(a,b),"B":max(a,b)}
    labels = [str(item.get(key,"")).casefold().replace("ì","i") for key in versions]
    if labels == ["si","si"] and item.get("equivalenti") is True:
        # Keep the draft only on an explicit finding of factual equivalence.
        # Changes to polarity, figures, references and code are substantive.
        if (_negations(a) != _negations(b)
                or _quantities(_REF.sub("", a)) != _quantities(_REF.sub("", b))
                or _REF.findall(a) != _REF.findall(b)
                or [m[0] for m in _LITERAL.finditer(a)] != [m[0] for m in _LITERAL.finditer(b)]):
            return None
        winner = a
    elif labels.count("si")==1 and all(v in ("si","no","?") for v in labels):
        winner = versions["A" if labels[0]=="si" else "B"]
    else:
        return None
    if "coerenti" in item:
        readable = item["coerenti"]
        if (not isinstance(readable,list) or any(v not in ("A","B") for v in readable)
                or ("A" if winner==versions["A"] else "B") not in readable):
            return None
    refs = set().union(*(_ids(m) for m in _REF.finditer(_LITERAL.sub("",winner))))
    if n not in refs or report_checks(winner,list(known.values())):
        return None
    return winner


def confirm_revision(draft, revised, sources, raw):
    """Select existing, proof-checked text. Unresolved differences do not become facts."""
    changes = _variants(draft,revised)
    if not 1 <= len(changes) <= 5:
        return draft, 0, 0, False
    try:
        data=json.loads(raw.strip().removeprefix("\x60\x60\x60json").removesuffix("\x60\x60\x60").strip())
        choices=data["verifiche"]
        if not isinstance(choices,list) or len(choices)!=len(changes):
            raise ValueError
    except (AttributeError, TypeError, RecursionError, ValueError, KeyError):
        choices=[None]*len(changes)
    lines = draft.splitlines()
    known = {row["numero"]:row for row in sources}
    changed = retained = 0
    # Apply right-to-left so the source offsets stay valid when multiple
    # disputed statements share one Markdown paragraph.
    for (n, start, a, b, table), choice in reversed(list(zip(changes, choices))):
        winner = _confirmed_variant(choice,a,b,known)
        if winner == b:
            changed += 1
        elif winner == a:
            retained += 1
        else:
            winner = _omit_disputed(a, b, table=table) if a == lines[n-1] else ""
        line = lines[n-1]
        suffix = line[start+len(a):]
        if not winner:
            suffix = suffix.lstrip()
        lines[n-1] = (line[:start]+winner+suffix).rstrip()
    for n, _, _, _, _ in changes:
        if not lines[n-1].strip():
            lines[n-1] = "*Ho omesso un passaggio che non ho potuto confermare.*"
    return "\n".join(lines),changed,retained,changed+retained==len(changes)


# Closed checks on the finished prose. The model may flag a supplied sentence
# by ID. None of its free text can be inserted into the published report.
_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-ZÀ-Ü*])")


def _prose(draft, *, inline=False):
    if len(draft) > _REVIEW_LIMIT:
        return

    def masked(segment):
        if inline:
            return re.sub(r"\x60[^\x60\n]{1,180}\x60", "term", segment)
        return segment

    eligible = {i for i, _ in _records(draft)}
    for i, line in enumerate(draft.splitlines(), 1):
        # Exclude Markdown structures whose meaning or syntax may span sentences.
        plain = masked(line)
        if (
            i not in eligible
            or len(line) > 3600
            or line.lstrip().startswith(("#", "|", ">", "- ", "* ", "+ "))
            or re.match(r"\s*\d+[.)]\s+", line)
            or _LITERAL.search(plain)
            or re.search(r"[\x60~|<>\\]", plain)
            or "![" in plain
        ):
            continue
        parts = _SENTENCE.split(line.strip())
        if len(parts) > 16:
            continue
        for item in parts:
            clean = masked(item)
            delimiters = Counter(re.findall(r"\*+|_+", clean))
            if (
                len(item) > 900
                or "\x60" in clean
                or any(n % 2 for n in delimiters.values())
                or clean.count("[") != clean.count("]")
            ):
                break
        else:
            yield i, parts


def omit_unresolved(draft, unresolved):
    """Do not publish an error just because the suggested wording failed a check.

    Restrict omissions to complete, unique sentences still in their original
    paragraph. A table, code block, unmatched edit or uncertain verdict is
    never a deletion instruction.
    """
    if not unresolved:
        return draft, 0
    pending = {}
    for number, sentence in unresolved:
        pending.setdefault(number, set()).add(sentence)
    lines = draft.splitlines()
    removed = 0
    for number, parts in _prose(draft, inline=True):
        if number not in pending:
            continue
        keep = [s for s in parts if s not in pending[number] or parts.count(s) != 1]
        if len(keep) != len(parts):
            lines[number - 1] = " ".join(keep) or "*Ho omesso un passaggio che non ho potuto confermare.*"
            removed += len(parts) - len(keep)
    return ("\n".join(lines) if removed else draft), removed


def mark_computed_cells(report, sources):
    """Distinguish a computed rate from a published label when the source uses another period."""
    if "|" not in report or not any(r.get("conversioni_locali") for r in sources):
        return report
    lines = report.splitlines()
    rates = {}
    for row in sources:
        for entry in row.get("conversioni_locali", ()):
            match = re.fullmatch(r"(\d+(?:\.\d+)?) ([A-Za-z]+)/([1-9]\d{0,3}) ([\wÀ-ÿ]+)", entry.get("calcolato",""))
            if not match:
                continue
            value, unit, count, period = match.groups()
            rates.setdefault(row["numero"], []).append((value, unit, count, period))
    marked = set()
    for i, line in enumerate(lines):
        if not line.lstrip().startswith("|"):
            continue
        parts = _table_parts(line)
        changes = []
        if not parts:
            continue
        label = line[slice(*parts[0])]
        for a,b in parts[1:]:
            cell = line[a:b].strip()
            refs = _citation_ids(_REF.finditer(_mask_literals(cell)))
            if len(refs) != 1:
                continue
            n = next(iter(refs))
            for value,unit,count,period in rates.get(n,()):
                if not re.search(r"\b" + unit + r"\s*(?:/|per)\s*" + count + r"\b",label+" "+cell,re.I):
                    continue
                actual = _quantities(_REF.sub("",cell),table=True)
                if value not in actual:
                    continue
                # Only footnote glyphs immediately after a citation can be orphaned.
                # Never alter units such as cm² or remove an existing explanatory footnote.
                updated = re.sub(r"(?<=\])([¹²³])",
                                 lambda m: m[0] if re.search(r"(?m)^\s*[-* ]*"+m[0]+r"\s+",report) else "",cell)
                if "≈" not in updated and not re.search(r"(?i)\b(?:calcolat\w+|stimat\w+|ricavat\w+)\b",updated):
                    updated = "≈ " + updated
                changes.append((a,b,updated))
                marked.add((unit,count,period))
                break
        if changes:
            lines[i] = _edit_cells(line, changes)
    if not marked:
        return report
    if not any("≈" in line and "|" not in line and re.search(r"(?i)calcol|moltiplic|derivat|stim[ae]",line)
               for line in lines):
        note = "*≈ indica un valore calcolato a partire dal consumo unitario della scheda citata.*"
        lines.extend(["",note])
    return "\n".join(lines)


def recovery_material(report, sources):
    """Retry a lost answer once, without reintroducing a rejected draft or adding URLs."""
    if len(sources) < 2 or not (report.startswith("Non ho potuto") or "Ho omesso" in report):
        return []
    if not any(i == 0 for i, _ in _issues(report, sources)):
        return []
    material = []
    for row in sources:
        passage = row.get("passaggi") or ""
        if len(passage) < 60 or not row.get("titolo"):
            continue
        material.append({"id": row["numero"], "titolo": row["titolo"][:170], "passaggio": passage[:2000]})
    return material[:4] if len(material) >= 2 else []


def recovered_report(raw, material, sources):
    """One bounded, attributable statement per page. Reject ungrounded quantities and forged references."""
    accepted = []
    used = set()
    available = {r["id"]:r for r in material}
    try:
        data = json.loads(raw.strip().removeprefix("\x60\x60\x60json").removesuffix("\x60\x60\x60").strip())
        if not isinstance(data, dict) or type(data.get("riscontri")) is not list:
            return ""
        for fact in data["riscontri"][:4]:
            if type(fact) is not dict:
                continue
            n, quote, sentence = fact.get("id"), fact.get("prova"), fact.get("frase")
            if (type(n) is not int or n in used or n not in available
                    or not isinstance(quote, str) or not 15 <= len(quote) <= 460
                    or not isinstance(sentence, str) or not 16 <= len(sentence) <= 380
                    or re.search(r"[\n\r\x00-\x1f\[\]<>|\x60\\]|(?:https?|data|file|javascript):",sentence,re.I)
                    or not _quote_supported(quote, available[n]["passaggio"])):
                continue
            allowed = _quantities(quote) | _quantities(available[n]["titolo"])
            if _quantities(sentence) - allowed:
                continue
            title = re.sub(r"[\x00-\x1f\\\[\]<>|*_\x60]"," ",available[n]["titolo"])
            title = " ".join(title.split())
            if re.search(r"(?i)\b(?:https?|data|file|javascript):|www\.",title) or not title:
                continue
            line = f"- **{title}** — {sentence.strip().rstrip('.')} [{n}]."
            if report_checks(line, sources):
                continue
            accepted.append(line)
            used.add(n)
    except (ValueError,TypeError,AttributeError,RecursionError):
        return ""
    return "\n\n".join(accepted) if len(accepted) >= 2 else ""


def compact_omissions(report):
    """Keep one visible notice instead of returning a wall of review placeholders."""
    markers = {"*Ho omesso un passaggio senza riscontro puntuale nelle fonti citate.*",
               "*Ho omesso un passaggio che non ho potuto confermare.*",
               "*Ho omesso un passaggio dubbio.*"}
    lines = report.splitlines()
    count = sum(line.strip() in markers for line in lines)
    if not count:
        return report
    if count == 1 and not any(re.fullmatch(r"(?:#{1,6}\s+.+|\*\*[^*]+\*\*)", line.strip()) for line in lines):
        return report
    keep, body = [], False
    for line in reversed(lines):
        value = line.strip()
        if value in markers:
            continue
        if not value or value == "---":
            if keep and keep[-1]:
                keep.append("")
        elif re.fullmatch(r"(?:#{1,6}\s+.+|\*\*[^*]+\*\*)", value):
            if body:
                keep.append(line)
            body = False
        else:
            keep.append(line)
            body = True
    content = "\n".join(reversed(keep)).strip()
    if not content:
        return "Non ho potuto verificare il riepilogo con le fonti disponibili. Puoi controllare i documenti nel pannello della ricerca."
    return content + "\n\n*Ho omesso i passaggi per cui mancava un riscontro puntuale nelle fonti citate.*"


def collapse_repetitions(report):
    """Keep a single copy of adjacent, identical cited prose in factual reports.

    No fuzzy matching or crossing headings, tables, lists or code boundaries.
    Different citations and deliberate short repetitions are preserved.
    """
    lines = report.splitlines()
    changed = False
    last, previous = -1, ""
    for n, parts in _prose(report, inline=True):
        current = lines[n - 1]
        if current[:1].isspace() or current.endswith("  "):
            continue
        kept = []
        for sentence in parts:
            if (kept and kept[-1] == sentence and len(sentence) >= 32
                    and sentence.endswith((".", "!", "?")) and _REF.search(_LITERAL.sub("", sentence))):
                changed = True
                continue
            kept.append(sentence)
        if len(kept) != len(parts):
            current = lines[n - 1] = " ".join(kept)
        if (previous == current and len(current) >= 32 and _REF.search(_LITERAL.sub("", current))
                and not any(s.strip() for s in lines[last:n-1])):
            lines[n - 1] = None
            changed = True
        else:
            previous = current
        last = n
    if not changed:
        return report
    # A removed duplicate paragraph must not add another Markdown break.
    out = []
    for line in lines:
        if line is None:
            while out and not out[-1].strip():
                out.pop()
        else:
            out.append(line)
    return "\n".join(out)


def _clues(text):
    """Use values and literal technical names, never free text generated as an excerpt."""
    inline = set()
    for token in _LITERAL.finditer(text):
        value = token[0]
        if value.startswith("\x60") and 6 <= len(value) <= 68:
            inline.add(value[1:-1].casefold())
    values = {v for v in _quantities(_REF.sub("", _LITERAL.sub("", text))) if len(v) > 1}
    return values, inline


def _excerpt_score(text, values, names):
    return (len(values.intersection(_quantities(text))),
            sum(name in text.casefold() for name in names))


def _matching_excerpt(passage, values, names, original):
    """Rank complete paragraphs or consecutive sentences, retaining original wording."""
    start = _excerpt_score(original, values, names)
    selected, score = "", start
    for line in passage.splitlines():
        # Keep a short paragraph intact. In longer ones never cut off the value
        # at a character boundary or assemble text from different locations.
        if len(line) <= 420:
            candidates = [line]
        else:
            stops = [0] + [m.end() for m in _SENTENCE.finditer(line)]
            if len(stops) > 48:
                continue
            candidates = []
            for i, a in enumerate(stops):
                end = a
                for b in stops[i + 1:] + [len(line)]:
                    if b - a > 420:
                        break
                    end = b
                if end > a:
                    candidates.append(line[a:end].strip())
        for part in candidates:
            hits = _excerpt_score(part, values, names)
            if hits > score or (hits == score and selected and len(part) > len(selected)):
                selected, score = part, hits
    return selected


def citation_excerpts(report, sources, events):
    """Choose one better preview per read source when the final answer gives a precise clue."""
    if len(report) > _REVIEW_LIMIT:
        return []
    clues = {}
    for sentence in _statements(report):
        text = sentence["testo"]
        masked = _LITERAL.sub(lambda m: " " * len(m[0]), text)
        at = 0
        matches = list(_REF.finditer(masked))
        ids = set()
        for i, match in enumerate(matches):
            ids.update(_ids(match))
            if i + 1 < len(matches) and not text[match.end():matches[i + 1].start()].strip(" ,;\t"):
                continue
            values, names = _clues(text[at:match.start()])
            if values or names:
                for n in ids:
                    nums, terms = clues.setdefault(n, (set(), set()))
                    nums.update(values)
                    terms.update(names)
            at, ids = match.end(), set()
    seen = {(e.get("n"), e.get("url")): e.get("excerpt", "") for e in events
            if e.get("kind") == "result" and e.get("full") is True}
    updates = []
    for source in sources:
        n, url = source["numero"], source.get("url")
        if n not in clues or (n, url) not in seen or not source.get("passaggi"):
            continue
        values, names = clues[n]
        if len(values) + len(names) > 40:
            continue
        if len(source["passaggi"]) > 4000:
            continue
        excerpt = _matching_excerpt(source["passaggi"], values, names, seen[n, url])
        if excerpt:
            updates.append(dict(n=n, url=url, excerpt=excerpt))
    return updates


def measurement_cases(report, sources):
    """Match a cited value with complete original passages. Never infer a missing quantity."""
    by_id = {r["numero"]: r for r in sources}
    derived = {n: _results(r) for n, r in by_id.items()}
    indexed = {
        n: [(s, _quantities(s)) for s in (r.get("passaggi") or r.get("estratto", "")).splitlines()]
        for n, r in by_id.items()
    }
    checks = []
    for line, parts in _prose(report):
        for sentence in parts:
            if parts.count(sentence) != 1:
                continue
            refs = set().union(*(_ids(m) for m in _REF.finditer(sentence)))
            if not refs or not refs.issubset(by_id):
                continue
            values = _quantities(_REF.sub("", sentence)) - set().union(*(derived[n] for n in refs))
            if not values or len(values) > 4:
                continue
            for value in sorted(values):
                passages = list(dict.fromkeys(s for n in sorted(refs) for s, nums in indexed[n] if value in nums))
                # Truncation could hide a condition. Avoid passing an arbitrary
                # subset of many matching rows to a closed comparison.
                if not 1 <= len(passages) <= 3 or sum(map(len, passages)) > 1300:
                    continue
                checks.append(
                    (line, {"id": len(checks) + 1, "numero": value, "frase": sentence, "brani": passages})
                )
                if len(checks) == 4:
                    return checks
    return checks


def missing_context(before, report):
    """Inspect only the first retained sentence after a demonstrable deletion in the same paragraph."""
    if before == report or len(before.splitlines()) != len(report.splitlines()):
        return []
    old = dict(_prose(before, inline=True))
    checks = []
    for line, parts in _prose(report, inline=True):
        prior = old.get(line, [])
        if not parts or len(parts) >= len(prior) or any(prior.count(s) != 1 for s in parts):
            continue
        positions = [prior.index(s) for s in parts]
        if positions != sorted(set(positions)):
            continue
        prev = -1
        for pos, index in enumerate(positions):
            if index > prev + 1:
                removed = " ".join(prior[prev + 1 : index])
                context = " ".join(parts[:pos])
                if len(removed) + len(context) <= 1800 and _REF.search(parts[pos]):
                    checks.append(
                        (
                            line,
                            {"id": len(checks) + 1, "contesto": context, "rimosso": removed, "resta": parts[pos]},
                        )
                    )
                    if len(checks) == 4:
                        return checks
            prev = index
    return checks


def screen_result(report, checks, raw, *, context=False):
    """Accept an entire batch or keep the text. A rejected fragment is never used as a rewrite."""
    if not 1 <= len(checks) <= 4:
        return report, 0, False
    try:
        data = json.loads(raw.strip().removeprefix("\x60\x60\x60json").removesuffix("\x60\x60\x60").strip())
        choices = data["frasi" if context else "controlli"]
        if not isinstance(choices, list) or len(choices) != len(checks):
            raise ValueError
        drops = {}
        complete = True
        for (line, case), item in zip(checks, choices):
            if not isinstance(item, dict) or type(item.get("id")) is not int or item["id"] != case["id"]:
                raise ValueError
            verdict = item.get("esito")
            if context:
                link = item.get("rinvio")
                sentence = case["resta"]
                if not isinstance(link, str) or verdict not in ("ok", "dipende"):
                    raise ValueError
                if verdict == "ok":
                    if link.strip():
                        raise ValueError
                    continue
                if (
                    not 2 <= len(link.strip()) <= 110
                    or link not in sentence
                    or not any(c.isalpha() for c in link)
                    or _REF.search(link)
                ):
                    raise ValueError
            else:
                sentence = case["frase"]
                if verdict not in ("ok", "errato", "incerto") or not all(
                    isinstance(item.get(k), str) and 1 <= len(item[k].strip()) <= 180 for k in ("fonte", "frase")
                ):
                    raise ValueError
                if verdict == "incerto":
                    complete = False
                    continue
                if verdict == "ok":
                    continue
                if _norm(item["fonte"]) == _norm(item["frase"]):
                    raise ValueError
            drops.setdefault(line, set()).add(sentence)
        original = dict(_prose(report, inline=context))
        lines = report.splitlines()
        for line, discard in drops.items():
            items = original[line]
            if any(items.count(s) != 1 for s in discard):
                raise ValueError
            lines[line - 1] = " ".join(v for v in items if v not in discard) or "*Ho omesso un passaggio dubbio.*"
        return "\n".join(lines) if drops else report, sum(map(len, drops.values())), complete
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
        return report, 0, False


def finalize(draft, sources):
    """Keep warnings visible for unsupported figures. Never silently attach a different source."""
    draft = column_sources(clean_report(draft), sources)
    if draft == _TABLE_OMITTED:
        return draft, ""
    table_edits = {}
    problems = list(_issues(draft, sources, table_edits=table_edits))
    if not problems:
        return draft, ""
    if any(i == 0 for i,reason in problems):
        if _TABLE_OMITTED in table_edits.values():
            return _TABLE_OMITTED, "Ho omesso la tabella senza riscontro puntuale."
        return ("Non ho potuto collegare le affermazioni del rapporto alle fonti raccolte. "
                "Puoi consultare le pagine nel pannello della ricerca o riprovare con una domanda più specifica.",
                "Sintesi senza riferimenti utilizzabili.")
    lines = draft.splitlines()
    flagged = {i for i,reason in problems}
    for i in flagged:
        if i - 1 in table_edits:
            continue
        raw = lines[i-1]
        if raw.lstrip().startswith("|"):
            lines[i-1] = _TABLE_OMITTED
        else:
            # Preserve supported sentences from a mixed paragraph. Do not copy
            # a reference onto a claim the original draft did not cite.
            sentences = re.split(r"(?<=[.!?])\s+(?=[A-ZÀ-Ü*])", raw)
            kept = [v for v in sentences if _REF.search(v) and not report_checks(v,sources)]
            lines[i-1] = " ".join(kept) or "*Ho omesso un passaggio senza riscontro puntuale nelle fonti citate.*"
    for i, line in table_edits.items():
        lines[i] = "\n" + line + "\n" if line == _TABLE_OMITTED else line
    message = "Un passaggio non verificato è stato omesso." if len(flagged) == 1 else (
        f"Ho omesso {len(flagged)} passaggi senza riscontro puntuale.")
    return _trim_blank_lines("\n".join(line for line in lines if line is not None)), message
