"""Round-trip with linearaworkbench: to_workbench / from_workbench_export."""

from __future__ import annotations

import json

import pytest

from aegean.core.corpus import Corpus
from aegean.io import from_workbench_export, to_workbench


@pytest.fixture()
def small_corpus() -> Corpus:
    return Corpus.from_records(
        [
            {
                "id": "X1",
                "lines": [["KU-RO", "10"], ["PA-I-TO"]],
                "translations": ["total", "", ""],
                "meta": {
                    "site": "Haghia Triada",
                    "support": "tablet",
                    "scribe": "Scribe 1",
                    "findspot": "Magazine",
                    "period": "LMIB",
                    "name": "X1 name",
                },
            },
            {"id": "X2", "words": ["A-DU"]},
        ],
        script_id="lineara",
    )


def test_to_workbench_emits_full_record_shape(small_corpus: Corpus) -> None:
    records = to_workbench(small_corpus)
    assert [r["id"] for r in records] == ["X1", "X2"]
    r = records[0]
    assert r["site"] == "Haghia Triada"
    assert r["context"] == "LMIB"  # the workbench's name for the period field
    assert r["name"] == "X1 name"
    assert r["words"] == ["KU-RO", "10", "PA-I-TO"]
    assert r["lines"] == [["KU-RO", "10"], ["PA-I-TO"]]
    assert r["translations"] == ["total", "", ""]
    # every workbench field is present so the app needs no special-casing
    for key in (
        "scribe", "findspot", "glyphs", "transcription",
        "facsimileImages", "images", "imageRights", "imageRightsURL",
    ):
        assert key in r
    # documents without metadata fall back to the id as the display name
    assert records[1]["name"] == "X2"


def test_to_workbench_writes_json(tmp_path, small_corpus: Corpus) -> None:
    out = tmp_path / "corpus.json"
    records = to_workbench(small_corpus, out)
    on_disk = json.loads(out.read_text(encoding="utf-8"))
    assert on_disk == records


def test_round_trip_preserves_text_and_metadata(small_corpus: Corpus) -> None:
    back = from_workbench_export(to_workbench(small_corpus))
    assert len(back) == len(small_corpus)
    for orig, rt in zip(small_corpus, back):
        assert rt.id == orig.id
        assert [t.text for t in rt.tokens] == [t.text for t in orig.tokens]
        assert [[t.text for t in line] for line in rt.line_tokens] == [
            [t.text for t in line] for line in orig.line_tokens
        ]
        assert rt.meta.site == orig.meta.site
        assert rt.meta.period == orig.meta.period
        assert rt.translations == orig.translations


def test_from_workbench_export_accepts_schema_v1_object(tmp_path) -> None:
    export = {
        "_meta": {
            "tool": "Linear A Research Workbench",
            "schemaVersion": 1,
            "exportedAt": "2026-06-12T00:00:00Z",
            "scopeSummary": "Haghia Triada",
        },
        "inscriptions": [
            {
                "id": "HT13",
                "site": "Haghia Triada",
                "period": "LMIB",
                "words": ["KA-U-DE-TA", "KU-RO"],
                "glyphs": "\U00010613",
                "transcription": "KA-U-DE-TA KU-RO",
                "facsimileImages": ["images/HT13.png"],
                "images": ["photos/HT13.jpg"],
                "derived": {"balance": {"ok": True}},  # ignored
            }
        ],
    }
    path = tmp_path / "export.json"
    path.write_text(json.dumps(export), encoding="utf-8")

    corpus = from_workbench_export(path)
    assert len(corpus) == 1
    doc = corpus.get("HT13")
    assert doc is not None
    assert [t.text for t in doc.tokens] == ["KA-U-DE-TA", "KU-RO"]
    assert doc.meta.period == "LMIB"
    assert doc.glyphs == "\U00010613"
    assert doc.transcription == "KA-U-DE-TA KU-RO"
    # facsimile + photo references merge into meta.images
    assert doc.meta.images == ("images/HT13.png", "photos/HT13.jpg")
    # the export's own metadata is visible in the provenance
    assert "schema v1" in corpus.provenance.source
    assert "scope: Haghia Triada" in corpus.provenance.source


def test_from_workbench_export_rejects_non_exports() -> None:
    with pytest.raises(ValueError, match="inscriptions"):
        from_workbench_export({"foo": 1})
    with pytest.raises(ValueError, match="without an id"):
        from_workbench_export([{"words": ["A"]}])


def test_bundled_lineara_round_trips_through_workbench_shape() -> None:
    corpus = Corpus.load("lineara")
    records = to_workbench(corpus)
    assert len(records) == len(corpus)
    ht13 = next(r for r in records if r["id"] == "HT13")
    doc = corpus.get("HT13")
    assert doc is not None
    assert ht13["words"] == [t.text for t in doc.tokens]
    assert ht13["images"] == list(doc.meta.images)
    back = from_workbench_export(records)
    assert len(back) == len(corpus)
    rt = back.get("HT13")
    assert rt is not None
    assert [t.text for t in rt.tokens] == [t.text for t in doc.tokens]


def test_workbench_bundle_provenance_round_trip_across_scripts(tmp_path) -> None:
    from aegean.core.provenance import Provenance
    from aegean.io import to_workbench_bundle

    # 1. Bundled Linear A carries bundled=True, datasetId="lineara", GORILA source/edition
    bundled_la = Corpus.load("lineara")
    bundled_env = to_workbench_bundle(bundled_la)
    meta_la = bundled_env["_meta"]
    assert meta_la["script"] == "lineara"
    assert meta_la["bundled"] is True
    assert meta_la["datasetId"] == "lineara"
    assert "GORILA" in meta_la["corpusSource"]
    assert meta_la["edition"]
    assert meta_la["rights"] == meta_la["license"]
    rt_bundled = from_workbench_export(bundled_env)
    assert rt_bundled.script_id == "lineara"
    assert "workbench_bundled=true" in rt_bundled.provenance.notes
    assert "dataset_id=lineara" in rt_bundled.provenance.notes
    assert "GORILA" in rt_bundled.provenance.source
    assert to_workbench_bundle(rt_bundled)["_meta"]["bundled"] is True

    # 2. Custom Linear A NEVER gets bundled=True from script=="lineara" alone
    custom_bare = Corpus.from_records(
        [{"id": "CUST1", "words": ["A-TA-I-301-WA-JA"]}],
        script_id="lineara",
    )
    custom_bare_env = to_workbench_bundle(custom_bare)
    assert custom_bare_env["_meta"]["script"] == "lineara"
    assert custom_bare_env["_meta"]["bundled"] is False
    assert custom_bare_env["_meta"]["datasetId"] == ""
    assert "GORILA" not in custom_bare_env["_meta"]["corpusSource"]
    rt_bare = from_workbench_export(custom_bare_env)
    assert rt_bare.script_id == "lineara"
    assert "workbench_bundled=false" in rt_bare.provenance.notes
    assert "GORILA" not in rt_bare.provenance.source
    assert rt_bare.provenance.url == ""

    custom_attributed = Corpus.from_records(
        [{"id": "FIELD1", "words": ["KU-RO", "5"]}],
        script_id="lineara",
        provenance=Provenance(
            source="Field Excavation Notebook 2026",
            citation="Excavation Preliminary Report I",
            license="CC BY 4.0",
            url="https://example.org/field-corpus",
        ),
    )
    custom_attr_env = to_workbench_bundle(custom_attributed, dataset_id="field-2026")
    assert custom_attr_env["_meta"]["bundled"] is False
    assert custom_attr_env["_meta"]["datasetId"] == "field-2026"
    assert custom_attr_env["_meta"]["corpusSource"] == "Field Excavation Notebook 2026"
    assert custom_attr_env["_meta"]["edition"] == "Excavation Preliminary Report I"
    assert custom_attr_env["_meta"]["rights"] == "CC BY 4.0"
    assert custom_attr_env["_meta"]["license"] == "CC BY 4.0"
    assert custom_attr_env["_meta"]["sourceUrl"] == "https://example.org/field-corpus"
    rt_attr = from_workbench_export(custom_attr_env)
    assert rt_attr.provenance.source == "Field Excavation Notebook 2026"
    assert rt_attr.provenance.citation == "Excavation Preliminary Report I"
    assert rt_attr.provenance.license == "CC BY 4.0"
    assert rt_attr.provenance.url == "https://example.org/field-corpus"
    assert "dataset_id=field-2026" in rt_attr.provenance.notes
    assert "workbench_bundled=false" in rt_attr.provenance.notes

    # 3. Linear B, Cypriot Syllabic, and Cypro-Minoan carry script + datasetId + bundled=False
    for script_name in ("linearb", "cypriot", "cyprominoan"):
        c = Corpus.load(script_name)
        out_path = tmp_path / f"{script_name}_bundle.json"
        env = to_workbench_bundle(c, out_path)
        m = env["_meta"]
        assert m["script"] == script_name
        assert m["bundled"] is False
        assert m["datasetId"] == script_name
        assert "GORILA" not in m["corpusSource"]
        rt = from_workbench_export(out_path)
        assert rt.script_id == script_name
        assert len(rt) == len(c)
        assert "workbench_bundled=false" in rt.provenance.notes
        assert f"dataset_id={script_name}" in rt.provenance.notes
        assert "GORILA" not in rt.provenance.source
        assert str(tmp_path) not in rt.provenance.source

    # 4. DAMOS-attributed Linear B infers datasetId="damos"
    damos_like = Corpus.from_records(
        [{"id": "PY Ta 641", "words": ["ti-ri-po-de", "2"]}],
        script_id="linearb",
        provenance=Provenance(
            source="DAMOS Database of Mycenaean at Oslo",
            citation="DAMOS 2026",
            license="CC BY-NC-SA 4.0",
        ),
    )
    damos_env = to_workbench_bundle(damos_like)
    assert damos_env["_meta"]["script"] == "linearb"
    assert damos_env["_meta"]["datasetId"] == "damos"
    assert damos_env["_meta"]["bundled"] is False
    assert damos_env["_meta"]["rights"] == "CC BY-NC-SA 4.0"


def test_unlabelled_legacy_array_does_not_claim_bundled_gorila() -> None:
    legacy_array = [
        {"id": "REC1", "words": ["KU-RO", "3"], "site": "Custom Site"},
    ]
    corpus = from_workbench_export(legacy_array)
    assert corpus.script_id == "lineara"
    assert corpus.provenance.source == "unlabelled workbench inscription array"
    assert "GORILA" not in corpus.provenance.source
    assert corpus.provenance.license == ""
    assert corpus.provenance.url == ""
    assert "workbench_bundled=false" in corpus.provenance.notes


def test_workbench_provenance_strips_local_paths_credentials_and_queries(tmp_path) -> None:
    from aegean.cli._workbench import _load_corpus_payload
    from aegean.core.provenance import Provenance
    from aegean.io import to_workbench_bundle

    leaky = Corpus.from_records(
        [{"id": "L1", "words": ["A-DU"]}],
        script_id="lineara",
        provenance=Provenance(
            source=(
                "Private dump from /home/alice/secret/tablets.json and "
                r"C:\Users\alice\Desktop\corpus.json and file:///etc/passwd"
            ),
            citation="Draft \\\\fileserver\\share\\draft.json edition",
            license="CC BY 4.0 https://user:secret@example.org/lic?token=xyz#frag",
            url="https://user:pass@example.org/corpus/export.json?api_key=12345#top",
        ),
    )
    bundle = to_workbench_bundle(leaky, dataset_id="/home/alice/secret/corpus.json")
    meta = bundle["_meta"]
    serialized = json.dumps(bundle)
    for forbidden in (
        "/home/alice",
        "C:\\Users\\alice",
        "file://",
        "/etc/passwd",
        "fileserver",
        "user:secret",
        "user:pass",
        "token=xyz",
        "api_key=12345",
        "#top",
        "#frag",
    ):
        assert forbidden not in serialized, f"leaked {forbidden!r} into workbench bundle"
    assert meta["datasetId"] == ""
    assert meta["sourceUrl"] == "https://example.org/corpus/export.json"

    # Also verify CLI _load_corpus_payload never leaks a local file path into datasetId or source.
    private_dir = tmp_path / "private_researcher_dir"
    private_dir.mkdir()
    local_json = private_dir / "my_custom_tablets.json"
    Corpus.from_records(
        [{"id": "P1", "words": ["PA-I-TO"]}],
        script_id="lineara",
    ).to_json(local_json)

    payload_bytes, script_id = _load_corpus_payload(str(local_json))
    assert script_id == "lineara"
    payload_text = payload_bytes.decode("utf-8")
    payload = json.loads(payload_text)
    assert str(private_dir) not in payload_text
    assert "my_custom_tablets.json" not in payload_text
    assert payload["_meta"]["datasetId"] == ""
    assert payload["_meta"]["bundled"] is False

    # And reading a workbench export from a private path never leaks the path into provenance.
    export_path = private_dir / "export.json"
    export_path.write_text(
        json.dumps(
            {
                "_meta": {
                    "schemaVersion": 1,
                    "script": "lineara",
                    "dataset": "custom-field",
                    "corpusSource": "Survey /Users/bob/private/file.json notes",
                    "edition": "Preliminary",
                    "license": "CC BY 4.0",
                    "sourceUrl": "https://bob:pw@example.org/survey?secret=1",
                    "bundled": False,
                },
                "inscriptions": [{"id": "S1", "words": ["KU-RO"]}],
            }
        ),
        encoding="utf-8",
    )
    loaded = from_workbench_export(export_path)
    assert str(private_dir) not in loaded.provenance.source
    assert "/Users/bob" not in loaded.provenance.source
    assert "bob:pw" not in loaded.provenance.url
    assert "secret=1" not in loaded.provenance.url
    assert loaded.provenance.url == "https://example.org/survey"
    assert "dataset_id=custom-field" in loaded.provenance.notes
    assert "workbench_bundled=false" in loaded.provenance.notes

