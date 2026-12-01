"""CLI tests for Greek philology, syntax search, diagrams, discourse, and handout commands.

Covers:
- ``aegean db index-syntax`` (absent -> build -> current -> --force -> --json -> hostile paths)
- ``aegean greek constructions`` (--list-kinds, .conllu, .db with string heads, --kind, -o, errors)
- ``aegean greek diagram`` (arcs/clauses XML-valid SVG, text, html, themes, -o, errors)
- ``aegean greek discourse`` (multi-sentence .conllu pro-drop, exploratory flag, --json, errors)
- ``aegean greek syntax-search`` (--list-patterns, .conllu, indexed .db, .json, hostile queries)
- ``aegean greek valency`` (single-source profile and multi-source cross-register comparison)
- ``aegean greek handout`` (latex, markdown, bibtex, docx ZIP, docx-without-o guard, --text)
- Unified predictive completions in ``_complete.py`` for all 7 new commands and options.
"""

from __future__ import annotations

import json
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import pytest

typer = pytest.importorskip("typer")

from typer.testing import CliRunner  # noqa: E402

from aegean import db  # noqa: E402
from aegean.cli import _build_app  # noqa: E402
from aegean.cli._complete import complete_line, walk_command_paths  # noqa: E402
from aegean.core.corpus import Corpus  # noqa: E402
from aegean.core.model import Document, DocumentMeta, Token, TokenKind  # noqa: E402
from aegean.greek.constructions import CONSTRUCTION_CATALOG  # noqa: E402
from aegean.io.scholarly_export import SCHOLARLY_FORMATS, SCHOLARLY_TEMPLATES  # noqa: E402

runner = CliRunner()


# Two-sentence CoNLL-U fixture:
# s1: genitive absolute (ταῦτα γενόμενων ἦλθεν ὁ Σωκράτης.)
# s2: pro-drop 3sg finite verb referring back to Σωκράτης + complementary/object structure (ἔλεγεν λόγον.)
_SAMPLE_CONLLU = """# sent_id = demo.s1
# text = ταῦτα γενόμενων ἦλθεν ὁ Σωκράτης.
1\tταῦτα\tοὗτος\tPRON\t_\tCase=Gen|Gender=Neut|Number=Plur\t2\tnsubj\t_\t_
2\tγενόμενων\tγίγνομαι\tVERB\t_\tCase=Gen|Gender=Neut|Number=Plur|Tense=Past|VerbForm=Part|Voice=Mid\t3\tadvcl\t_\t_
3\tἦλθεν\tἔρχομαι\tVERB\t_\tMood=Ind|Number=Sing|Person=3|Tense=Past|VerbForm=Fin|Voice=Act\t0\troot\t_\t_
4\tὁ\tὁ\tDET\t_\tCase=Nom|Definite=Def|Gender=Masc|Number=Sing|PronType=Art\t5\tdet\t_\t_
5\tΣωκράτης\tΣωκράτης\tPROPN\t_\tCase=Nom|Gender=Masc|Number=Sing\t3\tnsubj\t_\t_
6\t.\t.\tPUNCT\t_\t_\t3\tpunct\t_\t_

# sent_id = demo.s2
# text = ἔλεγεν λόγον.
1\tἔλεγεν\tλέγω\tVERB\t_\tMood=Ind|Number=Sing|Person=3|Tense=Past|VerbForm=Fin|Voice=Act\t0\troot\t_\t_
2\tλόγον\tλόγος\tNOUN\t_\tCase=Acc|Gender=Masc|Number=Sing\t1\tobj\t_\t_
3\t.\t.\tPUNCT\t_\t_\t1\tpunct\t_\t_
"""


@pytest.fixture(autouse=True)
def _reset_cli_console(monkeypatch: pytest.MonkeyPatch) -> None:
    """Clear the cached Rich Console so per-invocation COLUMNS overrides take effect."""
    monkeypatch.setattr("aegean.cli._common._console", None)


@pytest.fixture(scope="module")
def app():  # type: ignore[no-untyped-def]
    return _build_app()


@pytest.fixture(scope="module")
def group(app):  # type: ignore[no-untyped-def]
    return typer.main.get_command(app)


def _stdout(res) -> str:  # type: ignore[no-untyped-def]
    try:
        return res.stdout
    except (ValueError, AttributeError):
        return res.output


def _tok(
    text: str,
    pos: int,
    *,
    lemma: str,
    upos: str,
    feats: str,
    head: int | str,
    deprel: str,
    sent_id: str | None = None,
    kind: TokenKind = TokenKind.WORD,
) -> Token:
    ann: dict[str, object] = {
        "lemma": lemma,
        "upos": upos,
        "feats": feats,
        "head": head,
        "deprel": deprel,
    }
    if sent_id is not None:
        ann["dependency_sentence_id"] = sent_id
    return Token(text, kind, (text,), line_no=0, position=pos, annotations=ann)


def _build_genabs_corpus() -> Corpus:
    """Corpus with a genitive absolute (including string-typed head annotations)."""
    d1 = Document(
        id="classical.1",
        script_id="greek",
        tokens=[
            _tok(
                "ταῦτα", 0, lemma="οὗτος", upos="PRON",
                feats="Case=Gen|Gender=Neut|Number=Plur", head="2", deprel="nsubj",
                sent_id="c1.s1",
            ),
            _tok(
                "γενόμενων", 1, lemma="γίγνομαι", upos="VERB",
                feats="Case=Gen|Gender=Neut|Number=Plur|Tense=Past|VerbForm=Part|Voice=Mid",
                head=3, deprel="advcl", sent_id="c1.s1",
            ),
            _tok(
                "ἦλθεν", 2, lemma="ἔρχομαι", upos="VERB",
                feats="Mood=Ind|Number=Sing|Person=3|Tense=Past|VerbForm=Fin|Voice=Act",
                head="0", deprel="root", sent_id="c1.s1",
            ),
            _tok(".", 3, lemma=".", upos="PUNCT", feats="_", head=3, deprel="punct",
                 sent_id="c1.s1", kind=TokenKind.PUNCT),
        ],
        lines=[[0, 1, 2, 3]],
        meta=DocumentMeta(name="Demo Classical", period="Classical", site="Athens"),
    )
    return Corpus([d1], script_id="greek")


def _build_valency_corpus(
    *,
    doc_prefix: str,
    period: str,
    gen_count: int,
    acc_count: int,
) -> Corpus:
    """Create a parsed Greek corpus with specified genitive vs accusative ἀκούω frames."""
    docs: list[Document] = []
    idx = 0
    for _ in range(gen_count):
        idx += 1
        sid = f"{doc_prefix}.s{idx}"
        docs.append(
            Document(
                id=f"{doc_prefix}.{idx}",
                script_id="greek",
                tokens=[
                    _tok(
                        "ἤκουσεν", 0, lemma="ἀκούω", upos="VERB",
                        feats="Mood=Ind|Number=Sing|Person=3|Tense=Past|VerbForm=Fin|Voice=Act",
                        head=0, deprel="root", sent_id=sid,
                    ),
                    _tok(
                        "φωνῆς", 1, lemma="φωνή", upos="NOUN",
                        feats="Case=Gen|Gender=Fem|Number=Sing",
                        head=1, deprel="obj", sent_id=sid,
                    ),
                ],
                lines=[[0, 1]],
                meta=DocumentMeta(name=f"{doc_prefix} {idx}", period=period),
            )
        )
    for _ in range(acc_count):
        idx += 1
        sid = f"{doc_prefix}.s{idx}"
        docs.append(
            Document(
                id=f"{doc_prefix}.{idx}",
                script_id="greek",
                tokens=[
                    _tok(
                        "ἤκουσεν", 0, lemma="ἀκούω", upos="VERB",
                        feats="Mood=Ind|Number=Sing|Person=3|Tense=Past|VerbForm=Fin|Voice=Act",
                        head=0, deprel="root", sent_id=sid,
                    ),
                    _tok(
                        "λόγον", 1, lemma="λόγος", upos="NOUN",
                        feats="Case=Acc|Gender=Masc|Number=Sing",
                        head=1, deprel="obj", sent_id=sid,
                    ),
                ],
                lines=[[0, 1]],
                meta=DocumentMeta(name=f"{doc_prefix} {idx}", period=period),
            )
        )
    return Corpus(docs, script_id="greek")


@pytest.fixture()
def conllu_file(tmp_path: Path) -> Path:
    p = tmp_path / "sample.conllu"
    p.write_text(_SAMPLE_CONLLU, encoding="utf-8")
    return p


@pytest.fixture()
def parsed_db(tmp_path: Path) -> Path:
    p = tmp_path / "parsed.db"
    db.to_sqlite(_build_genabs_corpus(), p)
    return p


@pytest.fixture()
def parsed_json(tmp_path: Path) -> Path:
    p = tmp_path / "parsed.json"
    _build_genabs_corpus().to_json(p)
    return p


@pytest.fixture()
def valency_dbs(tmp_path: Path) -> tuple[Path, Path]:
    db1 = tmp_path / "classical.db"
    db2 = tmp_path / "koine.db"
    db.to_sqlite(
        _build_valency_corpus(doc_prefix="cl", period="Classical", gen_count=6, acc_count=1),
        db1,
    )
    db.to_sqlite(
        _build_valency_corpus(doc_prefix="ko", period="Koine", gen_count=1, acc_count=6),
        db2,
    )
    return db1, db2


# ── 1. aegean db index-syntax ────────────────────────────────────────────────


def test_db_index_syntax_lifecycle_and_errors(app, parsed_db: Path, tmp_path: Path) -> None:
    # Absent before build (--status is read-only)
    res_absent = runner.invoke(app, ["db", "index-syntax", str(parsed_db), "--status", "--json"])
    assert res_absent.exit_code == 0, res_absent.output
    data_absent = json.loads(_stdout(res_absent))
    assert data_absent["state"] == "absent"
    assert data_absent["indexed_tokens"] is None

    # Build index (human output)
    res_build = runner.invoke(app, ["db", "index-syntax", str(parsed_db)])
    assert res_build.exit_code == 0, res_build.output
    assert "syntactic index: current" in res_build.output
    assert "tokens indexed: 4" in res_build.output
    assert "parsed tokens: 4" in res_build.output

    # Status now reports current
    res_curr = runner.invoke(app, ["db", "index-syntax", str(parsed_db), "--status", "--json"])
    assert res_curr.exit_code == 0, res_curr.output
    data_curr = json.loads(_stdout(res_curr))
    assert data_curr["state"] == "current"
    assert data_curr["indexed_tokens"] == 4
    assert data_curr["parsed_tokens"] == 4

    # --force rebuilds cleanly and returns JSON
    res_force = runner.invoke(app, ["db", "index-syntax", str(parsed_db), "--force", "--json"])
    assert res_force.exit_code == 0, res_force.output
    assert json.loads(_stdout(res_force))["state"] == "current"

    # Missing DB fails cleanly without creating any file
    missing = tmp_path / "does_not_exist.db"
    res_miss = runner.invoke(app, ["db", "index-syntax", str(missing)])
    assert res_miss.exit_code == 1
    assert "no database at" in res_miss.output
    assert "Traceback" not in res_miss.output
    assert not missing.exists()

    # Corrupt non-SQLite file fails cleanly
    junk = tmp_path / "corrupt.db"
    junk.write_bytes(b"not a sqlite file")
    res_junk = runner.invoke(app, ["db", "index-syntax", str(junk), "--status"])
    assert res_junk.exit_code == 1
    assert "Traceback" not in res_junk.output


# ── 2. aegean greek constructions ────────────────────────────────────────────


def test_greek_constructions_list_kinds_and_conllu(
    app, conllu_file: Path, parsed_db: Path, tmp_path: Path
) -> None:
    # --list-kinds human + JSON
    res_list = runner.invoke(
        app, ["greek", "constructions", "--list-kinds"], env={"COLUMNS": "220"}
    )
    assert res_list.exit_code == 0, res_list.output
    col0 = "".join(
        line.split("│")[1].strip() for line in res_list.output.splitlines() if "│" in line
    )
    assert "genitive_absolute" in col0
    assert "2070" in res_list.output

    res_list_json = runner.invoke(app, ["greek", "constructions", "--list-kinds", "--json"])
    assert res_list_json.exit_code == 0, res_list_json.output
    catalog_rows = json.loads(_stdout(res_list_json))
    assert len(catalog_rows) == len(CONSTRUCTION_CATALOG) == 23
    assert {r["kind"] for r in catalog_rows} == set(CONSTRUCTION_CATALOG)

    # CoNLL-U recognition (human + JSON + CSV)
    res_human = runner.invoke(
        app, ["greek", "constructions", "--source", str(conllu_file)], env={"COLUMNS": "220"}
    )
    assert res_human.exit_code == 0, res_human.output
    assert "genitive_absolute" in res_human.output
    assert "Smyth §2070" in res_human.output

    out_json = tmp_path / "constructions.json"
    res_json = runner.invoke(
        app,
        [
            "greek", "constructions",
            "--source", str(conllu_file),
            "--kind", "genitive_absolute",
            "--json",
            "-o", str(out_json),
        ],
    )
    assert res_json.exit_code == 0, res_json.output
    payload = json.loads(_stdout(res_json))
    assert payload["sentence_count"] == 2
    assert payload["count"] == 1
    assert payload["constructions"][0]["kind"] == "genitive_absolute"
    assert payload["constructions"][0]["sentence"] == 1
    assert json.loads(out_json.read_text(encoding="utf-8")) == payload

    out_csv = tmp_path / "constructions.csv"
    res_csv = runner.invoke(
        app, ["greek", "constructions", "--source", str(conllu_file), "-o", str(out_csv)]
    )
    assert res_csv.exit_code == 0, res_csv.output
    csv_text = out_csv.read_text(encoding="utf-8")
    assert "genitive_absolute" in csv_text and "Smyth §2070" in csv_text

    # SQLite corpus source with string-typed head annotations works cleanly
    res_db = runner.invoke(app, ["greek", "constructions", "--source", str(parsed_db), "--json"])
    assert res_db.exit_code == 0, res_db.output
    db_payload = json.loads(_stdout(res_db))
    assert db_payload["count"] == 1
    assert db_payload["constructions"][0]["kind"] == "genitive_absolute"

    # Unknown --kind fails cleanly without traceback
    res_bad_kind = runner.invoke(
        app, ["greek", "constructions", "--source", str(conllu_file), "--kind", "bogus_kind"]
    )
    assert res_bad_kind.exit_code == 1
    assert "unknown construction kind" in res_bad_kind.output
    assert "Traceback" not in res_bad_kind.output

    # Both TEXT and --source rejected cleanly
    res_both = runner.invoke(
        app, ["greek", "constructions", "λόγος", "--source", str(conllu_file)]
    )
    assert res_both.exit_code == 1
    assert "not both" in res_both.output

    # Raw text without an active parser fails cleanly with guidance
    res_no_parser = runner.invoke(app, ["greek", "constructions", "ἦν ὁ λόγος."])
    assert res_no_parser.exit_code == 1
    assert "no parser active" in res_no_parser.output
    assert "Traceback" not in res_no_parser.output


# ── 3. aegean greek diagram ──────────────────────────────────────────────────


def test_greek_diagram_modes_svg_validation_and_file_write(
    app, conllu_file: Path, tmp_path: Path
) -> None:
    # arcs SVG on stdout is valid XML <svg>
    res_arcs = runner.invoke(
        app, ["greek", "diagram", "--source", str(conllu_file), "--mode", "arcs"]
    )
    assert res_arcs.exit_code == 0, res_arcs.output
    root_arcs = ET.fromstring(_stdout(res_arcs).strip())
    assert root_arcs.tag.endswith("svg")
    assert "Genitive Absolute" in _stdout(res_arcs)

    # clauses SVG with --theme dark and --no-constructions
    res_clauses = runner.invoke(
        app,
        [
            "greek", "diagram",
            "--source", str(conllu_file),
            "--mode", "clauses",
            "--theme", "dark",
            "--no-constructions",
        ],
    )
    assert res_clauses.exit_code == 0, res_clauses.output
    root_clauses = ET.fromstring(_stdout(res_clauses).strip())
    assert root_clauses.tag.endswith("svg")
    assert "Genitive Absolute" not in _stdout(res_clauses)

    # text mode on sentence 2
    res_text = runner.invoke(
        app,
        ["greek", "diagram", "--source", str(conllu_file), "--sentence", "2", "--mode", "text"],
    )
    assert res_text.exit_code == 0, res_text.output
    assert "ἔλεγεν" in _stdout(res_text)

    # html mode
    res_html = runner.invoke(
        app,
        ["greek", "diagram", "--source", str(conllu_file), "--mode", "html", "--theme", "print"],
    )
    assert res_html.exit_code == 0, res_html.output
    html_out = _stdout(res_html)
    assert "<html" in html_out.lower() and "<svg" in html_out

    # Atomic file output creates missing parent dirs
    svg_path = tmp_path / "nested" / "sentence1.svg"
    res_file = runner.invoke(
        app, ["greek", "diagram", "--source", str(conllu_file), "-o", str(svg_path)]
    )
    assert res_file.exit_code == 0, res_file.output
    assert svg_path.exists()
    assert ET.fromstring(svg_path.read_text(encoding="utf-8")).tag.endswith("svg")
    assert f"wrote {svg_path}" in res_file.output

    # Bad mode / out-of-range sentence fail cleanly
    res_bad_mode = runner.invoke(
        app, ["greek", "diagram", "--source", str(conllu_file), "--mode", "png"]
    )
    assert res_bad_mode.exit_code == 1
    assert "invalid --mode" in res_bad_mode.output
    assert "Traceback" not in res_bad_mode.output

    res_oob = runner.invoke(
        app, ["greek", "diagram", "--source", str(conllu_file), "--sentence", "9"]
    )
    assert res_oob.exit_code == 1
    assert "out of range" in res_oob.output


# ── 4. aegean greek discourse ────────────────────────────────────────────────


def test_greek_discourse_conllu_human_and_json(app, conllu_file: Path) -> None:
    res_human = runner.invoke(app, ["greek", "discourse", "--source", str(conllu_file)])
    assert res_human.exit_code == 0, res_human.output
    assert "exploratory=True" in res_human.output
    assert "Sentences: 2" in res_human.output
    assert "Σωκράτης" in res_human.output

    res_json = runner.invoke(
        app,
        ["greek", "discourse", "--source", str(conllu_file), "--max-distance", "3", "--json"],
    )
    assert res_json.exit_code == 0, res_json.output
    data = json.loads(_stdout(res_json))
    assert data["exploratory"] is True
    assert data["sentence_count"] == 2
    assert len(data["pro_drop_subjects"]) >= 1
    # Pro-drop verb ἔλεγεν in sentence 2 resolves to Σωκράτης in sentence 1
    resolved = [p for p in data["pro_drop_subjects"] if p["verb_form"] == "ἔλεγεν"]
    assert resolved and resolved[0]["antecedent"]["lemma"] == "Σωκράτης"

    # Inline raw text works offline (without active parser) and stays exploratory
    res_inline = runner.invoke(
        app, ["greek", "discourse", "ὁ Σωκράτης ἦλθεν. ἔλεγεν λόγον.", "--json"]
    )
    assert res_inline.exit_code == 0, res_inline.output
    inline_data = json.loads(_stdout(res_inline))
    assert inline_data["exploratory"] is True
    assert inline_data["sentence_count"] == 2

    # Invalid max-distance fails cleanly
    res_bad = runner.invoke(
        app, ["greek", "discourse", "--source", str(conllu_file), "--max-distance", "0"]
    )
    assert res_bad.exit_code == 1
    assert "--max-distance" in res_bad.output
    assert "Traceback" not in res_bad.output


# ── 5. aegean greek syntax-search ────────────────────────────────────────────


def test_greek_syntax_search_patterns_conllu_indexed_db_and_hostile_query(
    app, conllu_file: Path, parsed_db: Path, parsed_json: Path
) -> None:
    # --list-patterns works without QUERY or --source
    res_list = runner.invoke(
        app, ["greek", "syntax-search", "--list-patterns"], env={"COLUMNS": "220"}
    )
    assert res_list.exit_code == 0, res_list.output
    col0 = "".join(
        line.split("│")[1].strip() for line in res_list.output.splitlines() if "│" in line
    )
    assert "@genitive_absolute" in col0
    assert "@articular_infinitive" in col0

    res_list_json = runner.invoke(app, ["greek", "syntax-search", "--list-patterns", "--json"])
    assert res_list_json.exit_code == 0, res_list_json.output
    patterns = json.loads(_stdout(res_list_json))
    assert len(patterns) == 9
    assert {p["pattern"] for p in patterns} >= {"@genitive_absolute", "@articular_infinitive"}

    # Against CoNLL-U
    res_conllu = runner.invoke(
        app,
        ["greek", "syntax-search", "@genitive_absolute", "--source", str(conllu_file), "--json"],
    )
    assert res_conllu.exit_code == 0, res_conllu.output
    hits_conllu = json.loads(_stdout(res_conllu))
    assert hits_conllu["count"] == 1
    assert hits_conllu["matches"][0]["sentence_id"] == "demo.s1"

    # Build syntactic index on SQLite DB, then query with and without index
    res_idx = runner.invoke(app, ["db", "index-syntax", str(parsed_db)])
    assert res_idx.exit_code == 0, res_idx.output

    res_db_human = runner.invoke(
        app,
        ["greek", "syntax-search", "@genitive_absolute", "--source", str(parsed_db)],
        env={"COLUMNS": "220"},
    )
    assert res_db_human.exit_code == 0, res_db_human.output
    assert "classical.1" in res_db_human.output
    assert "γενόμενων" in res_db_human.output

    res_db_json = runner.invoke(
        app,
        [
            "greek", "syntax-search", "@genitive_absolute",
            "--source", str(parsed_db),
            "--period", "Classical",
            "--doc-id", "classical.1",
            "--json",
        ],
    )
    assert res_db_json.exit_code == 0, res_db_json.output
    hits_db = json.loads(_stdout(res_db_json))
    assert hits_db["count"] == 1

    res_db_noindex = runner.invoke(
        app,
        [
            "greek", "syntax-search", "@genitive_absolute",
            "--source", str(parsed_db),
            "--no-index",
            "--json",
        ],
    )
    assert res_db_noindex.exit_code == 0, res_db_noindex.output
    assert json.loads(_stdout(res_db_noindex))["count"] == 1

    # Against JSON corpus file
    res_json_src = runner.invoke(
        app,
        ["greek", "syntax-search", "@genitive_absolute", "--source", str(parsed_json), "--json"],
    )
    assert res_json_src.exit_code == 0, res_json_src.output
    assert json.loads(_stdout(res_json_src))["count"] == 1

    # Hostile / malformed query fails cleanly without raw traceback
    for bad_query in (
        "upos=VERB > [unclosed",
        "@does_not_exist",
        "=missingkey",
        "upos=",
        "min_distance=abc",
    ):
        res_bad = runner.invoke(
            app, ["greek", "syntax-search", bad_query, "--source", str(conllu_file)]
        )
        assert res_bad.exit_code == 1, (bad_query, res_bad.output)
        assert "Traceback" not in res_bad.output


# ── 6. aegean greek valency ──────────────────────────────────────────────────


def test_greek_valency_single_profile_and_multi_source_comparison(
    app, valency_dbs: tuple[Path, Path]
) -> None:
    db1, db2 = valency_dbs

    # Single-source profile (human + JSON)
    res_single_human = runner.invoke(
        app, ["greek", "valency", "ἀκούω", "--source", str(db1)], env={"COLUMNS": "220"}
    )
    assert res_single_human.exit_code == 0, res_single_human.output
    assert "obj[Gen]" in res_single_human.output
    assert "n=7" in res_single_human.output

    res_single_json = runner.invoke(
        app, ["greek", "valency", "ἀκούω", "--source", f"classical={db1}", "--json"]
    )
    assert res_single_json.exit_code == 0, res_single_json.output
    prof = json.loads(_stdout(res_single_json))
    assert prof["lemma"] == "ἀκούω"
    assert prof["label"] == "classical"
    assert prof["total_occurrences"] == 7
    assert prof["frames"][0]["signature"] == "Act: obj[Gen]"
    assert prof["frames"][0]["count"] == 6

    # Multi-source comparison with labeled --source (JSON + human)
    res_cmp_json = runner.invoke(
        app,
        [
            "greek", "valency", "ἀκούω",
            "--source", f"classical={db1}",
            "--source", f"koine={db2}",
            "--json",
        ],
    )
    assert res_cmp_json.exit_code == 0, res_cmp_json.output
    comp = json.loads(_stdout(res_cmp_json))
    assert set(comp["profiles"]) == {"classical", "koine"}
    assert comp["profiles"]["classical"]["total_occurrences"] == 7
    assert comp["profiles"]["koine"]["total_occurrences"] == 7
    assert len(comp["divergent_frames"]) == 2
    assert comp["divergent_frames"][0]["g2"] > 5.0

    # Extra positional source syntax also triggers comparison
    res_pos_cmp = runner.invoke(
        app, ["greek", "valency", "ἀκούω", "--source", str(db1), str(db2), "--json"]
    )
    assert res_pos_cmp.exit_code == 0, res_pos_cmp.output
    assert set(json.loads(_stdout(res_pos_cmp))["profiles"]) == {"classical", "koine"}

    res_cmp_human = runner.invoke(
        app,
        [
            "greek", "valency", "ἀκούω",
            "--source", f"classical={db1}",
            "--source", f"koine={db2}",
        ],
        env={"COLUMNS": "220"},
    )
    assert res_cmp_human.exit_code == 0, res_cmp_human.output
    assert "classical" in res_cmp_human.output and "koine" in res_cmp_human.output
    assert "G2" in res_cmp_human.output and "Delta" in res_cmp_human.output

    # --compare with a single source fails cleanly
    res_one_cmp = runner.invoke(
        app, ["greek", "valency", "ἀκούω", "--source", str(db1), "--compare"]
    )
    assert res_one_cmp.exit_code == 1
    assert "at least 2 sources" in res_one_cmp.output
    assert "Traceback" not in res_one_cmp.output


# ── 7. aegean greek handout ──────────────────────────────────────────────────


def test_greek_handout_formats_docx_guard_and_inline_text(
    app, conllu_file: Path, parsed_db: Path, tmp_path: Path
) -> None:
    # LaTeX with --with-constructions and --title/--citation
    res_tex = runner.invoke(
        app,
        [
            "greek", "handout", str(conllu_file),
            "--format", "latex",
            "--title", "Plato Demo",
            "--citation", "Demo 1.1",
            "--with-constructions",
        ],
    )
    assert res_tex.exit_code == 0, res_tex.output
    tex = _stdout(res_tex)
    assert r"\documentclass" in tex
    assert "Plato Demo" in tex
    assert "Genitive Absolute" in tex
    assert "Smyth" in tex

    # Markdown commentary template on SQLite DB
    res_md = runner.invoke(
        app,
        [
            "greek", "handout", str(parsed_db),
            "--format", "markdown",
            "--template", "commentary",
            "--with-constructions",
        ],
    )
    assert res_md.exit_code == 0, res_md.output
    md = _stdout(res_md)
    assert "γενόμενων" in md
    assert "Genitive Absolute" in md

    # BibTeX format
    res_bib = runner.invoke(
        app, ["greek", "handout", str(conllu_file), "--format", "bibtex", "--title", "Plato Demo"]
    )
    assert res_bib.exit_code == 0, res_bib.output
    bib = _stdout(res_bib)
    assert "@misc{" in bib or "@book{" in bib or "@incollection{" in bib
    assert "Plato Demo" in bib

    # DOCX to -o produces a real valid OOXML ZIP archive
    docx_out = tmp_path / "handouts" / "demo.docx"
    res_docx = runner.invoke(
        app,
        [
            "greek", "handout", str(conllu_file),
            "--format", "docx",
            "--with-constructions",
            "-o", str(docx_out),
        ],
    )
    assert res_docx.exit_code == 0, res_docx.output
    assert docx_out.exists()
    assert f"wrote {docx_out}" in res_docx.output
    assert zipfile.is_zipfile(docx_out)
    with zipfile.ZipFile(docx_out, "r") as zf:
        names = set(zf.namelist())
        assert {"[Content_Types].xml", "word/document.xml"} <= names
        doc_xml = zf.read("word/document.xml").decode("utf-8")
        assert "Σωκράτης" in doc_xml
        assert "Genitive Absolute" in doc_xml

    # DOCX without -o refuses cleanly and emits no ZIP bytes
    res_docx_no_out = runner.invoke(app, ["greek", "handout", str(conllu_file), "--format", "docx"])
    assert res_docx_no_out.exit_code == 1
    assert "docx format requires --output / -o" in res_docx_no_out.output
    assert "PK\x03\x04" not in res_docx_no_out.output
    assert "Traceback" not in res_docx_no_out.output

    # Inline --text works cleanly
    res_inline = runner.invoke(
        app, ["greek", "handout", "--text", "ἐν ἀρχῇ ἦν ὁ λόγος.", "--format", "markdown"]
    )
    assert res_inline.exit_code == 0, res_inline.output
    assert "λόγος" in _stdout(res_inline)

    # Unsupported format fails cleanly
    res_bad_fmt = runner.invoke(
        app, ["greek", "handout", str(conllu_file), "--format", "pdf"]
    )
    assert res_bad_fmt.exit_code == 1
    assert "unsupported --format" in res_bad_fmt.output


# ── 8. Predictive completions ────────────────────────────────────────────────


def test_completions_cover_all_depth_commands_and_domain_options(group) -> None:  # type: ignore[no-untyped-def]
    paths = {p for p, _ in walk_command_paths(group, include_directives=True)}
    for cmd_path in (
        "db index-syntax",
        "greek constructions",
        "greek diagram",
        "greek discourse",
        "greek syntax-search",
        "greek valency",
        "greek handout",
    ):
        assert cmd_path in paths, cmd_path

    def inserts(line: str) -> list[str]:
        return [c.insert for c in complete_line(group, line)]

    assert "index-syntax" in inserts("db ind")
    assert "constructions" in inserts("greek con")
    assert "diagram" in inserts("greek di")
    assert "discourse" in inserts("greek di")
    assert "syntax-search" in inserts("greek sy")
    assert "valency" in inserts("greek va")
    assert "handout" in inserts("greek ha")

    # Domain-value option completions
    assert set(inserts("greek constructions --kind ")) == set(CONSTRUCTION_CATALOG)
    assert set(inserts("greek diagram --mode ")) == {"arcs", "clauses", "text", "html"}
    assert set(inserts("greek diagram --theme ")) == {"light", "dark", "print"}
    assert set(inserts("greek handout --format ")) == set(SCHOLARLY_FORMATS)
    assert set(inserts("greek handout --template ")) == set(SCHOLARLY_TEMPLATES)
    assert "@genitive_absolute" in inserts("greek syntax-search @")
    assert "greek" in inserts("greek syntax-search @genitive_absolute --source g")
    assert "greek" in inserts("greek handout g")
    # Ensure `greek work --source` still completes Perseus/First1K, not corpora
    assert set(inserts("greek work tlg0012.tlg001 --source ")) == {"auto", "perseus", "first1k"}
