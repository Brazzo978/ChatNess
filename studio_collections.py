"""Specialized public indexes behind SearXNG. Domain and product restrictions take precedence."""
import json
import re

# These names also drive search/configure_indices.py. They are never provided by retrieved webpages.
GROUPS = {
    "news": ("bing news",),
    "images": ("wikicommons.images", "openverse", "bing images"),
    "papers": ("crossref", "openalex", "arxiv"),
    "biomed": ("pubmed", "crossref"),
    "code": ("stackoverflow",),
    "texts": ("wikisource",),
}
ENGINES = frozenset(name for group in GROUPS.values() for name in group)
NAMES = {"arxiv":"arXiv", "wikicommons.images":"Wikimedia Commons", "bing images":"Bing Immagini",
         "bing news":"Bing Notizie", "openalex":"OpenAlex", "openverse":"Openverse",
         "crossref":"Crossref", "pubmed":"PubMed", "wikisource":"Wikisource", "stackoverflow":"Stack Overflow"}
HINT = (' Per una ricerca specializzata puoi aggiungere "collection" con uno dei valori '
        '"news" (attualità), "images" (pagine di fotografie), "papers" (articoli scientifici), '
        '"biomed" (letteratura biomedica), "code" (problemi di programmazione), '
        '"texts" (fonti letterarie). Omettila per la ricerca web generale. '
        'Usa parole chiave tematiche, senza ripetere il nome della raccolta.')
_INTENTS = {
    "images": r"\b(?:foto(?:grafie)?|immagini|fotografie|pictures|photographs|images|wikimedia commons|openverse)\b",
    "biomed": r"\b(?:pubmed|medline|studi clinici|clinical trials?|biomedic\w*)\b",
    "news": r"\b(?:notizi[ae]|ultim[eo] novit[àa]|rassegna stampa|news|headlines|current events)\b",
    "papers": r"\b(?:arxiv|preprints?|openalex|crossref|peer.review\w*|studi scientifici|paper\w*|letteratura scientifica|articoli scientifici|scientific literature)\b",
    "texts": r"\b(?:wikisource|testo originale dell[ao']|pubblico dominio|public domain text)\b",
    "code": r"\bstack\s?overflow\b",
}


def choose(question, decision=None):
    if isinstance(decision, str):
        try:
            decision = json.loads(decision.strip().removeprefix("\x60\x60\x60json").removesuffix("\x60\x60\x60").strip())
        except (ValueError, RecursionError):
            decision = None
    kind = decision.get("collection") if isinstance(decision, dict) else None
    if isinstance(kind, str) and kind in GROUPS:
        return kind
    return next((k for k, pattern in _INTENTS.items() if re.search(pattern, question, re.I)), None)


_NOISE = {
    "images": r"(?i)\b(?:wikimedia(?: commons)?|openverse|bing images|fotograf[ie]+|foto|immagini|pictures|photographs|photos|images|autore|author|licenza|license|pagin[ae] original[ei])\b",
    "papers": r"(?i)\b(?:arxiv|crossref|openalex|scientific papers?|papers?|articoli scientifici|abstracts?)\b",
    "biomed": r"(?i)\b(?:pubmed|medline|crossref)\b",
    "code": r"(?i)\bstack\s?overflow\b",
    "texts": r"(?i)\bwikisource\b",
    "news": r"(?i)\b(?:ultime notizie|notizie recenti|news|notizie|headlines|bing news)\b",
}


def topic(phrase, collection):
    """Only remove service names and task wording. Never add terms from the page."""
    from studio_research import _safe_phrase
    phrase = _safe_phrase(phrase)
    if not phrase or collection not in _NOISE:
        return phrase
    words = re.sub(_NOISE[collection]," ",phrase).strip(" ,;:-")
    words = re.sub(r"(?i)^(?:(?:di|su|delle?|dei|degli|della|sull[ae]|sui|of|the|on|in)\s+)+","",words)
    words = re.sub(r"(?i)(?:\s+(?:su|in|o|e|on|or|and|con|with|di))+$","",words)
    return _safe_phrase(words) or phrase


def reserve(ranked, batches, collection, queries, *, limit):
    """Keep useful catalog matches in the reader queue even when a general page has more topic words."""
    import studio_research as web
    if not collection or collection not in GROUPS or not queries or any("site:" in q.lower() for q in queries):
        return ranked
    engines = GROUPS[collection]
    hits = [[r for r in batch if r.get("indice") in engines] for batch in batches]
    if not any(hits):
        return ranked
    phrase = topic(queries[0],collection)
    if not phrase:
        return ranked
    terms = web._reading_terms(phrase)
    candidates = web._sources(hits, limit=24, per_site=4 if collection == "images" else 3)
    ranked_keys = {web._source_key(r["url"]) for r in ranked}
    def rank(row):
        metadata = row["titolo"] + " " + row["url"].split("/",3)[-1]
        tokens = web._reading_terms(metadata)
        found = len(tokens & terms)
        sketch = bool(terms & web._reading_terms(row["estratto"]))
        # An image index has titles and filenames, often in another language.
        if collection == "images":
            return (int(row["indice"] != "bing images"), int(bool(found)), found)
        return (int(bool(found or sketch)), int(web._source_key(row["url"]) in ranked_keys), found)
    candidates.sort(key=rank, reverse=True)
    if collection != "images" and terms:
        candidates = [r for r in candidates if rank(r)[0] or rank(r)[1]]
    want = 4 if collection == "images" else 2
    merged, keys = [], set()
    for row in [*candidates[:want], *ranked, *candidates[want:]]:
        key = web._source_key(row["url"])
        if key not in keys:
            merged.append(row)
            keys.add(key)
            if len(merged) >= limit:
                break
    return merged


async def augment(batches, queries, emit, collection):
    from studio_budget import current, within
    import studio_research as web
    import asyncio

    budget = current()
    if (not budget or not batches or not isinstance(collection, str) or collection not in GROUPS
            or not queries or any("site:" in q.lower() for q in queries)):
        return
    # Reuse only sanitized query terms already approved for network use.
    phrase = topic(queries[0],collection)
    if not phrase:
        return
    engines = GROUPS[collection]
    planned = min(len(engines), budget.remaining("searches"))
    engines = engines[:budget.take("searches", planned)]
    if not engines:
        return
    for engine in engines:
        await emit({"kind":"search", "action":"collection", "engine":engine,
                    "label": NAMES[engine] + " · " + phrase})
    specialized = await asyncio.gather(*(
        within(lambda name=name: web._batch(phrase, limit=8, engine=name), fallback=[])
        for name in engines))
    # Keep one batch per public query, even when a provider times out or returns no hits.
    # Interleave specialized hits before ordinary results without dominating the entire page.
    ordinary = batches[0]
    useful = [batch for batch in specialized if batch]
    if useful:
        joined = []
        for i in range(max(len(ordinary), max(map(len,useful)))):
            for batch in [*useful, ordinary]:
                if i < len(batch):
                    joined.append(batch[i])
        batches[0] = joined
