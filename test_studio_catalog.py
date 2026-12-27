"""Coverage, domain binding and exact identity in multi-product answers."""
import json
import unittest
from unittest.mock import AsyncMock, patch

import studio_budget
import studio_catalog as docs
import studio_research as web


def row(host, code, body="Specifiche tecniche e informazioni aggiornate", brand="Sony"):
    return {"titolo": f"{brand} {code}", "url": f"https://{host}/{code}", "estratto":body}


class Catalog(unittest.IsolatedAsyncioTestCase):
    def test_composite_identifiers_and_variants(self):
        for sku in ("QX1Z8204PT","ABC1I8902PQX2","RT5I9992AGZ","WH-1000XM5"):
            with self.subTest(sku=sku):
                code, = web._product_codes("Sony " + sku)
                self.assertEqual(web._identifier(sku,code),sku)
                self.assertTrue(web._exact_identifier(f"Scheda {sku} (2025)", code))
                self.assertFalse(web._exact_identifier(sku + "/C", code))
                self.assertFalse(web._exact_identifier(sku + "X", code))
        self.assertEqual(web._product_codes("HTTPS, UTF8, ISO9001 e RFC9110"), [])

    def test_nested_table_cells_stay_on_the_same_line(self):
        html = ("<h2>Dati tecnici</h2><table><tr><th><p>Energia per ciclo</p></th>"
                "<td><p><strong>0,334</strong> kWh</p></td></tr>"
                "<tr><td>Capacità</td><td><div>9 kg</div></td></tr></table>")
        value = web._passages(html.encode(), "utf-8", "Capacità ed energia per ciclo. Scheda tecnica AB-123")
        self.assertIn("Energia per ciclo 0,334 kWh", value)
        self.assertIn("Capacità 9 kg", value)
        self.assertNotIn("\u241f", value)

    async def test_four_codes_get_distinct_search_and_read_slots(self):
        codes = ["QR1U6753ZN","BRVT3101FXJJ","XY3H3002DDW9","GH5K2945PO"]
        async def lookup(query):
            return [row("sony.it",c) for c in codes if c in query]
        with patch.object(web, "_lookup", side_effect=lookup), \
                patch.object(web,"_read_page",AsyncMock(return_value="Testo mirato e dettagli")):
            with studio_budget.turn("medium",deep=True) as budget:
                proof, msg, ask = await web.quick_search("Confronta Sony " + ", ".join(codes),AsyncMock(),AsyncMock())
                self.assertFalse(msg or ask)
                self.assertEqual(budget.used["reads"], 4)
                self.assertLessEqual(budget.used["searches"], budget.limits.searches)
                self.assertEqual([x["titolo"] for x in json.loads(proof["text"].splitlines()[-1])["fonti"]],
                                 ["Sony "+c for c in codes])

    async def test_registry_requires_verified_contents_and_respects_user_scope(self):
        code = ("AB","387X")
        original = row("sony.it","AB387X")
        fake = {"titolo":"Product sheet", "url":"https://eprel.ec.europa.eu/fiches/televisions/Fiche_77811_EN.pdf","estratto":""}
        spoof = dict(fake, url=fake["url"].replace("europa.eu", "europa.eu.example.net"))
        self.assertFalse(docs._registry(spoof))
        for page, accepted in (("La sigla è AB387X e il produttore è Acme",False),("Sony AB387X/C",False),
                               ("Sony AB387X. Caratteristiche tecniche per il mercato europeo.",True)):
            rows = [original.copy()]
            with patch.object(web,"_lookup",AsyncMock(return_value=[fake])), \
                 patch.object(web,"_read_page",AsyncMock(return_value=page)):
                await docs.documents(rows,[], "Sony AB387X EPREL",[code],{code:"sony"},(),[],AsyncMock())
            self.assertEqual(any(r["url"]==fake["url"] for r in rows),accepted)
        with patch.object(web,"_lookup",AsyncMock()) as search:
            await docs.documents([original],[[fake]],"Sony AB387X EPREL site:sony.it",[code],{code:"sony"},
                                 ("sony.it",),[],AsyncMock())
            search.assert_not_awaited()

    def test_regional_site_name_alone_does_not_authorize_it(self):
        code = ("AB","555H")
        lead = row("sony.pt","AB555H")
        with patch.object(web, "_suffixes",return_value={"pt","it","com","net"}):
            first, second = row("store.it","AB555H"), row("store.net","AB555H")
            self.assertFalse(docs._regional(lead,code,{code:"sony"},[first]))
            self.assertFalse(docs._regional(lead,code,{code:"sony"},[first,row("other.store.it","AB555H")]))
            self.assertTrue(docs._regional(lead,code,{code:"sony"},[first,second]))
            self.assertFalse(docs._regional(row("sony.pt.example.com","AB555H"),code,{code:"sony"},[first,second]))
