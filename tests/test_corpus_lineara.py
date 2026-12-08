"""The headline data-layer contract for Linear A."""

import hashlib
import json

import aegean
from aegean.core.model import ReadingStatus, TokenKind
from aegean.data import load_bundled_json

# The upstream's erased/illegible-sign placeholder (see lineara/loader.py).
_ERASED = "\U0001076B"


def test_recovered_apparatus_counts():
    """The apparatus signal the bundled data carries, now interpreted. These
    counts pin the recovery — change them only with a corresponding data/loader
    change."""
    c = aegean.load("lineara")
    lost = [t for d in c for t in d.tokens if t.status is ReadingStatus.LOST]
    unclear = [t for d in c for t in d.tokens if t.status is ReadingStatus.UNCLEAR]
    assert len(lost) == 552      # standalone erased-sign runs → text not preserved
    assert len(unclear) == 120   # damaged-at-break words + bracketed uncertain readings
    assert all(t.kind is TokenKind.UNKNOWN for t in lost)
    docs_with_apparatus = sum(
        1 for d in c if any(t.status is not ReadingStatus.CERTAIN for t in d.tokens)
    )
    assert docs_with_apparatus == 366


def test_apparatus_token_semantics():
    c = aegean.load("lineara")
    # a bracketed uncertain ligature reads UNCLEAR but keeps its kind
    vir = next(t for t in c.get("HT7a").tokens if "[" in t.text)
    assert vir.text == "VIR+[?]"
    assert vir.kind is TokenKind.LOGOGRAM and vir.status is ReadingStatus.UNCLEAR
    # a standalone erased-sign token is LOST
    erased = next(t for d in c for t in d.tokens if t.text == _ERASED)
    assert erased.status is ReadingStatus.LOST
    # a word damaged at a break is UNCLEAR, and the marker is not a sign label
    damaged = next(
        t for d in c for t in d.tokens
        if _ERASED in t.text and t.text.replace(_ERASED, "")
    )
    assert damaged.status is ReadingStatus.UNCLEAR
    assert all(_ERASED not in s for s in damaged.signs)
    # a tablet ruling dash is a separator, not an unknown word
    dash = next(t for d in c for t in d.tokens if t.text == "—")
    assert dash.kind is TokenKind.SEPARATOR and dash.status is ReadingStatus.CERTAIN


def test_load_count_and_inventory():
    c = aegean.load("lineara")
    assert len(c) == 1721
    assert c.script_id == "lineara"
    inv = c.sign_inventory
    assert inv is not None
    # The inventory covers the full Unicode Linear A repertoire (~340 signs); 97 of them are
    # read signs (source != "ucd"): 95 transliteration-aligned + the standalone-attested ZE/ZO,
    # of which 50 carry an assigned sound value (68 are AB-shared by the Unicode chart); the
    # rest are UCD-derived.
    assert len(inv) > 300
    assert sum(1 for s in inv if s.attrs.get("source") != "ucd") == 97
    assert all(s.phonetic is None for s in inv if s.attrs.get("source") == "ucd")


def test_filter_and_word_frequencies():
    c = aegean.load("lineara")
    ht = c.filter(site="Haghia Triada")
    assert 0 < len(ht) < len(c)
    assert all(d.meta.site == "Haghia Triada" for d in ht)

    freqs = c.word_frequencies()
    assert freqs
    assert freqs[0][1] >= freqs[-1][1]  # sorted descending
    assert freqs[0][1] > 1              # the top word recurs


def test_registered_and_provenance_and_export():
    assert "lineara" in aegean.registered_scripts()
    c = aegean.load("lineara")
    assert "GORILA" in c.provenance.source
    assert c.provenance.cite()  # non-empty formatted citation

    d = c.to_dict()
    assert d["_meta"]["documentCount"] == 1721
    assert d["_meta"]["scriptId"] == "lineara"
    assert len(d["documents"]) == 1721


def test_tokenize_classifies_kinds():
    la = aegean.get_script("lineara")
    toks = la.tokenize("KU-RO 5 GRA")
    kinds = [t.kind.value for t in toks]
    assert kinds == ["word", "numeral", "logogram"]
    assert toks[0].signs == ("KU", "RO")


def test_manifest_parity_with_workbench():
    """The bundled corpus matches the manifest stamped by the linearaworkbench
    corpus build: same record count, same sha256 over the canonical projection
    of the shared fields. The workbench verifies the identical checksum on its
    side, so the two projects' copies of this corpus cannot drift apart
    silently — whichever side drifts fails its own CI."""
    manifest = load_bundled_json("lineara", "manifest.json")
    recs = load_bundled_json("lineara", "inscriptions.json")
    assert len(recs) == manifest["inscriptionCount"]
    projection = [{k: r.get(k) for k in manifest["parityFields"]} for r in recs]
    canonical = json.dumps(projection, ensure_ascii=False, separators=(",", ":"))
    sha = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    assert sha == manifest["paritySha256"]


def test_image_references_drive_has_image():
    """Every bundled inscription carries its facsimile/photograph references
    (paths only, never binaries), so the `has-image` query field behaves
    exactly as it does in the workbench over the same corpus."""
    from aegean.analysis import FilterRow

    c = aegean.load("lineara")
    assert all(d.meta.images for d in c)
    assert all(isinstance(p, str) and p for d in c for p in d.meta.images)
    results = c.query([FilterRow("has-image", True)])
    assert len(results.inscriptions) == len(c)


def test_ab21_ab22_errata_corrections():
    """Verify Tsirkas (2026) D4 + roundel AB21 (OVIS) / AB22 (CAP) errata across all 16 documents."""
    c = aegean.load("lineara")
    for doc_id in ("HT132", "HT136a", "KN28a", "ZA9", "ZA26a", "ZA26b", "HTWc3024"):
        doc = c.get(doc_id)
        texts = [t.text for t in doc.tokens]
        assert "*21F" in texts and "*22F" not in texts, doc_id
        assert "ewe" in doc.translations and "she-goat" not in doc.translations, doc_id
        assert "\U00010610" in doc.glyphs and "\U00010613" not in doc.glyphs, doc_id
        assert "\U00010613" not in doc.transcription, doc_id

    za22 = c.get("ZA22")
    za22_texts = [t.text for t in za22.tokens]
    assert "*21F" in za22_texts and "*21M" in za22_texts
    assert "*22F" not in za22_texts and "*22M" not in za22_texts
    assert "\U00010613" not in za22.glyphs and "\U00010614" not in za22.glyphs

    for doc_id in ("HT38", "KHWc2063"):
        doc = c.get(doc_id)
        texts = [t.text for t in doc.tokens]
        assert "QI" in texts and "CAP" not in texts, doc_id
        assert "sheep" in doc.translations and "goat" not in doc.translations, doc_id
        assert "\U0001060F" in doc.glyphs and "\U00010612" not in doc.glyphs, doc_id
        assert "\U0001060F" in doc.transcription and "\U00010612" not in doc.transcription, doc_id

    for doc_id in ("HT20", "HT64", "KH6", "KNWc29"):
        doc = c.get(doc_id)
        texts = [t.text for t in doc.tokens]
        assert "*22M" in texts and "*21M" not in texts, doc_id
        assert "he-goat" in doc.translations and "ram" not in doc.translations, doc_id
        assert "\U00010614" in doc.glyphs and "\U00010611" not in doc.glyphs, doc_id
        assert "\U00010614" in doc.transcription and "\U00010611" not in doc.transcription, doc_id

    ph31a = c.get("PH(?)31a")
    ph31a_texts = [t.text for t in ph31a.tokens]
    assert "*22F" not in ph31a_texts
    assert ph31a_texts.count("*21F") == 2 and ph31a_texts.count("*21M") == 2
    assert "\U00010613" not in ph31a.glyphs

    ph31b = c.get("PH(?)31b")
    ph31b_texts = [t.text for t in ph31b.tokens]
    assert ph31b_texts[6] == "*22M" and ph31b.translations[6] == "he-goat"
    assert ph31b_texts[19] == "A-MI-DA-O"
    assert ph31b_texts[20] == "*21M" and ph31b.translations[20] == "ram"

    # Uninverted controls remain untouched
    assert "CAP" in [t.text for t in c.get("HTWc3014").tokens]
    assert "ZU-*22F-DI" in [t.text for t in c.get("HT101").tokens]
    assert "QI" in [t.text for t in c.get("KHWc2102").tokens]
