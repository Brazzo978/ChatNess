"""Resolve public EU energy labels to primary documents. Never trust a lead's specifications."""
import asyncio
from html import unescape
import re
from urllib.parse import urlsplit

import httpx

import studio_budget
import studio_research as web

HOST = "eprel.ec.europa.eu"
# Secondary index for discovery only. No specs or URLs are taken on trust.
DIRECTORY = "covala.se"
_GROUP = r"([a-z][a-z0-9_-]{1,54})"
_ID = r"([1-9][0-9]{1,9})"
_SCREEN = re.compile(r"^/screen/product/" + _GROUP + "/" + _ID + "/?$", re.ASCII)
_PDF = re.compile(r"^/fiches/" + _GROUP + r"/Fiche_" + _ID + r"_([A-Z]{2})\.pdf$", re.ASCII)
_FLAT = re.compile(r"^/informationsheet/Fiche_" + _ID + r"_([A-Z]{2})\.pdf$", re.ASCII)
_QR = re.compile(r"^/qr/" + _ID + r"/?$", re.ASCII)
_NUMBER = re.compile(
    r"(?i)(?:\bEPREL(?:\s+(?:number|no|nr|numero|número|registration|id|nummer|n)){0,3}"
    r"|https://eprel\.ec\.europa\.eu/qr/)[\s:#.=°'-]{0,15}" + _ID + r"(?![\w/]|\.\d)", re.ASCII)
_EU = re.compile(r"(?i)\b(?:eprel|(?:sched[ae]|registr[oi]|etichett[ae]|banca dati)"
                 r"(?:\s+(?:informativ[ae]|prodott[io]|energetich?e?|del|dei|dell[ao]|di)){0,3}\s+"
                 r"(?:europe[aeio]|UE)|EU (?:product |energy )?(?:database|register|sheets?|labels?))\b")
_REQUIRED = re.compile(
    r"(?i)\b(?:(?:fonti|sched[ea]|dati|sit[io]|documentazione|pagin[ae]|manual[ei])\s+"
    r"(?:(?:tecnic[ao]|tecniche)\s+)?(?:ufficial\w*|(?:del|dei|dal|di|dai|della)\s+(?:produttor[ei]|"
    r"costruttor[ei]|fabbricant[ei]|marca|casa madre))|(?:solo|using only|use only|exclusively|only)\s+(?:"
    r"(?:the )?manufacturer['’]?s?|(?:le |i |il |la )?(?:produttor[ei]|costruttor[ei]))|"
    r"(?:manufacturer['’]?s?|official)\s+(?:websites?|sources?|specifications?|datasheets?|pages?))\b")
_FLEXIBLE = re.compile(
    r"(?i)\b(?:se possibile|preferibilmente|preferisci|dai priorità|anche (?:da |le |i |a )?(?:altre fonti|"
    r"rivenditori|negozi|distributori|recensioni|fonti secondarie)|(?:prefer|preferably|if possible)|"
    r"non (?:limitarti|solo)|not only)\b")
_EU_ONLY = re.compile(r"(?i)\b(?:solo|esclusivamente|soltanto|only|exclusively)\s+"
                      r"(?:(?:da|il|le|su|dal|dalle|alle|sulle|al|the|from|on)\s+){0,3}(?:EPREL|sched[ae] (?:prodotto )?europe[ae])\b")


def scope(text):
    """Distinguish preferences, manufacturer-only, registry-only and combined requests."""
    if _FLEXIBLE.search(text) and not re.search(r"(?i)\b(?:usa|use|cita)\s+(?:solo|only|esclusivamente)\b", text):
        return ""
    eu, primary = bool(_EU.search(text)), bool(_REQUIRED.search(text))
    if primary:
        return "combined" if eu else "manufacturer"
    return "registry" if eu and _EU_ONLY.search(text) else ""


def reference(url):
    """Accept an exact HTTPS EPREL URL. Only a fixed group, registration and language survive."""
    try:
        parts = urlsplit(url)
        if parts.scheme != "https" or parts.netloc.lower() != HOST:
            return None
    except (ValueError, AttributeError):
        return None
    if parts.query and parts.query != "navigatingFrom=qr":
        return None
    match = _SCREEN.fullmatch(parts.path)
    if match:
        return match[1], match[2], "IT"
    match = _PDF.fullmatch(parts.path)
    if match and not parts.query:
        return match.groups()
    match = _FLAT.fullmatch(parts.path)
    if match and not parts.query:
        return "", match[1], match[2]
    match = _QR.fullmatch(parts.path)
    if match and not parts.query:
        return "", match[1], "IT"
    return None


def location(value, expected):
    """An official QR redirect supplies the group, never the fetch target."""
    if value.startswith("/") and not value.startswith("//"):
        value = "https://" + HOST + value
    item = reference(value)
    if item and item[0] and item[1] == expected and _SCREEN.fullmatch(urlsplit(value).path):
        return item[0]
    return ""


async def qr_group(number):
    if not re.fullmatch(_ID, number, re.ASCII):
        return ""
    url = "https://" + HOST + "/qr/" + number
    try:
        async with asyncio.timeout(5), web._READERS:
            host, _, _ = web._target(url)
            endpoint = httpx.URL(url).copy_with(host=await web._pinned_address(host))
            async with httpx.AsyncClient(trust_env=False, follow_redirects=False, timeout=4) as client:
                async with client.stream("GET", endpoint, headers={"Host": host, "Connection": "close",
                        "User-Agent": "StrataResearch/1.0", "Accept-Encoding": "identity"},
                        extensions={"sni_hostname": host}) as reply:
                    if reply.status_code in (301, 302, 303, 307, 308):
                        return location(reply.headers.get("location", ""), number)
    except (TimeoutError, httpx.HTTPError, httpx.InvalidURL, ValueError, OSError):
        pass
    return ""


def numbers(row, passage, code):
    """Only labelled identifiers on a page about the exact product count as leads."""
    page = (web._OPEN_PAGES.get() or {}).get(row["url"])
    text = passage
    if page:
        blob, encoding = page
        if encoding:
            html = blob[:web.PAGE_BYTES].decode(encoding, "replace")
            text += "\n" + unescape(re.sub(r"<[^>]{0,1024}>", " ", html))
        else:
            text += "\n" + blob[:web.PAGE_BYTES]
    if not web._exact_identifier(text, code):
        return []
    return list(dict.fromkeys(_NUMBER.findall(text)))[:2]


def sheet(group, number, language="IT"):
    if (not re.fullmatch(_GROUP, group, re.ASCII) or not re.fullmatch(_ID, number, re.ASCII)
            or not re.fullmatch("[A-Z]{2}", language, re.ASCII)):
        raise ValueError("Invalid registry identifier")
    return {"titolo": "EPREL · " + number, "url": "https://" + HOST +
            "/fiches/" + group + "/Fiche_" + number + "_" + language + ".pdf", "estratto": ""}


async def discover(found, batches, text, codes, owners, allowed, emit, room):
    """Collect registration references before using any secondary document.

    A supplier or search result can only suggest a number. The caller must open
    and check the official PDF against the model and brand before citing it.
    """
    budget = studio_budget.current()
    leads, direct, pending = {}, {}, {}
    for row in found:
        ref = reference(row["url"])
        if not ref:
            continue
        group, number, lang = ref
        if group:
            item = sheet(group, number, lang)
            rank = (any(web._exact_identifier(row["titolo"] + " " + row.get("estratto",""), c) for c in codes),
                    lang == "IT")
            if number not in direct or rank > direct[number][0]:
                direct[number] = rank, item
        else:
            pending[number] = row
    # Compare independently found registry URLs with the origin of each query.
    # A generic unrelated EPREL result may not monopolize all the reading slots.
    by_code = {}
    for code, batch in zip(codes, batches):
        ids = {ref[1] for row in batch if (ref := reference(row["url"]))}
        if len(ids) == 1:
            by_code[code] = next(iter(ids))
    for number in direct:
        pending.pop(number, None)
    if not allowed and room >= len(direct) + 3:
        for code in codes:
            if code in by_code:
                continue
            candidates = [r for r in found if not reference(r["url"])
                          and web._exact_identifier(r["titolo"], code)
                          and (web._on_site(r, DIRECTORY)
                               or "eprel" in (r["titolo"] + " " + r.get("estratto","")).lower()
                               or web._is_brand(r, owners[code]))]
            candidates.sort(key=lambda r: (not web._on_site(r, DIRECTORY),
                                           "eprel" not in (r["titolo"] + " " + r.get("estratto","")).lower(),
                                           not web._is_brand(r, owners[code])))
            if candidates:
                leads[code] = candidates[0]
        leads = dict(list(leads.items())[:max(0, (room-len(direct)-2*len(pending))//3)])
        if leads:
            checked = await web._read_many(list(leads.values()), text + " EPREL", emit,
                                           label_prefix="Cerco il numero di registrazione UE · ")
            for code, (row, passage) in zip(leads, checked):
                if not passage and not web._can_find(row["url"]):
                    continue
                ids = numbers(row, passage, code)
                if len(ids) == 1 and ids[0] not in direct:
                    pending.setdefault(ids[0], row)
            room -= len(checked)
    targets = list(pending)[:min(len(codes), max(0, (room - len(direct)) // 2))]
    if targets:
        if budget:
            targets = targets[:budget.take("reads", len(targets))]
        for n in targets:
            await emit({"kind":"read", "label":"Verifico la registrazione UE · " + n,
                        "url":"https://" + HOST + "/qr/" + n})
        groups = await asyncio.gather(*(studio_budget.within(lambda n=n: qr_group(n), fallback="") for n in targets))
        room -= len(targets)
        for group, n in zip(groups, targets):
            if group:
                direct[n] = (True, True), sheet(group, n)
    result = [p[1] for p in sorted(direct.values(), key=lambda p:p[0], reverse=True)]
    return result[:max(0, room)], room
