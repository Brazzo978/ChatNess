"""Offline source-scope regressions for multi-model comparisons."""
import json
import unittest
from unittest.mock import AsyncMock, patch

import studio_budget
import studio_research as web


CODES = ("AB387X", "CD555H")


def result(host, code, path=None):
    return {"titolo": f"Sony {code} specifiche", "url": f"https://{host}/{path or code}",
            "estratto": f"Sony {code}: 120 W e 50 Hz."}


class SourceScope(unittest.IsolatedAsyncioTestCase):
    async def search(self, instruction, *, retailer=True):
        async def lookup(query):
            rows = []
            for code in CODES:
                if code.casefold() not in query.casefold():
                    continue
                if "eprel" in query.casefold():
                    index = CODES.index(code)
                    rows.append(result("eprel.ec.europa.eu", code,
                                       f"fiches/televisions/Fiche_{77811 + index}_EN.pdf"))
                    continue
                rows.extend([
                    result("sony.it", code),
                    result("sony.pt", code),
                    result("retailer.example", code, f"{code}.pdf"),
                    result("other.example", code),
                ])
            if not retailer:
                rows = [r for r in rows if "retailer.example" not in r["url"]]
            if "site:" in query:
                site = query.rsplit("site:", 1)[1].split()[0]
                rows = [r for r in rows if r["url"].split("/")[2] == site]
            return rows

        async def read(url, _question):
            code = next((c for c in CODES if c in url), "")
            if "Fiche_77811_" in url:
                code = CODES[0]
            elif "Fiche_77812_" in url:
                code = CODES[1]
            return f"{'PDF · ' if url.endswith('.pdf') else ''}Sony {code}: potenza 120 W, frequenza 50 Hz."

        with patch.object(web, "_lookup", side_effect=lookup), \
             patch.object(web, "_suffixes", return_value={"it", "pt", "example", "eu", "europa.eu"}), \
             patch.object(web, "_read_page", side_effect=read):
            with studio_budget.turn("medium", deep=True):
                proof, message, question = await web.quick_search(
                    "Confronta in tabella Sony AB387X e Sony CD555H. " + instruction,
                    AsyncMock(), AsyncMock())
        self.assertFalse(message or question, (message, question))
        self.assertIsNotNone(proof)
        return json.loads(proof["text"].splitlines()[-1])["fonti"]

    async def test_explicit_manufacturer_or_european_sheets_excludes_unverified_sources(self):
        for instruction in ("Usa le fonti del produttore o le schede prodotto europee.",
                            "Usa solo fonti ufficiali del produttore."):
            with self.subTest(instruction=instruction):
                sources = await self.search(instruction)
                urls = [source["url"] for source in sources]
                for code in CODES:
                    self.assertTrue(any(code in str(source) for source in sources), sources)
                if "schede prodotto europee" in instruction:
                    self.assertTrue(any("eprel.ec.europa.eu" in url for url in urls), urls)
                self.assertFalse(any("retailer.example" in url or "sony.pt" in url
                                     or "other.example" in url for url in urls), urls)

    async def test_explicit_scope_excludes_unverified_regional_site(self):
        sources = await self.search("Usa solo fonti ufficiali del produttore.", retailer=False)
        self.assertFalse(any("sony.pt" in source["url"] for source in sources), sources)

    async def test_normal_request_allows_secondary_sources(self):
        sources = await self.search("Indica anche altre fonti utili.")
        self.assertTrue(any("retailer.example" in source["url"] for source in sources), sources)

    async def test_explicit_site_constraint_is_preserved(self):
        sources = await self.search("Usa site:sony.it.")
        self.assertTrue(sources)
        self.assertTrue(all(source["url"].startswith("https://sony.it/") for source in sources), sources)


if __name__ == "__main__":
    unittest.main()
