"""Document selection, source attribution and fallbacks in the real report path."""
from copy import deepcopy
import json
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

import studio_api as api
import studio_evidence_table as tables
import studio_review


QUESTION = ("Confronta in tabella Sony ZX-731A e ZX-732B. Usa solo EPREL. "
            "Indica la profondità in cm e il consumo di acqua in litri per ciclo.")


def fixture():
    sources, events = [], []
    for n, code, depth, water in [(3, "ZX732B", "64", "32"), (7, "ZX731A", "58", "41")]:
        url = f"https://eprel.ec.europa.eu/fiches/electronics/Fiche_{81120 + n}_IT.pdf"
        body = (f"PDF · Pagina 1 — Sony Identificativo del modello: {code} "
                f"Dimensioni in cm Profon- dità {depth} Parametri del ciclo. "
                f"Consumo di acqua in litri per ciclo, con il programma eco\n"
                f"PDF · Pagina 1 — 40-60 sulla prova. Il dato effettivo varia. {water} Misura successiva 84")
        sources.append({"numero": n, "titolo": f"EPREL · {code} · Scheda informativa",
                        "url": url, "verifica_documento": code, "passaggi": body, "estratto": "Non usare 601"})
        events.append({"kind": "result", "n": n, "url": url, "full": True})
    return sources, events


class DocumentProjection(unittest.TestCase):
    def setUp(self):
        self.rows, self.events = fixture()

    def prepare(self, question=QUESTION):
        return tables.prepare(question, self.rows, self.events)

    def test_pdf_sampling_does_not_invent_adjacency_after_skipped_text(self):
        import studio_research as web
        from studio_measurements import extract_measurements

        first = "accelerometro " + "x" * 460 + " Profondità in cm"
        last = "77 Accelerometro " + "y" * 461
        with patch.object(web, "PAGE_CHARS", 1060):
            skipped = web._pdf_passages("Pagina 1\n" + "\n".join((first, "z" * 480, last)), "accelerometro")
            adjacent = web._pdf_passages("Pagina 1\n" + first + "\n" + last, "accelerometro")
        self.assertIn("\f", skipped)
        self.assertLessEqual(len(skipped), 1060)
        self.assertNotIn("zzz", skipped)
        self.assertEqual(extract_measurements(skipped), [])
        self.assertEqual([r["value"] for r in extract_measurements(adjacent)], ["77"])

    def test_explicit_axes_override_only_the_table_orientation(self):
        for instructions in ("Metti i modelli in colonna.", "Una colonna per prodotto.",
                             "Models as columns.", "Metti le misure sulle righe.",
                             "One row for each measurement.", "Un modello per colonna."):
            with self.subTest(instructions=instructions):
                p = self.prepare(QUESTION + " " + instructions)
                projected = tables.selected('{"vista":"modelli"}', p, self.rows)
                self.assertIn("| ZX-731A | ZX-732B |", projected)
                self.assertFalse(tables.selected('{"vista":"sintesi"}', p, self.rows))
        for instructions in ("Una riga per modello.", "Models as rows.", "Mostra le misure in colonna."):
            with self.subTest(instructions=instructions):
                p = self.prepare(QUESTION + " " + instructions)
                projected = tables.selected('{"vista":"misure"}', p, self.rows)
                self.assertIn("| ZX-731A | 58 [7]", projected)
        for ambiguous in ("Non mettere i modelli in colonna.", "Modelli in colonna o prodotti in riga?"):
            self.assertEqual(tables._requested_rows(ambiguous), "")

    def test_read_merging_cannot_invent_a_cell_across_distinct_excerpts(self):
        import studio_agent
        from studio_measurements import extract_measurements
        old = "PDF · Pagina 1 — Parametri del dispositivo, dimensioni in cm Profondità"
        new = "PDF · Pagina 1 — 91 Valore non pertinente"
        mixed = studio_agent._merge_read(old, new, "dimensioni", "profondità")
        self.assertIn("\f", mixed)
        self.assertEqual(extract_measurements(mixed), [])
        adjacent = old + "\n" + new
        expanded = studio_agent._merge_read(adjacent, "PDF · Pagina 1 — Altri parametri", "parametri", "dati")
        self.assertEqual([r["value"] for r in extract_measurements(expanded)], ["91"])

    def test_targeted_pdf_search_keeps_nonconsecutive_passages_separate(self):
        import studio_research as web
        lines = ["start", "a", "skipped", "b", "end"]
        passages = [(0, i, "PDF · Pagina 1 — " + ("match " if i in (0, 4) else "") + x)
                    for i, x in enumerate(lines)]
        excerpt = web._find_nearby(passages, [1] * 5, "match", clipped=set())
        self.assertNotIn("skipped", excerpt)
        self.assertEqual(excerpt.count("\f"), 1)
        self.assertLess(excerpt.index("start"), excerpt.index("end"))

    def test_cells_follow_the_question_and_not_search_order(self):
        p = self.prepare()
        answer = tables.selected('{"vista":"modelli"}', p, self.rows)
        self.assertIn("| ZX-731A | 58 [7] | 41 [7] |", answer)
        self.assertIn("| ZX-732B | 64 [3] | 32 [3] |", answer)
        self.assertIn("Profondità (cm) | Acqua per ciclo (L)", answer)
        self.assertLess(answer.index("ZX-731A"), answer.index("ZX-732B"))
        self.assertNotIn("601", answer)
        self.assertNotIn("40-60", answer)
        self.assertEqual(studio_review.report_checks(answer, self.rows), [])

    def test_column_orientation_and_original_excerpts(self):
        p = self.prepare()
        answer = tables.selected('{"vista":"misure"}', p, self.rows)
        self.assertIn("| Misura | ZX-731A | ZX-732B |", answer)
        self.assertIn("| Profondità (cm) | 58 [7] | 64 [3] |", answer)
        self.assertIn("| Acqua per ciclo (L) | 41 [7] | 32 [3] |", answer)
        for excerpt in p.excerpts():
            row = next(r for r in self.rows if r["numero"] == excerpt["n"])
            self.assertEqual(excerpt["url"], row["url"])
            source = " ".join(row["passaggi"].split())
            self.assertTrue(all(frag in source for frag in excerpt["excerpt"].split(" … ")))
            self.assertLessEqual(len(excerpt["excerpt"]), 420)

    def test_selector_receives_only_question_and_column_names(self):
        p = self.prepare()
        data = json.loads(p.choice()[1]["content"])
        self.assertEqual(set(data), {"domanda", "colonne_disponibili"})
        self.assertEqual(data["domanda"], QUESTION)
        self.assertEqual(data["colonne_disponibili"], list(p.columns))
        for bad in ["https", "passaggi", "601", "64", "40-60", "58"]:
            self.assertNotIn(bad, str(p.choice()))

    def test_invented_or_open_selections_cannot_supply_data(self):
        p = self.prepare()
        for raw in ('', '[]', '{}', 'non JSON', 'false', '{"vista":"sintesi"}', '{"vista":"test"}',
                    '{"vista":"modelli","valori":[11,12]}', '{"vista":[]}', 'extra {"vista":"misure"}'):
            with self.subTest(raw=raw):
                self.assertEqual(tables.selected(raw, p, self.rows), "")
        with patch.object(studio_review, "report_checks", return_value=["invalid"]):
            self.assertEqual(tables.selected('{"vista":"modelli"}', p, self.rows), "")

    def test_only_exact_verified_full_sources(self):
        for key, value in (("titolo", "EPREL ZX732B/C"), ("numero", 7), ("numero", True),
                           ("tipo_fonte", "Secondary"), ("verifica_documento", "ZX732"),
                           ("url", "https://eprel.ec.europa.eu.invalid/fiches/x/Fiche_1234_IT.pdf"),
                           ("url", "https://name@eprel.ec.europa.eu/fiches/x/Fiche_1234_IT.pdf"),
                           ("url", self.rows[1]["url"]), ("passaggi", ""), ("passaggi", None)):
            with self.subTest(key=key, val=value):
                rows, events = fixture()
                rows[0][key] = value
                if key == "url":
                    events[0]["url"] = value
                self.assertIsNone(tables.prepare(QUESTION, rows, events))
        for ev in ([], self.events[:1], [self.events[0], dict(self.events[1], full=False)],
                   [dict(self.events[0], url="https://example.org/x"), self.events[1]]):
            self.assertIsNone(tables.prepare(QUESTION, self.rows, ev))

    def test_variants_and_multiple_products_in_document_are_not_merged(self):
        for literal in ("ZX732B/B", "ZX732B-PLUS", "ZX732B e ZX731A", "ZQ732B"):
            rows = deepcopy(self.rows)
            rows[0]["passaggi"] = rows[0]["passaggi"].replace("ZX732B", literal)
            self.assertIsNone(tables.prepare(QUESTION, rows, self.events), literal)
        self.assertIsNone(tables.prepare(QUESTION, self.rows * 2, self.events))

    def test_extra_columns_incompatible_or_scaled_units_are_not_invented(self):
        for q in (QUESTION + " E anche la lunghezza.", QUESTION.replace("cm", "mm"),
                  QUESTION.replace("litri", "ml"), QUESTION.replace("per ciclo", "per 100 cicli"),
                  QUESTION.replace("solo EPREL", "solo il produttore"),
                  QUESTION.replace("solo EPREL", "EPREL e schede ufficiali del produttore"),
                  "Confronta i prezzi di Sony ZX-731A e ZX-732B.", "Dimmi la profondità di ZX-731A."):
            with self.subTest(q=q):
                self.assertIsNone(self.prepare(q))
        self.rows[0]["passaggi"] = self.rows[0]["passaggi"].replace("in cm", "in mm")
        self.assertIsNone(self.prepare(QUESTION.replace(" in cm", "")))

    def test_contradictory_evidence_disables_the_shortcut(self):
        self.rows[0]["passaggi"] += "\nProfondità 29 cm."
        self.assertIsNone(self.prepare())

    def test_manufacturer_sources_also_work_without_registry_exception(self):
        q = "Compare Sony ZX-732B and ZX-731A by depth in mm. One row per product."
        for source, event in zip(self.rows, self.events):
            code = source.pop("verifica_documento")
            source.update(titolo=f"Sony {code}", url="https://www.sony.com/products/" + code,
                          passaggi="Sony " + code + "\nDepth: 294 mm.\nWidth: 832 mm.")
            event["url"] = source["url"]
        p = self.prepare(q)
        self.assertEqual(p.columns, ("Depth (mm)",))
        self.assertIn("294 [3]", tables.selected('{"vista":"modelli"}', p, self.rows))
        self.assertIsNone(self.prepare(q + " Use only EPREL."))


class ProjectionFlow(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.rows, self.events = fixture()
        self.output = []

        async def emit(e):
            self.output.append(e)

        parts = [{"type": "text", "text": QUESTION},
                 {"type": "text", "text": "\n\nFonti del turno corrente.\n" + json.dumps({"fonti": self.rows})}]
        self.job = SimpleNamespace(text=QUESTION, reply={"research": True, "style": "auto", "events": self.events},
                                   emit=emit, parts=parts, files=[], actor={}, profile={}, g=None,
                                   model={"efforts": ["none", "low"]}, effort="low")
        self.messages = [{"role": "system", "content": "system"}, {"role": "user", "content": api.content(parts)}]

    async def test_planner_receives_only_document_measurements_from_the_respective_source(self):
        import studio_agent
        import studio_research
        plan = AsyncMock(return_value='{"tool":"review","ids":[1,2]}')
        reads = AsyncMock(side_effect=AssertionError("unexpected additional read"))
        with patch.object(studio_research, "_read_page", reads):
            await studio_agent.Agent(plan, self.job.emit).run(
                QUESTION, self.rows, ["ZX-731A", "ZX-732B"], products=studio_research._product_codes(QUESTION))
        plan.assert_awaited_once()
        choices = json.loads(plan.await_args.args[0][1]["content"])["fonti"]
        self.assertEqual(len(choices), 2)
        for choice, expected, other in zip(choices, ("64 cm", "58 cm"), ("41 L/ciclo", "32 L/ciclo")):
            fields = ", ".join(choice["misure_lette"])
            self.assertIn(expected, fields)
            self.assertNotIn(other, fields)
            self.assertNotIn("601", fields)
        reads.assert_not_awaited()

    async def test_report_uses_metered_selection_and_repeats_no_source_request(self):
        with patch.object(api, "collect", AsyncMock(return_value='{"vista":"misure"}')) as select, \
                patch.object(api, "complete", AsyncMock(side_effect=AssertionError("unexpected synthesis"))):
            await api.Job.reviewed_report(self.job, self.messages)
        self.assertTrue(select.await_args.kwargs["verification"])
        self.assertEqual(select.await_count, 1)
        self.assertEqual(len([e for e in self.output if e.get("action") == "excerpts"]), 1)
        self.assertEqual([e["type"] for e in self.output if e.get("type")], ["delta"])
        self.assertIn("41 [7] | 32 [3]", self.output[-1]["text"])

    async def test_declined_or_interrupted_selection_runs_the_ordinary_writer(self):
        for value in ('{"vista":"sintesi"}', "bad JSON", TimeoutError(), api.Failure("busy", 429)):
            with self.subTest(value=value):
                select = AsyncMock(side_effect=value) if isinstance(value, Exception) else AsyncMock(return_value=value)
                with patch.object(api, "collect", select), patch.object(api, "complete", AsyncMock(
                        side_effect=RuntimeError("ordinary writer invoked"))) as full:
                    with self.assertRaisesRegex(RuntimeError, "ordinary writer"):
                        await api.Job.reviewed_report(self.job, self.messages)
                self.assertIn("58 [7]", full.await_args.args[4][-1]["content"])
                self.assertNotIn("58 [7]", self.messages[-1]["content"])

    async def test_opt_out_and_word_limits_skip_the_selector(self):
        for updates, suffix in (({"plain": True}, ""), ({"style": "write"}, ""), ({}, " Massimo 80 parole.")):
            job = SimpleNamespace(**vars(self.job))
            job.reply = {**job.reply, **updates}
            job.text += suffix
            with patch.object(api, "collect", AsyncMock()) as select, \
                    patch.object(api, "complete", AsyncMock(side_effect=RuntimeError("ordinary writer invoked"))):
                with self.assertRaisesRegex(RuntimeError, "ordinary writer"):
                    await api.Job.reviewed_report(job, self.messages)
                select.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
