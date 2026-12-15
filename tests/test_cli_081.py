"""CLI commands added for the 0.8.1 features: gloss-nt, export sqlite + --level,
db build/search, and corpus discoverability."""

from __future__ import annotations

from pathlib import Path

from typer.testing import CliRunner

from aegean.cli import _build_app
from aegean.core.corpus import Corpus

runner = CliRunner()


def _run(*args: str) -> object:
    return runner.invoke(_build_app(), list(args))


def test_bible_strongs_word() -> None:
    r = _run("bible", "strongs", "λόγος", "--offline")
    assert r.exit_code == 0 and "word" in r.output.lower()


def test_bible_strongs_number() -> None:
    r = _run("bible", "strongs", "G3056", "--offline")
    assert r.exit_code == 0 and "word" in r.output.lower()


def test_bible_strongs_unknown_exits_1() -> None:
    assert _run("bible", "strongs", "zzznotgreek", "--offline").exit_code == 1


def test_export_sqlite(tmp_path: Path) -> None:
    out = tmp_path / "c.db"
    r = _run("export", "lineara", "-f", "sqlite", "-o", str(out))
    assert r.exit_code == 0 and out.exists()
    assert len(Corpus.from_sql(out)) == 1721


def test_export_csv_word_level(tmp_path: Path) -> None:
    out = tmp_path / "c.csv"
    r = _run("export", "lineara", "-f", "csv", "--level", "word", "-o", str(out))
    assert r.exit_code == 0 and out.exists() and out.stat().st_size > 0


def test_db_build_and_search(tmp_path: Path) -> None:
    db = tmp_path / "la.db"
    assert _run("db", "build", "lineara", "-o", str(db)).exit_code == 0
    r = _run("db", "search", str(db), "KU-RO")
    assert r.exit_code == 0 and "KU-RO" in r.output


def test_corpus_error_lists_fetched_corpora() -> None:
    r = _run("show", "bogus-corpus", "X1")
    assert r.exit_code == 1
    assert "damos" in r.output and "sigla" in r.output  # fetched corpora now discoverable
