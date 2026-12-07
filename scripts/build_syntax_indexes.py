#!/usr/bin/env python3
"""Build pre-parsed SQLite syntactic index release assets for canonical Greek corpora.

Builds three SHA-256-verifiable, ready-to-query SQLite databases (each carrying full
``grc-joint-v4`` + OOV lemma reranker + Schema-2 calibrated confidence parses, SQLite
FTS5 lexical search, and a current materialized ``syntactic_tokens`` index):

1. ``nt-syntax-db`` (``nt-syntax-db.tar.gz``):
   Complete Greek New Testament (27 books / 260 chapters from ``nt-corpus``, parsed
   under ``schema="koine_proiel"`` while preserving Nestle 1904 Strong's numbers,
   verse ``ref``, Dodson glosses, and ``gold_lemma`` / ``gold_morph`` / ``gold_upos``).
2. ``lxx-syntax-db`` (``lxx-syntax-db.tar.gz``):
   Complete 56-book Swete Septuagint (1,149 chapters from ``lxx-corpus`` v2 with full
   punctuation preserved, parsed under ``schema="koine_proiel"``).
3. ``classical-core-syntax-db`` (``classical-core-syntax-db.tar.gz``):
   37 canonical Perseus / First1KGreek Classical Greek works (~1.17M words across
   Homer, Hesiod, Herodotus, Thucydides, Xenophon, Plato, Aristotle, Aeschylus,
   Sophocles, Euripides, Aristophanes, Lysias, and Demosthenes from
   ``classical-greek-corpus``, 100% CC BY-SA 4.0, parsed under ``schema="agdt_perseus"``).

Usage:
    python -u scripts/build_syntax_indexes.py --corpora nt lxx classical-core --out-dir dist-syntax
    python -u scripts/build_syntax_indexes.py --corpora nt --limit-docs 2 --out-dir /tmp/test-syntax
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import re
import sqlite3
import sys
import tarfile
import time
import unicodedata
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from aegean import data, db, greek  # noqa: E402
from aegean.core.corpus import Corpus  # noqa: E402
from aegean.core.model import Document, DocumentMeta, Token, TokenKind  # noqa: E402
from aegean.core.provenance import Provenance  # noqa: E402
from aegean.greek.syntactic_search import (  # noqa: E402
    build_syntactic_index,
    profile_valency,
    search_syntax,
    syntactic_index_status,
)
from aegean.greek.tokenize import tokenize  # noqa: E402
from aegean.scripts.greek._collections import _work_entry_to_doc  # noqa: E402
from aegean.scripts.greek.nt import robinson_to_upos  # noqa: E402

# Curated 37 flagship Classical Greek works (100% CC BY-SA 4.0, non-OCR Perseus / First1KGreek
# from pinned classical-greek-corpus-v1). Ordered canonically by genre/author.
CLASSICAL_CORE_WORKS: tuple[tuple[str, str, str], ...] = (
    # Epic
    ("ogc001826", "Homerus", "Ilias"),
    ("ogc001827", "Homerus", "Odyssea"),
    ("ogc001738", "Hesiodus", "Theogonia"),
    ("ogc001736", "Hesiodus", "Opera Et Dies"),
    # History
    ("ogc001719", "Herodotus", "Historiae"),
    ("ogc003491", "Thucydides", "Historiae"),
    ("ogc003594", "Xenophon", "Anabasis"),
    ("ogc003600", "Xenophon", "Hellenica"),
    ("ogc003603", "Xenophon", "Memorabilia"),
    # Philosophy
    ("ogc002837", "Plato", "Euthyphro"),
    ("ogc002827", "Plato", "Apologia Socratis"),
    ("ogc002832", "Plato", "Crito"),
    ("ogc002850", "Plato", "Phaedo"),
    ("ogc002857", "Plato", "Symposium"),
    ("ogc002851", "Plato", "Phaedrus"),
    ("ogc002847", "Plato", "Meno"),
    ("ogc002838", "Plato", "Gorgias"),
    ("ogc002855", "Plato", "Respublica"),
    ("ogc000448", "Aristoteles", "Ethica Nicomachea"),
    ("ogc000460", "Aristoteles", "Politica"),
    ("ogc000459", "Aristoteles", "Poetica"),
    # Tragedy & Comedy
    ("ogc000119", "Aeschylus", "Agamemnon"),
    ("ogc000124", "Aeschylus", "Prometheus Vinctus"),
    ("ogc000121", "Aeschylus", "Eumenides"),
    ("ogc003337", "Sophocles", "Antigone"),
    ("ogc003341", "Sophocles", "Oedipus Tyrannus"),
    ("ogc003340", "Sophocles", "Oedipus Coloneus"),
    ("ogc001279", "Euripides", "Medea"),
    ("ogc001281", "Euripides", "Hippolytus"),
    ("ogc001293", "Euripides", "Bacchae"),
    ("ogc000410", "Aristophanes", "Nubes"),
    ("ogc000413", "Aristophanes", "Ranae"),
    ("ogc000409", "Aristophanes", "Lysistrata"),
    # Attic Oratory
    ("ogc002354", "Lysias", "De Caede Eratosthenis"),
    ("ogc002363", "Lysias", "In Eratosthenem"),
    ("ogc001038", "Demosthenes", "De Corona"),
    ("ogc001071", "Demosthenes", "Philippica 1"),
)

# Wave 2: Curated 16 flagship Early & Nicene Patristic + Chrysostom works (100% PD / CC BY-SA 4.0,
# zero NonCommercial; tuple = (collection_asset, work_id, author, title)).
PATRISTIC_CORE_WORKS: tuple[tuple[str, str, str, str], ...] = (
    ("church-fathers-early-corpus", "ogc002136", "Justinus Martyr", "Apologia I"),
    ("church-fathers-early-corpus", "ogc002137", "Justinus Martyr", "Apologia Secunda"),
    ("church-fathers-early-corpus", "ogc002138", "Justinus Martyr", "Dialogus cum Tryphone"),
    ("church-fathers-early-corpus", "ogc000800", "Clemens Alexandrinus", "Protrepticus"),
    ("church-fathers-early-corpus", "ogc000802", "Clemens Alexandrinus", "Stromata"),
    ("church-fathers-early-corpus", "ogc002632", "Origenes", "Contra Celsum"),
    ("church-fathers-early-corpus", "ogc001320", "Eusebius", "Historia Ecclesiastica"),
    ("church-fathers-early-corpus", "ogc000508", "Athanasius", "De Incarnatione Verbi"),
    ("church-fathers-early-corpus", "ogc000574", "Athanasius", "Vita Antonii"),
    ("church-fathers-early-corpus", "ogc000553", "Athanasius", "Orationes Tres Contra Arianos"),
    ("church-fathers-early-corpus", "ogc000634", "Basilius", "Homiliae In Hexaemeron"),
    ("church-fathers-early-corpus", "ogc001556", "Gregorius Nazianzenus", "Oratio 27 (Theologica I)"),
    ("church-fathers-early-corpus", "ogc001557", "Gregorius Nazianzenus", "Oratio 2 (Apologetica)"),
    ("church-fathers-early-corpus", "ogc001644", "Gregorius Nyssenus", "In Canticum Canticorum"),
    ("chrysostom-corpus", "ogc001990", "Joannes Chrysostomus", "De Sacerdotio (Lib. 1-6)"),
    ("chrysostom-corpus", "ogc002058", "Joannes Chrysostomus", "In Joannem (Homiliae 1-88)"),
)

# Wave 2: Curated 19 flagship Hellenistic & Imperial Greek works (100% PD / CC BY-SA 4.0,
# zero NonCommercial; tuple = (collection_asset, work_id, author, title)).
HELLENISTIC_IMPERIAL_WORKS: tuple[tuple[str, str, str, str], ...] = (
    ("hellenistic-greek-corpus", "ogc003010", "Polybius", "Histories"),
    ("hellenistic-greek-corpus", "ogc000306", "Apollonius Rhodius", "Argonautica"),
    ("hellenistic-greek-corpus", "ogc003428", "Theocritus", "Idyllia"),
    ("hellenistic-greek-corpus", "ogc001247", "Euclides", "Elementa"),
    ("hellenistic-greek-corpus", "ogc002761", "Philo Judaeus", "De Vita Mosis (Lib. I-II)"),
    ("hellenistic-greek-corpus", "ogc002764", "Philo Judaeus", "Legum Allegoriae (Lib. I-III)"),
    ("imperial-greek-corpus", "ogc001366", "Flavius Josephus", "Bellum Judaicum"),
    ("imperial-greek-corpus", "ogc002870", "Plutarchus", "Alexander"),
    ("imperial-greek-corpus", "ogc002882", "Plutarchus", "Caesar"),
    ("imperial-greek-corpus", "ogc002976", "Plutarchus", "Pericles"),
    ("imperial-greek-corpus", "ogc002997", "Plutarchus", "Theseus"),
    ("imperial-greek-corpus", "ogc002993", "Plutarchus", "Solon"),
    ("imperial-greek-corpus", "ogc002954", "Plutarchus", "Demosthenes"),
    ("imperial-greek-corpus", "ogc001211", "Epictetus", "Dissertationes"),
    ("imperial-greek-corpus", "ogc001213", "Epictetus", "Enchiridion"),
    ("imperial-greek-corpus", "ogc002406", "Marcus Aurelius", "Ad Se Ipsum (Meditations)"),
    ("imperial-greek-corpus", "ogc002335", "Lucianus", "Verae Historiae"),
    ("imperial-greek-corpus", "ogc002692", "Pausanias", "Graeciae Descriptio"),
    ("imperial-greek-corpus", "ogc002862", "Plotinus", "Enneades"),
)

_SENTENCE_END_PUNCT: frozenset[str] = frozenset({".", ";", "\u037e", "?", "!"})
_CLAUSE_PUNCT: frozenset[str] = frozenset({",", "\u00b7", "\u0387", ":"})
_LEAD_PUNCT_RE = re.compile(r'^([("\[\u00ab\u201c\u2018\u2014]+)(.+)$')
_TRAIL_PUNCT_RE = re.compile(r'^(.+?)([.,;\u037e\u00b7\u0387?!)\]\u00bb\u201d\u2019"\u2014]+)$')
_VERSE_KEY_RE = re.compile(r"^(\d+)(.*)$")
_MAX_SENT_TOKENS = 120


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def _verse_sort_key(key: str) -> tuple[int, str, int, str]:
    """Structured (chapter, chap_suffix, verse, verse_suffix) key so 15.59a sorts cleanly."""
    parts = key.split(".", 1)
    m_c = _VERSE_KEY_RE.match(parts[0].strip())
    chap_n = int(m_c.group(1)) if m_c else 0
    chap_s = m_c.group(2) if m_c else parts[0]
    if len(parts) == 2:
        m_v = _VERSE_KEY_RE.match(parts[1].strip())
        ver_n = int(m_v.group(1)) if m_v else 0
        ver_s = m_v.group(2) if m_v else parts[1]
    else:
        ver_n, ver_s = 0, ""
    return (chap_n, chap_s, ver_n, ver_s)


def _split_nt_surface(surface: str) -> tuple[list[str], str, list[str]]:
    """Detach leading/trailing punctuation from a Nestle 1904 surface word."""
    s = unicodedata.normalize("NFC", surface.strip())
    lead: list[str] = []
    trail: list[str] = []
    m_lead = _LEAD_PUNCT_RE.match(s)
    if m_lead:
        lead = list(m_lead.group(1))
        s = m_lead.group(2)
    m_trail = _TRAIL_PUNCT_RE.match(s)
    if m_trail:
        s = m_trail.group(1)
        trail = list(m_trail.group(2))
    return lead, s, trail


def _load_nt_documents(*, limit_docs: int = 0) -> tuple[list[Document], Provenance, str]:
    """Load nt-corpus with detached punctuation tokens while preserving Nestle 1904 gold fields."""
    from aegean.greek.koine import use_dodson

    nt_path = data.fetch("nt-corpus")
    src_sha = _sha256_file(nt_path)
    payload = json.loads(nt_path.read_text(encoding="utf-8"))
    dodson = use_dodson()

    docs: list[Document] = []
    raw_docs = payload.get("documents", [])
    if limit_docs > 0:
        raw_docs = raw_docs[:limit_docs]

    for entry in raw_docs:
        doc_id = str(entry["id"])
        book = str(entry.get("book", ""))
        chapter = int(entry.get("chapter", 0))
        name = str(entry.get("name", doc_id))

        tokens: list[Token] = []
        lines_by_verse: dict[int, list[int]] = {}
        verse_texts: dict[int, list[str]] = {}

        for raw_tok in entry.get("tokens", ()):
            surface = str(raw_tok.get("t", "")).strip()
            if not surface:
                continue
            verse = int(raw_tok.get("v", 1))
            ref = f"{book}.{chapter}.{verse}" if book else f"{doc_id}.{verse}"
            verse_texts.setdefault(verse, []).append(surface)
            lead_p, word_core, trail_p = _split_nt_surface(surface)

            for pch in lead_p:
                pos = len(tokens)
                tokens.append(
                    Token(
                        text=pch,
                        kind=TokenKind.PUNCT,
                        line_no=verse,
                        position=pos,
                        annotations={"ref": ref},
                    )
                )
                lines_by_verse.setdefault(verse, []).append(pos)

            if word_core:
                gold_lemma = unicodedata.normalize("NFC", str(raw_tok.get("lemma", "") or ""))
                gold_morph = str(raw_tok.get("morph", "") or "")
                strongs = str(raw_tok.get("strongs", "") or "")
                norm = unicodedata.normalize("NFC", str(raw_tok.get("norm", word_core) or word_core))
                gold_upos = robinson_to_upos(gold_morph) if gold_morph else ""
                ann: dict[str, str] = {"ref": ref}
                if norm:
                    ann["normalized"] = norm
                if strongs:
                    ann["strongs"] = strongs
                if gold_lemma:
                    ann["gold_lemma"] = gold_lemma
                if gold_morph:
                    ann["gold_morph"] = gold_morph
                if gold_upos:
                    ann["gold_upos"] = gold_upos
                # Dodson short English gloss (bundled CC0)
                gloss = ""
                if strongs:
                    d_ent = dodson.by_strongs(strongs)
                    if d_ent is not None and d_ent.gloss:
                        gloss = d_ent.gloss
                if not gloss and gold_lemma:
                    d_ent = dodson.lookup(gold_lemma)
                    if d_ent is not None and d_ent.gloss:
                        gloss = d_ent.gloss
                if gloss:
                    ann["gloss"] = gloss

                pos = len(tokens)
                tokens.append(
                    Token(
                        text=word_core,
                        kind=TokenKind.WORD,
                        line_no=verse,
                        position=pos,
                        annotations=ann,
                    )
                )
                lines_by_verse.setdefault(verse, []).append(pos)

            for pch in trail_p:
                pos = len(tokens)
                tokens.append(
                    Token(
                        text=pch,
                        kind=TokenKind.PUNCT,
                        line_no=verse,
                        position=pos,
                        annotations={"ref": ref},
                    )
                )
                lines_by_verse.setdefault(verse, []).append(pos)

        ordered_verses = sorted(lines_by_verse)
        lines = [lines_by_verse[v] for v in ordered_verses]
        transcription = "\n".join(" ".join(verse_texts[v]) for v in ordered_verses)
        docs.append(
            Document(
                id=doc_id,
                script_id="greek",
                tokens=tokens,
                lines=lines,
                transcription=transcription,
                meta=DocumentMeta(
                    name=name,
                    period="1st c. CE (Koine NT)",
                    notes=(
                        f"book={book}",
                        f"chapter={chapter}",
                        "source=nt-corpus (Nestle 1904)",
                        "schema=koine_proiel",
                    ),
                ),
            )
        )

    prov = Provenance(
        source="Greek New Testament (Nestle 1904) pre-parsed with grc-joint-v4 (koine_proiel)",
        license="CC BY-SA 4.0 (derived grc-joint-v4 parses); base text & Nestle 1904 gold morphology CC0-1.0 / Public Domain",
        url="https://github.com/ryanpavlicek/pyaegean",
        data_version="nt-syntax-db-v1",
        notes=(
            "Pre-parsed SQLite syntactic database built with grc-joint-v4 (schema=koine_proiel), "
            "bundled OOV lemma reranker (weighted_top10), and Schema-2 calibration registry (literary).",
            "Nestle 1904 gold fields are preserved under gold_lemma, gold_morph, gold_upos, and strongs.",
        ),
    )
    return docs, prov, src_sha


def _load_lxx_documents(*, limit_docs: int = 0) -> tuple[list[Document], Provenance, str]:
    """Load complete 56-book Swete LXX with full punctuation preserved from lxx-corpus.json.gz."""
    lxx_path = data.fetch("lxx-corpus")
    src_sha = _sha256_file(lxx_path)
    with gzip.open(lxx_path, "rt", encoding="utf-8") as fh:
        payload = json.load(fh)

    books = payload.get("books", {})
    docs: list[Document] = []
    for book_code, bdata in books.items():
        info = bdata.get("_info", {})
        book_title = str(info.get("title", book_code))
        section = str(info.get("section", ""))
        work_id = str(info.get("work_id", ""))
        verses: dict[str, str] = bdata.get("verses", {})

        # Group verses by chapter (preserving structured chapter/verse order).
        chapters: dict[tuple[int, str], list[tuple[tuple[int, str], str, str]]] = {}
        for vkey, vtext in verses.items():
            cn, cs, vn, vs = _verse_sort_key(vkey)
            chapters.setdefault((cn, cs), []).append(((vn, vs), vkey, str(vtext)))

        for (cn, cs) in sorted(chapters):
            chap_label = f"{cn}{cs}" if cs else str(cn)
            doc_id = f"{book_code} {chap_label}"
            tokens: list[Token] = []
            lines: list[list[int]] = []
            raw_verses: list[str] = []

            for (vn, _vs), vkey, vtext in sorted(chapters[(cn, cs)], key=lambda x: x[0]):
                cleaned = unicodedata.normalize("NFC", vtext.strip())
                if not cleaned:
                    continue
                raw_verses.append(cleaned)
                ref = f"{book_code}.{vkey}"
                idxs: list[int] = []
                for tok in tokenize(cleaned):
                    norm = unicodedata.normalize("NFC", tok.text)
                    if tok.kind is TokenKind.PUNCT:
                        kind = TokenKind.PUNCT
                    elif any(ch.isalpha() for ch in norm):
                        kind = TokenKind.WORD
                    else:
                        continue
                    pos = len(tokens)
                    tokens.append(
                        Token(
                            text=norm,
                            kind=kind,
                            line_no=vn,
                            position=pos,
                            annotations={"ref": ref},
                        )
                    )
                    idxs.append(pos)
                if idxs:
                    lines.append(idxs)

            if not tokens:
                continue
            docs.append(
                Document(
                    id=doc_id,
                    script_id="greek",
                    tokens=tokens,
                    lines=lines,
                    transcription="\n".join(raw_verses),
                    meta=DocumentMeta(
                        name=f"Septuagint: {book_title} {chap_label}",
                        period="3rd–1st c. BCE (Koine LXX)",
                        notes=tuple(
                            x
                            for x in (
                                f"book={book_code}",
                                f"chapter={chap_label}",
                                f"section={section}" if section else "",
                                f"work_id={work_id}" if work_id else "",
                                "source=lxx-corpus-v2 (Swete 1887-1894)",
                                "schema=koine_proiel",
                            )
                            if x
                        ),
                    ),
                )
            )
            if limit_docs > 0 and len(docs) >= limit_docs:
                break
        if limit_docs > 0 and len(docs) >= limit_docs:
            break

    prov = Provenance(
        source="Septuagint (Swete LXX, 56 books) pre-parsed with grc-joint-v4 (koine_proiel)",
        license="CC BY-SA 4.0 (derived grc-joint-v4 parses & First1KGreek/Wikisource TEI digitization; Swete 1887-1894 base text Public Domain)",
        url="https://github.com/ryanpavlicek/pyaegean",
        data_version="lxx-syntax-db-v1",
        notes=(
            "Pre-parsed SQLite syntactic database built with grc-joint-v4 (schema=koine_proiel), "
            "bundled OOV lemma reranker (weighted_top10), and Schema-2 calibration registry (literary).",
        ),
    )
    return docs, prov, src_sha


def _load_classical_core_documents(*, limit_docs: int = 0) -> tuple[list[Document], Provenance, str]:
    """Load the 37 canonical CC BY-SA 4.0 Classical Greek works from classical-greek-corpus."""
    cl_path = data.fetch("classical-greek-corpus")
    src_sha = _sha256_file(cl_path)
    with gzip.open(cl_path, "rt", encoding="utf-8") as fh:
        bundle = json.load(fh)
    works_map: dict[str, Any] = bundle.get("works", {})

    selected_specs = CLASSICAL_CORE_WORKS[:limit_docs] if limit_docs > 0 else CLASSICAL_CORE_WORKS
    docs: list[Document] = []
    for wid, author_label, title_label in selected_specs:
        entry = works_map.get(wid)
        if entry is None:
            raise KeyError(f"canonical work {wid!r} ({author_label}: {title_label}) missing from classical-greek-corpus")
        doc = _work_entry_to_doc(wid, entry)
        docs.append(doc)

    prov = Provenance(
        source="Core Classical Greek Canon (37 works, Homer to Aristotle & Attic Orators) pre-parsed with grc-joint-v4 (agdt_perseus)",
        license="CC BY-SA 4.0 (derived grc-joint-v4 parses & Perseus/First1KGreek editions)",
        url="https://github.com/ryanpavlicek/pyaegean",
        data_version="classical-core-syntax-db-v1",
        notes=(
            "Curated 37 canonical works from classical-greek-corpus (zero raw-OCR, zero NC); "
            "pre-parsed with grc-joint-v4 (schema=agdt_perseus), bundled OOV lemma reranker "
            "(weighted_top10), and Schema-2 calibration registry (literary).",
        ),
    )
    return docs, prov, src_sha


_NONCOMMERCIAL_RE = re.compile(r"\bNC\b|BY-NC|NONCOMMERCIAL", re.IGNORECASE)


def _assert_permissive_license(label: str, license_text: str) -> None:
    if _NONCOMMERCIAL_RE.search(license_text or ""):
        raise ValueError(f"NonCommercial license rejected for {label}: {license_text!r}")


def _load_apostolic_fathers_documents(*, limit_docs: int = 0) -> tuple[list[Document], Provenance, str]:
    """Load all 15 Open Apostolic Fathers + 44 Greek OT Pseudepigrapha works (59 works, ~236K tok)."""
    import aegean

    af_path = data.fetch("apostolic-fathers-corpus")
    ps_path = data.fetch("pseudepigrapha-corpus")
    combined_sha = hashlib.sha256(
        f"apostolic-fathers:{_sha256_file(af_path)}|pseudepigrapha:{_sha256_file(ps_path)}".encode("utf-8")
    ).hexdigest()

    af_corpus = aegean.open("apostolic-fathers")
    ps_corpus = aegean.open("pseudepigrapha")
    _assert_permissive_license("apostolic-fathers", af_corpus.provenance.license)
    _assert_permissive_license("pseudepigrapha", ps_corpus.provenance.license)

    docs: list[Document] = []
    seen_ids: set[str] = set()
    for tag, src_label, corp in (
        ("apostolic-fathers", "source=apostolic-fathers-corpus (Open Apostolic Fathers, CC BY-SA 4.0)", af_corpus),
        ("pseudepigrapha", "source=pseudepigrapha-corpus (Online Critical Pseudepigrapha, CC BY 4.0)", ps_corpus),
    ):
        for doc in corp.documents:
            if doc.id in seen_ids:
                raise ValueError(f"Duplicate document id {doc.id!r} across apostolic-fathers/pseudepigrapha")
            seen_ids.add(doc.id)
            notes = tuple(doc.meta.notes) + (f"collection={tag}", src_label, "schema=koine_proiel")
            docs.append(replace(doc, meta=replace(doc.meta, notes=notes)))
            if limit_docs > 0 and len(docs) >= limit_docs:
                break
        if limit_docs > 0 and len(docs) >= limit_docs:
            break

    prov = Provenance(
        source="Apostolic Fathers (15 works, Open Apostolic Fathers) + Greek OT Pseudepigrapha (44 works, Online Critical Pseudepigrapha) pre-parsed with grc-joint-v4 (koine_proiel)",
        license="CC BY-SA 4.0 (derived grc-joint-v4 parses & Open Apostolic Fathers CC BY-SA 4.0; Online Critical Pseudepigrapha CC BY 4.0; zero NonCommercial)",
        url="https://github.com/ryanpavlicek/pyaegean",
        data_version="apostolic-fathers-syntax-db-v1",
        notes=(
            "59 early Christian and Second Temple Jewish Greek works (15 Apostolic Fathers + 44 Greek OT Pseudepigrapha); "
            "pre-parsed with grc-joint-v4 (schema=koine_proiel), bundled OOV lemma reranker (weighted_top10), "
            "and Schema-2 calibration registry (literary).",
        ),
    )
    return docs, prov, combined_sha


def _load_multi_collection_works(
    specs: tuple[tuple[str, str, str, str], ...],
    *,
    limit_docs: int,
    prov: Provenance,
) -> tuple[list[Document], Provenance, str]:
    """Load curated works spanning multiple open-greek-corpus collection archives with zero-NC check."""
    selected = specs[:limit_docs] if limit_docs > 0 else specs
    needed_assets = sorted({asset for asset, _, _, _ in selected})
    bundles: dict[str, dict[str, Any]] = {}
    sha_parts: list[str] = []

    for asset in needed_assets:
        p = data.fetch(asset)
        sha_parts.append(f"{asset}:{_sha256_file(p)}")
        with gzip.open(p, "rt", encoding="utf-8") as fh:
            bundles[asset] = json.load(fh)

    combined_sha = hashlib.sha256("|".join(sha_parts).encode("utf-8")).hexdigest()
    docs: list[Document] = []
    for asset, wid, author_label, title_label in selected:
        works_map = bundles[asset].get("works", {})
        entry = works_map.get(wid)
        if entry is None:
            raise KeyError(f"canonical work {wid!r} ({author_label}: {title_label}) missing from {asset}")
        info = entry.get("_info", {}) if isinstance(entry, dict) else {}
        _assert_permissive_license(f"{asset}:{wid}", str(info.get("license", "")))
        docs.append(_work_entry_to_doc(wid, entry))
    return docs, prov, combined_sha


def _load_patristic_core_documents(*, limit_docs: int = 0) -> tuple[list[Document], Provenance, str]:
    """Load the 16 curated Early & Nicene Patristic + Chrysostom works (~1.00M tokens, PD / CC BY-SA 4.0)."""
    prov = Provenance(
        source="Core Patristic Greek Canon (16 works: Justin Martyr, Clement of Alexandria, Origen, Eusebius, Athanasius, Basil, Gregory of Nazianzus, Gregory of Nyssa, John Chrysostom) pre-parsed with grc-joint-v4 (koine_proiel)",
        license="CC BY-SA 4.0 (derived grc-joint-v4 parses & Open Greek Corpus CC BY-SA 4.0 / Public Domain editions; zero NonCommercial)",
        url="https://github.com/ryanpavlicek/pyaegean",
        data_version="patristic-core-syntax-db-v1",
        notes=(
            "Curated 16 flagship Early & Nicene Patristic and Chrysostom works from church-fathers-early-corpus "
            "and chrysostom-corpus (100% PD / CC BY-SA 4.0, zero NonCommercial); pre-parsed with grc-joint-v4 "
            "(schema=koine_proiel), bundled OOV lemma reranker (weighted_top10), and Schema-2 calibration registry (literary).",
        ),
    )
    return _load_multi_collection_works(PATRISTIC_CORE_WORKS, limit_docs=limit_docs, prov=prov)


def _load_hellenistic_imperial_documents(*, limit_docs: int = 0) -> tuple[list[Document], Provenance, str]:
    """Load the 19 curated Hellenistic & Imperial Greek works (~1.33M tokens, 100% CC BY-SA 4.0 not-ocr)."""
    prov = Provenance(
        source="Hellenistic & Imperial Greek Canon (19 works: Polybius, Apollonius Rhodius, Theocritus, Euclid, Philo, Josephus, Plutarch Lives, Epictetus, Marcus Aurelius, Lucian, Pausanias, Plotinus) pre-parsed with grc-joint-v4 (agdt_perseus)",
        license="CC BY-SA 4.0 (derived grc-joint-v4 parses & Perseus / First1KGreek editions via Open Greek Corpus; zero NonCommercial)",
        url="https://github.com/ryanpavlicek/pyaegean",
        data_version="hellenistic-imperial-syntax-db-v1",
        notes=(
            "Curated 19 flagship Hellenistic and Imperial Greek works from hellenistic-greek-corpus and "
            "imperial-greek-corpus (100% CC BY-SA 4.0, zero OCR, zero NonCommercial); pre-parsed with grc-joint-v4 "
            "(schema=agdt_perseus), bundled OOV lemma reranker (weighted_top10), and Schema-2 calibration registry (literary).",
        ),
    )
    return _load_multi_collection_works(HELLENISTIC_IMPERIAL_WORKS, limit_docs=limit_docs, prov=prov)


def _segment_doc_sentences(doc: Document, max_tokens: int = _MAX_SENT_TOKENS) -> list[list[int]]:
    """Split a document's token indices into natural sentences on punctuation (or verse lines if unpunctuated)."""
    toks = doc.tokens
    if not toks:
        return []
    has_sent_punct = any(
        t.kind is TokenKind.PUNCT and t.text.strip() in _SENTENCE_END_PUNCT for t in toks
    )
    if not has_sent_punct and doc.lines:
        # Unpunctuated verse/section corpora (e.g., Apostolic Fathers, Pseudepigrapha):
        # treat each verse/line as a sentence unit, chunking any single long line cleanly.
        sents: list[list[int]] = []
        covered: set[int] = set()
        for line_idxs in doc.lines:
            clean = [i for i in line_idxs if 0 <= i < len(toks)]
            if not clean:
                continue
            covered.update(clean)
            if len(clean) <= max_tokens:
                sents.append(clean)
            else:
                for start in range(0, len(clean), max_tokens):
                    sents.append(clean[start : start + max_tokens])
        if len(covered) == len(toks):
            return sents

    sents = []
    cur: list[int] = []
    last_clause_break: int | None = None
    last_line_break: int | None = None
    prev_line: int | None = None

    for idx, tok in enumerate(toks):
        if cur and tok.line_no is not None and prev_line is not None and tok.line_no != prev_line:
            last_line_break = len(cur)
        cur.append(idx)
        prev_line = tok.line_no

        is_sent_end = tok.kind is TokenKind.PUNCT and tok.text.strip() in _SENTENCE_END_PUNCT
        if is_sent_end:
            sents.append(cur)
            cur = []
            last_clause_break = None
            last_line_break = None
            continue

        if tok.kind is TokenKind.PUNCT and tok.text.strip() in _CLAUSE_PUNCT:
            last_clause_break = len(cur)

        if len(cur) >= max_tokens:
            cut = last_clause_break or last_line_break or len(cur)
            if cut < 12:
                cut = len(cur)
            sents.append(cur[:cut])
            cur = cur[cut:]
            last_clause_break = None
            last_line_break = None

    if cur:
        sents.append(cur)
    return sents


def _record_schema2_confidence(
    ann: dict[str, str], tc: Any, cal_ids_seen: dict[str, str]
) -> None:
    """Persist compact calibrated Schema-2 per-token confidence values and collect calibration IDs."""
    mapping = (
        ("lemma", tc.lemma),
        ("pos", tc.upos),
        ("morph", tc.feats),
        ("head", tc.head),
        ("deprel", tc.relation),
    )
    for field_name, res in mapping:
        if res is None:
            continue
        if res.available and res.value is not None:
            ann[f"confidence_{field_name}"] = f"{float(res.value):.4f}"
            if res.calibration_id and field_name not in cal_ids_seen:
                cal_ids_seen[field_name] = str(res.calibration_id)
        elif res.reason:
            ann[f"confidence_{field_name}_unavailable"] = str(res.reason)


def _annotate_documents_batch(
    docs: list[Document],
    *,
    schema: str,
    batch_size: int,
    label: str,
) -> tuple[list[Document], dict[str, int], dict[str, str]]:
    """Batch-parse all sentences across ``docs`` using active grc-joint-v4 + OOV + Schema-2."""
    from aegean.greek import joint
    from aegean.greek.lemmatize import lemma_resolved, lemma_verified, needs_review

    all_spans: list[tuple[int, int, list[int]]] = []  # (doc_idx, sent_ordinal, tok_indices)
    all_forms: list[list[str]] = []
    for d_idx, doc in enumerate(docs):
        sent_idx_lists = _segment_doc_sentences(doc)
        for s_ord, idx_list in enumerate(sent_idx_lists, start=1):
            all_spans.append((d_idx, s_ord, idx_list))
            all_forms.append([doc.tokens[i].text for i in idx_list])

    n_sents = len(all_forms)
    total_toks = sum(len(s) for s in all_forms)
    print(
        f"[{label}] Parsing {len(docs):,} docs / {n_sents:,} sentences / {total_toks:,} tokens "
        f"(schema={schema}, batch_size={batch_size}, length_bucket=True) ...",
        flush=True,
    )

    # Chunk sentences into ~4,096-sentence windows for steady progress logging and bounded RAM.
    t0 = time.time()
    analyses: list[Any] = [None] * n_sents
    chunk_sents = 4096
    done_toks = 0
    for start in range(0, n_sents, chunk_sents):
        end = min(start + chunk_sents, n_sents)
        chunk_res = joint.analyze_sentences(
            all_forms[start:end],
            batch_size=batch_size,
            length_bucket=True,
            with_probs=True,
            long_input="windowed",
            domain="literary",
            schema=schema,
        )
        analyses[start:end] = chunk_res
        done_toks += sum(len(s) for s in all_forms[start:end])
        elapsed = max(time.time() - t0, 1e-6)
        rate = done_toks / elapsed
        eta = (total_toks - done_toks) / max(rate, 1.0)
        print(
            f"[{label}]   {end:,}/{n_sents:,} sents ({done_toks:,}/{total_toks:,} tok) "
            f"| {rate:,.0f} tok/s | elapsed {elapsed:.1f}s | ETA {eta:.1f}s",
            flush=True,
        )

    generation = f"prebuilt-{label}-v1"
    sample_receipt_json = ""
    cal_ids_seen: dict[str, str] = {}
    doc_tokens: list[list[Token]] = [list(doc.tokens) for doc in docs]
    word_count = 0
    parsed_count = 0

    for (d_idx, s_ord, idx_list), sa in zip(all_spans, analyses):
        sent_id = f"s{s_ord}"
        if not sample_receipt_json and sa.receipt is not None:
            sample_receipt_json = sa.receipt.to_json()

        tok_confs = (
            sa.token_confidences
            if (sa.token_confidences is not None and len(sa.token_confidences) == len(idx_list))
            else None
        )

        for local_pos, tok_idx in enumerate(idx_list):
            orig = doc_tokens[d_idx][tok_idx]
            ann = dict(orig.annotations)
            ann["lemma"] = sa.lemma[local_pos]
            ann["upos"] = sa.upos[local_pos]
            ann["xpos"] = sa.xpos[local_pos]
            ann["feats"] = sa.feats[local_pos]
            ann["head"] = str(sa.head[local_pos])
            ann["deprel"] = sa.deprel[local_pos]
            ann["dependency_sentence_id"] = sent_id
            ann["dependency_index"] = str(local_pos + 1)

            ls = sa.lemma_source[local_pos]
            ann["lemma_source"] = ls.value
            ann["lemma_resolved"] = "true" if lemma_resolved(ls) else "false"
            ann["lemma_verified"] = "true" if lemma_verified(ls) else "false"
            if needs_review(ls):
                ann["review_recommended"] = "true"
            if not sa.analyzed[local_pos]:
                ann["neural_analyzed"] = "false"
            if not sa.complete:
                ann["analysis_complete"] = "false"

            if tok_confs is not None:
                _record_schema2_confidence(ann, tok_confs[local_pos], cal_ids_seen)

            doc_tokens[d_idx][tok_idx] = replace(orig, annotations=ann)
            parsed_count += 1
            if orig.kind is TokenKind.WORD:
                word_count += 1

    annotated_docs = [
        replace(doc, tokens=toks) for doc, toks in zip(docs, doc_tokens)
    ]
    stats = {
        "documents": len(annotated_docs),
        "sentences": n_sents,
        "tokens": parsed_count,
        "word_tokens": word_count,
    }
    db_meta = {
        "analysis_generation": generation,
        "analysis_kind": "neural",
        "analysis_configuration": f"grc-joint-v4:{schema}:oov-weighted",
        "confidence_domain": "literary",
        "analysis_receipt": sample_receipt_json or "unknown",
        "confidence_calibration_ids": json.dumps(
            cal_ids_seen, sort_keys=True, separators=(",", ":")
        ),
    }
    return annotated_docs, stats, db_meta


def _active_providers(model: Any) -> list[str]:
    """Return active ONNX Runtime execution providers from either _JointModel or _OovRerankModel."""
    inner = getattr(model, "inner", model)
    sess = getattr(inner, "_sess", None)
    if sess is not None and hasattr(sess, "get_providers"):
        return list(sess.get_providers())
    return []


def _verify_gpu_cpu_parity(
    sample_sentences: list[list[str]], *, schema: str, batch_size: int
) -> dict[str, Any]:
    """Confirm batched active backend matches CPUExecutionProvider sequential on a sample."""
    from aegean.greek import joint
    from aegean.greek.joint import _JointModel
    from aegean.greek.lemma_rerank import LemmaRerankerConfig, _OovRerankModel

    active_m = joint.active()
    if active_m is None:
        raise RuntimeError("grc-joint-v4 must be active before parity check")

    providers = _active_providers(active_m)
    active_res = joint.analyze_sentences(
        sample_sentences,
        batch_size=batch_size,
        length_bucket=True,
        with_probs=True,
        long_input="windowed",
        domain="literary",
        schema=schema,
    )

    if not any("CUDA" in p for p in providers):
        return {"checked": False, "reason": f"already running on {providers}", "providers": providers}

    prev_env = os.environ.get("PYAEGEAN_ORT_PROVIDERS")
    os.environ["PYAEGEAN_ORT_PROVIDERS"] = "CPUExecutionProvider"
    try:
        model_dir = data.fetch("grc-joint")
        cpu_inner = _JointModel(model_dir)
        cpu_wrapped = _OovRerankModel(
            cpu_inner,
            _frozen_state=(True, LemmaRerankerConfig.bundled()),
        )
        cpu_res = [
            cpu_wrapped.analyze(s, with_probs=True, long_input="windowed", schema=schema)
            for s in sample_sentences
        ]
    finally:
        if prev_env is None:
            os.environ.pop("PYAEGEAN_ORT_PROVIDERS", None)
        else:
            os.environ["PYAEGEAN_ORT_PROVIDERS"] = prev_env

    total = 0
    exact = {k: 0 for k in ("upos", "xpos", "feats", "lemma", "head", "deprel")}
    for a, c in zip(active_res, cpu_res):
        n = len(a.upos)
        total += n
        for k in exact:
            va = getattr(a, k)
            vc = getattr(c, k)
            exact[k] += sum(1 for x, y in zip(va, vc) if x == y)
    rates = {k: round(v / max(total, 1), 6) for k, v in exact.items()}
    print(f"[Parity GPU-batched vs CPU-seq on {total} tok, schema={schema}] {rates}", flush=True)
    return {"checked": True, "tokens": total, "agreement": rates, "providers": providers}


def _pack_deterministic_tar_gz(tar_path: Path, files: list[tuple[Path, str]]) -> str:
    """Create a deterministic tar.gz (mtime=0, uid=0, gid=0, sorted members) and return SHA-256."""
    tar_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = tar_path.with_suffix(tar_path.suffix + ".tmp")
    with gzip.GzipFile(filename="", mode="wb", fileobj=tmp_path.open("wb"), compresslevel=9, mtime=0) as gz:
        with tarfile.open(fileobj=gz, mode="w") as tf:
            for src_path, arcname in sorted(files, key=lambda x: x[1]):
                ti = tf.gettarinfo(str(src_path), arcname=arcname)
                ti.mtime = 0
                ti.uid = 0
                ti.gid = 0
                ti.uname = ""
                ti.gname = ""
                ti.mode = 0o644
                with src_path.open("rb") as fh:
                    tf.addfile(ti, fh)
    tmp_path.replace(tar_path)
    return _sha256_file(tar_path)


def build_one(
    corpus_key: str,
    *,
    out_dir: Path,
    batch_size: int = 32,
    limit_docs: int = 0,
    verify_parity: bool = False,
) -> dict[str, Any]:
    """Build, index, smoke-verify, and archive one canonical pre-parsed SQLite database."""
    if corpus_key == "nt":
        schema = "koine_proiel"
        dataset_name = "nt-syntax-db"
        db_name = "nt-syntax.db"
        source_dataset = "nt-corpus"
        docs, prov, src_sha = _load_nt_documents(limit_docs=limit_docs)
    elif corpus_key == "lxx":
        schema = "koine_proiel"
        dataset_name = "lxx-syntax-db"
        db_name = "lxx-syntax.db"
        source_dataset = "lxx-corpus"
        docs, prov, src_sha = _load_lxx_documents(limit_docs=limit_docs)
    elif corpus_key == "classical-core":
        schema = "agdt_perseus"
        dataset_name = "classical-core-syntax-db"
        db_name = "classical-core-syntax.db"
        source_dataset = "classical-greek-corpus"
        docs, prov, src_sha = _load_classical_core_documents(limit_docs=limit_docs)
    elif corpus_key == "apostolic-fathers":
        schema = "koine_proiel"
        dataset_name = "apostolic-fathers-syntax-db"
        db_name = "apostolic-fathers-syntax.db"
        source_dataset = "apostolic-fathers-corpus+pseudepigrapha-corpus"
        docs, prov, src_sha = _load_apostolic_fathers_documents(limit_docs=limit_docs)
    elif corpus_key == "patristic-core":
        schema = "koine_proiel"
        dataset_name = "patristic-core-syntax-db"
        db_name = "patristic-core-syntax.db"
        source_dataset = "church-fathers-early-corpus+chrysostom-corpus"
        docs, prov, src_sha = _load_patristic_core_documents(limit_docs=limit_docs)
    elif corpus_key == "hellenistic-imperial":
        schema = "agdt_perseus"
        dataset_name = "hellenistic-imperial-syntax-db"
        db_name = "hellenistic-imperial-syntax.db"
        source_dataset = "hellenistic-greek-corpus+imperial-greek-corpus"
        docs, prov, src_sha = _load_hellenistic_imperial_documents(limit_docs=limit_docs)
    else:
        raise ValueError(
            f"unknown corpus key {corpus_key!r}; choose nt, lxx, classical-core, "
            "apostolic-fathers, patristic-core, or hellenistic-imperial"
        )

    parity_info: dict[str, Any] = {"checked": False}
    if verify_parity and docs:
        sample_sents = [
            [docs[0].tokens[i].text for i in idxs]
            for idxs in _segment_doc_sentences(docs[0])[:10]
        ]
        parity_info = _verify_gpu_cpu_parity(
            sample_sents, schema=schema, batch_size=batch_size
        )

    annotated_docs, stats, db_meta = _annotate_documents_batch(
        docs, schema=schema, batch_size=batch_size, label=dataset_name
    )

    work_dir = out_dir / f"_work_{dataset_name}"
    work_dir.mkdir(parents=True, exist_ok=True)
    db_path = work_dir / db_name
    if db_path.exists():
        db_path.unlink()

    corpus = Corpus(annotated_docs, script_id="greek", provenance=prov)
    print(f"[{dataset_name}] Writing SQLite + FTS5 -> {db_path} ...", flush=True)
    db.to_sqlite(corpus, db_path, fts=True)

    print(f"[{dataset_name}] Building materialized syntactic index ...", flush=True)
    idx_status = build_syntactic_index(db_path, force=True)
    assert idx_status["state"] == "current", f"syntactic index state not current: {idx_status}"
    print(
        f"[{dataset_name}] Syntactic index current: indexed_tokens={idx_status['indexed_tokens']:,}, "
        f"parsed_tokens={idx_status['parsed_tokens']:,}",
        flush=True,
    )

    # Persist database-level provenance/receipt metadata once in `meta` and compact cleanly.
    conn = sqlite3.connect(str(db_path))
    try:
        with conn:
            for mk, mv in db_meta.items():
                conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (mk, mv))
        conn.execute("PRAGMA journal_mode=DELETE")
        conn.execute("ANALYZE")
        conn.execute("VACUUM")
    finally:
        conn.close()
    for suffix in ("-wal", "-shm"):
        sidecar = Path(str(db_path) + suffix)
        if sidecar.exists():
            sidecar.unlink()

    # Live read-only smoke verification (syntactic search + verb valency).
    final_status = syntactic_index_status(db_path)
    assert final_status["state"] == "current", final_status
    ga_hits = search_syntax(db_path, "@genitive_absolute", limit=5)
    val_lego = profile_valency(db_path, "λέγω")
    print(
        f"[{dataset_name}] Smoke check: @genitive_absolute={len(ga_hits)} (limit 5), "
        f"valency(λέγω)={val_lego.total_occurrences} occurrences / {len(val_lego.frames)} frames",
        flush=True,
    )

    db_sha = _sha256_file(db_path)
    db_bytes = db_path.stat().st_size

    from aegean.greek.confidence import CalibrationRegistry
    from aegean.greek.lemma_rerank import LemmaRerankerConfig

    manifest: dict[str, Any] = {
        "format": "pyaegean-syntax-db/1",
        "dataset": dataset_name,
        "corpus_key": corpus_key,
        "db_filename": db_name,
        "db_sha256": db_sha,
        "db_bytes": db_bytes,
        "model_id": "grc-joint-v4",
        "model_asset_sha256": data._REMOTE["grc-joint"].sha256,
        "schema": schema,
        "oov_reranker": "weighted",
        "oov_reranker_sha256": LemmaRerankerConfig.bundled().sha256,
        "calibration_registry_sha256": CalibrationRegistry.bundled().sha256,
        "confidence_domain": "literary",
        "source_dataset": source_dataset,
        "source_sha256": src_sha,
        "documents": stats["documents"],
        "sentences": stats["sentences"],
        "tokens": stats["tokens"],
        "word_tokens": stats["word_tokens"],
        "indexed_tokens": int(final_status["indexed_tokens"]),
        "parsed_tokens": int(final_status["parsed_tokens"]),
        "license": prov.license,
        "source": prov.source,
        "built_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "parity": parity_info,
    }
    if corpus_key == "classical-core":
        manifest["works"] = [
            {"work_id": wid, "author": auth, "title": title}
            for wid, auth, title in (CLASSICAL_CORE_WORKS[:limit_docs] if limit_docs > 0 else CLASSICAL_CORE_WORKS)
        ]
    elif corpus_key == "patristic-core":
        manifest["works"] = [
            {"collection": asset, "work_id": wid, "author": auth, "title": title}
            for asset, wid, auth, title in (PATRISTIC_CORE_WORKS[:limit_docs] if limit_docs > 0 else PATRISTIC_CORE_WORKS)
        ]
    elif corpus_key == "hellenistic-imperial":
        manifest["works"] = [
            {"collection": asset, "work_id": wid, "author": auth, "title": title}
            for asset, wid, auth, title in (
                HELLENISTIC_IMPERIAL_WORKS[:limit_docs] if limit_docs > 0 else HELLENISTIC_IMPERIAL_WORKS
            )
        ]

    manifest_path = work_dir / "manifest.json"
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    tar_path = out_dir / f"{dataset_name}.tar.gz"
    tar_sha = _pack_deterministic_tar_gz(
        tar_path, [(db_path, db_name), (manifest_path, "manifest.json")]
    )
    tar_bytes = tar_path.stat().st_size
    print(
        f"[{dataset_name}] PACKED {tar_path.name}: {tar_bytes / (1024 * 1024):.2f} MiB "
        f"(unpacked {db_bytes / (1024 * 1024):.2f} MiB) | sha256={tar_sha}",
        flush=True,
    )
    return {
        "dataset": dataset_name,
        "tar_filename": tar_path.name,
        "tar_bytes": tar_bytes,
        "tar_sha256": tar_sha,
        **manifest,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--corpora",
        nargs="+",
        choices=(
            "nt",
            "lxx",
            "classical-core",
            "apostolic-fathers",
            "patristic-core",
            "hellenistic-imperial",
        ),
        default=["nt", "lxx", "classical-core"],
        help="Which canonical pre-parsed syntactic databases to build.",
    )
    parser.add_argument("--out-dir", type=Path, required=True, help="Output directory for .tar.gz archives.")
    parser.add_argument("--batch-size", type=int, default=32, help="Sentence batch size for grc-joint-v4.")
    parser.add_argument(
        "--limit-docs",
        type=int,
        default=0,
        help="Optional document cap per corpus for fast dry-run smoke testing (0 = full corpus).",
    )
    parser.add_argument(
        "--verify-parity",
        action="store_true",
        help="Verify GPU vs CPU agreement on a 10-sentence probe before running.",
    )
    args = parser.parse_args()

    args.out_dir.mkdir(parents=True, exist_ok=True)
    # Activate grc-joint-v4 + OOV lemma reranker + Schema-2 calibration registry.
    print("[Init] Activating grc-joint-v4 + OOV reranker (weighted) + Schema-2 calibration ...", flush=True)
    greek.use_neural_pipeline()
    greek.use_oov_lemma_reranker(config="weighted")
    greek.use_calibration_registry()
    active_m = greek.joint.active()
    print("[Init] Active providers:", _active_providers(active_m), flush=True)

    summary: dict[str, Any] = {}
    for key in args.corpora:
        summary[key] = build_one(
            key,
            out_dir=args.out_dir,
            batch_size=args.batch_size,
            limit_docs=args.limit_docs,
            verify_parity=args.verify_parity,
        )

    receipt_path = args.out_dir / "syntax-db-build-receipt.json"
    receipt_path.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(f"\n[Done] Wrote build receipt -> {receipt_path}", flush=True)


if __name__ == "__main__":
    main()
