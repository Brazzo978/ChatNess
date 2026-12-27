"""Coverage for extracting grounded interactive data candidates."""

import json
import unittest

from studio_dataview import candidates, trend_summary
from studio_rich import parse_payload


def gfm(header, *rows):
    def line(cells):
        return " | ".join(cells)

    return "\n".join([line(header), line(["---"] * len(header)), *(line(row) for row in rows)])


class DataViewTests(unittest.TestCase):
    def checked(self, question="", answer="", refs=()):
        choices = candidates(question, answer, refs)
        self.assertLessEqual(len(choices), 4)
        for choice in choices:
            self.assertEqual(choice.keys(), {"kind", "block", "inline", "summary"})
            self.assertEqual(choice["block"]["type"], choice["kind"])
            self.assertIn(choice["inline"], ("table", None))
            self.assertLessEqual(len(choice["summary"]), 320)
            payload = {"version": "1.0", "blocks": [choice["block"]]}
            self.assertEqual(parse_payload(json.dumps(payload), source_refs=refs), payload)
        return choices

    def test_from_prose_without_chart_command(self):
        question = ("Le vendite degli ultimi mesi: gennaio 120, febbraio 180, marzo 155, "
                    "aprile 230. Come stanno andando?")
        chart, table = self.checked(question, "C’è stato un aumento complessivo.")
        self.assertIsNone(chart["inline"])
        self.assertEqual(chart["block"]["chartType"], "line")
        self.assertEqual(chart["block"]["series"][0]["label"], "Le vendite degli ultimi mesi")
        self.assertEqual(chart["block"]["data"], [
            {"c0": "gennaio", "c1": 120}, {"c0": "febbraio", "c1": 180},
            {"c0": "marzo", "c1": 155}, {"c0": "aprile", "c1": 230},
        ])
        self.assertEqual(table["block"]["rows"][3], {"c0": "aprile", "c1": "230"})

    def test_pipes_weekdays_and_bullets(self):
        for text, labels, values in (
            ("Gen 12 | Feb 22 | Mar 31", ["Gen", "Feb", "Mar"], [12, 22, 31]),
            ("Lunedì: 4, martedì: 8, mercoledì: 6", ["Lunedì", "martedì", "mercoledì"], [4, 8, 6]),
            ("Temperature:\n- A: 2 °C\n- B: −3 °C\n- C: 7 °C", ["A", "B", "C"], [2, -3, 7]),
            ("Vendite: 2023: 12, 2024: 22, 2025: 31", ["2023", "2024", "2025"], [12, 22, 31]),
        ):
            with self.subTest(text=text):
                chart = self.checked(answer=text)[0]["block"]
                self.assertEqual([point["c0"] for point in chart["data"]], labels)
                self.assertEqual([point["c1"] for point in chart["data"]], values)

    def test_prefers_answer_table_when_there_are_two_data_sources(self):
        question = "Gen 12 | Feb 22 | Mar 31"
        answer = gfm(("Mese", "Vendite"), ("Gen", "120"), ("Feb", "125"), ("Mar", "130"))
        chart, table = self.checked(question, answer)
        self.assertEqual(chart["inline"], "table")
        self.assertEqual(table["inline"], "table")
        self.assertEqual(chart["block"]["xAxisLabel"], "Mese")
        self.assertEqual(chart["block"]["series"], [{"dataKey": "c1", "label": "Vendite"}])
        self.assertEqual([point["c1"] for point in chart["block"]["data"]], [120, 125, 130])

    def test_percentages_and_signed_values(self):
        answer = gfm(("Giorno", "Variazione (%)"), ("A", "−2,50%"), ("B", "+3,25%"), ("C", "4,75%"))
        chart, table = self.checked(answer=answer)
        self.assertEqual(chart["block"]["yAxisLabel"], "%")
        self.assertIn("Unità %", chart["summary"])
        self.assertEqual([point["c1"] for point in chart["block"]["data"]], [-2.5, 3.25, 4.75])
        self.assertEqual([row["c1"] for row in table["block"]["rows"]], ["−2,50%", "+3,25%", "4,75%"])

    def test_clear_grouped_decimals_in_both_locales(self):
        for raw in (
            ("-€ 1.234,50", "€ 1.250,75", "€ 3 456,90"),
            ("-€ 1,234.50", "€ 1,250.75", "€ 3 456.90"),
        ):
            with self.subTest(raw=raw):
                answer = gfm(("Mese", "Importo"), *zip(("Gen", "Feb", "Mar"), raw))
                chart, table = self.checked(answer=answer)
                self.assertEqual(chart["block"]["yAxisLabel"], "€")
                self.assertEqual([point["c1"] for point in chart["block"]["data"]], [-1234.5, 1250.75, 3456.9])
                self.assertEqual([row["c1"] for row in table["block"]["rows"]], list(raw))

    def test_does_not_guess_ambiguous_decimals_or_round_precision(self):
        for raw in (
            ("1,120", "2,850", "3,000"),
            ("1.120", "2.850", "3.000"),
            ("-0", "1", "2"),
            ("1234567890123456", "1234567890123457", "1234567890123458"),
            ("0.012345678901234567", "0.02", "0.03"),
        ):
            with self.subTest(raw=raw):
                answer = gfm(("Periodo", "Valore"), *zip(("A", "B", "C"), raw))
                table, = self.checked(answer=answer)
                self.assertEqual(table["kind"], "table")
                self.assertEqual([row["c1"] for row in table["block"]["rows"]], list(raw))

    def test_only_shared_explicit_scale_for_multiple_series(self):
        rows = [("A", "10", "20"), ("B", "11", "21"), ("C", "12", "22")]
        for headers in (
            ("Intervallo", "Entrate (€)", "Uscite (€)"),
            ("Intervallo", "Carica [Wh]", "Scarica [Wh]"),
        ):
            with self.subTest(headers=headers):
                chart, _ = self.checked(answer=gfm(headers, *rows))
                self.assertEqual(chart["kind"], "chart")
                self.assertEqual(chart["block"]["data"][2], {"c0": "C", "c1": 12, "c2": 22})
        for headers in (
            ("Intervallo", "Entrate (€)", "Variazione (%)"),
            ("Intervallo", "Entrate", "Uscite"),
            ("Intervallo", "Entrate (€)", "Codice"),
        ):
            with self.subTest(headers=headers):
                self.assertEqual([cand["kind"] for cand in self.checked(answer=gfm(headers, *rows))], ["table"])

    def test_no_chart_for_mixed_cells_totals_duplicates_or_fewer_than_three_rows(self):
        for raw_rows in (
            (("A", "1 kg"), ("B", "2 g"), ("C", "3 kg")),
            (("A", "1 kg"), ("B", "2"), ("C", "3 kg")),
            (("A", "1"), ("B", "2"), ("Totale", "3")),
            (("A", "1"), ("a", "2"), ("C", "3")),
            (("A", "1"), ("B", "2"), ("C", "—")),
            (("A", "1"), ("B", "2")),
        ):
            with self.subTest(rows=raw_rows):
                self.assertEqual([cand["kind"] for cand in self.checked(
                    answer=gfm(("Etichetta", "Misura"), *raw_rows))], ["table"])

    def test_id_aliases_never_become_series(self):
        for header in ("ID record", "Codice articolo", "ISBN", "Versione", "Anno", "Numero di serie"):
            with self.subTest(header=header):
                answer = gfm(("Nome", header), ("A", "18"), ("B", "22"), ("C", "24"))
                self.assertEqual([cand["kind"] for cand in self.checked(answer=answer)], ["table"])
        self.assertEqual(self.checked(question="I codici: Alfa 123, Beta 456, Gamma 789."), [])

    def test_filterable_text_table_and_escaped_pipe(self):
        answer = "| Progetto | Stato |\n| :--- | ---: |\n| A | In corso |\n| B \\| C | Pronto |"
        table, = self.checked(answer=answer)
        self.assertEqual(table["kind"], "table")
        self.assertEqual(table["inline"], "table")
        self.assertEqual(table["block"]["rows"][1], {"c0": "B | C", "c1": "Pronto"})

    def test_emphasis_on_whole_plain_labels_only(self):
        answer = gfm(("**Attività**", "__Giorno__"), ("**Musica**", "Lunedì"), ("Teatro", "Venerdì"))
        table, = self.checked(answer=answer)
        self.assertEqual(table["block"]["columns"][0]["label"], "Attività")
        self.assertEqual(table["block"]["rows"][0], {"c0":"Musica", "c1":"Lunedì"})
        for value in ("**Musica [1]**", "**[Musica](url)**", "**Musica** in aula", "__12 GB__"):
            self.assertEqual(self.checked(answer=answer.replace("**Musica**", value)), [])

    def test_citations_and_markup_remain_in_markdown(self):
        for cell in ("3 [1]", "[3][nota]", "[3](https://example.com)", "3 [1–2]", "`3`", "**3**", "3 &amp;"):
            with self.subTest(cell=cell):
                answer = gfm(("Voce", "Quantità"), ("A", "1"), ("B", "2"), ("C", "3"), ("D", cell))
                self.assertEqual(self.checked(answer=answer, refs=(1, 2)), [])
        self.assertEqual(self.checked(answer="A: 1\nB: 2\nC: 3\nD: 4 [1]", refs=(1,)), [])

    def test_ragged_gfm_is_never_an_inline_partial_table(self):
        body = gfm(("A", "B"), ("A", "1"), ("B", "2"), ("C", "3"))
        self.assertEqual(self.checked(answer=body + "\nD | 4 | extra"), [])
        self.assertEqual(self.checked(answer=body + "\nProsa senza riga vuota"), [])

    def test_code_or_examples_inside_literal_blocks_do_not_become_data(self):
        for text in (
            "```text\nJan 12 | Feb 22 | Mar 31\n```",
            "~~~\nJan 12 | Feb 22 | Mar 31\n    ~~~\nA | B\n--- | ---\nA | 1\nB | 2\nC | 3\n~~~",
            "`Jan 12 | Feb 22 | Mar 31`",
            "Codice in linea `\nJan 12 | Feb 22 | Mar 31\n`",
            "<pre>\nJan 12 | Feb 22 | Mar 31\n</pre>",
            "\n    Jan 12 | Feb 22 | Mar 31",
            "A = 4, B = 2, C = 8",
        ):
            with self.subTest(text=text):
                self.assertEqual(self.checked(answer=text), [])

    def test_datasets_are_not_joined_and_candidate_count_is_bounded(self):
        self.assertEqual(self.checked("Gen: 1\nFeb: 2", "Mar: 3\nApr: 4"), [])
        body = "\n\n".join(gfm(("Voce", f"Valore {index}"), ("A", "1"), ("B", "2"), ("C", "3"))
                             for index in range(6))
        choices = self.checked(answer=body)
        self.assertEqual([choice["block"]["series"][0]["label"] for choice in choices],
                         [f"Valore {index}" for index in range(4)])


class TrendSummaryTests(unittest.TestCase):
    def checked(self, question):
        summary = trend_summary(question)
        self.assertIsNotNone(summary)
        self.assertEqual(summary.keys(), {"block", "text", "markdown"})
        chart = summary["block"]
        payload = {"version": "1.0", "blocks": [chart]}
        self.assertEqual(parse_payload(json.dumps(payload)), payload)
        self.assertEqual(chart["chartType"], "line")
        self.assertEqual(len(chart["series"]), 1)
        self.assertEqual(
            summary["markdown"].splitlines()[0],
            f"| {chart['xAxisLabel']} | {chart['series'][0]['label']} |",
        )
        for line, point in zip(summary["markdown"].splitlines()[2:], chart["data"], strict=True):
            _, label, number, _ = line.split("|")
            self.assertEqual(label.strip(), point[chart["xKey"]])
            self.assertEqual(float(number), point[chart["series"][0]["dataKey"]])
        return summary

    def test_incassi_and_exact_distance_from_mean(self):
        summary = self.checked("A gennaio ho incassato 1200 €, a febbraio 1600 €, a marzo 1400 € "
                               "e ad aprile 2100 €. A colpo d’occhio come sto andando?")
        self.assertEqual(summary["block"]["yAxisLabel"], "€")
        self.assertIn("A gennaio il valore era 1.200 € ed è salito a 2.100 € ad aprile (+900 €, +75%)",
                      summary["text"])
        self.assertIn("(−200 €)", summary["text"])
        self.assertIn("massimo è 2.100 € (aprile), 525 € sopra la media di 1.575 €", summary["text"])
        self.assertIn("| gennaio | 1200 |", summary["markdown"])

    def test_sales_without_currency(self):
        summary = self.checked("Queste sono le vendite degli ultimi mesi: gennaio 120, febbraio 180, "
                               "marzo 155, aprile 230. Come stanno andando?")
        self.assertIn("(+110, circa +91,67%)", summary["text"])
        self.assertIn("(−25)", summary["text"])
        self.assertIn("58,75 sopra la media di 171,25", summary["text"])

    def test_percentage_points_positive_baseline_and_zero_baseline(self):
        baseline = self.checked("Gen: 2,5%, Feb: 3%, Mar: 3,5%")
        self.assertIn("(+1 p.p., +40%)", baseline["text"])
        from_zero = self.checked("Gen: 0%, Feb: 2%, Mar: 8%")
        self.assertIn("(+8 p.p.)", from_zero["text"])
        self.assertNotIn("(+8 p.p.,", from_zero["text"])
        self.assertIn("media di circa 3,33%", from_zero["text"])

    def test_preserves_prefix_currency_and_signed_values(self):
        summary = self.checked("Gen EUR -20, Feb EUR 5, Mar EUR 10")
        self.assertEqual(summary["block"]["yAxisLabel"], "EUR")
        self.assertIn("era −20 EUR ed è salito a 10 EUR a Mar (+30 EUR)", summary["text"])
        self.assertIn("Lo scarto più ampio", summary["text"])

    def test_iso_calendar_quarters_and_table_input(self):
        for question in (
            "Gen 2024: 2, Feb 2024: 4, Mar 2024: 6",
            "2024-01-01: 2; 2024-01-12: 4; 2024-02-29: 6",
            "Q4 2023: 2, Q1 2024: 4, Q2 2024: 6",
            "Lun 2 | Mar 4 | Mer 6",
            gfm(("Mese", "Quantità (kg)"), ("Gen", "2"), ("Feb", "4"), ("Mar", "6")),
        ):
            with self.subTest(question=question):
                summary = self.checked(question)
                self.assertEqual([point["c1"] for point in summary["block"]["data"]], [2, 4, 6])

    def test_mixed_units_invalid_order_and_unexplained_numbers_fall_back(self):
        for question in (
            "Gen 1 kg, Feb 2 g, Mar 3 kg",
            "Gen 1, Feb 2, Mar 3 €",
            "Gen 1, Mar 2, Feb 3",
            "Gen 1, Gennaio 2, Feb 3",
            "Nov 1, Dic 2, Gen 3",
            "Gen 1, Feb 2, 2024-03-01 3",
            "2024-02-28 1, 2024-02-29 2, 2024-02-30 3",
            "Il budget è 500 €, gennaio 120 €, febbraio 130 €, marzo 180 €",
            "Gen 12 | Feb 22 | Mar 31. Stimami aprile con un margine del 20%.",
            "Gen 12 | Feb 22 | Mar 31\n\nGen 9 | Feb 19 | Mar 29",
            "Gen 1,250; Feb 2,500; Mar 3,750",
            "A gennaio incassati 12 €, a febbraio spesi 22 €, a marzo 31 €",
            "Gen circa 12, Feb 22, Mar 31",
            "Gen 12, Feb 22, Mar 31.\n\n```\n5\n```",
            "Gen 12, Feb 22",
        ):
            with self.subTest(question=question):
                self.assertIsNone(trend_summary(question))


if __name__ == "__main__":
    unittest.main()
