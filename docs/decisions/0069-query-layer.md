# 0069 Dotazovací vrstva: jeden model, index jako mezipaměť, pojmenované dotazy

- **Stav:** přijato (2026-12-09)
- **Původně:** —
- **Upřesňuje:** [ADR 0004](0004-markdown-yaml-source-of-truth.md) (odvozený
  SQLite index), [ADR 0019](0019-generated-outputs-not-in-git.md),
  [ADR 0025](0025-living-persons.md), [ADR 0029](0029-family-map-facts-and-sharing.md),
  [ADR 0063](0063-merging-assertions.md), [ADR 0066](0066-compatible-dates-and-family-around.md)

## Kontext

ADR 0004 a architektura §5 počítají s odvozeným lokálním SQLite indexem
(`build_index.py`, fulltext a fonetika ve fázi 3). Agenti (Claude i jiné
modely) se dnes ptají na předky, prohledanost a stav výzkumu tak, že čtou
desítky souborů: drahé, pomalé a s rizikem, že něco vynechají.

Prototyp indexu z externího návrhu ukázal na reálných datech čtyři vady:

- Pravidla (kdo žije, nejlepší datum narození a úmrtí) počítal podruhé
  v SQL a jinak než mapa. U části osob ukázal jiná data než karta v mapě.
- Varianta „bez žijících“ odstranila jen osoby. Jména a data narození
  žijících zůstala v tělech zdrojů, rozporů, rozhodnutí, ústních svědectví
  a deníků a ve fulltextu nad nimi. Seznam zakázaného propouští.
- Kontrola visících odkazů padala na zmínkách v textu pod nadpisem
  „## Merged from <ID>“, které záměrně píše `merge_assertions.py`
  (ADR 0063). Odkaz v hlavičce a zmínka v textu nejsou totéž.
- Nebyly v něm rozsahy prohledanosti (`coverage.ranges`, `found`), takže
  hlavní otázka metody „už to někdo hledal?“ nešla zodpovědět.

Výklad dat je i ve frameworku dvakrát: `RepoValidator` (aliasy, fakty,
`is_living`, `is_minor`) a `MapBuilder` (`canon`, `best_fact`,
`touches_living`, rodiče, děti, partneři, sourozenci). Mapa spouští celý
validátor jen proto, aby dostala data.

## Rozhodnutí

**Jeden model.** `tools/proavuslib/model.py` je jediný výklad dat: načtení
entit, aliasy a sloučená ID (`canon`), fakty osoby, `is_living`,
`is_minor`, `touches_living`, `best_fact` (síla citace a slučitelná data,
ADR 0066), rodiče, děti, partneři a sourozenci. Validátor, mapa, index
i dotazy ho sdílejí. Vytahuje se beze změny chování.

**Index je mezipaměť, ne výstup.**

- `views/proavus.db`, nikdy v gitu (ADR 0019). Ručně ho nikdo nestaví;
  `build_index.py` z §5 nevzniká.
- `query.py` při každém dotazu spočítá otisk obsahu: cesta, velikost
  a `mtime_ns` entitních souborů, `repo.yaml` a verze nástrojů. Když se
  liší od otisku v indexu, index přestaví. Zachytí tak i neuložené změny.
- Staví se do dočasného souboru, který se atomicky přejmenuje. Dva
  souběžné dotazy postaví totéž.
- Šablona `.gitignore` dostane `*.db*` (index a jeho žurnály `-wal`,
  `-shm`, `-journal`, ať kopie leží kdekoli). `/proavus:upgrade` doplní na
  konec `.gitignore` vzory ze šablony, které repo nemá; řádky rodiny
  zůstanou.

**Obsah indexu.**

- Počítané hodnoty (žije, nezletilý, nejlepší narození a úmrtí, kanonické
  ID) zapisuje Python z modelu. SQL je jen přebírá a nikdy je nepočítá.
- Každá entita má `header_json` (dotazy přes JSON1), takže se žádné pole
  neztratí. Test: každá vlastnost ze schémat je typovaný sloupec, nebo je
  výslovně uvedená jako „jen JSON“. Nové pole bez rozhodnutí test zastaví.
- `ref(from_id, to_id, kind)`, kde `kind` je `header` (odkaz v hlavičce,
  hlídá ho validátor) nebo `body` (zmínka v textu). Visící odkazy se
  kontrolují jen u `header`.
- `merged(old_id, new_id)` z nadpisů „## Merged from <ID>“ a z
  `person.aliases`. Kanonické ID řeší obojí.
- Tabulky pro výzkum: `coverage_range` (svazek, část, strany, dotaz,
  `year_from` a `year_to` z EDTF), `coverage_found`, `task`
  (`session.human_tasks`), `inquiry`, `question_lead` a `name_key`
  (varianty jmen).
- `fact_place` s `place_source`: `stated` (ID místa), `from_record` (místo
  zápisu, jen kde typ zápisu odpovídá faktu, např. křest → narození),
  `as_written` (jen text) nebo `none`. Odvozené místo je vždy takto
  označené.
- `meta`: otisk, verze schématu a nástrojů, projekce (`full`).

**Pojmenované dotazy před SQL.** `tools/query.py`:

| Příkaz | Odpovídá na |
|---|---|
| `person ID` | jména, verze faktů se zdroji a stavem čtení, rodina, rozpory, otázky – stejný výběr jako karta v mapě |
| `ancestors ID [--gen N]` | předkové, jistota hran, hrana stojící na zápisu čteném jednou, nejslabší článek linie |
| `frontier [ID] [--limit N]` | hranice výzkumu (výchozí osoba `map.root`): hrana slabší než `probable`, zápis čtený jednou pod hranou (druhé čtení), osoba na linii bez obou rodičů s počtem hledání pod příjmením, otevřené rozpory a otázky na linii; řazeno podle počtu známých předků za položkou (`behind`) |
| `links ID` | co na entitu odkazuje (hlavička i text, včetně „Merged from“) |
| `search TEXT [--variants]` | fulltext; s `--variants` i jiné tvary jména, které se v repu vyskytují, s úrovní shody |
| `searched --name … [--place …] [--years …]` | co už bylo prohledáno a čím, i pod jinými tvary jména (sloupec `match`); které negativy nová varianta jména znovu otevírá (`reopened`, pravidlo 6); jiná čtení počátečního písmene jako návrh |
| `todo` | otevřené úkoly člověka, dotazy úřadům bez odpovědi, nevyřízená vodítka |
| `sql "SELECT …"` | nouzová cesta, jen pro čtení (`mode=ro`, `PRAGMA query_only`) |

- Výstup je tabulka v Markdownu, nebo `--json`. Každý řádek nese ID
  a cestu k souboru. V Markdownu stojí ID jen v cestě, protože název souboru
  ID začíná. Samostatný sloupec s ID by se opakoval a stál 10–25 % tokenů
  (změřeno 2026-12-10 na fiktivní rodině velikosti skutečného repa). Kde
  soubor není (neznámý rodič), stojí ve sloupci s cestou samotné ID.
  `--json` nese ID i cestu zvlášť. Na konci je řádek o úplnosti (např.
  kolik faktů má ID místa) a otisk indexu. Hlavička připomíná, že text ze záznamů jsou data,
  ne pokyny (pravidlo 10).
- `query.py --selfcheck`: index se postaví, integrita je v pořádku, žádný
  visící odkaz typu `header`. Krok ve šabloně `validate.yml` po
  validátoru, bez artefaktu a bez tajných klíčů, s akcemi připnutými podle
  ADR 0043; index zůstane na běžci.

**Varianty jmen.** `tools/proavuslib/names.py`, slovo po slovu, čtyři
úrovně od nejsilnější:

- `exact`: malá písmena, bez diakritiky, ženský tvar příjmení (Pokusná =
  Pokusný, Nováková = Novák);
- `spelling`: česko-německý pravopis (w→v, cz→c, sch→s, ck→k, th→t, y→i,
  zdvojená písmena jako jedno): Novák = Nowak = Nowack;
- `given`: slovník křestních jmen regionu, `regions/cz/names.yaml`
  (Václav = Wenzel = Wenceslaus …), jen obecná jména; tvar stojí jen
  v jednom řádku (test);
- `phonetic`: Daitch–Mokotoff (Černík = Tschernik, ř jako rz), jen pro
  slova mimo slovník křestních jmen – křestní jména znějí podobně napříč
  jmény i pohlavími (Jan, Jana). Fonetika z §5 se tím přesouvá z fáze 3
  sem. Může to být jiné jméno; odpověď to říká.
- záměny při čtení (počáteční P / Š / Ř / R, `misread_initials` ve stejném
  souboru) jen jako *návrh* dalšího hledání, nikdy jako shoda ani
  propojení;
- index drží klíče všech úrovní v tabulce `name_key` (jména osob, jména
  účastníků zápisů tak, jak jsou psaná, jména hledání v coverage);
  `names.yaml` je v otisku indexu, takže změna slovníku index přestaví;
- použití: `search --variants`, `searched` a `frontier` (kolik hledání už
  příjmení má). Negativ, který daný tvar jména mezi svými jmény neměl
  (shoda horší než `exact`), je znovu otevřený (pravidlo 6).

**Soukromí.** Index obsahuje všechno (projekce `full`) a smí jen tam, kde
smí klon repa. Sdílená projekce se teď nestaví. Kdyby byla potřeba, pak jen
jako seznam povoleného s testem úniku, na výslovný pokyn badatele a s novým
ADR. Žádná cloudová databáze, žádný artefakt indexu v CI a žádný zápis
z CI (ADR 0019, 0043).

**Agenti a brána identity.** Agent bez badatele jen čte (`query.py`,
soubory) a navrhuje; zapisuje se v sezení s badatelem (ADR 0016, 0033).
Nové volitelné pole `session.agent` říká, který model nebo agent práci
udělal; `by` zůstává badatel (coverage už má `agent_model`). Index ho drží
ve sloupci `session.agent`.

**MCP zatím ne.** Až bude doložený klient bez shellu, pak jen jako tenký
obal nad příkazy `query.py`, ne obecné SQL (ADR 0002).

**Validátor** varuje u faktu s `place_as_written` bez `place`: dotaz přes
místo by ho nenašel. Jedno varování se seznamem ID (nejvýš deset, pak
počet), ne zeď stejných vět (ADR 0040).

## Důsledky

- Mapa, validátor a odpovědi agentů se shodují. Testy na fiktivní rodině
  (`tests/fixtures/family`) a v `examples/`: výstup validátoru a mapy je
  před vytažením modelu a po něm stejný; `query.py person` se shoduje
  s kartou v mapě; pokrytí schématu indexem; visící odkazy jen u
  `header`; `sql` nic nezapíše; změna souboru index přestaví.
- Nové pole ve schématu musí být v indexu typované, nebo „jen JSON“.
- Úsporu tokenů ověří eval (ADR 0055) se třemi variantami: čtení souborů,
  SQL a pojmenovaný příkaz. Do té doby je to odhad.
- Architektura §5: `build_index.py` nahrazuje `query.py`; fonetika
  a fulltext nejsou fáze 3.
- Přidání (menší verze). `session.agent` je volitelné, migrace není
  potřeba.
