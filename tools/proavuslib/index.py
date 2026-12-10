"""The local query index views/proavus.db (ADR 0069).

A cache, not an output: never in git, never built by hand. ensure() compares
a fingerprint of the repository (path, size and mtime of every entity file,
repo.yaml, the tools) with the one stored in the index and rebuilds it when
they differ, into a temporary file that replaces the old one atomically.

Every computed value (living, minor, the version of a fact on the card, the
canonical ID, where a place comes from) is written here by Python from the
model (proavuslib.model). SQL only reads what is stored; it never computes
the rules.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import re
import sqlite3
import tempfile
from dataclasses import dataclass
from pathlib import Path

from . import edtf, ids
from . import names as namelib
from .model import (
    BIRTH_FACTS, DEATH_FACTS, OWN_PARENT_SUBTYPES, Entity, Model, task_items,
)

INDEX_SCHEMA = 3                   # raise when the tables change: the fingerprint then differs
INDEX_PATH = Path("views") / "proavus.db"
PROJECTION = "full"                # everything the clone holds; no shared projection (ADR 0069)
JSON = "json"                      # a field kept only in entity.header_json

# A record of this event type tells where a fact of this type happened – "from_record" (ADR 0069).
RECORD_PLACE_FOR = {
    "birth": ("birth", "baptism"),
    "baptism": ("baptism",),
    "death": ("death", "burial"),
    "burial": ("burial",),
    "marriage": ("marriage", "banns"),
}
ID_IN_TEXT = re.compile(r"\b(?:" + "|".join(sorted(ids.TYPE_BY_PREFIX, key=len, reverse=True))
                        + r")-[0-9]{8}-[a-z]{2,4}-[a-z0-9]{3}\b")
MERGED_FROM = re.compile(r"^## Merged from (\S+)\s*$", re.M)
HEADING = re.compile(r"^#{1,6} +(.+?)\s*$", re.M)

# Where the index keeps each field of the schemas: "table.column" (typed), a child table, or JSON
# (only in entity.header_json, queried with JSON1). tests/test_query.py checks that every field of
# every schema – with the regional extensions – is listed here: a new field needs a decision.
BASE_FIELDS = {"id": "entity.id", "type": "entity.type", "created": JSON, "created_by": JSON, "tags": JSON,
               "schema_gap": JSON, "refs": "ref"}
FIELDS: dict[str, dict[str, str]] = {
    "assertion": {
        "kind": "fact|identity", "subject": "fact.subject_id", "fact_type": "fact.fact_type", "date": "fact.date",
        "value": "fact.value", "place": "fact_place.place_id", "place_as_written": "fact_place.place_text",
        "confidence": "fact.confidence", "citations": "citation", "confirmed": JSON,
        "person": "identity.person_id", "participant": "identity.participant", "house_number": JSON,
    },
    "chronicle": {"title": "entity.title", "date": JSON, "milestone": JSON, "confirmed": JSON},
    "conflict": {"about": "conflict_about", "status": "conflict.status", "decides": "conflict.decides",
                 "versions": JSON, "resolution": JSON},
    "coverage": {
        "source": "coverage.source_id", "method": "coverage.method", "result": "coverage.result", "by": "coverage.by",
        "on": "coverage.on_date", "searched_by": "coverage.searched_by", "agent_model": "coverage.agent_model",
        "event": "coverage.event", "inquiry": "coverage.inquiry_id", "index_covers": "coverage.index_covers",
        "names": "coverage_name", "ranges": "coverage_range", "found": "coverage_found",
        "questions": "coverage_question", "pointers": "coverage_pointer",
        "index_negative_accepted": JSON, "access_note": JSON,
    },
    "decision": {"title": "entity.title", "date": JSON, "kind": JSON, "status": JSON, "superseded_by": JSON},
    "inquiry": {
        "addressee": "inquiry.addressee", "subject": "inquiry.subject", "status": "inquiry.status", "sent": "inquiry.sent",
        "acknowledged": "inquiry.acknowledged", "answered": "inquiry.answered", "by": "inquiry.by",
        "questions": JSON, "records": JSON, "sources": JSON, "reference": JSON, "result": JSON, "address": JSON,
    },
    "oral": {"date": JSON, "speaker": JSON, "speakers": JSON, "interviewer": JSON, "consent": JSON},
    "person": {"names": "person_name", "sex": "person.sex", "vital_status": "person.vital_status",
               "candidate": "person.candidate", "aliases": "merged", "distinct_from": JSON, "lines": JSON},
    "place": {"names": "place_name", "place_type": "place.place_type", "part_of": "place.part_of",
              "parish": JSON, "coordinates": JSON, "gov_id": JSON, "estate": JSON, "house_number": JSON},
    "question": {
        "title": "question.title", "status": "question.status", "claimed_by": "question.claimed_by",
        "anchor": "question.anchor", "subjects": "question_subject", "leads": "question_lead",
        "plan": JSON, "conclusion": JSON, "conclusion_assertions": JSON,
    },
    "record": {
        "source": "record.source_id", "event": "record.event_type", "locator": "record.volume",
        "reading": "record.reading_state", "participants": "participant",
        "annotations": JSON, "crop": JSON, "crops": JSON, "language": JSON, "script": JSON,
    },
    "relationship": {
        "rel_type": "relationship.rel_type", "subtype": "relationship.subtype", "confidence": "relationship.confidence",
        "start": "relationship.start_date", "end": "relationship.end_date", "parties": "party",
        "citations": "citation", "assertions": "relationship.read_once", "confirmed": JSON,
    },
    "session": {
        "date": "session.date", "by": "session.by", "agent": "session.agent", "next_step": "session.next_step",
        "human_tasks": "task",
        "questions": JSON, "coverage": JSON, "records": JSON, "inquiries": JSON, "result": JSON,
    },
    "source": {
        "title": "source.title", "kind": "source.kind", "form": "source.form", "portal": "source.portal",
        "access": "source.access_mode", "repository": JSON, "collection": JSON, "call_number": JSON, "citation": JSON,
        "url": JSON, "accessed": JSON, "language": JSON, "period": JSON, "volumes": JSON, "image_map": JSON,
        "original_file": JSON, "terms": JSON, "text_file": JSON,
    },
}
# Items of lists that have their own table, by "<entity>#<$defs name or property>".
ITEM_FIELDS: dict[str, dict[str, str]] = {
    "coverage#ranges": {"volume": "coverage_range.volume", "part": "coverage_range.part", "dates": "coverage_range.dates",
                        "pages": "coverage_range.pages", "query": "coverage_range.query", "note": "coverage_range.note"},
    "session#task": {"task": "task.task", "status": "task.status", "for": "task.for_member", "by": "task.by",
                     "on": "task.on_date", "note": "task.note", "question": "task.question_id",
                     "conflict": "task.conflict_id", "inquiry": "task.inquiry_id"},
    "question#lead": {"source": "question_lead.source_id", "where": "question_lead.where_text", "url": "question_lead.url",
                      "why": "question_lead.why", "by": "question_lead.by", "on": "question_lead.on_date",
                      "status": "question_lead.status", "record": "question_lead.record_id", "closed": JSON},
}

TABLES = """
CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE problem(path TEXT, message TEXT);
CREATE TABLE entity(id TEXT PRIMARY KEY, type TEXT NOT NULL, path TEXT NOT NULL, title TEXT,
                    header_json TEXT NOT NULL, body TEXT NOT NULL);
CREATE TABLE merged(old_id TEXT NOT NULL, new_id TEXT NOT NULL, origin TEXT NOT NULL CHECK (origin IN ('alias', 'heading')));
CREATE TABLE ref(from_id TEXT NOT NULL, to_id TEXT NOT NULL, kind TEXT NOT NULL CHECK (kind IN ('header', 'body')),
                 field TEXT, target_id TEXT);
CREATE TABLE person(id TEXT PRIMARY KEY, name TEXT, sex TEXT, vital_status TEXT, candidate INTEGER,
                    living INTEGER NOT NULL, minor INTEGER NOT NULL, occupations TEXT,
                    birth_id TEXT, birth_type TEXT, birth_date TEXT, birth_place TEXT, birth_variance TEXT,
                    death_id TEXT, death_type TEXT, death_date TEXT, death_place TEXT, death_variance TEXT);
CREATE TABLE sibling(person_id TEXT NOT NULL, n INTEGER, sibling_id TEXT NOT NULL, half INTEGER NOT NULL);
CREATE TABLE person_name(person_id TEXT NOT NULL, value TEXT NOT NULL, name_type TEXT, lang TEXT, preferred INTEGER);
CREATE TABLE fact(id TEXT PRIMARY KEY, subject_id TEXT, fact_type TEXT, date TEXT, year_from INTEGER, year_to INTEGER,
                  value TEXT, confidence TEXT, information TEXT, evidence TEXT, visible INTEGER NOT NULL,
                  date_shown TEXT, chosen INTEGER NOT NULL);
CREATE TABLE fact_place(fact_id TEXT NOT NULL, place_id TEXT, place_text TEXT,
                        place_source TEXT NOT NULL CHECK (place_source IN ('stated', 'from_record', 'as_written', 'none')),
                        record_id TEXT);
CREATE TABLE citation(from_id TEXT NOT NULL, n INTEGER, record_id TEXT, source_id TEXT, oral_id TEXT, coverage_id TEXT,
                      participant TEXT, information TEXT, evidence TEXT, detail TEXT, reading_state TEXT);
CREATE TABLE identity(id TEXT PRIMARY KEY, person_id TEXT, record_id TEXT, participant TEXT, confidence TEXT);
CREATE TABLE relationship(id TEXT PRIMARY KEY, rel_type TEXT, subtype TEXT, confidence TEXT, start_date TEXT,
                          end_date TEXT, own INTEGER NOT NULL, read_once TEXT);
CREATE TABLE party(rel_id TEXT NOT NULL, role TEXT, person_id TEXT);
CREATE TABLE record(id TEXT PRIMARY KEY, source_id TEXT, event_type TEXT, event_date TEXT, year_from INTEGER,
                    year_to INTEGER, place_id TEXT, place_text TEXT, volume TEXT, page TEXT, folio TEXT, entry TEXT,
                    image TEXT, reading_status TEXT, reading_state TEXT);
CREATE TABLE participant(record_id TEXT NOT NULL, key TEXT, role TEXT, name_as_written TEXT, sex TEXT);
CREATE TABLE source(id TEXT PRIMARY KEY, title TEXT, kind TEXT, form TEXT, portal TEXT, access_mode TEXT);
CREATE TABLE place(id TEXT PRIMARY KEY, name TEXT, place_type TEXT, part_of TEXT);
CREATE TABLE place_name(place_id TEXT NOT NULL, value TEXT, lang TEXT);
CREATE TABLE coverage(id TEXT PRIMARY KEY, source_id TEXT, method TEXT, result TEXT, by TEXT, on_date TEXT,
                      searched_by TEXT, agent_model TEXT, event TEXT, inquiry_id TEXT, index_covers TEXT);
CREATE TABLE coverage_name(coverage_id TEXT NOT NULL, name TEXT);
CREATE TABLE coverage_range(coverage_id TEXT NOT NULL, n INTEGER, volume TEXT, part TEXT, dates TEXT,
                            year_from INTEGER, year_to INTEGER, pages TEXT, query TEXT, note TEXT);
CREATE TABLE coverage_found(coverage_id TEXT NOT NULL, record_id TEXT);
CREATE TABLE coverage_question(coverage_id TEXT NOT NULL, question_id TEXT);
CREATE TABLE coverage_pointer(coverage_id TEXT NOT NULL, n INTEGER, name_as_written TEXT, source_id TEXT,
                              volume TEXT, page TEXT, followed TEXT);
CREATE TABLE question(id TEXT PRIMARY KEY, title TEXT, status TEXT, claimed_by TEXT, anchor TEXT);
CREATE TABLE question_subject(question_id TEXT NOT NULL, person_id TEXT);
CREATE TABLE question_lead(question_id TEXT NOT NULL, n INTEGER, where_text TEXT, why TEXT, by TEXT, on_date TEXT,
                           status TEXT, source_id TEXT, record_id TEXT, url TEXT);
CREATE TABLE conflict(id TEXT PRIMARY KEY, status TEXT, decides TEXT);
CREATE TABLE conflict_about(conflict_id TEXT NOT NULL, ref_id TEXT);
CREATE TABLE session(id TEXT PRIMARY KEY, date TEXT, by TEXT, agent TEXT, next_step TEXT);
CREATE TABLE task(session_id TEXT NOT NULL, n INTEGER, task TEXT, status TEXT, for_member TEXT, by TEXT, on_date TEXT,
                  question_id TEXT, conflict_id TEXT, inquiry_id TEXT, note TEXT, is_open INTEGER NOT NULL);
CREATE TABLE name_key(entity_id TEXT NOT NULL, source TEXT NOT NULL, name TEXT NOT NULL, word TEXT NOT NULL,
                      level TEXT NOT NULL, key TEXT NOT NULL);
CREATE TABLE inquiry(id TEXT PRIMARY KEY, addressee TEXT, subject TEXT, status TEXT, sent TEXT, acknowledged TEXT,
                     answered TEXT, by TEXT, waiting INTEGER NOT NULL);
CREATE INDEX ref_to ON ref(to_id);
CREATE INDEX ref_target ON ref(target_id);
CREATE INDEX fact_subject ON fact(subject_id);
CREATE INDEX party_person ON party(person_id);
CREATE INDEX party_rel ON party(rel_id);
CREATE INDEX name_key_key ON name_key(level, key);
"""


# ------------------------------------------------------------ fingerprint
def _stat_line(path: Path, base: Path) -> str:
    try:
        st = path.stat()
    except OSError:
        return f"{path.relative_to(base).as_posix()}\0missing\n"
    return f"{path.relative_to(base).as_posix()}\0{st.st_size}\0{st.st_mtime_ns}\n"


def fingerprint(repo: Path, framework: Path, tools_version: str, today: _dt.date) -> str:
    """What the index depends on: entity files, repo.yaml, the tools and the year (who is living)."""
    h = hashlib.sha256()
    h.update(f"index {INDEX_SCHEMA}\0tools {tools_version}\0year {today.year}\0{PROJECTION}\n".encode())
    for path, _ in Model(repo, framework).entity_files():
        h.update(_stat_line(path, repo).encode())
    h.update(_stat_line(repo / "repo.yaml", repo).encode())
    tools = sorted((framework / "tools" / "proavuslib").glob("*.py")) + sorted((framework / "regions").glob("*/*.yaml"))
    for path in tools:
        h.update(_stat_line(path, framework).encode())
    return h.hexdigest()


# ------------------------------------------------------------------ build
def _s(value) -> str | None:
    """A header value as text for a column (None stays None, numbers become text)."""
    if value is None or isinstance(value, (dict, list)):
        return None
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _years(value) -> tuple[int | None, int | None]:
    if not edtf.is_valid(value):
        return None, None
    lo, hi = edtf.parse(value)
    return lo, hi


def _dicts(value) -> list[dict]:
    return [x for x in value or [] if isinstance(x, dict)] if isinstance(value, list) else []


def _strs(value) -> list[str]:
    return [x for x in value or [] if isinstance(x, str)] if isinstance(value, list) else []


def _header_refs(data, prefix=""):
    """(dotted key path, ID) of every ID in a header, except the entity's own and merged IDs."""
    if isinstance(data, dict):
        for k, v in data.items():
            yield from _header_refs(v, f"{prefix}.{k}" if prefix else str(k))
    elif isinstance(data, list):
        for v in data:
            yield from _header_refs(v, prefix)
    elif isinstance(data, str) and ids.parse(data) and prefix != "id" and not prefix.endswith("aliases.id"):
        yield prefix, data


def _body_refs(body: str):
    """(heading the mention stands under, ID) of every ID mentioned in the text."""
    headings = [(m.start(), m.group(1)) for m in HEADING.finditer(body)]
    for m in ID_IN_TEXT.finditer(body):
        under = None
        for pos, text in headings:
            if pos > m.start():
                break
            under = text
        yield under, m.group(0)


def _text(entity: Entity) -> str:
    """Everything searchable in a file: the strings of the header and the body."""
    parts = []

    def walk(value):
        if isinstance(value, dict):
            for v in value.values():
                walk(v)
        elif isinstance(value, list):
            for v in value:
                walk(v)
        elif isinstance(value, str):
            parts.append(value)
    walk(entity.data)
    return "\n".join(parts) + "\n" + entity.body


class Builder:
    """Writes the index of one model into an open SQLite connection."""

    def __init__(self, model: Model, conn: sqlite3.Connection, lang: str = "en", living_places: bool = False):
        self.m = model
        self.c = conn
        self.lang = lang
        self.living_places = living_places
        self.names = namelib.load(model.framework_root, model.config.get("regions"))

    def put(self, table: str, row: dict) -> None:
        cols = ", ".join(row)
        self.c.execute(f"INSERT INTO {table}({cols}) VALUES ({', '.join('?' * len(row))})", list(row.values()))

    def name_keys(self, entity_id: str, source: str, name) -> None:
        """What each word of a written name is matched by: exact, spelling, given, phonetic (names.py)."""
        if not isinstance(name, str) or not name.strip():
            return
        for word in namelib.WORD.findall(name):              # as written; keys() folds
            for level, keys in self.names.keys(word).items():
                for key in sorted(keys):
                    self.put("name_key", {"entity_id": entity_id, "source": source, "name": name, "word": word,
                                          "level": level, "key": key})

    # labels, as the map shows them
    def place_label(self, place_id, as_written="") -> str:
        place = self.m.get(place_id)
        if place is not None:
            names = [n for n in place.data.get("names") or [] if isinstance(n, dict)]
            same = [n for n in names if n.get("lang") == self.lang]
            return str((same or names or [{"value": place.id}])[0].get("value"))
        return str(as_written or "")

    def place_shown(self, pid: str, fact: Entity) -> str:
        """The place of a fact as the card shows it: a living person's only with map.living_places."""
        if pid in self.m.living and not self.living_places:
            return ""
        return self.place_label(fact.data.get("place"), fact.data.get("place_as_written", ""))

    def title(self, e: Entity) -> str:
        d = e.data
        if e.type == "person":
            return self.m.name(e.id)
        if e.type == "place":
            return self.place_label(e.id)
        if e.type in ("source", "question", "decision", "chronicle"):
            return str(d.get("title") or "")
        if e.type == "inquiry":
            return str(d.get("addressee") or "")
        if e.type == "assertion":
            what = d.get("fact_type") if d.get("kind") == "fact" else "identity"
            who = d.get("subject") if d.get("kind") == "fact" else d.get("person")
            return f"{what} – {self.m.name(who) if isinstance(who, str) else ''}"
        if e.type == "record":
            event = d.get("event") if isinstance(d.get("event"), dict) else {}
            return " ".join(x for x in (_s(event.get("type")), _s(event.get("date"))) if x)
        if e.type == "session":
            return f"session {d.get('date', '')}"
        return ""

    # ------------------------------------------------------------- entities
    def build(self, fingerprint: str, tools_version: str) -> None:
        self.c.executescript(TABLES)
        m = self.m
        for where in m.report.errors:
            path, _, msg = where.partition(": ")
            self.put("problem", {"path": path, "message": msg})
        for e in sorted(m.entities.values(), key=lambda e: e.id):
            self.put("entity", {"id": e.id, "type": e.type, "path": e.path.as_posix(), "title": self.title(e),
                                "header_json": json.dumps(e.data, ensure_ascii=False, default=str), "body": e.body})
            self.refs(e)
            getattr(self, f"_{e.type}", lambda e: None)(e)
        for old, new in sorted(m.aliases.items()):
            self.put("merged", {"old_id": old, "new_id": new, "origin": "alias"})
        self.tasks()
        self.fulltext()
        meta = {"fingerprint": fingerprint, "index_schema": str(INDEX_SCHEMA), "tools_version": tools_version,
                "projection": PROJECTION, "today": m.today.isoformat(), "lang": self.lang}
        for k, v in meta.items():
            self.put("meta", {"key": k, "value": v})

    def refs(self, e: Entity) -> None:
        for field, to in _header_refs(e.data):
            target = self.m._resolve(to)
            self.put("ref", {"from_id": e.id, "to_id": to, "kind": "header", "field": field,
                             "target_id": target.id if target is not None else None})
        for under, to in _body_refs(e.body):
            if to == e.id:
                continue
            target = self.m._resolve(to)
            self.put("ref", {"from_id": e.id, "to_id": to, "kind": "body", "field": under,
                             "target_id": target.id if target is not None else None})
        for old in MERGED_FROM.findall(e.body):
            self.put("merged", {"old_id": old, "new_id": e.id, "origin": "heading"})

    def _person(self, e: Entity) -> None:
        m, pid, d = self.m, e.id, e.data
        row = {"id": pid, "name": m.name(pid), "sex": _s(d.get("sex")), "vital_status": _s(d.get("vital_status")),
               "candidate": 1 if d.get("candidate") else 0, "living": int(pid in m.living), "minor": int(pid in m.minors),
               "occupations": ", ".join(str(a.data["value"]) for a in m.visible_facts(pid)
                                        if a.data.get("fact_type") == "occupation" and a.data.get("value") is not None
                                        and a.data.get("confidence") != "disproved")}
        for types, key in ((BIRTH_FACTS, "birth"), (DEATH_FACTS, "death")):
            fact = m.best_fact(pid, types)
            if fact is None:
                continue
            row.update({f"{key}_id": fact.id, f"{key}_type": fact.data.get("fact_type"),
                        f"{key}_date": m.date_shown(pid, fact),
                        f"{key}_place": self.place_shown(pid, m.with_place(pid, fact)) or None,
                        f"{key}_variance": m.variance(pid, fact)})
        self.put("person", row)
        for n, (sib, half) in enumerate(m.siblings(pid)):
            self.put("sibling", {"person_id": pid, "n": n, "sibling_id": sib, "half": int(half)})
        for n in _dicts(d.get("names")):
            self.put("person_name", {"person_id": pid, "value": _s(n.get("value")), "name_type": _s(n.get("name_type")),
                                     "lang": _s(n.get("lang")), "preferred": 1 if n.get("preferred") else 0})
            self.name_keys(pid, "person", n.get("value"))

    def chosen(self) -> set[str]:
        if not hasattr(self, "_chosen"):
            out = set()
            for pid in self.m.people:
                for types in (BIRTH_FACTS, DEATH_FACTS):
                    fact = self.m.best_fact(pid, types)
                    if fact is not None:
                        out.add(fact.id)
            self._chosen = out
        return self._chosen

    def _assertion(self, e: Entity) -> None:
        m, d = self.m, e.data
        self.citations(e)
        if d.get("kind") == "identity":
            part = d.get("participant") if isinstance(d.get("participant"), dict) else {}
            self.put("identity", {"id": e.id, "person_id": _s(m.canon(d.get("person"))), "record_id": _s(m.canon(part.get("record"))),
                                  "participant": _s(part.get("key")), "confidence": _s(d.get("confidence"))})
            return
        if d.get("kind") != "fact":
            return
        subject = m.canon(d.get("subject"))
        visible = isinstance(subject, str) and any(a is e for a in m.visible_facts(subject))
        best = m.best_citation(e) or {}
        lo, hi = _years(d.get("date"))
        self.put("fact", {"id": e.id, "subject_id": _s(subject), "fact_type": _s(d.get("fact_type")), "date": _s(d.get("date")),
                          "year_from": lo, "year_to": hi, "value": _s(d.get("value")), "confidence": _s(d.get("confidence")),
                          "information": _s(best.get("information")), "evidence": _s(best.get("evidence")),
                          "visible": int(visible), "date_shown": m.date_shown(subject, e) if visible else None,
                          "chosen": int(e.id in self.chosen())})
        self.put("fact_place", self.fact_place(e))

    def fact_place(self, a: Entity) -> dict:
        """Where a fact happened and how we know: stated (place ID), from_record (the place of a cited record
        of a matching event – baptism for birth), as_written (only text), or none (ADR 0069)."""
        d = a.data
        row = {"fact_id": a.id, "place_id": None, "place_text": None, "place_source": "none", "record_id": None}
        if isinstance(d.get("place"), str) and d["place"]:
            pid = self.m.canon(d["place"])
            return row | {"place_id": pid, "place_text": self.place_label(pid, d.get("place_as_written", "")), "place_source": "stated"}
        if d.get("place_as_written"):
            return row | {"place_text": str(d["place_as_written"]), "place_source": "as_written"}
        for rec in self.m.cited_records(a):
            event = rec.data.get("event") if isinstance(rec.data.get("event"), dict) else {}
            if event.get("type") not in RECORD_PLACE_FOR.get(d.get("fact_type"), ()):
                continue
            if isinstance(event.get("place"), str) and event["place"]:
                pid = self.m.canon(event["place"])
                return row | {"place_id": pid, "place_text": self.place_label(pid), "place_source": "from_record", "record_id": rec.id}
            if event.get("place_as_written"):
                return row | {"place_text": str(event["place_as_written"]), "place_source": "from_record", "record_id": rec.id}
        return row

    def citations(self, e: Entity) -> None:
        for n, c in enumerate(_dicts(e.data.get("citations"))):
            rec = self.m._resolve(c["record"]) if isinstance(c.get("record"), str) else None
            self.put("citation", {"from_id": e.id, "n": n, "record_id": _s(self.m.canon(c.get("record"))),
                                  "source_id": _s(self.m.canon(c.get("source"))), "oral_id": _s(self.m.canon(c.get("oral"))),
                                  "coverage_id": _s(self.m.canon(c.get("coverage"))), "participant": _s(c.get("participant")),
                                  "information": _s(c.get("information")), "evidence": _s(c.get("evidence")),
                                  "detail": _s(c.get("detail")),
                                  "reading_state": self.m.reading_state(rec) if rec is not None and rec.type == "record" else None})

    def _relationship(self, e: Entity) -> None:
        m, d = self.m, e.data
        self.citations(e)
        records = list(m.cited_records(e))
        for a_id in _strs(d.get("assertions")):
            a = m._resolve(a_id)
            if a is not None and a.type == "assertion":
                records += [r for r in m.cited_records(a) if r not in records]
        once = sorted({r.id for r in records if m.reading_state(r) != "confirmed"})
        own = d.get("rel_type") == "parent-child" and d.get("subtype") in OWN_PARENT_SUBTYPES
        self.put("relationship", {"id": e.id, "rel_type": _s(d.get("rel_type")), "subtype": _s(d.get("subtype")),
                                  "confidence": _s(d.get("confidence")), "start_date": _s(d.get("start")),
                                  "end_date": _s(d.get("end")), "own": int(own), "read_once": " ".join(once) or None})
        for p in _dicts(d.get("parties")):
            person = p.get("person")
            self.put("party", {"rel_id": e.id, "role": _s(p.get("role")),
                               "person_id": person if person == "unknown" else _s(m.canon(person))})

    def _record(self, e: Entity) -> None:
        d = e.data
        event = d.get("event") if isinstance(d.get("event"), dict) else {}
        loc = d.get("locator") if isinstance(d.get("locator"), dict) else {}
        reading = d.get("reading") if isinstance(d.get("reading"), dict) else {}
        lo, hi = _years(event.get("date"))
        place = self.m.canon(event.get("place")) if isinstance(event.get("place"), str) else None
        self.put("record", {"id": e.id, "source_id": _s(self.m.canon(d.get("source"))), "event_type": _s(event.get("type")),
                            "event_date": _s(event.get("date")), "year_from": lo, "year_to": hi, "place_id": place,
                            "place_text": self.place_label(place, event.get("place_as_written", "")) or None,
                            **{k: _s(loc.get(k)) for k in ("volume", "page", "folio", "entry", "image")},
                            "reading_status": _s(reading.get("status")), "reading_state": self.m.reading_state(e)})
        for p in _dicts(d.get("participants")):
            self.put("participant", {"record_id": e.id, "key": _s(p.get("key")), "role": _s(p.get("role")),
                                     "name_as_written": _s(p.get("name_as_written")), "sex": _s(p.get("sex"))})
            self.name_keys(e.id, "participant", p.get("name_as_written"))

    def _source(self, e: Entity) -> None:
        d = e.data
        access = d.get("access") if isinstance(d.get("access"), dict) else {}
        self.put("source", {"id": e.id, "title": _s(d.get("title")), "kind": _s(d.get("kind")), "form": _s(d.get("form")),
                            "portal": _s(d.get("portal")), "access_mode": _s(access.get("mode"))})

    def _place(self, e: Entity) -> None:
        d = e.data
        self.put("place", {"id": e.id, "name": self.place_label(e.id), "place_type": _s(d.get("place_type")),
                           "part_of": _s(self.m.canon(d.get("part_of")))})
        for n in _dicts(d.get("names")):
            self.put("place_name", {"place_id": e.id, "value": _s(n.get("value")), "lang": _s(n.get("lang"))})

    def _coverage(self, e: Entity) -> None:
        m, d = self.m, e.data
        self.put("coverage", {"id": e.id, "source_id": _s(m.canon(d.get("source"))), "method": _s(d.get("method")),
                              "result": _s(d.get("result")), "by": _s(d.get("by")), "on_date": _s(d.get("on")),
                              "searched_by": _s(d.get("searched_by")), "agent_model": _s(d.get("agent_model")),
                              "event": _s(d.get("event")), "inquiry_id": _s(m.canon(d.get("inquiry"))),
                              "index_covers": _s(d.get("index_covers"))})
        for name in d.get("names") or []:
            self.put("coverage_name", {"coverage_id": e.id, "name": _s(name)})
            self.name_keys(e.id, "coverage", name)
        for n, r in enumerate(_dicts(d.get("ranges"))):
            lo, hi = _years(r.get("dates"))
            self.put("coverage_range", {"coverage_id": e.id, "n": n, "volume": _s(r.get("volume")), "part": _s(r.get("part")),
                                        "dates": _s(r.get("dates")), "year_from": lo, "year_to": hi, "pages": _s(r.get("pages")),
                                        "query": _s(r.get("query")), "note": _s(r.get("note"))})
        for rec in _strs(d.get("found")):
            self.put("coverage_found", {"coverage_id": e.id, "record_id": m.canon(rec)})
        for q in _strs(d.get("questions")):
            self.put("coverage_question", {"coverage_id": e.id, "question_id": m.canon(q)})
        for n, p in enumerate(_dicts(d.get("pointers"))):
            to = p.get("to") if isinstance(p.get("to"), dict) else {}
            self.put("coverage_pointer", {"coverage_id": e.id, "n": n, "name_as_written": _s(p.get("name_as_written")),
                                          "source_id": _s(m.canon(to.get("source"))), "volume": _s(to.get("volume")),
                                          "page": _s(to.get("page")), "followed": _s(m.canon(p.get("followed")))})

    def _question(self, e: Entity) -> None:
        m, d = self.m, e.data
        self.put("question", {"id": e.id, "title": _s(d.get("title")), "status": _s(d.get("status")),
                              "claimed_by": _s(d.get("claimed_by")), "anchor": _s(m.canon(d.get("anchor")))})
        for s in _strs(d.get("subjects")):
            self.put("question_subject", {"question_id": e.id, "person_id": m.canon(s)})
        for n, x in enumerate(_dicts(d.get("leads"))):
            self.put("question_lead", {"question_id": e.id, "n": n, "where_text": _s(x.get("where")), "why": _s(x.get("why")),
                                       "by": _s(x.get("by")), "on_date": _s(x.get("on")), "status": _s(x.get("status")),
                                       "source_id": _s(m.canon(x.get("source"))), "record_id": _s(m.canon(x.get("record"))),
                                       "url": _s(x.get("url"))})

    def _conflict(self, e: Entity) -> None:
        d = e.data
        self.put("conflict", {"id": e.id, "status": _s(d.get("status")), "decides": _s(d.get("decides"))})
        for ref in _strs(d.get("about")):
            self.put("conflict_about", {"conflict_id": e.id, "ref_id": self.m.canon(ref)})

    def _session(self, e: Entity) -> None:
        d = e.data
        self.put("session", {"id": e.id, "date": _s(d.get("date")), "by": _s(d.get("by")), "agent": _s(d.get("agent")),
                             "next_step": _s(d.get("next_step"))})

    def tasks(self) -> None:
        """Human tasks of all sessions; is_open as START-HERE and the map count them (ADR 0037, 0047)."""
        for sid, n, t, is_open in task_items(self.m.of_type("session")):
            self.put("task", {"session_id": sid, "n": n, "task": _s(t.get("task")), "status": _s(t.get("status")),
                              "for_member": _s(t.get("for")), "by": _s(t.get("by")), "on_date": _s(t.get("on")),
                              "question_id": _s(self.m.canon(t.get("question"))), "conflict_id": _s(self.m.canon(t.get("conflict"))),
                              "inquiry_id": _s(self.m.canon(t.get("inquiry"))), "note": _s(t.get("note")),
                              "is_open": int(is_open)})

    def _inquiry(self, e: Entity) -> None:
        d = e.data
        self.put("inquiry", {"id": e.id, "addressee": _s(d.get("addressee")), "subject": _s(d.get("subject")),
                             "status": _s(d.get("status")), "sent": _s(d.get("sent")), "acknowledged": _s(d.get("acknowledged")),
                             "answered": _s(d.get("answered")), "by": _s(d.get("by")), "waiting": int(d.get("status") != "closed")})

    def fulltext(self) -> None:
        try:
            self.c.execute("CREATE VIRTUAL TABLE text_index USING fts5(id UNINDEXED, text, tokenize='unicode61 remove_diacritics 2')")
        except sqlite3.OperationalError:     # SQLite without FTS5: search falls back to LIKE
            self.put("meta", {"key": "fulltext", "value": "like"})
            return
        self.put("meta", {"key": "fulltext", "value": "fts5"})
        for e in sorted(self.m.entities.values(), key=lambda e: e.id):
            self.c.execute("INSERT INTO text_index(id, text) VALUES (?, ?)", (e.id, _text(e)))


# ------------------------------------------------------------------ cache
@dataclass
class Index:
    path: Path              # the database to read
    fingerprint: str
    rebuilt: bool
    temporary: bool = False  # a fresh build that could not replace the old file (Windows): delete after use

    def connect(self) -> sqlite3.Connection:
        """Read only: mode=ro and query_only, no ATTACH – the index is never written by a query."""
        conn = sqlite3.connect(f"{self.path.resolve().as_uri()}?mode=ro", uri=True)
        conn.execute("PRAGMA query_only = ON")
        conn.set_authorizer(_read_only)
        conn.row_factory = sqlite3.Row
        return conn

    def close(self) -> None:
        if self.temporary:
            self.path.unlink(missing_ok=True)


def _read_only(action, *args) -> int:
    if action in (sqlite3.SQLITE_ATTACH, sqlite3.SQLITE_DETACH):
        return sqlite3.SQLITE_DENY
    return sqlite3.SQLITE_OK


def stored_fingerprint(path: Path) -> str | None:
    if not path.is_file():
        return None
    try:
        conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
        try:
            row = conn.execute("SELECT value FROM meta WHERE key = 'fingerprint'").fetchone()
        finally:
            conn.close()
    except sqlite3.Error:
        return None
    return row[0] if row else None


def ensure(repo: Path, framework: Path, tools_version: str, today: _dt.date | None = None,
           lang: str = "en", living_places: bool = False, force: bool = False) -> Index:
    """The index of the repository as it is now: reused when the fingerprint fits, else rebuilt."""
    today = today or _dt.date.today()
    target = repo / INDEX_PATH
    fp = fingerprint(repo, framework, tools_version, today)
    if not force and stored_fingerprint(target) == fp:
        return Index(target, fp, rebuilt=False)
    model = Model(repo, framework, today=today)
    model.load()
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".proavus-", suffix=".db.tmp", dir=target.parent)
    os.close(fd)
    tmp = Path(tmp_name)
    try:
        conn = sqlite3.connect(tmp)
        try:
            Builder(model, conn, lang, living_places).build(fp, tools_version)
            conn.commit()
        finally:
            conn.close()
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    try:
        os.replace(tmp, target)
    except PermissionError:
        # Windows: another process has the old index open – read the fresh build this time.
        return Index(tmp, fp, rebuilt=True, temporary=True)
    return Index(target, fp, rebuilt=True)
