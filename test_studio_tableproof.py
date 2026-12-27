"""Offline regression tests for column and cell attribution in research tables."""

import unittest

import studio_review as review


def source(number, passage):
    return {"numero": number, "titolo": "Scheda tecnica", "estratto": "", "passaggi": passage}


class ResearchTableProof(unittest.TestCase):
    def test_twelve_rows_with_four_independent_header_sources(self):
        specifications = (
            ("Peso", "g", (1250, 1420, 1370, 1750)),
            ("Autonomia", "min", (74, 82, 91, 67)),
            ("Tempo di ricarica", "min", (160, 170, 180, 190)),
            ("Capacità della batteria", "mAh", (2200, 2400, 2600, 2800)),
            ("Capacità del serbatoio", "ml", (310, 340, 380, 420)),
            ("Assorbimento", "W", (42, 48, 52, 55)),
            ("Rumorosità", "dB", (56, 59, 61, 64)),
            ("Larghezza", "mm", (245, 251, 256, 265)),
            ("Altezza", "mm", (94, 97, 103, 107)),
            ("Lunghezza", "mm", (310, 326, 350, 370)),
            ("Garanzia", "mesi", (12, 24, 30, 36)),
            ("Portata", "m²", (115, 135, 155, 175)),
        )
        sources = [source(i + 1, "\n".join(f"{label}: {values[i]} {unit}."
                                          for label, unit, values in specifications)) for i in range(4)]
        header = ["| Criterio | Alfa [1] | Beta [2] | Gamma [3] | Delta [4] |",
                  "| :--- | ---: | ---: | ---: | ---: |"]
        body, expected = [], []
        for label, unit, values in specifications:
            cells = [f"{v:,} {unit}".replace(",", ".") for v in values]
            body.append("| " + " | ".join([label, *cells]) + " |")
            cited = [f"{cell} [{i}]" for i, cell in enumerate(cells, start=1)]
            expected.append("| " + " | ".join([label, *cited]) + " |")
        draft = "\n".join(header + body)

        self.assertEqual(review.report_checks(draft, sources), [])
        self.assertEqual(review.finalize(draft, sources), ("\n".join(header + expected), ""))

    def test_explicit_cell_citations_override_inherited_sources(self):
        sources = [source(1, "Durata di 14 ore. Prezzo 299 euro."),
                   source(2, "Durata di 18 ore. Prezzo 379 euro."),
                   source(3, "Durata di 21 ore.")]
        draft = ("| Voce | Uno [1] | Due [2] | Tre [3] |\n"
                 "| --- | --- | --- | --- |\n"
                 "| Durata | 14 ore [2] | 14 ore [1] | 21 ore |\n"
                 "| Prezzo | 299 euro | 299 euro | — |")
        report, warning = review.finalize(draft, sources)

        self.assertIn("| Durata | — | 14 ore [1] | 21 ore [3] |", report)
        self.assertIn("| Prezzo | 299 euro [1] | — | — |", report)
        self.assertTrue(warning)
        self.assertEqual(review.report_checks(report, sources), [])

    def test_adjacent_citations_are_grouped_only_within_the_same_cell(self):
        sources = [source(1, "Larghezza di 22 mm."), source(2, "Profondità di 43 mm.")]
        draft = ("| Misura | Primo | Secondo |\n| --- | --- | --- |\n"
                 "| Dimensioni | 22 × 43 mm [1][2] | 22 mm [2] |\n"
                 "| Modifiche | 22 mm [1], poi 43 mm | [2] 43 mm |")
        report, warning = review.finalize(draft, sources)

        self.assertIn("| Dimensioni | 22 × 43 mm [1][2] | — |", report)
        self.assertIn("| Modifiche | — | [2] 43 mm |", report)
        self.assertTrue(warning)

    def test_footer_inherits_around_explicit_and_empty_cells(self):
        sources = [source(1, "12 ore, 310 grammi."), source(2, "18 ore, 450 grammi.")]
        draft = ("Criterio | Modello Uno | Modello Due\n--- | :---: | ---:\n"
                 "Autonomia | 12 ore [1] | 18 ore\nPeso | | 450 grammi\n"
                 "**Fonti** | [1] | [2]")
        expected = ("Criterio | Modello Uno | Modello Due\n--- | :---: | ---:\n"
                    "Autonomia | 12 ore [1] | 18 ore [2]\nPeso | | 450 grammi [2]")

        self.assertEqual(review.report_checks(draft, sources), [])
        self.assertEqual(review.finalize(draft, sources), (expected, ""))
        self.assertEqual(review.column_sources(expected, sources), expected)

    def test_conflicting_or_unknown_metadata_does_not_authorize_a_cell(self):
        sources = [source(1, "Durata di 14 ore."), source(2, "Durata di 18 ore.")]
        draft = ("| Voce | Uno [1] | Due [2] | Tre [9] |\n| --- | --- | --- | --- |\n"
                 "| Durata | 14 ore | 18 ore | 18 ore |\n| Fonte | [2] | [2] | [2] |")
        report, warning = review.finalize(draft, sources)

        self.assertIn("| Durata | — | 18 ore [2] | — |", report)
        self.assertIn("| Voce | Uno [1] | Due [2] | Tre |", report)
        self.assertNotIn("[9]", report)
        self.assertTrue(warning)

    def test_signed_and_grouped_italian_figures_match_only_equivalent_values(self):
        sources = [source(1, "Cost of 1,234.50 euros. Variation of -2.5%. Volume 1250 liters."
                             " Distance 1500 metres. Value 1.25. Separately, 1234 and 5.")]
        draft = ("| Indicatore | [1] Edizione 2025 |\n| --- | --- |\n"
                 "| Prezzo | € 1.234,50 |\n| Variazione | −2,50% |\n"
                 "| Volume | 1\u202f250 litri |\n| Distanza | 1.500 m |\n"
                 "| Segno opposto | 2,50% |\n| Falso raggruppamento | 1.234.5 |")
        report, _ = review.finalize(draft, sources)

        for value in ("€ 1.234,50", "−2,50%", "1\u202f250 litri", "1.500 m"):
            self.assertIn(f"{value} [1]", report)
        self.assertIn("| Segno opposto | — |", report)
        self.assertIn("| Falso raggruppamento | — |", report)

    def test_literal_citations_and_pipes_never_change_attribution(self):
        sources = [source(1, "Modalità di prova. Durata di 14 ore."), source(2, "Durata di 29 ore.")]
        draft = ("| Voce | Modello [1] | Altro [2](https://example.test/x/(295)) |\n"
                 "| --- | --- | --- |\n"
                 "| Dettaglio | ``29 [8][8] a\\|b`` | [Scheda [8]](https://example.test/2026) |\n"
                 "| Durata | 14 ore | 29 ore |")
        report, warning = review.finalize(draft, sources)

        self.assertIn("``29 [8][8] a\\|b``", report)
        self.assertIn("[Scheda [8]](https://example.test/2026)", report)
        self.assertIn("| Durata | 14 ore [1] | — |", report)
        self.assertTrue(warning)

    def test_reference_link_is_not_an_inline_or_header_citation(self):
        sources = [source(1, "Durata di 14 ore."), source(2, "Durata di 29 ore.")]
        for link in ("[scheda][2]", '<a href="https://example.test">[2]</a>'):
            with self.subTest(link=link):
                draft = (f"| Voce | Uno [1] | Due {link} |\n| --- | --- | --- |\n"
                         f"| Durata | 14 ore | 29 ore {link} |\n\n"
                         "[2]: https://example.test/technical-sheet")
                report, warning = review.finalize(draft, sources)
                self.assertIn("| Durata | 14 ore [1] | — |", report)
                self.assertIn(f"Due {link}", report)
                self.assertTrue(warning)

    def test_uncertain_confirmation_omits_only_the_disputed_cell(self):
        sources = [source(1, "La durata dichiarata è di 14 ore."), source(2, "Il valore è di 18 ore.")]
        old = ("| Voce | Uno [1] | Due [2] |\n| --- | --- | --- |\n"
               "| Durata | 14 ore [1] | 18 ore [2] |")
        result, changed, retained, complete = review.confirm_revision(old, old.replace("14 ore", "98 ore"),
                                                                      sources, "")

        self.assertEqual((changed, retained, complete), (0, 0, False))
        self.assertIn("| Durata | — | 18 ore [2] |", result)
        self.assertEqual(review.finalize(result, sources), (result, ""))

    def test_fenced_and_indented_examples_are_untouched(self):
        table = ("| Voce | Uno [1] |\n| --- | --- |\n| Esempio | 999 [99] |")
        fenced = "````md\n" + table + "\n```\n" + table + "\n````"
        indented = "\n".join("    " + line for line in table.splitlines())
        draft = "Dato di contesto [1].\n\n" + fenced + "\n\n" + indented
        sources = [source(1, "Dato di contesto.")]

        self.assertEqual(review.column_sources(draft, sources), draft)
        self.assertEqual(review.finalize(draft, sources), (draft, ""))
        code_first = indented + "\n\nDato di contesto [1]."
        self.assertEqual(review.finalize(code_first, sources), (code_first, ""))

    def test_incomplete_block_never_lends_a_reference_to_its_neighbor(self):
        sources = [source(1, "Il valore è 14 ore.")]
        draft = ("Valore citato [1].\n\n| Voce | Uno [1] | Due |\n| --- | --- | --- |\n"
                 "| Durata | 14 ore | Test riuscito [1] | Cella in eccesso |")
        self.assertEqual(review.column_sources(draft, sources), draft)

        report, warning = review.finalize(draft, sources)
        self.assertIn("Valore citato [1].", report)
        self.assertIn("Ho omesso la tabella", report)
        self.assertNotIn("14 ore", report)
        self.assertTrue(warning)

    def test_completely_unsubstantiated_or_empty_tables_get_plain_feedback(self):
        sources = [source(1, "Il dispositivo funziona in modalità Eco.")]
        for value in ("999 ore", "—", "", "Non disponibile"):
            with self.subTest(value=value):
                draft = f"| Voce | Uno [1] |\n| --- | --- |\n| Durata | {value} |"
                report, warning = review.finalize(draft, sources)
                self.assertIn("Ho omesso la tabella", report)
                self.assertNotIn("|", report)
                self.assertTrue(warning)


if __name__ == "__main__":
    unittest.main()
