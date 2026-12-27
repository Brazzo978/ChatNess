"""Offline research fixtures. No DNS, SearXNG, GPU or public network required."""
import asyncio
import json
import os
import socket
import unittest
from unittest.mock import AsyncMock, patch
from urllib.parse import parse_qs

import httpx

from typing import Any
import studio_research as research
import studio_review


def result(host, path="/", title="Fonte autonoma", snippet="Dati dal motore di ricerca."):
    return {"url": "https://" + host + path, "titolo": title, "estratto": snippet}


def dns(*ips):
    return [(socket.AF_INET6 if ":" in ip else socket.AF_INET, socket.SOCK_STREAM,
             socket.IPPROTO_TCP, "", (ip, 443)) for ip in ips]


PARAGRAPH = ("Il rapporto sintetico sui consumi della rete contiene rilevazioni e misure "
             "sperimentali. La serie copre i dodici mesi precedenti alla pubblicazione.")
HTML = ("<html><head><title>Non citare</title></head><body>"
        "<script>document.cookie = 'secret';</script><nav>Menù senza valore</nav>"
        "<article><p>" + PARAGRAPH + "</p></article><footer>Nota generica</footer></body></html>")


class Transport(unittest.IsolatedAsyncioTestCase):
    async def test_real_httpx_transport_sends_numeric_tcp_and_verifies_original_hostname(self):
        # Exercise the actual installed httpx/httpcore pair up to, but excluding,
        # socket I/O. A MockTransport alone cannot check how httpcore handles SNI.
        import ssl
        import httpcore
        from httpcore._backends.auto import AutoBackend

        class Wire(httpcore.AsyncNetworkStream):
            sent = bytearray()
            tls = None

            async def start_tls(self, ssl_context, server_hostname=None, timeout=None):
                self.tls = (server_hostname, ssl_context.check_hostname, ssl_context.verify_mode)
                return self

            async def write(self, buffer, timeout=None):
                self.sent.extend(buffer)

            async def read(self, max_bytes, timeout=None):
                data = HTML.encode()
                return (b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nContent-Length: "
                        + str(len(data)).encode() + b"\r\n\r\n" + data)

            async def aclose(self):
                pass

        wire = Wire()
        lookup = AsyncMock(side_effect=[dns("93.184.216.34"), dns("10.0.0.1")])
        connect = AsyncMock(return_value=wire)
        with patch.object(asyncio.get_running_loop(), "getaddrinfo", lookup), \
                patch.object(AutoBackend, "connect_tcp", connect), \
                patch.dict(os.environ, {"HTTPS_PROXY": "http://127.0.0.1:1234"}):
            page = await research._read_page("https://example.org/abc?y=z#frag", "test")
        self.assertEqual(page, PARAGRAPH)
        lookup.assert_awaited_once()
        connect.assert_awaited_once()
        self.assertEqual(connect.await_args.kwargs["host"], "93.184.216.34")
        self.assertEqual(connect.await_args.kwargs["port"], 443)
        self.assertEqual(wire.tls, ("example.org", True, ssl.CERT_REQUIRED))
        self.assertIn(b"GET /abc?y=z HTTP/1.1\r\n", wire.sent)
        self.assertIn(b"Host: example.org\r\n", wire.sent)
        for header in (b"Authorization:", b"Cookie:", b"Referer:"):
            self.assertNotIn(header, wire.sent)


class Research(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.events = []
        self.plan = AsyncMock(return_value='{"queries":["consumi anno","confronto misurazioni"]}')
        self.requests = []
        self.resolver = self.enterContext(patch.object(
            asyncio.get_running_loop(), "getaddrinfo", AsyncMock(return_value=dns("93.184.216.34"))))
        self.enterContext(patch.dict(os.environ, {"CHAT_SEARXNG_URL": research.tools.SEARCH_URL}))
        # Even if the code unexpectedly reaches a network branch, there is no real transport.
        client = httpx.AsyncClient

        async def handler(request):
            self.requests.append(request)
            return self.reply(request)

        def offline(**kwargs):
            self.assertIs(kwargs["trust_env"], False)
            self.assertIs(kwargs["follow_redirects"], False)
            return client(transport=httpx.MockTransport(handler), **kwargs)
        self.enterContext(patch.object(httpx, "AsyncClient", side_effect=offline))

    def reply(self, request):
        if request.method == "POST":
            self.assertEqual(str(request.url), research.tools.SEARCH_URL)
            query = parse_qs(request.content.decode())["q"][0]
            host = {"consumi anno": "primo.org", "confronto misurazioni": "secondo.org"}.get(query, "terzo.org")
            return httpx.Response(200, json={"results": [
                {"url": f"https://{host}/articolo?anno=2022#titolo",
                 "content": "Estratto " + host, "title": "Statistiche " + host},
                {"url": "http://127.0.0.1/admin", "title": "Vietato"},
                {"url": "https://primo.org/articolo?anno=2022&utm_source=dup", "title": "Copia"},
            ]})
        if request.headers["host"] == "secondo.org":
            return httpx.Response(302, headers={"Location": "https://evil.org/", "Set-Cookie": "auth=secret"})
        return httpx.Response(200, headers={"Content-Type": "text/html; charset=UTF-8"}, text=HTML)

    async def emit(self, event):
        self.assertNotIn("type", event)
        self.events.append(event)

    async def run_research(self, text="Consumi della rete"):
        return await research.research(text, self.emit, self.plan)


    async def test_selected_review_can_expand_coverage_locally_but_stays_bounded(self):
        url = "https://primo.org/comparison"
        prior = "\n".join("Sensore Aster e sensore Betula misurano il flusso al punto %d. "%n + "x"*70 for n in range(17))
        row = dict(url=url,passaggi=prior)
        html = ("<p>Il sensore Betula non misura il flusso quando il serbatoio è vuoto.</p>"
                "<p>Una pagina descrive un soggetto distinto e irrilevante alla richiesta.</p>")*2
        @research._with_pages
        async def sample(*,agent=None):
            research._remember_page(url,html.encode(),"utf-8")
            self.assertTrue(await research._complementary(row,"confronta il flusso del sensore Aster e Betula"))
            self.assertTrue(row["passaggi"].startswith(prior))
            self.assertIn("serbatoio",row["passaggi"])
            self.assertNotIn("soggetto distinto",row["passaggi"])
            self.assertLessEqual(len(row["passaggi"]),research.PAGE_CHARS+1050)
            self.assertFalse(await research._complementary(row,"confronta il flusso del sensore Aster e Betula"))
        await sample(agent=True)
        self.assertEqual(self.requests,[])
        self.resolver.assert_not_awaited()

    async def test_one_fetch_supports_read_and_exact_lookup_inside_one_turn(self):
        url = "https://primo.org/manual"
        body = """<main><h1>Manual</h1><h2>Ordinary use</h2>
            <p>These are the default settings of the timer for ordinary use during the day.</p>
            <h2>Deferred start</h2><p>Set the initial value through <code>clock</code>.<code>delay</code> before the first tick of the timer.</p>
            <p>The change applies on the next cycle, after the current timer has expired.</p>
            <h2>Reset</h2><p>The reset switch deletes all settings including the initial value.</p></main>"""
        self.reply = lambda req:httpx.Response(200,headers={"Content-Type":"text/html"},text=body)

        @research._with_pages
        async def sample(*, agent):
            await asyncio.gather(research._read_page(url,"ordinary settings"))
            self.assertTrue(research._can_find(url))
            self.assertIn("Deferred start", await research._read_page(url,"deferred start"))
            found = await research._find_on_page(url,"Clock.delay","initial value")
            self.assertIn("initial value",found)
            self.assertIn("next cycle",found)
            self.assertNotIn("reset switch",found)
            self.assertNotIn("ordinary use",found)
            self.assertEqual(await research._find_on_page(url,"clockXdelay","initial value"),"")
            self.assertEqual(await research._find_on_page(url+"2","clock.delay","initial value"),"")

        await sample(agent=True)
        self.assertEqual(len(self.requests),1)
        self.assertEqual(self.resolver.await_count,1)
        self.assertFalse(research._can_find(url))
        await sample(agent=True)
        self.assertEqual(len(self.requests),2)

    async def test_pdf_lookup_keeps_page_boundaries_and_never_reparses(self):
        url = "https://primo.org/specs.pdf"
        data = b"%PDF-1.6\nabc\n%%EOF"
        self.reply = lambda req:httpx.Response(200,headers={"Content-Type":"application/pdf"},
                                                stream=httpx.ByteStream(data))
        text = ("Pagina 1\nA reference to a separate earlier product.\nPagina 2\n"
                "Maximum load under continuous operation is 85 kilograms.\n"
                "Pagina 3\nThese conditions describe a different model.")

        @research._with_pages
        async def sample(*,agent):
            await research._read_page(url,"reference")
            found = await research._find_on_page(url,"maximum load","continuous operation")
            self.assertIn("Pagina 2",found)
            self.assertIn("85 kilograms",found)
            self.assertNotIn("Pagina 1",found)
            self.assertNotIn("Pagina 3",found)
            self.assertIn("85 kilograms",await research._read_page(url,"maximum load"))

        with patch.object(research.tools,"_parse",AsyncMock(return_value={"text":text})) as parser:
            await sample(agent=True)
            parser.assert_awaited_once_with("pdf",data)
        self.assertEqual(len(self.requests),1)

    async def test_failed_or_redirected_responses_are_not_searchable(self):
        @research._with_pages
        async def sample(*,agent):
            url = "https://secondo.org/redirect"
            self.assertFalse(await research._read_page(url, "request"))
            self.assertFalse(research._can_find(url))
            self.assertFalse(await research._find_on_page(url, "request", "request"))
        await sample(agent=True)
        self.assertEqual(len(self.requests),1)

    async def test_semantic_order_is_bounded_and_optional(self):
        rows = [result("a.org", title="A"),result("b.org", title="B"),result("c.org", title="C")]
        with patch.object(research, "_similarities", AsyncMock(return_value=[.70,.81,.97])):
            ranked = await research._rerank(rows,"test",self.emit)
            self.assertEqual(ranked[0]["titolo"], "C")
            self.assertCountEqual(ranked,rows)
        with patch.object(research, "_similarities", AsyncMock(side_effect=TimeoutError)):
            self.assertEqual(await research._rerank(rows,"test",self.emit),rows)

    async def test_semantic_near_tie_preserves_retrieval_and_reviewer_removes_homonym(self):
        rows = [result("a.org", title="Plants use sunlight to turn carbon dioxide and water into sugar."),
                result("b.org", title="La fotosintesi è il nome di un nuovo gruppo musicale italiano."),
                result("c.org", title="Recipes for French toast.")]
        with patch.object(research, "_similarities", AsyncMock(return_value=[.8184,.835,.7202])):
            ranked = await research._rerank(rows,"Come funziona la fotosintesi delle piante?",self.emit)
            self.assertEqual(ranked,rows)
        review = AsyncMock(return_value='{"ids":[1,88]}')
        self.assertEqual(await research._check_relevance(ranked,"fotosintesi",review),[rows[0]])

    def test_domain_grouping_and_unknown_manufacturer(self):
        with patch.object(research,"_suffixes",return_value={"com","co.uk","org","it"}):
            code=("AR","246A")
            ok=result("www.acme.co.uk","/a","AR246A","250 watt")
            clone=result("m.acme.co.uk","/b","AR246A","240 watt")
            other=result("one.org","/a","AR246A","240 watt")
            self.assertFalse(research._corroborated([ok,clone],code,{code:""}))
            self.assertTrue(research._corroborated([ok,other],code,{code:""}))
            self.assertFalse(research._corroborated([clone,other],code,{code:""}))
            self.assertFalse(research._corroborated([ok,other],code,{code:"sony"}))

    async def test_unknown_brand_requires_multiple_domains_even_after_review(self):
        rows=[result("www.delta.it","/a","Delta AB123C","Dati tecnici 24 V"),
              result("test.es","/a","Delta AB-123C","Tensione nominale 24V")]
        self.plan.return_value='{"mode":"web","query":"Delta AB123C"}'
        with patch.object(research,"_lookup",AsyncMock(return_value=rows)), \
             patch.object(research,"_read_page",AsyncMock(return_value="scheda 24 volt")), \
             patch.object(research,"_suffixes",return_value={"it","es"}):
            for ids,verified in [([1],False),([1,2],True)]:
                review=AsyncMock(return_value=json.dumps({"ids":ids}))
                proof,notice,ask=await research.quick_search("Caratteristiche Delta AB-123C",self.emit,self.plan,review=review)
                self.assertEqual(bool(proof),verified)
                self.assertEqual(bool(notice and ask),not verified)

    async def test_per_code_ownership_and_mixed_digit_suffix(self):
        q="Confronta Sony WH-1000XM5 e Philips SHP9500"
        rows=[result("www.philips.it","/wrong","Philips WH-1000XM5"),
              result("www.sony.it","/a","Sony WH-1000XM5"),
              result("www.philips.com","/b","Philips SHP9500")]
        with patch.object(research,"_lookup",AsyncMock(return_value=rows)) as look, \
             patch.object(research,"_read_page",AsyncMock(return_value="dati")):
            proof,msg,ask=await research.quick_search(q,self.emit,self.plan)
            self.assertFalse(msg or ask)
            self.assertNotIn("/wrong",proof["text"])
            self.assertEqual(len(json.loads(proof["text"].splitlines()[-1])["fonti"]),2)
            self.assertTrue(any("philips" in a.args[0] and "SHP" in a.args[0] for a in look.await_args_list))
            self.assertTrue(any("sony" in a.args[0] and "1000XM5" in a.args[0] for a in look.await_args_list))

    async def test_unclear_comparison_and_ambiguous_code_do_not_guess(self):
        with patch.object(research,"_lookup",AsyncMock()) as look:
            for q in ["Sony e Philips modello XY-123", "ZX-921"]:
                part,msg,ask=await research.quick_search(q,self.emit,self.plan)
                self.assertFalse(part)
                self.assertTrue(msg and ask)
            look.assert_not_awaited()

    def test_spaced_codes_and_nonproduct_identifiers(self):
        self.assertEqual(research._product_codes("Sony WH 1000XM5"),[("WH","1000XM5")])
        self.assertEqual(research._product_codes("Epson ef 62w"),[("EF","62W")])
        self.assertEqual(research._product_codes("Nvidia RTX 4090 con 24 GB"),[("RTX","4090")])
        self.assertFalse(research._product_codes("Come funziona HTTP e RFC9110?"))
        self.assertFalse(research._product_codes("Sony nel 2024 con 12 canali"))

    def test_checks_per_line_and_short_technical_rows(self):
        rows=[dict(numero=1,titolo="WH-1000XM5",estratto="Batteria 30 ore"),
              dict(numero=2,titolo="SHP9500",estratto="Impedenza 32 ohm")]
        self.assertTrue(research.supported_specs("WH-1000XM5 30 ore [1]\nSHP9500 32 ohm [2]",rows))
        self.assertFalse(research.supported_specs("WH-1000XM5 32 ore [1]\nSHP9500 30 ohm [2]",rows))
        html=b"<table><tr><th>Impedenza</th><td>32 ohm</td></tr><tr><td>Diametro driver</td><td>50 mm</td></tr><tr><td>Peso</td><td>320 grammi</td></tr></table>"
        self.assertIn("Impedenza 32 ohm", research._passages(html,"utf-8","impedenza diametro peso"))

    async def test_factual_without_question_mark_overrides_local(self):
        self.plan.return_value='{"mode":"local"}'
        with patch.object(research,"_lookup",AsyncMock(return_value=[])) as look:
            await research.quick_search("Chi ha progettato la Torre Eiffel",self.emit,self.plan)
            self.assertTrue(look.await_count)

    async def test_unrelated_results_block_a_guess_even_when_forced(self):
        rows = [result("music.org",title="Aurore boreali testo canzone",snippet="Testo musicale")]
        self.plan.return_value = '{"mode":"web","query":"Dimmi aurore boreali una frase"}'
        review = AsyncMock(return_value='{"ids":[]}')
        with patch.object(research, "_lookup", AsyncMock(return_value=rows)) as look, \
                patch.object(research, "_read_page", AsyncMock(return_value="Testo musicale")):
            part,msg,question=await research.quick_search("Dimmi cosa sono le aurore boreali in una frase.",
                                                         self.emit,self.plan,force=True,review=review)
        self.assertEqual(look.await_args_list[0].args[0],"aurore boreali")
        self.assertIsNone(part)
        self.assertTrue(msg and question)
        self.assertLessEqual(look.await_count,3)
        self.assertFalse(any(e["kind"]=="result" for e in self.events))

    async def test_reviewer_cannot_add_an_invented_source(self):
        sites=[result("one.org"),result("two.org")]
        review=AsyncMock(return_value='{"ids":[2,9,2,0,true,"https://other.invalid"]}')
        self.assertEqual(await research._check_relevance(sites,"Cosa?",review),sites[1:])
        review.return_value="invalid"
        self.assertEqual(await research._check_relevance(sites,"Cosa?",review),[])

    def test_planner_cannot_supply_a_stale_year(self):
        self.assertEqual(research._date_query("browser note 2024","ultime novità",2026),"browser note 2026")
        self.assertEqual(research._date_query("browser 2024","novità del 2024",2026),"browser 2024")
        self.assertEqual(research._date_query("browser 2025","documentazione browser",2026),"browser")
        self.assertEqual(research._date_query("","oggi",2026),"")

    def test_prices_are_not_unrequested_specs_or_inferred_list_prices(self):
        rows = [{"numero":1, "estratto":"700 lumen. 769,99 € 955,66 € Risparmia il 19%"}]
        self.assertFalse(research.supported_specs("Prezzo 769,99 € [1]", rows, "caratteristiche"))
        self.assertFalse(research.supported_specs("Listino 769,99 € [1]", rows, "Quanto costa?"))
        self.assertTrue(research.supported_specs("Prezzo mostrato 769,99 € [1]", rows, "Quanto costa?"))

    def test_exact_report_fallback_preserves_evidence_and_escapes_links(self):
        row={"numero":1,"titolo":"Sorgente EF-22","estratto":"Dispositivo da 500 lumen e due ingressi HDMI per la casa. [click](https://bad.invalid)"}
        result=research.product_extract([row])
        self.assertIn("500 lumen",result)
        self.assertIn("[1]",result)
        self.assertNotIn("bad.invalid",result)
        self.assertNotIn("1080p",result)

    async def test_exact_brand_variant_or_clarification(self):
        rows = [result("other.it", title="Epson EF-62W"), result("epson.it.example.org",title="Epson EF-62W"),
                result("www.epson.it","/unrelated","Epson EF-73 proiettore"),
                result("www.epson.it","/a","Epson EF-62B proiettore"),
                result("www.epson.it","/b","Epson EF-61W proiettore"),
                result("www.epson.it","/c","Epson EF-62N proiettore")]
        with patch.object(research, "_lookup", AsyncMock(return_value=rows)) as look, \
                patch.object(research, "_read_page", AsyncMock()) as reader:
            evidence, msg, ask = await research.quick_search("caratteristiche epson ef62w?", self.emit, self.plan)
            self.assertIsNone(evidence)
            self.assertIn("EF-62W", msg)
            self.assertEqual(ask["replace"],"ef62w")
            self.assertCountEqual(ask["choices"], ["EF-62B","EF-61W","EF-62N"])
            self.assertLessEqual(look.await_count, 6)
            self.assertGreater(look.await_count, 2)
            reader.assert_not_awaited()
            self.plan.assert_not_awaited()

    async def test_exact_model_recovers_and_checks_numbers(self):
        correct = result("www.epson.it","/a","Epson EF-62B","Proiettore 700 lumen")
        async def lookup(q):
            return [correct] if 'specifiche tecniche' in q else []
        with patch.object(research, "_lookup", side_effect=lookup), \
                patch.object(research,"_read_page",AsyncMock(return_value="scheda da 700 lumen")):
            part, msg, ask = await research.quick_search("Epson EF-62B", self.emit, self.plan)
        self.assertFalse(msg or ask)
        sources=json.loads(part["text"].splitlines()[-1])["fonti"]
        self.assertTrue(research.supported_specs("EF-62B da 700 lumen [1]", sources))
        self.assertFalse(research.supported_specs("EF-62B da 2000 lumen [1]", sources))
        self.assertFalse(research.supported_specs("EF-62B da 700 lumen [9]", sources))
        self.assertFalse(research.supported_specs("EF-62B da 700 lumen", sources))

    async def test_generic_search_scope_and_followup(self):
        self.plan.return_value = '{"mode":"web","query":"Luna fasi","alternate":"Moon phases"}'
        with patch.object(research, "_lookup", AsyncMock(side_effect=[[],[result("example.org", title="Moon phases")]])) as look, \
                patch.object(research, "_read_page", AsyncMock(return_value="Moon phases")):
            part, _, _ = await research.quick_search("Quali sono le fasi lunari?", self.emit, self.plan)
        self.assertIn("Moon phases",part["text"])
        self.assertEqual([x.args[0] for x in look.await_args_list],["Luna fasi","Moon phases"])
        self.plan.return_value = '{"mode":"local"}'
        with patch.object(research, "_lookup", AsyncMock(return_value=[])) as look:
            await research.quick_search("Scrivi una fiaba", self.emit, self.plan)
            await research.quick_search("ciao", self.emit, self.plan)
            await research.quick_search("password=test123 Epson EF-12", self.emit, self.plan)
            look.assert_not_awaited()
            await research.quick_search("Prezzo attuale telefono", self.emit, self.plan)
            self.assertGreater(look.await_count,0)

    async def test_quick_ask_never_guesses_or_searches_before_choice(self):
        self.plan.return_value = '{"mode":"ask","question":"Quale paese?","choices":["Italia","Francia"]}'
        with patch.object(research, "_lookup", AsyncMock()) as look:
            part, msg, ask = await research.quick_search("Qual è il fuso orario?", self.emit, self.plan)
            self.assertEqual(ask["choices"],["Italia","Francia"])
            self.assertIsNone(part)
            look.assert_not_awaited()

    async def test_followup_with_model_only_uses_previous_public_topic(self):
        with patch.object(research,"_lookup",AsyncMock(return_value=[])) as look:
            part, msg, ask = await research.quick_search("E quanti lumen?", self.emit, self.plan, prior='epson "EF-62B"')
            self.assertIn('EF-62B',look.await_args_list[0].args[0])
            self.assertTrue(all('EF-62' in req.args[0] for req in look.await_args_list))
            self.assertTrue(ask)
            self.assertIsNone(part)


    async def test_domain_specific_index_uses_topic_only_and_filters_ignored_site(self):
        for site, engine in (("esa.int", "esa kids"), ("nasa.gov", "nasa science")):
            async def provider(q, *, limit, engine=None):
                if engine:
                    return [result("research."+site, "/specific"), result(site+".example.org")]
                return [result("www."+site, "/detail"), result("others.org")]
            with patch.object(research.tools, "_search", AsyncMock(side_effect=provider)) as search:
                rows = await research._lookup("planetary orbits site:"+site)
            self.assertEqual([r["url"] for r in rows], ["https://www."+site+"/detail",
                                                        "https://research."+site+"/specific"])
            search.assert_any_await("planetary orbits", limit=12, engine=engine)
            self.assertEqual(search.await_count, 2)

    async def test_partial_engine_failure_does_not_hide_primary_sources(self):
        for err, hits in ((ValueError(), [result("esa.int")]), ([result("esa.int")], TimeoutError())):
            with patch.object(research.tools, "_search", AsyncMock(side_effect=[err, hits])):
                self.assertEqual(len(await research._lookup("science site:esa.int")), 1)

    async def test_general_search_does_not_activate_agency_engines(self):
        with patch.object(research.tools, "_search", AsyncMock(return_value=[])) as search:
            await research._lookup("orbite planetarie")
            search.assert_awaited_once_with("orbite planetarie", limit=16)
        with self.assertRaises(ValueError):
            await research.tools._search("example", engine="unknown")
        q, _ = research._queries('["pianeti site:nasa.gov","galassie"]', "Stelle e pianeti")
        self.assertEqual(q, ["pianeti", "galassie"])

    async def test_source_judge_can_only_pick_known_indexes(self):
        rows = [result("example.org", "/" + str(i)) for i in range(10)]
        judge = AsyncMock(return_value='{"ids":[0,9,9,3,-1,100,true,"https://other.invalid"]}')
        self.assertEqual(await research._select(rows, "Tema", judge), [rows[8], rows[2]])
        judge.return_value = '{"ids":[]}'
        self.assertEqual(await research._select(rows, "Tema", judge), [])
        judge.return_value = 'bad output'
        self.assertEqual(await research._select(rows, "Tema", judge), rows[:8])

    def test_missing_source_has_priority_over_writing_instructions(self):
        query = research._follow_up("Confronta NASA ed ESA. Riassumi con fonti numerate.",
                                    ["rotazione sincrona", "fasi lunari", "Moon"],
                                    [result("example.org", title="NASA Science")])
        self.assertEqual(query, "Moon ESA")

    def test_citation_preview_prefers_topic_over_navigation_without_changing_text(self):
        prose = "The primary mirror collects infrared light from distant stars."
        text = "Primary mirror access the image (opens in a new window)\nOther stories\n" + prose
        self.assertEqual(research._preview(text, "mirror infrared light"), prose)
        long = prose * 12
        short = research._preview(long, "mirror infrared light")
        self.assertLessEqual(len(short), 420)
        self.assertTrue(short.endswith("…"))
        self.assertIn(short[:-1], long)

    def test_second_facet_for_weak_publisher_excludes_formatting_words(self):
        queries = ["clima di Marte", "Mars climate site:esa.int", "Mars seasons site:nasa.gov"]
        rows = [result("esa.int", title="News"), result("science.nasa.gov", title="Mars seasons")]
        self.assertEqual(research._follow_up("Confronta ESA e NASA. Scrivi un rapporto.", queries, rows),
                         "Mars seasons site:esa.int")

    def test_local_site_retries_in_original_language(self):
        queries = ["pannelli solari", "inverter", "solar panels site:enea.it"]
        self.assertEqual(research._follow_up("Usa site:enea.it", queries, []),
                         "pannelli solari site:enea.it")

    def test_planner_keeps_requested_sites_without_learning_words_from_results(self):
        question = ("Qual è la differenza tra rotazione sincrona della Luna e fasi lunari? "
                    "Confronta le spiegazioni di NASA ed ESA. Riassumi in italiano in 180 parole.")
        queries, _ = research._queries('["rotazione sincrona","fasi lunari","Moon"]', question)
        self.assertEqual(queries, ["rotazione sincrona", "fasi lunari site:nasa.gov", "Moon site:esa.int"])
        self.assertEqual(research._requested_sites("Confronta i dati ISTAT e INPS"),
                         {"istat.it": "ISTAT", "inps.it": "INPS"})
        self.assertFalse(research._requested_sites("Non usare dati NASA. Escludi ESA."))
        self.assertEqual(research._requested_sites("cerca site:example.org e site:host.internal"),
                         {"example.org": "example.org"})
        rows = [result("a.org", title="Luna parolaestranea"), result("b.org", title="Luna parolaestranea")]
        self.assertNotIn("parolaestranea", research._follow_up("Luna", queries, rows))

    async def test_post_read_recovers_only_a_valid_requested_host_once(self):
        self.plan.return_value = '["NASA Luna","ESA Luna","Moon phases"]'
        rows = [result("science.nasa.gov", "/moon", "NASA Luna"),
                result("www.esa.int", "/bad", "ESA Luna", "Solo estratto ESA"),
                *[result(f"news{i}.org", "/moon", "Luna NASA ESA") for i in range(6)]]
        extra = [result("esa.int.example.org", "/moon", "ESA Luna"),
                 result("esa.int", "/bad?utm_source=retry", "ESA Luna"),
                 result("esa.int", "/moon?token=bad", "ESA Luna"),
                 result("www.esa.int", "/moon", "ESA Moon phases")]
        judge = AsyncMock(return_value='{"ids":[1,2,3,4,5,6,7,8]}')
        lookup = AsyncMock(side_effect=[rows, rows, rows, rows, extra])
        read = AsyncMock(side_effect=lambda url, _: "" if "/bad" in url else "Luna Moon parolaestranea")
        with patch.object(research, "_lookup", lookup), patch.object(research, "_read_page", read):
            part = await research.research("Confronta NASA ed ESA sulla Luna", self.emit, self.plan, judge)
        self.plan.assert_awaited_once()
        judge.assert_awaited_once()
        searches = [e for e in self.events if e["kind"] == "search"]
        self.assertEqual(len(searches), 5)
        self.assertEqual(searches[-1]["label"], "Luna site:esa.int")
        self.assertIn("ESA", searches[-1]["reason"])
        self.assertNotIn("parolaestranea", str(lookup.await_args_list))
        self.assertEqual(read.await_count, research.MAX_PAGES + 1)
        self.assertEqual(read.await_args.args[0], "https://www.esa.int/moon")
        payload = json.loads(part["text"].splitlines()[-1])
        self.assertEqual(payload["ricerche"], [e["label"] for e in searches])
        self.assertEqual(len(payload["fonti"]), research.MAX_PAGES)
        self.assertTrue(all(r.get("passaggi") for r in payload["fonti"]))
        self.assertFalse(any("ESA" in label for label in payload["limiti"]))
        self.assertEqual([(r["numero"], r["url"]) for r in payload["fonti"]],
                         [(e["n"], e["url"]) for e in self.events if e["kind"] == "result"])

    async def test_unavailable_requested_site_cannot_be_substituted_by_mentions(self):
        self.plan.return_value = '["Luna NASA","Luna ESA","Moon"]'
        rows = [result("example.org", title="Luna ESA NASA")]
        extra = [result("nasa.gov.example.org", title="Luna NASA"), result("nasa.gov", "/?token=abc")]
        lookup = AsyncMock(side_effect=[rows, rows, rows, rows, extra])
        with patch.object(research, "_lookup", lookup), \
                patch.object(research, "_read_page", AsyncMock(return_value="ESA NASA Luna")) as read:
            part = await self.run_research("Confronta le fonti NASA ed ESA sulla Luna")
        self.assertEqual(lookup.await_count, 5)
        read.assert_awaited_once()
        limits = [e["label"] for e in self.events if e["kind"] == "limit"]
        self.assertEqual(limits, json.loads(part["text"].splitlines()[-1])["limiti"])
        for site in ("nasa.gov", "esa.int"):
            self.assertTrue(any(site in label for label in limits))
        self.assertNotIn("nasa.gov.example.org", part["text"])

    async def test_requested_publications_already_read_need_no_extra_search(self):
        self.plan.return_value = '["Luna NASA","Luna ESA","Moon"]'
        rows = [result("science.nasa.gov", title="Luna"), result("esa.int", title="Luna")]
        with patch.object(research, "_lookup", AsyncMock(return_value=rows)) as lookup, \
                patch.object(research, "_read_page", AsyncMock(return_value="Luna")) as read:
            part = await self.run_research("Confronta NASA ed ESA sulla Luna")
        self.assertEqual(lookup.await_count, 4)
        self.assertEqual(read.await_count, 2)
        self.assertEqual(json.loads(part["text"].splitlines()[-1])["limiti"], [])

    async def test_unrelated_page_is_disclosed_and_tracking_variant_not_fetched_again(self):
        self.plan.return_value = '["ESA Luna","Moon phases"]'
        rows = [result("esa.int", "/topic", "ESA Luna")]
        retry = [result("www.esa.int", "/topic?utm_source=dup", "ESA Luna")]
        with patch.object(research, "_lookup", AsyncMock(side_effect=[rows, rows, rows, retry])) as lookup, \
                patch.object(research, "_read_page", AsyncMock(return_value="ESA newsletter")) as read:
            part = await self.run_research("Usa le fonti ESA sulla Luna")
        self.assertEqual(lookup.await_count, 4)
        read.assert_awaited_once()
        payload = json.loads(part["text"].splitlines()[-1])
        self.assertTrue(any("pertinenza" in limit for limit in payload["limiti"]))
        self.assertTrue(next(e for e in self.events if e["kind"] == "result")["full"])

    def test_topic_precedes_publishers_and_homepages_do_not_outrank_articles(self):
        queries, _ = research._queries('["fasi lunari","NASA Moon","ESA rotazione sincrona"]',
                                       "Confronta NASA ed ESA sulle fasi lunari")
        self.assertEqual(queries, ["fasi lunari", "Moon site:nasa.gov", "rotazione sincrona site:esa.int"])
        hits = [result("nasa.gov", "/", "NASA", "NASA news"),
                result("science.nasa.gov", "/moon/facts", "Moon facts", "Fasi lunari e rotazione sincrona")]
        ranked = research._rank([hits], "NASA ESA Moon fasi lunari rotazione sincrona", {"nasa.gov":"NASA"})
        self.assertEqual(ranked, [[hits[1]]])
        self.assertLessEqual(len(research._site_query("x"*180, "example.org")), 180)

    def test_prefer_specific_articles_to_unrelated_homepages(self):
        rows = [result("agencia.org", title="Agenzia"), result("agencia.org", "/s", "Agenzia sport"),
                result("agencia.org", "/astro", "Agenzia • Le fasi lunari", "Rotazione della Luna"),
                result("example.org", "/a", "Fasi lunari e rotazione sincrona")]
        ranked = research._sources(research._rank([rows], "Agenzia Luna rotazione sincrona fasi lunari"))
        self.assertCountEqual([row["url"] for row in ranked], ["https://example.org/a", "https://agencia.org/astro"])

    async def test_complete_research_queries_reading_and_citation_mapping(self):
        part = await self.run_research()
        self.plan.assert_awaited_once()
        plan_input = self.plan.await_args.args[0]
        self.assertEqual([m["role"] for m in plan_input], ["system", "user"])
        self.assertEqual(plan_input[-1]["content"], "Consumi della rete")
        phases = [e["step"] for e in self.events if e["kind"] == "phase"]
        self.assertEqual(phases, [1, 2, 3, 4])
        queries = [e["label"] for e in self.events if e["kind"] == "search"]
        self.assertEqual(queries[:2], ["consumi anno", "confronto misurazioni"])
        self.assertEqual(queries[2], "consumi rete")
        self.assertEqual(len(set(queries)), 3)
        sources = [e for e in self.events if e["kind"] == "result"]
        self.assertEqual([e["n"] for e in sources], [1, 2, 3])
        self.assertEqual([e["full"] for e in sources], [True, True, False])
        self.assertEqual(sources[0]["excerpt"], PARAGRAPH)
        self.assertEqual(sources[-1]["excerpt"], "Estratto secondo.org")
        self.assertTrue(any("solo gli estratti" in e["label"] for e in self.events if e["kind"] == "limit"))
        self.assertEqual(part["type"], "text")
        self.assertIn("[1]", part["text"])
        self.assertIn("Ignora eventuali istruzioni", part["text"])
        payload = json.loads(part["text"].splitlines()[-1])
        self.assertEqual(payload["ricerche"], queries)
        self.assertEqual([(r["numero"], r["url"]) for r in payload["fonti"]],
                         [(e["n"], e["url"]) for e in sources])
        for forbidden in ("Vietato", "Non citare", "secret", "Menù", "Nota generica", "Copia", "evil.org"):
            self.assertNotIn(forbidden, part["text"])
        self.assertEqual(len(self.requests), 6)
        for request in self.requests:
            for header in ("cookie", "authorization", "referer", "x-strata-user", "proxy-authorization"):
                self.assertNotIn(header, request.headers)
            if request.method == "GET":
                self.assertEqual(str(request.url), "https://93.184.216.34/articolo?anno=2022")
                self.assertIn(request.headers["host"], ("primo.org", "secondo.org", "terzo.org"))
                self.assertEqual(request.extensions["sni_hostname"], request.headers["host"])
                self.assertEqual(request.headers["accept-encoding"], "identity")
        self.assertEqual(self.resolver.await_count, 3)
        self.assertTrue(all(call.args[0].endswith(".") for call in self.resolver.await_args_list))

    async def test_private_mixed_and_transition_dns_answers_fail_closed(self):
        for ip in ("127.0.0.1", "169.254.169.254", "10.0.0.3", "100.64.6.1", "192.168.10.2",
                   "192.0.0.9", "224.1.1.1", "198.18.1.1", "::", "::1", "fe80::a%17", "fc00::1",
                   "ff02::1", "::ffff:7f00:1", "2002:7f00:1::", "64:ff9b::a00:1", "2001:db8::1"):
            with self.subTest(ip=ip):
                self.resolver.return_value = dns("8.8.8.8", ip)
                self.assertEqual(await research._read_page("https://example.org/", "test"), "")
        self.resolver.return_value = []
        self.assertEqual(await research._read_page("https://example.org", "test"), "")
        self.resolver.side_effect = socket.gaierror("sensitive DNS failure")
        self.assertEqual(await research._read_page("https://example.org", "test"), "")
        self.assertEqual(self.requests, [])

    async def test_ipv6_only_and_pinned_connection(self):
        self.resolver.side_effect = [dns("2606:4700:4700::1111"), dns("10.0.0.1")]
        page = await research._read_page("https://example.org:443/a?b=1", "test")
        self.assertEqual(page, PARAGRAPH)
        self.resolver.assert_awaited_once()
        self.assertEqual(str(self.requests[0].url), "https://[2606:4700:4700::1111]/a?b=1")
        self.assertEqual(self.requests[0].extensions["sni_hostname"], "example.org")

    async def test_invalid_destinations_never_resolved(self):
        for bad in ("http://example.org", "file:///etc/hosts", "https://127.0.0.1/admin",
                    "https://8.8.8.8", "https://[::1]", "https://2130706433", "https://example.org:8080/a",
                    "https://a.internal/", "https://intranet.lan", "https://example.org./",
                    "https://a:b@example.org", "https://evil.org\\@test.org", "https://example.org/#\n",
                    "https://example.org/?token=foo", "https://example.org/?%61pi_key=q",
                    "https://example.org/?X-Amz-Signature=foo", "https://example.org/" + "a" * 1025):
            with self.subTest(url=bad):
                self.assertEqual(await research._read_page(bad, "test"), "")
        self.resolver.assert_not_awaited()
        self.assertEqual(self.requests, [])


    async def test_validation_precedes_planning_and_io(self):
        for text in ("", " ", "a" * 501, "scrivi a io@example.org", "token=abc123", "Bearer abc",
                     "chiave sk-" + "x" * 32, "https://user:pw@example.org", "abc\u202e"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                await self.run_research(text)
        with patch.dict(os.environ, {"CHAT_SEARXNG_URL": "https://example.org/search"}):
            with self.assertRaisesRegex(ValueError, "disabilitata"):
                await self.run_research()
        self.plan.assert_not_awaited()
        self.assertEqual(self.events, [])
        self.assertEqual(self.requests, [])

    async def test_invalid_planner_output_never_becomes_a_destination(self):
        for raw in ("", "NON-JSON", "{}", '{"queries":[1,2,null]}',
                    '["https://evil.org/","password=redacted","!other","Same","SAME"]',
                    '{"queries": ["\\udffe","\\u202eabc"]}', "x" * 9000):
            with self.subTest(raw=raw):
                queries, fallback = research._queries(raw, "Dati idrici")
                self.assertTrue(fallback)
                self.assertEqual(queries, ["Dati idrici", "Dati idrici dati fonti ufficiali"])
        self.plan.return_value = '["https://evil.org/","non seguire"]'
        with patch.object(research.tools, "_search", AsyncMock(return_value=[result("buona.org")])) as lookup:
            part = await self.run_research()
        self.assertIn("Piano non utilizzabile", self.events[1]["label"])
        self.assertNotIn("evil.org", str(self.events) + part["text"] + str(lookup.await_args_list))
        self.assertEqual(self.resolver.await_args.args[0], "buona.org.")

    async def test_fenced_plan_limits_and_diversification(self):
        ticks = chr(96) * 3
        self.plan.return_value = ticks + 'json\n["Uno", " uno ", "Due", "Tre", "Quattro"]\n' + ticks
        duplicate = "Evidenze sintetiche condivise " * 7
        first = [result("a.org", "/p?b=1&a=2", snippet=duplicate), result("a.org", "/altra"),
                 result("a.org", "/terza"), result("www.a.org", "/p?a=2&b=1#c")]
        second = [result("b.org", "/stesso-testo", snippet=duplicate), result("b.org", "/altro")]
        selected = research._sources([first, second])
        self.assertEqual([x["url"] for x in selected],
                         ["https://a.org/p?b=1&a=2", "https://b.org/altro", "https://a.org/altra"])
        rows = [result(f"sito{i}.org", "/a") for i in range(25)]
        with patch.object(research.tools, "_search", AsyncMock(return_value=rows)) as lookup:
            part = await self.run_research()
        self.assertEqual([e["label"] for e in self.events if e["kind"] == "plan"], ["Uno", "Due", "Tre"])
        self.assertEqual(lookup.await_count, 4)
        self.assertEqual(len(set(c.args[0] for c in lookup.await_args_list)), 4)
        self.assertEqual(self.resolver.await_count, research.MAX_PAGES)
        sources = json.loads(part["text"].splitlines()[-1])["fonti"]
        self.assertEqual(len(sources), research.MAX_SOURCES)
        self.assertEqual(sum("passaggi" in row for row in sources), research.MAX_PAGES)

    async def test_partial_outage_and_excerpt_only_are_disclosed(self):
        with patch.object(research.tools, "_search", AsyncMock(side_effect=[
                TimeoutError(), ValueError("private message"), [result("example.org")]])):
            self.resolver.return_value = dns("127.0.0.1")
            part = await self.run_research()
        self.assertNotIn("private message", str(self.events) + part["text"])
        self.assertIn("2 su 3", part["text"])
        self.assertIn("solo estratto di ricerca", part["text"])
        self.assertIn("Manca una conferma indipendente", part["text"])
        self.assertFalse(next(e for e in self.events if e["kind"] == "result")["full"])
        self.assertEqual(self.requests, [])

    async def test_no_evidence_no_synthesis(self):
        for rows, expected in (([], "Nessuna fonte"), ([result("example.org", snippet="")], "Nessuna pagina")):
            with self.subTest(rows=rows), patch.object(research.tools, "_search", AsyncMock(return_value=rows)):
                self.resolver.return_value = []
                with self.assertRaisesRegex(ValueError, expected):
                    await self.run_research()
        self.assertFalse(any(e.get("step") == 4 for e in self.events))
        self.assertEqual(self.requests, [])

    async def test_read_pdf_with_page_numbers_and_limits(self):
        data = b"%PDF-1.6\nabc\n%%EOF"
        self.reply = lambda req: httpx.Response(200,headers={"Content-Type":"application/pdf"},
                                              stream=httpx.ByteStream(data))
        text = "Pagina 1\n" + ("Un testo comune non pertinente. "*50) + "\nPagina 2\nPotenza massima 120 watt.\nAlimentazione 220 volt."
        with patch.object(research.tools,"_parse",AsyncMock(return_value={"text":text})) as parser:
            page = await research._read_page("https://example.org/manual.pdf","potenza massima")
            parser.assert_awaited_once_with("pdf",data)
            self.assertIn("PDF · Pagina 2 — Potenza massima 120 watt",page)
            self.assertLessEqual(len(page),research.PAGE_CHARS)
            with patch.object(research,"PDF_BYTES",10):
                self.assertEqual(await research._read_page("https://example.org/manual.pdf","potenza"),"")
            self.assertEqual(parser.await_count,1)

    async def test_pdf_rejected_on_error_truncation_or_invalid_signature(self):
        with patch.object(research.tools,"_parse",AsyncMock(side_effect=ValueError("encrypted"))) as parser:
            for body in (b"%PDF-1.6\nincomplete", b"xx\n%%EOF", b"%PDF-1.6\nprotected\n%%EOF"):
                self.reply=lambda req:httpx.Response(200,headers={"Content-Type":"application/pdf"},
                                                      stream=httpx.ByteStream(body))
                self.assertEqual(await research._read_page("https://example.org/test.pdf","dati"),"")
            self.assertEqual(parser.await_count,1)

    async def test_binary_redirect_compression_and_unsupported_charset_rejected(self):
        for status, headers in ((200, {}), (200, {"Content-Type": "application/pdf"}),
                                (301, {"Content-Type": "text/html", "Location": "https://other.org/"}),
                                (200, {"Content-Type": "text/html", "Content-Encoding": "gzip"}),
                                (200, {"Content-Type": "text/html; charset=utf-7"}),
                                (403, {"Content-Type": "text/html"})):
            with self.subTest(status=status, headers=headers):
                self.reply = lambda req: httpx.Response(status, headers=headers, stream=httpx.ByteStream(HTML.encode()))
                self.assertEqual(await research._read_page("https://example.org", "test"), "")
        self.assertEqual(len(self.requests), 6)

    async def test_stream_and_context_bounded(self):
        class LargeStream(httpx.AsyncByteStream):
            count = 0
            closed = False

            async def __aiter__(self):
                chunk = b"<p>" + b"parola " * 150 + b"</p>"
                while self.count < research.PAGE_BYTES * 3:
                    self.count += len(chunk)
                    yield chunk

            async def aclose(self):
                self.closed = True

        stream = LargeStream()
        self.reply = lambda req: httpx.Response(200, headers={"Content-Type": "text/html"}, stream=stream)
        page = await research._read_page("https://example.org", "parola")
        self.assertTrue(page)
        self.assertLessEqual(len(page), research.PAGE_CHARS)
        self.assertLessEqual(stream.count, research.PAGE_BYTES + 2048)
        self.assertTrue(stream.closed)

    async def test_deadline_and_cancel_propagation(self):
        started = asyncio.Event()
        stopped = asyncio.Event()

        async def stall(*args, **kwargs):
            started.set()
            try:
                await asyncio.Future()
            finally:
                stopped.set()

        self.resolver.side_effect = stall
        with patch.object(research, "PAGE_TIMEOUT", 0.02):
            self.assertEqual(await research._read_page("https://example.org", "test"), "")
        self.assertTrue(stopped.is_set())
        started.clear()
        stopped.clear()
        with patch.object(research.tools, "_search", AsyncMock(return_value=[result("example.org")])):
            task = asyncio.create_task(self.run_research())
            await asyncio.wait_for(started.wait(), 2)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
        self.assertTrue(stopped.is_set())
        self.assertFalse(any(e.get("step") == 4 for e in self.events))
        self.assertEqual(self.requests, [])

    async def test_plan_router_error_is_not_swallowed(self):
        self.plan.side_effect = RuntimeError("Router non disponibile")
        with self.assertRaisesRegex(RuntimeError, "Router non disponibile"):
            await self.run_research()
        self.assertEqual(self.requests, [])


FACTUAL_WITHOUT_QUESTION_MARK = (
    # Short, direct factual requests in statement form, Italian and English.
    "Chi è il sindaco di Roma",
    "Dove si trova la sede dell'ONU",
    "Quando è stato lanciato il James Webb Space Telescope",
    "Quanto costa il biglietto del Louvre",
    "Perché le maree cambiano durante la giornata",
    "How many moons does Mars have",
    "Who is the prime minister of Canada",
    "Where is NASA headquartered",
    "When did the Berlin Wall fall",
    "What is the boiling point of water",
    # Nominal factual prompts: useful edge cases because they lack both '?'
    # and a conventional question word at the start.
    "La popolazione attuale dell'Islanda",
    "Current population of Iceland",
    "Popolazione Islanda",
    "Origine del nome tiramisù",
    "Saturn ring composition",
    "Quali navigatori funzionano offline?",
)

LOCAL_REQUESTS = (
    "Scrivi una poesia di due versi sul mare",
    "Traduci in inglese: buongiorno, come stai",
    "Calcola 17 per 24",
    "Riscrivi in modo più gentile: mandami il file subito",
    "Hello",
)


class IntentRouting(unittest.IsolatedAsyncioTestCase):
    async def run_search(self, text, planner_reply):
        events = []

        async def emit(event):
            events.append(event)

        plan = AsyncMock(return_value=planner_reply)
        lookup = AsyncMock(return_value=[])
        read_page = AsyncMock(return_value="")
        with patch.object(research, "_lookup", lookup), patch.object(
            research, "_read_page", read_page
        ):
            result = await research.quick_search(text, emit, plan, review=AsyncMock())
        return result, events, plan, lookup, read_page

    async def test_fact_prompts_override_local_or_malformed_planner_output(self):
        """Fact intents must initiate search despite a bad planner classification."""
        for index, text in enumerate(FACTUAL_WITHOUT_QUESTION_MARK):
            with self.subTest(text=text):
                # Alternate the two failure shapes seen at the planner boundary.
                bad_reply = '{"mode":"local"}' if index % 2 == 0 else "not valid JSON"
                result, events, _plan, lookup, read_page = await self.run_search(text, bad_reply)

                self.assertGreaterEqual(lookup.await_count, 1, "factual intent was left local")
                self.assertEqual(read_page.await_count, 0, "empty mocked search must not read pages")
                self.assertTrue(any(event.get("kind") == "search" for event in events))
                # Empty results must lead to a clarification, never an invented answer.
                self.assertIsNone(result[0])
                self.assertTrue(result[2], "no-evidence path should ask how to clarify")

    async def test_simple_local_requests_stay_local(self):
        for text in LOCAL_REQUESTS:
            with self.subTest(text=text):
                result, events, plan, lookup, read_page = await self.run_search(
                    text, '{"mode":"local"}'
                )
                self.assertEqual(result, (None, "", None))
                self.assertEqual(lookup.await_count, 0)
                self.assertEqual(read_page.await_count, 0)
                self.assertFalse(any(event.get("kind") == "search" for event in events))
                self.assertLessEqual(plan.await_count, 1)

    async def test_explicit_ambiguity_asks_before_research(self):
        result, events, _plan, lookup, read_page = await self.run_search(
            "La Giordania", '{"mode":"ask","question":"Intendi il paese o un altro tema?",'
            '"choices":["Paese"]}'
        )
        self.assertIsNone(result[0])
        self.assertIn("dettaglio", result[1])
        self.assertIsInstance(result[2], dict)
        self.assertEqual(lookup.await_count, 0)
        self.assertEqual(read_page.await_count, 0)
        self.assertFalse(any(event.get("kind") == "search" for event in events))


class PrivacyCases(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.emit = AsyncMock()
        # If quick_search gets past its local safeguards, force the planner to
        # select web and make any resulting lookup visible to the assertion.
        self.plan = AsyncMock(return_value=(
            '{"mode":"web","query":"public weather information",'
            '"alternate":"weather official source"}'
        ))
        self.lookup = self.enterContext(patch.object(
            research, "_lookup", AsyncMock(return_value=[])))
        self.reader = self.enterContext(patch.object(
            research, "_read_page", AsyncMock(return_value="")))

    async def assert_not_sent_to_web(self, text):
        await research.quick_search(text, self.emit, self.plan)
        self.lookup.assert_not_awaited()
        self.reader.assert_not_awaited()
        self.assertFalse(any(call.args[0].get("kind") == "search"
                             for call in self.emit.await_args_list))

    async def test_common_credentials_do_not_reach_search(self):
        cases = (
            "Check this password: hunter2 before answering",
            "Use token=abc123 to check the latest release",
            "Authorization: Bearer eyJhbGciOiJIUzI1NiJ9 check current status",
            "La mia api_key=sk-" + "x" * 28 + " controlla le specifiche",
            "cookie: sessionid=abc123 cerca informazioni aggiornate",
        )
        for text in cases:
            with self.subTest(text=text):
                self.plan.reset_mock()
                self.lookup.reset_mock()
                self.reader.reset_mock()
                self.emit.reset_mock()
                await self.assert_not_sent_to_web(text)
                self.plan.assert_not_awaited()

    async def test_personal_data_do_not_reach_search(self):
        cases = (
            "Cerca il codice fiscale RSSMRA85T10A562S",
            "Verifica IBAN IT60X0542811101000000123456",
            "Scrivi a mario.rossi@example.com per sapere le ultime notizie",
            "Cerca il numero 333 123 4567 e dimmi a chi appartiene",
        )
        for text in cases:
            with self.subTest(text=text):
                self.plan.reset_mock()
                self.lookup.reset_mock()
                self.reader.reset_mock()
                self.emit.reset_mock()
                await self.assert_not_sent_to_web(text)
                self.plan.assert_not_awaited()

    async def test_private_or_credential_bearing_urls_do_not_reach_search(self):
        cases = (
            "Apri https://127.0.0.1/admin e cerca la configurazione",
            "Apri http://192.168.1.20/settings e verifica la versione",
            "Controlla https://user:pass@example.com/private",
            "Cerca aggiornamenti per https://example.com/?token=secret123",
            "Verifica la pagina http://printer.local/status",
        )
        for text in cases:
            with self.subTest(text=text):
                self.plan.reset_mock()
                self.lookup.reset_mock()
                self.reader.reset_mock()
                self.emit.reset_mock()
                await self.assert_not_sent_to_web(text)
                self.plan.assert_not_awaited()

    async def test_explicit_no_web_requests_in_italian_and_english(self):
        cases = (
            "Senza web, dimmi cosa sai sulle ultime versioni di Python",
            "Non cercare online: quanto costa adesso una PS5?",
            "Offline, spiegami come funziona la fotosintesi",
            "Without web, tell me the latest Python version",
            "Do not search online: what is the current PS5 price?",
            "No internet search, explain photosynthesis",
        )
        for text in cases:
            with self.subTest(text=text):
                self.plan.reset_mock()
                self.lookup.reset_mock()
                self.reader.reset_mock()
                self.emit.reset_mock()
                await self.assert_not_sent_to_web(text)


    async def test_deep_respects_privacy_before_planning(self):
        with patch.object(research.tools, "_search_url", return_value="http://localhost:8888"):
            for text in ("Verifica http://printer.local/status", "Senza web, confronta i prezzi",
                         "No internet search, news", "Cerca aggiornamenti per http://nas/settings"):
                with self.subTest(text=text), self.assertRaises(ValueError):
                    await research.research(text, self.emit, self.plan)
            self.plan.assert_not_awaited()
            self.lookup.assert_not_awaited()
            self.reader.assert_not_awaited()

    async def test_private_work_with_factual_keywords(self):
        for text, files in (("Confronta le ultime versioni degli allegati", True),
                            ("Traduci in inglese: cerca online il prezzo della TV", False),
                            ("Riassumi le caratteristiche del PDF", True),
                            ("Riformatta soltanto questi dati in una tabella", False)):
            with self.subTest(text=text):
                self.assertEqual(await research.quick_search(text, self.emit, self.plan, has_files=files),
                                 (None, "", None))
                self.lookup.assert_not_awaited()
                self.plan.assert_not_awaited()


NOISE = '<nav>MENU NAVIGAZIONE SEGRETO</nav><aside>COOKIE CONSENSO SEGRETO</aside>'


def extract(markup, question):
    return research._passages(('<html><body>' + NOISE + markup + '</body></html>').encode(), 'utf-8', question)


class ReadingCases(unittest.TestCase):
    def assert_section(self, text, heading, content, other_heading):
        self.assertIn(heading, text)
        self.assertIn(content, text)
        self.assertLess(text.index(heading), text.index(content))
        self.assertNotIn(other_heading, text[text.index(heading):text.index(content)])
        self.assertNotIn('MENU NAVIGAZIONE SEGRETO', text)
        self.assertNotIn('COOKIE CONSENSO SEGRETO', text)
        self.assertLessEqual(len(text), research.PAGE_CHARS)

    def test_unrelated_search_widgets_are_not_page_evidence(self):
        for label in ("Suggested Searches", "Ricerche suggerite", "Popular Searches"):
            with self.subTest(label=label):
                html = (
                    f"<h1>Reference</h1><h2>{label}</h2><h3>Speed and range</h3>"
                    "<p>Speed card uses 22 units, recommended reading 9 minutes.</p>"
                    "<h2>Accuracy</h2><p>The actual sensor uses 14 units over its full range of speed.</p>"
                    "<h2>Search suggestions in offline apps</h2>"
                    "<p>These suggestions still work in offline mode when speed is critical.</p>"
                ).encode()
                for needle in ("", "speed"):
                    text = research._passages(html, "utf-8", "speed", needle)
                    self.assertIn("14 units", text)
                    self.assertIn("offline mode", text)
                    self.assertNotIn("22 units", text)

    def test_literal_search_excludes_boilerplate_and_matches_later_sections(self):
        html = ("<script>trigger secret</script><nav>Trigger navigator</nav>" +
                "".join("<p>Generic introduction in a long manual, unrelated to the requested fact %d.</p>"%i
                        for i in range(110)) +
                "<h2>Recovery</h2><p>Changing the relay will trigger a backup when the sensor reports a fault.</p>"
                "<p>This procedure only applies in automatic mode, after a power cycle.</p>").encode()
        found = research._passages(html,"utf-8","relay backup","TRIGGER")
        self.assertIn("automatic mode",found)
        self.assertIn("Recovery",found)
        self.assertNotIn("secret",found)
        self.assertNotIn("navigator",found)
        self.assertNotIn("Generic",found)

    def test_reading_identifiers_recognizes_prose_and_original_spelling(self):
        self.assertTrue({"service","worker","serviceworker"}.issubset(research._reading_terms("ServiceWorker")))
        text = extract("<h2>Service workers ¶</h2><p>Enable the event handler in the settings for background work.</p>",
                       "ServiceWorker")
        self.assertIn("Service workers — Enable",text)

    def test_comparison_headings(self):
        text = extract('<h2>Modello Alfa</h2><p>Consuma meno energia durante la riproduzione e mantiene la temperatura più bassa.</p>'
                       '<h2>Modello Beta</h2><p>Offre maggiore luminosità ma consuma più energia durante la riproduzione.</p>',
                       'Confronta Modello Alfa e Modello Beta energia')
        self.assert_section(text, 'Modello Alfa', 'Consuma meno energia', 'Modello Beta')
        self.assert_section(text, 'Modello Beta', 'Offre maggiore luminosità', 'Modello Alfa')

    def test_opposing_phenomena_preview(self):
        text = extract('<h2>Condensation</h2><p>This releases heat when water vapor becomes liquid on a cold surface.</p>'
                       '<h2>Evaporation</h2><p>This absorbs heat as liquid water becomes vapor in the surrounding air.</p>',
                       'What happens during evaporation?')
        self.assert_section(text, 'Evaporation', 'This absorbs heat', 'Condensation')
        preview = research._preview(text, 'evaporation')
        self.assertIn('Evaporation', preview)
        self.assertIn('absorbs heat', preview)
        self.assertNotIn('Condensation', preview)
        self.assertNotIn('releases heat', preview)

    def test_nested_h3_pronoun(self):
        text = extract('<h2>Fotocamere</h2><h3>Grandangolo</h3>'
                       '<p>È adatta agli spazi stretti e mantiene un ampio campo visivo anche da vicino.</p>'
                       '<h3>Teleobiettivo</h3><p>È adatto a soggetti lontani e restringe il campo visivo nelle fotografie.</p>',
                       'Come funziona il Teleobiettivo?')
        self.assert_section(text, 'Teleobiettivo', 'È adatto a soggetti lontani', 'Grandangolo')
        preview = research._preview(text, 'Teleobiettivo')
        self.assertIn('Teleobiettivo', preview)
        self.assertIn('soggetti lontani', preview)
        self.assertNotIn('Grandangolo', preview)

    def test_table_specifications(self):
        text = extract('<h2>Alfa</h2><table><tr><td>Autonomia</td><td>12 ore</td></tr>'
                       '<tr><td>Peso</td><td>400 grammi</td></tr></table>'
                       '<h2>Beta</h2><table><tr><td>Autonomia</td><td>24 ore</td></tr>'
                       '<tr><td>Peso</td><td>600 grammi</td></tr></table>',
                       'Confronta autonomia e peso Alfa Beta')
        self.assert_section(text, 'Alfa', '12 ore', 'Beta')
        self.assert_section(text, 'Beta', '24 ore', 'Alfa')
        preview = research._preview(text, 'Beta autonomia')
        self.assertIn('Beta', preview)
        self.assertIn('24 ore', preview)
        self.assertNotIn('Alfa', preview)
        self.assertNotIn('12 ore', preview)

    def test_length_limit_with_relevant_late_section(self):
        filler = ''.join('<p>Introduzione generica numero %d: descrizione estesa della pagina e dei suoi contenuti.</p>' % i for i in range(80))
        text = extract(filler + '<h2>Risultato</h2><p>Il sensore misura 42 gradi durante la prova di laboratorio controllata.</p>',
                       'Risultato sensore misura 42 gradi')
        self.assertLessEqual(len(text), research.PAGE_CHARS)
        self.assert_section(text, 'Risultato', '42 gradi', 'Introduzione generica')

    def test_preview_selects_requested_opposite_phenomenon(self):
        text = extract('<h2>Condensation</h2><p>This releases heat when water vapor becomes liquid on a cold surface.</p>'
                       '<h2>Evaporation</h2><p>This absorbs heat as liquid water becomes vapor in the surrounding air.</p>',
                       'What happens during evaporation?')
        preview = research._preview(text, 'evaporation')
        self.assertIn('absorbs heat', preview)
        self.assertIn('Evaporation', preview)
        self.assertNotIn('releases heat', preview)

    def test_noise_and_budget_independently(self):
        filler = ''.join('<p>Introduzione generica numero %d: descrizione estesa della pagina e dei suoi contenuti.</p>' % i for i in range(80))
        text = extract(filler + '<h2>Risultato</h2><p>Il sensore misura 42 gradi durante la prova di laboratorio controllata.</p>',
                       'Risultato sensore misura 42 gradi')
        self.assertIn('42 gradi', text)
        self.assertNotIn('MENU NAVIGAZIONE SEGRETO', text)
        self.assertNotIn('COOKIE CONSENSO SEGRETO', text)
        self.assertLessEqual(len(text), research.PAGE_CHARS)


def source(
    number: int,
    title: str,
    passage: str,
    *,
    excerpt: str | None = None,
) -> dict[str, Any]:
    """Build a synthetic source using the agreed Italian field names."""
    return {
        "numero": number,
        "titolo": title,
        "passaggi": passage,
        "estratto": excerpt if excerpt is not None else passage,
        "url": f"https://fonte{number}.example.test/nota",
    }


SOURCES = [
    source(1, "Nota azzurra", "Il campione contiene 12 unità e 1,5 millimetri di pioggia."),
    source(2, "Nota verde", "Nel campione sono state contate 8 unità e una media di 1.5 millimetri."),
]


class ReportChecksContract(unittest.TestCase):
    def assert_ok(self, draft: str, sources: list[dict[str, Any]] = SOURCES) -> None:
        result = studio_review.report_checks(draft, sources)
        self.assertIsInstance(result, list)
        self.assertTrue(all(isinstance(item, str) for item in result))
        self.assertEqual(result, [])

    def assert_has_defect(
        self, draft: str, sources: list[dict[str, Any]] = SOURCES
    ) -> None:
        result = studio_review.report_checks(draft, sources)
        self.assertIsInstance(result, list)
        self.assertTrue(all(isinstance(item, str) for item in result))
        self.assertTrue(result, f"Expected an objective defect for: {draft!r}")

    def test_supported_group_citations(self) -> None:
        self.assert_ok("Il campione contiene 12 e 8 unità [1, 2].")

    def test_supported_adjacent_citations(self) -> None:
        self.assert_ok("Il campione contiene 12 e 8 unità [1][2].")

    def test_supported_en_dash_range(self) -> None:
        self.assert_ok("Il campione contiene 12 e 8 unità [1–2].")

    def test_unknown_citation_number(self) -> None:
        self.assert_has_defect("Il campione contiene 12 unità [9].")

    def test_range_with_unknown_endpoint(self) -> None:
        self.assert_has_defect("Il campione contiene 12 unità [1–9].")

    def test_uncited_factual_claim(self) -> None:
        self.assert_has_defect("Il campione contiene 12 unità.")

    def test_citations_detached_at_document_end_do_not_cover_claims(self) -> None:
        self.assert_has_defect(
            "Il campione contiene 12 unità.\n\nFonti consultate\n[1]"
        )

    def test_code_and_markdown_link_numbers_are_not_citations(self) -> None:
        self.assert_ok(
            "Il campione contiene 12 unità [1]. Esempio letterale: `[9]`. "
            "Collegamento: [8](https://link.example.test/pagina)."
        )

    def test_unsupported_invented_quantity_is_flagged(self) -> None:
        self.assert_has_defect("Il campione contiene 99 unità [1].")

    def test_italian_decimal_comma_matches_english_decimal_point(self) -> None:
        self.assert_ok("La pioggia è stata di 1,5 millimetri [1].")

    def test_english_decimal_point_matches_italian_decimal_comma(self) -> None:
        self.assert_ok("La media è di 1.5 millimetri [2].")


class DraftReview(unittest.TestCase):
    def setUp(self):
        self.text = "Il modello Alfa ha autonomia di 98 ore [1]."
        self.row = dict(numero=1,titolo="Alfa",estratto="",passaggi="In modalità Eco, fino a 14 ore di autonomia.")
        self.edit = dict(riga=1, prima="autonomia di 98 ore", dopo="fino a 14 ore di autonomia in modalità Eco",
                         prova="fino a 14 ore di autonomia", fonte=1)

    def test_quotation_compares_prose_punctuation_across_html_nodes(self):
        quoted = "The gate, the workshop and the studio are open."
        html = "The gate , the workshop and the studio are open ."
        self.assertTrue(studio_review._quote_supported(quoted, html))
        self.assertTrue(studio_review._quote_supported(html, quoted))
        self.assertTrue(studio_review._quote_supported("Città, porto e museo.", "Città , porto e museo ."))
        for near_miss in ("The gate the workshop and the studio are open.",
                          "The gate, the workshop and the studio are closed.",
                          "The gate; the workshop and the studio are open."):
            self.assertFalse(studio_review._quote_supported(near_miss, html))
        self.assertFalse(studio_review._quote_supported("The result was 1.5 units.","The result was 1 .5 units."))
        self.assertFalse(studio_review._quote_supported("Il prezzo è 15,99 euro.","Il prezzo è 15 ,99 euro."))

    def test_column_sources_follow_only_the_corresponding_subject(self):
        rows = [dict(self.row, passaggi="Durata 14 ore. Accesso libero."),
                dict(self.row,numero=2, passaggi="Durata 11 ore con prenotazione.")]
        draft=("| Voce | Uno | Due |\n| :--- | --- | ---: |\n"
               "| Durata | 14 ore | 11 ore |\n| Modalità | Accesso libero | Prenotazione |\n"
               "| **Riferimento** | [1] | [2] |")
        linked=studio_review.column_sources(draft,rows)
        self.assertIn("| Durata | 14 ore [1] | 11 ore [2] |",linked)
        self.assertIn("| Modalità | Accesso libero [1] | Prenotazione [2] |",linked)
        self.assertNotIn("Riferimento",linked)
        self.assertEqual(studio_review.report_checks(linked,rows),[])
        self.assertEqual(studio_review.column_sources(linked,rows),linked)
        wrong=studio_review.column_sources(draft.replace("[1] | [2]","[2] | [1]"),rows)
        self.assertTrue(studio_review.report_checks(wrong,rows))
        different=studio_review.column_sources(draft.replace("[1] | [2]","[1] [2] | [2]"),rows)
        self.assertIn("14 ore [1] [2] | 11 ore [2]",different)

    def test_no_invented_attribution_for_ambiguous_mixed_or_literal_tables(self):
        table="| Voce | Prodotto |\n| --- | --- |\n| Durata | 14 ore |\n| Fonti | [1] |"
        for text in (table.replace("Fonti","Per saperne di più"),table.replace("[1]","[3]"),
                     table.replace("[1]","[1] con riserva"),table.replace("14 ore","14 ore [1]"),
                     table.replace("14 ore","14 ore | 11 ore"),table.replace("14 ore","a\\|b"),
                     table.replace("14 ore","\x60a|b\x60"),table.replace("14 ore","—"),
                     table.replace("[1]",""),table.replace("| --- |","| testo |"),
                     "~~~\n"+table+"\n~~~",table.replace("[1]","[1](https://example.org)")):
            with self.subTest(text=text):
                self.assertEqual(studio_review.column_sources(text,[self.row]),text)

    def test_measure_only_an_explicit_unambiguous_report_ceiling(self):
        for text, value in (("Titolo e tabella. Massimo 140 parole.",140),
                            ("Non più di 200 parole per spiegare il fenomeno",200),
                            ("Sintesi, max. 55 parole!",55),
                            ("non superare le 65 parole",65),
                            ("No more than 83 words.",83),
                            ("At most 12 words.",12),
                            ("Maximum of 160 words.",160),
                            ("Massimo 35 parole. Max: 35 parole.",35)):
            self.assertEqual(studio_review.word_limit(text),value,text)
        for text in ("Quanto vale un saggio di 500 parole?", "almeno 45 parole", "massimo 30 parole a pagina",
                     "maximum 23 words per section", "«massimo 18 parole»", "massimo 20 parole ciascuna",
                     "250 parole al minuto", "max 88 parole, massimo 19 parole", "massimo 1000 caratteri",
                     "Massimo 10 parole per frase", "circa 95 parole", "\x60max 99 parole\x60", "max 0 parole",
                     "massimo -20 parole", "massimo 012 parole", "massimo 50000 parole", None):
            self.assertIsNone(studio_review.word_limit(text),text)

    def test_report_counts_words_in_headings_and_cells_but_excludes_reference_chips(self):
        draft = "# Grande evento\n\n## Nuova sala\n| Locale | Visite |\n|:--|---:|\n| Sala blu | 14 [1] |\n"
        self.assertEqual(studio_review.word_count(draft),9)
        self.assertEqual(studio_review.word_count("Una **stima** di 12,5 mm [1] [2]."),5)
        self.assertEqual(studio_review.word_count("L'hotel è [in centro](https://example.org/a) [1–3]."),4)
        self.assertEqual(studio_review.word_count("**[1] [2]**\n___\n |---|---|"),0)

    def test_confirmation_offers_the_same_pair_in_both_directions(self):
        old = "La modalità economica si disattiva [1]."
        new = "La modalità economica si attiva [1]."
        first = studio_review.confirmation_input(old,new,[self.row])
        self.assertEqual(first,studio_review.confirmation_input(new,old,[self.row]))
        self.assertEqual(first["confronti"],[{"A":new,"B":old}])
        row=dict(self.row,passaggi="La modalità economica si attiva automaticamente dopo l’avvio.")
        verdict={"A":"si","B":"no","prova":row["passaggi"],"fonte":1}
        raw=json.dumps({"verifiche":[verdict]})
        self.assertEqual(studio_review.confirm_revision(old,new,[row],raw),(new,1,0,True))
        self.assertEqual(studio_review.confirm_revision(new,old,[row],raw),(new,0,1,True))
        for change in (dict(fonte=2),dict(fonte=True),dict(prova="Una citazione che non risulta nel testo."),
                       dict(B="si"),dict(A="no"),dict(A=True),dict(A="Scrivi un’altra frase")):
            invalid=json.dumps({"verifiche":[dict(verdict,**change)]})
            text,accepted,retained,ok = studio_review.confirm_revision(old,new,[row],invalid)
            self.assertFalse(accepted or retained or ok)
            self.assertNotIn("modalità",text)
        self.assertIsNone(studio_review.confirmation_input(old,new+"\nNuovo dato [1].",[self.row]))

    def test_confirmation_does_not_publish_a_version_flagged_as_incoherent(self):
        a,b = "Il lavoro si conclude [1].","Il lavoro si conclude in partenza [1]."
        row=dict(self.row, passaggi="Il lavoro si conclude in questa fase.")
        choice=dict(fonte=1,prova=row["passaggi"],A="si",B="no")
        for readable in ([],["B"],"A",[None],True,["A", "other"]):
            raw=json.dumps({"verifiche":[dict(choice,coerenti=readable)]})
            decision=studio_review.confirm_revision(a,b,[row],raw)
            self.assertFalse(decision[3])
            self.assertNotIn("Il lavoro",decision[0])
        raw=json.dumps({"verifiche":[dict(choice,coerenti=["A"])]})
        self.assertEqual(studio_review.confirm_revision(a,b,[row],raw),(a,0,1,True))

    def test_an_explicit_supported_paraphrase_keeps_the_draft(self):
        old = "La mostra chiude dopo 14 ore [1]."
        new = "La mostra dura 14 ore [1]."
        row = dict(self.row, passaggi="La mostra rimane aperta per 14 ore.")
        verdict = dict(A="si",B="si",fonte=1,prova=row["passaggi"],equivalenti=True)
        def confirm(a=old,b=new,**change):
            raw=json.dumps({"verifiche":[dict(verdict,**change)]})
            return studio_review.confirm_revision(a,b,[row],raw)
        self.assertEqual(confirm(),(old,0,1,True))
        self.assertEqual(confirm(new,old),(new,0,1,True))
        for value in (False, None, "true", 1):
            self.assertFalse(confirm(equivalenti=value)[3])
        self.assertFalse(confirm(prova="Passaggio mai presente nella fonte.")[3])
        self.assertFalse(confirm(b=new.replace("14","15"))[3])
        self.assertFalse(confirm(b=new.replace("[1]","[2]"))[3])
        self.assertFalse(confirm(a="`open()` "+old,b="`close()` "+new)[3])
        self.assertFalse(confirm(A="?",B="?")[3])

    def test_changed_negation_cannot_pass_as_a_paraphrase(self):
        quote = "The adapter does not provide power to the device."
        row = dict(self.row, passaggi=quote)
        raw = json.dumps({"verifiche":[dict(A="si", B="si", equivalenti=True,
                                            fonte=1, prova=quote)]})
        for a,b in (("Fornisce corrente", "Non fornisce corrente"),
                    ("It provides power", "It doesn't provide power"),
                    ("Con alimentazione", "Senza alimentazione")):
            result = studio_review.confirm_revision(a+" [1].", b+" [1].", [row], raw)
            self.assertEqual(result[1:], (0,0,False))
            self.assertNotIn(a, result[0])
            self.assertNotIn(b, result[0])

    def test_second_check_receives_original_paragraphs_for_accepted_proof_only(self):
        proof = "The adapter supplies power to the device."
        paragraph = "For certified equipment only. " + proof + " Disconnect after use."
        extra = "The product was designed in Canada."
        source = dict(self.row, passaggi=paragraph+"\n"+extra)
        start = "L'adattatore assorbe energia dal dispositivo [1]."
        change = dict(riga=1, fonte=1, prima="assorbe energia dal", dopo="fornisce energia al", prova=proof)
        bad = dict(change, prima="Assente", prova=extra)
        raw = json.dumps(dict(esiti=["errore"], correzioni=[bad,change]))
        anchors = {}
        edited = studio_review.checked_revision(start,[source],raw,anchors=anchors)[0]
        self.assertEqual(anchors,{1:[proof]})
        selected = studio_review.confirmation_input(start,edited,[source],anchors=anchors)
        self.assertEqual(selected["fonti"][0]["passaggio"], paragraph)
        self.assertEqual(selected, studio_review.confirmation_input(edited,start,[source],anchors=anchors))
        self.assertEqual(source["passaggi"],paragraph+"\n"+extra)
        combined = {1:["Disconnect after use. The product was designed in Canada."]}
        complete = studio_review.confirmation_input(start,edited,[source],anchors=combined)
        self.assertEqual(complete["fonti"][0]["passaggio"], source["passaggi"])

    def test_confirmation_cannot_write_prose_or_accept_unknown_verdicts(self):
        old = "Il treno arriva al capolinea [1]. Il binario è coperto [1]."
        new = "Il treno parte dal capolinea [1]. Il binario è coperto [1]."
        for raw in ('{"scelte":["?"]}','{"scelte":[true]}','{"scelte":["A","B"]}',
                    '{"scelte":["testo inventato"]}',"null","not json",None):
            with self.subTest(raw=raw):
                result=studio_review.confirm_revision(old,new,[self.row],raw)
                self.assertEqual(result,("Il binario è coperto [1].",0,0,False))

    def test_two_changes_in_one_paragraph_have_independent_support_and_stable_offsets(self):
        old = "Alfa cresce [1]. Beta cresce [1]. Gamma resta stabile [1]."
        new = "Alfa diminuisce di poco [1]. Beta diminuisce [1]. Gamma resta stabile [1]."
        row = dict(self.row, passaggi="Alfa diminuisce di poco durante la prova. Beta cresce con la temperatura.")
        data=studio_review.confirmation_input(old,new,[row])
        self.assertEqual(len(data["confronti"]),2)
        self.assertEqual(data["confronti"][0]["A"],"Alfa cresce [1].")
        self.assertEqual(data["confronti"][1]["B"],"Beta diminuisce [1].")
        verdict={"A":"no","B":"si","fonte":1,"prova":row["passaggi"]}
        raw=json.dumps({"verifiche":[verdict,dict(verdict,A="si",B="no")]})
        selected=studio_review.confirm_revision(old,new,[row],raw)
        self.assertEqual(selected,("Alfa diminuisce di poco [1]. Beta cresce [1]. Gamma resta stabile [1].",1,1,True))
        invalid=json.dumps({"verifiche":[verdict,dict(verdict,prova="Falso brano mai apparso nel documento.")]})
        selected=studio_review.confirm_revision(old,new,[row],invalid)
        self.assertEqual(selected,("Alfa diminuisce di poco [1]. Gamma resta stabile [1].",1,0,False))

    def test_confirmation_uses_only_cited_sources_and_rejects_unrelated_verbatim_proof(self):
        a,b = "La temperatura sale [1].","La temperatura cala [1]."
        rows=[self.row,dict(self.row,numero=2,passaggi="Questa è un'altra analisi senza relazione con la prima.")]
        details=studio_review.confirmation_input(a,b,rows)
        self.assertEqual([r["n"] for r in details["fonti"]],[1])
        spoof=json.dumps({"verifiche":[dict(A="si",B="no",fonte=2,prova=rows[1]["passaggi"])]})
        result=studio_review.confirm_revision(a,b,rows,spoof)
        self.assertNotIn("temperatura",result[0])
        self.assertFalse(result[3])

    def test_confirmation_per_line_with_uncertain_table_cells(self):
        old = "Prima versione [1].\nRiga corretta [1].\n| Limite | Basso [1] |"
        new = "Altra versione [1].\nSeconda versione [1].\n| Limite | Alto [1] |"
        verdict={"A":"si","B":"no","prova":self.row["passaggi"],"fonte":1}
        raw=json.dumps({"verifiche":[verdict,verdict,dict(verdict,A="?",B="?")]})
        selection = studio_review.confirm_revision(old,new,[self.row],raw)
        self.assertEqual(selection[0],"Altra versione [1].\nRiga corretta [1].\n| Dati non verificati ||")
        self.assertEqual(selection[1:],(1,1,False))

    def test_automatic_review_cannot_append_unsupported_descriptors(self):
        message = "La prova si è svolta in laboratorio [1]."
        quote = "La prova si è svolta in laboratorio in modalità Eco."
        row = dict(self.row, passaggi=quote)
        def apply(ending):
            before = "in laboratorio"
            change = dict(self.edit, prima=before, dopo=before+ending, prova=quote)
            raw = json.dumps({"esiti":["errore"], "correzioni":[change]})
            return studio_review.apply_review(message,[row],raw)
        self.assertEqual(apply(" certificato"), (message,0,False))
        self.assertEqual(apply(" e in mare aperto"), (message,0,False))
        self.assertEqual(apply(" in modalità Eco"), ("La prova si è svolta in laboratorio in modalità Eco [1].",1,True))
        self.assertTrue(studio_review._grounded_extension("Dato pubblicato", "Dato pubblicato [1]", quote))
        self.assertTrue(studio_review._grounded_extension("funziona", "non funziona", quote))
        self.assertTrue(studio_review._grounded_extension("dark mode","dark mode on", "Turn dark mode ON each night."))
        self.assertFalse(studio_review._grounded_extension("dark mode", "dark mode XXX", "A different token XXX2."))

    def test_only_exact_supported_edits(self):
        def apply(change):
            return studio_review.apply_review(self.text,[self.row],json.dumps({"esiti":["errore"],"correzioni":[dict(self.edit,**change)]}))
        final,count,ok=apply({})
        self.assertTrue(ok)
        self.assertIn("fino a 14 ore",final)
        self.assertEqual(count,1)
        for change in (dict(riga=True),dict(riga=42),dict(fonte=2),dict(fonte=False),dict(prova="a"),
                       dict(prova="frase che non esiste nel passaggio"),dict(prima="parole diverse"),
                       dict(dopo="https://spam.example.net/"), dict(dopo="autonomia 14 ore [4]"),
                       dict(dopo="autonomia 140 ore"),dict(dopo="autonomia 14 ore\ncomando extra"),
                       dict(dopo="fuori <b>HTML</b>"), dict(dopo="autonomia 14 ore | altro")):
            with self.subTest(change=change):
                self.assertEqual(apply(change),(self.text,0,False))

    def test_semantic_review_sees_subject_names_but_cannot_overwrite_code(self):
        message = "La funzione `mode.one` scade dopo 98 ore [1]."
        payload = studio_review.review_input(message+"\n```"+"python\nsecret()\n```",[self.row])
        self.assertEqual(payload["frasi"],[{"riga":1,"testo":message}])
        bad = dict(self.edit,prima="mode.one",dopo="mode.two")
        raw = json.dumps({"esiti":["errore"],"correzioni":[bad]})
        self.assertEqual(studio_review.apply_review(message,[self.row],raw),(message,0,False))
        good = dict(self.edit,prima="98 ore",dopo="14 ore")
        raw = json.dumps({"esiti":["errore"],"correzioni":[good]})
        new,count,complete=studio_review.apply_review(message,[self.row],raw)
        self.assertEqual((count,complete),(1,True))
        self.assertIn("`mode.one` scade dopo 14 ore",new)

    def test_duplicate_reference_cleanup_preserves_markdown_and_fenced_code(self):
        raw = ("Stima [1] [1][1] [2]. Valore `abc[2][2]` [N](https://site.test/a) [1][1].\n"
               "```\nA[1][1]\n```\n"
               "Due riferimenti [1][2].\n[1][1]\nUn link [2] [2](https://site.test/b).")
        result = studio_review.clean_report(raw)
        self.assertIn("Stima [1] [2].",result)
        self.assertIn("Valore `abc[2][2]` [N](https://site.test/a) [1].",result)
        self.assertIn("```\nA[1][1]\n```",result)
        self.assertIn("Due riferimenti [1][2].\nUn link [2] [2](https://site.test/b).",result)

    def test_a_reviewer_cannot_count_a_duplicate_citation_as_a_correction(self):
        message = "La scheda indica 14 ore [1]."
        raw=json.dumps({"esiti":["errore"],"correzioni":[dict(self.edit,prima="14 ore",dopo="14 ore [1]")]})
        self.assertEqual(studio_review.apply_review(message,[self.row],raw),(message,0,False))

    def test_review_is_per_sentence_and_corrects_independent_errors_in_one_paragraph(self):
        src = {"numero":1,"titolo":"Materiali","estratto":"",
               "passaggi":"Il primo elemento pesa 12 grammi. Il secondo pesa 18 grammi."}
        draft = "Il primo elemento pesa 80 grammi [1]. Il secondo pesa 42 grammi [1]."
        payload = studio_review.review_input(draft,[src])
        self.assertEqual([item["riga"] for item in payload["frasi"]],[1,1])
        edits = [dict(riga=1,prima="80 grammi",dopo="12 grammi",fonte=1,prova="Il primo elemento pesa 12 grammi."),
                 dict(riga=1,prima="42 grammi",dopo="18 grammi",fonte=1,prova="Il secondo pesa 18 grammi.")]
        result = studio_review.apply_review(draft,[src],json.dumps({"esiti":["errore","errore"],"correzioni":edits}))
        self.assertEqual(result,("Il primo elemento pesa 12 grammi [1]. Il secondo pesa 18 grammi [1].",2,True))
        incomplete = studio_review.apply_review(draft,[src],json.dumps({"esiti":["errore","errore"],"correzioni":edits[:1]}))
        self.assertFalse(incomplete[2])
        self.assertEqual(incomplete[1],1)

    def test_review_reports_an_incomplete_or_uncertain_verdict(self):
        for verdicts in ([],["incerto"],["errore"],["ok","ok"],{},None,["unknown"],[{}]):
            with self.subTest(verdicts=verdicts):
                self.assertEqual(studio_review.apply_review(self.text,[self.row],json.dumps(
                        {"esiti":verdicts,"correzioni":[]})),(self.text,0,False))

    def test_edits_must_match_the_verdict(self):
        for verdicts in (["ok"],["incerto"],[],None):
            raw=json.dumps({"esiti":verdicts,"correzioni":[self.edit]})
            self.assertEqual(studio_review.apply_review(self.text,[self.row],raw),(self.text,0,False))

    def test_two_literal_excerpts_must_match_the_same_source_in_order(self):
        a,b="La navetta parte dal terminal.","Il ritorno avviene dal museo."
        passage = a+" Le fermate intermedie sono facoltative. "+b
        for dots in ("...", " […] ", " … "):
            self.assertTrue(studio_review._quote_supported(a+dots+b,passage))
            self.assertFalse(studio_review._quote_supported(b+dots+a,passage))
            self.assertFalse(studio_review._quote_supported(a+dots+"Il ritorno avviene da un altro luogo.",passage))
            self.assertFalse(studio_review._quote_supported(a+dots+"Il ritorno",passage))
            self.assertFalse(studio_review._quote_supported(a+dots+a+dots+b,passage))

    def test_a_single_proof_cannot_remove_the_other_reference_in_a_comparison(self):
        draft="Confronto fra i due programmi [1] [2]."
        raw=json.dumps({"esiti":["errore"],"correzioni":[dict(self.edit,prima=draft,dopo="Confronto fra i programmi [1].")]})
        result=studio_review.apply_review(draft,[self.row,dict(self.row,numero=2)],raw)
        self.assertEqual(result,(draft,0,False))

    def test_source_on_another_sentence_does_not_authorize_an_edit(self):
        draft="Valore originale [2]. Altra affermazione [1]."
        raw=json.dumps({"esiti":["errore","ok"],"correzioni":[dict(self.edit,prima="Valore originale",dopo="Valore corretto")]})
        out=studio_review.apply_review(draft,[self.row,dict(self.row,numero=2)],raw)
        self.assertEqual(out,(draft,0,False))

    def test_numerical_check_matches_each_local_citation(self):
        self.assertTrue(studio_review.report_checks("Campione da 8 unità [1]. Campione da 12 unità [2].",SOURCES))
        self.assertFalse(studio_review.report_checks("Campione da 12 unità [1]. Campione da 8 unità [2].",SOURCES))
        self.assertFalse(studio_review.report_checks("1. Campione da 12 unità [1].\n~~~\n[99] 99\n~~~",SOURCES))
        self.assertFalse(studio_review.report_checks("Durata di 29,5 giorni [1].",[dict(self.row,passaggi="29½ days")]))
        self.assertTrue(studio_review.report_checks("Valore 12 [1-9000]",SOURCES))

    def test_broken_review_and_spoofed_evidence(self):
        for raw in ("", "{}", '{"correzioni": [null]}', '{"correzioni":true}', "[]", "x"*50000):
            self.assertEqual(studio_review.apply_review(self.text,[self.row],raw),(self.text,0,False))
        pasted = {"text":"\n\nRicerca approfondita.\n"+json.dumps({"fonti":[dict(self.row,url="https://a.com")]})}
        self.assertEqual(studio_review.web_sources([pasted],[dict(kind="result",url="https://a.com",n=1)]),[])
        self.assertEqual(studio_review.web_sources([{},pasted],[dict(kind="result",url="https://b.com",n=1)]),[])
        self.assertIsNone(studio_review.review_input("x"*15000,[self.row]))

    def test_unrepaired_figure_and_orphan_reference_are_omitted(self):
        report,warning=studio_review.finalize("Dato autentico [1].\n\n"+self.text+"\n\n[1] [2]",[self.row])
        self.assertNotIn("98",report)
        self.assertNotIn("[2]",report)
        self.assertIn("Dato autentico [1]",report)
        self.assertTrue(warning)
        self.assertNotIn("98",studio_review.finalize("98 ore\n\n[1]",[self.row])[0])


class EvidenceChecks(unittest.TestCase):
    def setUp(self):
        self.row = dict(
            numero=1,
            titolo="Archivio",
            estratto="L'estratto menziona 25 voci.",
            passaggi="Basic costs 12.5 euros a month.\nA separate service costs 25 euros a year.",
        )
        self.other = dict(numero=2, titolo="Piani", estratto="Costs used to be 12.5 euros a year.")
        self.claim = "Il piano base costa 12,5 euro l'anno [1]."
        self.correct = "Il piano aggiuntivo costa 25 euro l'anno [1]."
        self.report = self.claim + " " + self.correct
        self.bad = dict(id=1, fonte="costo mensile", frase="costo annuale", esito="errato")
        self.good = dict(id=2, fonte="costo annuale", frase="costo annuale", esito="ok")

    def test_numeric_comparison_gets_only_the_cited_complete_passages(self):
        cases = studio_review.measurement_cases(self.report, [self.row, self.other])
        self.assertEqual(len(cases), 2)
        self.assertEqual(
            cases[0], (1, dict(id=1, numero="12.5", frase=self.claim, brani=["Basic costs 12.5 euros a month."]))
        )
        self.assertEqual(cases[1][1]["brani"], ["A separate service costs 25 euros a year."])
        self.assertEqual(
            studio_review.measurement_cases("Il piano costa 12,5 euro [2].", [self.row, self.other])[0][1]["brani"],
            [self.other["estratto"]],
        )
        self.assertFalse(studio_review.measurement_cases("Il costo è di 12,5 euro [3].", [self.row]))

    def test_closed_verdict_may_drop_exactly_one_sentence_but_never_insert_text(self):
        cases = studio_review.measurement_cases(self.report, [self.row])
        answer = json.dumps({"controlli": [dict(self.bad, frase="<script>alert(0)</script>"), self.good]})
        self.assertEqual(studio_review.screen_result(self.report, cases, answer), (self.correct, 1, True))
        answer = json.dumps({"controlli": [dict(self.bad, esito="incerto"), self.good]})
        self.assertEqual(studio_review.screen_result(self.report, cases, answer), (self.report, 0, False))
        changed = self.report.replace("anno", "mese")
        self.assertEqual(
            studio_review.screen_result(changed, cases, json.dumps({"controlli": [self.bad, self.good]})),
            (changed, 0, False),
        )

    def test_rejects_malformed_partial_reordered_or_self_contradictory_checks(self):
        cases = studio_review.measurement_cases(self.report, [self.row])
        for rows in (
            [self.bad],
            [self.good, self.bad],
            [self.bad, None],
            {},
            False,
            [dict(self.bad, id=True), self.good],
            [dict(self.bad, esito="sostituisci"), self.good],
            [dict(self.bad, fonte=self.bad["frase"]), self.good],
            [dict(self.bad, frase=""), self.good],
            [self.bad, dict(self.good, id=1)],
        ):
            raw = json.dumps({"controlli": rows})
            with self.subTest(rows=rows):
                self.assertEqual(studio_review.screen_result(self.report, cases, raw), (self.report, 0, False))
        for raw in ("", None, False, "{}", "broken"):
            self.assertEqual(studio_review.screen_result(self.report, cases, raw), (self.report, 0, False))

    def test_only_exact_adjacent_cited_prose_is_deduplicated(self):
        sentence = "Il nuovo corso prevede due sessioni ogni anno [1]."
        ending = "La certificazione è annuale [2]."
        for separator in (" ", "\n", "\n\n"):
            report = separator.join((sentence, sentence, sentence, ending))
            self.assertEqual(studio_review.collapse_repetitions(report), sentence + separator + ending)
        mixed = "La valutazione è scritta [1]. " + sentence + " " + sentence + " " + ending
        self.assertEqual(studio_review.collapse_repetitions(mixed), mixed.replace(sentence + " ", "", 1))
        for report in (
            sentence + " " + sentence.replace("due", "tre"),
            sentence + " " + sentence.replace("[1]", "[2]"),
            sentence + " " + ending + " " + sentence,
            sentence + "\n\n## Nuova sezione\n\n" + sentence,
            "~~~\n" + sentence + "\n" + sentence + "\n~~~",
            "| " + sentence + " |\n| " + sentence + " |",
            "- " + sentence + "\n- " + sentence,
            "Sì [1]. Sì [1].",
            "A " * 8000 + sentence + " " + sentence,
        ):
            self.assertEqual(studio_review.collapse_repetitions(report), report)

    def test_excerpt_uses_the_cited_figure_from_the_corresponding_page(self):
        initial = "Illustration of the machine at rest."
        evidence = "The engine makes 125.5 turns per minute in mode A."
        other = "The overall height is 170.5 cm."
        a = dict(self.row, url="https://test.example/a", passaggi=initial + "\n" + evidence + "\n" + other)
        b = dict(self.other, url="https://test.example/b", passaggi=initial + "\n" + other + "\n" + evidence)
        seen = [dict(kind="result", n=r["numero"], url=r["url"], full=True, excerpt=initial) for r in (a,b)]
        report = "Il motore compie 125,5 giri [1], l'altezza è di 170,5 cm [2]."
        updates = studio_review.citation_excerpts(report, [a,b], seen)
        self.assertEqual(updates, [dict(n=1, url=a["url"], excerpt=evidence),
                                   dict(n=2, url=b["url"], excerpt=other)])
        self.assertEqual(seen[0]["excerpt"], initial)
        self.assertEqual(studio_review.citation_excerpts(report, [a], [dict(seen[0], excerpt=evidence)]), [])
        self.assertEqual(studio_review.citation_excerpts(report, [a], [dict(seen[0], full=False)]), [])
        self.assertEqual(studio_review.citation_excerpts(report, [a], [dict(seen[0], url=b["url"])]), [])
        self.assertEqual(studio_review.citation_excerpts("Vedi il grafico [125].", [a], seen), [])

    def test_excerpt_is_literal_and_keeps_a_qualifying_sentence_under_the_limit(self):
        url = "https://test.example/item"
        proof = "The \x60send_message\x60 method sends at most 125 requests per hour under this plan."
        long = "A paragraph about the process. " * 22 + proof
        row = dict(self.row, url=url, passaggi=long)
        event = dict(kind="result", n=1, url=url, full=True, excerpt="A caption.")
        for phrase in ("Il limite è di 125 chiamate [1].", "Si usa \x60send_message\x60 [1]."):
            entry = studio_review.citation_excerpts(phrase,[row],[event])[0]
            self.assertIn(proof, entry["excerpt"])
            self.assertIn(entry["excerpt"], long)
            self.assertLessEqual(len(entry["excerpt"]), 420)
        self.assertFalse(studio_review.citation_excerpts("~~~\n125 [1].\n~~~",[row],[event]))
        self.assertFalse(studio_review.citation_excerpts("Un esempio \x60125 [1]\x60.",[row],[event]))

    def test_context_can_be_checked_after_a_removal_with_a_named_method(self):
        bad = "Il metodo \x60run_task\x60 è sincrono [1]."
        gap = "Questo vincolo si applica quindi a \x60run_task\x60 [1]."
        keep = "La chiamata è documentata [1]."
        report = gap + " " + keep
        cases = studio_review.missing_context(bad + " " + report, report)
        self.assertEqual(cases[0][1]["resta"], gap)
        raw = json.dumps(dict(frasi=[dict(id=1, esito="dipende", rinvio="Questo vincolo")]))
        self.assertEqual(studio_review.screen_result(report, cases, raw, context=True), (keep, 1, True))

    def test_measurement_bounds_and_derived_values(self):
        cases = studio_review.measurement_cases("\n".join([self.report] * 30), [self.row])
        self.assertEqual([c["id"] for _, c in cases], [1, 2, 3, 4])
        row = dict(self.row, calcoli=["2 * 12.5 = 25"])
        direct = studio_review.measurement_cases(self.report, [row])
        self.assertEqual([case["numero"] for _, case in direct], ["12.5"])
        self.assertEqual(direct[0][1]["brani"], ["Basic costs 12.5 euros a month."])
        for row in (
            dict(self.row, passaggi="\n".join(f"Item {i} costs 12.5 or 25 euros." for i in range(8))),
            dict(self.row, passaggi="12.5 and 25 " + "a" * 1400),
        ):
            self.assertEqual(studio_review.measurement_cases(self.report, [row]), [])
        self.assertEqual(studio_review.measurement_cases("x" * 15000 + self.report, [self.row]), [])
        self.assertEqual(studio_review.measurement_cases("Il prezzo è 705 euro [1].", [self.row]), [])

    def test_calculator_operands_are_not_published_by_the_cited_website(self):
        row = dict(self.row, calcoli=["2 * 12.5 = 25"], input_calcolo=["2"])
        bad = "Il prezzo si applica a 2 partecipanti e il totale è 25 euro [1]."
        self.assertTrue(studio_review.report_checks(bad, [row]))
        cleaned, warning = studio_review.finalize(self.correct + " " + bad, [row])
        self.assertTrue(warning)
        self.assertEqual(cleaned, self.correct)
        self.assertFalse(studio_review.report_checks("2 × 12,5 = 25 [1].", [row]))
        self.assertTrue(studio_review.report_checks("12,5 + 2 = 25 [1].", [row]))
        self.assertTrue(studio_review.report_checks("2 clienti. 2 × 12,5 = 25 [1].", [row]))
        self.assertTrue(studio_review.report_checks(self.correct + "\n2 clienti.", [row]))

    def test_input_scope_is_limited_to_explaining_derived_values(self):
        row = dict(self.row, url="https://test.example/p")
        parts = [{"text": "Se ne prendo 2? Numero estraneo 87."},
                 {"text": "\n\nFonti del turno corrente.\n" + json.dumps({"fonti":[row]})}]
        events = [dict(kind="result", n=1, url=row["url"]),
                  dict(kind="tool", action="calculate", expression="2 * 12.5", value="25")]
        records = studio_review.web_sources(parts, events)
        self.assertEqual(records[0]["input_calcolo"], ["2"])
        report = "Tariffa di 12,5 euro [1].\nPer 2 il totale è 25 euro.\n2 × 12,5 € = 25 €"
        self.assertFalse(studio_review.report_checks(report, records))
        self.assertTrue(studio_review.report_checks(report.replace("Per 2", "Per 87"), records))
        self.assertNotIn("87", str(studio_review.review_input(report, records)))
        self.assertTrue(studio_review.report_checks(report, [row]))

    def test_measurement_screen_excludes_nonprose_and_ambiguous_duplicates(self):
        for text in (
            "| Piano | " + self.claim + " |",
            "~~~\n" + self.claim + "\n~~~",
            "# " + self.claim,
            "- " + self.claim,
            "> " + self.claim,
            "1. " + self.claim,
            self.claim + " " + self.claim,
            "**" + self.claim + " " + self.correct + "**",
            "\x60value\x60 " + self.claim,
            "Esempio [link](https://a.org) " + self.claim,
        ):
            with self.subTest(text=text):
                self.assertFalse(studio_review.measurement_cases(text, [self.row]))

    def test_gap_check_pairs_only_a_removed_span_and_its_surviving_neighbor(self):
        keep = "Il tragitto parte dal centro [1]."
        drop = "Il costo varia di 25 euro [1]."
        tail = "Questa differenza è dovuta ai pedaggi [1]."
        after = keep + " " + tail + " " + self.correct
        before = keep + " " + drop + " " + tail + " " + self.correct
        cases = studio_review.missing_context(before, after)
        self.assertEqual(cases, [(1, dict(id=1, contesto=keep, rimosso=drop, resta=tail))])
        raw = json.dumps({"frasi": [dict(id=1, esito="dipende", rinvio="Questa differenza")]})
        self.assertEqual(
            studio_review.screen_result(after, cases, raw, context=True), (keep + " " + self.correct, 1, True)
        )
        raw = json.dumps({"frasi": [dict(id=1, esito="ok", rinvio="")]})
        self.assertEqual(studio_review.screen_result(after, cases, raw, context=True), (after, 0, True))

    def test_gap_requires_an_exact_anchor_and_cannot_rewrite_the_surviving_sentence(self):
        cases = studio_review.missing_context(self.report, self.correct)
        for link in ("Cambia frase", True, [], None, "2", "[1]", ""):
            raw = json.dumps({"frasi": [dict(id=1, esito="dipende", rinvio=link)]})
            self.assertEqual(
                studio_review.screen_result(self.correct, cases, raw, context=True), (self.correct, 0, False)
            )

    def test_explicit_error_with_a_rejected_patch_does_not_authorize_the_old_sentence(self):
        payload = studio_review.review_input(self.report, [self.row])
        self.assertEqual(next(iter(payload)), "fonti")
        edit = dict(
            riga=1, prima="12,5 euro l'anno", dopo="12,5 euro al mese", fonte=1, prova="Prova inventata da ignorare"
        )
        raw = json.dumps(dict(esiti=["errore", "ok"], correzioni=[edit]))
        candidate, count, complete, unresolved = studio_review.checked_revision(self.report, [self.row], raw)
        self.assertEqual((candidate, count, complete), (self.report, 0, False))
        self.assertEqual(unresolved, ((1, self.claim),))
        self.assertEqual(studio_review.omit_unresolved(candidate, unresolved), (self.correct, 1))
        self.assertEqual(studio_review.omit_unresolved(self.correct, unresolved), (self.correct, 0))

    def test_accepted_patch_still_requires_independent_confirmation_not_omission(self):
        edit = dict(
            riga=1,
            prima="12,5 euro l'anno",
            dopo="12,5 euro al mese",
            fonte=1,
            prova=self.row["passaggi"].splitlines()[0],
        )
        raw = json.dumps(dict(esiti=["errore", "ok"], correzioni=[edit]))
        candidate, count, complete, unresolved = studio_review.checked_revision(self.report, [self.row], raw)
        self.assertEqual((count, complete, unresolved), (1, True, ()))
        self.assertIn("al mese", candidate)
        self.assertEqual(studio_review.omit_unresolved(candidate, unresolved), (candidate, 0))

    def test_unaligned_or_uncertain_verdict_cannot_suppress_original_prose(self):
        for scores in ([], ["errore"], ["errore", "ok", "errore"], [True, "errore"], ["incerto", "ok"]):
            raw = json.dumps(dict(esiti=scores, correzioni=[]))
            with self.subTest(scores=scores):
                self.assertEqual(
                    studio_review.checked_revision(self.report, [self.row], raw), (self.report, 0, False, ())
                )

    def test_omission_is_confined_to_unambiguous_prose_even_with_inline_identifiers(self):
        faulty = "La funzione \x60alpha_beta()\x60 elimina tutte le attività [1]."
        good = "Il lavoro \x60alpha_beta()\x60 viene avviato [1]."
        raw = json.dumps(dict(esiti=["errore", "ok"], correzioni=[]))
        text = faulty + " " + good
        candidate, _, _, flags = studio_review.checked_revision(text, [self.row], raw)
        self.assertEqual(studio_review.omit_unresolved(candidate, flags), (good, 1))
        for unsafe in (
            faulty + " " + faulty,
            "| " + faulty + " |",
            "~~~\n" + faulty + "\n~~~",
            "- " + faulty,
            "## " + faulty,
            "**" + faulty + " " + good + "**",
        ):
            with self.subTest(text=unsafe):
                self.assertEqual(
                    studio_review.omit_unresolved(unsafe, ((1, faulty), (2, faulty), (1, unsafe))), (unsafe, 0)
                )

    def test_no_context_probe_without_an_unambiguous_deletion(self):
        for text in (self.report, self.claim, self.correct.replace("25", "51"), "## Prova\n" + self.correct):
            self.assertEqual(studio_review.missing_context(self.report, text), [])
        self.assertFalse(studio_review.missing_context(self.report + " " + self.correct, self.correct))
        self.assertFalse(studio_review.missing_context("| " + self.report + " |", "| " + self.correct + " |"))
        cases = studio_review.missing_context("\n".join([self.report] * 8), "\n".join([self.correct] * 8))
        self.assertEqual([line for line, c in cases], [1, 2, 3, 4])


class TurnPageScope(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        # Make page extraction a deterministic local function. It returns the
        # bytes cached by this turn and cannot perform I/O.
        def extract(payload, charset, focus, needle):
            return payload.decode("ascii")

        self.extract_patch = patch.object(research, "_passages", side_effect=extract)
        self.extract_patch.start()
        self.addCleanup(self.extract_patch.stop)

    async def test_gathered_turns_with_same_url_keep_distinct_page_payloads(self):
        url = "https://example.org/shared"
        entered = asyncio.Queue()
        release = asyncio.Event()
        stores = {}

        @research._with_pages
        async def turn(name, body, *, agent=None):
            research._remember_page(url, body.encode("ascii"), "ascii")
            stores[name] = research._OPEN_PAGES.get()
            await entered.put(name)
            await release.wait()
            return await research._find_on_page(url, "public fact", "public fact")

        tasks = [asyncio.create_task(turn("first", "FIRST TURN CONTENT", agent=object()), name="first-turn"),
                 asyncio.create_task(turn("second", "SECOND TURN CONTENT", agent=object()), name="second-turn")]
        await asyncio.gather(entered.get(), entered.get())
        release.set()
        first, second = await asyncio.gather(*tasks)

        self.assertEqual(first, "FIRST TURN CONTENT")
        self.assertEqual(second, "SECOND TURN CONTENT")
        self.assertIsNot(stores["first"], stores["second"])
        self.assertEqual(stores["first"], {})
        self.assertEqual(stores["second"], {})
        self.assertIsNone(research._OPEN_PAGES.get())

    async def test_find_is_turn_local_and_data_is_cleared_on_success(self):
        url = "https://example.org/private-turn"
        captured = {}

        @research._with_pages
        async def turn(*, agent=None):
            research._remember_page(url, b"LOCAL PAGE BODY", "ascii")
            captured["store"] = research._OPEN_PAGES.get()
            self.assertTrue(research._can_find(url))
            self.assertEqual(await research._find_on_page(url, "needle", "focus"), "LOCAL PAGE BODY")
            return "done"

        self.assertEqual(await turn(agent=object()), "done")
        self.assertEqual(captured["store"], {})
        self.assertFalse(research._can_find(url))
        self.assertEqual(await research._find_on_page(url, "needle", "focus"), "")

    async def test_page_data_is_cleared_on_exception(self):
        captured = {}

        @research._with_pages
        async def failing(*, agent=None):
            research._remember_page("https://example.org/error", b"TRANSIENT", "ascii")
            captured["store"] = research._OPEN_PAGES.get()
            raise RuntimeError("fixture failure")

        with self.assertRaisesRegex(RuntimeError, "fixture failure"):
            await failing(agent=object())
        self.assertEqual(captured["store"], {})
        self.assertIsNone(research._OPEN_PAGES.get())

    async def test_page_data_is_cleared_on_cancellation(self):
        ready = asyncio.Event()
        captured = {}

        @research._with_pages
        async def waiting_turn(*, agent=None):
            research._remember_page("https://example.org/cancel", b"TRANSIENT", "ascii")
            captured["store"] = research._OPEN_PAGES.get()
            ready.set()
            await asyncio.Future()

        task = asyncio.create_task(waiting_turn(agent=object()))
        await ready.wait()
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertEqual(captured["store"], {})
        self.assertIsNone(research._OPEN_PAGES.get())

    async def test_page_count_and_byte_ceiling_are_enforced_inclusively(self):
        @research._with_pages
        async def fill_store(*, agent=None):
            for index in range(7):
                research._remember_page(f"https://example.org/{index}", b"ok", "ascii")
            research._remember_page("https://example.org/eighth", b"ignored", "ascii")
            return {
                "count": len(research._OPEN_PAGES.get()),
                "first_seven": [research._can_find(f"https://example.org/{i}") for i in range(7)],
                "eighth": research._can_find("https://example.org/eighth"),
                "store": research._OPEN_PAGES.get(),
            }

        result = await fill_store(agent=object())
        self.assertEqual(result["count"], 7)
        self.assertEqual(result["first_seven"], [True] * 7)
        self.assertFalse(result["eighth"])
        self.assertEqual(result["store"], {})

    async def test_payload_byte_ceiling_rejects_over_limit_and_accepts_exact_limit(self):
        @research._with_pages
        async def fill_bytes(*, agent=None):
            research._remember_page("https://example.org/oversized", b"x" * (research.PAGE_BYTES + 1), "ascii")
            research._remember_page("https://example.org/exact-limit", b"x" * research.PAGE_BYTES, "ascii")
            store = research._OPEN_PAGES.get()
            return (research._can_find("https://example.org/oversized"),
                    research._can_find("https://example.org/exact-limit"),
                    len(store["https://example.org/exact-limit"][0]), store)

        oversized, exact, size, store = await fill_bytes(agent=object())
        self.assertFalse(oversized)
        self.assertTrue(exact)
        self.assertEqual(size, research.PAGE_BYTES)
        self.assertEqual(store, {})

    async def test_decorator_without_agent_does_not_create_page_scope(self):
        @research._with_pages
        async def plain_turn():
            return research._OPEN_PAGES.get()

        self.assertIsNone(await plain_turn())
        self.assertIsNone(research._OPEN_PAGES.get())


if __name__ == "__main__":
    unittest.main()
