"""Richer load_work TEI citation addressing: Stephanus/Bekker milestone ranges,
classicist shorthand ranges (17a-c, 1447a8-15), and alphanumeric verse lines (1.50a).
"""

from __future__ import annotations

import pytest

from aegean.scripts.greek.perseus import canonical_citation, parse_tei_work

STEPHANUS = """<?xml version="1.0" encoding="UTF-8"?>
<TEI xmlns="http://www.tei-c.org/ns/1.0">
  <teiHeader><fileDesc><titleStmt>
    <title xml:lang="grc">Ἀπολογία</title>
    <author>Πλάτων</author>
  </titleStmt></fileDesc>
  <encodingDesc><refsDecl n="CTS">
    <cRefPattern n="section" matchPattern="(\\w+)"
      replacementPattern="#xpath(/tei:TEI/tei:text/tei:body/tei:div/tei:div[@n='$1'])"/>
  </refsDecl></encodingDesc></teiHeader>
  <text><body>
    <div type="edition" xml:lang="grc" n="urn:cts:greekLit:tlg0059.tlg002.test-grc1">
      <div type="textpart" subtype="section" n="17">
        <p><milestone unit="page" resp="Stephanus" n="17"/>
          <milestone unit="section" resp="Stephanus" n="17a"/> ἄλφα πρῶτον.
          <milestone unit="section" resp="Stephanus" n="17b"/> βῆτα δεύτερον.
          <milestone unit="section" resp="Stephanus" n="17c"/> γάμμα τρίτον.</p>
      </div>
      <div type="textpart" subtype="section" n="18">
        <p><milestone unit="page" resp="Stephanus" n="18"/>
          <milestone unit="section" resp="Stephanus" n="18a"/> δέλτα τέταρτον.
          <milestone unit="section" resp="Stephanus" n="18b"/> ἔψιλον πέμπτον.</p>
      </div>
    </div>
  </body></text>
</TEI>
""".encode("utf-8")

BEKKER = """<?xml version="1.0" encoding="UTF-8"?>
<TEI xmlns="http://www.tei-c.org/ns/1.0">
  <teiHeader><fileDesc><titleStmt>
    <title xml:lang="grc">Περὶ ποιητικῆς</title>
    <author>Ἀριστοτέλης</author>
  </titleStmt></fileDesc>
  <encodingDesc><refsDecl n="CTS">
    <cRefPattern n="subchapter" matchPattern="(\\w+).(\\w+)"
      replacementPattern="#xpath(/tei:TEI/tei:text/tei:body/tei:div/tei:div[@n='$1']/tei:div[@n='$2'])"/>
    <cRefPattern n="chapter" matchPattern="(\\w+)"
      replacementPattern="#xpath(/tei:TEI/tei:text/tei:body/tei:div/tei:div[@n='$1'])"/>
  </refsDecl></encodingDesc></teiHeader>
  <text><body>
    <div type="edition" xml:lang="grc" n="urn:cts:greekLit:tlg0086.tlg034.test-grc1">
      <div type="textpart" subtype="chapter" n="1">
        <div type="textpart" subtype="subchapter" n="1">
          <p><milestone unit="page" resp="Bekker" n="1447a"/>
            <milestone unit="line" resp="Bekker" n="8"/> ὀκτὼ γραμμή.
            <milestone unit="line" resp="Bekker" n="10"/> δέκα γραμμή.</p>
        </div>
        <div type="textpart" subtype="subchapter" n="2">
          <p><milestone unit="line" resp="Bekker" n="15"/> δεκαπέντε γραμμή.
            <milestone unit="page" resp="Bekker" n="1447b"/>
            <milestone unit="line" resp="Bekker" n="8"/> ὀκτὼβητα γραμμή.
            <milestone unit="line" resp="Bekker" n="10"/> δεκαβητα γραμμή.</p>
        </div>
      </div>
    </div>
  </body></text>
</TEI>
""".encode("utf-8")

ALPHANUM_VERSE = """<?xml version="1.0" encoding="UTF-8"?>
<TEI xmlns="http://www.tei-c.org/ns/1.0">
  <teiHeader><fileDesc><titleStmt>
    <title xml:lang="grc">Τραγῳδία</title>
    <author>Ποιητής</author>
  </titleStmt></fileDesc>
  <encodingDesc><refsDecl n="CTS">
    <cRefPattern n="line" matchPattern="(\\w+).(\\w+)" replacementPattern="x/l"/>
    <cRefPattern n="book" matchPattern="(\\w+)" replacementPattern="x"/>
  </refsDecl></encodingDesc></teiHeader>
  <text><body>
    <div type="edition" xml:lang="grc" n="urn:cts:greekLit:test.verse">
      <div type="textpart" subtype="book" n="1">
        <l n="50">πεντήκοντα πρῶτος</l>
        <l n="50a">πεντήκοντα ἄλφα</l>
        <l n="50b">πεντήκοντα βῆτα</l>
        <l n="51">πεντήκοντα εἷς</l>
      </div>
    </div>
  </body></text>
</TEI>
""".encode("utf-8")


def _text(doc: object) -> str:
    return " ".join(t.text for t in doc.tokens)  # type: ignore[attr-defined]


def test_stephanus_milestone_range_same_page_and_shorthand() -> None:
    _, _, full = parse_tei_work(STEPHANUS, "tlg0059.tlg002", ref="17a-17b")
    _, _, short = parse_tei_work(STEPHANUS, "tlg0059.tlg002", ref="17a-b")
    for docs in (full, short):
        assert len(docs) == 1
        txt = _text(docs[0])
        assert "ἄλφα" in txt and "βῆτα" in txt
        assert "γάμμα" not in txt and "δέλτα" not in txt


def test_stephanus_milestone_range_crosses_page_div_boundary() -> None:
    _, _, docs = parse_tei_work(STEPHANUS, "tlg0059.tlg002", ref="17b-18a")
    assert len(docs) == 1
    assert docs[0].id == "tlg0059.tlg002:17b-18a"
    txt = _text(docs[0])
    assert "ἄλφα" not in txt
    assert "βῆτα" in txt and "γάμμα" in txt and "δέλτα" in txt
    assert "ἔψιλον" not in txt


def test_bekker_milestone_ranges_full_and_shorthand() -> None:
    _, _, rng = parse_tei_work(BEKKER, "tlg0086.tlg034", ref="1447a8-1447a10")
    _, _, short = parse_tei_work(BEKKER, "tlg0086.tlg034", ref="1447a8-10")
    for docs in (rng, short):
        txt = _text(docs[0])
        assert "ὀκτὼ" in txt and "δέκα" in txt
        assert "δεκαπέντε" not in txt and "ὀκτὼβητα" not in txt

    # Cross-page Bekker line range
    _, _, cross = parse_tei_work(BEKKER, "tlg0086.tlg034", ref="1447a15-1447b8")
    txt_c = _text(cross[0])
    assert "δεκαπέντε" in txt_c and "ὀκτὼβητα" in txt_c
    assert "δέκα" not in txt_c and "δεκαβητα" not in txt_c

    # Whole Bekker page range
    _, _, pages = parse_tei_work(BEKKER, "tlg0086.tlg034", ref="1447a-1447b")
    txt_p = _text(pages[0])
    assert "ὀκτὼ" in txt_p and "δεκαβητα" in txt_p


def test_descending_milestone_ranges_rejected() -> None:
    with pytest.raises(ValueError, match="descending"):
        parse_tei_work(STEPHANUS, "tlg0059.tlg002", ref="17c-17a")
    with pytest.raises(ValueError, match="descending"):
        parse_tei_work(STEPHANUS, "tlg0059.tlg002", ref="17c-a")
    with pytest.raises(ValueError, match="descending"):
        parse_tei_work(BEKKER, "tlg0086.tlg034", ref="1447b8-1447a10")
    with pytest.raises(ValueError, match="descending"):
        parse_tei_work(BEKKER, "tlg0086.tlg034", ref="1447a15-8")


def test_milestone_range_with_missing_endpoint_errors_cleanly() -> None:
    with pytest.raises(ValueError, match="selected no text"):
        parse_tei_work(STEPHANUS, "tlg0059.tlg002", ref="17a-17z")
    with pytest.raises(ValueError, match="selected no text"):
        parse_tei_work(BEKKER, "tlg0086.tlg034", ref="1447a8-99")


def test_alphanumeric_verse_line_and_ranges() -> None:
    _, _, single = parse_tei_work(ALPHANUM_VERSE, "w", ref="1.50a")
    assert len(single) == 1 and len(single[0].lines) == 1
    assert "ἄλφα" in _text(single[0]) and "πρῶτος" not in _text(single[0])

    _, _, subrng = parse_tei_work(ALPHANUM_VERSE, "w", ref="1.50a-1.50b")
    _, _, subshort = parse_tei_work(ALPHANUM_VERSE, "w", ref="1.50a-b")
    for docs in (subrng, subshort):
        assert len(docs[0].lines) == 2
        txt = _text(docs[0])
        assert "ἄλφα" in txt and "βῆτα" in txt
        assert "πρῶτος" not in txt and "εἷς" not in txt

    _, _, mixed = parse_tei_work(ALPHANUM_VERSE, "w", ref="1.50-1.50b")
    assert len(mixed[0].lines) == 3

    with pytest.raises(ValueError, match="descending"):
        parse_tei_work(ALPHANUM_VERSE, "w", ref="1.50b-1.50a")
    with pytest.raises(ValueError, match="unavailable"):
        parse_tei_work(ALPHANUM_VERSE, "w", ref="1.50z")


def test_canonical_citation_preserves_milestone_range() -> None:
    assert (
        canonical_citation("tlg0059.tlg002", "17a-18a", "Plato", "Apology")
        == "Plato, Apology 17a-18a"
    )
