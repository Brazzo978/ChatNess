"""Offline tests for the Rich Chat wire contract and the resident model adapter."""

import asyncio
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

import studio_api
import studio_rich as rich


def encoded(*blocks):
    return json.dumps({"version": "1.0", "blocks": list(blocks)}, ensure_ascii=False)


def diagram():
    return {"id": "flow", "type": "diagram", "title": "Flusso", "nodes": [{"id": "one", "label": "Ingresso"},
            {"id": "two", "label": "Controllo"}], "edges": [{"from": "one", "to": "two"}]}


def checklist():
    return {"id": "steps", "type": "checklist", "items": [{"id": "first", "label": "Controlla i dati"}]}


def chart(*refs):
    block = {"id": "trend", "type": "chart", "chartType": "line", "xKey": "month",
             "series": [{"dataKey": "mb", "label": "MB"}],
             "data": [{"month": "Gen", "mb": 12}, {"month": "Feb", "mb": -3}]}
    if refs:
        block["sourceRefs"] = list(refs)
    return block


def download(size=100, speed=100, efficiency=90):
    return {"id": "download", "type": "widget", "component": "download_calculator",
            "props": {"fileSizeGB": size, "speedMbps": speed, "efficiency": efficiency}}


def form():
    return {"id": "config", "type": "form", "title": "Impostazioni",
            "fields": [{"id": "width", "type": "slider", "label": "Larghezza", "value": 0.3,
                        "min": 0.1, "max": 1, "step": 0.1, "unit": "m"},
                       {"id": "mode", "type": "radio", "label": "Modalità", "value": "sport",
                        "options": [{"label": "Sport", "value": "sport"}, {"label": "Eco", "value": "eco"}]},
                       {"id": "silent", "type": "checkbox", "label": "Silenzioso", "value": True},
                       {"id": "name", "type": "text", "label": "Nome", "value": "", "placeholder": "Nome breve"}]}


def number_event(number, url="https://example.org/report"):
    return {"kind": "result", "label": "Dati", "n": number, "url": url, "full": True}


class Job:
    g = actor = profile = model = None
    rich = True
    files = ()

    def __init__(self, question, answer="", **reply):
        self.text = question
        self.reply = {"content": answer, "style": "auto", "events": [], **reply}
        self.emitted = []

    async def emit(self, event):
        self.emitted.append(event)
        if event.get("type") == "delta":
            self.reply["content"] += event["text"]
        else:
            self.reply["events"].append(event)


class RichPayloadTest(unittest.TestCase):
    def test_registered_shapes_roundtrip(self):
        preview = {"id": "preview", "type": "preview", "language": "html", "content": "<main>Testo</main>"}
        table = {"id": "table", "type": "table", "columns": [{"key": "mid", "label": "Misura"}],
                 "rows": [{"mid": 4}, {"mid": None}]}
        column = {"id": "grid", "type": "grid", "columns": 2, "children": [table, chart(1)]}
        card = {"id": "card", "type": "card", "children": [form(), checklist(), diagram(), column]}
        metric = {"id": "eta", "type": "metric", "label": "Efficienza", "value": 90, "unit": "%"}
        visible = {"id": "intro", "type": "markdown", "content": "Puoi variare i **dati iniziali**."}
        workspace = {"id": "files", "type": "workspace"}
        sources = {"id": "sources", "type": "sources", "sourceRefs": [1]}
        row = {"id": "row", "type": "row", "children": [metric, preview, workspace, sources, visible]}
        blocks = [download(0.5, 10_000, 40), card, row]
        self.assertEqual(rich.parse_payload(encoded(*blocks), source_refs={1}), {"version": "1.0", "blocks": blocks})
        self.assertEqual(rich.parse_payload(encoded(visible))["blocks"], [visible])
        self.assertEqual(rich.parse_payload("```json\n" + encoded() + "\n```")["blocks"], [])

    def test_schema_is_a_copy(self):
        original = rich.schema()
        original["properties"]["version"]["enum"].append("2.0")
        self.assertEqual(rich.schema()["properties"]["version"]["enum"], ["1.0"])

    def test_rejects_malformed_nonfinite_and_unknown_version(self):
        for raw in ('{"version":"1.0","version":"1.0","blocks":[]}',
                    '{"version":"2.0","blocks":[]}', '{"version":"1.0","blocks":[],"debug":true}',
                    encoded(download(speed=float("inf"))), encoded(download(size=float("nan"))),
                    encoded(download()).replace('"speedMbps": 100', '"speedMbps": 1e500'),
                    "unused\n" + encoded(download()), "{} " * 22_000):
            with self.subTest(raw=raw[:90]), self.assertRaises(rich.Invalid):
                rich.parse_payload(raw)

    def test_rejects_arbitrary_actions_and_unsafe_markup(self):
        blocks = [dict(form(), submitAction={"command": "run_shell"}),
                  dict(download(), component="unregistered"), dict(download(size=True)),
                  dict(download(), props={"fileSizeGB": 100, "speedMbps": 100, "efficiency": 90, "html": "x"}),
                  {"id": "files", "type": "workspace", "chatId": "other-chat"},
                  {"id": "files", "type": "workspace", "path": "other/path"},
                  {"id": "script", "type": "markdown", "content": "<script>alert(1)</script>"},
                  {"id": "script", "type": "markdown", "content": "[link](javascript:alert(1))"},
                  {"id": "script", "type": "markdown", "content": "&lt;img src=x onerror=alert(1)&gt;"},
                  {"id": "script", "type": "markdown", "content": "[guide]: https://example.org"},
                  {"id": "danger", "type": "text", "content": "text\u202a"}]
        for block in blocks:
            with self.subTest(block=block), self.assertRaises(rich.Invalid):
                rich.parse_payload(encoded(block))

    def test_nested_limits_and_duplicate_identifiers(self):
        block = checklist()
        for depth in range(rich.MAX_DEPTH):
            block = {"id": f"level-{depth}", "type": "card", "children": [block]}
        with self.assertRaisesRegex(rich.Invalid, "block_budget"):
            rich.parse_payload(encoded(block))
        with self.assertRaisesRegex(rich.Invalid, "duplicate_block_id"):
            rich.parse_payload(encoded(checklist(), {"id": "card", "type": "card", "children": [checklist()]}))
        with self.assertRaisesRegex(rich.Invalid, "byte_budget"):
            rich.parse_payload(encoded(*({"id": f"preview-{i}", "type": "preview", "content": "è" * 6000}
                                         for i in range(6))))

    def test_rejects_semantic_errors_and_prototype_keys(self):
        invalid_step, missing_option, duplicate_form = form(), form(), form()
        invalid_step["fields"][0]["value"] = 0.31
        missing_option["fields"][1]["value"] = "missing"
        duplicate_form["fields"][1]["id"] = duplicate_form["fields"][0]["id"]
        invalid_edge = diagram()
        invalid_edge["edges"][0]["from"] = "ghost"
        invalid_chart = chart()
        invalid_chart["data"][0]["mb"] = "12"
        wrong_key = {"id": "unsafe", "type": "table", "columns": [{"key": "__proto__", "label": "key"}],
                     "rows": [{"__proto__": "value"}]}
        for block in (invalid_step, missing_option, duplicate_form, invalid_edge, invalid_chart, wrong_key):
            with self.subTest(block=block), self.assertRaises(rich.Invalid):
                rich.parse_payload(encoded(block))

    def test_source_reference_is_explicit_and_never_uses_payload_url(self):
        block = {"id": "cite", "type": "sources", "sourceRefs": [2]}
        with self.assertRaisesRegex(rich.Invalid, "unknown_source"):
            rich.parse_payload(encoded(block), source_refs={1})
        with self.assertRaisesRegex(rich.Invalid, "block_shape"):
            rich.parse_payload(encoded(dict(block, url="https://example.org")), source_refs={2})
        self.assertEqual(rich.parse_payload(encoded(block), source_refs={2})["blocks"], [block])


class RichAdapterTest(unittest.IsolatedAsyncioTestCase):
    async def test_plain_content_chart_without_evidence_and_existing_table_use_no_model(self):
        ordinary_table = "| Mese | MB |\n|---|---|\n|Gen|12|\n|Feb|3|"
        cases = [Job("Ciao", "Ciao!"), Job("Fammi un grafico", "Il totale è 12.", style="chart"),
                 Job("Confronta i dati in tabella", ordinary_table),
                 Job("Fammi una checklist, solo testo", "Ecco il testo."),
                 Job("Prepara una checklist", "Che dati?", clarification={"question": "Che dati?"}),
                 Job("Prepara un diagramma", "File disponibile", events=[{"kind": "workspace"}])]
        with patch.object(studio_api, "collect", new_callable=AsyncMock) as model:
            for job in cases:
                self.assertFalse(await rich.maybe_run(job), job.text)
                self.assertEqual(job.emitted, [])
            model.assert_not_awaited()

    async def test_interactive_table_is_useful_even_with_markdown_fallback(self):
        job = Job("Fammi una tabella ordinabile", "| Mese | MB |\n|---|---|\n|Gen|12|")
        table = {"id": "data", "type": "table", "columns": [{"key": "mb", "label": "MB"}], "rows": [{"mb": 12}]}
        with patch.object(studio_api, "collect", new=AsyncMock(return_value=encoded(table))) as model:
            self.assertTrue(await rich.maybe_run(job))
            model.assert_awaited_once()
        self.assertEqual(job.emitted[0]["ui"]["blocks"], [table])

    async def test_model_can_abstain_and_render_exactly_once(self):
        job = Job("Fammi una checklist", "Prima controlla i dati.")
        with patch.object(studio_api, "collect", new=AsyncMock(side_effect=[encoded(), encoded(checklist())])) as model:
            self.assertFalse(await rich.maybe_run(job))
            self.assertTrue(await rich.maybe_run(job))
            self.assertFalse(await rich.maybe_run(job))
            self.assertEqual(model.await_count, 2)
        self.assertEqual(len(job.emitted), 1)
        self.assertEqual(job.emitted[0]["ui"]["blocks"], [checklist()])
        self.assertEqual(job.reply["content"], "Prima controlla i dati.")

    async def test_local_repair_never_sends_previous_output_and_salvages_valid_block(self):
        job = Job("Fammi una checklist", "Prima controlla i dati.")
        raw = encoded(checklist(), {"id": "bad", "type": "run_shell", "data": "PRIVATE-ATTEMPT"})
        with patch.object(studio_api, "collect", new=AsyncMock(side_effect=[raw, "{"])) as model:
            self.assertTrue(await rich.maybe_run(job))
            self.assertEqual(model.await_count, rich.MAX_ATTEMPTS)
            retry_messages = model.await_args.args[4]
            self.assertIn("block_shape", retry_messages[0]["content"])
            self.assertNotIn("PRIVATE-ATTEMPT", str(retry_messages))
        valid, unavailable = job.emitted[0]["ui"]["blocks"]
        self.assertEqual(valid, checklist())
        self.assertEqual(unavailable["content"], "Visualizzazione non disponibile.")
        self.assertNotIn("PRIVATE-ATTEMPT", str(job.emitted))

    async def test_chart_cannot_reassign_points_or_cite_unrelated_turn_results(self):
        job = Job("Fammi un grafico dei dati", "| Mese | MB |\n|---|---|\n|Gen|12 [1]|\n|Feb|- € 3 [2]|",
                  events=[number_event(1), number_event(2), number_event(3)])
        wrong = chart(1, 2)
        wrong["data"] = [{"month": "Gen", "mb": -3}, {"month": "Feb", "mb": 12}]
        with patch.object(studio_api, "collect", new=AsyncMock(side_effect=[encoded(wrong), encoded(chart(3))])):
            self.assertFalse(await rich.maybe_run(job))
            self.assertEqual(job.emitted, [])
        corrected = chart(1, 2)
        with patch.object(studio_api, "collect", new=AsyncMock(return_value=encoded(corrected))) as model:
            self.assertTrue(await rich.maybe_run(job))
            model.assert_awaited_once()
        self.assertEqual(job.emitted[0]["ui"]["blocks"], [corrected])

    async def test_only_unique_safe_event_sources_reach_model(self):
        events = [number_event(1), number_event(2, "https://127.0.0.1/"), number_event(3),
                  number_event(3, "javascript:alert(1)"), {"kind": "tool", "n": 4, "url": "https://example.org/"}]
        job = Job("Mostrami le fonti", "Fonte [1]", events=events)
        block = {"id": "cited", "type": "sources", "sourceRefs": [1]}
        with patch.object(studio_api, "collect", new=AsyncMock(return_value=encoded(block))) as model:
            self.assertTrue(await rich.maybe_run(job))
            prompt = model.await_args.args[4]
            data = json.loads(prompt[1]["content"])
            self.assertEqual(data["riferimenti_disponibili"], [1])
            self.assertNotIn("https://example.org", str(prompt))

    async def test_failure_retains_answer_and_cancellation_propagates(self):
        job = Job("Mostrami una checklist", "Testo già disponibile.")
        with patch.object(studio_api, "collect", new=AsyncMock(side_effect=studio_api.Failure("secret"))) as model:
            self.assertFalse(await rich.maybe_run(job))
            model.assert_awaited_once()
        with patch.object(studio_api, "collect", new=AsyncMock(side_effect=asyncio.CancelledError)):
            with self.assertRaises(asyncio.CancelledError):
                await rich.maybe_run(job)
        self.assertEqual(job.reply["content"], "Testo già disponibile.")
        self.assertEqual(job.emitted, [])


class DirectTransferTest(unittest.IsolatedAsyncioTestCase):
    async def test_explicit_download_uses_correct_default_efficiency_and_never_calls_model(self):
        job = Job("Quanto impiego a scaricare un file da 100 GB con 100 Mbps?", web=True, auto_web=True)
        with patch.object(studio_api, "collect", new_callable=AsyncMock) as model:
            self.assertTrue(await rich.direct(job))
            model.assert_not_awaited()
        self.assertFalse(job.reply["web"])
        self.assertTrue(job.reply["auto_web"])
        self.assertIn("2 ore, 28 minuti e 9 secondi", job.reply["content"])
        self.assertIn("2 ore, 13 minuti e 20 secondi", job.reply["content"])
        self.assertEqual(job.reply["events"][0]["ui"]["blocks"], [download()])

    async def test_megabytes_gigabits_decimal_comma_and_explicit_efficiency(self):
        job = Job("Quanto tempo serve per scaricare 500 MB a 2,5 Gbps con efficienza del 80%?")
        self.assertTrue(await rich.direct(job))
        self.assertIn("2 secondi", job.reply["content"])
        self.assertIn("0,5 GB", job.reply["content"])
        self.assertEqual(job.reply["events"][0]["ui"]["blocks"], [download(0.5, 2500, 80)])
        english = Job("How long does it take to download 2 TB at 10 Gbps with 100% efficiency?")
        self.assertTrue(await rich.direct(english))
        self.assertIn("26 minutes and 40 seconds", english.reply["content"])
        self.assertEqual(english.reply["events"][0]["ui"]["blocks"], [download(2000, 10_000, 100)])

    async def test_web_product_multiple_quantities_and_partial_transfer_remain_normal_turns(self):
        base = "Quanto tempo serve per scaricare 100 GB a 100 Mbps?"
        cases = [Job(base, web=True, auto_web=False), Job(base, research=True),
                 Job("Cerca sul web quanto tempo serve per scaricare 100 GB a 100 Mbps"),
                 Job("Quanto tempo serve per scaricare 100 GB a 100 Mbps con un router TP-Link?"),
                 Job("Quanto tempo serve per scaricare 100 GB tra 100 e 200 Mbps?"),
                 Job("Quanto tempo serve per scaricare 100 GB a 100 Mbps al 90%?"),
                 Job("Quanto tempo serve per scaricare metà di 100 GB a 100 Mbps?"),
                 Job("Quanto tempo serve per scaricare 1.000 GB a 100 Mbps?"),
                 Job("Quanto tempo serve per scaricare 100 GB a 100 Mbps? Come funziona TCP?"),
                 Job("Quanto tempo serve per scaricare 100 GB a 0 Mbps?")]
        for job in cases:
            with self.subTest(question=job.text, options=job.reply):
                self.assertFalse(await rich.direct(job))
                self.assertFalse(job.emitted)

    async def test_disabled_or_out_of_widget_range_keeps_real_text(self):
        job = Job("Quanto tempo serve per scaricare 100 GB a 100 Mbps?")
        with patch.dict("os.environ", {"STUDIO_RICH_ENABLED": "0"}):
            self.assertTrue(await rich.direct(job))
        self.assertFalse(job.reply["events"])
        self.assertTrue(job.reply["content"])
        small = Job("Quanto tempo serve per scaricare 0,5 MB a 10 Mbps?")
        self.assertTrue(await rich.direct(small))
        self.assertIn("meno di un secondo", small.reply["content"])
        self.assertFalse(small.reply["events"])

    async def test_store_reopens_text_and_widget_and_retry_rebuilds_one_event(self):
        with tempfile.TemporaryDirectory() as directory:
            store = studio_api.Store(Path(directory) / "chat.sqlite")
            chat = store.chats((1, None), "POST")["id"]
            key = (1, chat)
            job = Job("Quanto impiego a scaricare 100 GB a 100 Mbps?", web=True, auto_web=True, role="assistant")
            store.begin(key, "initial", "request-one", "send", job.text, [], job.reply)
            self.assertTrue(await rich.direct(job))
            store.finish(key, "initial", dict(job.reply, status="done"))

            stored = store.chats(key, "GET")["messages"][-1]
            self.assertEqual(stored["content"], job.reply["content"])
            self.assertEqual(stored["events"], job.reply["events"])
            self.assertEqual(store.context(key), [{"role": "user", "content": job.text},
                                                  {"role": "assistant", "content": job.reply["content"]}])

            retry = Job("ignored", role="assistant")
            retry.text, parts = store.begin(key, "retry", "request-two", "retry", retry.text, [], retry.reply)
            self.assertIsNone(parts)
            self.assertEqual(retry.text, job.text)
            self.assertTrue(await rich.direct(retry))
            store.finish(key, "retry", dict(retry.reply, status="done"))
            self.assertEqual(store.chats(key, "GET")["messages"][-1]["events"], stored["events"])
