"""The one reading of a family repository (ADR 0069).

Loads the entities, resolves aliases (merged IDs), and answers what the data
mean: the facts of a person, who is living or a minor, the best version of a
fact, parents, children, partners and siblings. The validator, the family
map, START-HERE and the query layer all use this model, so they agree.

Nothing here checks the research rules – that is RepoValidator, which builds
on this model and adds its checks through the hooks _check_config and
_check_entity.
"""

from __future__ import annotations

import datetime as _dt
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path

from . import edtf, ids
from .frontmatter import load_yaml, split

DEFAULT_LIVING_THRESHOLD = 110
MINOR_YEARS = 18
# Facts that may be stored about a living person (ADR 0025).
LIVING_ALLOWED_FACTS = {"name", "sex", "birth"}
BIRTH_FACTS = ("birth", "baptism")
DEATH_FACTS = ("death", "burial")
# Parent–child subtypes of the child's own parents (not step, adoptive, foster, guardian);
# they continue the line of ancestors.
OWN_PARENT_SUBTYPES = (None, "biological", "legitimated", "presumed")
CONFIDENCE = ["proved", "probable", "possible", "not-proved", "disproved"]
# Ranking of facts of the same type: information, then evidence, then confidence.
INFORMATION_RANK = {"primary": 0, "secondary": 1, "undetermined": 2}
EVIDENCE_RANK = {"direct": 0, "indirect": 1, "negative": 2}


@dataclass
class Entity:
    path: Path        # relative to the repository root
    data: dict
    body: str

    @property
    def id(self) -> str:
        return self.data.get("id", "")

    @property
    def type(self) -> str:
        return self.data.get("type", "")


@dataclass
class Report:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    files: int = 0

    def error(self, where, msg):
        self.errors.append(f"{where}: {msg}")

    def warn(self, where, msg):
        self.warnings.append(f"{where}: {msg}")

    def note(self, where, msg):
        self.notes.append(f"{where}: {msg}")

    @property
    def ok(self) -> bool:
        return not self.errors


def confidence_rank(confidence) -> int:
    return CONFIDENCE.index(confidence) if confidence in CONFIDENCE else len(CONFIDENCE)


def date_width(date) -> int:
    """Days a date may mean; a missing or broken date is the least precise."""
    return edtf.width(date) if edtf.is_valid(date) else 10**9


def date_start(date) -> int:
    return edtf.parse(date)[0] if edtf.is_valid(date) else 99999


def session_key(s):
    return (str(s.data.get("date", "")), s.id)


def task_items(sessions) -> list[tuple[str, int, dict, bool]]:
    """Every human task (ADR 0037, 0039): (session ID, position, task as {task, status, …}, open).

    Tasks with a state are open when their status is open. Plain-text tasks cannot
    be closed, so only those of the latest session count as open.
    """
    sessions = sorted(sessions, key=session_key)
    latest = sessions[-1].id if sessions else None
    out = []
    for s in sessions:
        for n, task in enumerate(s.data.get("human_tasks") or []):
            if isinstance(task, str):
                is_open = s.id == latest
                out.append((s.id, n, {"task": task, "status": "open"} if is_open else {"task": task}, is_open))
            elif isinstance(task, dict):
                out.append((s.id, n, task, task.get("status") == "open"))
    return out


def open_task_items(sessions) -> list[tuple[str, dict]]:
    """Open human tasks: (session ID, task as {task, status, …})."""
    return [(sid, task) for sid, _, task, is_open in task_items(sessions) if is_open]


def waiting_inquiries(inquiries) -> list:
    """Inquiries not closed yet (ADR 0036), oldest first."""
    return sorted((i for i in inquiries if i.data.get("status") != "closed"), key=lambda i: (str(i.data.get("sent", "")), i.id))


class Model:
    """A family repository as read by the framework. Call load() first."""

    def __init__(self, repo_root: Path, framework_root: Path, today: _dt.date | None = None):
        self.root = repo_root
        self.framework_root = framework_root
        self.today = today or _dt.date.today()
        self.report = Report()        # what could not be read (and, in RepoValidator, the checks)
        self.entities: dict[str, Entity] = {}
        self.aliases: dict[str, str] = {}
        self.members: set[str] = set()
        self.threshold = DEFAULT_LIVING_THRESHOLD
        self.config: dict = {}

    # ------------------------------------------------------------- loading
    def load(self) -> bool:
        """Read repo.yaml and every entity file. False when this is not a family repository."""
        if self._load_config() is None:
            return False
        self._load_entities()
        return True

    def _load_config(self) -> dict | None:
        path = self.root / "repo.yaml"
        if not path.is_file():
            self.report.error("repo.yaml", "missing – not a Proavus family repository")
            return None
        try:
            config = load_yaml(path.read_text(encoding="utf-8")) or {}
        except Exception as exc:  # broken YAML
            self.report.error("repo.yaml", f"cannot be read: {exc}")
            return None
        self._check_config(config)
        if not isinstance(config, dict):
            return None
        self.members = {m.get("abbr") for m in config.get("members") or [] if isinstance(m, dict)}
        self.threshold = config.get("living_threshold_years", DEFAULT_LIVING_THRESHOLD)
        self.config = config
        return config

    def entity_files(self) -> list[tuple[Path, str]]:
        """(path, expected type) of every entity file, in the order they are read."""
        out = []
        for entity_type, (prefix, dirname) in ids.ENTITIES.items():
            base = self.root / dirname
            if not base.is_dir():
                continue
            for path in sorted(base.rglob("*.md")):
                if path.name.lower() == "readme.md" or path.name.startswith("_"):
                    continue
                out.append((path, entity_type))
        return out

    def _load_entities(self) -> None:
        for path, entity_type in self.entity_files():
            self._load_entity(path, entity_type)

    def _load_entity(self, path: Path, expected_type: str) -> None:
        rel = path.relative_to(self.root)
        self.report.files += 1
        try:
            data, body = split(path.read_text(encoding="utf-8"))
        except (ValueError, UnicodeDecodeError) as exc:
            self.report.error(rel, str(exc))
            return
        entity = Entity(rel, data, body)
        self._check_entity(entity, path, expected_type)
        id_ = entity.id
        if ids.parse(id_):
            if id_ in self.entities or id_ in self.aliases:
                self.report.error(rel, f"duplicate ID {id_} (also in {self._where(id_)})")
                return
            self.entities[id_] = entity
        for gap in data.get("schema_gap") or []:
            self.report.note(rel, f"schema-gap: {gap}")
        for alias in data.get("aliases") or []:
            if isinstance(alias, dict) and isinstance(alias.get("id"), str):
                if alias["id"] in self.entities:
                    self.report.error(rel, f"alias {alias['id']} still exists as its own file")
                self.aliases[alias["id"]] = id_

    # Hooks of RepoValidator: checks while loading, in the order of the report.
    def _check_config(self, config) -> None:
        pass

    def _check_entity(self, entity: Entity, path: Path, expected_type: str) -> None:
        pass

    # ------------------------------------------------------------- lookups
    def _where(self, id_: str) -> str:
        if id_ in self.entities:
            return str(self.entities[id_].path)
        return f"alias of {self.aliases[id_]}"

    def _resolve(self, id_: str) -> Entity | None:
        id_ = self.aliases.get(id_, id_)
        return self.entities.get(id_)

    def canon(self, id_):
        """The ID an entity has now: a merged ID (alias) gives the ID it was merged into."""
        return self.aliases.get(id_, id_) if isinstance(id_, str) else id_

    def get(self, id_) -> Entity | None:
        return self.entities.get(self.canon(id_)) if isinstance(id_, str) else None

    def of_type(self, entity_type: str):
        return [e for e in self.entities.values() if e.type == entity_type]

    @staticmethod
    def party(rel: Entity, role: str) -> list:
        return [p.get("person") for p in rel.data.get("parties") or [] if isinstance(p, dict) and p.get("role") == role]

    def name(self, pid) -> str:
        """The preferred name of a person, else the first one, else the ID."""
        p = self.get(pid)
        names = [n for n in (p.data.get("names") if p else None) or [] if isinstance(n, dict) and n.get("value")]
        names.sort(key=lambda n: not n.get("preferred"))
        return str(names[0]["value"]) if names else str(pid)

    # ------------------------------------------------------------- records
    def cited_records(self, assertion: Entity) -> list[Entity]:
        """Records cited by an assertion (or directly by a relationship, ADR 0038)."""
        out = []
        for c in assertion.data.get("citations") or []:
            if isinstance(c, dict) and c.get("record"):
                rec = self._resolve(c["record"])
                if rec is not None:
                    out.append(rec)
        part = assertion.data.get("participant")
        if isinstance(part, dict) and part.get("record"):
            rec = self._resolve(part["record"])
            if rec is not None and rec not in out:
                out.append(rec)
        return out

    @staticmethod
    def reading_state(rec: Entity) -> str:
        """Reading state; 'confirmed' only if a member who read the entry confirmed it (ADR 0033)."""
        reading = rec.data.get("reading")
        if not isinstance(reading, dict):
            return ""
        status = reading.get("status", "")
        if status == "confirmed":
            by = reading.get("confirmed", {}).get("by") if isinstance(reading.get("confirmed"), dict) else None
            if by not in (reading.get("read_by") or []):
                return "confirmed by someone who did not read it"
        return status

    # --------------------------------------------------------------- facts
    def _facts(self, person_id: str, fact_types) -> list[Entity]:
        """Fact assertions of these types about a person (through aliases), not disproved."""
        out = []
        for a in self.of_type("assertion"):
            if a.data.get("kind") != "fact" or a.data.get("fact_type") not in fact_types:
                continue
            subject = a.data.get("subject")
            if isinstance(subject, str) and self.aliases.get(subject, subject) == person_id:
                if a.data.get("confidence") != "disproved":
                    out.append(a)
        return out

    def _span(self, person_id: str, fact_types) -> tuple[int, int] | None:
        """(earliest start, earliest end) over the dates of these facts – the years a person was born in, at the latest."""
        spans = []
        for a in self._facts(person_id, fact_types):
            if edtf.is_valid(a.data.get("date")):
                spans.append(edtf.parse(a.data["date"]))
        if not spans:
            return None
        return min(s[0] for s in spans), min(s[1] for s in spans)

    def _all_facts(self, person_id: str) -> list[Entity]:
        out = []
        for a in self.of_type("assertion"):
            subject = a.data.get("subject")
            if a.data.get("kind") == "fact" and isinstance(subject, str) and self.aliases.get(subject, subject) == person_id:
                out.append(a)
        return out

    def is_living(self, person: Entity) -> bool:
        status = person.data.get("vital_status")
        if status == "living":
            return True
        if status == "deceased" or self._facts(person.id, DEATH_FACTS):
            return False
        birth = self._span(person.id, BIRTH_FACTS)
        return birth is not None and birth[1] > self.today.year - self.threshold

    def is_minor(self, person: Entity) -> bool:
        """Living and born less than 18 years ago (by the latest reading of the date)."""
        if not self.is_living(person):
            return False
        birth = self._span(person.id, BIRTH_FACTS)
        return birth is not None and birth[1] > self.today.year - MINOR_YEARS

    def place_key(self, a: Entity) -> tuple[str, str]:
        """(place ID, place as written) of an assertion, for comparing places."""
        return (self.aliases.get(a.data.get("place"), a.data.get("place")) or "",
                str(a.data.get("place_as_written") or "").strip().casefold())

    def facts_agree(self, a: Entity, b: Entity) -> bool:
        """Can two facts of one type both be true: compatible dates (1902 and 1902-05-20, ADR 0066), and the
        same place and value where both give one – a missing place or value does not disagree."""
        da, db = a.data.get("date"), b.data.get("date")
        if da is not None and db is not None:
            if not (edtf.is_valid(da) and edtf.is_valid(db) and edtf.compatible(da, db)):
                return False
        va, vb = str(a.data.get("value") or "").casefold(), str(b.data.get("value") or "").casefold()
        return (not va or not vb or va == vb) and self.same_place(self.place_key(a), self.place_key(b))

    def same_place(self, x: tuple[str, str], y: tuple[str, str]) -> bool:
        """Same place, or one of them names none. Two place IDs must be equal; a place ID and a name as
        written agree when the name is one of the place's names or the other's name as written."""
        if not any(x) or not any(y):
            return True
        if x[0] and y[0]:
            return x[0] == y[0]
        if not x[0] and not y[0]:
            return x[1] == y[1]
        (pid, written), text = (x, y[1]) if x[0] else (y, x[1])
        place = self._resolve(pid)
        names = {str(n.get("value", "")).strip().casefold() for n in (place.data.get("names") or []) if isinstance(n, dict)} if place else set()
        return text in names | {written}

    # ---------------------------------------------------------- the family
    # Built once, on first use after load().
    @cached_property
    def people(self) -> dict[str, Entity]:
        return {e.id: e for e in self.of_type("person")}

    @cached_property
    def _relations(self) -> tuple[dict, dict, dict]:
        parent_rels: dict[str, list[Entity]] = {}
        child_rels: dict[str, list[Entity]] = {}
        partner_rels: dict[str, list[Entity]] = {}
        for rel in sorted(self.of_type("relationship"), key=lambda r: r.id):
            parties = [p for p in rel.data.get("parties") or [] if isinstance(p, dict)]
            if rel.data.get("rel_type") == "parent-child":
                for p in parties:
                    if p.get("role") == "child":
                        parent_rels.setdefault(self.canon(p.get("person")), []).append(rel)
                    elif p.get("role") == "parent" and p.get("person") != "unknown":
                        child_rels.setdefault(self.canon(p.get("person")), []).append(rel)
            else:
                for p in parties:
                    partner_rels.setdefault(self.canon(p.get("person")), []).append(rel)
        return parent_rels, child_rels, partner_rels

    @property
    def parent_rels(self) -> dict[str, list[Entity]]:
        """Parent–child relationships in which the person is the child."""
        return self._relations[0]

    @property
    def child_rels(self) -> dict[str, list[Entity]]:
        """Parent–child relationships in which the person is the parent."""
        return self._relations[1]

    @property
    def partner_rels(self) -> dict[str, list[Entity]]:
        return self._relations[2]

    @cached_property
    def _assertions(self) -> tuple[dict, dict]:
        facts: dict[str, list[Entity]] = {}
        identities: dict[str, list[Entity]] = {}
        for a in sorted(self.of_type("assertion"), key=lambda a: a.id):
            if a.data.get("kind") == "fact":
                facts.setdefault(self.canon(a.data.get("subject")), []).append(a)
            elif a.data.get("kind") == "identity":
                identities.setdefault(self.canon(a.data.get("person")), []).append(a)
        return facts, identities

    @property
    def person_facts(self) -> dict[str, list[Entity]]:
        """All fact assertions of each person (disproved too), by ID."""
        return self._assertions[0]

    @property
    def identities(self) -> dict[str, list[Entity]]:
        """Identity assertions (person = participant of a record) of each person."""
        return self._assertions[1]

    @cached_property
    def living(self) -> set[str]:
        return {pid for pid, p in self.people.items() if self.is_living(p)}

    @cached_property
    def minors(self) -> set[str]:
        return {pid for pid, p in self.people.items() if self.is_minor(p)}

    def touches_living(self, ref) -> bool:
        """Is the entity (person, assertion, relationship) about a living person?"""
        ref = self.canon(ref)
        if ref in self.living:
            return True
        e = self.get(ref)
        if e is None:
            return False
        if e.type == "assertion":
            return self.touches_living(e.data.get("subject")) or self.canon(e.data.get("person")) in self.living
        if e.type == "relationship":
            return any(self.canon(p.get("person")) in self.living for p in e.data.get("parties") or [] if isinstance(p, dict))
        return False

    def visible_facts(self, pid: str) -> list[Entity]:
        """Facts of a person that may be shown: of a living person only name, sex and birth (rule 9)."""
        facts = self.person_facts.get(pid, [])
        if pid in self.living:
            facts = [a for a in facts if a.data.get("fact_type") in LIVING_ALLOWED_FACTS]
        return sorted(facts, key=lambda a: (date_start(a.data.get("date")), a.data.get("fact_type", ""), a.id))

    def date_shown(self, pid: str, fact: Entity) -> str | None:
        """The date of a fact as it may be shown: none for the birth of a living minor (rule 9)."""
        if pid in self.minors and fact.data.get("fact_type") in BIRTH_FACTS:
            return None
        date = fact.data.get("date")
        return None if date is None else str(date)

    @staticmethod
    def strength(a: Entity) -> tuple[int, int, int]:
        """(information, evidence, confidence) of the best citation – lower is stronger."""
        best = min(((INFORMATION_RANK.get(c.get("information"), 3), EVIDENCE_RANK.get(c.get("evidence"), 3))
                    for c in a.data.get("citations") or [] if isinstance(c, dict)), default=(3, 3))
        return best + (confidence_rank(a.data.get("confidence")),)

    @staticmethod
    def best_citation(a: Entity) -> dict | None:
        """The citation that gives the assertion its strength (see strength)."""
        cites = [c for c in a.data.get("citations") or [] if isinstance(c, dict)]
        return min(cites, key=lambda c: (INFORMATION_RANK.get(c.get("information"), 3), EVIDENCE_RANK.get(c.get("evidence"), 3)), default=None)

    def best_fact(self, pid: str, types) -> Entity | None:
        """The version of a fact shown on the card: the strongest of the first type that has one;
        of the versions agreeing with it, the most precise date (ADR 0066)."""
        found = [a for a in self.visible_facts(pid) if a.data.get("fact_type") in types and a.data.get("confidence") != "disproved"]
        found.sort(key=lambda a: (types.index(a.data["fact_type"]), *self.strength(a), a.id))
        if not found:
            return None
        agree = [a for a in found if a.data["fact_type"] == found[0].data["fact_type"] and self.facts_agree(found[0], a)]
        return min(agree, key=lambda a: date_width(a.data.get("date")))

    def alternatives(self, pid: str, fact: Entity) -> list[Entity]:
        """Other (not disproved) facts of the same type as the chosen one."""
        return [a for a in self.visible_facts(pid) if a is not fact and a.data.get("fact_type") == fact.data.get("fact_type")
                and a.data.get("confidence") != "disproved"]

    def differs(self, a: Entity, b: Entity) -> bool:
        """Another version: a date that cannot be true with the other one, or another place or value
        where both give one (ADR 0066) – 1902 and 1902-05-20 agree."""
        return not self.facts_agree(a, b)

    def with_place(self, pid: str, fact: Entity) -> Entity:
        """The fact itself, or – when it names no place – an agreeing version that does."""
        if fact.data.get("place") or fact.data.get("place_as_written"):
            return fact
        return next((a for a in self.alternatives(pid, fact) if (a.data.get("place") or a.data.get("place_as_written"))
                     and self.facts_agree(fact, a)), fact)

    def variance(self, pid: str, fact: Entity) -> str | None:
        """'equal' – an equally strong version says something else; 'conflict' – a weaker one does."""
        if pid in self.minors:
            return None
        differing = [a for a in self.alternatives(pid, fact) if self.differs(a, fact)]
        if not differing:
            return None
        return "equal" if any(self.strength(a) == self.strength(fact) for a in differing) else "conflict"

    def own_parents(self, pid: str) -> set[str]:
        return {self.canon(p) for r in self.parent_rels.get(pid, []) if r.data.get("subtype") in OWN_PARENT_SUBTYPES
                and r.data.get("confidence") != "disproved" for p in self.party(r, "parent") if p != "unknown"}

    def siblings(self, pid: str, name=None) -> list[tuple[str, bool]]:
        """Children of the person's own parents, (ID, half sibling), by birth, then by name
        (name(pid) – the caller's way of naming, by default the preferred name)."""
        name = name or self.name
        parents = self.own_parents(pid)
        found = {self.canon(c) for par in parents for r in self.child_rels.get(par, []) if r.data.get("subtype") in OWN_PARENT_SUBTYPES
                 and r.data.get("confidence") != "disproved" for c in self.party(r, "child")} - {pid}
        found &= set(self.people)

        def born(sib):
            fact = self.best_fact(sib, BIRTH_FACTS)
            return date_start(fact.data.get("date")) if fact is not None else 99999
        return [(sib, self.own_parents(sib) != parents) for sib in sorted(found, key=lambda x: (born(x), name(x).casefold(), x))]
