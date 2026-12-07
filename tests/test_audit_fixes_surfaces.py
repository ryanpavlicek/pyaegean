"""Regression tests for CLI, TUI, REPL, completions, and MCP audit fixes."""

from __future__ import annotations

import asyncio
import csv
import gzip
import json
import re
import subprocess
import sys
import types
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest
import typer
from typer.testing import CliRunner

from aegean.cli import _build_app

runner = CliRunner()


def _app() -> Any:
    return _build_app()


_ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def _invoke(*args: str, env: dict[str, str] | None = None) -> Any:
    merged_env = {
        "COLUMNS": "160",
        "NO_COLOR": "1",
        "FORCE_COLOR": "",
        "TERM": "dumb",
        **(env or {}),
    }
    res = runner.invoke(_app(), list(args), env=merged_env)
    return types.SimpleNamespace(
        exit_code=res.exit_code,
        output=_ANSI_RE.sub("", res.output),
        stdout=_ANSI_RE.sub("", res.stdout),
        stderr=_ANSI_RE.sub("", getattr(res, "stderr", "") or ""),
        exception=res.exception,
        raw=res,
    )


# ── Task 1: CLI Part 1 ────────────────────────────────────────────────────────


def test_data_remove_rejects_name_with_all(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path))
    res = _invoke("data", "remove", "damos-corpus", "--all")
    assert res.exit_code == 1
    assert "--all" in res.output


def test_data_store_hides_sidecars_and_formats_human_sizes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from aegean.data import cache_dir

    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path))
    store = cache_dir()
    (store / "sample.bin").write_bytes(b"x" * 17_000)
    (store / "sample.bin.lock").write_text("", encoding="utf-8")
    (store / "sample.bin.sha256").write_text("deadbeef", encoding="utf-8")

    human = _invoke("data", "store")
    assert human.exit_code == 0, human.output
    assert "sample.bin" in human.output
    assert "17.0 kB" in human.output
    assert "0.0 MB" not in human.output
    assert ".lock" not in human.output
    assert ".sha256" not in human.output

    as_json = _invoke("data", "store", "--json")
    assert as_json.exit_code == 0, as_json.output
    payload = json.loads(as_json.stdout)
    assert payload["entries"] == [{"name": "sample.bin", "mb": 0.0}]


def test_data_module_does_not_evaluate_fetch_hints_at_import() -> None:
    import aegean.cli._data as data_mod

    assert "_FETCH_HINTS" not in data_mod.__dict__
    hints = data_mod._FETCH_HINTS
    assert isinstance(hints, dict)
    assert len(hints) > 0


def test_library_remove_rejects_targets_with_all(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path))
    res = _invoke("library", "remove", "nt-corpus", "--all")
    assert res.exit_code == 1
    assert "--all" in res.output


def test_library_install_explicit_targets_flags_and_dry_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path))

    bad_prof = _invoke("library", "install", "nt-corpus", "--profile", "core")
    assert bad_prof.exit_code == 1
    assert "--profile" in bad_prof.output

    bad_nc = _invoke("library", "install", "nt-corpus", "--exclude-nc")
    assert bad_nc.exit_code == 1
    assert "--exclude-nc" in bad_nc.output

    import aegean.library as lib_mod

    monkeypatch.setattr(
        lib_mod,
        "install",
        lambda *a, **kw: (_ for _ in ()).throw(AssertionError("dry-run must not install")),
    )
    dry_json = _invoke("library", "install", "nt-corpus", "--dry-run", "--json")
    assert dry_json.exit_code == 0, dry_json.output
    data = json.loads(dry_json.stdout)
    assert data["dry_run"] is True
    assert any(it["id"] == "nt-corpus" for it in data["targets"])

    dry_txt = _invoke("library", "install", "nt-corpus", "--dry-run")
    assert dry_txt.exit_code == 0, dry_txt.output
    assert "nt-corpus" in dry_txt.output


def test_library_limit_min_zero_and_help_categories() -> None:
    assert _invoke("library", "list", "--limit", "-5").exit_code != 0
    assert _invoke("library", "search", "Plato", "--limit", "-1").exit_code != 0

    for sub in ("list", "search"):
        h = _invoke("library", sub, "--help")
        assert h.exit_code == 0
        for cat in ("patristics", "classical", "byzantine"):
            assert cat in h.output


def test_review_merge_validates_csv_suffix_and_conflict_before_writing(tmp_path: Path) -> None:
    a_csv = tmp_path / "a.csv"
    b_csv = tmp_path / "b.csv"
    assert _invoke("review", "export", "greek", "-o", str(a_csv)).exit_code == 0
    assert _invoke("review", "export", "greek", "-o", str(b_csv)).exit_code == 0

    # Introduce conflicting reviewer edits on the first data row.
    def _edit_first(path: Path, reviewer: str, lemma_val: str) -> None:
        with path.open(encoding="utf-8-sig", newline="") as fh:
            rows = list(csv.DictReader(fh))
            fieldnames = list(rows[0].keys())
        rows[0]["reviewer"] = reviewer
        rows[0]["correct_lemma"] = lemma_val
        with path.open("w", encoding="utf-8-sig", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=fieldnames)
            w.writeheader()
            w.writerows(rows)

    _edit_first(a_csv, "alice", "ALPHA")
    _edit_first(b_csv, "bob", "BETA")

    bad_ext = _invoke(
        "review", "merge", str(a_csv), str(b_csv), "--corpus", "greek", "-o", str(tmp_path / "out.json"), "--json"
    )
    assert bad_ext.exit_code == 1
    assert ".csv" in bad_ext.output
    assert not (tmp_path / "out.json").exists()

    merged_out = tmp_path / "merged.csv"
    conflict_res = _invoke(
        "review", "merge", str(a_csv), str(b_csv), "--corpus", "greek", "-o", str(merged_out), "--on-conflict", "error"
    )
    assert conflict_res.exit_code == 1
    assert not merged_out.exists()

    conflict_json = _invoke(
        "review",
        "merge",
        str(a_csv),
        str(b_csv),
        "--corpus",
        "greek",
        "-o",
        str(merged_out),
        "--on-conflict",
        "error",
        "--json",
    )
    assert conflict_json.exit_code == 1
    assert not merged_out.exists()


def test_workbench_help_and_flush_on_startup() -> None:
    h = _invoke("workbench", "--help")
    assert h.exit_code == 0
    assert "cyprominoan" in h.output
    assert "cypro-minoan" not in h.output

    src = Path("src/aegean/cli/_workbench.py").read_text(encoding="utf-8")
    assert (
        'print(f"Serving the Linear A Research Workbench at {url}  (Ctrl+C to stop)", flush=True)'
        in src
    )


def test_tui_validates_review_paths_before_launching(tmp_path: Path) -> None:
    missing = tmp_path / "missing.csv"
    res = _invoke("tui", "--review", str(missing))
    assert res.exit_code == 1
    assert "not found" in res.output

    res_dir = _invoke("tui", "--review", str(tmp_path))
    assert res_dir.exit_code == 1
    assert "not a file" in res_dir.output


def test_bundle_create_accepts_sqlite_and_sqlite3(tmp_path: Path) -> None:
    import aegean
    from aegean.core.corpus import Corpus
    from aegean.db import to_sqlite

    base = aegean.load("lineara")
    corpus = Corpus(base.documents[:2], script_id=base.script_id, provenance=base.provenance)
    for ext in (".sqlite", ".sqlite3"):
        db_path = tmp_path / f"mini{ext}"
        bundle_path = tmp_path / f"bundle_{ext.lstrip('.')}.zip"
        to_sqlite(corpus, db_path)
        res = _invoke("bundle", "create", str(bundle_path), "-c", str(db_path))
        assert res.exit_code == 0, res.output
        assert bundle_path.is_file()


def test_doctor_corpus_help_and_doctor_csv_flattens_all_sections(tmp_path: Path) -> None:
    h = _invoke("doctor", "corpus", "--help")
    assert h.exit_code == 0
    collapsed = " ".join(h.output.split())
    assert ".md, .json, or .txt" in collapsed
    assert ".csv" not in collapsed

    out_csv = tmp_path / "doctor.csv"
    res = _invoke("doctor", "-o", str(out_csv))
    assert res.exit_code == 0, res.output
    with out_csv.open(encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert list(rows[0].keys()) == ["section", "name", "status", "detail"]
    sections = {r["section"] for r in rows}
    assert {"versions", "extras", "data_store", "models", "analysis_cache", "summary"} <= sections


def test_empty_result_csv_writes_cleanly(tmp_path: Path) -> None:
    out_csv = tmp_path / "empty.csv"
    res = _invoke("search", "lineara", "ZZZ-NO-SUCH-SIGN", "-o", str(out_csv))
    assert res.exit_code == 0, res.output
    assert out_csv.is_file()
    assert out_csv.read_text(encoding="utf-8") == ""


def test_corpus_fast_path_info_and_cite_on_collection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import aegean.cli._corpus as corpus_cli

    payload = {
        "_meta": {
            "format": "aegean-greek-collection/1",
            "collection_id": "classical-greek",
            "title": "Classical Greek Collection",
            "works_count": 3,
            "tokens_count": 12345,
            "license": "CC BY-SA 4.0",
            "source_repo": "https://example.org/ogc",
            "source_release": "v1.0",
        },
        "works": {},
    }
    gz_path = tmp_path / "classical-greek-corpus.json.gz"
    with gzip.open(gz_path, "wt", encoding="utf-8") as fh:
        json.dump(payload, fh)

    monkeypatch.setattr(
        corpus_cli,
        "load_corpus",
        lambda *a, **kw: (_ for _ in ()).throw(AssertionError("fast path must not call load_corpus")),
    )

    info_res = _invoke("info", str(gz_path), "--json")
    assert info_res.exit_code == 0, info_res.output
    info_data = json.loads(info_res.stdout)
    assert info_data["documents"] == 3
    assert info_data["tokens"] == 12345
    assert "Classical Greek Collection (3 works)" in info_data["source"]

    cite_res = _invoke("cite", str(gz_path), "--json")
    assert cite_res.exit_code == 0, cite_res.output
    cite_data = json.loads(cite_res.stdout)
    assert "Classical Greek Collection (3 works)" in cite_data["citation"]


def test_corpus_query_geo_json_output_and_validation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    q_out = tmp_path / "q.json"
    q_res = _invoke(
        "query", "lineara", "--where", "site-is=Haghia Triada", "-o", str(q_out), "--json"
    )
    assert q_res.exit_code == 0, q_res.output
    q_data = json.loads(q_res.stdout)
    assert q_data["path"] == str(q_out)
    assert q_data["written"] > 0
    assert q_out.is_file()

    bad_bool = _invoke("query", "lineara", "--where", "has-image=maybe")
    assert bad_bool.exit_code == 1
    assert "boolean" in bad_bool.output.lower()

    # Fake GeoDataFrame so geo -o --json is tested offline without requiring [geo].
    class _FakeGDF:
        def __len__(self) -> int:
            return 2

        def to_json(self) -> str:
            return '{"type":"FeatureCollection","features":[]}'

    import aegean.geo as geo_mod

    monkeypatch.setattr(geo_mod, "to_geodataframe", lambda c, level="site": _FakeGDF())
    monkeypatch.setattr(geo_mod, "word_distribution", lambda c, word: _FakeGDF())

    geo_out = tmp_path / "sites.geojson"
    g1 = _invoke("geo", "lineara", "-o", str(geo_out), "--json")
    assert g1.exit_code == 0, g1.output
    assert json.loads(g1.stdout) == {"written": 2, "path": str(geo_out)}

    geo_out2 = tmp_path / "word.geojson"
    g2 = _invoke("geo", "lineara", "--word", "KU-RO", "-o", str(geo_out2), "--json")
    assert g2.exit_code == 0, g2.output
    assert json.loads(g2.stdout) == {"written": 2, "path": str(geo_out2)}


def test_sign_uses_static_inventory_and_help_example(monkeypatch: pytest.MonkeyPatch) -> None:
    import aegean.cli._corpus as corpus_cli

    h = _invoke("sign", "--help")
    assert h.exit_code == 0
    assert "DA" in h.output and "KU" in h.output
    assert "AB01" not in h.output

    monkeypatch.setattr(
        corpus_cli,
        "load_corpus",
        lambda *a, **kw: (_ for _ in ()).throw(AssertionError("sign must not deserialize corpus")),
    )
    res = _invoke("sign", "lineara", "DA", "--json")
    assert res.exit_code == 0, res.output
    data = json.loads(res.stdout)
    assert data["label"] == "DA"
    assert data["phonetic"] == "da"


def test_import_rejects_workbench_and_epidoc_together(tmp_path: Path) -> None:
    sample = tmp_path / "sample.txt"
    sample.write_text("KU-RO 10\n", encoding="utf-8")
    res = _invoke(
        "import", str(sample), "--workbench", "--epidoc", "-o", str(tmp_path / "out.json")
    )
    assert res.exit_code == 1
    assert "--workbench" in res.output and "--epidoc" in res.output


def test_corpus_module_lazy_imports_io() -> None:
    code = (
        "import sys; import aegean.cli._corpus; "
        "assert 'aegean.io' not in sys.modules, 'aegean.io eagerly imported'; "
        "assert 'aegean.greek.joint' not in sys.modules, 'aegean.greek.joint eagerly imported'"
    )
    proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stderr


def test_find_and_viz_validation_and_bounds() -> None:
    bad_dim = _invoke("find", "λόγος", "lineara", "--dim", "999")
    assert bad_dim.exit_code == 1
    assert "128" in bad_dim.output

    assert _invoke("find", "KU-RO", "lineara", "--limit", "-1").exit_code != 0

    # Non-truncated search must not emit the `--limit ... for more hits` tip.
    small = _invoke("find", "PA-I-TO", "lineara", "--limit", "50", "--offline")
    assert small.exit_code == 0, small.output
    assert "for more hits" not in small.output

    # Offline error rewrites offline=True -> --offline.
    src = Path("src/aegean/cli/_search.py").read_text(encoding="utf-8")
    assert 'replace("offline=True", "--offline")' in src

    assert _invoke("plot", "freq", "lineara", "--top", "-1").exit_code != 0
    assert _invoke("plot", "freq", "lineara", "--top", "0").exit_code != 0
    viz_h = _invoke("plot", "--help")
    assert viz_h.exit_code == 0
    assert "signnet" in viz_h.output

    # Consistent min=0/min=1 bounds across corpus/analyze/greek/bible.
    assert _invoke("stats", "lineara", "--top", "-1").exit_code != 0
    assert _invoke("query", "lineara", "--limit", "-1").exit_code != 0
    assert _invoke("dispersion", "lineara", "--min-frequency", "0").exit_code != 0
    assert _invoke("keyness", "lineara", "--min-target", "0").exit_code != 0
    assert _invoke("analyze", "clusters", "lineara", "--min-size", "0").exit_code != 0
    assert _invoke("analyze", "hands", "lineara", "--min-docs", "0").exit_code != 0
    assert _invoke("greek", "rarity", "λόγος", "--top", "0").exit_code != 0
    assert _invoke("greek", "transliterate", "logos", "--limit", "-1").exit_code != 0
    assert _invoke("bible", "strongs", "love", "--search", "--limit", "-1").exit_code != 0


# ── Task 2: CLI Part 2 ────────────────────────────────────────────────────────


def test_analyze_cooccur_works_on_alphabetic_greek() -> None:
    res = _invoke("analyze", "cooccur", "greek", "λόγος", "--top", "5", "--json")
    assert res.exit_code == 0, res.output
    rows = json.loads(res.stdout)
    assert isinstance(rows, list) and len(rows) > 0


def test_bible_word_study_limit_zero_and_lxx_only(monkeypatch: pytest.MonkeyPatch) -> None:
    from aegean.greek import bible as bib
    from aegean.greek.bible._lxx import LxxHit
    from aegean.greek.bible._study import WordStudy

    ws = WordStudy(
        query="φῶς",
        lemma="φῶς",
        strongs="G5457",
        entry=None,
        roots={},
        lexicon_entries={},
        scope="Septuagint only",
        total_occurrences=0,
        by_book={},
        by_morph={},
        by_surface={},
        occurrences=(),
        lxx_total=3,
        lxx_scope="bundled LXX sample",
        lxx_by_book={"Gen": 3},
        lxx_occurrences=(
            LxxHit(ref="Gen 1:3", book="Gen", title="Genesis", section="Pentateuch", verse_text="καὶ εἶπεν ὁ θεός Γενηθήτω φῶς", matched_words=("φῶς",)),
            LxxHit(ref="Gen 1:4", book="Gen", title="Genesis", section="Pentateuch", verse_text="καὶ εἶδεν ὁ θεὸς τὸ φῶς", matched_words=("φῶς",)),
            LxxHit(ref="Gen 1:5", book="Gen", title="Genesis", section="Pentateuch", verse_text="καὶ ἐκάλεσεν ὁ θεὸς τὸ φῶς ἡμέραν", matched_words=("φῶς",)),
        ),
    )

    monkeypatch.setattr(bib, "word_study", lambda *a, **kw: ws)
    res = _invoke("bible", "word-study", "φῶς", "--limit", "0", "--offline")
    assert res.exit_code == 0, res.output
    assert "NT Occurrences" not in res.output
    assert "Gen 1:3" in res.output
    assert "Gen 1:4" in res.output
    assert "Gen 1:5" in res.output


def test_bible_search_lxx_transliteration_read_single_arg_and_json_out(tmp_path: Path) -> None:
    # Latin transliteration through bible search --corpus lxx on bundled LXX sample.
    lxx_res = _invoke("bible", "search", "theos", "--corpus", "lxx", "--offline", "--json")
    assert lxx_res.exit_code == 0, lxx_res.output
    lxx_data = json.loads(lxx_res.stdout)
    assert isinstance(lxx_data, list) and len(lxx_data) > 0

    # Single-arg passage `bible read "John 1:1-2"`.
    single = _invoke("bible", "read", "John 1:1-2", "--offline", "--json")
    assert single.exit_code == 0, single.output
    single_data = json.loads(single.stdout)
    assert single_data["book"] == "John"
    assert len(single_data["verses"]) == 2

    # `-o` + `--json` confirmation on `bible read`.
    out_json = tmp_path / "john.json"
    saved = _invoke("bible", "read", "John", "1:1-2", "--offline", "-o", str(out_json), "--json")
    assert saved.exit_code == 0, saved.output
    saved_data = json.loads(saved.stdout)
    assert saved_data == {"written": 1, "path": str(out_json)}
    assert out_json.is_file()

    # Unknown LXX book error points to CLI `aegean bible books lxx`, not Python `lxx_books()`.
    bad_lxx = _invoke("bible", "read", "NotABook", "1:1", "--lxx", "--offline")
    assert bad_lxx.exit_code == 1
    assert "lxx_books()" not in bad_lxx.output
    assert "aegean bible books lxx" in bad_lxx.output


def test_greek_lemmatize_neural_batching_and_too_long_error(monkeypatch: pytest.MonkeyPatch) -> None:
    from aegean import greek
    from aegean.greek import joint
    from aegean.greek.joint import NeuralInputTooLongError

    calls: list[tuple[str, bool]] = []

    class _FakeTok:
        def __init__(self, text: str, lemma: str) -> None:
            self.text = text
            self.lemma = lemma
            self.lemma_source = MagicMock(value="neural_edit")
            self.lemma_known = True

    def _fake_pipeline(text: str, *, parse: bool = True, **kw: Any) -> list[_FakeTok]:
        calls.append((text, parse))
        return [_FakeTok("λόγος", "λόγος"), _FakeTok("ἐστίν", "εἰμί")]

    monkeypatch.setattr(joint, "active", lambda: object())
    monkeypatch.setattr(greek, "pipeline", _fake_pipeline)
    res = _invoke("greek", "lemmatize", "λόγος ἐστίν", "--json")
    assert res.exit_code == 0, res.output
    assert calls == [("λόγος ἐστίν", False)]
    rows = json.loads(res.stdout)
    assert [r["lemma"] for r in rows] == ["λόγος", "εἰμί"]

    def _raise_too_long(text: str, **kw: Any) -> Any:
        raise NeuralInputTooLongError(input_tokens=600, analyzed_tokens=0, max_subwords=512)

    monkeypatch.setattr(greek, "pipeline", _raise_too_long)
    err = _invoke("greek", "lemmatize", "λόγος ἐστίν")
    assert err.exit_code == 1
    assert "512" in err.output


def test_greek_activate_skips_reload_when_already_active(monkeypatch: pytest.MonkeyPatch) -> None:
    import aegean.cli._greek as greek_cli
    from aegean import greek
    from aegean.greek import joint

    fake_model = MagicMock()
    fake_model.runtime_variant.label = "default"
    use_calls = 0

    def _fail_reload(*a: Any, **kw: Any) -> None:
        nonlocal use_calls
        use_calls += 1

    monkeypatch.setattr(joint, "active", lambda: fake_model)
    monkeypatch.setattr(greek, "use_neural_pipeline", _fail_reload)
    greek_cli._activate(neural=True)
    assert use_calls == 0


def test_greek_pre_validation_before_model_load_and_cli_flags(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import aegean.cli._greek as greek_cli

    monkeypatch.setattr(
        greek_cli,
        "_activate",
        lambda *a, **kw: (_ for _ in ()).throw(AssertionError("must validate before _activate")),
    )

    assert _invoke("greek", "eval", "bogus-target", "--neural").exit_code == 1
    assert _invoke("greek", "stream", str(tmp_path / "missing.jsonl")).exit_code == 1
    assert _invoke("greek", "parse", "   ", "--neural").exit_code == 1

    # handout exposes --neural / --parser; missing-forms exposes --treebank.
    handout_h = _invoke("greek", "handout", "--help")
    assert handout_h.exit_code == 0
    assert "--neural" in handout_h.output and "--parser" in handout_h.output

    mf_h = _invoke("greek", "missing-forms", "--help")
    assert mf_h.exit_code == 0
    assert "--treebank" in mf_h.output

    # accentuate --persistent without --lemma rejected.
    acc = _invoke("greek", "accentuate", "λυω", "--persistent")
    assert acc.exit_code == 1
    assert "--lemma" in acc.output

    # gloss --dict bogus fails before printing activating.
    gl = _invoke("greek", "gloss", "λόγος", "--dict", "bogusdict")
    assert gl.exit_code == 1
    assert "activating" not in gl.output.lower()

    # greek catalog --help uses homer (not sappho), and LSJ_OPT is removed.
    cat_h = _invoke("greek", "catalog", "--help")
    assert cat_h.exit_code == 0
    assert "homer" in cat_h.output.lower()
    assert "sappho" not in cat_h.output.lower()
    assert not hasattr(greek_cli, "LSJ_OPT")


def test_greek_sandhi_alternatives_index_semantic_status_and_work_json(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from aegean import greek

    s_json = _invoke("greek", "sandhi", "ἐστίν", "--json")
    assert s_json.exit_code == 0, s_json.output
    assert json.loads(s_json.stdout)["alternatives"] == ["ἐστί"]

    s_txt = _invoke("greek", "sandhi", "ἐστίν")
    assert s_txt.exit_code == 0, s_txt.output
    assert "alt: ἐστί" in s_txt.output

    # Bare `greek index-semantic --status` without positional corpus target.
    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path))
    st = _invoke("greek", "index-semantic", "--status", "--json")
    assert st.exit_code == 0, st.output
    st_data = json.loads(st.stdout)
    assert st_data["indexes"] == []
    assert "backend" in st_data

    # `greek work ... -o out.json --json` emits JSON confirmation.
    import aegean
    from aegean.core.corpus import Corpus

    base = aegean.load("greek")
    mini = Corpus(base.documents[:1], script_id=base.script_id, provenance=base.provenance)
    monkeypatch.setattr(greek, "load_work", lambda *a, **kw: mini)
    w_out = tmp_path / "iliad.json"
    w_res = _invoke("greek", "work", "tlg0012.tlg001", "-o", str(w_out), "--json")
    assert w_res.exit_code == 0, w_res.output
    assert json.loads(w_res.stdout) == {"written": 1, "path": str(w_out), "work": "tlg0012.tlg001"}
    assert w_out.is_file()


# ── Task 3: TUI screens markup=False ──────────────────────────────────────────


def test_tui_screens_disable_rich_markup_for_leiden_and_tags() -> None:
    from textual.app import App
    from textual.widgets import Static

    from aegean.tui.screens.corpus import CorpusBrowserScreen
    from aegean.tui.screens.data import DataStoreScreen
    from aegean.tui.screens.greek import GreekWorkbenchScreen
    from aegean.tui.screens.works import WorksScreen

    async def _check() -> None:
        # 1. GreekWorkbenchScreen: Leiden `[/]` must not crash, and `[unresolved]` / `[dodson]` survive verbatim.
        class _GreekApp(App[None]):
            def on_mount(self) -> None:
                self.push_screen(GreekWorkbenchScreen())

        async with _GreekApp().run_test() as pilot:
            scr = pilot.app.screen
            assert isinstance(scr, GreekWorkbenchScreen)
            for wid in (
                "#greek-pipeline",
                "#greek-lexicon",
                "#greek-scansion",
                "#greek-syllables",
                "#greek-ipa",
            ):
                widget = scr.query_one(wid, Static)
                widget.update("Leiden [/] and [unresolved] and [dodson]")
                rendered = str(widget.render())
                assert "[/]" in rendered
                assert "[unresolved]" in rendered
                assert "[dodson]" in rendered

        # 2. CorpusBrowserScreen #corpus-status
        class _State:
            selected_corpus = None

        class _CorpusApp(App[None]):
            state = _State()

            def set_corpus(self, cid: str) -> None:
                self.state.selected_corpus = cid

            def set_doc(self, did: str) -> None:
                pass

            def on_mount(self) -> None:
                self.push_screen(CorpusBrowserScreen())

        async with _CorpusApp().run_test() as pilot:
            w = pilot.app.screen.query_one("#corpus-status", Static)
            w.update("0 of 10 documents match id '[/]' [restored]")
            rendered = str(w.render())
            assert "[/]" in rendered and "[restored]" in rendered

        # 3. WorksScreen #works-status
        class _WorksApp(App[None]):
            def on_mount(self) -> None:
                self.push_screen(WorksScreen())

        async with _WorksApp().run_test() as pilot:
            w = pilot.app.screen.query_one("#works-status", Static)
            w.update("could not fetch [/]: [error]")
            rendered = str(w.render())
            assert "[/]" in rendered and "[error]" in rendered

        # 4. DataStoreScreen #data-status
        class _DataApp(App[None]):
            def on_mount(self) -> None:
                self.push_screen(DataStoreScreen())

        async with _DataApp().run_test() as pilot:
            w = pilot.app.screen.query_one("#data-status", Static)
            w.update("status [/] [ok]")
            rendered = str(w.render())
            assert "[/]" in rendered and "[ok]" in rendered

    asyncio.run(_check())


# ── Task 4: MCP server tools ──────────────────────────────────────────────────


def test_mcp_greek_and_bible_input_validation_and_docstrings() -> None:
    from aegean.core.catalog import CORPORA
    from aegean.data import _REMOTE
    from aegean.mcp import _bible as mcp_bible
    from aegean.mcp import _corpora as mcp_corpora
    from aegean.mcp import _greek as mcp_greek

    # greek_work uses _looks_like_path (catches ~, .., .conllu, existing repo file) without false positives on titles.
    for path_like in ("~/work", "..", "treebank.conllu", "pyproject.toml"):
        res = mcp_greek.greek_work(path_like)
        assert "error" in res and "filesystem path" in res["error"], path_like

    title_res = mcp_greek.greek_work("Ἰλιάς")
    assert "error" in title_res
    assert "filesystem path" not in title_res["error"]

    # koine_gloss rejects non-string cleanly.
    bad_koine = mcp_greek.koine_gloss(123)  # type: ignore[arg-type]
    assert "error" in bad_koine and "string" in bad_koine["error"]

    # greek_transliterate validates limit & documents modes.
    doc = mcp_greek.greek_transliterate.__doc__ or ""
    assert "'auto'" in doc and "'phonetic'" in doc and "'betacode'" in doc
    assert "error" in mcp_greek.greek_transliterate("logos", limit=-1)
    assert "error" in mcp_greek.greek_transliterate("logos", limit=True)
    assert "error" in mcp_greek.greek_transliterate(123)  # type: ignore[arg-type]
    zero_res = mcp_greek.greek_transliterate("logos", limit=0)
    assert zero_res["suggestions"] == []
    big_res = mcp_greek.greek_transliterate("a", limit=999)
    assert len(big_res["suggestions"]) <= 50

    # biblical_strongs, biblical_word_study, biblical_lxx, biblical_commentary reject negative/bool limit.
    assert "error" in mcp_bible.biblical_strongs("love", search=True, limit=-1)
    assert "error" in mcp_bible.biblical_strongs("love", search=True, limit=True)
    assert "error" in mcp_bible.biblical_strongs(123)  # type: ignore[arg-type]
    assert "error" in mcp_bible.biblical_word_study("G3056", limit=-1)
    assert "error" in mcp_bible.biblical_word_study("G3056", limit=False)
    assert "error" in mcp_bible.biblical_word_study(123)  # type: ignore[arg-type]
    assert "error" in mcp_bible.biblical_lxx("Gen", query="θεός", limit=-1)
    assert "error" in mcp_bible.biblical_commentary("John", limit=-1)

    # _corpora.py docstrings match live corpus and dataset counts.
    assert str(len(CORPORA)) in (mcp_corpora.list_corpora.__doc__ or "")
    assert str(len(CORPORA)) in (mcp_corpora.corpus_info.__doc__ or "")
    assert str(len(CORPORA)) in (mcp_corpora.corpus_diagnose.__doc__ or "")
    assert str(len(CORPORA)) in (mcp_corpora.search_text.__doc__ or "")
    assert str(len(_REMOTE)) in (mcp_corpora.data_status.__doc__ or "")


# ── Task 5: REPL & Completions ────────────────────────────────────────────────


def test_completions_and_repl_sync(monkeypatch: pytest.MonkeyPatch) -> None:
    import aegean.cli._complete as comp
    import aegean.cli._repl as repl_mod
    import aegean.library as lib_mod

    # library remove excludes unremovable collection:* works.
    fake_items = [
        MagicMock(id="ogc0001", title="Iliad", removable=True, source="collection:classical-greek"),
        MagicMock(id="damos-corpus", title="DAMOS", removable=True, source="remote:damos-corpus"),
        MagicMock(id="lineara", title="Linear A", removable=False, source="bundled"),
    ]
    monkeypatch.setattr(lib_mod, "list_items", lambda **kw: fake_items)
    rm_ids = [item_id for item_id, _ in comp._library_remove_choices()]
    assert "damos-corpus" in rm_ids
    assert "ogc0001" not in rm_ids
    assert "lineara" not in rm_ids

    # --mode and --profile option completions.
    grp = typer.main.get_command(_app())
    tr_modes = {c.insert for c in comp.complete_line(grp, "greek transliterate logos --mode ")}
    assert tr_modes == {"auto", "phonetic", "betacode"}
    tr_short = {c.insert for c in comp.complete_line(grp, "greek transliterate logos -m ")}
    assert tr_short == {"auto", "phonetic", "betacode"}

    ai_modes = {c.insert for c in comp.complete_line(grp, "ai translate logos --mode ")}
    assert ai_modes == {"morphology", "full", "lemma", "none"}

    setup_profiles = {c.insert for c in comp.complete_line(grp, "setup --profile ")}
    assert setup_profiles == {"core", "scholar", "all"}
    setup_short = {c.insert for c in comp.complete_line(grp, "setup -p ")}
    assert setup_short == {"core", "scholar", "all"}

    lib_profiles = {c.insert for c in comp.complete_line(grp, "library install --all --profile ")}
    assert lib_profiles == {"core", "scholar", "all"}

    # _CORPUS_FIRST synced between REPL and completions.
    assert repl_mod._CORPUS_FIRST == comp._CORPUS_FIRST_PATHS
    for expected in (
        ("doctor", "corpus"),
        ("analyze", "hand"),
        ("analyze", "dossiers"),
        ("greek", "missing-forms"),
        ("review", "export"),
        ("review", "apply"),
        ("db", "add"),
    ):
        assert expected in repl_mod._CORPUS_FIRST

    # REPL must not inject session corpus into `greek handout --text ...`.
    assert repl_mod._with_session_corpus(["greek", "handout", "--text", "λόγος"], "lineara") == [
        "greek",
        "handout",
        "--text",
        "λόγος",
    ]
    assert repl_mod._with_session_corpus(["doctor", "corpus"], "lineara") == [
        "doctor",
        "corpus",
        "lineara",
    ]

    # Updated counts in _complete.py.
    lxx_desc = dict(comp._find_target_choices())["lxx"]
    assert "56" in lxx_desc
    cats = dict(comp._library_category_choices())
    assert "8" in cats["bible"]
    assert "6" in cats["classical"]
    assert "6" in cats["model"]
    assert "1,701" in cats["work"]
