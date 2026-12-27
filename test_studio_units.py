from unittest import TestCase
import json
import studio_units
import studio_review


class UnitsTest(TestCase):
    def test_explicit_multipliers_and_bound_values_only(self):
        row = {"numero":1, "passaggi": "In modalità di riposo 0,315 kWh per ciclo. Larghezza 812 mm."}
        self.assertEqual(studio_units.enrich("Confronta dimensioni e kWh/100 cicli",[row]),2)
        self.assertCountEqual(row["calcoli"],["812 / 10 = 81.2","0.315 * 100 = 31.5"])
        self.assertEqual(row["passaggi"],"In modalità di riposo 0,315 kWh per ciclo. Larghezza 812 mm.")
        self.assertFalse(studio_units.facts("Consumi e costi",row))
        self.assertEqual(studio_units.facts("kWh / 20 cicli",row)[0][1], "0.315 * 20 = 6.3")
        self.assertFalse(studio_units.facts("kWh / 20 cicli",{"passaggi":"0.2 kWh per ciclo o 0.3 kWh per ciclo."}))
        self.assertFalse(studio_units.facts("kWh / 20 cicli",{"estratto":"0.2 kWh per ciclo"}))

    def test_document_value_stays_in_its_source(self):
        item = {"numero":1,"passaggi":"PDF · Pagina 1 — Consumo in kWh per ci- clo, a carico nominale. 0,413 Acqua media.",
                "verifica_documento":"DEMO"}
        other = {"numero":2, "passaggi":"Totale 456", "verifica_documento":"OTHER"}
        self.assertEqual(studio_units.enrich("kwh/100 cicli", [item,other]),1)
        self.assertEqual(item["calcoli"], ["0.413 * 100 = 41.3"])
        self.assertNotIn("calcoli",other)
        self.assertNotIn("41.3",studio_review._results(other,table=True))
        self.assertIn("41.3",studio_review._results(item,table=True))

    def test_matching_localized_labels_in_a_verified_document(self):
        for label in ("kWh por ci- clo", "kWh par cycle", "kWh pro Be- triebszyklus",
                      "kWh per ciclo", "kWh per cycle", "kWh / cycle"):
            row = {"passaggi":"PDF · Pagina 1 —  " + label + ", example. 0,371 Average.",
                   "verifica_documento":"EXAMPLE"}
            self.assertEqual(studio_units.facts("kWh / 100 cicli",row)[0][1], "0.371 * 100 = 37.1", label)

    def test_no_spurious_conversion_for_multiple_rates_or_asides(self):
        for body in ("kWh per ciclo, 1200 giri. 0.7 Incremento",
                     "PDF · Pagina 1 — kWh per ciclo, intervallo 0.1–0.9. 0.3 Incerto",
                     "PDF · Pagina 1 — kWh per ciclo, numero sconosciuto. 0.3 delle emissioni.",
                     "PDF · Pagina 1 — kg per ciclo. 0.2 Acqua", "kWh per 100 cicli, 48"):
            self.assertFalse(studio_units.facts("kWh/100 cicli",{"passaggi":body,"verifica_documento":"X"}))

    def test_combine_omission_markers_and_trim_empty_sections(self):
        marker = "*Ho omesso un passaggio senza riscontro puntuale nelle fonti citate.*"
        report = "## Risultato\n\nDato [1].\n\n### Note\n" + (marker+"\n")*5+"\n### Conclusioni\n"+marker
        final = studio_review.compact_omissions(report)
        self.assertIn("Dato [1].",final)
        self.assertEqual(final.count("Ho omesso"),1)
        self.assertNotIn("### Note",final)
        self.assertNotIn("### Conclusioni",final)
        self.assertEqual(studio_review.compact_omissions("Test\n"+marker),"Test\n"+marker)

    def test_rebuild_uses_only_opened_sources_with_exact_evidence(self):
        marker = "*Ho omesso un passaggio senza riscontro puntuale nelle fonti citate.*"
        report = studio_review.compact_omissions("Sintesi generica.\n\n**Fonti**\n\n"+marker)
        self.assertNotIn("**Fonti**",report)
        sources = [
            {"numero":1, "titolo":"Meeting", "passaggi":"The committee discovered a new route across the valley, which is marked as a footpath."},
            {"numero":2, "titolo":"Field report", "passaggi":"The authors compare three different methods for measuring temperature in alpine environments."},
            {"numero":3, "titolo":"Snippet", "estratto":"This page was never opened."}]
        m = studio_review.recovery_material(report,sources)
        self.assertEqual([r["id"] for r in m],[1,2])
        self.assertFalse(studio_review.recovery_material("Una frase confermata [1].\\n"+marker, sources))
        facts = [{"id":1, "prova":"discovered a new route across the valley","frase":"Descrive un sentiero che attraversa la valle."},
                 {"id":2,"prova":"compare three different methods for measuring temperature","frase":"Confronta tre metodi di misurazione."}]
        def check(rows):
            return studio_review.recovered_report(json.dumps({"riscontri":rows}),m,sources)
        self.assertIn("Meeting",check(facts))
        self.assertIn("[2]",check(facts))
        for bad in ({"id":True},{"id":1},{"id":3},{"frase":"La temperatura arriva a 55 gradi."},
                    {"prova":"Invented material never found here."},{"frase":"Vai al sito [1](https://example.net/) per continuare."}):
            self.assertFalse(check([facts[0],{**facts[1],**bad}]),bad)

    def test_table_marks_computed_period_values_after_review(self):
        src = [{"numero":1,"passaggi":"0.315 kWh per ciclo."},{"numero":2,"passaggi":"27 kWh per 100 cicli."}]
        studio_units.enrich("kwh/100 cicli",src)
        table = "| Voce | Uno | Due |\n|---|---|---|\n| kWh / 100 cicli | 31,5 [1]¹ | 27 [2] |"
        fixed = studio_review.mark_computed_cells(table,src)
        self.assertIn("| ≈ 31,5 [1] | 27 [2] |", fixed)
        self.assertNotIn("¹",fixed)
        self.assertEqual(studio_review.mark_computed_cells(fixed,src),fixed)
        self.assertEqual(studio_review.mark_computed_cells(table.replace("kWh / 100","kWh / 150"),src),
                         table.replace("kWh / 100","kWh / 150"))
