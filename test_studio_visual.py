"""The shortcut must never outrank search, explicit deliverables or supplied code."""
import asyncio
import json
import unittest
from unittest.mock import AsyncMock, Mock, patch

import studio_visual as visual
from test_studio_rich import Job, checklist, diagram, encoded, form


def request(question, **overrides):
    opts = {"web": True, "auto_web": True, **overrides}
    job = Job(question, **opts)
    job.key, job.token, job.parts = (1, "chat"), "test", None
    job.db = Mock()
    job.db.progress.return_value = False
    return job


class VisualTest(unittest.IsolatedAsyncioTestCase):
    async def test_complete_flat_series_with_chart_and_table(self):
        job = request("Crea un grafico a linee e una tabella con questi dati: Gen 20, Feb 9,5, Mar 0. Titolo: Clienti.")
        with patch("studio_api.collect", AsyncMock()) as api:
            self.assertTrue(await visual.primary(job))
            api.assert_not_awaited()
        event, = job.reply["events"]
        plot, table = event["ui"]["blocks"]
        self.assertTrue(event["fallback"])
        self.assertFalse(job.reply["web"])
        self.assertEqual(plot["chartType"], "line")
        self.assertEqual(plot["data"], table["rows"])
        self.assertEqual([x["value"] for x in plot["data"]], [20, 9.5, 0])
        self.assertEqual(job.reply["content"].count("| Feb |"), 1)
        self.assertEqual(job.parts, [{"type":"text","text":job.text}])

    async def test_never_guess_or_mask_a_fact_request(self):
        for question in ("Fammi un grafico dei prezzi aggiornati da fonti ufficiali",
                         "Crea un grafico sui prezzi confrontando Camera XY-123 e ZY-666",
                         "Fammi un grafico a linee: Uno 3, Due ?, Tre 9",
                         "Crea un grafico: A 1, A 2, B 3", "Fammi un grafico: A 1, B 1.500",
                         "Scrivi il codice HTML per una checklist: A, B", "Fammi una checklist: apri https://example.com/",
                         "Prepara un modulo interattivo con password e nome",
                         "Fammi una checklist delle notizie di oggi: politica, sport"):
            with self.subTest(question=question):
                self.assertFalse(await visual.primary(request(question)))
        for job in (request("Crea un grafico: A 1, B 2", research=True),
                    request("Crea un grafico: A 1, B 2", auto_web=False),
                    request("Crea un grafico: A 1, B 2", style="code")):
            self.assertFalse(await visual.primary(job))

    async def test_ui_first_is_one_atomic_event_with_plain_text_alternative(self):
        job = request("Fammi una checklist interattiva con queste attività: Borsa, Libri")
        schema = {"version":"1.0", "blocks":[{"id":"lista","type":"checklist",
                  "items":[{"id":"a","label":"Borsa"},{"id":"b","label":"Libri","checked":True}]}]}
        with patch("studio_api.collect", AsyncMock(return_value=json.dumps(schema))) as collect:
            self.assertTrue(await visual.primary(job))
        collect.assert_awaited_once()
        self.assertTrue(job.visual_attempted)
        self.assertEqual([e.get("action") for e in job.reply["events"]], ["compose","render"])
        self.assertEqual(job.reply["content"], "- [ ] Borsa\n- [x] Libri")

    async def test_interactive_diagram_does_not_imply_a_form(self):
        job = request("Mostrami un diagramma interattivo qui: Ingresso → Controllo.")
        with patch("studio_api.collect", AsyncMock(return_value=encoded(diagram()))) as model:
            self.assertTrue(await visual.primary(job))
        model.assert_awaited_once()
        self.assertIn("- Ingresso → Controllo", job.reply["content"])

    async def test_explicit_chart_and_three_controls_share_one_grid_in_request_order(self):
        job = request("Crea qui in chat un pannello con questi quattro elementi. "
                      "Grafico a linee: Lun 20, Mar 35, Mer 28, Gio 65, Ven 85. "
                      "Configuratore con cursori CPU da 2 a 16 e RAM da 4 a 64 GB, iniziali 4 e 8. "
                      "Checklist: backend, database, deploy. Diagramma: LLM → Search e LLM → Browser.")
        controls = {"id": "panel", "type": "form", "fields": [
            {"id": "cpu", "type": "slider", "label": "CPU", "min": 2, "max": 16, "step": 1, "value": 4},
            {"id": "ram", "type": "slider", "label": "RAM", "min": 4, "max": 64, "step": 1, "value": 8, "unit": "GB"}]}
        tasks = {"id": "plot", "type": "checklist", "items": [
            {"id": label, "label": label} for label in ("backend", "database", "deploy")]}
        flow = {"id": "flow", "type": "diagram", "nodes": [{"id": label.lower(), "label": label}
                for label in ("LLM", "Search", "Browser")],
                "edges": [{"from": "llm", "to": "search"}, {"from": "llm", "to": "browser"}]}
        with patch("studio_api.collect", AsyncMock(return_value=encoded(flow, tasks, controls))) as model:
            self.assertTrue(await visual.primary(job))
        model.assert_awaited_once()
        prompt = model.await_args.args[4]
        chosen = json.loads(prompt[1]["content"])["richiesta"]
        self.assertIn("cursori CPU da 2 a 16", chosen)
        self.assertIn("LLM → Search", chosen)
        self.assertNotIn("Lun 20", chosen)
        self.assertNotIn("\nchart ", prompt[0]["content"])

        event, = job.reply["events"]
        panel, = event["ui"]["blocks"]
        self.assertEqual((panel["type"], panel["columns"]), ("grid", 2))
        self.assertEqual([b["type"] for b in panel["children"]], ["chart", "form", "checklist", "diagram"])
        plot, sliders, checkable, graph = panel["children"]
        self.assertEqual([p["value"] for p in plot["data"]], [20, 35, 28, 65, 85])
        self.assertEqual(sliders["fields"], controls["fields"])
        self.assertEqual(checkable["items"], tasks["items"])
        self.assertEqual(graph["edges"], flow["edges"])
        self.assertEqual(len({b["id"] for b in [panel, *panel["children"]]}), 5)
        for value in ("| Mar | 35 |", "**RAM** · 8 GB (4–64)", "- [ ] backend", "- LLM → Search", "- LLM → Browser"):
            self.assertIn(value, job.reply["content"])
        self.assertEqual(job.db.progress.call_args.kwargs["parts"], [{"type": "text", "text": job.text}])
        self.assertFalse(job.reply["web"])

    async def test_panel_without_chart_preserves_order_for_headings_and_inline_requests(self):
        for question in ("Crea un pannello qui in chat:\n1. **Checklist interattiva**: Controllo dei dati.\n"
                         "2. **Configuratore**: slider larghezza 0,1–1 m, nome e modalità.",
                         "Crea qui un pannello con una checklist di attività: controlli, dati e un configuratore "
                         "con cursore da 0,1 a 1 m."):
            with self.subTest(question=question):
                job = request(question)
                with patch("studio_api.collect", AsyncMock(return_value=encoded(form(), checklist()))) as model:
                    self.assertTrue(await visual.primary(job))
                model.assert_awaited_once()
                event, = job.reply["events"]
                panel, = event["ui"]["blocks"]
                self.assertEqual([b["type"] for b in panel["children"]], ["checklist", "form"])
                self.assertIn("**Larghezza** · 0.3 m (0.1–1)", job.reply["content"])
                self.assertIn("Opzioni: Sport, Eco", job.reply["content"])

    async def test_plain_chart_and_table_panel_has_no_model_call_or_duplicate_export_data(self):
        job = request("Crea un pannello con Grafico a barre: A 7, B 12; Tabella con gli stessi dati.")
        with patch("studio_api.collect", AsyncMock()) as api:
            self.assertTrue(await visual.primary(job))
        api.assert_not_awaited()
        event, = job.reply["events"]
        plot, table = event["ui"]["blocks"][0]["children"]
        self.assertEqual(plot["data"], table["rows"])
        self.assertEqual(job.reply["content"].count("| B | 12 |"), 1)

    async def test_incomplete_or_external_panel_reaches_regular_flow_without_a_partial_event(self):
        for question in ("Crea un pannello. Grafico: Lun 8, Mar ?. Checklist: attività, dati.",
                         "Crea un pannello. Grafico: Lun 8, Mar 5. Checklist interattiva: . Diagramma: A → B.",
                         "Crea un pannello. Checklist: accesso, storage. Diagramma: LLM → Search. Cerca sul web.",
                         "Crea un pannello. Grafico: Lun 8, Mar 5. Diagramma: LLM → Search online.",
                         "Crea un pannello. Grafico: Lun 8, Mar 5. Checklist: accesso, storage. Esporta un CSV.",
                         "Crea un pannello scaricabile. Checklist: accesso, storage. Diagramma: A → B."):
            with self.subTest(question=question):
                job = request(question)
                with patch("studio_api.collect", AsyncMock()) as model:
                    self.assertFalse(await visual.primary(job))
                model.assert_not_awaited()
                self.assertFalse(job.emitted)
                self.assertTrue(job.reply["web"])
        job = request("Crea un pannello. Grafico: Lun 8, Mar 5. Checklist: accesso. Diagramma: A → B.")
        with patch("studio_api.collect", AsyncMock(return_value=encoded(diagram()))) as model:
            self.assertFalse(await visual.primary(job))
        self.assertEqual(model.await_count, 2)
        self.assertFalse(job.emitted)

    def test_outline_visits_nested_cards_and_rows(self):
        alternative = visual._outline({"blocks": [{"id": "grid", "type": "grid", "columns": 2, "children": [
            {"id": "card", "type": "card", "title": "Operazioni", "children": [
                {"id": "row", "type": "row", "children": [checklist(), diagram()]}]}]}]})
        self.assertIn("**Operazioni**", alternative)
        self.assertIn("- [ ] Controlla i dati", alternative)
        self.assertIn("- Ingresso → Controllo", alternative)

    async def test_failed_composition_falls_back_without_rendering_or_mislabelled_answer(self):
        job = request("Disegna un diagramma qui: un padre e due figli.")
        with patch("studio_api.collect", AsyncMock(return_value="{}")) as collect:
            self.assertFalse(await visual.primary(job))
        self.assertEqual(collect.await_count, 2)
        self.assertTrue(job.visual_attempted)
        self.assertTrue(job.reply["web"])
        self.assertFalse(job.reply["content"])
        self.assertFalse(any(ev.get("kind") == "rich" for ev in job.reply["events"]))

    async def test_stop_wins_before_commit(self):
        job = request("Mostrami la lista dei file di questa chat")
        job.db.progress.return_value = True
        with self.assertRaises(asyncio.CancelledError):
            await visual.primary(job)
        self.assertFalse(job.emitted)
