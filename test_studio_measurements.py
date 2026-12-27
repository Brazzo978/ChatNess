"""Offline tests for source-backed measurements and ambiguous passages."""

import unittest

from studio_measurements import extract_measurements


def facts(passage):
    return {row["key"]: row for row in extract_measurements(passage)}


class StudioMeasurementsTest(unittest.TestCase):
    def assert_measurement(self, passage, key, value, unit, quote=None):
        row = facts(passage)[key]
        self.assertEqual((row["value"], row["unit"]), (value, unit))
        self.assertIn(row["quote"], passage)
        if quote is not None:
            self.assertEqual(row["quote"], quote)
        return row

    def test_fragmented_dimensions_and_water_regression(self):
        for depth, water in (("54", "43"), ("47", "38"), ("52,5", "39,2")):
            passage = (
                "PDF · Pagina 1 — Parametri generali del prodotto: Parametro Valore "
                "Parametro Valore Altezza 85 Larghez- za 60 Capacità nomina-\n"
                "PDF · Pagina 1 — le(a)   (kg) 8,0 Dimensioni in cm Profon- dità "
                f"{depth} Indice di efficienza energetica(a)   (EEIW) 36,4 "
                "Classe di efficienza energetica(a) A\n"
                "PDF · Pagina 1 — 0,331 Consumo di acqua in litri per ciclo, con il programma eco\n"
                "PDF · Pagina 1 — 40-60 in una combinazione di carichi pieni e parziali. Il consu- "
                "mo effettivo di acqua dipende dalle modalità d’uso dell’appa- recchio e dalla durezza "
                f"dell’ac- qua. {water} Capaci- tà nomi- nale 28 Metà 28"
            )
            with self.subTest(depth=depth, water=water):
                self.assert_measurement(
                    passage, "depth", depth, "cm", f"Dimensioni in cm Profon- dità {depth}"
                )
                water_row = self.assert_measurement(passage, "water_per_cycle", water, "L/ciclo")
                self.assertTrue(water_row["quote"].endswith(f"dell’ac- qua. {water}"))
                self.assertIn("\nPDF · Pagina 1 — 40-60", water_row["quote"])
                self.assertEqual(set(facts(passage)), {"depth", "water_per_cycle"})

    def test_direct_and_grouped_dimensions(self):
        passage = "Dimensions (mm): Height 89; Width 43,5; Depth 53.0. Lunghezza: 2 metri."
        self.assert_measurement(passage, "height", "89", "mm", "Dimensions (mm): Height 89")
        self.assert_measurement(passage, "width", "43,5", "mm", "Dimensions (mm): Height 89; Width 43,5")
        self.assert_measurement(passage, "depth", "53.0", "mm")
        self.assert_measurement(passage, "length", "2", "m", "Lunghezza: 2 metri")

    def test_hyphenation_across_page_fragments_preserves_source_quote(self):
        passage = "PDF · Page 2 — Measurements in cm: Hei-\nPDF · Page 2 — ght 82"
        self.assert_measurement(passage, "height", "82", "cm", passage.split(" — ", 1)[1])

    def test_parentheses_and_repeated_units(self):
        passage = (
            "Profondità (cm): 41,25 cm\n"
            "Water consumption (litres per cycle) | 9.5 L/cycle\n"
            "Consumo di energia: 0,83 kWh/ciclo"
        )
        self.assert_measurement(passage, "depth", "41,25", "cm", "Profondità (cm): 41,25 cm")
        self.assert_measurement(passage, "water_per_cycle", "9.5", "L/ciclo")
        self.assert_measurement(passage, "energy_per_cycle", "0,83", "kWh/ciclo")

    def test_english_description_with_program_number(self):
        passage = (
            "PDF · Page 2 — Water consumption in litres per cycle, using programme standard 23 "
            "with mixed loads. Actual use depends on the load. 17.50 Load duration"
        )
        self.assert_measurement(passage, "water_per_cycle", "17.50", "L/ciclo")

    def test_short_ratio_pattern_needs_the_period_and_unit(self):
        unsupported = (
            "Water consumption: 220 L per 100 cycles",
            "Water consumption: 220 L",
            "Water consumption (L/cycle): 220 L per 100 cycles",
            "Water consumption (L/cycle): 220 Litres per 100 cycles",
            "Consumo di acqua: 4 L/min",
            "Consumo di energia: 70 kWh per 100 cicli",
            "PDF · Pagina 1 — Consumo di acqua in litri per ciclo, con il programma X. 45-60 Durata",
            "PDF · Pagina 1 — Consumo di acqua in litri per ciclo, con il programma X. 45 della capacità",
            "PDF · Pagina 1 — Consumo di acqua in litri per ciclo, con il programma X: Potenza. 45 Watt",
            "Water consumption in litres per cycle, with programme standard 23. 21 Height",
        )
        for passage in unsupported:
            with self.subTest(passage=passage):
                self.assertEqual(extract_measurements(passage), [])

    def test_never_extracts_across_page_boundaries(self):
        passages = (
            "PDF · Pagina 1 — Depth\nPDF · Pagina 2 — 46 cm",
            "PDF · Pagina 1 — Dimensions in cm\nPDF · Pagina 2 — Profondità 48",
            "Page 1\nMeasurements (mm)\nPage 2\nWidth 47",
            "Depth (cm)\f53",
            "PDF · Pagina 1 — Consumo di acqua in litri per ciclo, con il programma eco\n"
            "PDF · Pagina 2 — 40-60 in una combinazione di carichi. 41 Capacità nominale",
        )
        for passage in passages:
            with self.subTest(passage=passage):
                self.assertEqual(extract_measurements(passage), [])

    def test_dimensions_with_missing_or_ambiguous_evidence(self):
        passages = (
            "Profondità 55",
            "Dimensioni (cm): Capacità nominale 8 Profondità 54",
            "Profondità (cm): 42-49",
            "Depth: 18 cm – 20 cm",
            "Depth: 18 and 20 cm",
            "Depth: 18 × 20 × 42 cm",
            "Depth (mm): 180 cm",
            "Depth (cm): 20 INCHES",
            "Depth (cm): 20, 40",
            "Depth (cm): 1.2.3",
            "Depth: 17 cm³",
            "Depth: 17 cm/s",
            "Depth: 17 cm / s",
        )
        for passage in passages:
            with self.subTest(passage=passage):
                self.assertEqual(extract_measurements(passage), [])

    def test_conflicts_abstain_and_equivalent_duplicates_collapse(self):
        passage = (
            "Depth: 54 cm\nDepth: 540 mm\nProfondità: 0,54 metri\n"
            "Width: 42 cm\nWidth: 432 mm\n"
            "Water consumption: 10.2 L/cycle\nConsumo d’acqua: 10,20 L/ciclo\n"
        )
        self.assertEqual(set(facts(passage)), {"depth", "water_per_cycle"})
        self.assert_measurement(passage, "depth", "54", "cm")
        self.assert_measurement(passage, "water_per_cycle", "10,20", "L/ciclo")
        conflict = passage + "PDF · Page 2 — Water consumption: 12 L/cycle"
        self.assertEqual(set(facts(conflict)), {"depth"})

    def test_limits_quote_to_a_local_fragment(self):
        passage = (
            "PDF · Page 2 — Water consumption in litres per cycle, using programme standard "
            + "with mixed loads " * 50 + ". 15 Capacity"
        )
        self.assertEqual(extract_measurements(passage), [])


if __name__ == "__main__":
    unittest.main()
