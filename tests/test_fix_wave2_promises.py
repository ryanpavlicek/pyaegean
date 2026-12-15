"""Correctness tests for promises the profile / MCP surfaces make.

Each is checked against a hand-computed answer, never merely that the call runs:

* `greek.profile_text` flags Beta Code only where the markers are dense, so the
  English fragments, file paths, and code its own documentation names as
  non-triggers stay unflagged while real Beta Code is still recognized;
* `mcp_server.greek_gloss` reports a dictionary whose index could not be downloaded
  as exactly that, in the structured form the tool surface promises.
"""

from __future__ import annotations

from typing import Any

import pytest

from aegean.greek.profile import profile_text

# ── the Beta Code density bar ────────────────────────────────────────────────

# The strings `_looks_like_betacode` names as non-triggers, plus their neighbours: a stray
# marker in English, a path, a URL, and code with two slash-divisions.
_NOT_BETACODE = [
    "and/or",
    "I/O",
    "a/b",
    "yes and/or no",
    "x = a/b",
    "if a/b > 1: return a/b",
    "ratio = a/b + 1",
    "read/write access",
    "the input/output buffer",
    "C:/Users/ryan/corpus/data.txt",
    "src/aegean/greek/profile.py",
    "https://example.org/data/a.html",
    "see docs/guide/intro.md and docs/api/ref.md",
]

# Real Beta Code: the Iliad opening, a fuller line with diaeresis and capital markers, a
# particle-heavy clause where two of four words carry an accent, and iota subscripts.
_IS_BETACODE = [
    "mh=nin a)/eide qea/",
    "mh=nin a)/eide qea\\ Phlhi+a/dew A)xilh=os",
    r"o( de\ a)nh\r e)/fh",
    r"tw=| lo/gw| e)/dwke",
]


@pytest.mark.parametrize("text", _NOT_BETACODE)
def test_english_paths_and_code_are_not_read_as_betacode(text: str) -> None:
    """One stray marker, or a marker on a minority of the words, is not Beta Code."""
    assert profile_text(text).looks_like_betacode is False


@pytest.mark.parametrize("text", _IS_BETACODE)
def test_real_betacode_is_still_recognized(text: str) -> None:
    """Densely accented ASCII with no Unicode Greek still reads as Beta Code, and carries
    no combining diacritics of its own."""
    profile = profile_text(text)
    assert profile.looks_like_betacode is True
    assert profile.is_polytonic is False


def test_betacode_needs_two_marked_words_and_half_the_text() -> None:
    """The bar exactly: two accented words out of four clear it, the same two out of five
    do not, and one accented word never does however short the text."""
    assert profile_text("qea/ lo/gos kai de").looks_like_betacode is True
    assert profile_text("qea/ lo/gos kai de men").looks_like_betacode is False
    assert profile_text("qea/ kai de").looks_like_betacode is False
    assert profile_text("lo/gos").looks_like_betacode is False


def test_unicode_greek_is_never_betacode() -> None:
    """Real polytonic Greek is Greek, not a transliteration of it."""
    assert profile_text("μῆνιν ἄειδε θεά").looks_like_betacode is False


# ── the MCP dictionary-download error ────────────────────────────────────────


@pytest.fixture()
def _empty_store(tmp_path, monkeypatch):
    """Point the local data store at an empty directory, so a dictionary index has to be
    downloaded, and leave no lexicon active behind the test."""
    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path))
    yield tmp_path / "pyaegean"
    from aegean import greek

    for name in ("autenrieth", "lsj", "cunliffe"):
        greek.disable_lexicon(name)


@pytest.mark.parametrize("dictionary", ["autenrieth", "lsj", "cunliffe"])
def test_greek_gloss_reports_a_failed_download_as_a_failed_download(
    dictionary: str, _empty_store, monkeypatch
) -> None:
    """With no network and an empty store, the tool says the index could not be
    downloaded and points at what an agent can actually do next. It must not claim the
    dictionary is unhosted, and must not send an agent to a repository build script."""
    import urllib.error
    import urllib.request

    def _no_network(*_args: Any, **_kwargs: Any) -> Any:
        raise urllib.error.URLError("getaddrinfo failed")

    monkeypatch.setattr(urllib.request, "urlopen", _no_network)
    from aegean import mcp_server

    res = mcp_server.greek_gloss("ἀνήρ", dictionary=dictionary)
    assert set(res) == {"error"}
    message = res["error"]
    assert dictionary in message
    assert "could not be downloaded" in message
    assert "data_status" in message  # the store-inspecting tool an agent can call
    assert "not hosted" not in message
    assert "scripts/" not in message  # no repository-only remediation


def test_greek_gloss_reports_a_damaged_index_instead_of_raising(
    _empty_store, monkeypatch
) -> None:
    """A truncated or corrupt index file in the store is a structured error too: the
    gzip failure is an OSError, which used to escape as a traceback."""
    _empty_store.mkdir(parents=True, exist_ok=True)
    (_empty_store / "autenrieth-index.json.gz").write_bytes(b"not a gzip stream")
    from aegean import mcp_server

    res = mcp_server.greek_gloss("ἀνήρ", dictionary="autenrieth")
    assert set(res) == {"error"}
    assert "autenrieth" in res["error"] and "not readable" in res["error"]


def test_greek_gloss_bundled_dictionary_still_answers(_empty_store) -> None:
    """The bundled Koine lexicon is unaffected by an empty store: it needs no download,
    so the download error can never be reported for it."""
    from aegean import mcp_server

    res = mcp_server.greek_gloss("λόγος", dictionary="dodson")
    assert res["headword"] == "λόγος" and "error" not in res
