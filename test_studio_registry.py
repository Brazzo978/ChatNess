"""Registry hints are routing data, not evidence. These tests run without the network."""
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import studio_budget
import studio_catalog as docs
import studio_registry as registry
import studio_research as web


def item(url, title="Example"):
    return {"titolo":title, "url":url, "estratto":"Incidental index text only."}


class PublicRegistry(unittest.IsolatedAsyncioTestCase):
    def test_scopes_and_user_preferences(self):
        for text, expected in (
                ("Usa solo le fonti ufficiali", "manufacturer"),
                ("Usa le fonti del produttore o le schede prodotto europee.", "combined"),
                ("Solo EPREL", "registry"),
                ("Attieniti solo alle schede prodotto europee", "registry"),
                ("Preferisci i siti ufficiali, ma valuta anche altre fonti", ""),
                ("Use only the manufacturer's specifications", "manufacturer"),
                ("Use official sources and EU product sheets", "combined"),
                ("Usa solo EPREL e le fonti del produttore", "combined"),
                ("Consumi in kWh", "")):
            self.assertEqual(registry.scope(text), expected, text)

    def test_registry_identity_and_link_restrictions(self):
        root = "https://eprel.ec.europa.eu"
        path = "/screen/product/electronicdisplays/1234567"
        self.assertEqual(registry.reference(root + path + "?navigatingFrom=qr"),
                         ("electronicdisplays", "1234567", "IT"))
        self.assertEqual(registry.location(path, "1234567"), "electronicdisplays")
        self.assertEqual(registry.location(root + path, "1234567"), "electronicdisplays")
        self.assertEqual(registry.location(path, "1234568"), "")
        for url in ("http://eprel.ec.europa.eu"+path, "https://eprel.ec.europa.eu.example.net"+path,
                    "//other.invalid"+path, "https://account@eprel.ec.europa.eu"+path, root+path+"?key=secret",
                    root+"/screen/product/a/../file/1234567", root+"/screen/product/%2f/1234567",
                    root+path+"/foo", root+"/qr/1234567", root+"/fiches/light/Fiche_1234567_EN.pdf"):
            self.assertFalse(registry.location(url, "1234567"), url)
        for group, number in (("x/../y", "84558"), ("group", "84558?path=123")):
            with self.assertRaises(ValueError):
                registry.sheet(group, number)

    def test_only_exact_model_and_labelled_number(self):
        code = ("AB", "835Q")
        row = item("https://index.example/item/AB835Q")
        title = "Acme AB835Q. "
        for partial in ("AB835Q/C", "AB835QX", "ZZAB835Q", "AB835"):
            self.assertEqual(registry.numbers(row, partial+" EPREL 456789", code), [])
        self.assertEqual(registry.numbers(row,title+"EAN 8548888",code), [])
        self.assertEqual(registry.numbers(row,title+"EPREL number: 3749238",code), ["3749238"])
        self.assertEqual(registry.numbers(row,title+"EPREL 123/456",code), [])
        self.assertEqual(registry.numbers(row,title+"EPREL 345679 EPREL 345679",code), ["345679"])
        token = web._OPEN_PAGES.set({row["url"]:(b"<h1>Acme AB835Q</h1><p>EPREL <!-- -->1012233</p>","utf-8")})
        try:
            self.assertEqual(registry.numbers(row,"",code), ["1012233"])
        finally:
            web._OPEN_PAGES.reset(token)

    async def test_untrusted_index_is_never_the_cited_source(self):
        question = "Confronta Sony AB835Q. Usa solo EPREL."
        code = ("AB","835Q")
        lead = item("https://"+registry.DIRECTORY+"/device/acme-ab835q", "Sony AB835Q")
        async def lookup(query):
            return [lead] if "site:"+registry.DIRECTORY in query else []
        for model in ("AB835Q", "AB835Q/C", "AB835Q-W", "AB835QW", "AB835"):
            async def read(url, prompt):
                if url == lead["url"]:
                    return "Sony AB835Q. EPREL number 881297. 999 watts."
                return "PDF · Sony "+model+" potenza 41 W"
            with studio_budget.turn("medium", deep=True) as budget, \
                    patch.object(web, "_lookup", side_effect=lookup), \
                    patch.object(web, "_read_page", side_effect=read), \
                    patch.object(registry, "qr_group", AsyncMock(return_value="electronicdisplays")) as get:
                rows = []
                await docs.documents(rows,[],question,[code],{code:"sony"},(),[],AsyncMock())
                get.assert_awaited_once_with("881297")
                self.assertEqual(budget.used["reads"],3)
                self.assertEqual(budget.used["searches"],2)
                self.assertEqual(len(rows),int(model=="AB835Q"))
                if rows:
                    self.assertEqual(rows[0]["url"],"https://eprel.ec.europa.eu/fiches/electronicdisplays/Fiche_881297_IT.pdf")
                    self.assertNotIn("999", str(rows[0]))

    async def test_no_discovery_outside_site_and_no_overrun(self):
        lead = item("https://"+registry.DIRECTORY+"/device/sony-ab835q","Sony AB835Q EPREL")
        code = ("AB","835Q")
        with studio_budget.turn("low") as budget, \
                patch.object(web,"_read_page", AsyncMock()) as read, \
                patch.object(registry,"qr_group", AsyncMock()) as get:
            for room, allowed in ((3,("eprel.ec.europa.eu",)),(2,())):
                docs_found,_ = await registry.discover([lead],[],"Energy",[code],{code:"sony"},allowed,AsyncMock(),room)
                self.assertFalse(docs_found)
            self.assertFalse(budget.used["reads"])
            get.assert_not_awaited()
            read.assert_not_awaited()

    async def test_registry_only_deep_turn_does_not_append_manufacturer_sources(self):
        import studio_api
        import studio_tools
        for request, supplement in (("usa solo EPREL",False),
                                    ("usa le fonti del produttore o le schede prodotto europee",True)):
            job = SimpleNamespace(
                text="Confronta Sony AB835Q e CD555H, "+request, parts=[], profile={}, files=[],
                db=SimpleNamespace(last_topic=Mock(return_value=""), progress=Mock(return_value=False)),
                plan=AsyncMock(),emit=AsyncMock(),reply={"events":[], "auto_web":True,"web":True},
                key=(1,"fake-chat"), token="fake-lease")
            with patch.object(studio_tools,"capabilities",return_value={"web":True}), \
                    patch.object(web, "quick_search", AsyncMock(return_value=({"text":"primary"}, "", None))), \
                    patch.object(web, "research", AsyncMock(return_value={"text":'extra\n{"fonti":[]}'})) as extra:
                await studio_api.Job.prepare_sources(job,True)
                self.assertEqual(extra.await_count,int(supplement),request)
                self.assertEqual(len(job.parts),1+int(supplement))

    async def test_unrecognized_supplier_cannot_turn_stores_into_official_sources(self):
        async def lookup(query):
            return [dict(item(f"https://{host}/AB835Q","Maker AB835Q"),estratto="25W da "+host)
                    for host in ("resale.com","shop.net")]
        with patch.object(web, "_lookup", side_effect=lookup), \
                patch.object(web,"_publisher",side_effect=lambda r:r["url"].split("/")[2]), \
                patch.object(web,"_read_page",AsyncMock(return_value="Maker AB835Q 25 W")):
            proof,notice,form = await web.quick_search("Quanto consuma Maker AB835Q? Usa solo fonti ufficiali del produttore.",
                                                      AsyncMock(),AsyncMock(return_value="{}"),force=True)
        self.assertIsNone(proof)
        self.assertTrue(notice)
        self.assertTrue(form)

    def test_exact_verified_registry_sheet_can_identify_a_model_without_a_known_domain(self):
        code = ("AB","835Q")
        row = registry.sheet("lighting", "843902")
        row.update(titolo="EPREL · AB835Q",verifica_documento="AB835Q",passaggi="PDF · Maker AB835Q")
        self.assertTrue(web._corroborated([row],code,{code:""}))
        for bad in (dict(row,url="https://retailer.example/fiches/lighting/Fiche_843902_IT.pdf"),
                    dict(row,passaggi=""), dict(row,verifica_documento="AB835Q/C")):
            self.assertFalse(web._corroborated([bad],code,{code:""}))

    async def test_language_routing_is_narrow(self):
        with patch.object(web,"_batch",AsyncMock(return_value=[])) as search:
            await web._lookup('"XY900" eprel')
            search.assert_awaited_once_with('"XY900" eprel',limit=16,language="en-US")
            search.reset_mock()
            await web._lookup('prezzi modello XY900')
            search.assert_awaited_once_with('prezzi modello XY900',limit=16)
