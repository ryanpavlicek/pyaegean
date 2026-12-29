"""Library protocol tests use tiny deterministic releases and no Internet."""

import gzip
import hashlib
import json

import pytest

import aegean
from aegean import _agl_store as store
from aegean import agl, data, library


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True).encode()


def make_snapshot(server, key="new.work", text="ἄνθρωπος"):
    def put(obj, catalog=False):
        raw = encode(obj)
        sha = hashlib.sha256(raw).hexdigest()
        server[store.object_name(sha, catalog=catalog)] = gzip.compress(raw, mtime=0)
        return dict(sha256=sha, size=len(raw))

    greek = put(
        [["1.1", text, "a.html#g"], ["1.1", "β", "a.html#g2"], ["2.1", "", "b.html#missing"]]
    )
    eng = put({"rows": [[0, "human text", "1.1–2.1"]], "after": {"1.1": {"1.2": "English only"}}})
    ai = put({"rows": [[1, "draft", "", {"verification": "edition_differs"}]]})
    info = dict(
        author="Test",
        title="Λόγος",
        license="PD",
        credit="Example",
        collection="Test",
        url="https://ancientgreeklibrary.github.io/classical/book/index.html",
        greek={**greek, "count": 3},
        primary="editor",
        translations={
            "editor": {**eng, "count": 1, "kind": "human", "license": "PD", "wholeOnly": True},
            "ai": {**ai, "count": 1, "kind": "ai", "model": "test"},
        },
    )
    works = {key: dict(info, id=key, work_id=key)}
    for num in range(2):
        name = f"collection:ogc{num}"
        works[name] = dict(info, id=name, work_id=f"ogc{num}", cts="tlg1234.tlg001")
    index = put({"schema": 1, "works": works}, True)
    server["latest.json"] = encode(dict(schema=1, release=index["sha256"], size=index["size"]))
    return index["sha256"]


@pytest.fixture
def remote(monkeypatch, tmp_path):
    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path))
    server = {}
    make_snapshot(server)
    calls = []

    def fake(name, *args):
        calls.append(name)
        return server[name]

    monkeypatch.setattr(store, "_get", fake)
    return server, calls


def test_edition_selection_and_provenance(remote):
    server, calls = remote
    assert len(agl.search("λογος")) == 3
    assert len(calls) == 2
    r = agl.fetch("agl:new.work", translation="human")
    assert r.translation == "editor" and r.after["1.1"]["1.2"] == "English only"
    assert len(calls) == 4
    corpus = aegean.open("agl:new.work", ref="1", translation="editor", offline=True)
    first, second = corpus.documents
    assert first.id != second.id and first.source_text == "ἄνθρωπος"
    assert first.translations == ["human text"] and not second.translations
    assert first.tokens[0].annotations["ref"] == "1.1" and first.tokens[0].alignment
    assert "Translation range: 1.1–2.1" in first.meta.notes
    assert corpus.provenance.data_version == r.release
    assert "wholeOnly" in corpus.provenance.notes[-1]
    assert all(not doc.translations for doc in aegean.read_corpus("agl:new.work").documents)
    assert len(calls) == 4
    draft = aegean.open("agl:new.work", translation="ai").documents[1]
    assert "AI draft" in draft.translations[0] and "edition_differs" in str(draft.meta.notes)
    with pytest.raises(ValueError, match="Available"):
        agl.fetch("new.work", translation="missing")
    with pytest.raises(ValueError, match="Ambiguous"):
        agl.fetch("agl:tlg1234.tlg001")
    assert agl.lookup("ogc0")["id"] == "collection:ogc0"


def test_automatic_discovery_pins_and_offline(remote, monkeypatch):
    server, calls = remote
    old = agl.fetch("new.work")
    new_pin = make_snapshot(server, "future", "λέγω")
    assert agl.fetch("future").release == new_pin
    assert old.release != new_pin
    assert agl.lookup("future", offline=True)["id"] == "future"
    with pytest.raises(KeyError):
        agl.lookup("future", release=old.release)
    count = len(calls)
    assert agl.fetch("new.work", offline=True, release=old.release).greek == old.greek
    assert len(calls) == count
    with pytest.raises(ValueError):
        agl.catalog(release="../bad")
    old.path.write_bytes(b"broken")
    with pytest.raises(data.DataNotAvailableError, match="corrupt"):
        agl.fetch("new.work", release=old.release, offline=True)
    assert len(calls) == count
    assert agl.fetch("new.work", release=old.release).greek == old.greek
    assert agl.lookup("future", offline=True)["id"] == "future"


def test_failure_keeps_last_good_catalog_and_content(remote):
    server, calls = remote
    r = agl.fetch("new.work")
    remote_path = store.object_name(r.work["greek"]["sha256"])
    server[remote_path] = b"wrong"
    with pytest.raises(data.DataNotAvailableError, match="size mismatch"):
        agl.fetch("new.work", force=True)
    server["latest.json"] = encode({"schema": 1, "release": "../oops", "size": 23})
    with pytest.raises(data.DataNotAvailableError):
        agl.refresh()
    assert agl.fetch("new.work", offline=True).greek == r.greek
    assert agl.catalog(offline=True)[r.work["id"]] == r.work


def test_discovery_and_manager(remote, tmp_path):
    server, calls = remote
    assert library.search("Rhetorius")
    assert not calls
    assert library.search("agl:new.work")[0].source == "agl"
    assert library.search("new.work")[0].open_spec == "agl:new.work"
    assert not library.get_item("agl:new.work").installed
    result = library.install("agl:new.work")[0]
    assert result.status == "installed"
    assert library.get_item("agl:new.work").installed
    assert str(data.fetch("agl:new.work")) == result.path
    assert library.install("agl:new.work")[0].status == "already_installed"
    assert agl.fetch("new.work", offline=True).path.is_file()
    with pytest.raises(data.DataNotAvailableError):
        agl.catalog(offline=True, root=tmp_path / "isolated")
    with pytest.raises(ValueError, match="Ambiguous"):
        library.get_item("agl:tlg1234.tlg001")
    assert library.get_item("tlg0012.tlg001").source != "agl"


def test_bad_size_pin_and_offline_empty(remote, tmp_path):
    server, calls = remote
    with pytest.raises(data.DataNotAvailableError):
        agl.fetch("new.work", offline=True)
    assert not (tmp_path / "pyaegean").exists()
    assert not calls
    release = json.loads(server["latest.json"])["release"]
    assert data.fetch("agl:new.work", version=release).is_file()
    assert "latest.json" not in calls
    assert not (store.directory(None) / "latest.json").exists()
    with pytest.raises(ValueError, match="size"):
        store._decode(gzip.compress(b"x" * 8192), "0" * 64, 4)


def test_install_pin_never_resolves_latest(remote):
    server, calls = remote
    old = json.loads(server["latest.json"])["release"]
    make_snapshot(server, "replacement", "βίβλος")
    assert library.install("agl:new.work", version=old)[0].status == "installed"
    assert "latest.json" not in calls
    assert (
        library.remove("agl:new.work", version=old)[0].status == "failed"
    )  # two other editions share it
    assert "latest.json" not in calls
    assert agl.fetch("new.work", offline=True, release=old).greek[0][1] == "ἄνθρωπος"


def test_removal_protects_unrelated_files(remote):
    r = agl.fetch("new.work")
    untouched = r.path.parent / "notes.txt"
    untouched.write_text("mine")
    assert library.summary()["categories"]["agl"]["bytes"] == r.path.stat().st_size
    assert any(item.id == "agl:" for item in library.remove(remove_all=True))
    assert not r.path.exists()
    assert untouched.read_text() == "mine"


def test_native_crosswalk_requires_identifier_and_collection_agreement(remote):
    server, calls = remote
    make_snapshot(server, "nt:John")
    pointer = json.loads(server["latest.json"])
    index = store.object_name(pointer["release"], catalog=True)
    catalog = json.loads(gzip.decompress(server[index]))
    work = catalog["works"]["nt:John"]
    work["work_id"] = "John"
    catalog["works"]["other:John"] = dict(work, id="other:John")
    raw = encode(catalog)
    sha = hashlib.sha256(raw).hexdigest()
    server[store.object_name(sha, catalog=True)] = gzip.compress(raw)
    links = agl.crosswalk(release=sha)
    assert links["nt:John"]["dataset"] == "nt-corpus"
    assert not links["other:John"]["dataset"]
    assert len(calls) == 1
