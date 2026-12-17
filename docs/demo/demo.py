"""Thin JSON-returning showcase wrappers for the Pyodide browser demo (docs/demo/index.html).

Twelve pure-Python, zero-dependency cards demonstrate pyaegean client-side in the browser:
ten Ancient Greek tools (NLP pipeline, word morphology/prosody/IPA, Koine glossing,
metrical scansion across 10 meters, predictive Latin-to-Greek typing, Beta Code <-> Unicode,
crasis/elision sandhi resolution, manuscript nomina sacra expansion, the bundled 1,778-work
catalog, and EpiDoc TEI XML epigraphy) plus two Aegean syllabic script showcases (Linear A
sign-pattern search and the Linear B / Cypriot Greek bridge).
"""

from __future__ import annotations

import json
import tempfile
from functools import lru_cache
from pathlib import Path
from typing import Any

import aegean
from aegean import analysis, greek
from aegean import io as aio
from aegean.greek import bible


def _json(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False)


def _has_greek(text: str) -> bool:
    return any("\u0370" <= ch <= "\u03ff" or "\u1f00" <= ch <= "\u1fff" for ch in text)


@lru_cache(maxsize=4)
def _load_bundled(name: str) -> aegean.Corpus:
    return aegean.load(name)


def _ensure_dodson() -> None:
    if greek.koine.active() is None:
        greek.use_dodson()


def greek_pipeline(text: str) -> str:
    """Run the dependency-free offline Greek pipeline (token, UPOS, lemma, evidence class)."""
    s = (text or "").strip()
    if not s:
        return _json({"error": "Enter an Ancient Greek sentence."})
    records = greek.pipeline(s)
    return _json([
        {
            "text": r.text,
            "upos": r.upos,
            "lemma": r.lemma,
            "source": r.lemma_source.value,
            "review": bool(r.review_recommended),
        }
        for r in records
    ])


def greek_word(word: str) -> str:
    """Analyze a single Greek word: syllables, accent class, Attic/Koine IPA, and parses."""
    w = (word or "").strip()
    if not w or not _has_greek(w):
        return _json({"error": "Enter a polytonic Ancient Greek word (e.g. ἄνθρωπος or λόγος)."})
    syls = list(greek.syllabify(w))
    acc = greek.accentuation(w)
    parses = []
    for a in greek.analyze(w)[:8]:
        feats = [
            x
            for x in (a.tense, a.voice, a.mood, a.person, a.case, a.number, a.gender, a.degree)
            if x
        ]
        parses.append({
            "lemma": a.lemma,
            "pos": a.pos,
            "features": " ".join(feats),
            "certain": bool(a.lemma_certain),
        })
    return _json({
        "word": w,
        "syllables": syls,
        "accent": acc.classification,
        "accent_type": acc.accent_type,
        "ipa_attic": greek.to_ipa(w, "attic"),
        "ipa_koine": greek.to_ipa(w, "koine"),
        "analyses": parses,
    })


def koine_gloss(text: str) -> str:
    """Gloss Greek words offline using the bundled Dodson Koine lexicon."""
    s = (text or "").strip()
    if not s or not _has_greek(s):
        return _json({"error": "Enter Ancient or Koine Greek text (e.g. ἐν ἀρχῇ ἦν ὁ λόγος)."})
    _ensure_dodson()
    records = greek.pipeline(s)
    rows = []
    for r in records:
        if r.upos == "PUNCT" or not _has_greek(r.text):
            continue
        gloss = greek.gloss_nt(r.text) or greek.gloss_nt(r.lemma) or ""
        rows.append({
            "text": r.text,
            "lemma": r.lemma,
            "gloss": gloss,
        })
    if not rows:
        return _json({"error": "No Greek words found to gloss."})
    return _json({"words": rows, "matched": sum(1 for row in rows if row["gloss"])})


def greek_scan(line: str, meter: str = "hexameter") -> str:
    """Scan a Greek verse line across epic, elegiac, dramatic, or Aeolic lyric meters."""
    s = (line or "").strip()
    if not s:
        return _json({"error": "Enter a Greek verse line."})
    valid_meters = {"hexameter", "pentameter", "trimeter", *greek.AEOLIC_LINES}
    if meter not in valid_meters:
        return _json({"error": f"Unknown meter {meter!r}."})
    try:
        sc = greek.scan_line(s, meter)
    except greek.ScansionError as exc:
        return _json({"scans": False, "meter": meter, "reason": str(exc)})
    return _json({
        "scans": True,
        "meter": sc.meter,
        "pattern": sc.pattern,
        "feet": [f.name for f in sc.feet],
        "syllables": list(sc.syllables),
        "quantities": list(sc.quantities),
        "caesura": sc.caesura,
        "ambiguous": sc.ambiguous,
    })


def greek_transliterate(query: str, limit: int = 8) -> str:
    """Suggest ranked polytonic Ancient Greek words from Latin typing."""
    q = (query or "").strip()
    if not q:
        return _json({"error": "Type Latin letters (e.g. anthr, logos, or basileus)."})
    _ensure_dodson()
    hits = greek.suggest_greek(q, limit=limit)
    if not hits:
        return _json({"error": f"No Greek suggestions matched {q!r}."})
    return _json({
        "query": q,
        "suggestions": [
            {
                "greek": h.greek,
                "lemma": h.lemma,
                "gloss": h.gloss,
                "exact": bool(h.exact),
            }
            for h in hits
        ],
    })


def betacode(text: str) -> str:
    """Convert Beta Code -> Unicode polytonic Greek, or Unicode Greek -> Beta Code."""
    s = (text or "").strip()
    if not s:
        return _json({"error": "Enter Beta Code (e.g. mh=nin) or Unicode Greek."})
    if _has_greek(s):
        bc = greek.unicode_to_betacode(s)
        return _json({"direction": "unicode_to_betacode", "unicode": s, "betacode": bc})
    uni = greek.betacode_to_unicode(s)
    return _json({"direction": "betacode_to_unicode", "betacode": s, "unicode": uni})


def greek_sandhi(token: str) -> str:
    """Resolve Ancient Greek crasis and elision into underlying words."""
    tok = (token or "").strip()
    if not tok or not _has_greek(tok):
        return _json({"error": "Enter a Greek crasis or elided form (e.g. κἀγώ, τοὐναντίον, or δ’)."})
    res = greek.resolve_sandhi(tok)
    return _json({
        "surface": res.surface,
        "kind": res.kind,
        "words": list(res.words),
        "uncertain": bool(res.uncertain),
        "note": res.note,
    })


def nomina_sacra(text: str) -> str:
    """Expand early Greek Biblical manuscript nomina sacra abbreviations."""
    s = (text or "").strip()
    if not s:
        return _json({"error": "Enter Greek text containing manuscript abbreviations (e.g. θς, κς, or πνα)."})
    expanded, changes = bible.expand_nomina_sacra(s)
    if not changes:
        return _json({"error": "No standard nomina sacra abbreviations found (try θς, κς, ιης χρς, or πνα)."})
    return _json({
        "input": s,
        "expanded": expanded,
        "expansions": list(changes),
    })


def work_catalog(query: str, limit: int = 12) -> str:
    """Search the bundled offline catalog of 1,778 Perseus and First1KGreek works."""
    q = (query or "").strip()
    if not q:
        return _json({"error": "Enter an author, title, or TLG ID (e.g. Homer, Sophocles, or tlg0012.tlg001)."})
    hits = greek.catalog(q)
    if not hits:
        return _json({"error": f"No catalog works matched {q!r}."})
    return _json({
        "query": q,
        "total": len(hits),
        "works": [
            {
                "id": w["id"],
                "author": w.get("author", ""),
                "title": w.get("title", ""),
                "greek_title": w.get("greek_title", ""),
                "source": w.get("source", ""),
            }
            for w in hits[:limit]
        ],
    })


def epidoc_read(xml_text: str) -> str:
    """Parse an EpiDoc TEI XML inscription and report per-token editorial status."""
    raw = (xml_text or "").strip()
    if not raw or "<" not in raw:
        return _json({"error": "Paste an EpiDoc TEI XML snippet."})
    try:
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "inscription.xml"
            p.write_text(raw, encoding="utf-8")
            corpus = aio.from_epidoc(p)
    except Exception as exc:
        return _json({"error": f"Could not parse EpiDoc XML: {exc}"})
    if not corpus.documents:
        return _json({"error": "No edition document found in the EpiDoc XML."})
    doc = corpus.documents[0]
    tokens = [{"text": t.text, "status": t.status.name} for t in doc.tokens]
    if not tokens:
        return _json({"error": "No edition tokens found inside <div type='edition'>."})
    return _json({"id": doc.id, "token_count": len(tokens), "tokens": tokens})


def lineara_search(pattern: str, limit: int = 30) -> str:
    """Wildcard sign-sequence search over the bundled Linear A corpus."""
    pat = (pattern or "").strip()
    if not pat:
        return _json({"error": "Enter a sign pattern such as KU-*-RO or JA-SA-*."})
    corpus = _load_bundled("lineara")
    matches = [
        {"word": w, "count": n}
        for w, n in corpus.word_frequencies()
        if analysis.word_matches_sign_pattern(w, pat)
    ][:limit]
    return _json({"pattern": pat, "total_hits": sum(m["count"] for m in matches), "matches": matches})


def bridge(script: str, word: str) -> str:
    """Bridge a deciphered Linear B or Cypriot syllabic word to Ancient Greek."""
    sc = (script or "").strip().lower()
    w = (word or "").strip()
    if not w:
        return _json({"error": "Enter a transliterated syllabic word (e.g. po-me or pa-si-le-u-se)."})
    if sc == "linearb":
        from aegean.scripts.linearb.lexicon import gloss, greek_reading
    elif sc == "cypriot":
        from aegean.scripts.cypriot.lexicon import gloss, greek_reading
    else:
        return _json({"error": f"Script must be 'linearb' or 'cypriot'; got {script!r}."})
    reading = greek_reading(w)
    if reading is None:
        return _json({"error": f"{w!r} has no attested Greek reading in the bundled {sc} lexicon."})
    return _json({"script": sc, "word": w, "greek": reading[0], "gloss": gloss(w) or reading[1]})
