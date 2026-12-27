"""Selection, grounding, fallback and search boundaries of automatic Rich Chat."""
import asyncio
import json
import unittest
from unittest.mock import AsyncMock, patch

import studio_api as api
import studio_autorich as auto
import studio_research as search
import studio_rich as rich


class Job:
    def __init__(self, text, answer, **metadata):
        self.text = text
        self.rich = True
        self.reply = {"content":answer, "style":"auto", "events":[], **metadata}
        self.g = self.profile = self.actor = self.model = None

    async def emit(self, event):
        self.reply["events"].append(event)


def select(kind):
    async def choose(g, actor, profile, model, messages, max_tokens, **kw):
        proposals = json.loads(messages[-1]["content"])["proposte"]
        match = next(x for x in proposals if x["type"] == kind)
        return json.dumps({"view": match["id"]})
    return choose


TASKS = "Ordine consigliato\n\n- [ ] Prendi la chiave\n- [ ] Prepara le scatole\n- [ ] Fotografa i contatori\n\nBuon lavoro!"
TABLE = "Nota iniziale.\n\n| Mese | Accessi |\n|---|---|\n| Gen | 81 |\n| Feb | 90 |\n| Mar | 72 |\n\nIl picco è in febbraio."
PROCESS = "Schema del servizio\n\nClient → Gateway → Worker → Archivio\n\nIl worker salva i risultati."


class AutomaticUI(unittest.IsolatedAsyncioTestCase):
    async def assert_selection(self, text, answer, kind, inline, **metadata):
        job = Job(text, answer, **metadata)
        with patch.object(api, "collect", new=AsyncMock(side_effect=select(kind))) as call:
            self.assertTrue(await auto.maybe_run(job))
            self.assertFalse(await auto.maybe_run(job))
            call.assert_awaited_once()
            self.assertTrue(call.await_args.kwargs["planning"])
        self.assertEqual(len(job.reply["events"]),1)
        event = job.reply["events"][0]
        self.assertTrue(event["automatic"])
        self.assertEqual(event.get("inline"), inline)
        self.assertNotIn("fallback",event)
        self.assertEqual(job.reply["content"],answer)
        ui = rich.parse_payload(json.dumps(event["ui"]))
        self.assertEqual(len(ui["blocks"]),1)
        block = ui["blocks"][0]
        self.assertEqual(block["type"],kind)
        return block

    async def test_tasks_keep_the_original_text_and_checked_states(self):
        block = await self.assert_selection("Come mi organizzo per il trasloco?",TASKS,"checklist","list")
        self.assertEqual([x["label"] for x in block["items"]],
                         ["Prendi la chiave","Prepara le scatole","Fotografa i contatori"])
        self.assertEqual([x["checked"] for x in block["items"]],[False]*3)

    async def test_checklist_keeps_an_entire_long_instruction(self):
        item = ("Metti un'etichetta con **destinazione e contenuto** sul lato lungo della scatola. "
                "Scegli una posizione visibile anche con più scatole impilate e fotografa il contrassegno "
                "per ritrovare rapidamente quello che ti serve.")
        answer = "- [ ] Chiudi le scatole\n- [ ] " + item + "\n- [ ] Prendi le chiavi"
        job = Job("Devo organizzarmi per domani.", answer, presentation_hint="checklist")
        with patch.object(api,"collect",new_callable=AsyncMock) as model:
            self.assertTrue(await auto.maybe_run(job))
            model.assert_not_awaited()
        items = job.reply["events"][0]["ui"]["blocks"][0]["items"]
        self.assertEqual(items[1]["label"], item.replace("**",""))
        self.assertEqual(len(items),3)
        self.assertEqual(list(auto._lists(answer.replace(item,"a"*513))), [])
        self.assertEqual(list(auto._lists(answer.replace(item,item+" [1]"))), [])

    async def test_checkboxes_and_basic_formatting(self):
        block = await self.assert_selection("Ho già comprato il pane, mi organizzi il resto?",
                                           "- [x] **Pane**\n- [ ] Latte", "checklist","list")
        self.assertEqual([x["checked"] for x in block["items"]],[True,False])

    async def test_chart_or_table_is_the_models_decision_on_the_same_answer(self):
        original = "Come sta andando il sito?"
        chart = await self.assert_selection(original,TABLE,"chart","table")
        self.assertEqual([x[chart["series"][0]["dataKey"]] for x in chart["data"]],[81,90,72])
        data = await self.assert_selection("Mi servono i valori con precisione.",TABLE,"table","table")
        self.assertEqual(len(data["rows"]),3)

    async def test_free_series_bound_to_input(self):
        block = await self.assert_selection("Gen 12 | Feb 22 | Mar 31","Crescono ogni mese.","chart",None)
        self.assertEqual([x[block["series"][0]["dataKey"]] for x in block["data"]],[12,22,31])

    async def test_flow_edges_are_bound_to_actual_order(self):
        block = await self.assert_selection("Quale percorso segue la richiesta?",PROCESS,"diagram","flow")
        self.assertEqual([n["label"] for n in block["nodes"]],["Client","Gateway","Worker","Archivio"])
        self.assertEqual(len(block["edges"]),3)
        self.assertEqual(block["edges"][1],{"from":"n1","to":"n2"})

    async def test_parameter_bounds_cannot_come_from_model(self):
        block = await self.assert_selection("Vorrei giocare con diverse combinazioni, da 2 a 12 core e da 4 a 32 GB di RAM.",
                                            "Parti da ciò che ti serve.","form",None)
        self.assertEqual([(f["min"],f["max"]) for f in block["fields"]],[(2,12),(4,32)])
        self.assertEqual([f["label"] for f in block["fields"]], ["core", "GB di RAM"])
        sliders = auto._ranges("CPU da 2 a 8 core e RAM da 4 a 32 GB.")
        self.assertEqual([f["label"] for f in sliders["block"]["fields"]], ["CPU (core)", "RAM (GB)"])
        self.assertIsNone(auto._ranges("Il 2026-03-10 uscirà un aggiornamento."))
        self.assertIsNone(auto._ranges("Ho pagato 1.500 e 2.000 euro."))
        self.assertIsNone(auto._ranges("Budget da 4 a 3 euro"))

    async def test_selected_literal_options_only(self):
        text = "Posso scegliere tra piano Base, Pro o Premium e tra fatturazione mensile o annuale."
        choice = {"view":"options","choices":[{"label":"piano","options":["Base","Pro","Premium"]},
                                             {"label":"fatturazione","options":["mensile","annuale"]}]}
        job = Job(text,"Scegli una combinazione.")
        with patch.object(api,"collect",new=AsyncMock(return_value=json.dumps(choice))):
            self.assertTrue(await auto.maybe_run(job))
        fields = job.reply["events"][0]["ui"]["blocks"][0]["fields"]
        self.assertEqual([f["label"] for f in fields],["piano","fatturazione"])
        self.assertEqual([v["value"] for v in fields[0]["options"]],["Base","Pro","Premium"])
        choice["choices"][1]["options"][-1]="trimestrale"
        with patch.object(api,"collect",new=AsyncMock(return_value=json.dumps(choice))):
            self.assertFalse(await auto.maybe_run(Job(text,"Scegli una combinazione.")))

    async def test_plain_and_simple_views_have_no_second_call(self):
        tests = [Job("Ciao", "Ciao!"), Job("12 + 7", "19"),
                 Job("Riordina in prosa, solo testo", TASKS), Job("Niente grafici", TABLE),
                 Job("Risultati in markdown only", TABLE), Job("Senza diagrammi", PROCESS),
                 Job("Traduci il documento", TASKS), Job("Scrivi il codice",TASKS,style="code"),
                 Job("Rispondi",TABLE,style="write"), Job("Proponi del testo",TASKS,plain=True),
                 Job("Come procedo?",TASKS,clarification={"question":"Serve un dato"}),
                 Job("Come procedo?",TASKS,events=[{"kind":"workspace"}]),
                 Job("Come procedo?",TASKS,events=[{"kind":"file","video":{"n":1}}]),
                 Job("Qual è il flusso?", "```\n"+PROCESS+"\n```"),
                 Job("Qual è il flusso?", "Il segreto è una password.\n\n"+PROCESS),
                 Job("Elenca i risultati","- [Uno](https://example.org)\n- Due\n- Tre"),
                 Job("Spiegami le misure","| Mese | Dati |\n| --- | --- |\n| Gen | 8 [1] |\n| Feb | 9 [2] |\n| Mar | 12 [3] |")]
        with patch.object(api,"collect",new_callable=AsyncMock) as model:
            for job in tests:
                with self.subTest(question=job.text):
                    self.assertFalse(await auto.maybe_run(job))
            model.assert_not_awaited()

    async def test_abstention_and_invalid_model_outputs(self):
        for result in ('{"view":"none"}','not JSON','{"view":"form"}', '{"view":"tasks-1","action":"run"}',
                       '{"view":"tasks-1","view":"tasks-1"}','{"view":[]}', '{"view":"tasks-1","ui":{}}'):
            with self.subTest(result=result), patch.object(api,"collect",new=AsyncMock(return_value=result)):
                job = Job("Dammi dei motivi",TASKS)
                self.assertFalse(await auto.maybe_run(job))
                self.assertEqual(job.reply["events"],[])
                self.assertEqual(job.reply["content"],TASKS)
                self.assertTrue(job.presentation_decided)
        with patch.object(api,"collect",new=AsyncMock(return_value='{"view":"none"}')):
            job = Job("Cosa indicano questi valori?",TABLE)
            self.assertFalse(await auto.maybe_run(job))
            self.assertTrue(job.reply["plain"])

    async def test_optional_call_never_hides_the_answer_or_swallows_stop(self):
        for failure in (api.Failure("unavailable"), TimeoutError()):
            with patch.object(api,"collect",new=AsyncMock(side_effect=failure)):
                job = Job("Mi aiuti a organizzarmi?", TASKS)
                self.assertFalse(await auto.maybe_run(job))
                self.assertEqual(job.reply["content"],TASKS)
        with patch.object(api,"collect",new=AsyncMock(side_effect=asyncio.CancelledError)):
            with self.assertRaises(asyncio.CancelledError):
                await auto.maybe_run(Job("Mi aiuti a organizzarmi?", TASKS))


class AutomaticTurn(unittest.IsolatedAsyncioTestCase):
    """The HTTP API, stored turn and retry must agree on any visual decision."""
    import test_studio as _fixture
    asyncSetUp = _fixture.StudioTest.asyncSetUp
    api = _fixture.StudioTest.api
    ask = _fixture.StudioTest.ask
    new = _fixture.StudioTest.new
    upstream = _fixture.StudioTest.upstream

    async def test_first_record_and_plain_preference_are_persistent(self):
        path = await self.new()
        result = await self.ask(path,"Solo testo. Saluta.",style="auto",web="0")
        frames = [json.loads(d) for d in result.text.splitlines()]
        self.assertEqual(frames[0]["type"],"accepted")
        self.assertEqual(frames[-1],{"type":"done","status":"done","plain":True})
        stored = (await self.api(path)).json()["messages"][-1]
        self.assertEqual(stored["request_id"],frames[0]["request_id"])
        self.assertTrue(stored["plain"])
        self.assertFalse(any(e.get("kind") == "rich" for e in stored["events"]))

    async def test_for_a_complete_configuration_render_only_grounded_controls_and_save_the_alternative(self):
        path = await self.new()
        text = "Posso scegliere da 2 a 12 core e da 4 a 32 GB di RAM. Voglio provare le combinazioni."
        plan = {"mode":"given","purpose":"configure","material":["2 a 12 core","4 a 32 GB"],"view":"form"}
        with patch.object(api.Job,"plan",new=AsyncMock(return_value=json.dumps(plan))) as planner:
            for i in range(2):
                response = (await self.ask(path,mode="retry",style="auto") if i
                            else await self.ask(path,text,style="auto",web="auto"))
                self.assertIn('"status":"done"',response.text)
                stored = (await self.api(path)).json()["messages"][-1]
                views = [e for e in stored["events"] if e.get("kind")=="rich"]
                self.assertEqual(len(views),1)
                self.assertTrue(views[0]["automatic"] and views[0]["direct"])
                self.assertIn("GB di RAM",stored["content"])
                self.assertEqual([x["min"] for x in views[0]["ui"]["blocks"][0]["fields"]],[2,4])
                self.assertFalse(stored["web"])
            planner.assert_awaited_once()
            self.assertFalse(self.sent)

    async def test_preferences_do_not_turn_into_product_claims(self):
        path = await self.new()
        text = "Posso scegliere tra piano Base, Pro o Premium e tra fatturazione mensile o annuale."
        choice = {"view":"options","choices":[{"label":"piano","options":["Base","Pro","Premium"]},
                                             {"label":"fatturazione","options":["mensile","annuale"]}]}
        plan = {"mode":"given","purpose":"configure","material":["piano Base","mensile o annuale"],"view":"form"}
        with patch.object(api.Job,"plan",new=AsyncMock(return_value=json.dumps(plan))), \
             patch.object(api,"collect",new=AsyncMock(return_value=json.dumps(choice))) as selector:
            response=await self.ask(path,text,style="auto",web="auto")
            self.assertIn('"status":"done"',response.text)
            saved = (await self.api(path)).json()["messages"][-1]
            self.assertIn("Premium",saved["content"])
            self.assertIn("annuale",saved["content"])
            self.assertFalse(self.sent)
            selector.assert_awaited_once()
            self.assertEqual(saved["events"][-1]["ui"]["blocks"][0]["fields"][1]["type"],"select")

    async def test_series_uses_the_bound_tool_only_for_a_deliberate_choice(self):
        path = await self.new()
        text = ("A gennaio ho incassato 1200 €, a febbraio 1600 €, a marzo 1400 € "
                "e ad aprile 2100 €. A colpo d’occhio come sto andando?")
        with patch.object(api.Job,"plan",new=AsyncMock(return_value='{"mode":"perform"}')) as planner:
            response=await self.ask(path,text,style="auto",web="auto")
            self.assertIn('"status":"done"',response.text)
            saved=(await self.api(path)).json()["messages"][-1]
            self.assertEqual(saved["presentation_action"], "analyze")
            self.assertIn("525 €",saved["content"])
            self.assertIn("75%",saved["content"])
            self.assertFalse(self.sent)
            planner.assert_awaited_once()
            self.assertIn('"mode":"perform"',planner.await_args.args[0][0]["content"])
            event,=saved["events"]
            self.assertTrue(event["automatic"])
            self.assertEqual(event["inline"],"table")
            self.assertEqual([x["c1"] for x in event["ui"]["blocks"][0]["data"]],[1200,1600,1400,2100])
        with patch.object(api.Job,"plan",new=AsyncMock(return_value='{"mode":"local"}')):
            other = await self.new()
            await self.ask(other,text + " Spiegami le ragioni.",style="auto",web="auto")
            saved=(await self.api(other)).json()["messages"][-1]
            self.assertNotIn("presentation_action",saved)
            self.assertTrue(self.sent)

    async def test_tool_contract_never_takes_precedence_over_a_request_for_public_facts(self):
        import studio_agent
        for line in ("Cerca fonti ufficiali", "Confronta col mercato", "Verifica sul web"):
            text = f"Ho da 2 a 16 core e da 4 a 32 GB di RAM. {line}."
            fake = AsyncMock(return_value='{"mode":"perform"}')
            agent = studio_agent.Agent(fake,AsyncMock())
            with patch.object(search, "_lookup", new=AsyncMock(return_value=[])):
                await search.quick_search(text,agent.emit,fake,agent=agent)
            self.assertNotIn('"mode":"perform"',fake.await_args_list[0].args[0][0]["content"])
            self.assertIsNone(agent.presentation_action)

    async def test_non_interactive_clients_keep_their_original_protocol(self):
        path = await self.new()
        result = await self.ask(path,"Buongiorno")
        self.assertNotIn('"type":"accepted"',result.text)
        self.assertIn('"type":"delta"',result.text)

    async def test_only_simple_greetings_skip_lookup(self):
        with patch.object(search, "_lookup", new=AsyncMock(return_value=[])) as lookup:
            for greeting in ("Ciao, come va?", "Ciao!", "Buongiorno, tutto bene?", "Hi, how are you?"):
                planner = AsyncMock()
                self.assertEqual(await search.quick_search(greeting, AsyncMock(), planner), (None,"",None))
                planner.assert_not_awaited()
            lookup.assert_not_awaited()
            await search.quick_search("Ciao, come va il mercato immobiliare?", AsyncMock(),
                                      AsyncMock(return_value='{"mode":"local"}'))
            self.assertGreater(lookup.await_count,0)

    async def test_grounded_percentage_factors_use_the_calculator_without_a_search(self):
        import studio_agent
        for expression, expected in (("65*0.8","52"),("65*(1-20/100)","52"),("65*1.2","78"),("65*0.68","")):
            agent = studio_agent.Agent(AsyncMock(),AsyncMock())
            self.assertEqual(await agent.math(expression, "Ho 65 euro e un tasso del 20%"), expected)
        self.assertEqual(await agent.math("65*0.8","Ho 65 euro e 20 biglietti"),"")


class Scope(unittest.IsolatedAsyncioTestCase):
    async def route(self, text, plan, *, force=False):
        emit = AsyncMock()
        with patch.object(search,"_lookup",new=AsyncMock(return_value=[])) as lookup:
            r = await search.quick_search(text, emit, AsyncMock(return_value=json.dumps(plan)), force=force)
        return r,lookup.await_count

    async def test_supplied_content_can_stay_local(self):
        for text, chunks in [
            ("Ecco le vendite degli ultimi mesi: Gen 120, Feb 180, Mar 155. Come vanno?",["Gen 120","Mar 155"]),
            ("Ho cinque cose da fare. Prendere il latte e fare il pieno. Mi aiuti?",["Prendere il latte","fare il pieno"]),
            ("Nel mio flusso il cliente chiama il gateway e il gateway invia al worker.",["cliente","gateway"]),
            ("Posso provare da 2 a 12 core e da 4 a 32 GB di RAM. Aiutami a decidere.",["12 core","32 GB"]),
        ]:
            with self.subTest(text=text):
                result, calls=await self.route(text, {"mode":"given","purpose":"organize","material":chunks})
                self.assertEqual(calls,0)
                self.assertEqual(result,(None,"",None))

    async def test_model_cannot_skip_verification_on_an_external_request(self):
        for text in ("Caratteristiche Epson EF-62W", "Chi è il sindaco di Roma?", "Quante lune ha Marte?",
                     "Ho 10, 20 e 30 euro. Quanto costa la versione aggiornata?", "Qual è la popolazione dell'Islanda oggi?",
                     "Ho i dati 3, 5 e 9. Cerca le fonti ufficiali e verifica online.", "Qual è la temperatura di Marte?"):
            with self.subTest(text=text):
                _,calls=await self.route(text,{"mode":"given","purpose":"explain","material":text.split()[:2]})
                self.assertGreater(calls,0)
        _,calls=await self.route("Ho 3, 4 e 5. Organizza i dati.",{"mode":"local"},force=True)
        self.assertGreater(calls,0)

    def test_given_still_needs_grounded_input(self):
        plan = {"mode":"given","purpose":"explain","material":["Roma","Londra"]}
        self.assertFalse(search._supplied_task("Dove sono Roma e Londra?",plan))
        self.assertFalse(search._supplied_task("Nel mio caso dove sono le persone?",plan))
        self.assertFalse(search._supplied_task("Ho un dubbio su Roma",dict(plan,material=["Roma","Roma"])))
        self.assertFalse(search._supplied_task("Mi organizzi i dati 1, 2, 3?",{"mode":"web"}))


if __name__ == "__main__":
    unittest.main()
