"""Name variants (ADR 0069): when two written names may be one name.

Four levels, from the strongest:

  exact     the same letters without diacritics and case, also a woman's form
            of a surname (Pokusná = Pokusný, Nováková = Novák)
  spelling  the same after Czech–German spelling (w→v, cz→č, sch→š, ck→k,
            th→t, y→i, doubled letters): Nowak = Novák, Hoffmann = Hofman
  given     one given name of the region's dictionary: Václav = Wenzel =
            Wenceslaus (regions/<region>/names.yaml)
  phonetic  a common Daitch–Mokotoff code: Nowack = Novák, Černík = Tschernik
            (not for a word of the given-name dictionary)

Misread initials (P / Š / Ř / R in Czech hands, regions/cz/pitfalls.md) are
only suggestions of other readings – never a match, never a link.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

from .frontmatter import load_yaml

LEVELS = ("exact", "spelling", "given", "phonetic")
WORD = re.compile(r"[^\W\d_]+")


def fold(text) -> str:
    """Lower case without diacritics, words separated by single spaces."""
    decomposed = unicodedata.normalize("NFKD", str(text or ""))
    return " ".join("".join(c for c in decomposed if not unicodedata.combining(c)).casefold().split())


def words(text) -> list[str]:
    """The words of a name, folded; punctuation and numbers dropped."""
    return WORD.findall(fold(text))


# Czech–German spelling, in this order, on folded words (č is c here, š is s).
SPELLING = (("sch", "s"), ("cz", "c"), ("ck", "k"), ("th", "t"), ("w", "v"), ("y", "i"))
DOUBLED = re.compile(r"(.)\1+")


def spell(word: str) -> str:
    """A folded word in one spelling: Nowack → novak, Schmidt → smidt, Pokusný → pokusni."""
    out = fold(word)
    for old, new in SPELLING:
        out = out.replace(old, new)
    return DOUBLED.sub(r"\1", out)


def feminine(word: str) -> set[str]:
    """A word and the forms it would have as a man's surname: -ová drops, -á becomes -ý."""
    out = {word}
    if word.endswith("ova") and len(word) > 4:
        out |= {word[:-3], word[:-3] + "a"}          # Nováková → novak, Svobodová → svoboda
    if word.endswith("a") and len(word) > 2:
        out.add(word[:-1] + "y")                     # Pokusná → pokusny, Vzorková → vzorkovy (once spelled: -i)
    return out


# ------------------------------------------------------------ Daitch–Mokotoff
# Coding units: (letters, at the start, before a vowel, elsewhere); "" = not coded, "|" = alternatives.
DM_RULES = """
a 0 - - | ai 0 1 - | aj 0 1 - | ay 0 1 - | au 0 7 - | e 0 - - | ei 0 1 - | ej 0 1 - | ey 0 1 - | eu 1 1 - |
i 0 - - | ia 1 - - | ie 1 - - | io 1 - - | iu 1 - - | o 0 - - | oi 0 1 - | oj 0 1 - | oy 0 1 - |
u 0 - - | ui 0 1 - | uj 0 1 - | uy 0 1 - | ue 0 - - | y 1 - - |
b 7 7 7 | c 5|4 5|4 5|4 | ch 5|4 5|4 5|4 | chs 5 54 54 | ck 5|45 5|45 5|45 | cz 4 4 4 | cs 4 4 4 | csz 4 4 4 | czs 4 4 4 |
d 3 3 3 | dt 3 3 3 | dz 4 4 4 | dzh 4 4 4 | dzs 4 4 4 | ds 4 4 4 | dsh 4 4 4 | dsz 4 4 4 | drz 4 4 4 | drs 4 4 4 |
f 7 7 7 | fb 7 7 7 | g 5 5 5 | h 5 5 - | j 1|4 1|4 1|4 | k 5 5 5 | kh 5 5 5 | ks 5 54 54 | l 8 8 8 |
m 6 6 6 | mn 66 66 66 | n 6 6 6 | nm 66 66 66 | p 7 7 7 | pf 7 7 7 | ph 7 7 7 | q 5 5 5 |
r 9 9 9 | rz 94|4 94|4 94|4 | rs 94|4 94|4 94|4 |
s 4 4 4 | sh 4 4 4 | sch 4 4 4 | sz 4 4 4 | sc 2 4 4 | sd 2 43 43 | st 2 43 43 | sht 2 43 43 | scht 2 43 43 |
schd 2 43 43 | shd 2 43 43 | szt 2 43 43 | szd 2 43 43 | shch 2 4 4 | shtch 2 4 4 | shtsh 2 4 4 | schtsch 2 4 4 |
schtsh 2 4 4 | schtch 2 4 4 | stch 2 4 4 | stsch 2 4 4 | strz 2 4 4 | strs 2 4 4 | stsh 2 4 4 | szcz 2 4 4 | szcs 2 4 4 |
t 3 3 3 | th 3 3 3 | tch 4 4 4 | ttch 4 4 4 | ttsch 4 4 4 | tsch 4 4 4 | tsh 4 4 4 | trz 4 4 4 | trs 4 4 4 |
ts 4 4 4 | tts 4 4 4 | ttsz 4 4 4 | tc 4 4 4 | tz 4 4 4 | ttz 4 4 4 | tzs 4 4 4 | tsz 4 4 4 |
v 7 7 7 | w 7 7 7 | x 5 54 54 | z 4 4 4 | zh 4 4 4 | zs 4 4 4 | zsch 4 4 4 | zsh 4 4 4 |
zd 2 43 43 | zhd 2 43 43 | zdz 2 4 4 | zdzh 2 4 4 | zhdzh 2 4 4
"""


def _dm_table() -> dict[str, list[tuple[str, tuple[list[str], list[str], list[str]]]]]:
    by_first: dict[str, list] = {}
    # units are separated by a bar between spaces; a bar inside a code ("5|4") separates alternatives
    for unit in re.split(r"\s\|\s|\s\|$", DM_RULES.strip() + " |"):
        parts = unit.split()
        if not parts:
            continue
        letters, codes = parts[0], parts[1:]
        alts = tuple(["" if c == "-" else c for c in code.split("|")] for code in codes)
        by_first.setdefault(letters[0], []).append((letters, alts))
    for rules in by_first.values():
        rules.sort(key=lambda r: -len(r[0]))           # the longest unit first
    return by_first


DM_TABLE = _dm_table()
DM_VOWELS = set("aeiou")
# Czech letters before folding: ř was written rz, č cz, š sz, ž zh (also in old spelling)
DM_CZECH = str.maketrans({"ř": "rz", "č": "cz", "š": "sz", "ž": "zh"})


def daitch_mokotoff(word: str) -> set[str]:
    """The Daitch–Mokotoff codes of one word (six digits; several when a letter reads two ways)."""
    text = "".join(WORD.findall(fold(str(word).lower().translate(DM_CZECH))))
    branches = {("", None)}                     # (code, last replacement)
    i = 0
    while i < len(text):
        for letters, alts in DM_TABLE.get(text[i], []):
            if text.startswith(letters, i):
                break
        else:                                   # a letter outside the table (none after folding)
            i += 1
            continue
        nxt = i + len(letters)
        pick = 0 if i == 0 else (1 if nxt < len(text) and text[nxt] in DM_VOWELS else 2)
        new = set()
        for code, last in branches:
            for rep in alts[pick]:
                grown = code
                if rep and (last is None or not last.endswith(rep)):
                    grown = (code + rep)[:6]
                new.add((grown, rep))
        branches = new
        i = nxt
    return {code.ljust(6, "0") for code, _ in branches if code}


# ------------------------------------------------------------ region
@dataclass
class Names:
    """The name knowledge of a repository's regions."""
    given: dict[str, str] = field(default_factory=dict)          # spelled form → the group's first form
    misread: list[list[str]] = field(default_factory=list)      # capitals that look alike

    def given_key(self, word: str) -> str | None:
        return self.given.get(spell(word))

    def keys(self, word: str) -> dict[str, set[str]]:
        """What a word of a name is matched by, per level."""
        f = fold(word)
        given = self.given_key(f)
        return {"exact": feminine(f),
                "spelling": {spell(x) for x in feminine(f)} | feminine(spell(f)),
                "given": {given} if given else set(),
                # sound only for surnames: given names sound alike across names and sexes (Jan, Jana)
                "phonetic": set() if given else daitch_mokotoff(word)}

    def word_level(self, a: str, b: str) -> str | None:
        ka, kb = self.keys(a), self.keys(b)
        return next((level for level in LEVELS if ka[level] & kb[level]), None)

    def match(self, query: str, name: str) -> str | None:
        """The level at which every word of the query is in the name (the weakest word decides), or None."""
        found = []
        targets = WORD.findall(fold(name))
        for q in WORD.findall(fold(query)):
            levels = [lvl for t in targets if (lvl := self.word_level(q, t))]
            if not levels:
                return None
            found.append(min(levels, key=LEVELS.index))
        return max(found, key=LEVELS.index) if found else None

    def misreadings(self, word: str) -> list[str]:
        """Other readings of a word whose capital looks like another one (suggestions only)."""
        text = str(word).strip()
        if not text:
            return []
        first = text[0].upper()
        out = []
        for group in self.misread:
            if first in group:
                out += [g + text[1:] for g in group if g != first and fold(g + text[1:]) != fold(text)]
        seen, unique = set(), []
        for x in out:
            if fold(x) not in seen:
                seen.add(fold(x))
                unique.append(x)
        return unique


def load(framework_root: Path, regions) -> Names:
    """names.yaml of the repository's regions (a region without one adds nothing)."""
    out = Names()
    for region in regions or []:
        path = Path(framework_root) / "regions" / str(region) / "names.yaml"
        if not path.is_file():
            continue
        data = load_yaml(path.read_text(encoding="utf-8")) or {}
        for groups in (data.get("given_names") or {}).values():
            for group in groups or []:
                forms = [str(g) for g in group]
                for form in forms:
                    out.given.setdefault(spell(form), forms[0])
        for group in data.get("misread_initials") or []:
            out.misread.append([str(g).upper() for g in group])
    return out
