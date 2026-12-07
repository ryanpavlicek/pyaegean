"""Build SHA-256-verifiable open-licensed parallel English translation bundles.

Produces three compact, offline-ready release assets from primary open sources:

1. ``nt-translations-en.json.gz`` — World English Bible (WEB, Public Domain via
   ``BibleNLP/ebible`` ``eng-engwebp``), keyed to PyAegean's 27 NT book names
   (``Matt.1.1`` .. ``Rev.22.21``).
2. ``lxx-translations-en.json.gz`` — Updated Brenton English Septuagint
   (Sir Lancelot C. L. Brenton 1851; 2020 CC0 update by Adam Boyd via
   ``BibleNLP/ebible`` ``eng-englxxup``, retaining native LXX Psalm numbering,
   supplemented with Brenton's ``eng-eng_lxx2012`` Public Domain text for
   Nehemiah [Swete ``2Esdr`` 11–23] and Daniel).
3. ``classical-translations-en.tar.gz`` — Read-only indexed SQLite database
   (``classical-translations.sqlite``) extracted from ``PerseusDL/canonical-greekLit``
   English TEI XML editions that pass a strict fail-closed per-file
   ``<availability>`` open-license check (CC BY-SA 4.0 / CC BY 4.0 / CC0 / PD;
   zero NC, zero ND).

Pure Python standard library; zero third-party build dependencies.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import json
import re
import sqlite3
import tarfile
import unicodedata
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

# Tags stripped completely when extracting English TEI prose/verse.
_SKIP_TAGS: frozenset[str] = frozenset({
    "note",
    "bibl",
    "head",
    "speaker",
    "stage",
    "del",
    "desc",
    "reg",
    "figDesc",
    "figure",
    "fw",
    "pb",
    "castList",
    "argument",
    "trailer",
})

_NON_OPEN_HINT_RE = re.compile(
    r"(?:reprinted\s+under|author['’]s\s+reuse|permission\s+required|all\s+rights\s+reserved|"
    r"\bnc\b|by-nc|by-nd|non[- ]?commercial|no[- ]?derivatives?)",
    re.I,
)
_WS_RE = re.compile(r"\s+")
_BRACKET_TERM_RE = re.compile(r"\s*\[[^\]]{1,40}\]\s*")

# USFM 3-letter NT codes -> PyAegean canonical NT book names (27 books).
_USFM_TO_NT: dict[str, str] = {
    "MAT": "Matt",
    "MRK": "Mark",
    "LUK": "Luke",
    "JHN": "John",
    "ACT": "Acts",
    "ROM": "Rom",
    "1CO": "1Cor",
    "2CO": "2Cor",
    "GAL": "Gal",
    "EPH": "Eph",
    "PHP": "Phil",
    "COL": "Col",
    "1TH": "1Thess",
    "2TH": "2Thess",
    "1TI": "1Tim",
    "2TI": "2Tim",
    "TIT": "Titus",
    "PHM": "Phlm",
    "HEB": "Heb",
    "JAS": "Jas",
    "1PE": "1Pet",
    "2PE": "2Pet",
    "1JN": "1John",
    "2JN": "2John",
    "3JN": "3John",
    "JUD": "Jude",
    "REV": "Rev",
}

# USFM 3-letter codes -> PyAegean canonical Swete LXX book names.
_USFM_TO_LXX_PRIMARY: dict[str, str | tuple[str, ...]] = {
    "GEN": "Gen",
    "EXO": "Exod",
    "LEV": "Lev",
    "NUM": "Num",
    "DEU": "Deut",
    "JOS": "Josh",
    "JDG": "Judg",
    "RUT": "Ruth",
    "1SA": "1Kgdms",
    "2SA": "2Kgdms",
    "1KI": "3Kgdms",
    "2KI": "4Kgdms",
    "1CH": "1Chr",
    "2CH": "2Chr",
    "1ES": "1Esdr",
    "EZR": "2Esdr",
    "ESG": "Esth",
    "JDT": "Jdt",
    "TOB": "Tob",
    "1MA": "1Macc",
    "2MA": "2Macc",
    "3MA": "3Macc",
    "4MA": "4Macc",
    "PSA": "Ps",
    "PRO": "Prov",
    "ECC": "Eccl",
    "SNG": "Song",
    "JOB": "Job",
    "WIS": "Wis",
    "SIR": "Sir",
    "HOS": "Hos",
    "AMO": "Amos",
    "MIC": "Mic",
    "JOL": "Joel",
    "OBA": "Obad",
    "JON": "Jonah",
    "NAM": "Nah",
    "HAB": "Hab",
    "ZEP": "Zeph",
    "HAG": "Hag",
    "ZEC": "Zech",
    "MAL": "Mal",
    "ISA": "Isa",
    "JER": "Jer",
    "BAR": "Bar",
    "LAM": "Lam",
    "LJE": "EpJer",
    "EZK": "Ezek",
    "SUS": ("Sus-Th", "Sus-OG"),
    "BEL": ("Bel-Th", "Bel-OG"),
}


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _write_deterministic_gzip_json(obj: Any, out_path: Path) -> tuple[int, str]:
    payload = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("wb") as raw_fh:
        with gzip.GzipFile(filename="", mode="wb", fileobj=raw_fh, compresslevel=9, mtime=0) as gz:
            gz.write(payload)
    return out_path.stat().st_size, _sha256_file(out_path)


def _local_tag(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _clean_en(text: str) -> str:
    t = unicodedata.normalize("NFC", text)
    t = _BRACKET_TERM_RE.sub(" ", t)
    t = _WS_RE.sub(" ", t).strip()
    t = re.sub(r"\s+([,.;:!?·])", r"\1", t)
    return t


def _collect_text(el: ET.Element, *, stop_at_textpart_div: bool = False) -> str:
    lt = _local_tag(el.tag)
    if lt in _SKIP_TAGS:
        return ""
    parts: list[str] = []
    if el.text:
        parts.append(el.text)
    for child in el:
        clt = _local_tag(child.tag)
        if stop_at_textpart_div and clt == "div" and child.attrib.get("type") == "textpart":
            if child.tail:
                parts.append(child.tail)
            continue
        if clt in _SKIP_TAGS:
            if child.tail:
                parts.append(child.tail)
            continue
        if clt in ("l", "p", "ab", "seg", "lb", "sp"):
            parts.append(" ")
        parts.append(_collect_text(child, stop_at_textpart_div=stop_at_textpart_div))
        if clt in ("l", "p", "ab", "sp"):
            parts.append(" ")
        if child.tail:
            parts.append(child.tail)
    return "".join(parts)


def extract_verified_xml_license(xml_path: Path) -> str | None:
    """Fail-closed primary-source XML ``<availability>`` license check."""
    raw = xml_path.read_text(encoding="utf-8", errors="replace")[:16000]
    m = re.search(r"<availability\b[^>]*>(.*?)</availability>", raw, re.S | re.I)
    if not m:
        return None
    blk = m.group(1)
    txt = _WS_RE.sub(" ", re.sub(r"<[^>]+>", " ", blk)).strip()
    if _NON_OPEN_HINT_RE.search(blk) or _NON_OPEN_HINT_RE.search(txt):
        return None
    urls = [u.lower() for u in re.findall(r'target=["\']([^"\']+)["\']', blk)]
    if any("creativecommons.org/licenses/by-sa/4.0" in u for u in urls):
        return "CC BY-SA 4.0"
    if any("creativecommons.org/licenses/by-sa/3.0" in u for u in urls):
        return "CC BY-SA 3.0"
    if any("creativecommons.org/licenses/by/4.0" in u for u in urls):
        return "CC BY 4.0"
    if any("creativecommons.org/publicdomain/zero" in u for u in urls):
        return "CC0-1.0"
    if "public domain" in txt.lower() and not _NON_OPEN_HINT_RE.search(txt):
        return "Public Domain"
    return None


def _extract_header_meta(root: ET.Element) -> tuple[str, str]:
    """Extract ``(title, translator)`` from a TEI ``<teiHeader>``."""
    title = ""
    ed_translators: list[str] = []
    resp_translators: list[str] = []
    header = None
    for el in root.iter():
        if _local_tag(el.tag) == "teiHeader":
            header = el
            break
    if header is None:
        return "", ""

    for el in header.iter():
        lt = _local_tag(el.tag)
        if lt == "title" and not title:
            t = _clean_en("".join(el.itertext()))
            if t and "machine readable" not in t.lower():
                title = t
        elif lt == "editor" and (el.attrib.get("role") or "").lower() == "translator":
            name = _clean_en("".join(el.itertext()))
            if name and name not in ed_translators:
                ed_translators.append(name)
        elif lt == "respStmt":
            resp_txt = " ".join(
                _clean_en("".join(ch.itertext())).lower()
                for ch in el
                if _local_tag(ch.tag) == "resp"
            )
            if "translat" in resp_txt:
                for ch in el:
                    if _local_tag(ch.tag) in ("name", "persName"):
                        name = _clean_en("".join(ch.itertext()))
                        if name and name not in resp_translators:
                            resp_translators.append(name)
    translators = ed_translators or resp_translators
    return title[:180], ", ".join(translators[:3])[:180]


def _select_best_translation(eng_files: list[Path]) -> Path:
    def _rank(p: Path) -> tuple[int, str]:
        name = p.name.lower()
        if "perseus-eng2" in name:
            return (0, name)
        if "perseus-eng3" in name:
            return (1, name)
        if "perseus-eng1" in name:
            return (2, name)
        if "1st1k-eng1" in name:
            return (3, name)
        if "perseus-eng4" in name:
            return (4, name)
        return (5, name)

    return sorted(eng_files, key=_rank)[0]


def _parse_int_prefix(val: str) -> int | None:
    m = re.match(r"^\s*(\d+)", str(val or ""))
    return int(m.group(1)) if m else None


def _extract_work_passages(
    xml_path: Path,
) -> tuple[str, str, str, list[tuple[str, str, int | None, int | None, str]]]:
    """Extract ``(title, translator, strategy, rows)`` from one Perseus English XML.

    Each row is ``(ref, book, line_start, line_end, text)``.
    """
    tree = ET.parse(xml_path)
    root = tree.getroot()
    title, translator = _extract_header_meta(root)

    body = None
    for el in root.iter():
        if _local_tag(el.tag) == "body":
            body = el
            break
    if body is None:
        return title, translator, "empty", []

    leaf_divs: list[tuple[str, str]] = []
    cards: list[tuple[str, str]] = []

    def _walk_divs(el: ET.Element, path: tuple[str, ...]) -> None:
        child_tp_divs = [
            ch for ch in el if _local_tag(ch.tag) == "div" and ch.attrib.get("type") == "textpart"
        ]
        if _local_tag(el.tag) == "div" and el.attrib.get("type") == "textpart":
            st = (el.attrib.get("subtype") or "").lower()
            n_val = (el.attrib.get("n") or "").strip()
            if st == "card" and n_val:
                prefix = ".".join(path[:-1]) if len(path) > 1 else ""
                ckey = f"{prefix}:{n_val}" if prefix else n_val
                txt = _clean_en(_collect_text(el))
                if txt:
                    cards.append((ckey, txt))
                return
        if not child_tp_divs:
            if path:
                txt = _clean_en(_collect_text(el))
                if txt:
                    leaf_divs.append((".".join(path), txt))
            return
        for ch in child_tp_divs:
            n_val = (ch.attrib.get("n") or "").strip()
            next_path = (*path, n_val) if n_val else path
            _walk_divs(ch, next_path)

    for td in body:
        if _local_tag(td.tag) == "div":
            _walk_divs(td, ())

    def _extract_milestones(unit_name: str, *, include_book: bool) -> list[tuple[str, str]]:
        buckets: dict[str, list[str]] = {}
        order: list[str] = []
        cur_book = ""
        cur_key = ""

        def _rec(node: ET.Element) -> None:
            nonlocal cur_book, cur_key
            lt = _local_tag(node.tag)
            if lt in _SKIP_TAGS:
                return
            if lt == "div" and node.attrib.get("type") == "textpart":
                st = (node.attrib.get("subtype") or "").lower()
                if st == "book" and node.attrib.get("n"):
                    cur_book = node.attrib["n"].strip()
                    cur_key = ""
                elif st == "card" and unit_name == "card" and node.attrib.get("n"):
                    cn = node.attrib["n"].strip()
                    cur_key = f"{cur_book}:{cn}" if (include_book and cur_book) else cn
                    if cur_key not in buckets:
                        buckets[cur_key] = []
                        order.append(cur_key)
            elif lt == "milestone" and (node.attrib.get("unit") or "").lower() == unit_name:
                mn = (node.attrib.get("n") or "").strip()
                if mn:
                    cur_key = f"{cur_book}:{mn}" if (include_book and cur_book) else mn
                    if cur_key not in buckets:
                        buckets[cur_key] = []
                        order.append(cur_key)
                return

            if cur_key and node.text:
                buckets[cur_key].append(node.text)
            for ch in node:
                clt = _local_tag(ch.tag)
                if clt in _SKIP_TAGS:
                    if cur_key and ch.tail:
                        buckets[cur_key].append(ch.tail)
                    continue
                if cur_key and clt in ("l", "p", "ab", "seg", "lb", "sp"):
                    buckets[cur_key].append(" ")
                _rec(ch)
                if cur_key and clt in ("l", "p", "ab", "sp"):
                    buckets[cur_key].append(" ")
                if cur_key and ch.tail:
                    buckets[cur_key].append(ch.tail)

        _rec(body)
        out: list[tuple[str, str]] = []
        for k in order:
            txt = _clean_en("".join(buckets[k]))
            if txt:
                out.append((k, txt))
        return out

    ms_lines = _extract_milestones("line", include_book=True)
    ms_cards = _extract_milestones("card", include_book=True)
    if len(ms_cards) > len(cards):
        cards = ms_cards
    stephanus = _extract_milestones("section", include_book=True)

    # Choose the cleanest ref strategy per work:
    # 1. Verse works with dense line milestones (Homer Iliad/Odyssey: 3,140 / 2,433 5-line chunks).
    # 2. Verse / drama works with card milestones (Tragedy, Comedy, Hesiod, Lyric).
    # 3. Prose works with fine leaf_div sections (Herodotus 1.1.1, Thucydides 1.1.1, Plato 1.327,
    #    Aristotle 1.1.1, Xenophon 1.1.1) — also indexing Stephanus sub-sections where available.
    rows: list[tuple[str, str, int | None, int | None, str]] = []

    def _rows_from_line_ranges(
        items: list[tuple[str, str]],
    ) -> list[tuple[str, str, int | None, int | None, str]]:
        by_book: dict[str, list[tuple[int, str]]] = defaultdict(list)
        book_order: list[str] = []
        for raw_key, txt in items:
            if ":" in raw_key:
                bk, ln_str = raw_key.split(":", 1)
            else:
                bk, ln_str = "", raw_key
            ln = _parse_int_prefix(ln_str)
            if ln is None:
                continue
            if bk not in by_book:
                book_order.append(bk)
            by_book[bk].append((ln, txt))
        out_rows: list[tuple[str, str, int | None, int | None, str]] = []
        for bk in book_order:
            seq = by_book[bk]
            # Merge duplicate starts while preserving order.
            dedup: list[tuple[int, str]] = []
            for ln, txt in seq:
                if dedup and dedup[-1][0] == ln:
                    dedup[-1] = (ln, f"{dedup[-1][1]} {txt}".strip())
                else:
                    dedup.append((ln, txt))
            for idx, (ln_start, txt) in enumerate(dedup):
                if idx + 1 < len(dedup) and dedup[idx + 1][0] > ln_start:
                    ln_end = dedup[idx + 1][0] - 1
                else:
                    ln_end = ln_start + 150
                ref = f"{bk}.{ln_start}" if bk else str(ln_start)
                out_rows.append((ref, bk, ln_start, ln_end, txt))
        return out_rows

    if len(ms_lines) >= 200 and len(leaf_divs) < 100:
        return title, translator, "ms_lines", _rows_from_line_ranges(ms_lines)

    if len(cards) >= 5 and len(leaf_divs) < max(20, len(cards)):
        return title, translator, "card", _rows_from_line_ranges(cards)

    if leaf_divs:
        seen_refs: set[str] = set()
        for key, txt in leaf_divs:
            if key in seen_refs:
                continue
            seen_refs.add(key)
            parts = key.split(".")
            bk = parts[0] if len(parts) >= 2 else ""
            ln = _parse_int_prefix(parts[-1])
            rows.append((key, bk, ln, ln, txt))
        # Also include Stephanus fine refs (e.g. 1.327a and 327a) for Plato/Plutarch when distinct.
        if stephanus and any(re.search(r"\d+[a-e]$", k) for k, _ in stephanus[:20]):
            for raw_k, txt in stephanus:
                if ":" in raw_k:
                    bk, sec = raw_k.split(":", 1)
                    ref = f"{bk}.{sec}"
                else:
                    bk, sec = "", raw_k
                    ref = sec
                if ref not in seen_refs:
                    seen_refs.add(ref)
                    rows.append((ref, bk, _parse_int_prefix(sec), _parse_int_prefix(sec), txt))
        return title, translator, "leaf_div", rows

    if cards:
        return title, translator, "card", _rows_from_line_ranges(cards)

    if ms_lines:
        return title, translator, "ms_lines", _rows_from_line_ranges(ms_lines)

    if stephanus:
        for raw_k, txt in stephanus:
            if ":" in raw_k:
                bk, sec = raw_k.split(":", 1)
                ref = f"{bk}.{sec}"
            else:
                bk, sec = "", raw_k
                ref = sec
            rows.append((ref, bk, _parse_int_prefix(sec), _parse_int_prefix(sec), txt))
        return title, translator, "stephanus", rows

    return title, translator, "empty", []


def build_nt_translations(vref_path: Path, webp_path: Path, out_path: Path) -> dict[str, Any]:
    vrefs = vref_path.read_text(encoding="utf-8").splitlines()
    lines = webp_path.read_text(encoding="utf-8").splitlines()
    if len(vrefs) != len(lines):
        raise RuntimeError(f"Line count mismatch: vref={len(vrefs)} webp={len(lines)}")

    verses: dict[str, str] = {}
    book_counts: Counter[str] = Counter()
    for vref, text in zip(vrefs, lines):
        t = _clean_en(text)
        if not t or " " not in vref:
            continue
        bcode, cv = vref.split(" ", 1)
        nt_book = _USFM_TO_NT.get(bcode)
        if nt_book is None or ":" not in cv:
            continue
        ch, vs = cv.split(":", 1)
        key = f"{nt_book}.{ch}.{vs}"
        verses[key] = t
        book_counts[nt_book] += 1

    missing_books = sorted(set(_USFM_TO_NT.values()) - set(book_counts))
    if missing_books:
        raise RuntimeError(f"Missing NT books in WEB: {missing_books}")
    assert "In the beginning was the Word" in verses["John.1.1"], verses.get("John.1.1")
    assert "genealogy of Jesus Christ" in verses["Matt.1.1"], verses.get("Matt.1.1")

    payload = {
        "schema_version": 1,
        "id": "nt-translations",
        "source": "World English Bible (WEB)",
        "license": "Public Domain",
        "upstream": "https://github.com/BibleNLP/ebible (eng-engwebp)",
        "books": len(book_counts),
        "verse_count": len(verses),
        "verses": verses,
    }
    size, sha = _write_deterministic_gzip_json(payload, out_path)
    return {
        "file": out_path.name,
        "size": size,
        "sha256": sha,
        "books": len(book_counts),
        "verses": len(verses),
    }


def build_lxx_translations(
    vref_path: Path,
    lxxup_path: Path,
    lxx2012_path: Path,
    out_path: Path,
) -> dict[str, Any]:
    vrefs = vref_path.read_text(encoding="utf-8").splitlines()
    up_lines = lxxup_path.read_text(encoding="utf-8").splitlines()
    alt_lines = lxx2012_path.read_text(encoding="utf-8").splitlines()
    if not (len(vrefs) == len(up_lines) == len(alt_lines)):
        raise RuntimeError("Line count mismatch across vref/lxxup/lxx2012")

    verses: dict[str, str] = {}
    book_counts: Counter[str] = Counter()

    # Pass 1: Primary Updated Brenton (preserves native LXX Psalm numbering: Ps 22 = Shepherd).
    for vref, text in zip(vrefs, up_lines):
        t = _clean_en(text)
        if not t or " " not in vref:
            continue
        bcode, cv = vref.split(" ", 1)
        mapped = _USFM_TO_LXX_PRIMARY.get(bcode)
        if mapped is None or ":" not in cv:
            continue
        ch, vs = cv.split(":", 1)
        targets = (mapped,) if isinstance(mapped, str) else mapped
        for lxx_book in targets:
            key = f"{lxx_book}.{ch}.{vs}"
            verses[key] = t
            book_counts[lxx_book] += 1

    # Pass 2: Supplement Nehemiah (Swete 2Esdr 11..23) and Daniel (Dan-Th / Dan-OG) from
    # Brenton's Public Domain LXX2012 update.
    for vref, text in zip(vrefs, alt_lines):
        t = _clean_en(text)
        if not t or " " not in vref:
            continue
        bcode, cv = vref.split(" ", 1)
        if ":" not in cv:
            continue
        ch_str, vs = cv.split(":", 1)
        if bcode == "NEH" and ch_str.isdigit():
            swete_ch = int(ch_str) + 10
            key = f"2Esdr.{swete_ch}.{vs}"
            if key not in verses:
                verses[key] = t
                book_counts["2Esdr"] += 1
        elif bcode == "DAN":
            for lxx_book in ("Dan-Th", "Dan-OG"):
                key = f"{lxx_book}.{ch_str}.{vs}"
                if key not in verses:
                    verses[key] = t
                    book_counts[lxx_book] += 1

    # Hard scholarly alignment assertions (verify LXX Psalm numbering & Nehemiah shift).
    assert "shepherd" in verses["Ps.22.1"].lower(), f"Ps.22.1 mismatch: {verses.get('Ps.22.1')!r}"
    assert "neemias" in verses["2Esdr.11.1"].lower(), f"2Esdr.11.1 mismatch: {verses.get('2Esdr.11.1')!r}"
    assert "beginning god made" in verses["Gen.1.1"].lower(), verses.get("Gen.1.1")
    assert "Dan-Th.1.1" in verses

    payload = {
        "schema_version": 1,
        "id": "lxx-translations",
        "source": "Brenton English Septuagint (1851; Updated CC0 / LXX2012 Public Domain)",
        "license": "Public Domain / CC0-1.0",
        "upstream": "https://github.com/BibleNLP/ebible (eng-englxxup + eng-eng_lxx2012)",
        "books": len(book_counts),
        "verse_count": len(verses),
        "verses": verses,
    }
    size, sha = _write_deterministic_gzip_json(payload, out_path)
    return {
        "file": out_path.name,
        "size": size,
        "sha256": sha,
        "books": len(book_counts),
        "verses": len(verses),
    }


def build_classical_translations(
    perseus_root: Path,
    out_tar_gz: Path,
) -> dict[str, Any]:
    data_root = perseus_root / "data"
    if not data_root.is_dir():
        raise FileNotFoundError(f"Expected Perseus data dir at {data_root}")

    work_files: dict[str, list[tuple[Path, str]]] = defaultdict(list)
    rejected_license = 0
    for xml_path in sorted(data_root.glob("tlg*/tlg*/*eng*.xml")):
        tlg_author = xml_path.parent.parent.name
        tlg_work = xml_path.parent.name
        tlg_id = f"{tlg_author}.{tlg_work}".lower()
        # Skip NT (tlg0031) and LXX (tlg0527) — covered by dedicated WEB / Brenton packs.
        if tlg_author.lower() in ("tlg0031", "tlg0527"):
            continue
        lic = extract_verified_xml_license(xml_path)
        if not lic:
            rejected_license += 1
            continue
        work_files[tlg_id].append((xml_path, lic))

    db_path = out_tar_gz.parent / "classical-translations.sqlite"
    if db_path.exists():
        db_path.unlink()

    con = sqlite3.connect(str(db_path))
    con.execute("PRAGMA page_size = 4096")
    con.execute("PRAGMA journal_mode = DELETE")
    con.execute(
        """
        CREATE TABLE meta (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        )
        """
    )
    con.execute(
        """
        CREATE TABLE works (
            tlg_id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            translator TEXT NOT NULL,
            license TEXT NOT NULL,
            source_file TEXT NOT NULL,
            strategy TEXT NOT NULL,
            passage_count INTEGER NOT NULL
        )
        """
    )
    con.execute(
        """
        CREATE TABLE passages (
            tlg_id TEXT NOT NULL,
            ref TEXT NOT NULL,
            book TEXT NOT NULL,
            line_start INTEGER,
            line_end INTEGER,
            seq INTEGER NOT NULL,
            text TEXT NOT NULL
        )
        """
    )

    works_added = 0
    passages_added = 0
    parse_errors = 0
    strategy_counts: Counter[str] = Counter()
    license_counts: Counter[str] = Counter()

    for tlg_id in sorted(work_files):
        candidates = work_files[tlg_id]
        lic_by_path = {p: lic for p, lic in candidates}
        best_path = _select_best_translation([p for p, _ in candidates])
        lic = lic_by_path[best_path]
        try:
            title, translator, strategy, rows = _extract_work_passages(best_path)
        except Exception:
            parse_errors += 1
            continue
        if not rows:
            continue
        con.execute(
            "INSERT INTO works VALUES (?, ?, ?, ?, ?, ?, ?)",
            (tlg_id, title, translator, lic, best_path.name, strategy, len(rows)),
        )
        con.executemany(
            "INSERT INTO passages VALUES (?, ?, ?, ?, ?, ?, ?)",
            [
                (tlg_id, ref, book, ls, le, seq, txt)
                for seq, (ref, book, ls, le, txt) in enumerate(rows, start=1)
            ],
        )
        works_added += 1
        passages_added += len(rows)
        strategy_counts[strategy] += 1
        license_counts[lic] += 1

    con.execute("CREATE INDEX idx_passages_tlg_ref ON passages(tlg_id, ref)")
    con.execute("CREATE INDEX idx_passages_tlg_book_range ON passages(tlg_id, book, line_start, line_end)")
    con.executemany(
        "INSERT INTO meta VALUES (?, ?)",
        [
            ("schema_version", "1"),
            ("id", "classical-translations"),
            ("source", "Perseus Digital Library (PerseusDL/canonical-greekLit)"),
            ("license", "CC BY-SA 4.0"),
            ("works", str(works_added)),
            ("passages", str(passages_added)),
        ],
    )
    con.commit()
    con.execute("VACUUM")
    con.close()

    # Verify landmark works exist in the built SQLite database.
    vcon = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    for landmark in ("tlg0012.tlg001", "tlg0012.tlg002", "tlg0016.tlg001", "tlg0003.tlg001", "tlg0059.tlg030"):
        row = vcon.execute("SELECT title, translator, strategy, passage_count FROM works WHERE tlg_id = ?", (landmark,)).fetchone()
        if row is None or row[3] == 0:
            raise RuntimeError(f"Missing landmark work {landmark} in classical-translations.sqlite")
    iliad_1_1 = vcon.execute(
        "SELECT text FROM passages WHERE tlg_id = 'tlg0012.tlg001' AND ref = '1.1'"
    ).fetchone()
    vcon.close()
    assert iliad_1_1 and "achilles" in iliad_1_1[0].lower(), iliad_1_1

    # Pack deterministically into classical-translations-en.tar.gz.
    out_tar_gz.parent.mkdir(parents=True, exist_ok=True)
    db_bytes = db_path.read_bytes()
    with out_tar_gz.open("wb") as raw_fh:
        with gzip.GzipFile(filename="", mode="wb", fileobj=raw_fh, compresslevel=9, mtime=0) as gz:
            with tarfile.open(fileobj=gz, mode="w", format=tarfile.PAX_FORMAT) as tf:
                ti = tarfile.TarInfo(name="classical-translations.sqlite")
                ti.size = len(db_bytes)
                ti.mtime = 0
                ti.uid = 0
                ti.gid = 0
                ti.uname = ""
                ti.gname = ""
                ti.mode = 0o644
                tf.addfile(ti, io.BytesIO(db_bytes))

    return {
        "file": out_tar_gz.name,
        "size": out_tar_gz.stat().st_size,
        "sqlite_bytes": len(db_bytes),
        "sha256": _sha256_file(out_tar_gz),
        "works": works_added,
        "passages": passages_added,
        "rejected_license": rejected_license,
        "parse_errors": parse_errors,
        "strategies": dict(strategy_counts),
        "licenses": dict(license_counts),
    }


EBIBLE_COMMIT = "2bde52b4c2cfd7056cf4ed07c48969647df79744"
PERSEUS_COMMIT = "cc8a039fd0cecbf2d03738b8bf013f0335595303"


def _download_sources(work_dir: Path) -> tuple[Path, Path]:
    """Fetch pinned BibleNLP/ebible and PerseusDL/canonical-greekLit English files."""
    import subprocess
    import urllib.request

    bible_dir = work_dir / "bible"
    perseus_dir = work_dir / "perseus"
    bible_dir.mkdir(parents=True, exist_ok=True)
    perseus_dir.mkdir(parents=True, exist_ok=True)

    ebible_files = {
        "vref.txt": f"https://raw.githubusercontent.com/BibleNLP/ebible/{EBIBLE_COMMIT}/metadata/vref.txt",
        "eng-engwebp.txt": f"https://raw.githubusercontent.com/BibleNLP/ebible/{EBIBLE_COMMIT}/corpus/eng-engwebp.txt",
        "eng-englxxup.txt": f"https://raw.githubusercontent.com/BibleNLP/ebible/{EBIBLE_COMMIT}/corpus/eng-englxxup.txt",
        "eng-eng_lxx2012.txt": f"https://raw.githubusercontent.com/BibleNLP/ebible/{EBIBLE_COMMIT}/corpus/eng-eng_lxx2012.txt",
    }
    for fname, url in ebible_files.items():
        dest = bible_dir / fname
        if not dest.exists():
            with urllib.request.urlopen(url, timeout=60) as resp:
                dest.write_bytes(resp.read())

    if not (perseus_dir / "data").is_dir():
        tar_url = f"https://codeload.github.com/PerseusDL/canonical-greekLit/tar.gz/{PERSEUS_COMMIT}"
        p_curl = subprocess.Popen(
            ["curl", "-fsSL", "--retry", "3", tar_url],
            stdout=subprocess.PIPE,
        )
        p_tar = subprocess.Popen(
            [
                "tar",
                "-xz",
                "-C",
                str(perseus_dir),
                "--strip-components=1",
                "--wildcards",
                "*/data/tlg*/tlg*/*eng*.xml",
            ],
            stdin=p_curl.stdout,
        )
        assert p_curl.stdout is not None
        p_curl.stdout.close()
        rc_tar = p_tar.wait()
        rc_curl = p_curl.wait()
        if rc_tar != 0 or rc_curl != 0:
            raise RuntimeError(f"Perseus download/extract failed (curl={rc_curl}, tar={rc_tar})")

    return bible_dir, perseus_dir


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--bible-dir", type=Path, default=None)
    ap.add_argument("--perseus-dir", type=Path, default=None)
    ap.add_argument("--download", action="store_true", help="Fetch pinned upstream sources automatically.")
    ap.add_argument("--work-dir", type=Path, default=Path("/tmp/build_translations_work"))
    ap.add_argument("--out-dir", type=Path, required=True)
    args = ap.parse_args()

    if args.download or args.bible_dir is None or args.perseus_dir is None:
        bible_dir, perseus_dir = _download_sources(args.work_dir)
    else:
        bible_dir, perseus_dir = args.bible_dir, args.perseus_dir

    args.out_dir.mkdir(parents=True, exist_ok=True)
    nt_res = build_nt_translations(
        bible_dir / "vref.txt",
        bible_dir / "eng-engwebp.txt",
        args.out_dir / "nt-translations-en.json.gz",
    )
    lxx_res = build_lxx_translations(
        bible_dir / "vref.txt",
        bible_dir / "eng-englxxup.txt",
        bible_dir / "eng-eng_lxx2012.txt",
        args.out_dir / "lxx-translations-en.json.gz",
    )
    cl_res = build_classical_translations(
        perseus_dir,
        args.out_dir / "classical-translations-en.tar.gz",
    )
    summary = {
        "ebible_commit": EBIBLE_COMMIT,
        "perseus_commit": PERSEUS_COMMIT,
        "nt": nt_res,
        "lxx": lxx_res,
        "classical": cl_res,
    }
    (args.out_dir / "build-receipt.json").write_text(
        json.dumps(summary, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
