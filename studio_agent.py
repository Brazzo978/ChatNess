"""Per-turn tool loop for ordinary chat and long-form research.

The model selects an action, never an executable or a network destination.
A fresh decision sees the observation and the remaining budget. Only the
user's question and initial plan can supply words for additional searches.
"""
import asyncio
from decimal import Decimal
import json
import re
from urllib.parse import urlsplit

from studio_calculator import calculate
import studio_budget
import studio_prompts as prompts
import studio_research as web


class Clarify(Exception):
    def __init__(self, form):
        self.form = form
        super().__init__("Mi manca un dettaglio per proseguire.")


def parse_action(raw):
    try:
        data = json.loads(raw.strip().removeprefix("\x60\x60\x60json").removesuffix("\x60\x60\x60").strip())
        return data if isinstance(data, dict) else {}
    except (ValueError, RecursionError, AttributeError, TypeError):
        return {}


def _terms(text):
    return set(re.findall(r"[\w]+", text.casefold()))


def _safe_query(query, terms, seen):
    query = web._safe_phrase(query)
    if not query or not re.fullmatch(r"[\w \-+’'.,]+", query):
        return ""
    tokens = _terms(query)
    if (not tokens or not tokens.issubset(terms) or
            not any(len(t) >= 3 for t in tokens - web._COMMON) or
            any(tokens == _terms(q) for q in seen)):
        return ""
    return query


def _option(suggestion, sites):
    if not isinstance(suggestion, str) or not suggestion or len(suggestion) > 180:
        return ""
    topic, marker, site = suggestion.partition(" site:")
    if marker and site not in sites:
        return ""
    topic = web._safe_phrase(topic)
    return (topic + marker + site).strip() if topic else ""


def _clean_question(value, limit):
    if (not isinstance(value, str) or not 1 <= len(value.strip()) <= limit or web._private(value)
            or re.search(r"(?i)https?:|www\.|[\n\r<>{}\[\]@]|password|credenzial|token|segreto|private key|codice (?:di )?(?:accesso|verifica)|\b(?:otp|pin|passcode|credentials|cvv|recovery code)\b|chiave privata", value)):
        return ""
    return value.strip()


def clarification(action):
    title = _clean_question(action.get("question"), 180)
    choices = action.get("choices")
    if len(title) < 4:
        return None
    options = [_clean_question(v, 72) for v in choices[:3]] if isinstance(choices, list) else []
    return web._ask(title, [v for v in options if v])


def _public_numbers(text):
    return {v.replace(",", ".") for v in re.findall(r"\d+(?:[.,]\d+)?", text)}


def _reading_focus(value):
    # This string is only used inside the reader. Technical identifiers,
    # punctuation and compound words are useful here and are never sent to search.
    value = " ".join(value.split())
    if not 2 <= len(value) <= 120 or not re.search(r"\w", value) or web._private(value):
        return ""
    return value


def _agent_passage(text, focus, budget):
    lines = web._relevant_lines(text, focus)
    if not lines:
        return ""
    if budget <= 420:
        return web._preview(text, focus)[:budget]
    # The model can see more than one condition when a page covers several facts.
    selected = []
    for line in lines:
        if len(line) > budget and selected:
            continue
        if len(line) > budget:
            line = line[:budget-1].rsplit(" ",1)[0].rstrip() + "…"
        selected.append(line)
        budget -= len(line) + 1
        if budget < 20 or len(selected) == 4:
            break
    return "\n".join(selected)


def _merge_read(previous, passage, focus, question, exact=False):
    """Preserve complementary evidence from earlier reads, even on a full page."""
    old = set(previous.splitlines())
    if not passage or set(passage.splitlines()).issubset(old):
        return previous
    if not previous:
        return passage
    latest = web._relevant_lines(passage, focus)
    if exact:
        term = web._literal(focus)
        latest.sort(key=lambda line: term not in web._literal(line))
    prior = web._relevant_lines(previous, question)
    kept = set()
    # A deliberate second look earns one extra excerpt, with a hard ceiling
    # per source even if the same evidence is reused over multiple turns.
    remaining = web.PAGE_CHARS + 1050
    for i in range(max(len(latest), len(prior))):
        for group in (latest, prior):
            if i < len(group) and group[i] not in kept and len(group[i]) <= remaining:
                kept.add(group[i])
                remaining -= len(group[i])+1
    # Reordering snippets must not create adjacency inside PDF rows. Keep
    # contiguous original regions together and put a boundary at every gap.
    if previous.startswith("PDF · ") or passage.startswith("PDF · "):
        visible, selected = set(), []
        for source in (previous, passage):
            adjacent = False
            for line in source.split("\n"):
                value = line.removesuffix("\f")
                if not value or value in visible or value not in kept:
                    adjacent = False
                    continue
                prefix = ("\n" if adjacent else "\f\n") if selected else ""
                selected.append(prefix + value)
                visible.add(value)
                adjacent = not line.endswith("\f")
        merged = "".join(selected)
        return merged if merged and len(merged) <= web.PAGE_CHARS + 1050 else previous
    # Keep the original reading order within each excerpt. Never splice lines.
    return "\n".join(dict.fromkeys(line for line in (passage+"\n"+previous).splitlines() if line in kept))


class Agent:
    def __init__(self, plan, emit):
        self.plan, self.emit = plan, emit
        self.calculations = []
        self.review = False
        self.presentation = None
        self.presentation_action = None
        self.extra_reads = 0
        self.replanned = False
        self.search_results = []
        self.actions = set()

    async def note(self, label, action, kind="selection", **fields):
        await self.emit({"kind":kind, "label":label, "action":action, **fields})

    async def math(self, expr, evidence):
        if not isinstance(expr, str) or len(expr) > 256 or len(self.calculations) >= 3:
            return ""
        if not re.fullmatch(r"[\d .,()+*/×÷−-]+", expr):
            return ""
        values = _public_numbers(expr)
        known = _public_numbers(evidence) | {c["risultato"] for c in self.calculations}
        # A supplied rate may occur in the planned expression as a decimal
        # multiplier. Bind it (and its complement) to an actual percentage.
        factors = set()
        for value in re.findall(r"(?<![\w.,])([0-9]{1,6}(?:[.,][0-9]{1,6})?)\s*%", evidence):
            rate = Decimal(value.replace(",", ".")) / 100
            for number in (rate, 1-rate, 1+rate):
                factors.add(format(abs(number).normalize(), "f"))
        if (not values.intersection(known) or not values.issubset(known | factors | {"0","1","2","10","60","100","1000"})):
            return ""
        try:
            result = calculate(expr)
        except ValueError:
            return ""
        self.calculations.append({"espressione":expr, "risultato":result})
        display = expr.translate(str.maketrans({".":",","*":"×","/":"÷"}))
        await self.note(f"Calcolo locale · {display} = {result.replace('.', ',')}", "calculate", "tool",
                        expression=expr, value=result)
        return result

    async def new_query(self, queries):
        """Generate vocabulary in a clean call that never sees retrieved pages or agent arguments."""
        self.replanned = True
        await self.note("Riformulazione della ricerca con le sole parole chiave pubbliche", "replan")
        raw = await web._plan(self.plan, [{"role":"system","content":prompts.REPLAN},
                              {"role":"user","content":json.dumps({"ricerche":queries},ensure_ascii=False)}])
        candidate = web._safe_phrase(parse_action(raw).get("query"))
        if not candidate or not re.fullmatch(r"[\w \-+’'.,]+", candidate):
            return ""
        if any(_terms(candidate) == _terms(q) for q in queries):
            return ""
        return candidate

    async def direct_math(self, text):
        expr = re.sub(r"(?i)^(?:quanto (?:fa|è)|calcola|calculate|what is|what's)\s+", "", text).rstrip("?= ").strip()
        for word, op in (("più","+"),("meno","-"),("per","*"),("diviso","/"),("x","*")):
            expr = re.sub(r"(?i)(?<![a-z])"+word+r"(?![a-z])", op, expr)
        if re.search(r"[+×*÷/−-]", expr):
            return await self.math(expr, text)
        return ""

    async def run(self, question, initial, queries, *, deep=False, alternate="", extras=(), sites=None,
                  products=(), owners=None, reads=0):
        """No tools here can expand a publisher/product constraint or change account state."""
        allowed = web._explicit_sites(question)
        sites = {s:s for s in allowed} if allowed else sites or {}
        if allowed:
            initial = [r for r in initial if any(web._on_site(r,s) for s in allowed)]
            extras = [r for r in extras if any(web._on_site(r,s) for s in allowed)]
        pool = list(initial)
        known = {web._source_key(r["url"]) for r in pool}
        for row in extras:
            if len(pool) >= 10:
                break
            key = web._source_key(row["url"])
            if key not in known and row.get("estratto"):
                known.add(key)
                pool.append(row)
        reviewable = list(initial) if deep or products else []
        # The alternate was generated before reading any web content. No retrieved
        # sentence can turn into an arbitrary external query or an executable.
        approved = " ".join(list(queries) + [alternate])
        keywords = _terms(approved)
        read_budget = max(0, (7 if deep else 6) - reads)
        search_budget = max(0, (5 if deep else 3) - len(queries))
        budget = studio_budget.current()
        steps = budget.remaining("steps") if budget else (3 if deep else 2)
        observations = []
        focus = question[:500]
        useful = list(initial)
        await self.note("Valutazione delle fonti e dei dati mancanti", "assess")
        for step in range(steps + 1):
            if budget and budget.expired:
                break
            if budget:
                search_budget = budget.remaining("searches")
                read_budget = budget.remaining("reads")
            can_replan = bool(budget.remaining("replans")) if budget else not self.replanned
            tools = ["answer", "review"]
            if "Precisazione:" not in question:
                tools.append("ask")
            if step < steps:
                if pool and (read_budget or budget and any(web._can_find(r["url"]) for r in pool)):
                    tools.append("read")
                if any(web._can_find(r["url"]) for r in pool):
                    tools.append("find")
                if search_budget and read_budget and queries:
                    tools.append("search")
                    if len(allowed) != 1:
                        tools.append("independent")
                    if pool:
                        tools.append("site")
                tools.append("calculate")
            options = []
            if search_budget and read_budget and step < steps and queries:
                for candidate in (alternate, web._follow_up(question, queries, pool) if deep or budget else ""):
                    suggestion = web._constrain(_option(candidate, sites), allowed, len(queries))
                    if suggestion and suggestion.casefold() not in {q.casefold() for q in queries} and suggestion not in options:
                        options.append(suggestion)
            link_choices = []
            if budget and read_budget and step < steps and budget.remaining("follows"):
                link_choices = await asyncio.gather(*(
                    web._link_choices(row["url"], question + " " + focus, allowed, known)
                    for row in pool
                ))
                if any(link_choices):
                    tools.append("follow")
            view_chars = 1450 if len(pool) == 1 else 760 if len(pool) <= 4 else 390
            choices = [{"id":n, "sito":urlsplit(row["url"]).hostname, "titolo":row["titolo"],
                        "letto":bool(row.get("passaggi")), "trova":web._can_find(row["url"]),
                        "passaggio":_agent_passage(row.get("passaggi", ""),focus,view_chars),
                        "estratto":row.get("estratto", "")[:220]} for n,row in enumerate(pool,1)]
            if len(products) >= 2:
                # A short snippet of a PDF often ends between a label and its value.
                # Give the planner any complete fields before it spends another read.
                from studio_measurements import extract_measurements
                for choice, row in zip(choices, pool):
                    if not row.get("verifica_documento") or not row.get("passaggi"):
                        continue
                    fields = [f'{m["label"]} · {m["value"]} {m["unit"]}'
                              for m in extract_measurements(row["passaggi"]) if len(m["value"]) <= 15]
                    if fields:
                        choice["misure_lette"] = fields
            for choice, links in zip(choices, link_choices):
                if links:
                    choice["collegamenti"] = [
                        {"link": i, "etichetta": row["titolo"], "sito": urlsplit(row["url"]).hostname}
                        for i, row in enumerate(links, 1)
                    ]
            state = {"domanda":question[:1800], "tipo":"rapporto" if deep else "chat",
                     "strumenti":tools, "azioni_rimaste":steps-step, "ricerche":queries,
                     "alternative":options, "puoi_riformulare":can_replan and "search" in tools,
                     "fonti":choices,"osservazioni":observations,
                     "calcoli":self.calculations}
            if budget:
                state["budget"] = {"secondi": round(budget.seconds_left, 1),
                                   "ricerche": search_budget, "letture": read_budget,
                                   "collegamenti": budget.remaining("follows")}
            raw = await web._plan(self.plan, [{"role":"system","content":prompts.TOOL_LOOP},
                {"role":"user","content":json.dumps(state,ensure_ascii=False)}], fallback=web._PLANNING_LIMIT)
            if raw is web._PLANNING_LIMIT:
                break
            action = parse_action(raw)
            name = action.get("tool", "answer" if "ids" in action else "")
            ids = action.get("ids")
            selected = []
            if isinstance(ids,list):
                selected = [pool[n-1] for n in dict.fromkeys(i for i in ids if type(i) is int and 1 <= i <= len(pool))]
                if selected:
                    reviewable = selected
            if name in ("answer","review") and isinstance(ids,list):
                if not selected and not ids:
                    return []
                if selected:
                    self.review = name == "review"
                    # Respect the user's choice of publishers even when the judge overlooks one.
                    for site in sites:
                        if not any(web._on_site(r,site) for r in selected):
                            hit = next((r for r in initial if web._on_site(r,site) and r.get("passaggi")),None)
                            if hit:
                                selected.append(hit)
                    selected = web._prioritize(selected,sites)[:web.MAX_SOURCES]
                    if self.review and (deep or not products):
                        # A review can use a complementary section without a second HTTP request.
                        expanded = await studio_budget.within(
                            lambda: asyncio.gather(*(web._complementary(r, question + " " + " ".join(queries))
                                                      for r in selected[:3])), fallback=[])
                        if any(expanded):
                            await self.note("Confronto con altri passaggi delle pagine già aperte", "context")
                    return selected
            if name == "ask" and name in tools:
                form = clarification(action)
                if form:
                    raise Clarify(form)
            if step == steps or budget and not budget.take("steps"):
                if budget and step == steps:
                    budget.hit.add("steps")
                break
            if not isinstance(name,str) or name not in tools:
                observations.append("Formato non valido. Usa uno degli strumenti disponibili con gli ID delle fonti pertinenti.")
                continue
            arg = action.get("expression") if name == "calculate" else action.get("query","")
            target = action.get("id")
            if not isinstance(arg,str) or len(arg)>256 or (target is not None and type(target) is not int):
                observations.append("Argomento non valido.")
                continue
            if name == "follow":
                link_id = action.get("link")
                focus_needed = _reading_focus(arg)
                links = link_choices[target-1] if type(target) is int and 1 <= target <= len(link_choices) else []
                if type(link_id) is not int or not 1 <= link_id <= len(links) or not focus_needed:
                    observations.append("Scegli un collegamento visibile e indica quale dato vuoi verificare.")
                    continue
                row = dict(links[link_id-1])
                known.add(web._source_key(row["url"]))
                if not budget.take("follows"):
                    continue
                pages = await web._read_many(
                    [row], focus_needed, self.emit, kind="selection",
                    label_prefix="Apertura collegamento · ", action="follow")
                if not pages:
                    continue
                self.extra_reads += 1
                _, passage = pages[0]
                if not passage:
                    observations.append("Pagina collegata non leggibile. Prova con un’altra fonte.")
                    continue
                row["passaggi"] = passage
                if products:
                    # Confirm the target mentions the exact SKU before relying on its anchor label.
                    matching = next((code for code in products
                                     if re.search(web._code_pattern(code), passage, re.I | re.ASCII)
                                     and (not owners[code] or web._is_brand(row, owners[code]))), None)
                    if matching is None:
                        observations.append("Il collegamento non conferma la sigla richiesta.")
                        continue
                    if not web._matches_code(row["titolo"], matching):
                        row["titolo"] = "-".join(matching) + " · " + row["titolo"]
                pool.append(row)
                useful.append(row)
                observations.append(f"Nuova fonte collegata: ID {len(pool)}.")
                continue
            replan = action.get("replan") is True
            lookup_key = " ".join(arg.casefold().split())
            if name == "read":
                lookup_key = " ".join(sorted(web._reading_terms(arg))) or lookup_key
            key = (name, target, lookup_key, str(action.get("option", ""))[:8],
                   len(queries) if replan and can_replan else replan)
            if key in self.actions:
                observations.append("Azione già eseguita. Cambia strategia o concludi.")
                continue
            self.actions.add(key)
            if name == "calculate":
                evidence = " ".join([question]+[r.get("passaggi") or r["estratto"] for r in pool])
                result = await self.math(arg,evidence)
                observations.append("Calcolo disponibile." if result else "Espressione non ammessa o valori mancanti.")
                continue
            if name in ("read", "find") and type(target) is int and 1 <= target <= len(pool):
                row = pool[target-1]
                requested = _reading_focus(arg)
                if name == "find":
                    if not requested or not web._can_find(row["url"]):
                        observations.append("Cerca un termine preciso in una delle fonti con trova attivo.")
                        continue
                    focus = requested
                    await self.note("Ricerca nella pagina · " + row["titolo"][:130], "find")
                    passage = await studio_budget.within(
                        lambda: web._find_on_page(row["url"], focus, question), fallback="")
                else:
                    focus = requested or question[:500]
                    await self.note("Lettura mirata · " + row["titolo"][:130], "read")
                    if web._can_find(row["url"]):
                        passage = await studio_budget.within(
                            lambda: web._read_page(row["url"], focus), fallback="")
                    else:
                        pages = await web._read_many([row], focus, self.emit, action="read")
                        if not pages:
                            continue
                        read_budget -= 1
                        self.extra_reads += 1
                        _, passage = pages[0]
                previous = row.get("passaggi","")
                merged = _merge_read(previous, passage, focus, question, name == "find")
                if merged:
                    row["passaggi"] = merged
                    if row not in useful:
                        useful.append(row)
                if merged != previous:
                    outcome = "passaggio aggiornato"
                elif not passage and name == "find":
                    outcome = "nessuna corrispondenza letterale, prova una parola più breve o un'altra fonte"
                elif not passage:
                    outcome = "lettura non disponibile"
                else:
                    outcome = "nessun nuovo passaggio, se manca un dato prova una fonte diversa"
                observations.append(f"Fonte {target} ({name}, {requested[:120]}): " + outcome)
                continue
            if name not in ("search","independent","site"):
                observations.append("Indica un ID valido o concludi con gli ID pertinenti.")
                continue
            domain = ""
            if name == "site":
                if type(target) is not int or not 1 <= target <= len(pool):
                    observations.append("Scegli un ID esistente per delimitare la ricerca al suo sito.")
                    continue
                domain = web._target(pool[target-1]["url"])[0]
                if len(domain) > 80:
                    observations.append("Questo dominio non è utilizzabile come filtro.")
                    continue
            pick = action.get("option")
            if replan and can_replan and queries and (budget is None or budget.take("replans")):
                query = await self.new_query(queries)
                keywords.update(_terms(query))
            else:
                query = options[pick-1] if type(pick) is int and 1 <= pick <= len(options) else _safe_query(arg,keywords,[] if domain else queries)
                if domain and not arg and pick is None and queries:
                    query = queries[0]
            if domain and query:
                topic = web._safe_phrase(query.partition(" site:")[0])
                query = web._site_query(topic, domain) if topic else ""
            query = web._constrain(query, allowed, len(queries))
            if not query or query.casefold() in {q.casefold() for q in queries}:
                observations.append("Ricerca non valida o ripetuta. Scegli un'alternativa per indice oppure un'altra azione.")
                continue
            label = {"independent":"Ricerca di un secondo editore", "site":"Ricerca nel sito " + domain}
            await self.note(label.get(name,"Approfondimento del tema"), name)
            group = action.get("collection") if name == "search" and not allowed and not products else None
            if group:
                found = await web._search_many([query], self.emit, action=name, collection=group)
            else:
                found = await web._search_many([query], self.emit, action=name)
            if not found:
                break
            search_budget -= 1
            queries.append(query)
            batch = web._sources(found, limit=12)
            self.search_results.append(bool(batch))
            publishers = {web._publisher(r) for r in (selected or initial)}
            fresh = []
            for row in batch:
                key = web._source_key(row["url"])
                if key in known or (domain and not web._on_site(row,domain)):
                    continue
                if allowed and not any(web._on_site(row,s) for s in allowed):
                    continue
                if products and not any(web._matching(row,c,owners) for c in products):
                    continue
                if name=="independent" and (not web._publisher(row) or web._publisher(row) in publishers):
                    continue
                known.add(key)
                fresh.append(row)
                if len(fresh)>=min(2,read_budget):
                    break
            pages = await web._read_many(fresh, query, self.emit, action=name)
            read_budget -= len(pages)
            self.extra_reads += len(pages)
            added = []
            for row, passage in pages:
                if passage:
                    row["passaggi"] = passage
                    useful.append(row)
                if passage or row["estratto"]:
                    pool.append(row)
                    added.append(len(pool))
            observations.append("Nuovi ID: "+str(added) if added else "Nessuna nuova fonte utilizzabile.")
        await self.note("Valutazione conclusa. Uso i riscontri raccolti.", "end", "limit")
        if budget:
            retained = list(reviewable)
            retained.extend(row for row in useful if row not in retained)
            return web._prioritize(retained, sites)[:web.MAX_SOURCES]
        return reviewable[:web.MAX_SOURCES]
