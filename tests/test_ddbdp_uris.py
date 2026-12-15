"""DDbDP papyri.info harvest map and corpus-builder metadata notes.

Covers the surviving repo-side DDbDP URI harvest parser (``scripts/build_ddbdp_uri_map.py``)
and the corpus builder's ``DDb <hybrid>`` note emission (``scripts/build_ddbdp_corpus.py``).
"""

from __future__ import annotations

import gzip
import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import aegean.data as data

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import build_ddbdp_corpus  # noqa: E402
import build_ddbdp_uri_map as urimap  # noqa: E402

# Real stem -> hybrid pairs harvested from github.com/papyri/idp.data (every form the ddb-hybrid
# takes): a plain key, a division-suffixed key (underscore is part of the number), a dotted-series
# + empty-volume key (the ambiguous ``;;`` case), and a dotted-series-with-volume key.
_FIXTURE_MAP = {
    "bgu.1.100": "bgu;1;100",
    "aegyptus.103.69_1": "aegyptus;103;69_1",
    "p.alex.giss.47": "p.alex.giss;;47",
    "p.lond.4.1610": "p.lond;4;1610",
    "o.narm.72": "o.narm;;72",
}


# ── harvest: parsing + gzip round-trip ──────────────────────────────────────────
def test_parse_grep_line_extracts_stem_and_hybrid() -> None:
    line = (
        'HEAD:DDB_EpiDoc_XML/bgu/bgu.1/bgu.1.100.xml:12:'
        '            <idno type="ddb-hybrid">bgu;1;100</idno>'
    )
    assert urimap.parse_grep_line(line) == ("bgu.1.100", "bgu;1;100")


def test_parse_grep_line_unescapes_entities_and_ignores_non_hits() -> None:
    # an XML entity in the idno is unescaped; a line without a ddb-hybrid idno yields None
    amp = 'HEAD:DDB_EpiDoc_XML/x/x.1/x.1.1.xml:3:<idno type="ddb-hybrid">a&amp;b;1;1</idno>'
    assert urimap.parse_grep_line(amp) == ("x.1.1", "a&b;1;1")
    assert urimap.parse_grep_line("HEAD:DDB_EpiDoc_XML/y.xml:1:<title>y</title>") is None


def test_harvest_map_and_gzip_roundtrip(tmp_path: Path) -> None:
    grep = "\n".join(
        f'HEAD:DDB_EpiDoc_XML/a/{stem}.xml:12:<idno type="ddb-hybrid">{hybrid}</idno>'
        for stem, hybrid in _FIXTURE_MAP.items()
    )
    harvested = urimap.harvest_map(grep)
    assert harvested == _FIXTURE_MAP

    gz = tmp_path / "m.json.gz"
    with gzip.open(gz, "wt", encoding="utf-8") as f:
        json.dump(dict(sorted(harvested.items())), f, ensure_ascii=False)
    assert data.load_gzip_json(gz) == _FIXTURE_MAP  # the fetch layer's reader round-trips it


# ── the builder-note change (build_ddbdp_corpus._metadata) ────────────────────────
def _synthetic_ddb_root(hybrid: str = "bgu;1;100", tm: str = "8875") -> ET.Element:
    """A minimal DDB EpiDoc TEI header carrying a ddb-hybrid + TM idno."""
    tei = "http://www.tei-c.org/ns/1.0"
    xml = (
        f'<TEI xmlns="{tei}"><teiHeader><fileDesc><publicationStmt>'
        f'<idno type="ddb-hybrid">{hybrid}</idno>'
        f'<idno type="TM">{tm}</idno>'
        f'</publicationStmt></fileDesc></teiHeader></TEI>'
    )
    return ET.fromstring(xml)


def test_builder_metadata_emits_ddb_note() -> None:
    meta = build_ddbdp_corpus._metadata(_synthetic_ddb_root(), "bgu.1.100")
    assert "DDb bgu;1;100" in meta.notes
    assert "TM 8875" in meta.notes
    # the DDb note precedes the TM note (additive, first in the tuple)
    assert meta.notes.index("DDb bgu;1;100") < meta.notes.index("TM 8875")


def test_builder_metadata_no_hybrid_no_ddb_note() -> None:
    tei = "http://www.tei-c.org/ns/1.0"
    root = ET.fromstring(
        f'<TEI xmlns="{tei}"><teiHeader><fileDesc><publicationStmt>'
        f'<idno type="TM">42</idno></publicationStmt></fileDesc></teiHeader></TEI>'
    )
    meta = build_ddbdp_corpus._metadata(root, "x.1.1")
    assert not any(n.startswith("DDb ") for n in meta.notes)
    assert "TM 42" in meta.notes
