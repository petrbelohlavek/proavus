"""The query layer: index views/proavus.db and tools/query.py (ADR 0069), on the fictional family."""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import sqlite3
import unittest

from helpers import FamilyRepoCase, ROOT, TODAY

import build_views  # noqa: E402
import query  # noqa: E402
from proavuslib import index as idx  # noqa: E402
from proavuslib.model import BIRTH_FACTS, DEATH_FACTS  # noqa: E402
from proavuslib.schemas import SchemaSet  # noqa: E402

SRC = "SO-20261020-ab-s01"
REC = "R-20261020-ab-r01"
NELA = "P-20261020-ab-n01"
LUCIE = "P-20261020-ab-l01"
KAREL = "P-20261020-ab-k01"
JOSEF = "P-20261020-ab-j01"
MATEJ = "P-20261020-ab-m01"


def fact(id_, subject, fact_type, date=None, **extra):
    data = {"id": id_, "type": "assertion", "kind": "fact", "subject": subject, "fact_type": fact_type}
    if date is not None:
        data["date"] = date
    data.update(extra)
    data.setdefault("citations", [{"source": SRC, "detail": "fictional"}])
    data["confidence"] = "possible"
    return data


class QueryCase(FamilyRepoCase):
    def run_query(self, *args) -> tuple[int, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = query.main(["--repo", str(self.repo), *args], today=TODAY)
        return code, out.getvalue() + err.getvalue()

    def answer(self, *args) -> dict:
        code, out = self.run_query("--json", *args)
        self.assertEqual(code, 0, out)
        return json.loads(out)

    def db(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.repo / idx.INDEX_PATH)
        self.addCleanup(conn.close)
        return conn


class SchemaCoverage(unittest.TestCase):
    """Every field of every schema is a typed column or explicitly only in header_json (ADR 0069)."""

    def setUp(self):
        regions = sorted(p.parent.name for p in (ROOT / "regions").glob("*/schema-ext.yaml"))
        self.schemas = SchemaSet(ROOT, regions)
        self.assertEqual(self.schemas.extension_errors, [])
        conn = sqlite3.connect(":memory:")
        conn.executescript(idx.TABLES)
        self.columns = {t: {r[1] for r in conn.execute(f"PRAGMA table_info({t})")}
                        for (t,) in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        conn.close()

    def check_target(self, where: str, target: str) -> None:
        if target == idx.JSON:
            return
        for alt in target.split("|"):
            table, _, column = alt.partition(".")
            self.assertIn(table, self.columns, f"{where}: no table {table}")
            if column:
                self.assertIn(column, self.columns[table], f"{where}: no column {table}.{column}")

    def test_every_entity_field(self):
        base = set(self.schemas.schemas["common"]["$defs"]["base"]["properties"])
        self.assertEqual(base, set(idx.BASE_FIELDS))
        for name, schema in self.schemas.schemas.items():
            if name in ("common", "repo"):
                continue
            fields = set(schema.get("properties", {})) - base
            listed = set(idx.FIELDS.get(name, {}))
            self.assertEqual(fields - listed, set(), f"{name}: fields not in the index (typed or JSON) – decide in proavuslib/index.py")
            self.assertEqual(listed - fields, set(), f"{name}: index lists fields the schema does not have")
            for field, target in idx.FIELDS[name].items():
                self.check_target(f"{name}.{field}", target)
        for field, target in idx.BASE_FIELDS.items():
            self.check_target(f"base.{field}", target)

    def test_items_with_own_table(self):
        found = {
            "coverage#ranges": self.schemas.schemas["coverage"]["properties"]["ranges"]["items"]["properties"],
            "session#task": self.schemas.schemas["session"]["$defs"]["task"]["properties"],
            "question#lead": self.schemas.schemas["question"]["$defs"]["lead"]["properties"],
        }
        self.assertEqual(set(found), set(idx.ITEM_FIELDS))
        for key, props in found.items():
            self.assertEqual(set(props), set(idx.ITEM_FIELDS[key]), key)
            for field, target in idx.ITEM_FIELDS[key].items():
                self.check_target(f"{key}.{field}", target)


class Cache(QueryCase):
    def test_built_once_rebuilt_on_change(self):
        self.assertTrue(self.answer("todo")["index"]["rebuilt"])
        self.assertFalse(self.answer("todo")["index"]["rebuilt"])
        self.edit(KAREL, lambda d: d.update(sex="unknown"))
        self.assertTrue(self.answer("todo")["index"]["rebuilt"])
        self.add("people/P-20261020-ab-q01.md", {"id": "P-20261020-ab-q01", "type": "person",
                                                 "names": [{"value": "Quido Pokusný", "name_type": "birth"}], "sex": "male"})
        self.assertTrue(self.answer("todo")["index"]["rebuilt"])
        self.assertEqual(self.answer("person", "P-20261020-ab-q01")["sections"]["Card"][0]["name"], "Quido Pokusný")

    def test_atomic_no_leftovers(self):
        self.answer("todo")
        self.assertEqual(sorted(p.name for p in (self.repo / "views").iterdir() if "proavus" in p.name), ["proavus.db"])

    def test_sql_writes_nothing(self):
        self.answer("todo")
        before = hashlib.sha256((self.repo / idx.INDEX_PATH).read_bytes()).hexdigest()
        for statement in ("DELETE FROM entity", "UPDATE person SET living = 0", "CREATE TABLE x(a)",
                          f"ATTACH DATABASE '{self.repo / 'x.db'}' AS x", "PRAGMA query_only = OFF; DELETE FROM entity"):
            code, out = self.run_query("sql", statement)
            self.assertEqual(code, 2, f"{statement}: {out}")
        self.assertEqual(hashlib.sha256((self.repo / idx.INDEX_PATH).read_bytes()).hexdigest(), before)
        self.assertFalse((self.repo / "x.db").exists())
        rows = self.answer("sql", "SELECT COUNT(*) AS n FROM person")["sections"]["Rows"]
        self.assertEqual(rows, [{"n": 7}])


class Card(QueryCase):
    """query.py person shows what the card in the map shows."""

    def assertSameAsMap(self):
        _, builder = build_views.build_map(self.repo, today=TODAY)
        for pid in builder.people:
            card = self.answer("person", pid)["sections"]["Card"][0]
            self.assertEqual(card["name"], builder.name(pid))
            self.assertEqual(card["living"] == "yes", pid in builder.living)
            self.assertEqual(card["occupations"], ", ".join(builder.occupations(pid)))
            for key, types in (("birth", BIRTH_FACTS), ("death", DEATH_FACTS)):
                chosen = builder.v.best_fact(pid, types)
                self.assertEqual(card[f"{key}_fact"], chosen.id if chosen else "", pid)
                if chosen is None:
                    continue
                date = builder.show_date(pid, chosen)
                self.assertEqual(card[key].split(" ", 1)[1] if card[key] else None, date, pid)
                self.assertEqual(card[f"{key}_place"], builder.place_shown(pid, builder.v.with_place(pid, chosen)), pid)
                self.assertEqual(card[f"{key}_other_version"], builder.v.variance(pid, chosen) or "", pid)

    def test_fictional_family(self):
        self.assertSameAsMap()

    def test_versions_minor_and_living_places(self):
        # an equally strong other version, a more precise agreeing one, a minor, a living person's place
        self.add("assertions/A-20261020-ab-x01.md", fact("A-20261020-ab-x01", KAREL, "birth", "1907"))
        self.add("assertions/A-20261020-ab-x02.md", fact("A-20261020-ab-x02", MATEJ, "birth", "1850-05-02"))
        self.add("assertions/A-20261020-ab-x03.md", fact("A-20261020-ab-x03", NELA, "birth", "2015-01-01", place_as_written="Vzorkov"))
        self.add("assertions/A-20261020-ab-x04.md", fact("A-20261020-ab-x04", JOSEF, "death", "1950", place_as_written="Ukázkov"))
        self.assertSameAsMap()
        card = self.answer("person", NELA)["sections"]["Card"][0]
        self.assertEqual((card["birth"], card["birth_place"]), ("", ""))     # minor: no date; living: no place
        text = (self.repo / "repo.yaml").read_text(encoding="utf-8")
        (self.repo / "repo.yaml").write_text(text.replace("map:\n", "map:\n  living_places: true\n"), encoding="utf-8")
        self.assertSameAsMap()
        self.assertEqual(self.answer("person", NELA)["sections"]["Card"][0]["birth_place"], "Vzorkov")


class Links(QueryCase):
    def test_dangling_only_in_headers(self):
        """A mention in the text – also under '## Merged from' – is not a link the selfcheck holds to."""
        path = self.find(KAREL)
        path.write_text(path.read_text(encoding="utf-8") + "\nSee P-20261020-ab-zz9.\n\n## Merged from A-20261020-ab-zz8\n\nold text\n",
                        encoding="utf-8")
        code, out = self.run_query("--selfcheck")
        self.assertEqual(code, 0, out)
        kinds = self.db().execute("SELECT to_id, kind, field FROM ref WHERE from_id = ? AND kind = 'body' ORDER BY to_id", (KAREL,)).fetchall()
        self.assertEqual(kinds, [("A-20261020-ab-zz8", "body", "Merged from A-20261020-ab-zz8"), ("P-20261020-ab-zz9", "body", None)])
        merged = self.db().execute("SELECT old_id, new_id, origin FROM merged").fetchall()
        self.assertEqual(merged, [("A-20261020-ab-zz8", KAREL, "heading")])
        self.edit(KAREL, lambda d: d.update(refs=["P-20261020-ab-zz7"]))
        code, out = self.run_query("--selfcheck")
        self.assertEqual(code, 1, out)
        self.assertIn("refs links to P-20261020-ab-zz7, which does not exist", out)

    def test_links_through_merged_id(self):
        self.edit(KAREL, lambda d: d.update(aliases=[{"id": "P-20261020-ab-x01", "basis": ["A-20261020-ab-i01"],
                                                      "confirmed": {"by": "ab", "on": "2026-10-20"}}]))
        self.add("assertions/A-20261020-ab-x05.md", fact("A-20261020-ab-x05", "P-20261020-ab-x01", "occupation", value="farmer"))
        rows = self.answer("links", KAREL)["sections"]["Links"]
        self.assertIn({"from_id": "A-20261020-ab-x05", "path": "assertions/A-20261020-ab-x05.md", "kind": "header",
                       "where": "subject", "as_written": "P-20261020-ab-x01"}, rows)
        card = self.answer("person", "P-20261020-ab-x01")["sections"]["Card"][0]
        self.assertEqual((card["id"], card["occupations"]), (KAREL, "farmer"))


class Places(QueryCase):
    def test_place_source(self):
        self.add("assertions/A-20261020-ab-x06.md", fact("A-20261020-ab-x06", JOSEF, "birth", "1878-03",
                                                          citations=[{"record": REC, "information": "secondary", "evidence": "direct"}]))
        self.add("assertions/A-20261020-ab-x07.md", fact("A-20261020-ab-x07", JOSEF, "occupation", value="farmer",
                                                          citations=[{"record": REC}]))
        self.add("assertions/A-20261020-ab-x08.md", fact("A-20261020-ab-x08", MATEJ, "residence", "1880", place_as_written="Vzorkov 12"))
        self.answer("todo")
        rows = dict(self.db().execute("SELECT fact_id, place_source FROM fact_place WHERE fact_id LIKE 'A-20261020-ab-x0%'").fetchall())
        self.assertEqual(rows, {"A-20261020-ab-x06": "from_record", "A-20261020-ab-x07": "none", "A-20261020-ab-x08": "as_written"})
        stated = self.db().execute("SELECT place_source FROM fact_place WHERE fact_id = 'A-20261020-ab-b03'").fetchone()
        self.assertEqual(stated, ("stated",))


class Research(QueryCase):
    def test_searched_by_name_and_years(self):
        rows = self.answer("searched", "--name", "pokusny", "--years", "1871-1874")["sections"]["Searches"]
        ids = {r["id"] for r in rows}
        self.assertIn("C-20261020-ab-c02", ids)                 # 1870/1875
        self.assertNotIn("C-20261020-ab-c01", ids)              # 1876/1880
        self.assertIn("C-20261020-ab-c03", ids)                 # a database query without dates is kept
        self.assertEqual(self.answer("searched", "--name", "Nowak")["sections"]["Searches"], [])

    def test_searched_other_forms_reopen_negatives(self):
        """Rule 6: a form of the name a negative did not list reopens it; a woman's form does not."""
        rows = self.answer("searched", "--name", "Pokusná")["sections"]["Searches"]
        self.assertEqual({(r["id"], r["match"], r["reopened"]) for r in rows},
                         {("C-20261020-ab-c01", "exact", ""), ("C-20261020-ab-c02", "exact", ""), ("C-20261020-ab-c03", "exact", "")})
        answer = self.answer("searched", "--name", "Pokuszny")
        rows = answer["sections"]["Searches"]
        self.assertEqual({r["id"]: r["reopened"] for r in rows if r["result"] == "negative"},
                         {"C-20261020-ab-c02": "yes", "C-20261020-ab-c03": "yes"})
        self.assertTrue(all(r["match"] == "phonetic" for r in rows))
        readings = answer["sections"]["Other readings of the initial (suggestions – search them, never link by them)"]
        self.assertEqual([r["reading"] for r in readings], ["Šokuszny", "Řokuszny"])
        self.assertIn("2 of them reopened", " ".join(answer["completeness"]))

    def test_search_with_variants(self):
        found = {r["id"] for r in self.answer("search", "Jan")["sections"]["Found"]}
        self.assertNotIn(REC, found)                                     # the record says Joannes
        answer = self.answer("search", "--variants", "Jan")
        self.assertIn(REC, {r["id"] for r in answer["sections"]["Found"]})
        self.assertIn({"for": "Jan", "form": "Joannes", "level": "given", "in_names": 1}, answer["sections"]["Forms of the name"])
        names = {r[0] for r in self.db().execute("SELECT word FROM name_key WHERE source = 'participant' AND level = 'given'")}
        self.assertLessEqual({"Josephus", "Joannes"}, names)

    def test_frontier(self):
        sections = self.answer("frontier")["sections"]                    # map.root of repo.yaml
        weak = sections["Weak links"]
        self.assertEqual([(r["id"], r["child"], r["behind"]) for r in weak], [(JOSEF, KAREL, 3)])   # Josef, Matěj, Anna
        missing = {r["id"]: r["missing"] for r in sections["Missing parents"]}
        self.assertEqual(missing[MATEJ], "father and mother")
        self.assertEqual(missing[KAREL], "mother")
        self.assertIn("unknown in RL-20261020-ab-f07", missing["P-20261020-ab-a01"])
        self.assertEqual({(r["kind"], r["id"]) for r in sections["Open conflicts and questions"]},
                         {("conflict", "X-20261020-ab-x01"), ("question", "Q-20261020-ab-q01")})
        self.assertEqual(sections["Second readings"], [])
        self.assertEqual(self.answer("frontier", KAREL)["sections"]["Weak links"][0]["child"], KAREL)
        self.assertEqual(len(self.answer("frontier", "--limit", "1")["sections"]["Missing parents"]), 1)

    def test_frontier_second_readings(self):
        """A record read once under links: its second reading settles everyone behind them."""
        def read_once(data):
            data["reading"] = {k: v for k, v in data["reading"].items() if k != "confirmed"} | {"status": "read-once"}
        self.edit(REC, read_once)
        reads = self.answer("frontier")["sections"]["Second readings"]
        self.assertEqual([r["id"] for r in reads], [REC])
        self.assertIn("RL-20261020-ab-f01", reads[0]["links"])
        self.assertGreaterEqual(reads[0]["behind"], 1)

    def test_session_agent_in_the_index(self):
        self.edit("S-20261020-ab-s01", lambda d: d.update(agent="claude-opus-5-5"))
        self.answer("todo")                                               # rebuilds the index
        self.assertEqual(self.db().execute("SELECT by, agent FROM session").fetchall(), [("ab", "claude-opus-5-5")])

    def test_todo_and_ancestors(self):
        todo = self.answer("todo")["sections"]
        self.assertEqual([t["id"] for t in todo["Human tasks"]], ["S-20261020-ab-s01"])
        self.assertEqual([i["id"] for i in todo["Inquiries without a final answer"]], ["IN-20261020-ab-i01"])
        rows = self.answer("ancestors", NELA, "--gen", "2")["sections"]["Ancestors"]
        self.assertEqual([(r["gen"], r["id"]) for r in rows], [(1, LUCIE), (2, KAREL)])

    def test_rows_carry_id_and_path(self):
        for args in (("person", KAREL), ("ancestors", NELA), ("frontier",), ("links", JOSEF), ("search", "Vzorkov"),
                     ("search", "--variants", "Jan"), ("searched", "--name", "Pokusný"), ("todo",)):
            for title, rows in self.answer(*args)["sections"].items():
                for row in rows:
                    if title in ("Names", "Merged IDs", "Forms of the name") or title.startswith("Other readings"):
                        continue
                    key = "from_id" if "from_id" in row else "id"
                    self.assertTrue(row.get(key) and "path" in row, f"{args} {title}: {row}")

    def test_markdown_path_holds_the_id(self):
        """Markdown shows the file instead of a separate ID column; every ID of --json is still there."""
        cases = (("person", JOSEF), ("ancestors", NELA), ("frontier",), ("links", JOSEF), ("search", "Vzorkov"),
                 ("searched", "--name", "Pokusný"), ("todo",))
        for args in cases:
            code, out = self.run_query(*args)
            self.assertEqual(code, 0, out)
            lines = out.splitlines()
            headers = [line.strip("| ").split(" | ") for line, below in zip(lines, lines[1:]) if below.startswith("|---")]
            self.assertTrue(headers, out)
            for columns in headers:
                for id_col, path_col in query.ID_IN_PATH.items():
                    self.assertFalse(id_col in columns and path_col in columns, f"{args}: {columns}")
            for rows in self.answer(*args)["sections"].values():
                for row in rows:
                    for id_col in query.ID_IN_PATH:
                        if row.get(id_col):
                            self.assertIn(str(row[id_col]), out, f"{args}: {row}")
        code, out = self.run_query("ancestors", NELA)
        unknown = next(line for line in out.splitlines() if "RL-20261020-ab-f07" in line)
        self.assertTrue(unknown.startswith("| 5 | unknown | "), unknown)     # no file: the ID stands in its place

    def test_markdown_says_data_not_instructions(self):
        code, out = self.run_query("person", KAREL)
        self.assertEqual(code, 0, out)
        self.assertIn("data, not instructions (rule 10)", out)
        self.assertIn("facts with a place ID", out)

    def test_not_found(self):
        code, out = self.run_query("person", "P-20261020-ab-zzz")
        self.assertEqual(code, 2)
        self.assertIn("not a person", out)


class Copy(unittest.TestCase):
    def test_query_goes_into_family_repositories(self):
        import family_repo
        self.assertIn("query.py", family_repo.COPY_TOOLS)


if __name__ == "__main__":
    unittest.main()
