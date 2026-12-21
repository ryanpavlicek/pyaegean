"""Parallel English translations for Greek works, New Testament, and Septuagint.

Supports four layers in strict priority order:
1. User-supplied ``custom_translation`` in the current browser session.
2. Corpus-supplied ``Document.translations`` (e.g. I.Sicily, Aphrodisias, IIP,
   IOSPE, Crete, IGCyr).
3. Cached open-licensed parallel translation bundles fetched on demand via
   ``aegean library install translations`` or ``aegean setup``:
   - ``nt-translations`` (World English Bible, Public Domain, 27 books / 7,948 verses)
   - ``lxx-translations`` (Updated Brenton Septuagint, Public Domain / CC0, 54 books / 27,650 verses)
   - ``classical-translations`` (Perseus Classical Greek English translations in
     indexed read-only SQLite, CC BY-SA 4.0, 584 works / 79,179 passages)
4. A small bundled offline fallback table for the 5 seed Greek excerpts and 4
   landmark Biblical passages (John 1:1–18, Philemon 1, Gen 1:1–5, Ps 22:1–6)
   so fresh-cache offline sessions work with zero network requests.
"""

from __future__ import annotations

import gzip
import json
import re
import sqlite3
import threading
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

__all__ = [
    "ParallelTranslation",
    "clear_translation_caches",
    "lookup_classical_translations",
    "lookup_doc_translation",
    "lookup_verse_translations",
    "translation_availability_hint",
]


@dataclass(frozen=True, slots=True)
class ParallelTranslation:
    """Attribution-carrying parallel English translation for a passage or ref map."""

    source: str
    license: str
    document_text: str = ""
    by_ref: dict[str, str] | None = None
    range_labels: dict[str, str] | None = None


# Bundled Greek sample documents (`aegean.load("greek")`).
_SAMPLE_TRANSLATIONS: dict[str, ParallelTranslation] = {
    "iliad-1.1": ParallelTranslation(
        source="A. T. Murray (Loeb 1924, rev. public domain)",
        license="Public Domain",
        document_text="Sing, goddess, the wrath of Achilles, son of Peleus.",
    ),
    "john-1.1": ParallelTranslation(
        source="World English Bible (WEB)",
        license="Public Domain",
        document_text="In the beginning was the Word, and the Word was with God, and the Word was God.",
    ),
    "heraclitus-panta-rhei": ParallelTranslation(
        source="Traditional philosophical rendering (Heraclitus / Plato Cratylus 402a)",
        license="Public Domain",
        document_text="Everything flows (all things are in flux).",
    ),
    "herodotus-1.1": ParallelTranslation(
        source="A. D. Godley (Loeb 1920, public domain)",
        license="Public Domain",
        document_text="This is the display of the inquiry of Herodotus of Halicarnassus.",
    ),
    "sappho-1.1": ParallelTranslation(
        source="H. T. Wharton / literal philological rendering",
        license="Public Domain",
        document_text="Ornate-throned, deathless Aphrodite, wile-weaving child of Zeus.",
    ),
}

# Landmark offline NT verses (World English Bible, Public Domain).
_NT_VERSE_TRANSLATIONS: dict[str, str] = {
    "John.1.1": "In the beginning was the Word, and the Word was with God, and the Word was God.",
    "John.1.2": "The same was in the beginning with God.",
    "John.1.3": "All things were made through him. Without him, nothing was made that has been made.",
    "John.1.4": "In him was life, and the life was the light of men.",
    "John.1.5": "The light shines in the darkness, and the darkness hasn't overcome it.",
    "John.1.6": "There came a man, sent from God, whose name was John.",
    "John.1.7": "The same came as a witness, that he might testify about the light, that all might believe through him.",
    "John.1.8": "He was not the light, but was sent that he might testify about the light.",
    "John.1.9": "The true light that enlightens everyone was coming into the world.",
    "John.1.10": "He was in the world, and the world was made through him, and the world didn't recognize him.",
    "John.1.11": "He came to his own, and those who were his own didn't receive him.",
    "John.1.12": "But as many as received him, to them he gave the right to become God's children, to those who believe in his name:",
    "John.1.13": "who were born, not of blood, nor of the will of the flesh, nor of the will of man, but of God.",
    "John.1.14": "The Word became flesh and lived among us. We saw his glory, such glory as of the only born Son of the Father, full of grace and truth.",
    "John.1.15": "John testified about him. He cried out, saying, 'This was he of whom I said, He who comes after me has surpassed me, for he was before me.'",
    "John.1.16": "From his fullness we all received grace upon grace.",
    "John.1.17": "For the law was given through Moses. Grace and truth were realized through Jesus Christ.",
    "John.1.18": "No one has seen God at any time. The only born Son, who is in the bosom of the Father, has declared him.",
    "Phlm.1.1": "Paul, a prisoner of Christ Jesus, and Timothy our brother, to Philemon, our beloved fellow worker,",
    "Phlm.1.2": "to the beloved Apphia, to Archippus our fellow soldier, and to the assembly in your house:",
    "Phlm.1.3": "Grace to you and peace from God our Father and the Lord Jesus Christ.",
    "Phlm.1.4": "I thank my God always, making mention of you in my prayers,",
    "Phlm.1.5": "hearing of your love and of the faith which you have toward the Lord Jesus and toward all the saints,",
    "Phlm.1.6": "that the fellowship of your faith may become effective in the knowledge of every good thing which is in us in Christ Jesus.",
    "Phlm.1.7": "For we have much joy and comfort in your love, because the hearts of the saints have been refreshed through you, brother.",
    "Phlm.1.8": "Therefore, though I have all boldness in Christ to command you that which is appropriate,",
    "Phlm.1.9": "yet for love's sake I rather appeal to you, being such a one as Paul, the aged, and also a prisoner of Jesus Christ.",
    "Phlm.1.10": "I appeal to you for my child, whom I have become the father of in my chains, Onesimus,",
    "Phlm.1.11": "who once was useless to you, but now is useful to you and to me.",
    "Phlm.1.12": "I am sending him back. Therefore receive him, that is, my own heart,",
    "Phlm.1.13": "whom I desired to keep with me, that on your behalf he might serve me in my chains for the Good News.",
    "Phlm.1.14": "But I was willing to do nothing without your consent, that your goodness would not be as of necessity, but of free will.",
    "Phlm.1.15": "For perhaps he was therefore separated from you for a while, that you would have him forever,",
    "Phlm.1.16": "no longer as a slave, but more than a slave, a beloved brother—especially to me, but how much rather to you, both in the flesh and in the Lord.",
    "Phlm.1.17": "If then you count me a partner, receive him as you would receive me.",
    "Phlm.1.18": "But if he has wronged you at all or owes you anything, put that to my account.",
    "Phlm.1.19": "I, Paul, write this with my own hand: I will repay it (not to mention to you that you owe to me even your own self besides).",
    "Phlm.1.20": "Yes, brother, let me have joy from you in the Lord. Refresh my heart in the Lord.",
    "Phlm.1.21": "Having confidence in your obedience, I write to you, knowing that you will do even beyond what I say.",
    "Phlm.1.22": "Also, prepare a guest room for me, for I hope that through your prayers I will be restored to you.",
    "Phlm.1.23": "Epaphras, my fellow prisoner in Christ Jesus, greets you,",
    "Phlm.1.24": "as do Mark, Aristarchus, Demas, and Luke, my fellow workers.",
    "Phlm.1.25": "The grace of our Lord Jesus Christ be with your spirit. Amen.",
}

# Landmark offline LXX verses (Sir Lancelot C. L. Brenton 1844 Septuagint translation, Public Domain).
_LXX_VERSE_TRANSLATIONS: dict[str, str] = {
    "Gen.1.1": "In the beginning God made the heaven and the earth.",
    "Gen.1.2": "But the earth was unsightly and unfurnished, and darkness was over the deep, and the Spirit of God moved over the water.",
    "Gen.1.3": "And God said, Let there be light, and there was light.",
    "Gen.1.4": "And God saw the light that it was good, and God divided between the light and the darkness.",
    "Gen.1.5": "And God called the light Day, and the darkness he called Night, and there was evening and there was morning, the first day.",
    "Ps.22.1": "A Psalm of David. The Lord tends me as a shepherd, and I shall want nothing.",
    "Ps.22.2": "In a place of green grass, there he has made me dwell: he has nourished me by the water of rest.",
    "Ps.22.3": "He has restored my soul: he has guided me into the paths of righteousness, for his name's sake.",
    "Ps.22.4": "Yea, even if I should walk in the midst of the shadow of death, I will not be afraid of evils: for thou art with me; thy rod and thy staff, these have comforted me.",
    "Ps.22.5": "Thou hast prepared a table before me in presence of them that afflict me: thou hast thoroughly anointed my head with oil; and thy cup cheers me like the best wine.",
    "Ps.22.6": "Surely thy mercy shall follow me all the days of my life: and my dwelling shall be in the house of the Lord for a very long time.",
}

_CACHE_LOCK = threading.RLock()
_JSON_CACHE: dict[str, tuple[tuple[str, int, int], tuple[str, str, dict[str, str]]]] = {}


def clear_translation_caches() -> None:
    """Clear in-memory cached Bible translation maps (e.g. after library install/remove)."""
    with _CACHE_LOCK:
        _JSON_CACHE.clear()


def _resolve_cache_dir(cdir: Path | None = None) -> Path:
    if cdir is not None:
        return Path(cdir)
    from ..data import cache_dir

    return cache_dir()


def _load_cached_json_verses(
    kind: str,
    filenames: tuple[str, ...],
    cdir: Path,
) -> tuple[str, str, dict[str, str]] | None:
    """Load a cached ``nt-translations`` or ``lxx-translations`` JSON.gz bundle safely."""
    target: Path | None = None
    for fname in filenames:
        cand = cdir / fname
        if cand.is_file():
            target = cand
            break
    if target is None:
        return None
    try:
        st = target.stat()
        sig = (str(target.resolve()), st.st_mtime_ns, st.st_size)
    except OSError:
        return None

    with _CACHE_LOCK:
        cached = _JSON_CACHE.get(kind)
        if cached is not None and cached[0] == sig:
            return cached[1]

    try:
        with gzip.open(target, "rt", encoding="utf-8") as fh:
            raw = json.load(fh)
        if not isinstance(raw, dict):
            return None
        verses = raw.get("verses")
        if not isinstance(verses, dict):
            return None
        clean_verses = {
            str(k): str(v)
            for k, v in verses.items()
            if isinstance(k, str) and isinstance(v, str) and v.strip()
        }
        source = str(raw.get("source") or "Open English Bible Translation")
        lic = str(raw.get("license") or "Public Domain")
        val = (source, lic, clean_verses)
    except Exception:
        return None

    with _CACHE_LOCK:
        _JSON_CACHE[kind] = (sig, val)
    return val


def _classical_sqlite_path(cdir: Path) -> Path | None:
    """Return path to cached ``classical-translations.sqlite`` if present on disk."""
    for rel in (
        Path("classical-translations") / "classical-translations.sqlite",
        Path("classical-translations-en") / "classical-translations.sqlite",
        Path("classical-translations.sqlite"),
    ):
        cand = cdir / rel
        if cand.is_file():
            return cand
    return None


def lookup_doc_translation(
    doc_id: str,
    existing: list[str] | tuple[str, ...] | None = None,
) -> ParallelTranslation | None:
    """Return a known parallel translation for ``doc_id`` or corpus-supplied translations."""
    if existing:
        cleaned = [str(t).strip() for t in existing if str(t).strip()]
        if cleaned:
            return ParallelTranslation(
                source="Corpus edition translation",
                license="See corpus provenance",
                document_text="\n\n".join(cleaned),
            )
    return _SAMPLE_TRANSLATIONS.get(doc_id)


def lookup_verse_translations(
    refs: Sequence[str],
    *,
    is_lxx: bool = False,
    cdir: Path | None = None,
) -> ParallelTranslation | None:
    """Return matching verse-keyed translations for NT or LXX references when available.

    Prefers the cached full ``nt-translations`` / ``lxx-translations`` bundle when
    installed, falling back to the bundled landmark verse table offline.
    """
    if not refs:
        return None
    root = _resolve_cache_dir(cdir)
    if is_lxx:
        loaded = _load_cached_json_verses(
            "lxx", ("lxx-translations", "lxx-translations-en.json.gz"), root
        )
        if loaded is not None:
            source, lic, table = loaded
            matched = {r: table[r] for r in refs if r in table}
            if matched:
                return ParallelTranslation(source=source, license=lic, by_ref=matched)
        matched = {r: _LXX_VERSE_TRANSLATIONS[r] for r in refs if r in _LXX_VERSE_TRANSLATIONS}
        if not matched:
            return None
        return ParallelTranslation(
            source="Brenton Septuagint Translation (1844)",
            license="Public Domain",
            by_ref=matched,
        )

    loaded = _load_cached_json_verses(
        "nt", ("nt-translations", "nt-translations-en.json.gz"), root
    )
    if loaded is not None:
        source, lic, table = loaded
        matched = {r: table[r] for r in refs if r in table}
        if matched:
            return ParallelTranslation(source=source, license=lic, by_ref=matched)
    matched = {r: _NT_VERSE_TRANSLATIONS[r] for r in refs if r in _NT_VERSE_TRANSLATIONS}
    if not matched:
        return None
    return ParallelTranslation(
        source="World English Bible (WEB)",
        license="Public Domain",
        by_ref=matched,
    )


_BOOK_LINE_RE = re.compile(r"^([A-Za-z0-9_]+)\.(\d+)[a-z]?$")
_SINGLE_LINE_RE = re.compile(r"^(\d+)[a-z]?$")


def _parse_book_line(ref: str) -> tuple[str, int] | None:
    s = (ref or "").strip()
    m = _BOOK_LINE_RE.match(s)
    if m:
        return (m.group(1), int(m.group(2)))
    m2 = _SINGLE_LINE_RE.match(s)
    if m2:
        return ("", int(m2.group(1)))
    return None


def _ref_candidates(ref: str) -> list[str]:
    """Generate exact and close normalization keys for classical prose/Stephanus refs."""
    s = (ref or "").strip()
    if not s:
        return []
    out = [s]
    # Herodotus proem: classical-greek-corpus uses `1.1.0`, Perseus XML uses `1.1.pr`
    if s.endswith(".0"):
        out.append(s[:-2] + ".pr")
    elif s.endswith(".pr"):
        out.append(s[:-3] + ".0")
    # Stephanus suffix fallback (e.g. `1.327a` -> `1.327` or `327a`)
    m_st = re.match(r"^([^.]+\.)?(\d+)([a-e])$", s)
    if m_st:
        prefix, num, letter = m_st.group(1) or "", m_st.group(2), m_st.group(3)
        out.append(f"{num}{letter}")
        out.append(f"{prefix}{num}")
    return list(dict.fromkeys(out))


def _dedupe_translator_names(raw: str) -> str:
    """Collapse Perseus XML alias duplicates such as ``Augustus Taber Murray, A. T. Murray``."""
    parts = [p.strip() for p in raw.split(",") if p.strip()]
    if len(parts) <= 1:
        return raw.strip()
    out: list[str] = []
    for name in parts:
        toks = [t.strip(".").lower() for t in name.split() if t.strip(".")]
        if not toks:
            continue
        surname = toks[-1]
        initials = "".join(t[0] for t in toks[:-1])
        replaced = False
        for i, prev in enumerate(out):
            ptoks = [t.strip(".").lower() for t in prev.split() if t.strip(".")]
            if not ptoks or ptoks[-1] != surname:
                continue
            p_init = "".join(t[0] for t in ptoks[:-1])
            if not initials or not p_init or initials == p_init:
                # Keep the fuller (longer) form of the same translator's name.
                if len(name) > len(prev):
                    out[i] = name
                replaced = True
                break
        if not replaced:
            out.append(name)
    return ", ".join(out)


def lookup_classical_translations(
    tlg_id: str,
    refs: Sequence[str],
    *,
    cdir: Path | None = None,
) -> ParallelTranslation | None:
    """Look up parallel English translations for a TLG work from cached SQLite.

    Opens ``classical-translations.sqlite`` read-only with bounded memory (<1 MB),
    supporting both exact section/Stephanus matching (Herodotus, Thucydides, Plato,
    Aristotle, Xenophon) and overlapping line-range matching (Homer *Iliad* &
    *Odyssey* 5-line milestones, Sophocles/Euripides cards).
    """
    tid = (tlg_id or "").strip().lower()
    if not tid or not refs:
        return None
    db_path = _classical_sqlite_path(_resolve_cache_dir(cdir))
    if db_path is None:
        return None

    con: sqlite3.Connection | None = None
    try:
        con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=5.0)
        con.execute("PRAGMA busy_timeout = 5000")
        work_row = con.execute(
            "SELECT title, translator, license, strategy FROM works WHERE tlg_id = ?",
            (tid,),
        ).fetchone()
        if work_row is None:
            return None
        _title, translator, lic, strategy = work_row
        clean_tr = _dedupe_translator_names(str(translator or ""))
        source = (
            f"{clean_tr} (Perseus Digital Library)"
            if clean_tr
            else "Perseus Digital Library"
        )

        # 1. Line-range / card works (Homer Iliad/Odyssey 5-line blocks, Tragedy cards):
        #    match every range overlapping the visible lines on this page and attach each
        #    English passage once to the first page ref inside [line_start, line_end].
        if strategy in ("ms_lines", "card"):
            parsed_refs: list[tuple[str, str, int]] = []
            by_book_bounds: dict[str, list[int]] = {}
            for r in refs:
                pl = _parse_book_line(r)
                if pl is not None:
                    bk, ln = pl
                    parsed_refs.append((r, bk, ln))
                    by_book_bounds.setdefault(bk, []).append(ln)
            if parsed_refs:
                by_ref: dict[str, str] = {}
                range_labels: dict[str, str] = {}
                used_seqs: set[int] = set()
                for bk, lines in by_book_bounds.items():
                    lo, hi = min(lines), max(lines)
                    rows = con.execute(
                        """
                        SELECT seq, ref, line_start, line_end, text
                        FROM passages
                        WHERE tlg_id = ? AND book = ?
                          AND line_start <= ? AND line_end >= ?
                        ORDER BY seq
                        """,
                        (tid, bk, hi, lo),
                    ).fetchall()
                    for seq, _pref, ls, le, txt in rows:
                        if seq in used_seqs or not txt:
                            continue
                        # Find first page ref in this book falling inside [ls, le].
                        anchor = next(
                            (r for r, rbk, rln in parsed_refs if rbk == bk and ls <= rln <= le),
                            None,
                        )
                        if anchor is not None and anchor not in by_ref:
                            used_seqs.add(seq)
                            by_ref[anchor] = txt
                            if le is not None and ls is not None and le > ls:
                                # Cap synthetic last-card overhang to visible max or clean label
                                lbl_end = min(le, hi) if (le - ls) > 100 and hi >= ls else le
                                label = (
                                    f"{bk}.{ls}–{lbl_end}" if bk else f"ll. {ls}–{lbl_end}"
                                )
                                range_labels[anchor] = label
                if by_ref:
                    doc_text = " ".join(by_ref[r] for r in refs if r in by_ref)
                    return ParallelTranslation(
                        source=source,
                        license=lic or "CC BY-SA 4.0",
                        document_text=doc_text,
                        by_ref=by_ref,
                        range_labels=range_labels or None,
                    )

        # 2. Exact / normalized prose & Stephanus section lookup.
        cand_to_orig: dict[str, list[str]] = {}
        for r in refs:
            for c in _ref_candidates(r):
                cand_to_orig.setdefault(c, []).append(r)

        if cand_to_orig:
            keys = list(cand_to_orig.keys())
            found_rows: dict[str, str] = {}
            # Chunk IN-clauses safely under SQLite's parameter limit.
            for i in range(0, len(keys), 400):
                chunk = keys[i : i + 400]
                placeholders = ",".join("?" for _ in chunk)
                for p_ref, p_txt in con.execute(
                    f"SELECT ref, text FROM passages WHERE tlg_id = ? AND ref IN ({placeholders})",
                    (tid, *chunk),
                ).fetchall():
                    if p_txt and p_ref not in found_rows:
                        found_rows[p_ref] = p_txt

            by_ref_exact: dict[str, str] = {}
            for r in refs:
                for c in _ref_candidates(r):
                    if c in found_rows:
                        by_ref_exact[r] = found_rows[c]
                        break
            if by_ref_exact:
                doc_text = " ".join(by_ref_exact[r] for r in refs if r in by_ref_exact)
                return ParallelTranslation(
                    source=source,
                    license=lic or "CC BY-SA 4.0",
                    document_text=doc_text,
                    by_ref=by_ref_exact,
                )

        # 2b. Substantiated leaf_div structured reference conversions (never applies to
        #     corrupted card extractions such as Bacchylides tlg0199.tlg001/002):
        #     (a) Single-unit verified alias: Hippocrates Jusjurandum ('oath' -> '1').
        #     (b) Unique rhetorical-section suffix (e.g. Andocides Intro.1..Conclusion.150 -> 1..150):
        #         only fires when ALL English refs in the work are `<Word>.<N>` with 100% unique <N>.
        #     (c) Verified parent-unit grouping (`1.1..1.116 -> 1`, `0.0.1..0.0.8 -> 0.0`,
        #         `1.1.1..1.1.6 -> 1.1`): attaches the parent English passage ONCE to the first
        #         visible ref in each parent unit with a range label; restricts Polybius
        #         (`tlg0543.tlg001`) strictly to Books 1–5 (Books 6–39 differ between Büttner-Wobst
        #         and Hultsch). Never matches non-numeric prefaces such as `intro`.
        if strategy == "leaf_div":
            # (a) Hippocrates Jusjurandum single-unit oath alias
            if tid == "tlg0627.tlg013" and any(r.strip().lower() == "oath" for r in refs):
                row_oath = con.execute(
                    "SELECT text FROM passages WHERE tlg_id = ? AND ref = '1' LIMIT 1",
                    (tid,),
                ).fetchone()
                if row_oath and row_oath[0]:
                    oath_key = next(r for r in refs if r.strip().lower() == "oath")
                    return ParallelTranslation(
                        source=source,
                        license=lic or "CC BY-SA 4.0",
                        document_text=str(row_oath[0]),
                        by_ref={oath_key: str(row_oath[0])},
                    )

            # (b) Rhetorical-section prefix match when requested refs are bare integers
            nonempty_refs = [r.strip() for r in refs if r.strip()]
            if nonempty_refs and all(r.isdigit() for r in nonempty_refs):
                all_en_refs = con.execute(
                    "SELECT ref, text FROM passages WHERE tlg_id = ?",
                    (tid,),
                ).fetchall()
                rhet_re = re.compile(r"^[A-Za-z][A-Za-z0-9_]*\.(\d+)$")
                num_to_text: dict[str, str] = {}
                rhet_valid = bool(all_en_refs)
                for p_ref, p_txt in all_en_refs:
                    m_rh = rhet_re.match(str(p_ref or "").strip())
                    if not m_rh:
                        rhet_valid = False
                        break
                    num_k = m_rh.group(1)
                    if num_k in num_to_text:
                        rhet_valid = False
                        break
                    num_to_text[num_k] = str(p_txt or "")
                if rhet_valid:
                    by_ref_rhet: dict[str, str] = {}
                    for r in refs:
                        rk = r.strip()
                        if rk in num_to_text and num_to_text[rk]:
                            by_ref_rhet[r] = num_to_text[rk]
                    if by_ref_rhet:
                        return ParallelTranslation(
                            source=source,
                            license=lic or "CC BY-SA 4.0",
                            document_text=" ".join(by_ref_rhet[r] for r in refs if r in by_ref_rhet),
                            by_ref=by_ref_rhet,
                        )

            # (c) Parent-unit grouping for dotted refs (`<unit>.<sub> -> <unit>` or `<b.c>.<sub> -> <b.c>`)
            parent_num_re = re.compile(r"^\d+(?:\.\d+)?$")
            polybius_books = frozenset({"1", "2", "3", "4", "5"})
            ref_to_parent: list[tuple[str, str]] = []
            parent_order: list[str] = []
            parent_members: dict[str, list[str]] = {}
            for r in refs:
                rs = r.strip()
                if "." not in rs:
                    continue
                parent = rs.rsplit(".", 1)[0]
                if not parent_num_re.match(parent):
                    continue
                if tid == "tlg0543.tlg001" and parent.split(".", 1)[0] not in polybius_books:
                    continue
                ref_to_parent.append((r, parent))
                if parent not in parent_members:
                    parent_order.append(parent)
                    parent_members[parent] = []
                parent_members[parent].append(r)

            if parent_order:
                parent_rows: dict[str, str] = {}
                for i in range(0, len(parent_order), 400):
                    chunk = parent_order[i : i + 400]
                    placeholders = ",".join("?" for _ in chunk)
                    for p_ref, p_txt in con.execute(
                        f"SELECT ref, text FROM passages WHERE tlg_id = ? AND ref IN ({placeholders})",
                        (tid, *chunk),
                    ).fetchall():
                        if p_txt and p_ref not in parent_rows:
                            parent_rows[p_ref] = str(p_txt)

                if parent_rows:
                    by_ref_grp: dict[str, str] = {}
                    range_labels_grp: dict[str, str] = {}
                    for parent in parent_order:
                        txt = parent_rows.get(parent)
                        if not txt:
                            continue
                        members = parent_members[parent]
                        anchor = members[0]
                        by_ref_grp[anchor] = txt
                        if len(members) > 1 and members[0] != members[-1]:
                            range_labels_grp[anchor] = f"{members[0]}–{members[-1]}"
                    if by_ref_grp:
                        return ParallelTranslation(
                            source=source,
                            license=lic or "CC BY-SA 4.0",
                            document_text=" ".join(by_ref_grp[r] for r in refs if r in by_ref_grp),
                            by_ref=by_ref_grp,
                            range_labels=range_labels_grp or None,
                        )

        # 3. Fallback: if a prose work has numbered single-level refs (e.g. `1`, `2`), try range lookup.
        parsed_fb = [(r, pl[0], pl[1]) for r in refs if (pl := _parse_book_line(r)) is not None]
        if parsed_fb:
            by_ref_fb: dict[str, str] = {}
            for r, bk, ln in parsed_fb:
                row = con.execute(
                    """
                    SELECT text FROM passages
                    WHERE tlg_id = ? AND book = ? AND line_start <= ? AND line_end >= ?
                    ORDER BY seq LIMIT 1
                    """,
                    (tid, bk, ln, ln),
                ).fetchone()
                if row and row[0]:
                    by_ref_fb[r] = row[0]
            if by_ref_fb:
                return ParallelTranslation(
                    source=source,
                    license=lic or "CC BY-SA 4.0",
                    document_text=" ".join(by_ref_fb[r] for r in refs if r in by_ref_fb),
                    by_ref=by_ref_fb,
                )
        return None
    except Exception:
        return None
    finally:
        if con is not None:
            try:
                con.close()
            except Exception:
                pass


def translation_availability_hint(
    *,
    is_nt: bool = False,
    is_lxx: bool = False,
    tlg_id: str = "",
    cdir: Path | None = None,
) -> dict[str, Any]:
    """Return actionable status when a passage has no loaded parallel translation."""
    root = _resolve_cache_dir(cdir)
    if is_nt:
        installed = _load_cached_json_verses(
            "nt", ("nt-translations", "nt-translations-en.json.gz"), root
        ) is not None
        if not installed:
            return {
                "downloadable_asset": "nt-translations",
                "downloadable_label": "Download NT English Translations (~318 KB, WEB Public Domain)",
                "installed": False,
                "reason": (
                    "Full New Testament parallel English (World English Bible, Public Domain) is not "
                    "downloaded yet. Download it below or paste a custom translation."
                ),
            }
        return {
            "downloadable_asset": "",
            "downloadable_label": "",
            "installed": True,
            "reason": "No matching NT English verse was found for these references.",
        }

    if is_lxx:
        installed = _load_cached_json_verses(
            "lxx", ("lxx-translations", "lxx-translations-en.json.gz"), root
        ) is not None
        if not installed:
            return {
                "downloadable_asset": "lxx-translations",
                "downloadable_label": "Download Septuagint English Translations (~1.2 MB, Brenton PD)",
                "installed": False,
                "reason": (
                    "Full Septuagint parallel English (Updated Brenton, Public Domain) is not "
                    "downloaded yet. Download it below or paste a custom translation."
                ),
            }
        return {
            "downloadable_asset": "",
            "downloadable_label": "",
            "installed": True,
            "reason": (
                "Brenton's Septuagint does not cover this book or section (such as Odes or "
                "Psalms of Solomon). Use + Custom Translation to attach your own."
            ),
        }

    tid = (tlg_id or "").strip().lower()
    if tid:
        db_path = _classical_sqlite_path(root)
        if db_path is None:
            return {
                "downloadable_asset": "classical-translations",
                "downloadable_label": "Download Classical English Translations (~22 MB, 584 Perseus works)",
                "installed": False,
                "reason": (
                    "The Perseus Classical English Translations bundle (584 works, CC BY-SA 4.0, "
                    "including Homer, Herodotus, Thucydides, Plato, Aristotle, and Tragedians) is "
                    "not downloaded yet. Download it below or paste a custom translation."
                ),
            }
        return {
            "downloadable_asset": "",
            "downloadable_label": "",
            "installed": True,
            "reason": (
                "No open-licensed Perseus English translation is available for this work yet. "
                "Use + Custom Translation to attach your own."
            ),
        }

    return {
        "downloadable_asset": "",
        "downloadable_label": "",
        "installed": False,
        "reason": (
            "No bundled parallel English translation is attached to this text. "
            "Use + Custom Translation to paste or compare an English rendering."
        ),
    }
