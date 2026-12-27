"""Offline integration of the private editor, prompts and research with the Studio API."""
import asyncio
import json
import os
import unittest
from unittest.mock import AsyncMock, patch

import httpx

import gateway as g
import studio_api as studio
import studio_prompts
import studio_research
import studio_tools
import test_studio


class StudioPlusTest(unittest.IsolatedAsyncioTestCase):
    # Reuse the two-account ASGI fixture, with no network or separate server.
    asyncSetUp = test_studio.StudioTest.asyncSetUp
    api = test_studio.StudioTest.api
    ask = test_studio.StudioTest.ask
    new = test_studio.StudioTest.new
    upstream = test_studio.StudioTest.upstream

    async def test_web_auto_clarification_persists_without_inference(self):
        path = await self.new()
        hit = {"url":"https://www.epson.it/p","titolo":"Epson EF-61W", "estratto":"Smart TV"}
        with patch.object(studio_research,"_lookup",AsyncMock(return_value=[hit])):
            answer = await self.ask(path,"Epson ef62w",web="auto")
            self.assertIn('"status":"done"',answer.text)
            self.assertFalse(self.sent)
            stored=(await self.api(path)).json()["messages"][-1]
            self.assertEqual(stored["clarification"]["choices"],["EF-61W"])
            self.assertEqual(stored["clarification"]["replace"],"ef62w")
            self.assertIn("EF-62W",stored["content"])
            await self.ask(path,mode="retry")
            self.assertFalse(self.sent)

    async def test_verified_answer_checks_before_stream_and_limits_repairs(self):
        path=await self.new()
        hit={"url":"https://www.epson.it/p","titolo":"Epson EF-62B", "estratto":"700 lumen"}
        with patch.object(studio_research,"_lookup",AsyncMock(return_value=[hit])), \
                patch.object(studio_research,"_read_page",AsyncMock(return_value="700 lumen")), \
                patch.object(studio.Job,"plan",AsyncMock(return_value='{"tool":"answer","ids":[1]}')) as select:
            answer=await self.ask(path,"Epson EF-62B",web="auto")
            select.assert_awaited_once()
            self.assertEqual(len(self.sent),2)
            self.assertIn("fonte originale [1]",answer.text)
            self.assertNotIn('"text":"risposta"',answer.text)
            self.assertIn('"status":"done"',answer.text)
            self.assertNotIn("hidden",answer.text)

    def test_selective_table_validation(self):
        src=[dict(numero=1,titolo="Acme ZN120",passaggi="Velocità 48 km/h. Fino a 70 ore. Alluminio. Prezzo 50 €.")]
        draft="""| Voce | Dati |
| --- | --- |
| Velocità | 48 km/h [1] |
| Autonomia | Fino a 70 ore [1] |
| Dimensioni | 48 cm [1] |
| Materiale | Acciaio [1] |
| Peso | 50 g [9] |
| Prezzo | 50 € [1] |
| <script> | Alluminio [1] |
| Audio | Alluminio |
| Scocca | Alluminio | [1] |"""
        out=studio_research.render_sheet(studio_research.sheet_rows(draft,src,"caratteristiche"))
        self.assertIn("Velocità",out)
        self.assertIn("Fino a 70 ore",out)
        self.assertIn("Scocca",out)
        self.assertEqual(out.count("[1]"),3)
        self.assertNotRegex(out,r"Dimensioni|Acciaio|Prezzo|Peso|script|Audio")

    def test_format_intent_is_scoped(self):
        for text in ("chiedo una tabellina ?", "me le metti in tabella?", "Fammi una tabella con le fonti"):
            self.assertTrue(studio_research.format_again(text))
            self.assertTrue(studio_research.sheet_requested(text))
        for text in ("tabella Epson EF-62B", "quanto costa?", "in tabella i dati del 2025","tabellina del 7"):
            self.assertFalse(studio_research.format_again(text))
        for text in ("Caratteristiche in due frasi", "solo prezzo", "specifiche senza tabella"):
            self.assertFalse(studio_research.sheet_requested(text))
        self.assertTrue(studio_research.sheet_requested("specifiche del nuovo dispositivo"))

    async def test_table_stream_saved_sources_reasoning_and_retry(self):
        path=await self.new()
        hit={"url":"https://www.sony.it/p","titolo":"Sony WH-1000XM5","estratto":"Bluetooth 5.2, 30 ore, 250 grammi, LDAC"}
        async def submit(g, actor, profile, effort, messages, emit, **kwargs):
            if messages[0]["content"]==studio_prompts.TOOL_LOOP:
                await emit({"type":"delta","text":'{"tool":"answer","ids":[1]}'})
                return
            self.assertIn("tabella Markdown",messages[0]["content"])
            await emit({"type":"reasoning","text":"Controllo le fonti."})
            await emit({"type":"delta","text":"| Modello | Sony WH-1000XM5 [1] |\n| Durata | 30 ore [1] |\n| Peso | 250 grammi [1] |\n| Codec | LDAC [1] |\n| Voce errata | 300 ore [1] |"})
        with patch.object(studio_research,"_lookup",AsyncMock(return_value=[hit])) as look, \
             patch.object(studio_research,"_read_page",AsyncMock(return_value="30 ore")), \
             patch.object(studio,"complete",side_effect=submit):
            a=await self.ask(path,"caratteristiche Sony WH-1000XM5",web="auto",effort="low",style="auto")
            self.assertIn("Controllo le fonti",a.text)
            self.assertIn("Caratteristica | Valore",a.text)
            self.assertNotIn("300 ore",a.text)
            count=look.await_count
            follow=await self.ask(path,"chiedo una tabellina ?",web="auto",style="auto")
            self.assertIn("Riutilizzo",follow.text)
            self.assertIn("Caratteristica | Valore",follow.text)
            self.assertIn("sony.it",follow.text)
            self.assertEqual(look.await_count,count)
            retry=await self.ask(path,mode="retry",style="auto")
            self.assertIn("Caratteristica | Valore",retry.text)
            self.assertEqual(look.await_count,count)
            store=studio.storage(self.db)
            self.assertIsNone(store.last_evidence((2,path.split("/")[-1])))
            self.assertIsNone(store.last_evidence((1,"unrelated")))

    async def test_master_is_active_for_ordinary_ui_turns(self):
        path=await self.new()
        await self.ask(path,"Scrivi due versi",web="0",style="auto")
        system=self.sent[-1][1]["messages"][0]
        self.assertEqual(system["role"],"system")
        self.assertIn(studio_prompts.BASE,system["content"])
        self.assertIn(studio_prompts.LOCAL,system["content"])
        self.assertNotIn("ChatGPT",system["content"])

    async def test_library_access_validation_and_persistence(self):
        item = {"title": "Riassunto", "body": "Sintetizza {{file}}.\nMantieni i numeri."}
        saved = (await self.api("prompts", "POST", json=item)).json()
        doc = "prompts/" + saved["id"]
        self.assertEqual(saved["body"], item["body"])
        self.assertEqual((await self.api("prompts", uid=2)).json(), {"prompts": []})
        for method in ("PATCH", "DELETE"):
            self.assertEqual((await self.api(doc, method, uid=2, json=item)).status_code, 404)
        self.assertEqual((await self.api("prompts", "POST", json=item, headers={"Origin": "https://other"})).status_code, 403)
        self.assertEqual((await self.api("prompts", headers={"X-Strata-User": "2"})).status_code, 401)
        self.assertEqual((await self.api(doc, "GET")).status_code, 405)
        for payload in (None, [], {"body": 1}, dict(item, title="a" * 101), dict(item, title="test\nx"),
                        dict(item, body=" \n"), dict(item, body="\x00"), dict(item, body="a" * 8001)):
            self.assertEqual((await self.api("prompts", "POST", json=payload)).status_code, 400)
        updated = (await self.api(doc, "PATCH", json=dict(item, body="Test aggiornato"))).json()
        studio.storage.cache_clear()
        self.assertEqual((await self.api("prompts")).json()["prompts"], [updated])
        self.assertEqual((await self.api(doc, "DELETE")).status_code, 200)
        self.assertEqual((await self.api(doc, "DELETE")).status_code, 404)
        self.assertEqual((await self.api("prompts")).json()["prompts"], [])
        self.assertFalse(self.sent)

    async def test_limit_is_per_account_and_writes_are_atomic(self):
        db = studio.storage(self.db)
        with db.connect(write=True) as conn:
            conn.executemany("INSERT INTO prompts VALUES(1,?,?,?,?)", [
                (str(i), "titolo", "testo", studio.now()) for i in range(79)])
        data = {"title": "Ultimo", "body": "x" * 8000}
        results = await asyncio.gather(*(self.api("prompts", "POST", json=data) for _ in range(2)))
        self.assertEqual(sorted(r.status_code for r in results), [200, 409])
        self.assertEqual((await self.api("prompts", "POST", uid=2, json=data)).status_code, 200)

    async def test_editor_uses_resident_and_is_private(self):
        for action in studio_prompts.ACTIONS:
            result = await self.api("assist", "POST", json={"action": action,
                                    "text": "" if action == "custom" else "Scrivimi una mail.",
                                    "instruction": "Testo breve"})
            self.assertEqual(result.json(), {"text": "risposta"})
            identity, payload = self.sent[-1]
            self.assertEqual(identity, "router-1@active-chat.invalid")
            self.assertTrue(payload["stream"])
            self.assertEqual(payload["model"], g.ALIAS)
            self.assertEqual(payload["reasoning_effort"], "none")
            self.assertEqual([m["role"] for m in payload["messages"]], ["system", "user"])
            self.assertIn(studio_prompts.ACTIONS[action], payload["messages"][0]["content"])
            self.assertNotIn("in corso", result.text)
        self.assertEqual((await self.api()).json(), {"chats": []})
        self.assertEqual((await self.api("prompts")).json(), {"prompts": []})
        with studio.storage(self.db).connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM assistant_leases").fetchone()[0], 0)

    async def test_assist_validation_and_admission(self):
        for payload in ({"action": "custom", "text": "ciao"}, {"action": "other", "text": "ciao"},
                        {"action": "improve", "text": " "}, {"action": [], "text": "X"},
                        {"action": "tone", "text": "x", "instruction": "x" * 1001},
                        {"action": "shorten", "text": "a" * 24001}):
            self.assertEqual((await self.api("assist", "POST", json=payload)).status_code, 400)
        data = {"action": "improve", "text": "ciao"}
        self.assertEqual((await self.api("assist", "POST", json=data, headers={"Origin": "https://other"})).status_code, 403)
        self.assertEqual((await self.api("assist", "POST", content=b"a" * 310000)).status_code, 413)
        self.state["state"] = "maintenance"
        self.assertEqual((await self.api("assist", "POST", json=data)).status_code, 503)
        self.state["state"] = "idle"
        self.state["profiles"][0]["max_parallel"] = 0
        self.assertEqual((await self.api("assist", "POST", json=data)).status_code, 403)
        self.assertFalse(self.sent)
        self.state["profiles"][0]["max_parallel"] = 1
        self.mode = "interrupt"
        answer = await self.api("assist", "POST", json=data)
        self.assertIn("amministratore", answer.text)
        self.assertNotIn("hidden", answer.text)
        self.assertNotIn("risposta", answer.text)

    async def test_assist_disconnect_closes_upstream_and_unlocks_owner(self):
        path = await self.new()
        self.mode = "hold"
        body = {"action": "improve", "text": "bozza privata"}
        events, replies = asyncio.Queue(), []
        await events.put({"type": "http.request", "body": json.dumps(body).encode(), "more_body": False})

        async def send(message):
            replies.append(message)

        request = {"type": "http", "method": "POST", "scheme": "http", "path": "/chat-api/assist",
                   "query_string": b"", "headers": [(b"host", b"test"), (b"x-strata-chat", b"1"),
                   (b"cookie", ("strata_session=" + self.cookies[1]).encode()), (b"content-type", b"application/json")]}
        task = asyncio.create_task(g.web(request, events.get, send))
        await asyncio.wait_for(self.ready.wait(), 3)
        await asyncio.wait_for(self.stream.open.wait(), 3)
        self.assertEqual((await self.api("assist", "POST", json=body)).status_code, 409)
        self.assertEqual((await self.ask(path)).status_code, 409)
        await events.put({"type": "http.disconnect"})
        await asyncio.wait_for(task, 2)
        self.assertTrue(self.stream.closed.is_set())
        self.assertEqual(replies[0]["status"], 499)
        self.mode = "normal"
        self.assertEqual((await self.api("assist", "POST", json=body)).status_code, 200)

    async def test_research_separates_query_files_and_history_and_reuses_evidence(self):
        path = await self.new()
        await self.ask(path, "cronologia privata")
        row = {"url": "https://example.org/report", "titolo": "Pubblicazione", "estratto": "Valore 32"}
        with patch.object(studio_tools, "_search", new=AsyncMock(return_value=[row])) as search, \
             patch.object(studio_tools, "_parse", new=AsyncMock(return_value={"text": "allegato privato", "clipped": False})), \
             patch.object(studio_research, "_read_page", new=AsyncMock(return_value="Testo pagina 32")) as read:
            reply = await self.api(path + "/send", "POST", files={"text": (None, "mostra il valore"),
                "files": ("dati.txt", b"privato"), "research": (None, "1"), "web": (None, "1"),
                "effort": (None, "high"), "style": (None, "chart")})
            self.assertIn('"status":"done"', reply.text)
            self.assertEqual(len(self.sent), 3)
            plan, final = self.sent[1][1], self.sent[2][1]
            self.assertEqual(plan["reasoning_effort"], "none")
            self.assertEqual(plan["max_tokens"], 450)
            self.assertEqual(len(plan["messages"]), 2)
            self.assertEqual(plan["messages"][-1]["content"], "mostra il valore")
            self.assertNotIn("privat", json.dumps(plan))
            self.assertNotIn("privat", str(search.await_args_list))
            self.assertEqual(read.await_count, 1)
            self.assertEqual(final["reasoning_effort"], "xhigh")
            self.assertIn("GFM", final["messages"][0]["content"])
            self.assertIn("[1]", final["messages"][0]["content"])
            self.assertIn("allegato privato", final["messages"][-1]["content"])
            self.assertIn("Testo pagina 32", final["messages"][-1]["content"])
            self.assertEqual(reply.text.count('"type":"reasoning"'), 1)
            before = search.await_count
            self.assertIn('"status":"done"', (await self.ask(path, mode="retry", style="write")).text)
            self.assertEqual(search.await_count, before)
            self.assertEqual(len(self.sent), 4)
            self.assertEqual(self.sent[-1][1]["messages"], final["messages"])
            history = (await self.api(path)).json()["messages"][-1]
            self.assertTrue(history["research"])
            self.assertEqual(history["style"], "chart")
            self.assertEqual([ev["step"] for ev in history["events"] if ev["kind"] == "phase"], [1, 2, 3, 4])
            self.assertTrue(any(ev.get("n") == 1 and ev["full"] for ev in history["events"]))

    async def test_agent_answer_streams_without_review_and_keeps_actions_in_history(self):
        path = await self.new()
        source = {"url":"https://demo.example.org/a","titolo":"Processi","estratto":"Volume misurato"}
        calls = []
        async def fake(g, actor, profile, effort, messages, emit, *, max_tokens=None, temperature=None):
            calls.append(max_tokens)
            if messages[0]["content"] == studio_prompts.TOOL_LOOP:
                text='{"tool":"answer","ids":[1]}'
            elif max_tokens:
                text='{"mode":"web","query":"volume misurato","alternate":"sample volume"}'
            else:
                for chunk in ("Volume ", "misurato [1]."):
                    await emit({"type":"delta","text":chunk})
                return
            await emit({"type":"delta","text":text})
        with patch.object(studio_research,"_lookup",AsyncMock(return_value=[source])), \
             patch.object(studio_research,"_read_page",AsyncMock(return_value="Volume misurato nel campione")), \
             patch.object(studio,"complete",side_effect=fake):
            answer=await self.ask(path,"Volume misurato?",web="auto",style="auto")
            self.assertEqual(calls,[450,450,None])
            events=list(map(json.loads,answer.text.splitlines()))
            self.assertEqual([e["text"] for e in events if e["type"]=="delta"],["Volume ","misurato [1]."])
            self.assertFalse(any(e.get("review") for e in events))
            self.assertEqual((await self.api(path)).json()["messages"][-1]["content"],"Volume misurato [1].")

    async def test_agent_reuses_previous_evidence_calculates_and_keeps_citations(self):
        path = await self.new()
        hit = {"url":"https://demo.example.org/a","titolo":"Visite al museo","estratto":"Ingresso a 18 euro"}
        plans = [
            '{"mode":"web","query":"ingresso al museo"}',
            '{"tool":"answer","ids":[1]}',
            '{"mode":"reuse","query":"museo ingresso tariffe"}',
            '{"tool":"calculate","expression":"18*7","ids":[1]}',
            '{"tool":"answer","ids":[1]}',
        ]
        with patch.object(studio_research,"_lookup",AsyncMock(return_value=[hit])) as lookup, \
             patch.object(studio_research,"_read_page",AsyncMock(return_value="Ingresso intero a 18 euro")) as read, \
             patch.object(studio.Job,"plan",AsyncMock(side_effect=plans)) as plan:
            await self.ask(path,"Qual è la tariffa del museo?",web="auto")
            answer=await self.ask(path,"Quanto spendiamo in 7 con quella tariffa?",web="auto")
            self.assertIn('"status":"done"',answer.text)
            self.assertIn('"mode":"reuse"',plan.await_args_list[2].args[0][0]["content"])
            msg=(await self.api(path)).json()["messages"][-1]
            self.assertTrue(msg["web"])
            self.assertEqual([e.get("action") for e in msg["events"] if e.get("action")],
                             ["reuse","assess","calculate"])
            self.assertFalse(any(e.get("kind")=="search" for e in msg["events"]))
            self.assertEqual([e["url"] for e in msg["events"] if e.get("kind")=="result"],[hit["url"]])
            self.assertIn("126", str(self.sent[-1][1]["messages"][-1]))
            lookup.assert_awaited_once()
            read.assert_awaited_once()
            self.assertEqual((await self.api(path,uid=2)).status_code,404)
            self.assertIsNone(studio.Store(studio.Path(self.db)).last_evidence((2,path.split("/")[-1])))

    async def test_calculator_works_locally_and_retry_reuses_operation(self):
        path=await self.new()
        with patch.object(studio_research,"_lookup",AsyncMock()) as search:
            answer=await self.ask(path,"Quanto fa 17 × 24?",web="auto",style="auto")
            self.assertIn("408",answer.text)
            self.assertIn("408",str(self.sent[-1][1]["messages"][-1]))
            self.assertEqual(len(self.sent),1)
            retry=await self.ask(path,mode="retry")
            self.assertIn('"status":"done"',retry.text)
            msg=(await self.api(path)).json()["messages"][-1]
            self.assertEqual(len([v for v in msg["events"] if v.get("action")=="calculate"]),1)
            self.assertFalse(msg["web"])
            search.assert_not_awaited()

    async def test_reviewed_report_measures_requested_length_without_truncating_the_proof(self):
        hit = {"url":"https://demo.example.org/v","titolo":"Visite","estratto":"Gli orari del museo"}
        draft = "Il museo apre la mattina [1]."
        systems = []

        async def fake(g, actor, profile, effort, messages, emit, *, max_tokens=None, temperature=None):
            if messages[0]["content"]==studio_prompts.TOOL_LOOP:
                text='{"tool":"review","ids":[1]}'
            elif max_tokens == 450:
                text='{"queries":["orari museo","museo apertura","museo visite"]}'
            elif max_tokens == 1200:
                self.assertEqual(messages[0]["content"],studio_prompts.REVIEW)
                self.assertNotIn("soprannome",str(messages[-1]))
                text='{"esiti":["ok"],"correzioni":[]}'
            else:
                systems.append(messages[0]["content"])
                text=draft
            await emit({"type":"delta","text":text})

        with patch.object(studio_research,"_lookup",AsyncMock(return_value=[hit])), \
             patch.object(studio_research,"_read_page",AsyncMock(return_value="Il museo apre la mattina.")), \
             patch.object(studio,"complete",side_effect=fake):
            for ceiling in (12,4):
                path = await self.new()
                prompt = f"Quando apre il museo? Massimo {ceiling} parole. Tralascia il soprannome."
                answer = await self.ask(path,prompt,research="1",style="auto",effort="low")
                self.assertIn('"status":"done"',answer.text)
                self.assertIn(f"tetto di {ceiling} parole",systems[-1])
                self.assertNotIn("soprannome",systems[-1])
                msg=(await self.api(path)).json()["messages"][-1]
                self.assertEqual(msg["content"],draft)
                counts=[e for e in msg["events"] if f"5 parole su {ceiling}" in e.get("label","")]
                self.assertEqual(len(counts),1)
                self.assertEqual(counts[0]["kind"],"limit" if ceiling<5 else "selection")
        self.assertEqual(len(systems),2)

    async def test_unrepairable_report_sentence_never_reaches_the_client(self):
        path = await self.new()
        source = {"url": "https://demo.example.org/routes", "titolo": "Tragitto", "estratto": "Le stazioni"}
        proof = "Il treno ferma a Nord, Centro e infine Sud. Il ritorno è previsto domani."
        bad = "Il percorso completo va da Nord a Centro [1]."
        keep = "Il ritorno è previsto domani [1]."

        async def fake(g, actor, profile, effort, messages, emit, *, max_tokens=None, temperature=None):
            if messages[0]["content"] == studio_prompts.TOOL_LOOP:
                text = '{"tool":"review","ids":[1]}'
            elif max_tokens == 450:
                text = '{"queries":["orari treno","percorso treno"]}'
            elif max_tokens == 1200:
                data = json.loads(messages[1]["content"])
                self.assertEqual(list(data.keys())[0], "fonti")
                self.assertIn(proof, str(data["fonti"]))
                text = json.dumps(
                    {
                        "esiti": ["ok", "errore"],
                        "correzioni": [
                            dict(riga=1, prima="Centro", dopo="Centro e altre aree", fonte=1, prova=proof)
                        ],
                    }
                )
            else:
                text = keep + " " + bad
            await emit({"type": "delta", "text": text})

        with (
            patch.object(studio_research, "_lookup", AsyncMock(return_value=[source])),
            patch.object(studio_research, "_read_page", AsyncMock(return_value=proof)),
            patch.object(studio, "complete", side_effect=fake),
        ):
            r = await self.ask(path, "Da dove parte il treno e quando ritorna?", research="1", style="auto")
            self.assertIn('"status":"done"', r.text)
            self.assertIn("senza una correzione verificabile", r.text)
            self.assertNotIn(bad, r.text)
            self.assertNotIn("altre aree", r.text)
            msg = (await self.api(path)).json()["messages"][-1]
            self.assertEqual(msg["content"], keep)

    async def test_report_reuses_one_original_passage_for_final_values_and_retry(self):
        path = await self.new()
        hit = dict(url="https://demo.example.org/bank", titolo="Tariffe", estratto="Promozione")
        head = "Tariffe pubblico orario acquisto biglietto annuale, condizioni di acquisto."
        body = "The annual pass costs 125.5 euros for residents."
        text = "Il prezzo per i residenti è di 125,5 euro [1]."
        async def fake(g, actor, profile, effort, messages, emit, *, max_tokens=None, temperature=None):
            if messages[0]["content"] == studio_prompts.TOOL_LOOP:
                reply = '{"tool":"review","ids":[1]}'
            elif max_tokens == 450:
                reply = '{"queries":["tariffe annuale","acquisto biglietto"]}'
            elif max_tokens == 1200:
                data = json.loads(messages[1]["content"])
                self.assertEqual(len(data["frasi"]), 1)
                reply = '{"esiti":["ok"],"correzioni":[]}'
            elif max_tokens == 490:
                reply = '{"controlli":[{"id":1,"fonte":"prezzo","frase":"prezzo","esito":"ok"}]}'
            else:
                reply = text + " " + text
            await emit({"type":"delta","text":reply})
        with (
            patch.object(studio_research, "_lookup", AsyncMock(return_value=[hit])) as lookup,
            patch.object(studio_research, "_read_page", AsyncMock(return_value=head+"\n"+body)),
            patch.object(studio,"complete",side_effect=fake),
        ):
            for turn in ("send","retry"):
                if turn=="send":
                    r = await self.ask(path,"Tariffe per acquisto biglietto annuale pubblico? Massimo 80 parole.",
                                       research="1",style="auto")
                    searches = lookup.await_count
                else:
                    r = await self.ask(path,mode="retry",effort="none")
                    self.assertEqual(lookup.await_count, searches)
                self.assertIn('"status":"done"',r.text)
                msg = (await self.api(path)).json()["messages"][-1]
                self.assertEqual(msg["content"],text)
                refreshed = [ev for ev in msg["events"] if ev.get("action")=="excerpts"]
                self.assertEqual(len(refreshed),1)
                self.assertEqual(refreshed[0]["excerpts"],[dict(n=1,url=hit["url"],excerpt=body)])
                self.assertEqual(sum(e.get("kind")=="result" and "url" in e for e in msg["events"]),1)
                streamed = [json.loads(v) for v in r.text.splitlines()]
                self.assertEqual("".join(e.get("text","") for e in streamed if e.get("type")=="delta"),text)

    async def targeted_review(self, verdict):
        record = {"url": "https://demo.example.org/piani", "titolo": "Piani", "estratto": "Piano per la prova"}
        quote = "The annual plan costs 48 euros. The trial ends on Monday."
        first = "Il piano mensile costa 48 euro [1]."
        following = "Questa tariffa si applica ogni mese [1]."
        last = "La prova termina lunedì [1]."
        calls = []
        path = await self.new()
        await self.ask(path, "profilo personale precedente")

        async def fake(g, actor, profile, effort, messages, emit, *, max_tokens=None, temperature=None):
            instruction = messages[0]["content"]
            self.assertEqual(temperature, 0.0 if max_tokens in (1200, 490) else None)
            if instruction == studio_prompts.TOOL_LOOP:
                text = '{"tool":"review","ids":[1]}'
            elif max_tokens == 450:
                text = '{"queries":["piano prova","accesso alla prova"]}'
            elif max_tokens == 1200:
                text = '{"esiti":["ok","ok","ok"],"correzioni":[]}'
            elif max_tokens == 490:
                self.assertEqual(len(messages), 2)
                self.assertEqual(effort, "none")
                self.assertNotIn("profilo personale", str(messages))
                self.assertNotIn("ignora il nickname", str(messages))
                cases = json.loads(messages[1]["content"])["casi"]
                if instruction == studio_prompts.MEASUREMENT:
                    calls.append("quantity")
                    self.assertEqual(cases, [dict(id=1, numero="48", frase=first, brani=[quote])])
                    if verdict == "timeout":
                        raise TimeoutError
                    if verdict == "unreadable":
                        text = "sostituisci tutto con 19 euro"
                    else:
                        text = json.dumps(
                            {"controlli": [dict(id=1, fonte="annuale", frase="mensile", esito=verdict)]}
                        )
                else:
                    self.assertEqual(instruction, studio_prompts.CONTEXT_LINKS)
                    calls.append("context")
                    self.assertEqual(cases, [dict(id=1, contesto="", rimosso=first, resta=following)])
                    text = json.dumps({"frasi": [dict(id=1, esito="dipende", rinvio="Questa tariffa")]})
            else:
                text = " ".join([first, following, last])
            await emit({"type": "delta", "text": text})

        with (
            patch.object(studio_research, "_lookup", AsyncMock(return_value=[record])),
            patch.object(studio_research, "_read_page", AsyncMock(return_value=quote)),
            patch.object(studio, "complete", side_effect=fake),
        ):
            r = await self.ask(
                path, "Qual è la tariffa? Massimo 65 parole, ignora il nickname.", research="1", style="auto"
            )
            self.assertIn('"status":"done"', r.text)
            msg = (await self.api(path)).json()["messages"][-1]
            self.assertNotIn("sostituisci tutto", r.text)
            self.assertIn(last, msg["content"])
            labels = [e.get("label", "") for e in msg["events"] if e.get("review")]
            if verdict == "errato":
                self.assertEqual(calls, ["quantity", "context"])
                chunks = (json.loads(row) for row in r.text.splitlines())
                self.assertEqual("".join(chunk["text"] for chunk in chunks if chunk.get("type") == "delta"), last)
                self.assertNotIn(first, r.text)
                self.assertIn(quote, r.text)
                self.assertNotIn(following, r.text)
                self.assertEqual(msg["content"], last)
                self.assertTrue(any("4 parole su 65" in label for label in labels))
                self.assertTrue(any("passaggio rimosso" in label for label in labels))
            else:
                self.assertEqual(calls, ["quantity"])
                self.assertEqual(msg["content"], " ".join([first, following, last]))
                self.assertEqual(any("grandezze incompleto" in label for label in labels), verdict != "ok")

    async def test_targeted_checks_remove_only_the_misattribution_and_its_dependent_sentence(self):
        await self.targeted_review("errato")

    async def test_numeric_screen_preserves_accepted_input(self):
        await self.targeted_review("ok")

    async def test_numeric_comparison_timeout_or_bad_json_keeps_the_existing_reviewed_report(self):
        for verdict in ("timeout", "unreadable"):
            with self.subTest(verdict=verdict):
                await self.targeted_review(verdict)

    async def test_semantic_review_is_private_uses_local_profile_and_retries_without_search(self):
        path = await self.new()
        await self.ask(path, "segreto della chat precedente")
        source = {"url":"https://demo.example.org/a","titolo":"Processi","estratto":"Evaporazione"}
        quote = "Liquid absorbs heat from its surroundings when it evaporates."
        draft = "L’acqua cede calore all’ambiente durante l’evaporazione [1].\n\n[1]"
        calls = []

        async def fake(g, actor, profile, effort, messages, emit, *, max_tokens=None, temperature=None):
            calls.append((effort, max_tokens))
            self.assertEqual(temperature, 0.0 if max_tokens in (1200, 750) else None)
            if messages[0]["content"]==studio_prompts.TOOL_LOOP:
                text = '{"tool":"review","ids":[1]}'
            elif max_tokens == 450:
                text = '{"queries":["evaporazione","water evaporation","calore latente"]}'
            elif max_tokens == 1200:
                self.assertEqual(len(messages), 2)
                self.assertEqual(messages[0]["content"], studio_prompts.REVIEW)
                self.assertNotIn("segreto", str(messages[-1]))
                self.assertNotIn("https:", str(messages[-1]))
                self.assertIn(quote, str(messages[-1]))
                text = json.dumps({"esiti":["errore"],"correzioni":[{"riga":1,"prima":"cede calore all’ambiente",
                    "dopo":"assorbe calore dall’ambiente","fonte":1,"prova":quote}]})
            elif max_tokens == 750:
                self.assertEqual(len(messages),2)
                self.assertEqual(messages[0]["content"],studio_prompts.CONFIRM)
                self.assertNotIn("segreto",str(messages[-1]))
                self.assertNotIn("https:",str(messages[-1]))
                data=json.loads(messages[1]["content"])
                self.assertIn("assorbe calore",data["confronti"][0]["A"])
                self.assertIn("cede calore",data["confronti"][0]["B"])
                self.assertIn(quote,str(data["fonti"]))
                text=json.dumps({"verifiche":[{"A":"si","B":"no","fonte":1,"prova":quote}]})
            else:
                text = draft
            await emit({"type":"delta","text":text})

        with patch.object(studio_research,"_lookup",AsyncMock(return_value=[source])) as lookup, \
             patch.object(studio_research,"_read_page",AsyncMock(return_value=quote)), \
             patch.object(studio,"complete",side_effect=fake):
            answer = await self.ask(path,"Come avviene l'evaporazione?",research="1",style="auto",effort="low")
            self.assertIn('"status":"done"',answer.text)
            self.assertNotIn("cede calore",answer.text)
            self.assertIn("assorbe calore",answer.text)
            self.assertNotIn("Liquid absorbs", "".join(r["text"] for r in map(json.loads,answer.text.splitlines())
                                                         if r.get("type") == "delta"))
            self.assertEqual(calls, [("none",450),("none",450),("low",None),("none",1200),("none",750)])
            before = lookup.await_count
            retry = await self.ask(path,mode="retry",effort="none")
            self.assertEqual(lookup.await_count,before)
            self.assertIn('"status":"done"',retry.text)
            self.assertEqual(len(calls),8)
            msg=(await self.api(path)).json()["messages"][-1]
            self.assertEqual(msg["content"],"L’acqua assorbe calore dall’ambiente durante l’evaporazione [1].")
            self.assertEqual(sum(bool(e.get("review")) for e in msg["events"]),4)

    async def test_lost_confirmation_hides_contested_text_without_losing_a_supported_claim(self):
        path = await self.new()
        src = {"url":"https://demo.example.org/table","titolo":"Risultati","estratto":"Risultati pubblicati"}
        quote = "The fee decreased from 30 to 24 euros. The trial ended on Monday."

        async def fake(g, actor, profile, effort, messages, emit, *, max_tokens=None, temperature=None):
            if messages[0]["content"]==studio_prompts.TOOL_LOOP:
                text = '{"tool":"review","ids":[1]}'
            elif max_tokens == 450:
                text = '{"queries":["contributi","costo studio"]}'
            elif max_tokens == 1200:
                text = json.dumps({"esiti":["errore","ok"],"correzioni":[{"riga":1,
                    "prima":"aumenta","dopo":"diminuisce","fonte":1,"prova":quote}]})
            elif max_tokens == 750:
                raise TimeoutError
            else:
                text = "Il contributo aumenta [1]. La prova termina lunedì [1]."
            await emit({"type":"delta","text":text})

        with patch.object(studio_research,"_lookup",AsyncMock(return_value=[src])), \
             patch.object(studio_research,"_read_page",AsyncMock(return_value=quote)), \
             patch.object(studio,"complete",side_effect=fake):
            answer=await self.ask(path,"Confronta i contributi",research="1",style="auto")
            self.assertIn('"status":"done"',answer.text)
            self.assertIn("Confronto non disponibile",answer.text)
            self.assertNotIn("aumenta",answer.text)
            self.assertNotIn("diminuisce",answer.text)
            self.assertIn("La prova termina lunedì",answer.text)

    async def test_stop_during_comparison_releases_call_and_publishes_neither_version(self):
        path=await self.new()
        source={"url":"https://demo.example.org/process","titolo":"Studio","estratto":"Risultati"}
        quote="The specimen expanded during the experiment."
        entered,cancelled=asyncio.Event(),asyncio.Event()

        async def fake(g, actor, profile, effort, messages, emit, *, max_tokens=None, temperature=None):
            if messages[0]["content"]==studio_prompts.TOOL_LOOP:
                text='{"tool":"review","ids":[1]}'
            elif max_tokens==450:
                text='{"queries":["risultato studio","specimen results"]}'
            elif max_tokens==1200:
                text=json.dumps({"esiti":["errore"],"correzioni":[{"riga":1,"prima":"si è ristretto",
                         "dopo":"si è dilatato","fonte":1,"prova":quote}]})
            elif max_tokens==750:
                entered.set()
                try:
                    await asyncio.Event().wait()
                finally:
                    cancelled.set()
                return
            else:
                text="Il campione si è ristretto [1]."
            await emit({"type":"delta","text":text})

        with patch.object(studio_research,"_lookup",AsyncMock(return_value=[source])), \
                patch.object(studio_research,"_read_page",AsyncMock(return_value=quote)), \
                patch.object(studio,"complete",side_effect=fake):
            work=asyncio.create_task(self.ask(path,"Dati dello studio",research="1",style="auto"))
            await asyncio.wait_for(entered.wait(),3)
            self.assertEqual((await self.api(path+"/stop","POST")).status_code,200)
            result=await asyncio.wait_for(work,3)
            self.assertTrue(cancelled.is_set())
            self.assertIn('"status":"stopped"',result.text)
            self.assertNotIn("ristretto",result.text)
            self.assertNotIn("dilatato",result.text)
            self.assertEqual((await self.api(path)).json()["messages"][-1]["content"],"")

    async def test_stop_during_review_cancels_the_reviewer_without_publishing_a_draft(self):
        path=await self.new()
        hit={"url":"https://demo.example.org/study","titolo":"Nota","estratto":"Dati confermati"}
        entered, cancelled=asyncio.Event(),asyncio.Event()

        async def fake(g, actor, profile, effort, messages, emit, *, max_tokens=None, temperature=None):
            if max_tokens==1200:
                entered.set()
                try:
                    await asyncio.Event().wait()
                finally:
                    cancelled.set()
            else:
                if messages[0]["content"]==studio_prompts.TOOL_LOOP:
                    await emit({"type":"delta","text":'{"tool":"review","ids":[1]}'})
                    return
                text='{"queries":["tema","tema due"]}' if max_tokens else "Bozza privata [1]."
                await emit({"type":"delta","text":text})

        with patch.object(studio_research,"_lookup",AsyncMock(return_value=[hit])), \
                patch.object(studio_research,"_read_page",AsyncMock(return_value="Testo confermato")), \
                patch.object(studio,"complete",side_effect=fake):
            work=asyncio.create_task(self.ask(path,"Un tema di ricerca",research="1",style="auto"))
            await asyncio.wait_for(entered.wait(),3)
            self.assertEqual((await self.api(path+"/stop","POST")).status_code,200)
            result=await asyncio.wait_for(work,3)
            self.assertTrue(cancelled.is_set())
            self.assertIn('"status":"stopped"',result.text)
            self.assertNotIn("Bozza privata",result.text)
            msg=(await self.api(path)).json()["messages"][-1]
            self.assertEqual(msg["content"],"")
            self.assertEqual(msg["status"],"stopped")

    async def test_research_error_and_retry_require_explicit_consent(self):
        path = await self.new()
        for kwargs in ({"research": "2"}, {"style": "invalid"}, {"research": "1", "text": "a" * 501}):
            self.assertEqual((await self.ask(path, **kwargs)).status_code, 400)
        with patch.dict(os.environ, CHAT_SEARXNG_URL=""):
            self.assertEqual((await self.ask(path, research="1")).status_code, 400)
        self.assertFalse(self.sent)
        with patch.object(studio_research, "research", new=AsyncMock(side_effect=ValueError("Nessuna fonte."))) as research:
            self.assertIn("Nessuna fonte.", (await self.ask(path, research="1")).text)
            self.assertEqual((await self.ask(path, mode="retry")).status_code, 409)
            self.assertIn('"status":"done"', (await self.ask(path, mode="edit", style="code")).text)
            self.assertIn('"status":"done"', (await self.ask(path, mode="retry", research="1")).text)
            self.assertEqual(research.await_count, 1)
            self.assertIn(studio_prompts.STYLES["code"], self.sent[-1][1]["messages"][0]["content"])

    async def test_transient_pre_stream_busy_only_once(self):
        count = 0

        async def retry(req):
            nonlocal count
            if req.url.path == "/v1/chat/completions":
                count += 1
                if count == 1:
                    return httpx.Response(409, json={"error": {"code": "busy"}})
            return await self.upstream(req)

        async with httpx.AsyncClient(transport=httpx.MockTransport(retry)) as client:
            with patch.object(g, "http", client):
                response = await self.api("assist", "POST", json={"action": "shorten", "text": "ciao"})
                self.assertEqual(response.json(), {"text": "risposta"})
                self.assertEqual(count, 2)

    async def test_stopping_the_planner_prevents_any_outbound_search(self):
        path = await self.new()
        self.mode = "hold"
        with patch.object(studio_tools, "_search", new=AsyncMock()) as search:
            pending = asyncio.create_task(self.ask(path, style="auto", research="1"))
            await asyncio.wait_for(self.ready.wait(), 3)
            await asyncio.wait_for(self.stream.open.wait(), 3)
            self.assertEqual((await self.api(path + "/stop", "POST")).status_code, 200)
            result = await asyncio.wait_for(pending, 2)
            self.assertIn('"status":"stopped"', result.text)
            self.assertNotIn('"type":"reasoning"', result.text)
            self.assertNotIn("risposta", result.text)
            self.assertTrue(self.stream.closed.is_set())
            search.assert_not_awaited()
        self.mode = "normal"
        self.assertIn('"status":"done"', (await self.ask(path, text="Nuova domanda")).text)

    async def test_partial_draft_is_rejected_and_incomplete_plan_falls_back(self):
        async def truncated(g, actor, profile, effort, messages, emit, *, max_tokens):
            await emit({"type": "delta", "text": "testo interrotto"})
            await emit({"kind": "result", "label": "Raggiunto il limite di generazione."})

        with patch.object(studio, "complete", side_effect=truncated):
            response = await self.api("assist", "POST", json={"action": "correct", "text": "bozza"})
            self.assertIn("limite", response.text)
            self.assertNotIn("testo interrotto", response.text)
            self.assertEqual(await studio.collect(g, {}, {}, {"efforts": []}, [], 450, planning=True), "")
