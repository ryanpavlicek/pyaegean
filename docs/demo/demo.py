"""Thin JSON-returning showcase wrappers for the Pyodide browser demo (docs/demo/index.html).

Six pure-Python, zero-dependency cards demonstrate pyaegean client-side in the browser:
Greek NLP pipeline, metrical scansion across all 10 meters, Beta Code <-> Unicode,
Linear A wildcard sign search, Linear A accounting reconciliation, and the deciphered-
syllabary Greek bridge (Linear B & Cypriot).
"""

from __future__ import annotations

import json
from functools import lru_cache
from typing import Any

import aegean
from aegean import analysis, greek


def _json(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False)


def _has_greek(text: str) -> bool:
    return any("\u0370" <= ch <= "\u03ff" or "\u1f00" <= ch <= "\u1fff" for ch in text)


@lru_cache(maxsize=4)
def _load_bundled(name: str) -> aegean.Corpus:
    return aegean.load(name)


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


def lineara_balance(doc_id: str) -> str:
    """Reconcile KU-RO / PO-TO-KU-RO accounting totals on a Linear A tablet."""
    did = (doc_id or "").strip()
    if not did:
        return _json({"error": "Enter a Linear A tablet ID such as HT9b or HT13."})
    corpus = _load_bundled("lineara")
    doc = corpus.get(did)
    if doc is None:
        return _json({"error": f"Unknown Linear A tablet {did!r} (try HT9b, HT13, or HT88)."})
    checks = analysis.balance_check(doc)
    if not checks:
        return _json({"error": f"Tablet {doc.id} contains no KU-RO or PO-TO-KU-RO total."})
    rows = []
    for ch in checks:
        exact_diff = getattr(ch, "exact_difference", None)
        rows.append({
            "marker": ch.marker,
            "stated": ch.stated_total,
            "computed": ch.computed_sum,
            "difference": ch.difference,
            "items": ch.item_count,
            "balances": bool(ch.balances),
            "exact_difference": str(exact_diff) if exact_diff is not None else None,
            "exact_balances": getattr(ch, "exact_balances", None),
        })
    return _json({
        "id": doc.id,
        "site": doc.meta.site or "",
        "checks": rows,
        "note": "Exact fractional reconciliation separates exact integer/fraction sums from tolerance matches.",
    })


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
