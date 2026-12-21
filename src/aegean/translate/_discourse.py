"""Deterministic epic syntax, onomasticon, discourse tracking, verse chunking, and QA gates.

Pure standard-library helpers shared by ``aegean.translate._local`` and offline batch
pipelines across all Ancient Greek registers (Archaic/Epic verse, Attic drama, Classical
and Imperial prose, Koine/Patristic). Zero network I/O and zero heavy dependencies.
"""

from __future__ import annotations

import importlib.resources
import json
import re
import unicodedata
from collections import deque
from dataclasses import dataclass, field
from typing import Any

# ---------------------------------------------------------------------------
# Normalization helpers
# ---------------------------------------------------------------------------


def _strip_accents_lower(text: str) -> str:
    """Fold polytonic Greek diacritics and final sigma for accent-insensitive lookup."""
    nfd = unicodedata.normalize("NFD", text.strip())
    stripped = "".join(ch for ch in nfd if unicodedata.category(ch) != "Mn")
    return stripped.lower().replace("ς", "σ")


def _clean_word(token: str) -> str:
    return unicodedata.normalize("NFC", token.strip(" .,;·:!?\"'ʼ’‘“”()[]«»—–-"))


# ---------------------------------------------------------------------------
# 1. Bundled Epic Greek Onomasticon (lazy, cached, gender-disambiguated)
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class OnomasticonEntry:
    """Canonical proper-noun, patronymic, or epithet entry with gender and role."""

    canonical: str
    gender: str  # "M", "F", "Pl", "Place"
    role: str

    @property
    def short_label(self) -> str:
        if self.gender in ("M", "F"):
            return f"{self.canonical} ({self.gender})"
        return self.canonical

    @property
    def gloss(self) -> str:
        if self.role:
            return f"{self.canonical} ({self.role})"
        return self.canonical


_ONOMASTICON_EXACT: dict[str, tuple[OnomasticonEntry, ...]] | None = None
_ONOMASTICON_FOLDED: dict[str, tuple[OnomasticonEntry, ...]] | None = None


def _load_onomasticon() -> tuple[
    dict[str, tuple[OnomasticonEntry, ...]],
    dict[str, tuple[OnomasticonEntry, ...]],
]:
    global _ONOMASTICON_EXACT, _ONOMASTICON_FOLDED
    if _ONOMASTICON_EXACT is not None and _ONOMASTICON_FOLDED is not None:
        return _ONOMASTICON_EXACT, _ONOMASTICON_FOLDED

    exact_mut: dict[str, list[OnomasticonEntry]] = {}
    folded_mut: dict[str, list[OnomasticonEntry]] = {}
    try:
        res = importlib.resources.files("aegean.data.bundled.greek").joinpath(
            "epic_onomasticon.json"
        )
        raw = json.loads(res.read_text(encoding="utf-8"))
        for item in raw.get("entries", ()):
            entry = OnomasticonEntry(
                canonical=str(item["canonical"]),
                gender=str(item["gender"]),
                role=str(item.get("role") or ""),
            )
            for form in item.get("forms", ()):
                nfc = unicodedata.normalize("NFC", str(form).strip())
                if not nfc:
                    continue
                exact_mut.setdefault(nfc, [])
                if entry not in exact_mut[nfc]:
                    exact_mut[nfc].append(entry)
                fk = _strip_accents_lower(nfc)
                folded_mut.setdefault(fk, [])
                if entry not in folded_mut[fk]:
                    folded_mut[fk].append(entry)
    except Exception:
        pass

    _ONOMASTICON_EXACT = {k: tuple(v) for k, v in exact_mut.items()}
    _ONOMASTICON_FOLDED = {k: tuple(v) for k, v in folded_mut.items()}
    return _ONOMASTICON_EXACT, _ONOMASTICON_FOLDED


def _pick_by_gender(
    cands: tuple[OnomasticonEntry, ...],
    *,
    gender: str | None = None,
    number: str | None = None,
    prefer_person: bool = False,
) -> OnomasticonEntry:
    if len(cands) == 1:
        return cands[0]
    if (number or "").strip().lower() in ("plur", "pl"):
        for c in cands:
            if c.gender == "Pl":
                return c
    g = (gender or "").strip().lower()
    if g in ("masc", "m"):
        for c in cands:
            if c.gender == "M":
                return c
    elif g in ("fem", "f"):
        for c in cands:
            if c.gender in ("F", "Place"):
                return c
    elif g in ("neut", "n"):
        for c in cands:
            if c.gender == "Place":
                return c
    if prefer_person:
        for c in cands:
            if c.gender in ("M", "F"):
                return c
    return cands[0]


def lookup_epic_entity(
    form: str,
    lemma: str = "",
    *,
    gender: str | None = None,
    number: str | None = None,
    prefer_person: bool = False,
) -> OnomasticonEntry | None:
    """Resolve an Epic Greek name, patronymic, or epithet with gender/number disambiguation."""
    exact_map, folded_map = _load_onomasticon()
    is_plur = (number or "").strip().lower() in ("plur", "pl")

    # Check exact surface form FIRST so plural collectives (e.g. Ὀλύμπιοι -> Olympians)
    # are not shadowed by a singular adjective lemma (Ὀλύμπιος -> Zeus).
    for raw_tok in (form, lemma):
        tok = _clean_word(raw_tok)
        if not tok:
            continue
        hits = exact_map.get(tok)
        if hits:
            picked = _pick_by_gender(hits, gender=gender, number=number, prefer_person=prefer_person)
            if is_plur and picked.gender in ("M", "F") and tok == _clean_word(lemma) and tok != _clean_word(form):
                continue
            return picked
    for raw_tok in (form, lemma):
        tok = _clean_word(raw_tok)
        if not tok:
            continue
        fk = _strip_accents_lower(tok)
        hits = folded_map.get(fk)
        if hits:
            picked = _pick_by_gender(hits, gender=gender, number=number, prefer_person=prefer_person)
            if is_plur and picked.gender in ("M", "F") and tok == _clean_word(lemma) and tok != _clean_word(form):
                continue
            return picked
        # Try stripping common epic oblique endings when lemma lookup missed
        for suf in ("οιο", "αο", "εω", "ων", "οις", "οισι", "ησι", "ασι", "εσσι"):
            if len(fk) > len(suf) + 3 and fk.endswith(suf):
                stem = fk[: -len(suf)]
                for rep in ("ος", "ης", "ας", "η", "α", "ευς", "ων"):
                    h2 = folded_map.get(stem + rep)
                    if h2:
                        picked = _pick_by_gender(
                            h2, gender=gender, number=number, prefer_person=prefer_person
                        )
                        if not (is_plur and picked.gender in ("M", "F")):
                            return picked
    return None


# ---------------------------------------------------------------------------
# 2. Deterministic Epic Syntax Post-Processor (Tmesis, Simile Guard, Dual/Pron)
# ---------------------------------------------------------------------------

_PREVERB_CANON: dict[str, str] = {
    "αμφι": "ἀμφί",
    "ανα": "ἀνά",
    "απο": "ἀπό",
    "δια": "διά",
    "εισ": "εἰς",
    "εσ": "εἰς",
    "εκ": "ἐκ",
    "εξ": "ἐκ",
    "εν": "ἐν",
    "ενι": "ἐν",
    "επι": "ἐπί",
    "κατα": "κατά",
    "μετα": "μετά",
    "παρα": "παρά",
    "παρ": "παρά",
    "περι": "περί",
    "προ": "πρό",
    "προσ": "πρός",
    "προτι": "πρός",
    "ποτι": "πρός",
    "συν": "σύν",
    "ξυν": "σύν",
    "υπερ": "ὑπέρ",
    "υπο": "ὑπό",
}

_GREEK_VOWELS: frozenset[str] = frozenset("αεηιουω")
_ROUGH_VOWELS: frozenset[str] = frozenset("ἁἑἡἱὁὑὡἅἕἥἵὅὕὥἃἓἣἳὃὓὣἇἧἷὗὧᾁᾑᾡ")
_SIMILE_MARKERS_FOLDED: frozenset[str] = frozenset({"ηυτε", "ηυτ", "ευτε", "ωσ", "ωστε"})


def _starts_with_vowel(word: str) -> bool:
    if not word:
        return False
    fk = _strip_accents_lower(word)
    return bool(fk) and fk[0] in _GREEK_VOWELS


def _starts_with_rough_breathing(word: str) -> bool:
    nfc = unicodedata.normalize("NFC", word.strip())
    if not nfc:
        return False
    if nfc[0].lower() in _ROUGH_VOWELS:
        return True
    nfd = unicodedata.normalize("NFD", nfc[0].lower())
    return "\u0314" in nfd  # COMBINING REVERSED COMMA ABOVE (rough breathing)


def _strip_initial_breathing(word: str) -> str:
    """Remove smooth/rough breathing on initial vowel when fusing a preverb."""
    if not word:
        return word
    nfd = unicodedata.normalize("NFD", word)
    # Only strip combining breathing marks (\u0313 smooth, \u0314 rough) on the first letter cluster
    out: list[str] = []
    idx = 0
    if nfd:
        out.append(nfd[0])
        idx = 1
        while idx < len(nfd) and unicodedata.category(nfd[idx]) == "Mn":
            if nfd[idx] not in ("\u0313", "\u0314"):
                out.append(nfd[idx])
            idx += 1
    out.append(nfd[idx:])
    return unicodedata.normalize("NFC", "".join(out))


def generate_tmesis_compounds(preverb_lemma: str, verb_lemma: str) -> list[str]:
    """Generate phonologically valid Ancient Greek preverb+verb compound candidates."""
    pk = _strip_accents_lower(_clean_word(preverb_lemma))
    canon = _PREVERB_CANON.get(pk)
    verb = _clean_word(verb_lemma)
    if not canon or not verb or len(verb) < 2:
        return []

    v_vowel = _starts_with_vowel(verb)
    v_rough = _starts_with_rough_breathing(verb)
    v_joined = _strip_initial_breathing(verb) if v_vowel else verb
    v_fold = _strip_accents_lower(verb)
    c0 = v_fold[0] if v_fold else ""

    cands: list[str] = []

    def _add(w: str) -> None:
        nfc = unicodedata.normalize("NFC", w)
        if nfc and nfc not in cands:
            cands.append(nfc)

    # Strip preverb accent so compound looks like a normal dictionary headword
    p_base = _strip_accents_lower(canon).replace("σ", "ς")
    # Preserve initial breathing on the preverb itself
    p_clean_map: dict[str, str] = {
        "ἀμφί": "ἀμφι",
        "ἀνά": "ἀνα",
        "ἀπό": "ἀπο",
        "διά": "δια",
        "εἰς": "εἰσ",
        "ἐκ": "ἐκ",
        "ἐν": "ἐν",
        "ἐπί": "ἐπι",
        "κατά": "κατα",
        "μετά": "μετα",
        "παρά": "παρα",
        "περί": "περι",
        "πρό": "προ",
        "πρός": "προσ",
        "σύν": "συν",
        "ὑπέρ": "ὑπερ",
        "ὑπό": "ὑπο",
    }
    p_head = p_clean_map.get(canon, p_base)

    if canon == "ἐκ":
        if v_vowel:
            _add("ἐξ" + v_joined)
        else:
            _add("ἐκ" + v_joined)
    elif canon in ("σύν", "ἐν"):
        prefix_root = "συ" if canon == "σύν" else "ἐ"
        if c0 in ("π", "β", "φ", "ψ", "μ"):
            _add(prefix_root + "μ" + v_joined)
        elif c0 in ("κ", "γ", "χ", "ξ"):
            _add(prefix_root + "γ" + v_joined)
        elif c0 == "λ":
            _add(prefix_root + "λ" + v_joined)
        elif c0 == "ρ" and canon == "σύν":
            _add("συρ" + v_joined)
        elif c0 == "σ" and canon == "σύν":
            _add("συσ" + v_joined)
            _add("συ" + v_joined)
        _add(p_head + v_joined)
        if canon == "σύν":
            _add("ξυν" + v_joined)
    elif canon in ("ἀπό", "κατά", "ἐπί", "μετά", "ὑπό", "παρά", "ἀνά", "διά", "ἀμφί"):
        if v_vowel:
            elided = p_head[:-1]
            if v_rough:
                asp_map = {"ἀπ": "ἀφ", "κατ": "καθ", "ἐπ": "ἐφ", "μετ": "μεθ", "ὑπ": "ὑφ"}
                if elided in asp_map:
                    _add(asp_map[elided] + v_joined)
            _add(elided + v_joined)
            _add(p_head + v_joined)
        else:
            _add(p_head + v_joined)
            if c0 == "ρ":
                _add(p_head + "ρ" + v_joined)
    elif canon == "πρό":
        if v_fold.startswith("ι") and v_rough:
            _add("προΐ" + verb[1:])
        _add("προ" + v_joined)
        _add("προ" + verb)
    else:
        _add(p_head + v_joined)

    # Also add middle/active counterpart if applicable
    extra: list[str] = []
    for c in cands:
        if c.endswith("ω") and len(c) > 3:
            extra.append(c[:-1] + "ομαι")
        elif c.endswith("ομαι") and len(c) > 6:
            extra.append(c[:-4] + "ω")
    for e in extra:
        _add(e)
    return cands


@dataclass(frozen=True, slots=True)
class TmesisHit:
    """Detected Homeric tmesis (separated preverb + verb fused into a compound)."""

    preverb_idx: int
    verb_idx: int
    preverb_form: str
    verb_form: str
    compound_lemma: str
    gloss: str


@dataclass(frozen=True, slots=True)
class SimileGuardHit:
    """Comparative simile noun (e.g. ἠΰτʼ ὀμίχλη) rescued from false nsubj attachment."""

    marker_idx: int
    noun_idx: int
    verb_idx: int
    marker_form: str
    noun_form: str


@dataclass(frozen=True, slots=True)
class EpicSyntaxResult:
    """Post-parse deterministic annotations for one analyzed sentence."""

    tmesis_by_verb: dict[int, TmesisHit] = field(default_factory=dict)
    tmesis_preverb_indices: frozenset[int] = frozenset()
    simile_by_noun: dict[int, SimileGuardHit] = field(default_factory=dict)
    prodrop_verbs: frozenset[int] = frozenset()


def analyze_epic_syntax(
    forms: list[str],
    lemmas: list[str],
    upos_list: list[str],
    heads: list[int],
    deprels: list[str],
    feats_list: list[str],
    *,
    gloss_lookup: Any,
) -> EpicSyntaxResult:
    """Run deterministic Tmesis reconstruction and Simile Subject Guard on one parse.

    ``gloss_lookup`` is a callable ``(lemma: str) -> str`` returning a cleaned English
    gloss from cached lexica (or ``""`` when absent).
    """
    n = len(forms)
    tmesis_by_verb: dict[int, TmesisHit] = {}
    tmesis_preverbs: set[int] = set()
    simile_by_noun: dict[int, SimileGuardHit] = {}
    prodrop_verbs: set[int] = set()

    # 1. Tmesis Reconstructor
    # Look for preverb ADP (or ADV preverb) depending directly on a VERB (not governing an NP)
    for i in range(n):
        upos = upos_list[i]
        if upos not in ("ADP", "ADV"):
            continue
        pre_lem = lemmas[i] or forms[i]
        pk = _strip_accents_lower(_clean_word(pre_lem))
        if pk not in _PREVERB_CANON:
            pk_form = _strip_accents_lower(_clean_word(forms[i]))
            if pk_form not in _PREVERB_CANON:
                continue
            pre_lem = forms[i]
        h = heads[i]
        if not (1 <= h <= n):
            continue
        v_idx = h - 1
        if upos_list[v_idx] != "VERB":
            continue
        # Require preverb precedes verb (or closely follows within 2 tokens) in the same clause
        if not (-2 <= (v_idx - i) <= 10):
            continue
        if v_idx in tmesis_by_verb:
            continue
        # Avoid re-fusing if verb lemma ALREADY starts with this preverb
        verb_lem = lemmas[v_idx] or forms[v_idx]
        cands = generate_tmesis_compounds(pre_lem, verb_lem)
        for cand in cands:
            gloss = str(gloss_lookup(cand) or "").strip()
            if gloss:
                hit = TmesisHit(
                    preverb_idx=i,
                    verb_idx=v_idx,
                    preverb_form=forms[i],
                    verb_form=forms[v_idx],
                    compound_lemma=cand,
                    gloss=gloss,
                )
                tmesis_by_verb[v_idx] = hit
                tmesis_preverbs.add(i)
                break

    # 2. Simile Subject Guard (e.g., καρπαλίμως δʼ ἀνέδυ πολιῆς ἁλὸς ἠΰτʼ ὀμίχλη)
    # If a comparative marker immediately precedes a Nominative noun tagged nsubj->VERB,
    # re-tag it as comparative simile (obl:cmp) so the real subject stays discourse-resolved.
    nsubj_count_by_verb: dict[int, int] = {}
    for i in range(n):
        if deprels[i] == "nsubj" and 1 <= heads[i] <= n:
            v_i = heads[i] - 1
            nsubj_count_by_verb[v_i] = nsubj_count_by_verb.get(v_i, 0) + 1

    for i in range(n):
        if deprels[i] != "nsubj" or upos_list[i] not in ("NOUN", "ADJ"):
            continue
        if "Case=Nom" not in (feats_list[i] or ""):
            continue
        h = heads[i]
        if not (1 <= h <= n) or upos_list[h - 1] != "VERB":
            continue
        v_idx = h - 1
        # Check 1-2 tokens immediately preceding the nominative noun for a simile marker
        for back in (1, 2):
            m_idx = i - back
            if m_idx < 0:
                continue
            if upos_list[m_idx] == "PUNCT":
                break
            mf = _strip_accents_lower(_clean_word(forms[m_idx]))
            ml = _strip_accents_lower(_clean_word(lemmas[m_idx] or ""))
            if mf in _SIMILE_MARKERS_FOLDED or ml in _SIMILE_MARKERS_FOLDED:
                # For ὡς/ὥς, require it not to be introducing a finite subordinate clause of its own
                if mf in ("ωσ", "ωστε") and upos_list[m_idx] == "SCONJ" and heads[m_idx] == h:
                    # Still valid if no finite verb depends on the simile phrase; check verb is main
                    pass
                simile_by_noun[i] = SimileGuardHit(
                    marker_idx=m_idx,
                    noun_idx=i,
                    verb_idx=v_idx,
                    marker_form=forms[m_idx],
                    noun_form=forms[i],
                )
                if nsubj_count_by_verb.get(v_idx, 0) <= 1:
                    prodrop_verbs.add(v_idx)
                break

    return EpicSyntaxResult(
        tmesis_by_verb=tmesis_by_verb,
        tmesis_preverb_indices=frozenset(tmesis_preverbs),
        simile_by_noun=simile_by_noun,
        prodrop_verbs=frozenset(prodrop_verbs),
    )


# ---------------------------------------------------------------------------
# 3. Speech- & Sentence-Boundary Verse Chunker
# ---------------------------------------------------------------------------

_SPEECH_INTRO_FOLDED: frozenset[str] = frozenset(
    {
        "προσεφη",
        "προσηυδα",
        "ημειβετο",
        "ημειβετ",
        "απαμειβομενοσ",
        "μετεειπεν",
        "μετεειπε",
        "προσεειπεν",
        "προσεειπε",
        "αγορησατο",
        "ευχετο",
        "ευχετ",
        "φωνησεν",
        "φωνησε",
        "αυδα",
        "εεειπε",
        "προσεφωνεε",
        "προσεφωνεεν",
        "εποσ",
        "επεα",
        "μυθοισιν",
        "ονομαζε",
        "ονομαζεν",
    }
)

_SPEECH_INTRO_STRONG: frozenset[str] = frozenset(
    {
        "προσεφη",
        "προσηυδα",
        "ημειβετο",
        "ημειβετ",
        "μετεειπεν",
        "μετεειπε",
        "προσεειπεν",
        "προσεειπε",
        "αγορησατο",
        "προσεφωνεε",
        "προσεφωνεεν",
        "ονομαζε",
        "ονομαζεν",
    }
)

_SPEECH_CLOSE_RE = re.compile(
    r"(?:^|[\s.;·,])(?:ὣς|ὡς|ὥς)\s+(?:ἔφατ|φάτ|ἄρα|εἰπ|εἰποῦσ|οἳ\s+μὲν|οἱ\s+μὲν|τὸν|τὴν)",
    re.IGNORECASE,
)

_STRONG_END_RE = re.compile(r"[.;?\u037e!]\s*$")
_CLAUSE_END_RE = re.compile(r"[.;?\u037e!\u00b7\u0387:]\s*$")


def _is_speech_intro_line(line: str) -> bool:
    tokens = [_strip_accents_lower(_clean_word(w)) for w in line.split()]
    if any(t in _SPEECH_INTRO_STRONG for t in tokens):
        return True
    # "ἔπεα πτερόεντα προσηύδα" / "ἔπος τʼ ἔφατʼ ἔκ τʼ ὀνόμαζε" / "εὐχόμενος ... ἠρᾶθʼ"
    tset = set(tokens)
    if "εφατ" in tset and ("ονομαζε" in tset or "ονομαζεν" in tset):
        return True
    if ("ηραθ" in tset or "ηρατο" in tset or "ευχετο" in tset or "ευχετ" in tset) and line.rstrip().endswith(
        (":", "·", "\u0387")
    ):
        return True
    return False


def _is_speech_close_line(line: str) -> bool:
    return bool(_SPEECH_CLOSE_RE.search(unicodedata.normalize("NFC", line.strip())))


@dataclass(frozen=True, slots=True)
class VerseChunk:
    """Sentence- and speech-boundary-aligned verse chunk."""

    ref_start: str
    ref_end: str
    range_label: str
    text: str
    line_count: int
    word_count: int


def chunk_epic_lines(
    lines: list[tuple[str, str]],
    *,
    target_words: int = 40,
    max_words: int = 64,
    max_lines: int = 6,
) -> list[VerseChunk]:
    """Group verse lines into complete-clause chunks honoring speech boundaries.

    Never splits right after a Homeric speech-intro formula line (keeps speech
    introduction attached to the opening clause of the speech, or flushes BEFORE
    the speech-intro line when the preceding buffer already holds a complete clause).
    """
    if not lines:
        return []

    chunks: list[VerseChunk] = []
    buf: list[tuple[str, str]] = []
    buf_words = 0

    def _flush() -> None:
        nonlocal buf, buf_words
        if not buf:
            return
        r0 = buf[0][0]
        r1 = buf[-1][0]
        label = f"Lines {r0}–{r1}" if r0 != r1 else f"Line {r0}"
        joined = " ".join(txt.strip() for _, txt in buf if txt.strip())
        chunks.append(
            VerseChunk(
                ref_start=r0,
                ref_end=r1,
                range_label=label,
                text=joined,
                line_count=len(buf),
                word_count=len(joined.split()),
            )
        )
        buf = []
        buf_words = 0

    for idx, (ref, raw_txt) in enumerate(lines):
        txt = unicodedata.normalize("NFC", raw_txt.strip())
        if not txt:
            continue
        wcount = len(txt.split())
        is_intro = _is_speech_intro_line(txt)
        is_close = _is_speech_close_line(txt)

        # If a new speech-intro line starts and our buffer already ends cleanly at a clause/sentence,
        # flush BEFORE the speech intro so the new speech starts cleanly in its own chunk.
        if is_intro and buf and buf_words >= 12 and _CLAUSE_END_RE.search(buf[-1][1]):
            _flush()

        # Similarly, if a speech-closing formula begins after a complete sentence, flush first
        # unless the buffer is very short.
        if is_close and buf and buf_words >= 20 and _STRONG_END_RE.search(buf[-1][1]):
            _flush()

        buf.append((ref, txt))
        buf_words += wcount

        ends_strong = bool(_STRONG_END_RE.search(txt))
        ends_clause = bool(_CLAUSE_END_RE.search(txt))

        # Never flush immediately after a speech-intro line (unless last line of book)
        if is_intro and idx + 1 < len(lines):
            continue

        # Flush cleanly after a speech-close sentence
        if is_close and ends_strong and buf_words >= 14:
            _flush()
            continue

        if ends_strong and (buf_words >= target_words or len(buf) >= max_lines):
            _flush()
            continue

        if ends_clause and (buf_words >= max_words or len(buf) >= max_lines):
            _flush()
            continue

        # Hard safety cap if an ancient edition lacks punctuation for many lines
        if buf_words >= max_words + 24 or len(buf) >= max_lines + 3:
            _flush()

    _flush()
    return chunks


# ---------------------------------------------------------------------------
# 4. Book-Level Deterministic Discourse-State Machine (All Narrative Genres)
# ---------------------------------------------------------------------------

_VOCATIVE_ADDRESSEE_HINTS: dict[str, tuple[str, str]] = {
    "ατρειδη": ("Agamemnon", "M"),
    "πηλειδη": ("Achilles", "M"),
    "αχιλευ": ("Achilles", "M"),
    "αχιλλευ": ("Achilles", "M"),
    "μητερ": ("mother", "F"),
    "τεκνον": ("child", "M"),
    "θεα": ("goddess", "F"),
    "γερον": ("old man", "M"),
    "πατερ": ("father", "M"),
    "μαντι": ("seer", "M"),
    "ποτνια": ("queen/lady", "F"),
    "φιλε": ("friend", "M"),
    "γυναι": ("woman/wife", "F"),
}

_ELLIPTICAL_PARA_RE = re.compile(
    r"^\s*Παρὰ\s+(?:τοῦ|τῆς|τῶν|[Α-ΩἈ-Ὧ])",
)


@dataclass(frozen=True, slots=True)
class DiscourseSnapshot:
    """Immutable discourse state emitted BEFORE translating the current target chunk."""

    mode: str  # "narrative" | "direct_speech" | "elliptical_1p"
    speaker: OnomasticonEntry | None
    addressee: OnomasticonEntry | None
    recent_entities: tuple[OnomasticonEntry, ...]
    preceding_greek: str
    elliptical_note: str = ""

    def format_header(self) -> str:
        """Render a compact 1-line deterministic Discourse State card for the MT prompt."""
        parts: list[str] = []
        if self.elliptical_note:
            parts.append(self.elliptical_note)
        elif self.mode == "direct_speech":
            sp = self.speaker.short_label if self.speaker else "unknown"
            if self.addressee:
                parts.append(f"Direct Speech | Speaker: {sp} -> Addressee: {self.addressee.short_label}")
            else:
                parts.append(f"Direct Speech | Speaker: {sp}")
        else:
            parts.append("Narrative")

        if self.recent_entities:
            rec = ", ".join(e.short_label for e in self.recent_entities[:4])
            parts.append(f"Recent: {rec}")
        return " | ".join(parts)


_LOWERCASE_DIVINE_EPITHETS: frozenset[str] = frozenset(
    {
        "αργυροπεζα",
        "γλαυκωπισ",
        "βοωπισ",
        "λευκωλενοσ",
        "νεφεληγερετα",
        "αστεροπητησ",
        "εκηβολοσ",
        "εκαεργοσ",
        "αργυροτοξοσ",
        "εννοσιγαιοσ",
        "ενοσιχθων",
        "αμφιγυηεισ",
        "αργειφοντησ",
        "ροδοδακτυλοσ",
        "κορυθαιολοσ",
        "ποδαρκησ",
    }
)


class DiscourseTracker:
    """Deterministic book/chapter-level discourse state tracker across sequential chunks.

    Maintains active speaker, addressee, direct-speech state, salient named entities
    with genders, and a bounded preceding-Greek context window (<= ``max_context_words``).
    Works across Epic verse, Attic drama, history/biographical prose, biblical narrative,
    and Marcus Aurelius Book 1 elliptical notes with zero LLM error propagation.
    """

    def __init__(
        self,
        *,
        register: str = "epic_verse",
        max_context_words: int = 34,
        max_recent: int = 4,
    ) -> None:
        self.register = (register or "classical").strip().lower()
        self.max_context_words = max(0, int(max_context_words))
        self.max_recent = max(1, int(max_recent))
        self.mode: str = "narrative"
        self.speaker: OnomasticonEntry | None = None
        self.addressee: OnomasticonEntry | None = None
        self._recent: deque[OnomasticonEntry] = deque(maxlen=self.max_recent)
        self._prev_greek: str = ""
        self._last_speaker: OnomasticonEntry | None = None

    def _record_entity(self, ent: OnomasticonEntry) -> None:
        if ent.gender == "Place":
            return
        # Move to front (most recent)
        existing = [e for e in self._recent if e.canonical != ent.canonical]
        self._recent.clear()
        self._recent.append(ent)
        for e in existing[: self.max_recent - 1]:
            self._recent.append(e)

    def _extract_entities_from_text(self, greek_text: str) -> list[OnomasticonEntry]:
        found: list[OnomasticonEntry] = []
        seen: set[str] = set()
        for raw_w in greek_text.split():
            cw = _clean_word(raw_w)
            if not cw:
                continue
            # Require capitalization for proper names so lowercase common words
            # (e.g. θοάς 'swift' vs Θόας 'Thoas', ὕπνος 'sleep' vs Ὕπνος) never false-match.
            if not cw[0].isupper() and _strip_accents_lower(cw) not in _LOWERCASE_DIVINE_EPITHETS:
                continue
            ent = lookup_epic_entity(cw, prefer_person=True)
            if ent is not None and ent.canonical not in seen:
                seen.add(ent.canonical)
                found.append(ent)
        return found

    def _trim_preceding_greek(self, greek_text: str) -> str:
        if self.max_context_words <= 0 or not greek_text.strip():
            return ""
        clean = " ".join(unicodedata.normalize("NFC", greek_text).split())
        # Prefer the trailing 1-2 complete Greek sentences within max_context_words
        sents = [s.strip() for s in re.split(r"(?<=[.;?\u037e!·\u0387])\s+", clean) if s.strip()]
        if not sents:
            words = clean.split()
            return " ".join(words[-self.max_context_words :])
        chosen: list[str] = []
        total = 0
        for s in reversed(sents):
            wc = len(s.split())
            if chosen and total + wc > self.max_context_words:
                break
            chosen.append(s)
            total += wc
            if len(chosen) >= 2:
                break
        out = " ".join(reversed(chosen))
        words = out.split()
        if len(words) > self.max_context_words:
            out = "… " + " ".join(words[-self.max_context_words :])
        return out

    def snapshot(
        self,
        current_greek: str = "",
        *,
        speaker_hint: str | None = None,
    ) -> DiscourseSnapshot:
        """Return the discourse state to attach when prompting for ``current_greek``."""
        elliptical_note = ""
        mode = self.mode
        speaker = self.speaker
        addressee = self.addressee

        if speaker_hint:
            ent = lookup_epic_entity(speaker_hint, prefer_person=True)
            speaker = ent or OnomasticonEntry(canonical=speaker_hint, gender="M", role="")
            mode = "direct_speech"

        # Detect verbless elliptical 1st-person debt frame (e.g., Marcus Aurelius Book 1)
        if self.register in ("philosophy_oratory", "classical", "history_prose") and _ELLIPTICAL_PARA_RE.match(
            current_greek
        ):
            if not re.search(r"\b(?:ἔλαβον|ἔμαθον|ἐδιδάχθην)\b", current_greek):
                elliptical_note = "1st-person elliptical ('From [X], [I learned / received]...')"
                mode = "elliptical_1p"

        # Peek at current chunk for immediate speech-close or speech-intro update
        if self.register in ("epic_verse", "verse") and current_greek:
            head_clause = re.split(r"[.;?\u037e!·\u0387:]", current_greek, maxsplit=1)[0]
            if _is_speech_close_line(head_clause):
                mode = "narrative"
                speaker = None
                addressee = None
            elif _is_speech_intro_line(current_greek):
                # Strip trailing relative-clause genealogy (e.g. ", τὸν ἠΰκομος τέκε Λητώ")
                intro_clause = re.split(r"[:·\u0387]|,\s*(?:τὸν|τὴν|ὃν|ἣν|ὅς|ἥ)\b", current_greek, maxsplit=1)[0]
                intro_ents = [
                    e for e in self._extract_entities_from_text(intro_clause) if e.gender in ("M", "F")
                ]
                if intro_ents:
                    new_sp = intro_ents[-1]
                    if speaker and speaker.canonical != new_sp.canonical:
                        addressee = speaker
                    elif len(intro_ents) >= 2:
                        addressee = intro_ents[0]
                    speaker = new_sp
                    mode = "direct_speech"
            elif mode == "direct_speech" and not addressee:
                cur_ents = [e for e in self._extract_entities_from_text(current_greek) if e.gender in ("M", "F")]
                for e in cur_ents:
                    if speaker is None or e.canonical != speaker.canonical:
                        addressee = e
                        break

        return DiscourseSnapshot(
            mode=mode,
            speaker=speaker,
            addressee=addressee,
            recent_entities=tuple(self._recent),
            preceding_greek=self._prev_greek,
            elliptical_note=elliptical_note,
        )

    def advance(
        self,
        greek_text: str,
        *,
        speaker_hint: str | None = None,
    ) -> DiscourseSnapshot:
        """Get snapshot for ``greek_text``, then deterministically advance state for next chunk."""
        snap = self.snapshot(greek_text, speaker_hint=speaker_hint)
        clean = unicodedata.normalize("NFC", greek_text.strip())
        if not clean:
            return snap

        # 1. Record salient entities mentioned in this chunk
        ents = self._extract_entities_from_text(clean)
        person_ents = [e for e in ents if e.gender in ("M", "F")]
        for e in ents:
            self._record_entity(e)

        # 2. Update direct speech state machine (Epic / Drama)
        if speaker_hint:
            ent = lookup_epic_entity(speaker_hint, prefer_person=True)
            new_sp = ent or OnomasticonEntry(canonical=speaker_hint, gender="M", role="")
            if self.speaker and self.speaker.canonical != new_sp.canonical:
                self.addressee = self.speaker
            self.speaker = new_sp
            self.mode = "direct_speech"
        elif self.register in ("epic_verse", "verse"):
            clauses = [c.strip() for c in re.split(r"(?<=[.;?\u037e!·\u0387:])\s+", clean) if c.strip()]
            for cl in clauses:
                if _is_speech_close_line(cl):
                    self._last_speaker = self.speaker
                    self.mode = "narrative"
                    self.speaker = None
                    self.addressee = None
                if _is_speech_intro_line(cl):
                    cl_main = re.split(r",\s*(?:τὸν|τὴν|ὃν|ἣν|ὅς|ἥ)\b", cl, maxsplit=1)[0]
                    cl_people = [
                        e for e in self._extract_entities_from_text(cl_main) if e.gender in ("M", "F")
                    ]
                    prev_sp = self.speaker or self._last_speaker
                    if cl_people:
                        new_sp = cl_people[-1]
                        if len(cl_people) >= 2:
                            self.addressee = cl_people[0]
                        elif prev_sp and prev_sp.canonical != new_sp.canonical:
                            self.addressee = prev_sp
                        else:
                            for rec in self._recent:
                                if rec.gender in ("M", "F") and rec.canonical != new_sp.canonical:
                                    self.addressee = rec
                                    break
                        self.speaker = new_sp
                    elif self._recent:
                        for rec in self._recent:
                            if rec.gender in ("M", "F"):
                                self.speaker = rec
                                break
                        if self.speaker:
                            for rec in self._recent:
                                if rec.gender in ("M", "F") and rec.canonical != self.speaker.canonical:
                                    self.addressee = rec
                                    break
                    self.mode = "direct_speech"

            if self.mode == "direct_speech" and self.addressee is None:
                for raw_w in clean.split()[:12]:
                    fk = _strip_accents_lower(_clean_word(raw_w))
                    if fk in _VOCATIVE_ADDRESSEE_HINTS:
                        cname, cg = _VOCATIVE_ADDRESSEE_HINTS[fk]
                        if self.speaker is None or self.speaker.canonical != cname:
                            self.addressee = OnomasticonEntry(canonical=cname, gender=cg, role="")
                            break
                if self.addressee is None and person_ents:
                    for e in person_ents:
                        if self.speaker is None or e.canonical != self.speaker.canonical:
                            self.addressee = e
                            break

        # 3. Update bounded preceding Greek window (original Greek only — zero AI error cascade!)
        self._prev_greek = self._trim_preceding_greek(clean)
        return snap


# ---------------------------------------------------------------------------
# 5. Deterministic Post-Generation Verification Gate (Replaces --anti-archaic)
# ---------------------------------------------------------------------------

_LEAK_QA_RE = re.compile(
    r"(?:<\|channel>|<channel\|>|<think>|</think>|<end_of_turn>|<start_of_turn>|<\|turn>"
    r"|\bCase=[A-Z]|\bTense=[A-Z]|\bUPOS=|^\s*(?:English\s+)?Translation\s*:)",
    re.IGNORECASE,
)

# Explicit cardinal Greek numerals -> expected English surface regex + forbidden 10x distortion
_GREEK_NUMERALS: tuple[tuple[frozenset[str], str, str, str], ...] = (
    (
        frozenset({"εικοσι", "εικοσιν", "εεικοσι", "εεικοσιν"}),
        "20",
        r"\b(?:20|twenty)\b",
        r"\b(?:200|two hundred)\b",
    ),
    (frozenset({"εννεα", "εννημαρ"}), "9", r"\b(?:9|nine)\b", r"\b(?:90|ninety|900)\b"),
    (frozenset({"δωδεκα", "δυωδεκα", "δωδεκατη"}), "12", r"\b(?:12|twelve|twelfth)\b", r"\b(?:120|200)\b"),
    (frozenset({"πεντηκοντα"}), "50", r"\b(?:50|fifty)\b", r"\b(?:500|five hundred)\b"),
    (frozenset({"εκατον"}), "100", r"\b(?:100|hundred)\b", r"\b(?:1000|thousand)\b"),
    (frozenset({"χιλιοι", "χιλιων", "χιλια"}), "1000", r"\b(?:1,?000|thousand)\b", r"\b(?:100|hundred)\b"),
)

# Known high-impact mistranslation pairs: (folded Greek trigger, forbidden English regex, allowed Greek override)
_KNOWN_ENTITY_SWAPS: tuple[tuple[frozenset[str], str, frozenset[str], str], ...] = (
    (
        frozenset({"μενοιτιαδησ", "μενοιτιαδη", "μενοιτιαδην", "μενοιτιαδαο"}),
        r"\bMenelaus\b",
        frozenset({"μενελαοσ", "μενελαου", "μενελαω", "μενελαον", "μενελαοιο"}),
        "Menoetiades (Patroclus) swapped to Menelaus",
    ),
    (
        frozenset({"αιγαιων", "αιγαιωνα"}),
        r"\bAjax\b",
        frozenset({"αιασ", "αιαντοσ", "αιαντι", "αιαντα", "αιαν"}),
        "Aegaeon (Briareus) swapped to Ajax",
    ),
    (
        frozenset({"ουρηασ", "ουρευς", "ουρευσ", "ουρηεσ"}),
        r"\bmountains?\b",
        frozenset({"οροσ", "ορεοσ", "ορεα", "ορεων", "ουρεα", "ουρεσι", "ουρεσιν"}),
        "οὐρεύς (mule) mistranslated as mountain",
    ),
    (
        frozenset({"δευομενοσ", "δευομενον", "δευομενη", "εδευετο"}),
        r"\b(?:wetness|moist|drenched|soaked)\b",
        frozenset({"δευω", "δευε", "εδευσε"}),
        "Epic δεύομαι (lack) mistranslated as wet/moisten",
    ),
)


def _has_repeat_loop_qa(text: str, *, min_repeats: int = 4, max_k: int = 36) -> bool:
    words = text.split()
    n = len(words)
    if n < 2 * min_repeats:
        return False
    for k in range(2, min(max_k, n // min_repeats) + 1):
        streak = 0
        need = (min_repeats - 1) * k
        for i in range(k, n):
            if words[i] == words[i - k]:
                streak += 1
                if streak >= need:
                    seg = words[i - k + 1 : i + 1]
                    if not all(w in (".", "...", "…", "-", "—") for w in seg):
                        return True
            else:
                streak = 0
    return False


@dataclass(frozen=True, slots=True)
class TranslationQAReport:
    """Result of deterministic post-generation translation verification."""

    passed: bool
    flags: tuple[str, ...] = ()
    details: tuple[str, ...] = ()


def verify_translation_output(
    target_greek: str,
    english_output: str,
    *,
    preceding_greek: str = "",
    register: str = "epic_verse",
) -> TranslationQAReport:
    """Verify a generated translation deterministically without out-of-distribution retries.

    Checks prompt/template leaks, repetition loops, length & sentence-count conservation,
    explicit numeral fidelity, high-impact Homeric entity/homograph swaps, and context
    spillover from ``preceding_greek``.
    """
    flags: list[str] = []
    details: list[str] = []

    en = (english_output or "").strip()
    grc = (target_greek or "").strip()
    if not en:
        return TranslationQAReport(passed=False, flags=("empty_output",), details=("Empty translation",))

    # 1. Prompt/reasoning tag leak
    if _LEAK_QA_RE.search(en):
        flags.append("prompt_leak")
        details.append("Detected model template, reasoning tag, or raw UD feature leak")

    # 2. Repetition loop
    if _has_repeat_loop_qa(en):
        flags.append("repetition_loop")
        details.append("Detected consecutive n-gram repetition loop")

    # 3. Length & clause/sentence conservation (catches dropped lines and fabricated extra sentences)
    grc_words = [w for w in grc.split() if any(ch.isalpha() for ch in w)]
    en_words = [w for w in en.split() if any(ch.isalpha() for ch in w)]
    n_grc = len(grc_words)
    n_en = len(en_words)
    if n_grc >= 6:
        ratio = n_en / max(n_grc, 1)
        min_ratio = 0.62 if n_grc >= 20 else (0.50 if n_grc >= 12 else 0.35)
        max_ratio = 2.65 if n_grc >= 20 else (3.10 if n_grc >= 12 else 3.40)
        if ratio < min_ratio:
            flags.append("under_translation")
            details.append(f"English/Greek word ratio {ratio:.2f} < {min_ratio:.2f} ({n_en}/{n_grc})")
        elif ratio > max_ratio:
            flags.append("over_translation")
            details.append(f"English/Greek word ratio {ratio:.2f} > {max_ratio:.2f} ({n_en}/{n_grc})")

    # Count non-empty Greek strong clauses vs English sentences
    grc_clause_parts = [
        c for c in re.split(r"[.;?\u037e!·\u0387]+", grc) if any(ch.isalpha() for ch in c)
    ]
    grc_clauses = max(1, len(grc_clause_parts))
    en_sents = max(1, len([s for s in re.split(r"[.!?]+(?:\s+|$)", en) if len(s.split()) >= 3]))
    if n_grc <= 45 and (
        en_sents >= grc_clauses + 3 or (n_grc <= 14 and grc_clauses == 1 and en_sents >= 3)
    ):
        flags.append("extra_sentences")
        details.append(f"Generated {en_sents} English sentences for ~{grc_clauses} Greek clauses")

    # 4. Explicit cardinal numeral fidelity
    grc_folded_set = {_strip_accents_lower(_clean_word(w)) for w in grc_words}
    for triggers, label, expected_re, forbidden_re in _GREEK_NUMERALS:
        if grc_folded_set & triggers:
            if re.search(forbidden_re, en, re.IGNORECASE) and not re.search(expected_re, en, re.IGNORECASE):
                flags.append("numeral_mismatch")
                details.append(f"Greek numeral {label} distorted in English output")

    # 5. Known high-impact entity / homograph swaps
    if register in ("epic_verse", "verse"):
        for triggers, bad_en_re, allowed_grc, msg in _KNOWN_ENTITY_SWAPS:
            if (grc_folded_set & triggers) and not (grc_folded_set & allowed_grc):
                if re.search(bad_en_re, en, re.IGNORECASE):
                    flags.append("entity_or_homograph_swap")
                    details.append(msg)

    # 6. Context spillover: proper names present ONLY in preceding_greek and NOT in target_greek
    if preceding_greek.strip():
        prev_words = [w for w in preceding_greek.split() if any(ch.isalpha() for ch in w)]
        prev_ents = {
            e.canonical
            for w in prev_words
            if (e := lookup_epic_entity(w, prefer_person=True)) is not None
            and e.gender in ("M", "F")
        }
        tgt_ents = {
            e.canonical
            for w in grc_words
            if (e := lookup_epic_entity(w, prefer_person=True)) is not None
            and e.gender in ("M", "F")
        }
        # Only flag if an entity unique to preceding_greek (not in target_greek) appears
        # alongside extra sentences or over-length (>1.85x), because legitimate pronoun resolution
        # ("she" -> "Thetis") may properly name the recent subject once.
        spill_only = prev_ents - tgt_ents
        if spill_only and n_grc >= 12 and (n_en / max(n_grc, 1)) > 1.95:
            leaked = [
                name
                for name in sorted(spill_only)
                if re.search(rf"\b{re.escape(name.split(' / ')[0].split(' (')[0])}\b", en)
            ]
            if len(leaked) >= 2:
                flags.append("context_spillover")
                details.append(f"Multiple context-only entities ({', '.join(leaked)}) with over-length output")

    return TranslationQAReport(
        passed=len(flags) == 0,
        flags=tuple(flags),
        details=tuple(details),
    )
