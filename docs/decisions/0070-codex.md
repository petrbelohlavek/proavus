# 0070 Codex: stejný plugin, skilly spouští jen uživatel, framework chrání sandbox

- **Stav:** přijato (2026-12-30)
- **Původně:** —
- **Upřesňuje:** [ADR 0014](0014-plugin-is-the-whole-repo.md), [ADR 0055](0055-evals.md)

## Kontext

Data, metoda a nástroje na modelu nezávisí, příkazy `/proavus:*` ale byly
psané jen pro Claude Code. Zkouška s Codexem (`codex-cli 0.148.0-alpha.9`,
macOS, fiktivní rodina, bez přihlášení, tedy bez modelu) ukázala:

- Codex přečte `.claude-plugin/marketplace.json`, plugin nainstaluje
  a nabídne všech šest skillů pod jmény `proavus:<jméno>`.
- `disable-model-invocation` přehlíží: `init`, `setup`, `start`, `end`
  a `upgrade` by mohl spustit sám od sebe.
- `CLAUDE_PLUGIN_ROOT` v příkazech prostředí není nastavená, cesty ze skillů
  by nevedly nikam.
- Sandbox `workspace-write` nepustí zápis mimo rodinnou složku, ani ze
  shellu – framework je chráněný víc než zákazem `Edit` v Claude Code.
  Zároveň ale nepustí `uv` (mezipaměť, síť) a zápis do `.git`.

## Rozhodnutí

- Žádná druhá sada skillů ani druhý manifest. Platí jedna pravda, stejný
  plugin pro oba agenty.
- Každý skill, který smí spustit jen uživatel, má vedle
  `disable-model-invocation: true` i `agents/openai.yaml`
  s `allow_implicit_invocation: false`. Shodu hlídá test.
- Skilly na začátku říkají, co dosadit za `CLAUDE_PLUGIN_ROOT`, když ji agent
  nenahradí, a že odmítnutý příkaz se řeší svolením uživatele, ne
  vynecháním kontroly.
- Ochranu frameworku v Codexu drží jeho sandbox. `protect-plugin` dál píše
  jen pravidla Claude Code. Nastavení Codexu Proavus nemění, TECHNICAL.md
  říká, co si má uživatel nastavit.
- README pro každého dál mluví jen o Claude, dokud evaly s Codexem
  neukážou, že metodu dodržuje.

## Důsledky

- Commit v Codexu si vyžádá svolení uživatele (`.git` je jen ke čtení).
- Povolená mezipaměť `uv` je zapisovatelná i pro příkazy v sandboxu; kdo to
  nechce, povoluje `uv` po jednom příkazu.
- Neověřeno: chování modelu, spuštění skillu v sezení, Windows, čtení
  starého písma. Evaly čekají na přihlášený Codex.
- Přidání (menší verze), migrace není potřeba.
