"""Name variants (ADR 0069): spelling, women's surnames, Daitch–Mokotoff, given names of a region, misread initials."""

from __future__ import annotations

import unittest

from helpers import ROOT

from proavuslib import names  # noqa: E402
from proavuslib.frontmatter import load_yaml  # noqa: E402

CZ = names.load(ROOT, ["cz"])


class Spelling(unittest.TestCase):
    def test_fold_and_spell(self):
        self.assertEqual(names.fold("  Řezník  Ů "), "reznik u")
        self.assertEqual(names.spell("Nowack"), "novak")
        self.assertEqual(names.spell("Schmidt"), "smidt")
        self.assertEqual(names.spell("Hoffmann"), "hofman")
        self.assertEqual(names.spell("Thoma"), "toma")

    def test_women_surnames(self):
        self.assertIn("novak", names.feminine("novakova"))
        self.assertIn("svoboda", names.feminine("svobodova"))
        self.assertIn("pokusny", names.feminine("pokusna"))
        self.assertLessEqual({"vzork", "vzorka", "vzorkovy"}, names.feminine("vzorkova"))   # -ová and -á: noun and adjective surnames


class DaitchMokotoff(unittest.TestCase):
    def test_reference_codes(self):
        """Codes published with the method and used by other implementations."""
        cases = {"Auerbach": {"097400", "097500"}, "Ohrbach": {"097400", "097500"}, "Lipshitz": {"874400"},
                 "Lippszyc": {"874400", "874500"}, "Lewinsky": {"876450"}, "Levinski": {"876450"},
                 "Szlamawicz": {"486740"}, "Shlamovitz": {"486740"}, "Peters": {"739400", "734000"},
                 "Moskowitz": {"645740"}}
        for word, codes in cases.items():
            self.assertEqual(names.daitch_mokotoff(word), codes, word)

    def test_czech_letters(self):
        self.assertEqual(names.daitch_mokotoff("Novák"), names.daitch_mokotoff("Nowak"))
        self.assertTrue(names.daitch_mokotoff("Nowack") & names.daitch_mokotoff("Novák"))
        self.assertEqual(names.daitch_mokotoff("Černík"), names.daitch_mokotoff("Tschernik"))     # č as cz
        self.assertEqual(names.daitch_mokotoff("Řehák"), names.daitch_mokotoff("Rzehak"))         # ř as rz
        self.assertEqual(names.daitch_mokotoff(""), set())


class Levels(unittest.TestCase):
    def test_levels(self):
        cases = [("Pokusná", "Pokusný", "exact"), ("Nováková", "Novak", "exact"), ("Svobodová", "Svoboda", "exact"),
                 ("Vzorková", "Vzorkový", "exact"), ("Vzorkový", "Vzorková", "exact"),
                 ("Novák", "Nowak", "spelling"), ("Josef", "Josephus", "given"), ("Václav", "Wenzel", "given"),
                 ("Wenceslaus", "Vaclav", "given"), ("Pokuszny", "Pokusný", "phonetic"), ("Černík", "Tschernik", "phonetic"),
                 ("Jan", "Jana", None), ("Anna", "Jan", None), ("Pokorný", "Šokorný", None)]
        for a, b, level in cases:
            self.assertEqual(CZ.match(a, b), level, (a, b))

    def test_every_word_of_the_query(self):
        self.assertEqual(CZ.match("Josef Pokusny", "Josephus Pokusny filius"), "given")
        self.assertIsNone(CZ.match("Josef Pokusny", "Anna nata Pokusna"))

    def test_without_a_region(self):
        bare = names.load(ROOT, [])
        self.assertIsNone(bare.match("Josef", "Josephus"))
        self.assertEqual(bare.match("Novák", "Nowak"), "spelling")
        self.assertEqual(bare.misreadings("Pokorný"), [])

    def test_misread_initials_are_suggestions(self):
        self.assertEqual(CZ.misreadings("Pokorný"), ["Šokorný", "Řokorný"])     # Ř and R fold alike
        self.assertEqual(CZ.misreadings("Novák"), [])


class RegionFiles(unittest.TestCase):
    def test_a_form_in_one_line_only(self):
        for path in sorted((ROOT / "regions").glob("*/names.yaml")):
            data = load_yaml(path.read_text(encoding="utf-8"))
            seen: dict[str, str] = {}
            for groups in data["given_names"].values():
                for group in groups:
                    for form in group:
                        key = names.spell(str(form))
                        self.assertEqual(seen.setdefault(key, group[0]), group[0], f"{path}: {form}")


if __name__ == "__main__":
    unittest.main()
