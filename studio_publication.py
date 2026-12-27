"""Read explicit publication dates, never an update, event date or calendar navigation."""
from datetime import date, datetime, timezone
from html.parser import HTMLParser
import json
import re


_INTENT = re.compile(r"(?i)\b(?:pubblicazion\w*|pubblicat\w*|news|notizi[ae]|attualit[àa]|aggiornat\w*|"
                     r"rassegna stampa|recent\w*|latest|published|publication|reported on|headlines|today|oggi)\b")
_MARK = "Data di pubblicazione dichiarata dalla pagina · "
_TYPES = {"article","newsarticle","reportagenewsarticle","analysisnewsarticle","blogposting","scholarlyarticle",
          "techarticle","report","liveblogposting","opinionnewsarticle","reviewnewsarticle"}


class Metadata(HTMLParser):
    def __init__(self):
        super().__init__()
        self.dates = set()
        self.schema = False
        self.chars = 0

    def add(self, value):
        if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d\d-\d\d(?:[ T]\d\d:\d\d(?::\d\d(?:\.\d{1,9})?)?(?:Z|[-+]\d\d:?\d\d)?)?",value.strip()):
            return
        try:
            published = datetime.fromisoformat(value.strip()).date()
            if date(1500,1,1) <= published <= datetime.now(timezone.utc).date():
                self.dates.add(published.isoformat())
        except (ValueError,OverflowError):
            return

    def handle_starttag(self, tag, attrs):
        if tag not in {"meta","time","script"}:
            return
        values = {k:v or "" for k,v in attrs}
        if tag == "script":
            self.schema = values.get("type","").lower().strip() == "application/ld+json"
            return
        fields = {values.get(k,"").lower() for k in ("name","property","itemprop")}
        if fields.intersection({"article:published_time","datepublished","og:published_time","citation_publication_date",
                                "dcterms.issued","dc.date.issued","pubdate","parsely-pub-date"}):
            self.add(values.get("content") if tag=="meta" else values.get("datetime"))

    def handle_endtag(self, tag):
        if tag=="script":
            self.schema=False

    def handle_data(self, data):
        if not self.schema or self.chars > 120000:
            return
        self.chars += len(data)
        if self.chars > 120000:
            return
        try:
            body = json.loads(data)
            items = body if isinstance(body,list) else [body]
            if isinstance(body,dict) and isinstance(body.get("@graph"),list):
                items = [body,*body["@graph"][:40]]
            for obj in items[:42]:
                if not isinstance(obj,dict):
                    continue
                names = obj.get("@type", "")
                if not isinstance(names,list):
                    names = [names]
                if any(isinstance(v,str) and v.lower().rsplit("/",1)[-1] in _TYPES for v in names[:12]):
                    self.add(obj.get("datePublished"))
        except (ValueError,RecursionError,OverflowError):
            return


def publication(html, query):
    if not _INTENT.search(query):
        return ""
    parser = Metadata()
    try:
        parser.feed(html)
        parser.close()
    except (ValueError,AssertionError,RecursionError):
        return ""
    if len(parser.dates)==1:
        return _MARK + next(iter(parser.dates))
    return ""


def extract(row):
    text = row.get("passaggi") or ""
    if text.startswith(_MARK):
        value = text[len(_MARK):].splitlines()[0] if text[len(_MARK):] else ""
        if re.fullmatch(r"\d{4}-\d\d-\d\d",value):
            return value
    return ""


def prefer_read(rows, considered, query, *, limit):
    """Retain dated evidence already read when the agent picked only undated snippets."""
    if not _INTENT.search(query) or not rows:
        return rows
    dated = [r for r in considered if extract(r)]
    if not dated:
        return rows
    dated.sort(key=extract, reverse=True)
    by_url = {r["url"]:r for r in dated}
    merged = [{**r,"passaggi":by_url[r["url"]]["passaggi"]} if r["url"] in by_url and not extract(r) else r
              for r in rows]
    if not any(map(extract,merged)):
        merged.insert(0,dated[0])
    return sorted(merged,key=extract,reverse=True)[:limit]
