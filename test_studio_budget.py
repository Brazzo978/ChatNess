"""Verify shared effort limits and best-effort public page reading."""

import asyncio
from dataclasses import replace
import json
import unittest
from unittest.mock import AsyncMock, patch

import httpx

import studio_agent
import studio_budget as budget
import studio_research as research


def result(host, passage=""):
    return {"url": f"https://{host}/pressures", "titolo": f"Pressure sensors at {host}",
            "estratto": "Specifications on pressure sensors.", "passaggi": passage}


class ResearchBudget(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.emit = AsyncMock()

    def test_effort_order_and_default(self):
        matrix = budget.research_budgets()
        self.assertEqual(list(matrix), ["none", "low", "medium", "high"])
        for earlier, later in zip(matrix, list(matrix)[1:]):
            self.assertLess(matrix[earlier]["quick"], matrix[later]["quick"])
            self.assertLess(matrix[earlier]["deep"], matrix[later]["deep"])
        for limits in matrix.values():
            self.assertLess(limits["quick"], limits["deep"])
        with budget.turn() as current:
            self.assertEqual(current.limits.seconds, matrix["medium"]["quick"])
        self.assertIsNone(budget.current())

    async def test_limits_are_shared_by_subtasks_but_isolated_between_turns(self):
        async def collect(effort):
            with budget.turn(effort, deep=True) as current:
                await asyncio.gather(*(asyncio.sleep(0) for _ in range(2)))
                first = await asyncio.create_task(self.take("searches", 4))
                second = await asyncio.create_task(self.take("searches", 20))
                return first, second, current.limits.searches
        low, high = await asyncio.gather(collect("low"), collect("high"))
        self.assertEqual(low, (4, low[2] - 4, low[2]))
        self.assertEqual(high, (4, high[2] - 4, high[2]))
        self.assertGreater(high[2], low[2])
        self.assertIsNone(budget.current())

    async def take(self, kind, count):
        return budget.current().take(kind, count)

    async def test_search_and_read_batches_stop_at_shared_caps(self):
        limits = replace(budget._DEEP["none"], searches=2, reads=1)
        lookup = AsyncMock(return_value=[result("example.org")])
        read = AsyncMock(return_value="Pressione nominale verificata.")
        with (patch.dict(budget._DEEP, none=limits), budget.turn("none", deep=True) as current,
              patch.object(research, "_lookup", lookup), patch.object(research, "_read_page", read)):
            await research._search_many(["prima"], self.emit)
            await research._search_many(["seconda", "terza"], self.emit)
            await research._read_many([result("example.org")], "prima", self.emit)
            self.assertEqual(await research._read_many([result("example.net")], "seconda", self.emit), [])
            await current.report(self.emit)
            await current.report(self.emit)
        self.assertEqual([call.args[0] for call in lookup.await_args_list], ["prima", "seconda"])
        self.assertEqual(read.await_count, 1)
        self.assertCountEqual(
            [c.args[0]["reason"] for c in self.emit.await_args_list if c.args[0]["kind"] == "limit"],
            ["searches", "reads"])

    async def test_read_timeout_keeps_completed_page_for_the_answer(self):
        async def read(url, _focus):
            if "fast.example" in url:
                return "Pressure sensors measure applied pressure. The documented limit was 15 bar."
            await asyncio.Future()
        planner = AsyncMock(return_value='{"mode":"web","query":"pressure sensors"}')
        limits = replace(budget._QUICK["none"], seconds=0.15)
        with (patch.dict(budget._QUICK, none=limits), budget.turn("none"),
              patch.object(research, "_lookup", AsyncMock(return_value=[
                  result("fast.example"), result("slow.example")])),
              patch.object(research, "_rerank", AsyncMock(side_effect=lambda rows, *_: rows)),
              patch.object(research, "_read_page", side_effect=read)):
            part, notice, question = await research.quick_search(
                "Find pressure sensors", self.emit, planner, force=True,
                agent=studio_agent.Agent(planner, self.emit))
        self.assertEqual((notice, question), ("", None))
        evidence = json.loads(part["text"].rsplit("\n", 1)[-1])
        self.assertTrue(any("15 bar" in row.get("passaggi", "") for row in evidence["fonti"]))
        self.assertTrue(any(event.args[0].get("reason") == "time" for event in self.emit.await_args_list))
        self.assertEqual(planner.await_count, 1)

    async def test_no_evidence_on_deadline_reports_explicit_limit(self):
        async def stalled(_query):
            await asyncio.Future()
        planner = AsyncMock(return_value='{"mode":"web","query":"pressure sensors"}')
        limits = replace(budget._QUICK["none"], seconds=0.06)
        with (patch.dict(budget._QUICK, none=limits), budget.turn("none"),
              patch.object(research, "_lookup", side_effect=stalled)):
            part, notice, question = await research.quick_search("Find pressure sensors", self.emit, planner, force=True)
        self.assertIsNone(part)
        self.assertIsNone(question)
        self.assertIn("Tempo di ricerca esaurito", notice)

    async def test_stop_propagates_through_research_without_synthesis(self):
        entered = asyncio.Event()
        stopped = asyncio.Event()

        async def stalled(_query):
            entered.set()
            try:
                await asyncio.Future()
            finally:
                stopped.set()

        async def run():
            with budget.turn("high"):
                return await research.quick_search(
                    "Find pressure sensors", self.emit,
                    AsyncMock(return_value='{"mode":"web","query":"pressure sensors"}'), force=True)

        with patch.object(research, "_lookup", side_effect=stalled):
            task = asyncio.create_task(run())
            await asyncio.wait_for(entered.wait(), 2)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
        self.assertTrue(stopped.is_set())
        self.assertFalse(any(c.args[0]["kind"] in ("result", "limit") for c in self.emit.await_args_list))
        self.assertIsNone(budget.current())

    async def test_high_effort_can_rephrase_twice_in_isolated_prompts(self):
        planner = AsyncMock(side_effect=[
            '{"tool":"search","replan":true,"ids":[1]}', '{"query":"pressure transducer"}',
            '{"tool":"search","replan":true,"ids":[1]}', '{"query":"pressure gauge calibration"}',
            '{"tool":"answer","ids":[1]}',
        ])
        lookup = AsyncMock(return_value=[])
        initial = [result("example.org", "A pressure sensor measures pressure. PAGE_PRIVATE_MARKER")]
        with budget.turn("high"), patch.object(research, "_lookup", lookup):
            sources = await studio_agent.Agent(planner, self.emit).run(
                "Find pressure sensors", initial, ["pressure sensors"])
        self.assertEqual(sources, initial)
        self.assertEqual([c.args[0] for c in lookup.await_args_list],
                         ["pressure transducer", "pressure gauge calibration"])
        for call in planner.await_args_list[1::2]:
            self.assertNotIn("PAGE_PRIVATE_MARKER", call.args[0][1]["content"])


class ApprovedLinks(unittest.IsolatedAsyncioTestCase):
    async def test_follow_url_is_server_owned_and_site_limit_is_enforced(self):
        host = "https://example.org"
        source = result("example.org")
        initial = source["url"]
        official = host + "/technical/specifications"
        html = b"""
        <a href="/technical/specifications">Pressure sensor specifications</a>
        <a href="https://other.example/technical">External pressure specifications</a>
        <a href="/private/notes">Private sensor specifications</a>
        <a href="/download?%2574oken=abc">Pressure sensor datasheet</a>
        <a href="http://example.org/insecure">Insecure specification</a>
        <a href="/pressures#same">Pressure sensors</a>
        <template><a href="/script-link">Script specifications</a></template>
        <a hidden href="/hidden">Hidden pressure specifications</a>"""

        async def read(url, _question):
            if url == initial:
                research._remember_page(url, html, "utf-8")
                return "Pressure specifications can be found in the product documentation."
            if url == official:
                return "The operating pressure limit is exactly 15 bar for this sensor."
            self.fail(f"unexpected read {url}")

        planner = AsyncMock(side_effect=[
            '{"mode":"web","query":"pressure sensors"}',
            '{"tool":"follow","id":1,"link":1,"query":"operating pressure","url":"https://other.example/invented"}',
            '{"tool":"answer","ids":[2]}',
        ])
        emit = AsyncMock()
        with (budget.turn("none"), patch.object(research, "_lookup", AsyncMock(return_value=[source])),
              patch.object(research, "_read_page", side_effect=read) as reader):
            part, notice, question = await research.quick_search(
                "Find pressure specifications site:example.org", emit, planner, force=True,
                agent=studio_agent.Agent(planner, emit))
        self.assertEqual((notice, question), ("", None))
        self.assertEqual([c.args[0] for c in reader.await_args_list], [initial, official])
        state = json.loads(planner.await_args_list[1].args[0][1]["content"])
        self.assertEqual(state["fonti"][0]["collegamenti"],
                         [{"link": 1, "etichetta": "Pressure sensor specifications", "sito": "example.org"}])
        self.assertNotIn(official, planner.await_args_list[1].args[0][1]["content"])
        evidence = json.loads(part["text"].rsplit("\n", 1)[-1])
        self.assertEqual(evidence["fonti"][0]["url"], official)
        self.assertIn("15 bar", evidence["fonti"][0]["passaggi"])
        events = [c.args[0] for c in emit.await_args_list if c.args[0].get("action") == "follow"]
        self.assertEqual([(e["kind"], e["url"]) for e in events], [("selection", official)])
        self.assertIn("Apertura collegamento", events[0]["label"])

    async def test_follow_consumes_reading_budget_and_stops_link_chains(self):
        first = result("example.org")
        second = "https://example.org/docs"
        third = "https://example.org/appendix"
        planner = AsyncMock(side_effect=[
            '{"tool":"follow","id":1,"link":1,"query":"pressure data"}',
            '{"tool":"follow","id":2,"link":1,"query":"pressure data"}',
            '{"tool":"answer","ids":[2]}',
        ])

        async def read(url, _question):
            self.assertEqual(url, second)
            research._remember_page(url, f'<a href="{third}">Pressure data appendix</a>'.encode(), "utf-8")
            return "The pressure was 15 bar."

        @research._with_pages
        async def run(*, agent):
            research._remember_page(first["url"], b'<a href="/docs">Pressure data</a>', "utf-8")
            return await agent.run("Find pressure data", [first], ["pressure data"])

        with budget.turn("none") as current, patch.object(research, "_read_page", side_effect=read) as reader:
            selected = await run(agent=studio_agent.Agent(planner, AsyncMock()))
            self.assertEqual(current.used["reads"], 1)
            self.assertEqual(current.used["follows"], 1)
        self.assertEqual(reader.await_count, 1)
        self.assertEqual(selected[0]["url"], second)
        state = json.loads(planner.await_args_list[1].args[0][1]["content"])
        self.assertNotIn("follow", state["strumenti"])

    def test_explicit_base_is_used_and_an_unsafe_base_drops_relative_links(self):
        target = research._anchor_targets("https://example.org/catalog/item", (
            b'<base href="/support/"><a href="specs.html">Pressure specifications</a>', "utf-8"))
        self.assertEqual([item["url"] for item in target], ["https://example.org/support/specs.html"])
        rejected = research._anchor_targets("https://example.org/catalog/item", (
            b'<base href="http://localhost/"><a href="specs.html">Pressure specifications</a>', "utf-8"))
        self.assertEqual(rejected, [])
        self.assertEqual(research._anchor_targets("https://example.org", (
            b"<![BOGUS[malformed]]>", "utf-8")), [])


class ExplicitUrlReading(unittest.IsolatedAsyncioTestCase):
    async def test_quick_reads_exact_public_url_without_search_planning(self):
        target = "https://example.org/manual/pressure-instructions?page=2"
        read = AsyncMock(return_value="The maintenance manual specifies a pressure limit of 15 bar.")
        lookup, plan, emit = AsyncMock(), AsyncMock(), AsyncMock()
        text = f"Leggi [{target}]({target}) e riassumi i limiti di pressione."
        with (budget.turn("medium"), patch.object(research, "_read_page", read),
              patch.object(research, "_lookup", lookup)):
            part, notice, question = await research.quick_search(text, emit, plan)
        self.assertEqual((notice, question), ("", None))
        read.assert_awaited_once()
        self.assertEqual(read.await_args.args[0], target)
        self.assertNotIn("pressure-instructions", read.await_args.args[1])
        lookup.assert_not_awaited()
        plan.assert_not_awaited()
        payload = json.loads(part["text"].rsplit("\n", 1)[-1])
        self.assertEqual(payload["ricerche"], [])
        self.assertEqual(payload["fonti"][0]["url"], target)

    async def test_user_source_can_open_a_link_already_read_without_a_web_query(self):
        target = "https://example.org/manual/customized"
        cited = "https://example.org/standards"
        emit = AsyncMock()

        async def read(url, _focus):
            if url == target:
                research._remember_page(url, b'<a href="/standards">Pressure data</a>', "utf-8")
                return "This product has an associated engineering handbook on pressure."
            if url == cited:
                return "The operating pressure limit is exactly 15 bar."
            self.fail(f"unexpected read {url}")

        plan = AsyncMock(side_effect=[
            '{"tool":"follow","id":1,"link":1,"query":"pressure limit"}',
            '{"tool":"answer","ids":[2]}',
        ])
        lookup = AsyncMock()
        agent = studio_agent.Agent(plan, emit)
        # The second URL is part of code supplied for context; it cannot be opened.
        text = f"Read {target} and summarize pressure. Example: \x60fetch('https://other.example/unused')\x60"
        with (budget.turn("medium"), patch.object(research, "_read_page", side_effect=read) as reader,
              patch.object(research, "_lookup", lookup)):
            part, notice, question = await research.quick_search(text, emit, plan, agent=agent)
        self.assertEqual((notice, question), ("", None))
        self.assertEqual([call.args[0] for call in reader.await_args_list], [target, cited])
        lookup.assert_not_awaited()
        for call in plan.await_args_list:
            messages = str(call.args[0])
            self.assertNotIn("manual/customized", messages)
            self.assertNotIn("other.example", messages)
        evidence = json.loads(part["text"].rsplit("\n", 1)[-1])
        self.assertEqual([row["url"] for row in evidence["fonti"]], [target, cited])

    async def test_deep_reads_directly_without_searxng_and_keeps_site_scope(self):
        urls = ["https://example.org/about", "https://other.example/about"]
        read = AsyncMock(return_value="This is an approved official report about sensors.")
        plan, emit, lookup = AsyncMock(), AsyncMock(), AsyncMock()
        with (budget.turn("medium", deep=True), patch.object(research.tools, "_search_url", return_value=None),
              patch.object(research, "_read_page", read), patch.object(research, "_lookup", lookup)):
            part = await research.research(
                f"Leggi {urls[0]} e {urls[1]} site:example.org", emit, plan)
        self.assertEqual(read.await_args.args[0], urls[0])
        read.assert_awaited_once()
        plan.assert_not_awaited()
        lookup.assert_not_awaited()
        payload = json.loads(part["text"].rsplit("\n", 1)[-1])
        self.assertEqual([row["url"] for row in payload["fonti"]], urls[:1])

    async def test_prohibited_or_local_links_never_trigger_external_work(self):
        plan, emit, read, lookup = AsyncMock(), AsyncMock(), AsyncMock(), AsyncMock()
        with (budget.turn("medium"), patch.object(research, "_read_page", read),
              patch.object(research, "_lookup", lookup)):
            for text in (
                "Leggi https://127.0.0.1/admin",
                "Leggi https://example.org/page?%2574oken=sample",
                "Leggi https://example.org/.git/config",
                "Leggi https://example.org/page senza web",
                "Don't open https://example.org/page",
                "Converti il link https://example.org/page in Markdown",
                "Spiegami il codice seguente:\n\x60\x60\x60python\nfetch('https://example.org/page')\n\x60\x60\x60",
                "Leggi questo codice: \x60fetch('https://example.org/page')\x60",
            ):
                with self.subTest(text=text):
                    part, _, _ = await research.quick_search(text, emit, plan, force=True)
                    self.assertIsNone(part)
            await research.quick_search("Leggi https://example.org/page", emit, plan, has_files=True)
            await research.research("Leggi https://example.org/page", emit, plan, has_files=True)
            with self.assertRaisesRegex(ValueError, "URL HTTPS pubblici"):
                await research.research("Leggi https://localhost/private", emit, plan)
        plan.assert_not_awaited()
        read.assert_not_awaited()
        lookup.assert_not_awaited()

    async def test_direct_reads_share_the_turn_budget_and_ignore_sku_in_url(self):
        self.assertEqual(research._product_codes("Leggi https://epson.it/product/ef-22"), [])
        plan, emit = AsyncMock(), AsyncMock()
        read = AsyncMock(return_value="One of the requested pages was read.")
        limits = replace(budget._QUICK["none"], reads=1)
        with (patch.dict(budget._QUICK, none=limits), budget.turn("none"),
              patch.object(research, "_read_page", read)):
            part, _, _ = await research.quick_search(
                "Leggi https://example.org/first e https://example.org/second", emit, plan)
        self.assertIsNotNone(part)
        self.assertEqual(read.await_args.args[0], "https://example.org/first")
        read.assert_awaited_once()
        self.assertTrue(any(c.args[0].get("reason") == "reads" for c in emit.await_args_list))


class ReaderAdapters(unittest.IsolatedAsyncioTestCase):
    async def test_public_dns_validation_precedes_cache_read(self):
        cache = AsyncMock(return_value=(b"<p>Pressure calibration is documented.</p>", "utf-8"))
        dns = AsyncMock(side_effect=ValueError("private address"))
        with (budget.turn("high"), patch.object(research.studio_webcache, "get", cache),
              patch.object(research, "_pinned_address", dns)):
            self.assertEqual(await research._read_page("https://example.org/pressures", "pressure"), "")
        cache.assert_not_awaited()

    async def test_cache_hit_skips_fetch_and_uses_normal_passage_extraction(self):
        cache = AsyncMock(return_value=(
            b"<main><p>Pressure calibration is required every twelve months "
            b"according to the technical maintenance procedure.</p></main>", "utf-8"))
        with (budget.turn("medium"), patch.object(research.studio_webcache, "get", cache),
              patch.object(research, "_pinned_address", AsyncMock(return_value="93.184.216.34")),
              patch.object(research.httpx, "AsyncClient") as request):
            found = await research._read_page("https://example.org/pressures", "pressure calibration")
        self.assertIn("calibration is required", found)
        request.assert_not_called()

    async def test_renderer_only_runs_for_thin_app_and_only_raw_html_is_cached(self):
        import studio_render

        shell = b'<html><body><div id="root"></div><script src="/app.js"></script></body></html>'
        rendered = (
            "<html><body><main><p>Pressure calibration is required every twelve months "
            "according to the technical maintenance procedure.</p></main></body></html>"
        )
        renderer = AsyncMock(return_value=rendered)
        writer = AsyncMock(return_value=True)
        transport = httpx.MockTransport(lambda request: httpx.Response(
            200, content=shell, headers={"content-type": "text/html", "cache-control": "public, max-age=60"}))
        client = httpx.AsyncClient
        record = AsyncMock()

        @research._research_turn
        @research._with_pages
        async def read_turn(_question, _emit, *, agent):
            found = await research._read_page("https://example.org/pressures", "pressure calibration")
            found_again = await research._read_page("https://example.org/again", "pressure calibration")
            return found, found_again

        with (budget.turn("none"), patch.object(studio_render, "page", renderer),
              patch.object(research, "_pinned_address", AsyncMock(return_value="93.184.216.34")),
              patch.object(research.studio_webcache, "get", AsyncMock(return_value=None)),
              patch.object(research.studio_webcache, "put", writer),
              patch.object(research.httpx, "AsyncClient", side_effect=lambda **opts: client(transport=transport, **opts))):
            found, found_again = await read_turn("pressure calibration", record, agent=object())
        self.assertIn("calibration is required", found)
        self.assertEqual(found_again, "")
        renderer.assert_awaited_once()
        self.assertEqual(writer.await_count, 2)
        self.assertTrue(all(call.kwargs["complete"] and call.kwargs["body"] == shell
                            for call in writer.await_args_list))
        self.assertTrue(any(call.args[0].get("action") == "render_page" for call in record.await_args_list))


if __name__ == "__main__":
    unittest.main()
