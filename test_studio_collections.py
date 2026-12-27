import json
import unittest
from unittest.mock import AsyncMock, patch

import studio_budget as budget
import studio_collections as indexes
import studio_research as web
from test_studio_research import result


class CollectionTests(unittest.IsolatedAsyncioTestCase):
    def test_collection_available_to_model_but_limited_to_public_names(self):
        for question, wanted in (("Risultati peer-reviewed", "papers"), ("Mostra foto del porto", "images"),
                                 ("Le notizie di oggi","news"),("Letteratura biomedica","biomed"),
                                 ("Cerca su Stack Overflow", "code"), ("Testo su Wikisource","texts")):
            self.assertEqual(indexes.choose(question), wanted)
        self.assertEqual(indexes.choose("Scienza", '{"collection":"biomed"}'), "biomed")
        self.assertIsNone(indexes.choose("Scienza", {"collection":["arbitrary"]}))
        self.assertIsNone(indexes.choose("Scienza", {"collection":"https://example.net"}))

    def test_orders_original_images_and_keeps_scope(self):
        listed = [result("example.org", "/guide", "Travel guide")]
        hits = [dict(result("commons.wikimedia.org","/wiki/File:sky"+str(i)+".jpg","Night sky "+str(i)), indice="wikicommons.images")
                for i in range(4)]
        hits += [dict(hits[0], url="http://127.0.0.1/test"), dict(hits[1], indice="unknown")]
        rows = indexes.reserve(listed, [hits], "images", ["night sky photographs Wikimedia Commons"], limit=5)
        self.assertEqual([r["url"] for r in rows[:4]], [r["url"] for r in hits[:4]])
        self.assertEqual(rows[-1],listed[0])
        self.assertEqual(indexes.reserve(listed, [hits], "images", ["night sky site:example.org"], limit=5), listed)
        self.assertEqual(indexes.topic("fotografie delle Dolomiti Wikimedia Commons Openverse","images"),"Dolomiti")
        self.assertFalse(indexes.topic("foto token=123","images"))

    def test_when_technical_index_is_unrelated_it_never_displaces_ranked_pages(self):
        listed = [result("example.org","/ocean","Oceans and climate")]
        hits = [dict(result("pubmed.ncbi.nlm.nih.gov","/0000","Unrelated discovery"), indice="pubmed")]
        self.assertEqual(indexes.reserve(listed,[hits],"biomed",["climate"],limit=4),listed)

    async def test_unavailable_index_does_not_remove_web_results(self):
        ordinary = result("example.org", "/paper", "First article")
        with patch.object(web, "_lookup", AsyncMock(return_value=[ordinary])), \
                patch.object(web, "_batch", AsyncMock(return_value=[])) as specialized:
            with budget.turn("high") as limits:
                self.assertEqual(await web._search_many(["climate change"], AsyncMock(), collection="papers"),
                                 [[ordinary]])
                self.assertEqual(limits.used["searches"],4)
                self.assertEqual({call.kwargs["engine"] for call in specialized.await_args_list},
                                 {"arxiv","crossref","openalex"})

    async def test_share_budget_and_preserve_general_provider(self):
        first, second = result("example.org","/a"), result("commons.wikimedia.org","/File:sky.jpg")
        emit = AsyncMock()
        with patch.object(web, "_lookup", AsyncMock(return_value=[first])), \
                patch.object(web, "_batch", AsyncMock(return_value=[second])) as specialized:
            with budget.turn("none") as limits:
                limits.take("searches", limits.limits.searches - 2)
                rows = await web._search_many(["night sky"], emit, collection="images")
                self.assertEqual(limits.remaining("searches"), 0)
                self.assertEqual(rows, [[second,first]])
                specialized.assert_awaited_once()
                self.assertEqual(emit.await_args_list[-1].args[0]["engine"], "wikicommons.images")

    async def test_no_extra_query_if_scoped_or_unsafe(self):
        for terms in (["planet site:nasa.gov"], ["download https://example.org/a"], ["api_key=1234"]):
            with patch.object(web,"_batch", AsyncMock()) as extra:
                with budget.turn():
                    await indexes.augment([[]], terms, AsyncMock(), "news")
                extra.assert_not_awaited()

    async def test_model_choice_is_honored_in_an_ordinary_question(self):
        emit = AsyncMock()
        plan = AsyncMock(return_value=json.dumps({"mode":"web","query":"stellar activity","collection":"papers"}))
        with patch.object(web, "_lookup",AsyncMock(return_value=[])), \
                patch.object(web, "_read_page",AsyncMock(return_value="Read this paper on stellar activity.")), \
                patch.object(web, "_batch",AsyncMock(return_value=[result("arxiv.org","/abs/001","Stellar activity")])):
            with budget.turn("medium"):
                evidence,notice,ask = await web.quick_search("Spiegami le macchie solari.",emit,plan)
                self.assertFalse(ask or notice)
                self.assertIn("arxiv.org", evidence["text"])
                self.assertTrue(any(c.args[0].get("engine")=="arxiv" for c in emit.await_args_list))
