---
name: start
description: Start a Proavus research session in a family repository – sync, check privacy and data, show open questions and pick what to work on. Use at the beginning of every research session.
argument-hint: "[question ID]"
disable-model-invocation: true
---

# Start a research session

> **Codex and other agents:** where a path below shows the variable
> `CLAUDE_PLUGIN_ROOT` instead of a folder, put in the absolute path of the
> Proavus folder – the one that contains `skills/` with this file. Commands
> written `/proavus:<name>` are the skills `proavus:<name>` (in Codex type `$`
> and pick one). If the sandbox refuses `uv`, `git` or `gh`, ask the user to
> allow that command; never skip a check because of it.

Answer in the user's language, briefly. The user does not need to know git.

## 1. Is this a family repository?

The current folder must contain `repo.yaml` and `.proavus/`. If it contains
`.claude-plugin/marketplace.json` and no `repo.yaml`, it is the Proavus
framework: stop – family data never go there. If it is an empty or other
folder, offer `/proavus:init`.

## 2. Privacy check

```
uv run "${CLAUDE_PLUGIN_ROOT}/tools/family_repo.py" check-private .
```

- exit 0 – private, continue;
- exit 3 – public or a fork of proavus: **do not write anything**; explain
  and help make it private (or move the data to a new private repository);
- exit 4 – cannot tell (gh missing or logged out): help fix it; until then
  do not save or push anything;
- exit 5 – no remote yet: work locally, remind that the private repository
  still has to be created (step 7 of `/proavus:init`).

## 3. Get what others added

If there is a remote: `git pull --rebase`. If it reports a conflict, stop and
explain in plain words; resolve together, never discard others' work.

## 4. The check before every commit

```
uv run "${CLAUDE_PLUGIN_ROOT}/tools/family_repo.py" hooks .
```

Switches on `.githooks/pre-commit` (validation of every commit) if this
clone does not have it yet – it is set per computer (after the pull: another
member's upgrade may have just brought it). If the hook is
missing, the repository is older than Proavus 0.5.0: offer
`/proavus:upgrade` (step 5). Never bypass the hook (`--no-verify`).

## 5. Status

```
uv run .proavus/tools/family_repo.py start-here .
```

Read `START-HERE.md` (generated, never edit or commit it). If it says the
Proavus copy is older than the plugin, tell the user and offer
`/proavus:upgrade` (they type it; it needs a clean state, so do it before
starting new work).
Read `AGENTS.md`, the family notes in `CLAUDE.md` and the binding rules
`${CLAUDE_PLUGIN_ROOT}/method/rules.md` (Czech: `rules.cs.md`), and for
each region in `repo.yaml` (`regions`) its pitfalls
`${CLAUDE_PLUGIN_ROOT}/regions/<region>/pitfalls.md` (e.g. `cz`, `at`).

## 6. Who is researching

Find the user's abbreviation in `repo.yaml` → `members`. If they are not
listed: an open pull request `member-<abbr>` from `/proavus:setup` (`gh pr
list --head member-<abbr>`) waits for the maintainer – say so and continue
after it is merged and pulled. Otherwise ask for name, a 2–4 letter
abbreviation and role and add them with their yes
(`uv run "${CLAUDE_PLUGIN_ROOT}/tools/family_repo.py" add-member . --abbr <abbr> --name
"<name>" --role <role>`; saving as in `/proavus:setup` step 6).

## 7. Choose the work

Show in a few lines: check result, open questions (with who is on them),
the last next steps and human tasks, what waits for a human (records read
once, conflicts). Ask what to work on today ($ARGUMENTS may name a question).

- Existing question: if someone else has claimed it, say so and ask.
  Otherwise set `claimed_by` and `status: in-progress`, then save right away
  so others see the claim: `uv run .proavus/tools/validate.py .` (0 errors;
  otherwise fix first), `git add questions/<file>`, `git commit -m "Claim
  <Q-ID> (<abbr>)"`, `git pull --rebase`, `git push`.
- New question: write `questions/<Q-ID>.md` with a new ID
  (`uv run .proavus/tools/new_id.py question <abbr>`), the title, an anchor
  record if one exists, and a plan: what this search can answer and what it
  cannot. Agree on it with the user.

## 8. During the session

Follow the method:

- Before searching a book, check `coverage/` – was it searched already, with
  which name variants?
- Record every search in `coverage/` (also negatives and "not accessible"),
  with who searched: `searched_by: member` when the member searched
  themselves, `searched_by: agent` (and `agent_model: <your model>`) when
  you searched on their instruction; `by` is always the member.
- A search in a register or its index: follow the `registers` skill
  (`/proavus:registers`) – index → book → volume → page → image.
- An index and the book it points to are two searches: one coverage file
  for the index, one for the pages of the book; the record goes into the
  book's `found`. Each index hit is a `pointers` item of the index coverage
  (name as written, `to: {source, volume, page, entry}`) – never a record or
  an assertion; after the book search set its `followed: <C-ID of the book
  search>`. START-HERE lists the pointers not followed yet.
- Questions about the data before reading many files: `uv run
  .proavus/tools/query.py person <P-ID>` (the card of the map with every
  version of a fact and its sources, the family, conflicts, questions),
  `ancestors <P-ID>`, `frontier` (where the line is weakest and what to do
  next), `links <ID>`, `search <text> [--variants]`, `searched --name <name>
  [--place P] [--years 1850-1870]` (what was searched already, under every
  form of the name, and which negatives a new form reopens – rule 6), `todo`;
  `--json` for JSON, `sql "SELECT …"` read only when nothing else fits
  (ADR 0069). The index `views/proavus.db` rebuilds itself when a file changes.
  A phonetic match or another reading of an initial is a lead to search, never
  a link.
- Page → image: `uv run .proavus/tools/locate.py <SO-ID> --page N [--volume V]`
  from the anchors in the source's `image_map`. No map yet, an estimate or
  a break → read the page number on the image and add an anchor
  (`{page, image, by, on}`) – never a formula from another book.
- How a source can be read and from when: `uv run .proavus/tools/access.py
  source . <SO-ID>` (its `access` or its `portal`), and the legal time limit
  of an entry `access.py limit . --event <event> --year <year>` (ADR 0064).
- Before using a portal: `uv run .proavus/tools/archive_fetch.py portals`
  (or from the plugin) says what you may do there – `automated`, `link`
  (links only, a person reads) or `manual` (a person searches) – and lists
  the notes from earlier research.
- Following a godparent, witness or neighbour into other books is a side
  branch: agree on a budget and a stop rule first and write them into the
  question's plan (`${CLAUDE_PLUGIN_ROOT}/method/reading-records.md` §4).
- Transcribe records per `${CLAUDE_PLUGIN_ROOT}/method/reading-records.md`:
  locator first, verbatim transcript with `[ ]`, then interpretation and
  participants.
- New files always with `new_id.py`; one entity = one file. Many files at
  once: `new_id.py <type> <abbr> --count N` prints N IDs in one run.
- An entry that may belong to the family but is not shown to: a lead in the
  question's `leads` (where, why, by, on, `status: open`) – no names of
  other people, no record or assertion until it is confirmed.
- **Identity gate:** never set `confirmed` (reading, identity link, merge,
  proved relationship) without the user's explicit yes in this session after
  looking at the crop.
- Three empty searches in a row → suggest a different kind of source.
- The check says "join their citations into one assertion": show the plan
  (`uv run .proavus/tools/merge_assertions.py plan . <A-ID> <A-ID>`) in
  plain words – which assertion stays, the citations, the files whose links
  change – and run `apply` with the same IDs only after the user's yes. A
  STOP in the plan (another confidence, another evaluation of a citation, a
  confirmation on the one that would go) is the user's decision first;
  "the same … in two places" is not a duplicate but a conflict.
- Tasks only a human can do (log-ins, fees) – note them with the exact
  address for the session record. A letter or request to an office, archive
  or parish becomes an `inquiry` (`uv run .proavus/tools/new_id.py inquiry
  <abbr>`); when an answer arrives, update its state and link the records.
- **Older research** (notebook, notes, an old tree): follow
  `${CLAUDE_PLUGIN_ROOT}/docs/import.md` – archive first, then a plan for one
  pilot question, `bulk_import.py --dry-run`, and write only after the user's
  yes; never raise confidence above what the old notes and the records show.
- **Images from archive portals:** first show the list –
  `uv run .proavus/tools/archive_fetch.py get --source <SO-ID> [--volume V] --images <n-m> --out <folder outside the repository> --dry-run`
  (`--source` takes the book URL from the source and refuses what its
  `access` does not allow; a bare `<book URL>` works too)
  (images, sizes, where they go) – and download only after the user's
  explicit yes to exactly that list; then the same command without
  `--dry-run`. Never into the repository (only small crops go into
  `records/evidence/`), never more than the user agreed to. For Matricula and
  Acta Publica the tool only gives the link (`link <URL> --image N`) – the
  user opens it and saves the image; do not fetch those portals in any other
  way (browser automation included).
- Your own first reading of a record: `reading: {status: read-once,
  read_by_agent: <your model>, read_on: <today>}`. Add the member to
  `read_by` only after they read the crop themselves; for a second reading
  ask them to read the decisive items before you show yours (blind), then
  record `basis` and `checked` (`${CLAUDE_PLUGIN_ROOT}/method/reading-records.md` §5).
- Family map on request (tree, "show me the ancestors"):
  `uv run .proavus/tools/build_views.py .` writes `views/mapa.html` (never
  committed) – tell the user to open it in a browser. It starts from
  `map.root` in `repo.yaml`; if that is missing, ask whose ancestors to show
  and add `map: {root: <P-ID>}` with their yes (or use `--root <P-ID>` once).
  For showing it to anyone outside the family, build it with
  `--hide-living` (`views/mapa-sdileni.html`: living persons without names
  or data).
  If `.proavus/tools/build_views.py` is missing, the copy is older than 0.2.0:
  with the user's yes run
  `uv run "${CLAUDE_PLUGIN_ROOT}/tools/family_repo.py" install-tools .`
  and save the updated `.proavus/` in the next commit.

End with `/proavus:end`.
