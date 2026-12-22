"""Re-measure every corpus's counts against the corpus-facts registry.

Corpus counts drift when an asset is rebuilt (a corpus re-extracted upstream, a loader change)
or when a bundled corpus is edited: the number in ``training/results/corpus-facts.json`` and
the doc echoes pinned to it then no longer describe the data. ``tests/test_corpus_facts.py``
re-measures the five bundled corpora offline on every PR and pins the docs to the registry;
this script re-measures all loadable corpora in the registry (fetched corpora need the network
on first run) plus the five bundled sign inventories, so a rebuilt asset that moved a count is
caught. Run it weekly in CI and at the pre-cut gate whenever a corpus asset or loader changed.

It complements the test the way ``scripts/check_benchmarks.py`` complements
``tests/test_benchmark_claims.py``: the test catches a doc/registry divergence instantly and
offline; this catches a registry/reality divergence for the fetched corpora the test cannot
load without the network.

The DDbDP count is read straight from its SQLite tables (a ``COUNT(*)`` over ``documents`` and
``tokens``), and ``patrologia`` plus the eight Greek library collections are counted directly
from their JSON/JSON.gz bundles without materialising tens of millions of ``Token`` objects
into gigabytes of RAM; every lightweight counter matches what ``aegean.load(...)`` would build.

Exit 0 = every re-measured count matches the registry; exit 1 = drift, with a per-row report.
"""

from __future__ import annotations

import gc
import gzip
import json
import pathlib
import sqlite3
import sys
import unicodedata
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parents[1]
_FIELDS = ("documents", "tokens", "words")


def _registry() -> dict[str, Any]:
    data: dict[str, Any] = json.loads(
        (ROOT / "training/results/corpus-facts.json").read_text(encoding="utf-8")
    )
    return data


def _load_json_or_gz(path: pathlib.Path) -> dict[str, Any]:
    if path.suffix.lower() == ".gz":
        with gzip.open(path, "rt", encoding="utf-8") as fh:
            data: dict[str, Any] = json.load(fh)
        return data
    data = json.loads(path.read_text(encoding="utf-8"))
    return data


_PUNCT_KIND: Any = None
_TOKEN_SPANS_FN: Any = None


def _count_text_tokens(text: str) -> tuple[int, int]:
    """Count ``(tokens, words)`` matching ``_volume_to_doc`` / ``_work_entry_to_doc``
    without instantiating or retaining ``Token`` objects."""
    global _PUNCT_KIND, _TOKEN_SPANS_FN
    if _TOKEN_SPANS_FN is None:
        from aegean.core.model import TokenKind
        from aegean.greek.tokenize import _token_spans

        _PUNCT_KIND = TokenKind.PUNCT
        _TOKEN_SPANS_FN = _token_spans

    punct = _PUNCT_KIND
    is_norm = unicodedata.is_normalized
    norm_fn = unicodedata.normalize
    tok_count = 0
    word_count = 0
    for token_text, kind, _start, _end in _TOKEN_SPANS_FN(text):
        if kind is punct:
            tok_count += 1
        elif token_text.isalpha():
            tok_count += 1
            word_count += 1
        else:
            norm = token_text if is_norm("NFC", token_text) else norm_fn("NFC", token_text)
            if any(ch.isalpha() for ch in norm):
                tok_count += 1
                word_count += 1
    return tok_count, word_count


def _count_patrologia_bundle(bundle: dict[str, Any]) -> dict[str, int]:
    volumes: dict[str, Any] = bundle.get("volumes", {})
    documents = len(volumes)
    tokens = 0
    words = 0
    for entry in volumes.values():
        for page_obj in entry.get("pages", ()):
            for raw_line in str(page_obj.get("text", "")).splitlines():
                tc, wc = _count_text_tokens(raw_line)
                tokens += tc
                words += wc
    return {"documents": documents, "tokens": tokens, "words": words}


def _count_collection_bundle(bundle: dict[str, Any]) -> dict[str, int]:
    works: dict[str, Any] = bundle.get("works", {})
    documents = len(works)
    tokens = 0
    words = 0
    for entry in works.values():
        for pair in entry.get("passages", ()):
            if not isinstance(pair, (list, tuple)) or len(pair) < 2:
                continue
            tc, wc = _count_text_tokens(str(pair[1] or ""))
            tokens += tc
            words += wc
    return {"documents": documents, "tokens": tokens, "words": words}


def _asset_path(asset_name: str) -> pathlib.Path:
    from aegean.data import _REMOTE, cache_dir, fetch, present_paths

    paths = present_paths(_REMOTE[asset_name], cache_dir())
    return paths[0] if paths else fetch(asset_name)


def _measure_patrologia() -> dict[str, int]:
    path = _asset_path("patrologia-graeca-corpus")
    bundle = _load_json_or_gz(path)
    try:
        return _count_patrologia_bundle(bundle)
    finally:
        bundle.clear()


def _measure_collection(collection_id: str) -> dict[str, int]:
    path = _asset_path(f"{collection_id}-corpus")
    bundle = _load_json_or_gz(path)
    try:
        return _count_collection_bundle(bundle)
    finally:
        bundle.clear()


def _clear_module_caches() -> None:
    """Release cached multi-million-token bundle dicts between corpora."""
    from aegean.scripts.greek import _collections, patrologia

    _collections.clear_bundle_cache()
    patrologia.clear_bundle_cache()
    gc.collect()


def _measure_ddbdp() -> dict[str, int]:
    from aegean.scripts.greek.ddbdp import ddbdp_db

    path = ddbdp_db()  # fetches + unpacks on first use
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        cur = con.cursor()
        cur.execute("SELECT COUNT(*) FROM documents")
        documents = cur.fetchone()[0]
        cur.execute("SELECT COUNT(*) FROM tokens")
        tokens = cur.fetchone()[0]
        cur.execute("SELECT COUNT(*) FROM tokens WHERE kind='word'")
        words = cur.fetchone()[0]
    finally:
        con.close()
    return {"documents": documents, "tokens": tokens, "words": words}


def _measure_corpus(corpus_id: str) -> dict[str, int]:
    from aegean.scripts.greek._collections import COLLECTION_IDS

    if corpus_id == "ddbdp":
        return _measure_ddbdp()
    if corpus_id == "patrologia":
        return _measure_patrologia()
    if corpus_id in COLLECTION_IDS:
        return _measure_collection(corpus_id)

    import aegean

    corpus = aegean.load(corpus_id)
    return {
        "documents": len(corpus),
        "tokens": sum(len(d.tokens) for d in corpus),
        "words": sum(len(d.words) for d in corpus),
    }


def _measure_inventories() -> dict[str, dict[str, int]]:
    from aegean.scripts.cypriot.inventory import cypriot_inventory
    from aegean.scripts.cyprominoan.inventory import cyprominoan_inventory
    from aegean.scripts.greek.inventory import greek_inventory
    from aegean.scripts.lineara.inventory import linear_a_inventory
    from aegean.scripts.linearb.inventory import linear_b_inventory

    invs = {
        "lineara": linear_a_inventory(),
        "linearb": linear_b_inventory(),
        "cypriot": cypriot_inventory(),
        "cyprominoan": cyprominoan_inventory(),
        "greek": greek_inventory(),
    }
    out: dict[str, dict[str, int]] = {}
    for name, inv in invs.items():
        aligned = [s for s in inv if s.attrs.get("source") != "ucd"]
        out[name] = {
            "signs": len(inv),
            "with_sound_values": sum(1 for s in inv if s.phonetic),
            "read": len(aligned),
        }
    return out


def main() -> int:
    reg = _registry()
    failures: list[str] = []

    for corpus_id, row in reg["corpora"].items():
        measured = _measure_corpus(corpus_id)
        _clear_module_caches()
        for field in _FIELDS:
            want = row[field]
            got = measured[field]
            status = "ok" if got == want else "DRIFT"
            print(f"{status:5}  {corpus_id:12} {field:9} measured {got} vs registry {want}")
            if status == "DRIFT":
                failures.append(f"{corpus_id} {field}: {want} -> {got}")

    # the Cypriot IG XV 1 sub-count (bundled JSON record count)
    from aegean.data import load_bundled_json

    ig = len(load_bundled_json("cypriot", "ig_inscriptions.json"))
    want = reg["corpora"]["cypriot"]["ig_xv1_inscriptions"]
    status = "ok" if ig == want else "DRIFT"
    print(f"{status:5}  {'cypriot':12} {'ig_xv1':9} measured {ig} vs registry {want}")
    if status == "DRIFT":
        failures.append(f"cypriot ig_xv1_inscriptions: {want} -> {ig}")

    inv_measured = _measure_inventories()
    for name, inv_got in inv_measured.items():
        inv_row = reg["sign_inventories"][name]
        for field in ("signs", "with_sound_values", "read"):
            inv_want = inv_row[field]
            status = "ok" if inv_got[field] == inv_want else "DRIFT"
            print(
                f"{status:5}  {name:12} sign:{field:12} "
                f"measured {inv_got[field]} vs registry {inv_want}"
            )
            if status == "DRIFT":
                failures.append(f"{name} sign {field}: {inv_want} -> {inv_got[field]}")

    if failures:
        print(
            "\nFAIL  corpus counts no longer reproduce — re-measure, then update "
            "training/results/corpus-facts.json AND every doc echo in the same commit:"
        )
        for f in failures:
            print(f"  - {f}")
        return 1
    print("\nOK  every re-measured corpus count matches the registry")
    return 0


if __name__ == "__main__":
    sys.exit(main())
