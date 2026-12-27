"""Exercise the workspace through Studio's ASGI app with a fake model and VM."""

import asyncio
import base64
from collections import deque
import hashlib
import json
import os
import unittest
from unittest.mock import AsyncMock, patch

import httpx

import studio_labnet
import studio_research
import studio_vm
import test_studio


def result(*files, log="", ok=True):
    return {"kind": "result", "ok": ok, "log": log, "files": [
        {"name": name, "data": base64.b64encode(data).decode("ascii")} for name, data in files
    ]}


def vm_inputs(call):
    return {row["name"]: base64.b64decode(row["data"]) for row in call.args[0]["files"]}


class WorkspaceTest(unittest.IsolatedAsyncioTestCase):
    api = test_studio.StudioTest.api
    ask = test_studio.StudioTest.ask
    new = test_studio.StudioTest.new

    async def asyncSetUp(self):
        self.answers = deque()
        self.model = []
        await test_studio.StudioTest.asyncSetUp(self)
        self.enterContext(patch.dict(os.environ, CHAT_SEARXNG_URL="http://127.0.0.1:8081/search"))
        self.enabled = self.enterContext(patch.object(studio_vm, "enabled", return_value=True))
        self.vm = self.enterContext(patch.object(studio_vm, "run", new_callable=AsyncMock))
        self.search = self.enterContext(patch.object(studio_research, "quick_search", new_callable=AsyncMock,
                                                     side_effect=AssertionError("Unexpected web search")))
        self.deep = self.enterContext(patch.object(studio_research, "research", new_callable=AsyncMock,
                                                   side_effect=AssertionError("Unexpected deep research")))
        self.download = self.enterContext(patch.object(studio_labnet.Reader, "_download", new_callable=AsyncMock,
                                                       side_effect=AssertionError("Unexpected web download")))

    async def upstream(self, request):
        if request.url.path != "/v1/chat/completions":
            return await test_studio.StudioTest.upstream(self, request)
        self.assertNotIn("cookie", request.headers)
        self.assertEqual(request.headers["authorization"], "Bearer fake-c")
        self.model.append(json.loads(request.content))
        if not self.answers:
            raise AssertionError("Unexpected inference request")
        event = {"choices": [{"delta": {"content": self.answers.popleft()}}]}
        return httpx.Response(200, content=(f"data: {json.dumps(event)}\n\ndata: [DONE]\n\n").encode())

    async def turn(self, path, text="", status="done", *, files=None, **fields):
        form = {"text": (None, text), **{key: (None, value) for key, value in fields.items()}}
        if files is not None:
            form["files"] = files
        return self.stream_events(await self.api(path + "/send", "POST", files=form), status)

    def stream_events(self, response, status):
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers["content-type"], "application/x-ndjson")
        events = [json.loads(line) for line in response.text.splitlines()]
        self.assertEqual(events[-1], {"type": "done", "status": status}, events)
        return events

    async def files(self, path):
        response = await self.api(path + "/workspace")
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["files"]

    def context(self, attempt=-1):
        return json.loads(self.model[attempt]["messages"][1]["content"])

    def actions(self, events):
        return [event["action"] for event in events if event.get("kind") == "workspace"]

    async def test_inline_table_and_code_stay_in_chat(self):
        path = await self.new()
        self.answers.append("| Mese | Visite |\n|---|---|\n| Gennaio | 10 |\n\n~~~python\nprint(10+20+12)\n~~~")
        events = await self.turn(path, "Crea una tabella Markdown a due colonne Mese e Visite con Gennaio 10, "
                                 "Febbraio 20, Marzo 12. Dopo la tabella aggiungi un blocco di codice python "
                                 "che esegue print(10+20+12).")
        self.assertEqual(self.actions(events), [])
        self.vm.assert_not_awaited()
        self.assertEqual(len(self.model), 1)
        self.assertIn("print(10+20+12)", (await self.api(path)).json()["messages"][-1]["content"])

    def test_inline_format_is_not_a_file_or_an_execution_request(self):
        from studio_workspace import _direct, _format_scope
        for request in ("Crea una tabella in Markdown e aggiungi un esempio di codice.",
                        "Genera una sezione in formato Markdown con un titolo.",
                        "Restituisci solo JSON e aggiungi un campo data.",
                        "Create a Markdown table. Add a Python code block.",
                        "Fammi un esempio di HTML in chat con un blocco di codice."):
            self.assertFalse(_direct(request), request)
            self.assertFalse(_format_scope(request, False)[0], request)
        for request in ("Crea un file Markdown con una tabella.",
                        "Genera una tabella Markdown scaricabile.",
                        "Crea una tabella Markdown e un PDF.",
                        "Salva la tabella Markdown in note.md",
                        "Write a Markdown table and save this file as table.md.",
                        "Esegui il codice Python e mostra una tabella Markdown.",
                        "/lab Restituisci solo JSON"):
            self.assertTrue(_direct(request), request)
        self.assertTrue(_format_scope("Analizza il CSV e mostra una tabella Markdown.", False)[0])

    async def test_inline_execution_may_return_stdout_without_a_file(self):
        self.answers.append("print(35)")
        self.vm.return_value = result(log="35")
        events = await self.turn(await self.new(), "Esegui il codice Python e crea una tabella Markdown in chat.")
        self.assertEqual(self.actions(events), ["start", "run", "finish"])
        self.vm.assert_awaited_once()

    async def test_lab_executes_program_and_shows_stdout(self):
        path = await self.new()
        self.answers.append("```python\nprint(19 * 23)\n```")
        self.vm.return_value = result(log="437")

        events = await self.turn(path, "/lab Calcola 19 per 23")

        request = self.vm.await_args.args[0]
        self.assertEqual(request, {"code": "print(19 * 23)", "files": [], "sources": []})
        self.assertEqual(self.context()["incarico"], "Calcola 19 per 23")
        self.assertEqual(self.actions(events), ["start", "run", "finish"])
        stored = (await self.api(path)).json()["messages"][-1]
        self.assertEqual(stored["status"], "done")
        self.assertTrue(stored["workspace"])
        self.assertIn("437", stored["content"])
        self.assertNotIn("print(", stored["content"])
        self.assertEqual(await self.files(path), [])

    async def test_new_file_with_following_formatting_steps_needs_no_previous_input(self):
        path = await self.new()
        self.answers.extend(("print('ok')","print('ok')"))
        self.vm.side_effect = (result(("first.csv",b"old")),result(("data.csv",b"new")))
        await self.turn(path,"Crea un CSV con il riepilogo.")
        events = await self.turn(path,"Crea un CSV scaricabile data.csv con le colonne Giorno e Ore. Aggiungi un totale nel foglio e verifica le statistiche.")
        self.assertIn("finish",self.actions(events))
        self.assertEqual(vm_inputs(self.vm.await_args), {})
        from studio_workspace import _format_scope
        for request in ("Crea un Excel scaricabile vendite.xlsx. Aggiungi un grafico nel foglio.",
                        "Create a new workbook and add a chart.", "Genera una presentazione e aggiungi tre slide."):
            self.assertFalse(_format_scope(request,False)[0],request)
        for request in ("Crea un Excel dal file precedente e aggiungi una colonna.",
                        "Estrai dal PDF e crea un foglio Excel con un grafico.",
                        "Crea un Excel confrontando i file e aggiungi un grafico.",
                        "Aggiorna il foglio e crea un CSV."):
            self.assertTrue(_format_scope(request,False)[0],request)

    async def test_natural_file_creation_list_secure_download_and_clear(self):
        path = await self.new()
        other_chat = await self.new()
        name, data = "Città 2026.csv", "città,totale\nComo,3\n".encode()
        self.answers.append("print('CSV pronto')")
        self.vm.return_value = result((name, data), log="1 riga verificata")

        events = await self.turn(path, "Crea un CSV con il riepilogo delle città")

        finish = next(event for event in events if event.get("action") == "finish")
        file, = await self.files(path)
        self.assertEqual(finish["files"], [file])
        self.assertEqual((file["name"], file["size"], file["sha256"]),
                         (name, len(data), hashlib.sha256(data).hexdigest()))
        relative = f"{path}/workspace/{file['id']}"
        download = await self.api(relative)
        self.assertEqual((download.status_code, download.content), (200, data))
        self.assertEqual(download.headers["content-disposition"], "attachment; filename*=UTF-8''Citt%C3%A0%202026.csv")
        self.assertEqual(download.headers["content-type"], "application/octet-stream")
        self.assertIn("no-store", download.headers["cache-control"])
        self.assertEqual(download.headers["x-content-type-options"], "nosniff")
        self.assertIn("sandbox", download.headers["content-security-policy"])
        self.assertEqual((await self.api(relative, uid=2)).status_code, 404)
        self.assertEqual((await self.api(f"{other_chat}/workspace/{file['id']}")).status_code, 404)
        self.assertEqual((await self.api(path + "/workspace", uid=2)).status_code, 404)
        self.assertEqual((await self.api(path + "/workspace", "DELETE", uid=2)).status_code, 404)
        self.assertEqual((await self.ui.get("/chat-api/" + relative)).status_code, 401)
        deleted = await self.api(path + "/workspace", "DELETE")
        self.assertEqual(deleted.json(), {"ok": True, "count": 1})
        self.assertEqual((await self.api(relative)).status_code, 404)
        self.assertEqual(await self.files(path), [])

    async def test_explanation_stays_in_chat_and_ambiguous_analysis_uses_model_router(self):
        path = await self.new()
        self.answers.extend(("Un CSV separa i campi con virgole.", '{"mode":"workspace"}', "print('21 righe')"))
        self.vm.return_value = result(log="21 righe")

        explain = await self.turn(path, "Come posso creare un file CSV?")
        self.assertEqual(self.actions(explain), [])
        self.vm.assert_not_awaited()
        analysis = await self.turn(path,
            "Analizza questa sequenza considerando la distribuzione e confronta il totale delle occorrenze: "
            "1, 2, 1, 3, 5, 1, 8, 2, 1, 3, 5, 1, 8, 2, 1, 3, 5, 1, 8, 2, 1.")
        self.assertEqual(self.actions(analysis), ["start", "run", "finish"])
        self.assertIn("21 righe", "".join(event.get("text", "") for event in analysis))
        self.assertEqual(len(self.model), 3)
        self.vm.assert_awaited_once()

    async def test_reuses_prior_file_and_retry_keeps_same_input_ids(self):
        path = await self.new()
        original = b"voce,totale\nA,2\n"
        revised = b"voce,totale,nota\nA,2,revisione\n"
        self.answers.extend(("print('originale')", "print('modificato')", "print('rigenerato')"))
        self.vm.side_effect = (result(("origine.csv", original)), result(("riepilogo.csv", revised)),
                               result(("riepilogo.csv", revised)))
        await self.turn(path, "Crea un CSV di riepilogo")
        source, = await self.files(path)
        await self.turn(path, "Aggiungi una colonna nota a origine.csv", request_id="workspace-edit-1")
        events = await self.turn(path, mode="retry", web="1", request_id="workspace-retry-1")

        self.assertEqual(self.context()["incarico"], "Aggiungi una colonna nota a origine.csv")
        self.assertEqual([vm_inputs(call) for call in self.vm.await_args_list],
                         [{}, {"origine.csv": original}, {"origine.csv": original}])
        self.assertEqual(self.actions(events), ["start", "run", "finish"])
        messages = (await self.api(path)).json()["messages"]
        self.assertEqual(len(messages), 4)
        self.assertEqual(messages[-1]["request_id"], "workspace-retry-1")
        self.assertEqual(messages[-1]["input_ids"], [source["id"]])
        self.assertEqual([e["action"] for e in messages[-1]["events"] if e["kind"] == "workspace"],
                         ["start", "run", "finish"])
        self.assertEqual([f["name"] for f in await self.files(path)],
                         ["origine.csv", "riepilogo.csv", "riepilogo (2).csv"])
        self.search.assert_not_awaited()

    async def test_generic_reply_edits_stay_in_chat_with_existing_files(self):
        path = await self.new()
        self.answers.extend(("print('csv')", "Testo aggiornato", "Una premessa", "Grazie"))
        self.vm.return_value = result(("archivio.csv", b"v\n1\n"))
        await self.turn(path, "Crea un CSV con valori di esempio")

        for text in ("Aggiorna questa spiegazione", "Aggiungi una breve premessa", "Questo mi piace"):
            with self.subTest(text=text):
                self.assertEqual(self.actions(await self.turn(path, text)), [])
        self.vm.assert_awaited_once()
        self.assertEqual(len(self.model), 4)

    async def test_deep_research_product_comparison_table_is_not_a_file_edit(self):
        path = await self.new()
        question = ("Confronta in tabella le lavatrici Hisense TD1R8021BK, TDXA8024FXJM, TD1J8043BWP3 e TD6L8024BWF. "
                    "Una colonna per modello, indica kg, classe, kWh/100 cicli, litri per ciclo, rumorosità in centrifuga "
                    "e dimensioni. Usa le fonti del produttore o le schede prodotto europee. "
                    "Se una misura non è confermata, lascia solo quella cella vuota.")
        self.search.side_effect = None
        self.search.return_value = (None, None, None)
        self.deep.side_effect = None
        self.deep.return_value = {"type": "text", "text": "Fonti di prova"}
        self.answers.append("| Dato | TD1R8021BK |\n|---|---|\n| Capacità | |")

        events = await self.turn(path, question, research="1")

        self.assertEqual(self.actions(events), [])
        self.assertTrue(self.search.await_count or self.deep.await_count)
        self.vm.assert_not_awaited()
        stored = (await self.api(path)).json()["messages"][-1]
        self.assertNotIn("clarification", stored)
        self.assertIn("| Capacità |", stored["content"])

    async def test_public_analysis_table_stays_in_chat_even_with_prior_spreadsheet(self):
        path = await self.new()
        self.answers.extend(("print('csv')", "| Opzione | Costi |\n|---|---|\n| A | 1 |"))
        self.vm.return_value = result(("archivio.csv", b"v\n1\n"))
        await self.turn(path, "Crea un CSV con valori di esempio")

        events = await self.turn(path, "Analizza in una tabella i pro e i contro delle due opzioni e usa una colonna "
                                 "separata per mostrare ogni criterio con un breve esempio. Usa i PDF pubblici come fonti.")

        self.assertEqual(self.actions(events), [])
        self.vm.assert_awaited_once()
        self.assertEqual(len(self.model), 2)

    async def test_implicit_structural_edit_uses_only_compatible_file(self):
        path = await self.new()
        self.answers.extend(("print('file')", "print('colonna')"))
        self.vm.side_effect = (result(("origine.csv", b"v\n1\n"), ("note.pdf", b"%PDF-1.7\n")),
                               result(("colonna.csv", b"v,nota\n1,ok\n")))
        await self.turn(path, "/lab Crea due file di esempio")

        await self.turn(path, "Aggiungi una colonna di note")

        self.assertEqual(vm_inputs(self.vm.await_args), {"origine.csv": b"v\n1\n"})

    async def test_ambiguous_edit_asks_then_uses_exact_clarified_filename(self):
        path = await self.new()
        self.answers.extend(("print('file')", "print('b aggiornato')"))
        self.vm.side_effect = (result(("a.csv", b"a\n1\n"), ("b.csv", b"b\n2\n"), ("note.pdf", b"%PDF-1.7\n")),
                               result(("aggiornato.csv", b"b\n3\n")))
        await self.turn(path, "/lab Crea tre file di esempio")

        events = await self.turn(path, "Aggiorna il CSV")
        self.assertEqual(self.actions(events), [])
        self.vm.assert_awaited_once()
        self.assertEqual(len(self.model), 1)
        clarification = (await self.api(path)).json()["messages"][-1]["clarification"]
        self.assertEqual(clarification, {"question": "Quale file vuoi usare?", "choices": ["a.csv", "b.csv"], "replace": ""})

        await self.turn(path, "Aggiorna il CSV\nPrecisazione: b.csv")
        self.assertEqual(vm_inputs(self.vm.await_args), {"b.csv": b"b\n2\n"})

    async def test_named_comparison_and_latest_use_just_selected_files(self):
        path = await self.new()
        self.answers.extend(("print('file')", "print('diversi')", "print('nuovo')", "print('aggiornato')"))
        self.vm.side_effect = (result(("a.csv", b"a"), ("rapporto a.csv", b"b"), ("altro.csv", b"c")),
                               result(log="I file sono diversi."), result(("nuovo.csv", b"d")), result(("ultimo.csv", b"e")))
        await self.turn(path, "/lab Crea tre file di esempio")

        await self.turn(path, "Confronta in tabella rapporto a.csv e altro.csv")
        self.assertEqual(vm_inputs(self.vm.await_args), {"rapporto a.csv": b"b", "altro.csv": b"c"})
        await self.turn(path, "Crea un CSV con il riepilogo di oggi")
        await self.turn(path, "Aggiorna l’ultimo file CSV")
        self.assertEqual(vm_inputs(self.vm.await_args), {"nuovo.csv": b"d"})

    async def test_latest_does_not_assume_chronology_within_one_output_batch(self):
        path = await self.new()
        self.answers.append("print('file')")
        self.vm.return_value = result(("a.csv", b"a"), ("z.csv", b"z"))
        await self.turn(path, "/lab Crea due file di esempio")

        await self.turn(path, "Aggiorna l’ultimo file CSV")

        self.vm.assert_awaited_once()
        clarification = (await self.api(path)).json()["messages"][-1]["clarification"]
        self.assertEqual(clarification["choices"], ["a.csv", "z.csv"])

    async def test_ambiguous_comparison_offers_pairs_and_preserves_choice(self):
        path = await self.new()
        self.answers.extend(("print('file')", "print('diversi')"))
        self.vm.side_effect = (result(("a.csv", b"a"), ("b.csv", b"b"), ("c.csv", b"c")),
                               result(log="I file sono diversi."))
        await self.turn(path, "/lab Crea tre file di esempio")

        await self.turn(path, "Confronta in tabella i file")
        self.vm.assert_awaited_once()
        question = (await self.api(path)).json()["messages"][-1]["clarification"]
        self.assertIn("a.csv + c.csv", question["choices"])

        await self.turn(path, "Confronta in tabella i file\nPrecisazione: a.csv + c.csv")
        self.assertEqual(vm_inputs(self.vm.await_args), {"a.csv": b"a", "c.csv": b"c"})

    async def test_compares_current_upload_with_compatible_previous_file(self):
        path = await self.new()
        self.answers.extend(("print('file')", "print('diversi')"))
        self.vm.side_effect = (result(("origine.csv", b"prima"), ("note.pdf", b"%PDF-1.7\n")),
                               result(log="I file sono diversi."))
        await self.turn(path, "/lab Crea due file di esempio")

        await self.turn(path, "Confronta l’allegato con il CSV precedente", files=("nuovo.csv", b"dopo"))

        self.assertEqual(vm_inputs(self.vm.await_args), {"origine.csv": b"prima", "nuovo.csv": b"dopo"})

    async def test_workspace_guide_describes_guest_tools_and_local_discovery(self):
        self.answers.append("print('ok')")
        self.vm.return_value = result(log="ok")

        await self.turn(await self.new(), "/lab Esegui Bash nella VM")

        guide = self.model[-1]["messages"][0]["content"]
        for term in ("shutil.which", "importlib.util.find_spec", "subprocess.run", "shell=False", "bash", "node",
                     "ffmpeg", "soffice", "Tesseract", "Pandoc", "DuckDB", "Chromium/Playwright", "/tmp"):
            self.assertIn(term, guide)

    async def test_stop_cancels_vm_and_allows_next_turn(self):
        path = await self.new()
        entered, cancelled = asyncio.Event(), asyncio.Event()
        self.answers.extend(("print('bloccato')", "Risposta successiva"))

        async def hold(request, fetch):
            entered.set()
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()

        self.vm.side_effect = hold
        pending = asyncio.create_task(self.ask(path, "/lab Crea un file CSV"))
        try:
            await asyncio.wait_for(entered.wait(), 3)
            self.assertEqual((await self.api(path + "/workspace", "DELETE")).status_code, 409)
            self.assertEqual((await self.api(path + "/stop", "POST", uid=2)).status_code, 404)
            stopped = await self.api(path + "/stop", "POST")
            self.assertEqual(stopped.json(), {"ok": True})
            await asyncio.wait_for(cancelled.wait(), 3)
            events = self.stream_events(await asyncio.wait_for(pending, 3), "stopped")
        finally:
            pending.cancel()
            await asyncio.gather(pending, return_exceptions=True)
        self.assertEqual(self.actions(events), ["start", "run"])
        self.assertEqual((await self.api(path)).json()["messages"][-1]["status"], "stopped")
        self.assertEqual(await self.files(path), [])
        await self.turn(path, "Ciao")

    async def test_program_error_is_repaired_and_diagnostics_stay_out_of_chat(self):
        path = await self.new()
        trace = "Traceback: unexpected private diagnostic"
        self.answers.extend(("print(unknown)", "print('verificato')"))
        self.vm.side_effect = (result(log=trace, ok=False), result(("buono.csv", b"v\n1\n"), log="verificato"))

        events = await self.turn(path, "/lab Crea un CSV", effort="low")

        self.assertEqual(self.actions(events), ["start", "run", "repair", "run", "finish"])
        self.assertEqual(self.context(0), self.context(1))
        correction = self.model[-1]["messages"][-1]["content"].rsplit("\n", 1)[-1]
        self.assertEqual(json.loads(correction), {"programma": "print(unknown)", "esito": trace})
        self.assertNotIn(trace, json.dumps(events))
        self.assertNotIn(trace, (await self.api(path)).text)
        self.assertEqual([f["name"] for f in await self.files(path)], ["buono.csv"])

    async def test_wrong_output_format_exhausts_repair_without_publishing(self):
        path = await self.new()
        self.answers.extend(("print(1)", "print(2)"))
        self.vm.return_value = result(("report.pdf", b"not a PDF"), ("other.txt", b"valid but part of bad batch"))

        events = await self.turn(path, "/lab Crea un PDF", status="error", effort="low")

        self.assertEqual(self.actions(events), ["start", "run", "repair", "run"])
        self.assertIn("formato del file pdf", self.model[-1]["messages"][-1]["content"])
        self.assertEqual(await self.files(path), [])

    async def test_attachment_is_private_even_when_web_is_requested(self):
        path = await self.new()
        secret = b"NON-CERCARE-731,https://private.example/estratto\n"
        self.answers.extend(("print('ok')", "print('retry')"))
        self.vm.return_value = result(("totali.csv", b"v\n2\n"))

        await self.turn(path, "/lab Crea un CSV dall’allegato e cerca fonti online", web="1",
                        files=("allegato-privato.csv", secret))
        await self.turn(path, mode="retry")

        for call in self.vm.await_args_list:
            self.assertEqual(vm_inputs(call), {"allegato-privato.csv": secret})
            self.assertEqual(call.args[0]["sources"], [])
        self.assertEqual(self.vm.await_count, 2)
        self.assertEqual(self.context()["input"], [{"nome": "allegato-privato.csv", "bytes": len(secret)}])
        self.assertNotIn("NON-CERCARE-731", json.dumps(self.model))
        self.assertNotIn("private.example", json.dumps(self.model))
        self.search.assert_not_awaited()
        self.deep.assert_not_awaited()
        self.download.assert_not_awaited()

    async def test_only_explicit_public_clause_is_used_as_web_query(self):
        path = await self.new()
        self.answers.extend(("print('privato')", "print('aggiornato')", "print('locale')"))
        self.vm.side_effect = (result(("Bilancio interno.csv", b"non-divulgare-231")),
                               result(("nuovo.csv", b"IVA\n22\n")), result(("locale.csv", b"dato\n7\n")))
        self.search.side_effect = None
        self.search.return_value = (None, None, None)
        await self.turn(path, "/lab Crea un file CSV di esempio")

        await self.turn(path, "Aggiungi una colonna a Bilancio interno.csv e cerca sul web le aliquote IVA 2026", web="1")
        self.search.assert_awaited_once()
        self.assertEqual(self.search.await_args.args[0], "Cerca sul web le aliquote IVA 2026")
        self.assertEqual(vm_inputs(self.vm.await_args), {"Bilancio interno.csv": b"non-divulgare-231"})

        await self.turn(path, "Aggiungi una colonna a Bilancio interno.csv e cerca sul web Bilancio interno", web="1")
        self.search.assert_awaited_once()

    async def test_known_filename_in_encoded_url_query_is_blocked(self):
        path = await self.new()
        self.answers.append("print('privato')")
        self.vm.return_value = result(("Bilancio interno.csv", b"non-divulgare-231"))
        await self.turn(path, "/lab Crea un file CSV di esempio")

        await self.turn(path, "/lab Leggi https://example.org/data.csv?doc=Bilancio%2520interno.csv",
                        status="error", web="1")

        self.vm.assert_awaited_once()
        self.download.assert_not_awaited()
        self.search.assert_not_awaited()

    async def test_public_page_with_named_output_needs_no_previous_file(self):
        path = await self.new()
        self.answers.extend(("print('old')", "import strata\nstrata.fetch(1)", "import strata\nstrata.fetch(1)"))
        self.vm.return_value = result(("page.csv", b"private\n"))
        await self.turn(path, "Crea un CSV di esempio page.csv")
        public = b"<title>Public</title>"
        self.download.side_effect = None
        self.download.return_value = public

        async def run(request, fetch):
            self.assertEqual(request["files"], [])
            self.assertEqual(request["sources"], ["https://example.org/"])
            self.assertEqual(base64.b64decode((await fetch({"index": 1}))["data"]), public)
            return result(("page.csv", b"title\nPublic\n"))

        self.vm.side_effect = run
        for chat in (await self.new(), path):
            events = await self.turn(chat, "/lab Leggi https://example.org/ ed estrai il titolo HTML e il testo. "
                                     "Salvali nel file page.csv con le intestazioni.", web="1")
            self.assertEqual(self.actions(events), ["start", "run", "fetch", "finish"])
        self.assertEqual(self.download.await_count, 2)
        self.search.assert_not_awaited()

    def test_artifact_destinations_do_not_override_inputs(self):
        from studio_workspace import _format_scope, _input_prose
        for request in ("Estrai i dati da https://example.org/ e salvali in un file risultati.xlsx",
                        "Analyze https://example.org/ and save the results as report.csv",
                        'Leggi https://example.org/ e scrivi i dati nel file "prova.csv"'):
            self.assertFalse(_format_scope(request, False)[0], request)
        for request in ("Analizza l’allegato usando https://example.org/ e salva i dati in nuovo.csv",
                        "Confronta il file precedente con https://example.org/ e salva come confronto.csv",
                        "Estrai dal PDF i dati, usa anche https://example.org/ e salvali nel file riepilogo.csv"):
            self.assertTrue(_format_scope(request, False)[0], request)
        self.assertEqual(_input_prose("Leggi fonte.csv e salva come destinazione.csv").strip(), "Leggi fonte.csv e")

    async def test_explicit_public_url_can_be_fetched_without_exposing_attachment(self):
        path = await self.new()
        source = "https://example.org/dati.csv"
        public = b"codice,data\nA,2026\n"
        self.answers.append("import strata\nstrata.fetch(1)")
        self.download.side_effect = None
        self.download.return_value = public

        async def run(request, fetch):
            self.assertEqual(request["sources"], [source])
            self.assertEqual(await fetch({"index": 2}), {"data": ""})
            self.assertEqual(await fetch({"index": "1"}), {"data": ""})
            self.assertEqual(base64.b64decode((await fetch({"index": 1}))["data"]), public)
            return result(("unito.csv", public))

        self.vm.side_effect = run
        events = await self.turn(path, f"/lab Crea un CSV con questa fonte {source} e l’allegato", web="1",
                                 files=("privato.txt", b"local only"))

        self.assertEqual(self.context()["urls_autorizzati"], [source])
        self.assertEqual(vm_inputs(self.vm.await_args), {"privato.txt": b"local only"})
        self.download.assert_awaited_once()
        host, parsed = self.download.await_args.args
        self.assertEqual((host, parsed.geturl()), ("example.org", source))
        self.assertEqual(self.actions(events), ["start", "run", "fetch", "finish"])
        self.search.assert_not_awaited()

    async def test_explicit_url_without_web_permission_cannot_be_fetched(self):
        path = await self.new()
        self.answers.append("import strata\nstrata.fetch(1)")

        async def run(request, fetch):
            self.assertEqual(request["sources"], [])
            self.assertEqual(await fetch({"index": 1}), {"data": ""})
            return result(log="CHIEDI: Puoi allegare il CSV originale?")

        self.vm.side_effect = run
        await self.turn(path, "/lab Crea un CSV da https://example.org/dati.csv", web="0")

        stored = (await self.api(path)).json()["messages"][-1]
        self.assertEqual(stored["clarification"]["question"], "Puoi allegare il CSV originale?")
        self.assertEqual(await self.files(path), [])
        self.download.assert_not_awaited()
        self.search.assert_not_awaited()

    async def test_each_successful_attempt_requires_its_own_source_fetch(self):
        path = await self.new()
        self.answers.extend(("print('guess')", "import strata\nstrata.fetch(1)", "print('second guess')"))
        self.download.side_effect = None
        self.download.return_value = b"real data"

        async def run(request, fetch):
            if request["code"].startswith("import strata"):
                self.assertEqual(base64.b64decode((await fetch({"index": 1}))["data"]), b"real data")
                return result(ok=False, log="Programma non completato")
            return result(("dati.csv", b"unverified guess"))

        self.vm.side_effect = run
        events = await self.turn(path, "/lab Crea un CSV dai dati di https://example.org/data.csv",
                                 status="error", web="1", effort="medium")

        self.assertEqual(self.vm.await_count, 3)
        self.assertEqual(self.actions(events), ["start", "run", "repair", "run", "fetch", "repair", "run"])
        self.assertIn("strata.fetch(1)", self.model[1]["messages"][-1]["content"])
        self.assertEqual(await self.files(path), [])

    async def test_unavailable_workspace_fails_explicit_and_retry_but_allows_normal_chat(self):
        path = await self.new()
        self.answers.append("print('ok')")
        self.vm.return_value = result(log="ok")
        await self.turn(path, "/lab Esegui un calcolo")
        self.enabled.return_value = False
        self.assertFalse((await self.api("me")).json()["tools"]["workspace"])
        for text, mode in (("/lab Calcola 2 + 2", "send"), ("", "retry")):
            # Keep the original workspace turn last on its chat for Retry.
            chat = path if mode == "retry" else await self.new()
            events = await self.turn(chat, text, status="error", mode=mode)
            self.assertIn("temporaneamente indisponibile", next(e["error"] for e in events if e["type"] == "error"))
        self.answers.append("Posso mostrarti un esempio di tabella CSV.")
        events = await self.turn(await self.new(), "Crea un CSV con le vendite")
        self.assertEqual(self.actions(events), [])
        self.vm.assert_awaited_once()
        self.assertEqual(len(self.model), 2)

    async def test_vm_timeout_returns_sanitized_error(self):
        path = await self.new()
        self.answers.append("print(1)")
        self.vm.side_effect = TimeoutError("private socket diagnostic")

        events = await self.turn(path, "/lab Calcola un valore", status="error")

        self.assertEqual(self.actions(events), ["start", "run"])
        self.assertNotIn("private socket diagnostic", json.dumps(events))
        self.assertIn("non ha risposto in tempo", next(e["error"] for e in events if e["type"] == "error"))
        self.assertEqual(await self.files(path), [])
