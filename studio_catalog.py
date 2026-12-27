"""Discover verifiable product sheets without changing the model or the user's source constraints."""
import re
from urllib.parse import urlsplit

import studio_budget
import studio_registry as registry
import studio_research as web

_ENERGY = re.compile(r"(?i)\b(?:eprel|kwh|efficienza energetica|classe energetica|etichett[ae] energetic\w*|"
                     r"energy (?:class|efficiency|label)|schede? (?:prodotto |informative )?europe[ae])\b")
_AGENCY = "eprel.ec.europa.eu"
_FICHE = re.compile(r"^/(?:fiches/[\w-]+|informationsheet)/Fiche_[0-9]{2,10}_[A-Z]{2}\.pdf$", re.I | re.ASCII)


def _publisher_matches(row, brand):
    """Regional sites are leads only. Require a second publisher and an exact model on the page."""
    domain = web._publisher(row)
    if not domain or not brand or web._is_brand(row, brand):
        return False
    label, _, suffix = domain.partition(".")
    return label == brand and len(suffix.split(".")[-1]) == 2


def _regional(row, code, owners, others):
    brand = owners[code]
    if (not _publisher_matches(row, brand) or not web._exact_identifier(row["titolo"], code)
            or not re.search(r"\b" + re.escape(brand) + r"\b", row["titolo"], re.I)):
        return False
    independent = set()
    for candidate in others:
        publisher = web._publisher(candidate)
        if (publisher and publisher != web._publisher(row)
                and web._exact_identifier(candidate["titolo"], code)
                and re.search(r"\b" + re.escape(brand) + r"\b", candidate["titolo"], re.I)):
            independent.add(publisher)
    return len(independent) >= 2


def _registry(row):
    parts = urlsplit(row["url"])
    return bool(registry.reference(row["url"]) and _FICHE.fullmatch(parts.path))


def _verified(text, code, brand):
    if not text or not re.search(web._code_pattern(code) + r"(?![/_‐‑–-][a-z0-9]{1,12}\b)", text, re.I | re.ASCII):
        return False
    return (not brand or bool(re.search(r"\b" + re.escape(brand) + r"\b", text, re.I)))


async def documents(rows, batches, text, codes, owners, allowed, queries, emit):
    """Charge discovery and every opened page to this turn. Cite verified documents only."""
    budget = studio_budget.current()
    room = max(0, budget.remaining("reads") - len(codes)) if budget else len(codes) + 2
    if not room:
        return
    policy = registry.scope(text)
    energy = (policy != "manufacturer" and (_ENERGY.search(text) or policy in ("combined", "registry"))
              and (not allowed or any(_AGENCY == host or _AGENCY.endswith("." + host) for host in allowed)))
    extra = []
    if energy and (not budget or budget.remaining("searches")):
        attempts = [web._constrain('"' + web._identifier(text, code) + '" eprel', allowed)
                    for code in codes]
        extra = await web._search_many(attempts, emit)
        queries.extend(attempts[:len(extra)])
    leads = []
    if energy and not allowed and budget and budget.remaining("searches"):
        # Cover gaps in the international results with an energy-label index.
        # Only the public EPREL PDF can establish or describe the model.
        missing = [c for c, batch in zip(codes, extra)
                   if not any(registry.reference(r["url"]) for r in batch)]
        if missing:
            lookups = [web._site_query(web._identifier(text, c), registry.DIRECTORY) for c in missing]
            leads = await web._search_many(lookups, emit)
            queries.extend(lookups[:len(leads)])
    found = web._sources([*extra, *leads, *batches], limit=130, per_site=max(10, len(codes) * 3))
    if allowed:
        found = [r for r in found if any(web._on_site(r, host) for host in allowed)]
    candidates = []
    visited = set()
    if energy:
        candidates, room = await registry.discover(found, extra, text, codes, owners, allowed, emit, room)
    # Discovery leads from other publishers do not qualify as primary evidence.
    for c in (codes if not policy else []):
        regional = next((r for r in found if _regional(r, c, owners, found)), None)
        if regional and regional["url"] not in visited:
            candidates.append(regional)
            visited.add(regional["url"])
    # A primary page can be unavailable (for instance HTTP 403). In a comparison,
    # an explicitly identified secondary PDF can support an already verified model.
    # Never use a distributor document alone to establish that the model exists.
    secondary = {}
    for c in (codes if not policy else []):
        if not owners[c] or not any(web._is_brand(r, owners[c]) and web._exact_identifier(r["titolo"], c)
                                     for r in rows):
            continue
        for r in found:
            if (not web._is_brand(r, owners[c]) and urlsplit(r["url"]).path.lower().endswith(".pdf")
                    and not _registry(r) and web._exact_identifier(r["titolo"], c)
                    and owners[c].casefold() in r["titolo"].casefold()
                    and r["url"] not in secondary):
                candidates.append(r)
                secondary[r["url"]] = c
                break
    if not candidates:
        return
    chosen = candidates[:min(room, len(codes) * 2)]
    checked = await web._read_many(chosen, text, emit, label_prefix="Controllo della scheda · ")
    for row, passage in reversed(checked):
        official = _registry(row)
        for c in codes:
            regional = not official and _regional(row, c, owners, found)
            distributor = secondary.get(row["url"]) == c and passage.startswith("PDF · ")
            if not (official or regional or distributor) or not _verified(passage, c, "" if regional else owners[c]):
                continue
            if regional and len(re.findall(r"\d\s*(?:[A-Za-z]+|%)\b", passage)) < 2:
                continue
            code = "".join(c)
            if official:
                row["titolo"] = "EPREL · " + code + " · Scheda informativa"
            elif distributor:
                row["tipo_fonte"] = ("PDF di terzi con marca e sigla esatte. È una fonte secondaria, "
                                      "citala come tale e segnala le divergenze rispetto a fonti primarie.")
            else:
                row["tipo_fonte"] = ("Sito regionale con sigla riscontrata su altri due domini. "
                                      "L'affiliazione al produttore non è stata accertata.")
            row.update(verifica_documento=code, passaggi=passage)
            rows[:] = [r for r in rows if r["url"] != row["url"]]
            if distributor:
                # The signed-off manufacturer result should remain available for identity.
                rows.append(row)
            else:
                rows.insert(0, row)
            break
