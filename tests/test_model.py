"""The one model of a family repository (proavuslib.model, ADR 0069), shared by the validator and the map."""

from __future__ import annotations

import unittest

from helpers import FamilyRepoCase, ROOT, TODAY

import build_views  # noqa: E402
from proavuslib.model import BIRTH_FACTS, Model  # noqa: E402
from proavuslib.validator import RepoValidator  # noqa: E402

NELA = "P-20261020-ab-n01"
LUCIE = "P-20261020-ab-l01"
KAREL = "P-20261020-ab-k01"
JOSEF = "P-20261020-ab-j01"
MATEJ = "P-20261020-ab-m01"
ANNA = "P-20261020-ab-a01"
VACLAV = "P-20261020-ab-w01"
OLD_ID = "P-20261020-ab-x01"


class ModelCase(FamilyRepoCase):
    def model(self) -> Model:
        m = Model(self.repo, ROOT, today=TODAY)
        self.assertTrue(m.load())
        return m

    def test_reads_without_checking(self):
        """The model reads the data; the research rules are the validator's."""
        self.edit(KAREL, lambda d: d.update(nickname="not in the schema"))
        m = self.model()
        self.assertIn(KAREL, m.people)
        self.assertEqual(m.report.errors, [])
        self.assertTrue(any("nickname" in e for e in self.validate().errors))

    def test_not_a_family_repository(self):
        (self.repo / "repo.yaml").unlink()
        m = Model(self.repo, ROOT, today=TODAY)
        self.assertFalse(m.load())
        self.assertIn("repo.yaml: missing – not a Proavus family repository", m.report.errors)

    def test_merged_id_resolves(self):
        """A fact about a merged ID (alias) belongs to the person it was merged into."""
        self.edit(KAREL, lambda d: d.update(aliases=[{"id": OLD_ID}]))
        self.edit("A-20261020-ab-b02", lambda d: d.update(subject=OLD_ID))
        m = self.model()
        self.assertEqual(m.canon(OLD_ID), KAREL)
        self.assertIs(m.get(OLD_ID), m.people[KAREL])
        self.assertIn("A-20261020-ab-b02", [a.id for a in m.person_facts[KAREL]])

    def test_family(self):
        m = self.model()
        self.assertEqual(m.own_parents(JOSEF), {ANNA, MATEJ})
        self.assertEqual(m.own_parents(KAREL), {JOSEF})     # the step father is not an own parent
        self.assertEqual({LUCIE, NELA}, m.living)
        self.assertIn(m.best_fact(KAREL, BIRTH_FACTS).data["fact_type"], BIRTH_FACTS)

    def test_validator_and_map_share_the_model(self):
        v = RepoValidator(self.repo, ROOT, today=TODAY)
        self.assertIsInstance(v, Model)
        _, builder = build_views.build_map(self.repo, today=TODAY)
        m = self.model()
        self.assertIsInstance(builder.v, Model)
        self.assertEqual(builder.living, m.living)
        self.assertEqual(builder.minors, m.minors)
        for pid in m.people:
            mine, theirs = m.best_fact(pid, BIRTH_FACTS), builder.v.best_fact(pid, BIRTH_FACTS)
            self.assertEqual(mine and mine.id, theirs and theirs.id, pid)


if __name__ == "__main__":
    unittest.main()
