"""Pure-Python backend service powering the local PyAegean Greek visual corpus browser.

Every helper returns plain JSON-serializable ``dict`` / ``list`` structures so the HTTP
server, automated tests, and programmatic callers share one clean contract without
coupling to socket I/O or any third-party web framework.
"""

from __future__ import annotations

import csv
import importlib.util
import io
import json
import os
import re
import threading
import unicodedata
from collections import Counter, OrderedDict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, is_dataclass
from pathlib import Path
from typing import Any, Literal, cast

from . import _workspace
from ._translations import (
    clear_translation_caches,
    lookup_classical_translations,
    lookup_doc_translation,
    lookup_verse_translations,
    translation_availability_hint,
)

import copy

_NLP_STATE_LOCK = threading.RLock()
_MANUAL_LEXICON_OVERRIDES: dict[str, bool] = {}
_CORPUS_CACHE_LOCK = threading.RLock()
_CORPUS_CACHE: OrderedDict[tuple[Any, ...], Any] = OrderedDict()
_CORPUS_CACHE_MAX = 4

_PAGE_CACHE_LOCK = threading.RLock()
_PAGE_CACHE: OrderedDict[tuple[Any, ...], dict[str, Any]] = OrderedDict()
_PAGE_CACHE_MAX = 12

_OPEN_GEN_LOCK = threading.Lock()
_OPEN_GEN = 0


class RequestSupersededError(Exception):
    """Raised internally when a newer browser navigation supersedes an in-flight parse."""


def _next_open_gen() -> int:
    global _OPEN_GEN
    with _OPEN_GEN_LOCK:
        _OPEN_GEN += 1
        return _OPEN_GEN


def _is_open_superseded(gen: int | None) -> bool:
    if gen is None:
        return False
    with _OPEN_GEN_LOCK:
        return gen != _OPEN_GEN


def _clear_page_cache() -> None:
    """Evict all cached rendered reader pages (called on engine, lexicon, or library mutations)."""
    with _PAGE_CACHE_LOCK:
        _PAGE_CACHE.clear()


_KEEP_PUNCT: frozenset[str] = frozenset(".;·,!?:;·")
_SENTENCE_END_PUNCT: tuple[str, ...] = (".", ";", "·", "\u037e", "\u0387", "!", "?")
_EDGE_PUNCT_STRIP = ".,;·:!?;·()[]{}«»\"'“”‘’—–-"


def _strip_edge_punct(text: str) -> str:
    """Strip leading/trailing punctuation for lexical lookup while preserving pure punctuation."""
    cleaned = (text or "").strip(_EDGE_PUNCT_STRIP)
    return cleaned if cleaned else (text or "")


def _clear_corpus_cache() -> None:
    """Evict all cached corpora and rendered pages (called after local library install/remove mutations)."""
    with _CORPUS_CACHE_LOCK:
        _CORPUS_CACHE.clear()
    _clear_page_cache()


def _cached_corpus(key: tuple[Any, ...], loader: Callable[[], Any]) -> Any:
    """Return a corpus from the bounded thread-safe LRU cache, loading on miss."""
    with _CORPUS_CACHE_LOCK:
        hit = _CORPUS_CACHE.get(key)
        if hit is not None:
            _CORPUS_CACHE.move_to_end(key)
            return hit
    loaded = loader()
    with _CORPUS_CACHE_LOCK:
        _CORPUS_CACHE[key] = loaded
        _CORPUS_CACHE.move_to_end(key)
        while len(_CORPUS_CACHE) > _CORPUS_CACHE_MAX:
            _CORPUS_CACHE.popitem(last=False)
    return loaded

__all__ = [
    "activate_lexicon_payload",
    "analyze_text_payload",
    "analyze_word_payload",
    "apply_annotation_edit",
    "bible_commentaries_payload",
    "bible_commentary_excerpt_payload",
    "bible_editions_payload",
    "bible_psalm_payload",
    "bible_witnesses_payload",
    "catalog_payload",
    "catalog_suggest_payload",
    "collections_payload",
    "configure_engine_payload",
    "deactivate_lexicon_payload",
    "recommended_lexica_for_context",
    "diagram_payload",
    "discourse_payload",
    "document_payload",
    "embed_status_payload",
    "engine_status_payload",
    "export_annotations_bundle",
    "export_payload",
    "library_fetch_payload",
    "library_payload",
    "library_remove_payload",
    "parallels_payload",
    "restore_lacuna_payload",
    "restore_status_payload",
    "save_annotations_to_sqlite",
    "scan_lines_payload",
    "search_payload",
    "setup_plan_payload",
    "syntax_patterns_payload",
    "syntax_search_payload",
    "transliterate_suggest_payload",
    "word_study_payload",
]


# ── Morphology Decoders (AGDT 9-char XPOS & Robinson NT Codes) ───────────────

_AGDT_POS: dict[str, str] = {
    "n": "Noun",
    "v": "Verb",
    "t": "Participle",
    "a": "Adjective",
    "d": "Adverb",
    "l": "Article",
    "g": "Particle",
    "c": "Conjunction",
    "r": "Preposition",
    "p": "Pronoun",
    "m": "Numeral",
    "i": "Interjection",
    "e": "Exclamation",
    "u": "Punctuation",
    "x": "Unassigned",
}
_AGDT_PERSON: dict[str, str] = {"1": "1st", "2": "2nd", "3": "3rd"}
_AGDT_NUMBER: dict[str, str] = {"s": "Singular", "p": "Plural", "d": "Dual"}
_AGDT_TENSE: dict[str, str] = {
    "p": "Present",
    "i": "Imperfect",
    "r": "Perfect",
    "l": "Pluperfect",
    "t": "Future Perfect",
    "f": "Future",
    "a": "Aorist",
}
_AGDT_MOOD: dict[str, str] = {
    "i": "Indicative",
    "s": "Subjunctive",
    "o": "Optative",
    "n": "Infinitive",
    "m": "Imperative",
    "p": "Participle",
}
_AGDT_VOICE: dict[str, str] = {
    "a": "Active",
    "p": "Passive",
    "m": "Middle",
    "e": "Medio-passive",
}
_AGDT_GENDER: dict[str, str] = {"m": "Masculine", "f": "Feminine", "n": "Neuter"}
_AGDT_CASE: dict[str, str] = {
    "n": "Nominative",
    "g": "Genitive",
    "d": "Dative",
    "a": "Accusative",
    "v": "Vocative",
    "l": "Locative",
}
_AGDT_DEGREE: dict[str, str] = {"c": "Comparative", "s": "Superlative"}


def decode_xpos(xpos: str | None) -> dict[str, str]:
    """Decode a 9-character AGDT/Perseus postag string into human-readable features."""
    if not xpos or len(xpos) < 9 or xpos == "---------":
        return {}
    s = xpos.lower()
    slots: list[tuple[str, str | None]] = [
        ("POS", _AGDT_POS.get(s[0])),
        ("Person", _AGDT_PERSON.get(s[1])),
        ("Number", _AGDT_NUMBER.get(s[2])),
        ("Tense", _AGDT_TENSE.get(s[3])),
        ("Mood", _AGDT_MOOD.get(s[4])),
        ("Voice", _AGDT_VOICE.get(s[5])),
        ("Gender", _AGDT_GENDER.get(s[6])),
        ("Case", _AGDT_CASE.get(s[7])),
        ("Degree", _AGDT_DEGREE.get(s[8])),
    ]
    return {k: v for k, v in slots if v is not None}


_ROB_POS: dict[str, str] = {
    "N": "Noun",
    "V": "Verb",
    "A": "Adjective",
    "T": "Article",
    "P": "Personal Pronoun",
    "R": "Relative Pronoun",
    "D": "Demonstrative Pronoun",
    "I": "Interrogative Pronoun",
    "X": "Indefinite Pronoun",
    "F": "Reflexive Pronoun",
    "C": "Reciprocal Pronoun",
    "K": "Correlative Pronoun",
    "Q": "Correlative/Interrogative",
    "S": "Possessive Pronoun",
    "PREP": "Preposition",
    "CONJ": "Conjunction",
    "COND": "Conditional",
    "PRT": "Particle",
    "ADV": "Adverb",
    "INJ": "Interjection",
    "ARAM": "Aramaic",
    "HEB": "Hebrew",
    "N-PRI": "Proper Noun (Indeclinable)",
    "N-LI": "Letter (Indeclinable)",
    "N-OI": "Noun (Other Indeclinable)",
    "A-NUI": "Numeral (Indeclinable)",
}
_ROB_TENSE: dict[str, str] = {
    "P": "Present",
    "I": "Imperfect",
    "F": "Future",
    "2F": "2nd Future",
    "A": "Aorist",
    "2A": "2nd Aorist",
    "R": "Perfect",
    "2R": "2nd Perfect",
    "L": "Pluperfect",
    "2L": "2nd Pluperfect",
}
_ROB_VOICE: dict[str, str] = {
    "A": "Active",
    "M": "Middle",
    "P": "Passive",
    "E": "Middle/Passive",
    "D": "Middle Deponent",
    "O": "Passive Deponent",
    "N": "Mid/Pass Deponent",
    "Q": "Impersonal Active",
    "X": "No Voice",
}
_ROB_MOOD: dict[str, str] = {
    "I": "Indicative",
    "S": "Subjunctive",
    "O": "Optative",
    "M": "Imperative",
    "N": "Infinitive",
    "P": "Participle",
    "R": "Imperative Participle",
}
_ROB_CASE: dict[str, str] = {
    "N": "Nominative",
    "G": "Genitive",
    "D": "Dative",
    "A": "Accusative",
    "V": "Vocative",
}
_ROB_NUM: dict[str, str] = {"S": "Singular", "P": "Plural"}
_ROB_GEN: dict[str, str] = {"M": "Masculine", "F": "Feminine", "N": "Neuter"}


def decode_robinson(code: str | None) -> dict[str, str]:
    """Decode a Robinson NT morphology code (e.g. ``V-AAI-3S``, ``N-NSM``) to labels."""
    if not code:
        return {}
    raw = code.strip().upper()
    if raw in _ROB_POS:
        return {"POS": _ROB_POS[raw]}
    parts = raw.split("-")
    out: dict[str, str] = {}
    head = parts[0]
    if head in _ROB_POS:
        out["POS"] = _ROB_POS[head]
    if head == "V" and len(parts) >= 2:
        tvm = parts[1]
        m = re.match(r"^(2?[PIFARL])([AMPEODNQX])([ISOMNPR])$", tvm)
        if m:
            if m.group(1) in _ROB_TENSE:
                out["Tense"] = _ROB_TENSE[m.group(1)]
            if m.group(2) in _ROB_VOICE:
                out["Voice"] = _ROB_VOICE[m.group(2)]
            if m.group(3) in _ROB_MOOD:
                out["Mood"] = _ROB_MOOD[m.group(3)]
        if len(parts) >= 3:
            tail = parts[2]
            if len(tail) == 2 and tail[0] in ("1", "2", "3"):
                out["Person"] = f"{tail[0]}{'st' if tail[0]=='1' else 'nd' if tail[0]=='2' else 'rd'}"
                if tail[1] in _ROB_NUM:
                    out["Number"] = _ROB_NUM[tail[1]]
            elif len(tail) == 3:
                if tail[0] in _ROB_CASE:
                    out["Case"] = _ROB_CASE[tail[0]]
                if tail[1] in _ROB_NUM:
                    out["Number"] = _ROB_NUM[tail[1]]
                if tail[2] in _ROB_GEN:
                    out["Gender"] = _ROB_GEN[tail[2]]
    elif len(parts) >= 2:
        spec = parts[1]
        if len(spec) >= 3 and spec[0] in ("1", "2", "3"):
            out["Person"] = f"{spec[0]}{'st' if spec[0]=='1' else 'nd' if spec[0]=='2' else 'rd'}"
            spec = spec[1:]
        if len(spec) >= 2 and spec[0] in _ROB_CASE and spec[1] in _ROB_NUM:
            out["Case"] = _ROB_CASE[spec[0]]
            out["Number"] = _ROB_NUM[spec[1]]
            if len(spec) >= 3 and spec[2] in _ROB_GEN:
                out["Gender"] = _ROB_GEN[spec[2]]
    return out


def _fold(text: str) -> str:
    nfd = unicodedata.normalize("NFD", text or "")
    stripped = "".join(ch for ch in nfd if unicodedata.category(ch) != "Mn")
    return unicodedata.normalize("NFC", stripped).lower().replace("ς", "σ")


def _json_safe(obj: Any) -> Any:
    """Recursively convert dataclasses, sets, and Paths into plain JSON primitives."""
    if obj is None or isinstance(obj, (str, int, float, bool)):
        return obj
    if isinstance(obj, Path):
        return str(obj)
    if is_dataclass(obj) and not isinstance(obj, type):
        return _json_safe(asdict(obj))
    if isinstance(obj, dict):
        return {str(k): _json_safe(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set, frozenset)):
        return [_json_safe(v) for v in obj]
    if hasattr(obj, "to_dict") and callable(obj.to_dict):
        return _json_safe(obj.to_dict())
    return str(obj)


# ── Engine Status & Live Toggling ────────────────────────────────────────────

def _is_neural_model_cached() -> bool:
    """Return True if the current pinned grc-joint model bundle is cached locally."""
    from ..data import (
        _EMBEDDED_EXTRACT_STAMP,
        _REMOTE,
        _env_url_var,
        cache_dir,
        is_downloaded,
    )

    env_path = os.environ.get("PYAEGEAN_GRC_JOINT_PATH", "").strip()
    if env_path and Path(env_path).exists():
        return True
    cdir = cache_dir()
    spec = _REMOTE.get("grc-joint")
    if spec is None or not is_downloaded(spec, cdir):
        return False
    expected_sha = "" if os.environ.get(_env_url_var("grc-joint")) else spec.sha256
    if not expected_sha:
        return True
    target = cdir / "grc-joint"
    for sp in (target / _EMBEDDED_EXTRACT_STAMP, cdir / "grc-joint.sha256"):
        try:
            if sp.exists() and sp.read_text(encoding="ascii").strip() == expected_sha:
                return True
        except (OSError, UnicodeError):
            continue
    return False


def engine_status_payload() -> dict[str, Any]:
    """Return the active PyAegean Greek NLP backend, lexica, and provider status."""
    from ..greek import calibrate, documentary, joint, lemma_rerank, lexicons, treebank
    from ..greek.bible import strongs_loaded

    with _NLP_STATE_LOCK:
        neural_installed = importlib.util.find_spec("onnxruntime") is not None
        neural_active = joint.active() is not None
        backend_info: dict[str, Any] = {}
        if neural_active:
            try:
                backend_info = dict(joint.neural_backend_info())
            except Exception:
                backend_info = {}
        else:
            try:
                from ..greek import _ort

                if neural_installed:
                    import onnxruntime as ort

                    backend_info = {
                        "available_providers": list(ort.get_available_providers()),
                        "resolved_providers": list(_ort.resolve_providers()),
                        "active_providers": [],
                    }
            except Exception:
                backend_info = {}

        reranker_mode = "off"
        if lemma_rerank.oov_lemma_reranker_active():
            reranker_mode = "weighted" if lemma_rerank._ACTIVE_CONFIG is not None else "unique"

        return {
            "neural_installed": neural_installed,
            "neural_active": neural_active,
            "treebank_active": treebank.active() is not None,
            "oov_reranker": reranker_mode,
            "calibration_active": calibrate.active() is not None or calibrate.active_registry() is not None,
            "documentary_reconciliation": documentary.documentary_reconciliation_active(),
            "documentary_lemma_rescue": documentary.documentary_lemma_rescue_active(),
            "active_lexica": list(lexicons.active_lexica()),
            "strongs_extended_cached": strongs_loaded(),
            "backend_info": _json_safe(backend_info),
        }


def configure_engine_payload(options: dict[str, Any], *, offline: bool = False) -> dict[str, Any]:
    """Toggle PyAegean Greek NLP runtime options (neural, treebank, reranker, calibration)."""
    from ..data import cache_dir
    from ..greek import calibrate, documentary, joint, lemma_rerank, treebank

    with _NLP_STATE_LOCK:
        if offline:
            oov_mode = str(options.get("oov_reranker", "")).strip().lower()
            needs_neural = (
                bool(options.get("neural"))
                or oov_mode in ("weighted", "unique", "deterministic", "true")
                or bool(options.get("documentary_reconciliation"))
                or bool(options.get("documentary_lemma_rescue"))
            )
            if needs_neural and joint.active() is None and not _is_neural_model_cached():
                if (cache_dir() / "grc-joint").exists():
                    raise PermissionError(
                        "cached grc-joint neural model does not match the current grc-joint-v4 pin "
                        "and cannot be refreshed in --offline mode; run "
                        "`aegean library install grc-joint --force` when online"
                    )
                raise PermissionError(
                    "grc-joint neural model is not cached locally and cannot be downloaded in --offline mode; "
                    "run `aegean library install grc-joint` when online"
                )
            if bool(options.get("treebank")) and treebank.active() is None:
                tb_file = cache_dir() / treebank._LEXICON_NAME
                if not tb_file.exists():
                    raise PermissionError(
                        "AGDT treebank lexicon is not cached locally and cannot be downloaded in --offline mode; "
                        "run `aegean library install agdt-derived` when online"
                    )

        def _activate_neural() -> None:
            if offline:
                joint.use_neural_pipeline(offline=True)
            else:
                joint.use_neural_pipeline()

        if "neural" in options:
            want_neural = bool(options["neural"])
            if want_neural:
                if joint.active() is None:
                    _activate_neural()
            else:
                joint.disable_neural_pipeline()

        if "treebank" in options:
            if bool(options["treebank"]):
                if treebank.active() is None:
                    treebank.use_treebank(build=not offline)
            else:
                treebank.disable_treebank()

        if "oov_reranker" in options:
            mode = str(options["oov_reranker"]).strip().lower()
            if mode in ("off", "false", "none", ""):
                lemma_rerank.disable_oov_lemma_reranker()
            elif mode == "weighted":
                if joint.active() is None:
                    _activate_neural()
                lemma_rerank.use_oov_lemma_reranker(config="weighted")
            elif mode in ("unique", "deterministic", "true"):
                if joint.active() is None:
                    _activate_neural()
                lemma_rerank.use_oov_lemma_reranker()
            else:
                raise ValueError(f"unsupported oov_reranker mode: {mode!r}")

        if "calibration" in options:
            if bool(options["calibration"]):
                calibrate.use_calibration_registry()
            else:
                calibrate.disable_calibration()

        if "documentary_reconciliation" in options:
            if bool(options["documentary_reconciliation"]):
                if joint.active() is None:
                    _activate_neural()
                documentary.use_documentary_reconciliation()
            else:
                documentary.disable_documentary_reconciliation()

        if "documentary_lemma_rescue" in options:
            if bool(options["documentary_lemma_rescue"]):
                if joint.active() is None:
                    _activate_neural()
                documentary.use_documentary_lemma_rescue()
            else:
                documentary.disable_documentary_lemma_rescue()

        _clear_page_cache()
        return engine_status_payload()


def _engine_cache_sig() -> tuple[Any, ...]:
    """Snapshot the active NLP & lexicon runtime signature for bounded reader page caching."""
    from ..greek import calibrate, documentary, joint, lemma_rerank, lexicons, treebank

    with _NLP_STATE_LOCK:
        j_act = joint.active()
        return (
            id(j_act) if j_act is not None else 0,
            treebank.active() is not None,
            lemma_rerank.oov_lemma_reranker_active(),
            calibrate.active() is not None or calibrate.active_registry() is not None,
            documentary.documentary_reconciliation_active(),
            documentary.documentary_lemma_rescue_active(),
            tuple(lexicons.active_lexica()),
        )


# ── Catalog & 3,844-Work Collections Index ───────────────────────────────────

def catalog_payload() -> dict[str, Any]:
    """Return the complete Greek corpus, Bible, collection, lexicon, and engine catalog."""
    import aegean
    from ..core.catalog import CORPORA
    from ..data import _REMOTE, cache_dir, present_paths
    from ..greek import bible, lexicons
    from ..scripts.greek._collections import collections as greek_collections

    cdir = cache_dir()
    greek_corpora: list[dict[str, Any]] = []
    for spec in CORPORA:
        if spec.script_id != "greek" and spec.id != "lineara":
            continue
        cached = spec.bundled
        if not cached and spec.asset_name and spec.asset_name in _REMOTE:
            cached = bool(present_paths(_REMOTE[spec.asset_name], cdir))
        greek_corpora.append(
            {
                "id": spec.id,
                "title": spec.title,
                "blurb": spec.blurb,
                "description": spec.description,
                "category": spec.category,
                "bundled": spec.bundled,
                "cached": cached,
                "size_hint": spec.size_hint or ("bundled" if spec.bundled else ""),
                "license": spec.license,
                "asset_name": spec.asset_name,
            }
        )

    cols_list = _json_safe(greek_collections())
    col_installed = {str(c.get("id") or ""): bool(c.get("installed")) for c in cols_list}
    classical_installed = col_installed.get("classical-greek", False)

    featured: list[dict[str, Any]] = [
        {
            "label": "NT John 1:1–18 (Nestle 1904)",
            "target": "John 1:1-18",
            "badge": "Biblical · Offline Ready",
            "blurb": "Prologue of John with gold morphology, Strong's, parallel WEB translation, and linked patristic commentaries.",
        },
        {
            "label": "LXX Genesis 1:1–5 (Swete)",
            "target": "Gen 1:1-5",
            "badge": "Septuagint · Offline Ready",
            "blurb": "Creation narrative in Swete's Greek Septuagint with Brenton parallel translation and interlinear lexicon.",
        },
        {
            "label": "LXX Psalm 22 / MT 23 (Swete)",
            "target": "MT Ps 23:1-6",
            "badge": "Septuagint · MT Numbering",
            "blurb": "The Shepherd Psalm with automatic LXX ↔ Masoretic Psalm numbering and interlinear glosses.",
        },
        {
            "label": "NT Philemon 1 (Nestle 1904)",
            "target": "Phlm 1:1-25",
            "badge": "Biblical · Offline Ready",
            "blurb": "Complete Epistle to Philemon with gold lemmas, Robinson morphology, Strong's, and parallel translation.",
        },
        (
            {
                "label": "Homer, Iliad (Full Text · 24 Books)",
                "target": "ogc001826",
                "doc_index": 0,
                "badge": "Classical · Installed",
                "blurb": "Complete 15,683-line Iliad (111,868 words, Perseus grc2) — try Metrical Scansion, IPA, and Cunliffe/LSJ lookup.",
            }
            if classical_installed
            else {
                "label": "Homer, Iliad 1.1 (5-word sample)",
                "target": "greek",
                "doc_index": 0,
                "badge": "Sample · Scansion Ready",
                "blurb": "Bundled 5-word opening line of the Iliad; install classical-greek-corpus or homer-scholia for all 24 books.",
            }
        ),
        (
            {
                "label": "Herodotus, Histories (Full Text)",
                "target": "ogc001719",
                "doc_index": 0,
                "badge": "Classical · Installed",
                "blurb": "Complete 9-book Histories of Herodotus (184K words, Ionic prose) from classical-greek-corpus.",
            }
            if classical_installed
            else {
                "label": "Herodotus, Histories 1.1 (5-word sample)",
                "target": "greek",
                "doc_index": 3,
                "badge": "Sample · Ionic Prose",
                "blurb": "Bundled 5-word proem of Herodotus; install classical-greek-corpus for the full Histories.",
            }
        ),
        (
            {
                "label": "Sappho, Fragments (Full Collection)",
                "target": "ogc003134",
                "doc_index": 0,
                "badge": "Lyric · Installed",
                "blurb": "Collected Aeolic fragments of Sappho from classical-greek-corpus with IPA and lexicon lookup.",
            }
            if classical_installed
            else {
                "label": "Sappho, fr. 1 (3-word sample)",
                "target": "greek",
                "doc_index": 4,
                "badge": "Sample · Aeolic",
                "blurb": "Bundled 3-word opening of Sappho fr. 1; install classical-greek-corpus for the full fragments.",
            }
        ),
        {
            "label": "Linear A Archive (1,721 Inscriptions)",
            "target": "lineara",
            "badge": "Aegean · Bundled",
            "blurb": "1,721 Linear A inscriptions, 342 signs, accounting checks, GORILA facsimiles, and Younger commentary.",
        },
    ]

    lex_rows = []
    active_set = set(lexicons.active_lexica())
    for info in lexicons.lexica():
        lex_rows.append(
            {
                "id": info.id,
                "name": info.name,
                "scope": info.scope,
                "license": info.license,
                "hosted": info.hosted,
                "active": info.id in active_set,
            }
        )

    return {
        "version": aegean.__version__,
        "featured": featured,
        "corpora": greek_corpora,
        "collections": _json_safe(greek_collections()),
        "nt_books": _json_safe(bible.nt_books()),
        "nt_editions": _json_safe(bible.nt_editions()),
        "lxx_books": _json_safe(bible.lxx_books()),
        "lxx_loaded": bible.lxx_loaded(),
        "witnesses": _json_safe(bible.witnesses()),
        "lexica": lex_rows,
        "engine": engine_status_payload(),
    }


def collections_payload(
    *,
    collection: str | None = None,
    query: str | None = None,
    period: str | None = None,
    author: str | None = None,
    letter: str | None = None,
    installed_only: bool = False,
    sort: str = "default",
    limit: int = 60,
    offset: int = 0,
) -> dict[str, Any]:
    """Browse and filter all 3,844 open-licensed Greek library works offline."""
    from ..scripts.greek._collections import collection_works, collections as greek_collections

    col_meta = {str(c["id"]): c for c in greek_collections()}
    all_works = collection_works(
        collection or None,
        query=query or None,
    )
    if period and period.strip():
        p_low = period.strip().lower()
        all_works = [w for w in all_works if p_low in str(w.get("period", "")).lower()]
    if author and author.strip():
        a_low = author.strip().lower()
        all_works = [w for w in all_works if str(w.get("author", "")).strip().lower() == a_low]
    if letter and letter.strip():
        ltr = letter.strip().upper()[:1]
        if ltr == "#":
            all_works = [
                w
                for w in all_works
                if not (str(w.get("author") or "").strip()[:1].upper().isalpha())
            ]
        else:
            all_works = [
                w
                for w in all_works
                if str(w.get("author") or "").strip()[:1].upper() == ltr
            ]
    if installed_only:
        all_works = [
            w for w in all_works if bool(col_meta.get(str(w.get("collection") or ""), {}).get("installed"))
        ]

    sort_key = (sort or "default").strip().lower()
    if sort_key == "tokens_desc":
        all_works = sorted(all_works, key=lambda w: (-int(w.get("tokens") or 0), str(w.get("author") or "").lower()))
    elif sort_key == "author_asc":
        all_works = sorted(all_works, key=lambda w: (str(w.get("author") or "").lower(), str(w.get("title") or "").lower()))
    elif sort_key == "title_asc":
        all_works = sorted(all_works, key=lambda w: (str(w.get("title") or "").lower(), str(w.get("author") or "").lower()))
    elif sort_key == "period_asc":
        all_works = sorted(all_works, key=lambda w: (str(w.get("period") or "").lower(), str(w.get("author") or "").lower()))

    total = len(all_works)
    safe_offset = max(0, offset)
    safe_limit = max(1, min(limit, 250))
    page_raw = all_works[safe_offset : safe_offset + safe_limit]
    page: list[dict[str, Any]] = []
    for w in page_raw:
        item = dict(w)
        cm = col_meta.get(str(w.get("collection") or ""), {})
        item["installed"] = bool(cm.get("installed", False))
        item["collection_title"] = str(cm.get("title") or w.get("collection") or "")
        item["asset_name"] = str(cm.get("asset_name") or "")
        page.append(item)
    return {
        "total": total,
        "offset": safe_offset,
        "limit": safe_limit,
        "works": _json_safe(page),
    }


def perseus_catalog_payload(
    *,
    query: str | None = None,
    source: str | None = None,
    letter: str | None = None,
    installed_only: bool = False,
    limit: int = 60,
    offset: int = 0,
) -> dict[str, Any]:
    """Browse and filter all 1,778 Perseus and First1KGreek works offline."""
    from ..greek import list_fetched_works
    from ..scripts.greek import perseus
    from ..scripts.greek._collections import collection_works, collections as greek_collections

    fetched_ids = {str(w.get("id") or "").lower() for w in list_fetched_works()}
    installed_cols = {
        str(c["id"]) for c in greek_collections() if bool(c.get("installed"))
    }
    ogc_by_tlg: dict[str, list[dict[str, Any]]] = {}
    for w in collection_works():
        tlg = str(w.get("tlg") or "").strip().lower()
        if tlg:
            ogc_by_tlg.setdefault(tlg, []).append(w)
    for cands in ogc_by_tlg.values():
        cands.sort(key=lambda w: (str(w.get("source_key") or w.get("work_id") or "").lower(), str(w.get("collection") or "").lower()))

    def _pick_ogc(tid: str) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
        cands = ogc_by_tlg.get(tid, [])
        if not cands:
            return None, []
        for c in cands:
            if str(c.get("collection") or "") in installed_cols:
                return c, cands
        return cands[0], cands

    rows = perseus.catalog(query=query or None, source=source or None)
    if letter and letter.strip():
        ltr = letter.strip().upper()[:1]
        if ltr == "#":
            rows = [r for r in rows if not str(r.get("author") or "").strip()[:1].upper().isalpha()]
        else:
            rows = [r for r in rows if str(r.get("author") or "").strip()[:1].upper() == ltr]

    def _is_available_locally(r: dict[str, Any]) -> bool:
        tid = str(r.get("id") or "").lower()
        if tid in fetched_ids:
            return True
        match, _ = _pick_ogc(tid)
        return bool(match and str(match.get("collection") or "") in installed_cols)

    if installed_only:
        rows = [r for r in rows if _is_available_locally(r)]

    total = len(rows)
    safe_offset = max(0, offset)
    safe_limit = max(1, min(limit, 250))
    page: list[dict[str, Any]] = []
    for r in rows[safe_offset : safe_offset + safe_limit]:
        item: dict[str, Any] = dict(r)
        tid = str(r.get("id") or "").lower()
        in_tei = tid in fetched_ids
        ogc_match, ogc_cands = _pick_ogc(tid)
        in_col = bool(ogc_match and str(ogc_match.get("collection") or "") in installed_cols)
        item["installed"] = in_tei or in_col
        if ogc_match is not None:
            skey = str(ogc_match.get("source_key") or ogc_match.get("work_id") or "")
            cid = str(ogc_match.get("collection") or "")
            item["ogc_work_id"] = skey
            item["ogc_source_key"] = skey
            item["ogc_collection"] = cid
            if len(ogc_cands) > 1:
                item["ogc_editions"] = [
                    {
                        "source_key": str(c.get("source_key") or c.get("work_id") or ""),
                        "collection": str(c.get("collection") or ""),
                        "author": str(c.get("author") or ""),
                        "title": str(c.get("title") or ""),
                        "license": str(c.get("license") or ""),
                        "source": str(c.get("source") or ""),
                        "installed": str(c.get("collection") or "") in installed_cols,
                    }
                    for c in ogc_cands
                ]
            if not in_tei and in_col:
                item["installed_via"] = cid
                item["open_target"] = skey
        page.append(item)
    return {
        "total": total,
        "offset": safe_offset,
        "limit": safe_limit,
        "works": _json_safe(page),
    }


# ── Document Loading, Token Enrichment & Sentence Dependency Structures ──────

_NT_REF_RE = re.compile(
    r"^(?:nt:)?(?P<book>[1-3]?\s*[A-Za-z][A-Za-z.\s]{0,24}?)"
    r"(?:\s+(?P<ref>\d+(?:[.:]\d+(?:-\d+)?)?(?:-\d+)?))?$"
)
_MT_PSALM_RE = re.compile(r"^mt\s+ps(?:alm|alms|a)?\.?\s*(?P<ref>\d+(?:[.:]\d+(?:-\d+)?)?(?:-\d+)?)?$", re.IGNORECASE)
_LOCUS_REF_ONLY_RE = re.compile(
    r"^\d+[A-Za-z]?(?:[.:]\d+[A-Za-z]?)?(?:-\d+[A-Za-z]?(?:[.:]\d+[A-Za-z]?)?)?$"
)


def _split_title_and_ref(raw_target: str) -> tuple[str, str] | None:
    """Split a trailing locus reference off a human work title in linear O(n) time."""
    text = raw_target.strip()
    if len(text) < 3:
        return None
    parts = text.split()
    if len(parts) < 2:
        return None
    ref_cand = parts[-1]
    title_end = len(parts) - 1
    if title_end >= 2 and parts[title_end - 1] == "-":
        ref_cand = f"{parts[title_end - 2]}-{ref_cand}"
        title_end -= 2
    elif title_end >= 1 and parts[title_end - 1].endswith("-"):
        ref_cand = f"{parts[title_end - 1]}{ref_cand}"
        title_end -= 1
    elif title_end >= 1 and ref_cand.startswith("-"):
        ref_cand = f"{parts[title_end - 1]}{ref_cand}"
        title_end -= 1
    if title_end < 1 or not _LOCUS_REF_ONLY_RE.fullmatch(ref_cand):
        return None
    title = " ".join(parts[:title_end])
    return (title, ref_cand) if title else None


def _try_parse_bible_target(
    target: str,
    ref: str | None,
    edition: str,
    numbering: str,
) -> tuple[str, str, str | None, str] | None:
    """Detect whether ``target`` names an NT or LXX book/passage.

    Returns ``("nt" | "lxx", book_name, effective_ref, effective_numbering)`` or ``None``.
    """
    from ..greek import bible
    from ..scripts.greek.nt import _resolve_book as resolve_nt_book

    raw = target.strip()
    if not raw:
        return None

    low = raw.lower()
    if low.startswith("nt:"):
        body = raw[3:].strip()
        m = _NT_REF_RE.match(body)
        if m:
            try:
                bk = resolve_nt_book(m.group("book").strip())
                return ("nt", bk, ref or m.group("ref"), "lxx")
            except Exception:
                pass
    if low.startswith("lxx:"):
        body = raw[4:].strip()
        m_mt = _MT_PSALM_RE.match(body)
        if m_mt:
            return ("lxx", "Ps", ref or m_mt.group("ref"), "mt")
        m = _NT_REF_RE.match(body)
        if m:
            try:
                spec = bible.resolve_lxx_book(m.group("book").strip())
                return ("lxx", spec.name, ref or m.group("ref"), numbering)
            except Exception:
                pass

    m_mt = _MT_PSALM_RE.match(raw)
    if m_mt:
        return ("lxx", "Ps", ref or m_mt.group("ref"), "mt")

    # Avoid hijacking registered corpus IDs, PG volumes, ogc* works, or file paths.
    from ..core.catalog import CORPUS_BY_ID

    if low in CORPUS_BY_ID or low.startswith(("ogc", "pg", "tlg")) or "/" in raw or "\\" in raw:
        return None
    if Path(raw).exists():
        return None

    m = _NT_REF_RE.match(raw)
    if not m:
        return None
    book_cand = m.group("book").strip()
    ref_cand = ref or m.group("ref")

    # Prefer NT when book matches NT (e.g. "John 1:1-18", "Phlm 1"), else LXX ("Gen 1:1-5", "Ps 22").
    try:
        nt_bk = resolve_nt_book(book_cand)
        return ("nt", nt_bk, ref_cand, "lxx")
    except Exception:
        pass
    try:
        lxx_spec = bible.resolve_lxx_book(book_cand)
        return ("lxx", lxx_spec.name, ref_cand, numbering)
    except Exception:
        return None


_GREEK_WORD_RE = re.compile(r"[\u0370-\u03ff\u1f00-\u1fff]+")
_LATIN_WORD_RE = re.compile(r"\b[A-Za-z]{2,}\b")
_GLOSS_JUNK_ONLY_RE = re.compile(
    r"^(?:I|II|III|IV|V|VI|VII|VIII|IX|X|trans|intrans|intr|mid|med|subst|adj|adv|"
    r"prep|conj|pple|fut|aor|aor2|pf|perf|plpf|plup|impf|ipf|pres|imp|inf|infin|opt|subj|ind|"
    r"iter|nom|gen|dat|acc|voc|abl|ablative|instrumental|locative|sg|pl|plur|du|dual|"
    r"masc|fem|neut|poet|ep|ion|att|dor|aeol|hom|cf|vid|al|etc|freq|esp|met|metaph|lit|fig|"
    r"prop|opp|absol|abs|comp|sup|superl|dim|contr|redup|fr|of|in|on|to|the|and|or|later|"
    r"used|as|with|for|by|from|also|see|hence|orig|"
    r"il|od|hes|hdt|thuc|xen|ar|"
    r"soph|eur|aesch|dem|arist|pind|ap|ael|them|jul|ig|lat|gr|sc|ie|eg|ss|ll|bk|"
    r"ch|st|nt|lxx|mt|hb|cat|cod|astr|vett|val|paul|luc|plu|ph|galb|ant)$",
    re.I,
)
_CITE_CUT_RE = re.compile(
    r"(?:[,;:\s]+(?:(?:Il|Od|Hes|Hdt|Thuc|Xen|Soph|Eur|Aesch|Arist|Dem|Pind|Pl|"
    r"Plut|Hipp|Gal|Strab|Polyb|Luc|Paus|Athen|Ael|Them|Jul|Vett|Paul|Cat|AP|IG|POxy|"
    r"BGU|LXX|NT|Hom|Attic|Ionic|Doric|Epic|Lat)\.\s*[A-Za-z0-9().,]*|"
    r"cf\.\s+|etc\.|freq\.\s+|esp\.\s+|properly\s+of\b|properly\s+designating\b|"
    r"often\s+in\s+|usually\s+of\b|commonly\s+in\b|\b[IVX]+\.\s+(?:trans|intrans|pass|mid))|"
    r"—\s*[IVX1-9]+\.\s*|—\s*\([0-9]+\)\s*)"
)
_LEADING_HEAD_COLON_RE = re.compile(
    r"^[†*.\s]*[\u0370-\u03ff\u1f00-\u1fff][^:]{0,520}:(?:—|\s)*"
)
_LEADING_CUNLIFFE_SENSE_RE = re.compile(
    r"^[†*.\s]*[\u0370-\u03ff\u1f00-\u1fff][^:]{0,240}?(?:\.\s+|\s+)(?:1|I)\s+(?=[A-Z])"
)
_LEADING_ML_PREFIX_STEPS: tuple[re.Pattern[str], ...] = (
    # Bounded etymology-plus-cf lead (no nested comma/whitespace quantifiers).
    re.compile(
        r"^from\s+[^:]{1,140}?cf\.\s+[\u0370-\u03ff\u1f00-\u1fff]+\s*",
        re.I,
    ),
    re.compile(
        r"^compare\s+the\s+morphological\s+problems\s+with\s+[\u0370-\u03ff\u1f00-\u1fff]+[,.;:\s]*",
        re.I,
    ),
    re.compile(
        r"^from\s+Root\s+!?[\u0370-\u03ff\u1f00-\u1fff]+[,.;:\s]*",
        re.I,
    ),
    re.compile(
        r"^(?:masc|fem|neut)\.\s+of\s+[\u0370-\u03ff\u1f00-\u1fff]+[,.;:\s]*",
        re.I,
    ),
    re.compile(
        r"^\[[^\]]{1,160}\][,.;:\s]*",
    ),
    re.compile(
        r"^[†*.\s]*[\u0370-\u03ff\u1f00-\u1fff][\u0370-\u03ff\u1f00-\u1fff,\s.*()\-–—0-9]*",
        re.I,
    ),
    re.compile(
        r"^(?:Doric|Ionic|Attic|Epic|Aeolic|gen|dat|acc|nom|fut|aor2?|pf|perf|mid|pass|act|part|pple|pres|impf|inf)\.?(?:,\s*|\s+)of\s+[\u0370-\u03ff\u1f00-\u1fff]+[,.;:\s]*",
        re.I,
    ),
    re.compile(
        r"^used\s+as\s+(?:adj|adv|subst|noun)\.?\s*",
        re.I,
    ),
    re.compile(r"^in\s+local\s+sense,?\s*", re.I),
    re.compile(
        r"^(?:(?:I+|1)\.?\s+)?(?:trans|intrans|intr|pass|mid|med|act|absol|abs)\.?[,\s]+",
        re.I,
    ),
)


def _strip_leading_ml_prefixes(s: str) -> str:
    """Strip leading Middle Liddell / LSJ etymology and grammar tags in linear O(N) time."""
    for _ in range(16):
        if not s:
            break
        advanced = False
        for pat in _LEADING_ML_PREFIX_STEPS:
            m = pat.match(s)
            if m and m.end() > 0:
                s = s[m.end() :].lstrip()
                advanced = True
                break
        if not advanced:
            break
    return s
_TLG_NOTE_RE = re.compile(r"\btlg\d{4}\.tlg\d{3}\b", re.I)


def _extract_tlg_id(
    context: Mapping[str, Any] | None = None,
    *,
    doc: Any = None,
    target: str = "",
    doc_id: str = "",
) -> str:
    """Extract canonical lowercase ``tlgXXXX.tlgYYY`` identifier when present."""
    if context:
        direct = str(context.get("tlg_id") or context.get("tlg") or "").strip()
        if _TLG_NOTE_RE.fullmatch(direct):
            return direct.lower()
        wm = context.get("work_meta")
        if isinstance(wm, Mapping):
            wm_tlg = str(wm.get("tlg_id") or wm.get("tlg") or "").strip()
            if _TLG_NOTE_RE.fullmatch(wm_tlg):
                return wm_tlg.lower()
    if doc is not None and getattr(doc, "meta", None) is not None:
        for note in getattr(doc.meta, "notes", ()) or ():
            m = _TLG_NOTE_RE.search(str(note))
            if m:
                return m.group(0).lower()
    for cand in (target, doc_id):
        m = _TLG_NOTE_RE.search(str(cand or ""))
        if m:
            return m.group(0).lower()
    return ""


def recommended_lexica_for_context(
    context: Mapping[str, Any] | None = None,
    *,
    title: str = "",
    doc_id: str = "",
    target: str = "",
) -> tuple[str, tuple[str, ...]]:
    """Return ``(profile_label, preferred_lexicon_ids)`` suited to a Greek text's register/author.

    Pure stdlib; never performs network I/O or mutates global lexicon state.
    """
    ctx = context or {}
    tlg_id = _extract_tlg_id(ctx, target=target, doc_id=doc_id)
    raw_wm = ctx.get("work_meta")
    wm: Mapping[str, Any] = raw_wm if isinstance(raw_wm, Mapping) else {}
    collection = str(wm.get("collection") or ctx.get("collection") or "").strip().lower()
    author = " ".join(
        str(x or "")
        for x in (wm.get("author"), wm.get("english_author"), ctx.get("author"))
    ).lower()
    title_blob = " ".join(
        str(x or "")
        for x in (title, wm.get("title"), wm.get("english_title"), doc_id, target)
    ).lower()
    testament = str(ctx.get("testament") or "").strip().lower()
    is_biblical = bool(ctx.get("is_biblical"))
    target_low = (target or "").strip().lower().removesuffix("-corpus")

    # 1. Biblical: New Testament / Apostolic Fathers
    if testament == "nt" or target_low in ("nt", "apostolic-fathers") or "john-1.1" in doc_id.lower():
        return (
            "New Testament & Koine",
            ("thayer", "abbott-smith", "dodson", "middle-liddell", "lsj"),
        )

    # 2. Biblical: Septuagint (LXX) / Second Temple Pseudepigrapha
    if testament == "lxx" or target_low in ("lxx", "pseudepigrapha"):
        return (
            "Septuagint (LXX) & Hellenistic",
            ("abbott-smith", "thayer", "middle-liddell", "lsj", "dodson"),
        )

    # 3. Homeric & Archaic Epic (Homer, Homeric Hymns, Hesiod, Homer Multitext)
    if (
        tlg_id.startswith(("tlg0012.", "tlg0013.", "tlg0020."))
        or target_low == "homer-scholia"
        or any(k in author or k in title_blob for k in ("homer", "iliad", "ilias", "odyssey", "odyssea", "hesiod"))
    ):
        return (
            "Homeric & Epic Greek",
            ("autenrieth", "cunliffe", "middle-liddell", "lsj"),
        )

    # 4. Thucydides (Bétant Lexicon Thucydideum)
    if tlg_id.startswith("tlg0003.") or "thucydid" in author or "peloponnesian" in title_blob:
        return (
            "Thucydides",
            ("betant", "middle-liddell", "lsj"),
        )

    # 5. Xenophon (Mather & Hewitt Anabasis vocabulary + classical)
    if tlg_id.startswith("tlg0032.") or "xenophon" in author:
        return (
            "Xenophon",
            ("mather", "middle-liddell", "lsj"),
        )

    # 6. Patristic / Church Fathers / Patrologia Graeca
    if (
        collection in ("chrysostom", "church-fathers-early", "church-fathers-late")
        or target_low in ("chrysostom", "church-fathers-early", "church-fathers-late", "patrologia", "patrologia-graeca")
    ):
        return (
            "Patristic Greek",
            ("middle-liddell", "lsj", "abbott-smith", "thayer"),
        )

    # 7. Generic Biblical fallback if flagged biblical without testament
    if is_biblical:
        return (
            "Biblical & Koine Greek",
            ("thayer", "abbott-smith", "dodson", "middle-liddell", "lsj"),
        )

    # 8. Classical, Hellenistic, Imperial, Late Antique, Byzantine, Epigraphy & Papyri
    return (
        "Classical & Literary Greek",
        ("middle-liddell", "lsj"),
    )


def _auto_activate_cached_lexica(
    preferred: Sequence[str],
    *,
    is_biblical: bool = False,
) -> list[str]:
    """Auto-activate already-cached lexica matching ``preferred`` with zero network I/O.

    Respects explicit manual deactivations stored in ``_MANUAL_LEXICON_OVERRIDES``.
    Returns the list of lexicon IDs newly activated by this call.
    """
    from ..data import _REMOTE, cache_dir, is_downloaded
    from ..greek import bible, lexicons

    activated: list[str] = []
    cdir = cache_dir()
    with _NLP_STATE_LOCK:
        currently_active = set(lexicons.active_lexica())
        for lid in preferred:
            if _MANUAL_LEXICON_OVERRIDES.get(lid) is False:
                continue
            if lid in currently_active:
                continue
            if lid == "dodson":
                try:
                    lexicons.use_lexicon("dodson")
                    currently_active.add("dodson")
                    activated.append("dodson")
                except Exception:
                    pass
                continue
            spec = _REMOTE.get(f"{lid}-index")
            cached = (spec is not None and is_downloaded(spec, cdir)) or (
                cdir / f"{lid}-index.json.gz"
            ).is_file()
            if not cached:
                continue
            try:
                lexicons.use_lexicon(lid, build=False)
                currently_active.add(lid)
                activated.append(lid)
            except Exception:
                pass

        if (
            is_biblical
            and _MANUAL_LEXICON_OVERRIDES.get("strongs-greek") is not False
            and not bible.strongs_loaded()
        ):
            s_spec = _REMOTE.get("strongs-greek")
            if s_spec is not None and is_downloaded(s_spec, cdir):
                try:
                    bible.use_strongs(fetch=False)
                    activated.append("strongs-greek")
                except Exception:
                    pass
    return activated


def _clean_concise_gloss(raw: str, headword: str = "", lex_id: str = "") -> str:
    """Extract a clean, concise English interlinear gloss from a dictionary snippet.

    Returns ``""`` when ``raw`` contains only Greek headwords, morphological notes,
    or bare grammatical tags (such as ``"trans.,"``) so callers fall through to the
    next lexicon or entry body.
    """
    s = " ".join((raw or "").replace("\x00", " ").strip().split())
    if not s:
        return ""

    # 1. Strip Cunliffe sense-1 preamble first ("ἄλγος τό. 1 Pain, distress: ἀ. ἱκάνει...")
    #    so step 2 does not mistake the example-introducing colon for a headword colon.
    m_cun = _LEADING_CUNLIFFE_SENSE_RE.match(s)
    if m_cun and len(s) > m_cun.end():
        s = s[m_cun.end() :].strip()

    # 2. Strip Autenrieth / LSJ headword-colon prefix ("ἀείδω (...), fut. ...: sing—I. trans.")
    #    For Autenrieth, 97%+ of entries place morphological notes before the first ':' and the
    #    English gloss immediately after it. For other lexica (e.g. Middle Liddell entries like
    #    "τροφεύς ... one who rears or brings up ... Aesch.:—metaph. ..."), require zero non-junk
    #    English words before ':' so primary senses are never lost.
    if ":" in s:
        m_hc = _LEADING_HEAD_COLON_RE.match(s)
        if m_hc and len(s) > m_hc.end():
            prefix = s[: m_hc.end() - 1]
            after = s[m_hc.end() :].strip()
            prefix_en = [
                w for w in _LATIN_WORD_RE.findall(prefix) if not _GLOSS_JUNK_ONLY_RE.fullmatch(w)
            ]
            if (
                (lex_id == "autenrieth" or (";" not in prefix and len(prefix_en) == 0))
                and after
                and _LATIN_WORD_RE.search(after)
            ):
                s = after

    # 3. Strip Middle Liddell / LSJ etymology, Greek headwords, and bare voice/transitivity tags
    s = re.sub(r"^(?:a_copul(?:\s+or\s+a_euphon)?|deriv\.?\s+uncertain)[,.;:\s]+", "", s, flags=re.I).strip()
    s = _strip_leading_ml_prefixes(s).strip()
    s = re.sub(r"^(?:[A-Z]|[IVX]+|\d+)\)[,.;:\s]+", "", s).strip()
    s = re.sub(r"^(?:i\.\s*e\.|e\.\s*g\.|lit\.|prop\.)\s+", "", s, flags=re.I).strip()
    s = _strip_leading_ml_prefixes(s).strip()

    # Reject pure etymology/morphological-root preambles that carry no English gloss ("* !ὄρω is the Root...")
    if re.match(r"^(?:\*\s*!?\S+\s+)?is\s+the\s+root\b", s, flags=re.I):
        return ""

    # Remove inline bracketed etymology at start ("[metrical variant ...]")
    while s.startswith("[") and "]" in s:
        s = s.split("]", 1)[1].strip()

    # Cut at first Greek quotation/citation/abbreviation tail
    m_cut = _CITE_CUT_RE.search(s)
    if m_cut and m_cut.start() >= 3:
        s = s[: m_cut.start()].strip()

    # Cut at inline colon introducing Greek examples ("Wrath, ire : μῆνιν ἄειδε...")
    if ":" in s:
        left, _, right = s.partition(":")
        if _GREEK_WORD_RE.search(right) and _LATIN_WORD_RE.search(left):
            s = left.strip()

    # Cut trailing Greek phrase if preceded by solid English gloss
    m_gr = _GREEK_WORD_RE.search(s)
    if m_gr and m_gr.start() >= 4:
        before_gr = s[: m_gr.start()].rstrip(" ,;:—–-(")
        if _LATIN_WORD_RE.search(before_gr):
            s = before_gr

    # Clean dangling punctuation, trailing ', opp' / ', cf' fragments, and normalize quotes
    s = re.sub(r",?\s*i\.\s*e\.?,?\s*", ", ", s, flags=re.I)
    s = re.sub(r"[,;\s]+\b(?:opp|cf|esp|freq|lit|metaph|prop)\.?(?:\s+to)?\s*$", "", s, flags=re.I)
    s = s.replace("‘", "").replace("’", "'").replace("“", "").replace("”", "")
    s = re.sub(r",\s*,+", ", ", s)
    s = re.sub(r"\s+", " ", s).strip(" ,;:—–-.'\"`()")
    if not s:
        return ""

    # Reject pure grammatical/citation noise with no real English gloss word
    en_words = _LATIN_WORD_RE.findall(s)
    meaningful = [w for w in en_words if not _GLOSS_JUNK_ONLY_RE.fullmatch(w)]
    if not meaningful:
        return ""

    # Trim cleanly on a word/clause boundary to <= 52 chars
    if len(s) > 52:
        cut = s[:52]
        for sep in ("; ", ", "):
            idx = cut.rfind(sep)
            if idx >= 14:
                cut = cut[:idx]
                break
        else:
            sp = cut.rfind(" ")
            if sp >= 14:
                cut = cut[:sp]
        s = cut.rstrip(" ,;:—–-(")
    return s


def _short_gloss(
    surface: str,
    lemma: str,
    existing: str | None,
    *,
    preferred_lexica: Sequence[str] = (),
    is_biblical: bool = False,
) -> tuple[str, str]:
    """Return ``(concise_gloss, strongs_id)`` using annotations, work-ordered lexica, or offline Strong's.

    Binds the zero-ONNX offline cascade around dictionary lookups because ``lemma`` has
    already been computed in full sentence context; otherwise a dictionary miss while
    the neural pipeline is active would fire single-token 213 MB ONNX forward passes.
    """
    from ..greek import lexicons
    from ..greek.bible import strongs_entry
    from ..greek.runtime import GreekPipeline, _bind

    with _bind(GreekPipeline()):
        strongs_id = ""
        if existing:
            gloss = existing.strip()
            ent = strongs_entry(lemma or surface, allow_fetch=False)
            if ent is not None:
                strongs_id = ent.strongs
            return (gloss[:64], strongs_id)

        active_set = set(lexicons.active_lexica())
        if active_set:
            ordered_ids = [lid for lid in preferred_lexica if lid in active_set]
            for lid in lexicons.active_lexica():
                if lid not in ordered_ids:
                    ordered_ids.append(lid)

            fallback_raw = ""
            for lid in ordered_ids:
                for cand in (lemma, surface):
                    if not cand:
                        continue
                    try:
                        hit = lexicons.entry(cand, dictionary=lid)
                    except Exception:
                        hit = None
                    if hit is None:
                        continue
                    cleaned = _clean_concise_gloss(hit.gloss or "", hit.headword, lid)
                    if not cleaned and hit.body and hit.body != hit.gloss:
                        cleaned = _clean_concise_gloss(hit.body[:650], hit.headword, lid)
                    if cleaned:
                        ent = strongs_entry(lemma or surface, allow_fetch=False)
                        return (cleaned, ent.strongs if ent else "")
                    if not fallback_raw and hit.gloss:
                        fallback_raw = hit.gloss.strip()[:56]
            if fallback_raw:
                ent = strongs_entry(lemma or surface, allow_fetch=False)
                return (fallback_raw, ent.strongs if ent else "")

        ent = strongs_entry(lemma or surface, allow_fetch=False)
        if ent is None and lemma and surface and _fold(lemma) != _fold(surface):
            ent = strongs_entry(surface, allow_fetch=False)
        if ent is not None:
            return (ent.gloss.strip()[:64], ent.strongs)
        return ("", "")


def _enrich_tokens_and_sentences(
    tokens_raw: list[dict[str, Any]],
    *,
    prefer_gold: bool = False,
    is_biblical: bool = False,
    preferred_lexica: Sequence[str] = (),
    cancel_gen: int | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Run active Greek NLP pipeline (neural when active, else baseline + gold) over tokens.

    Returns ``(enriched_tokens, sentences)`` where each sentence carries token indices and
    dependency arcs ready for inline SVG rendering.
    """
    from ..greek import calibrate, joint, lemmatize, pos_tag

    # Partition tokens into logical sentences:
    # - Biblical texts break at verse boundaries (`t_ref != last_ref`) and sentence punctuation.
    # - Poetic/literary works (Homer, tragedy, prose) group across line refs (`1.1`, `1.2`, ...)
    #   by Greek sentence-ending punctuation up to 48 tokens so enjambed sentences parse intact
    #   and avoid multiplying neural forward passes by 3-4x.
    sent_groups: list[list[int]] = []
    cur: list[int] = []
    last_ref: str | None = None
    last_line: int | None = None
    max_sent_len = 65 if is_biblical else 48

    for idx, t in enumerate(tokens_raw):
        t_ref = t.get("ref")
        t_line = t.get("line_no")
        if cur:
            if is_biblical and t_ref and last_ref and t_ref != last_ref:
                sent_groups.append(cur)
                cur = []
            elif (
                not t_ref
                and t_line is not None
                and last_line is not None
                and t_line != last_line
                and len(cur) >= 18
            ):
                sent_groups.append(cur)
                cur = []
        cur.append(idx)
        last_ref = t_ref
        last_line = t_line
        txt = t["text"]
        if txt.endswith(_SENTENCE_END_PUNCT) and len(cur) >= 1:
            sent_groups.append(cur)
            cur = []
        elif len(cur) >= max_sent_len:
            sent_groups.append(cur)
            cur = []
    if cur:
        sent_groups.append(cur)

    enriched: list[dict[str, Any]] = [dict(t) for t in tokens_raw]
    sentences: list[dict[str, Any]] = []
    gloss_cache: dict[tuple[str, str], tuple[str, str]] = {}

    with _NLP_STATE_LOCK:
        neural_model = joint.active()
        cal_active = calibrate.active() is not None or calibrate.active_registry() is not None

    # Run neural inference in bounded length-bucketed batches of 8 (2-4x faster on CPU,
    # bounded RAM, exact 6-field parity on equal-length buckets) with cancellation checks.
    sent_words_all: list[list[str]] = [[enriched[i]["text"] for i in idxs] for idxs in sent_groups]
    analyses: list[Any] = [None] * len(sent_groups)
    sent_warnings: list[str | None] = [None] * len(sent_groups)

    if neural_model is not None and sent_groups:
        chunk_size = 8
        non_empty_indices = [i for i, ws in enumerate(sent_words_all) if ws]
        for start in range(0, len(non_empty_indices), chunk_size):
            if _is_open_superseded(cancel_gen):
                raise RequestSupersededError()
            chunk_ids = non_empty_indices[start : start + chunk_size]
            chunk_words = [sent_words_all[i] for i in chunk_ids]
            with _NLP_STATE_LOCK:
                if joint.active() is None:
                    break
                try:
                    batch_out = joint.analyze_sentences(
                        chunk_words,
                        batch_size=min(chunk_size, len(chunk_words)),
                        length_bucket=True,
                        with_probs=cal_active,
                        domain="literary" if cal_active else None,
                        long_input="windowed",
                    )
                    for i, res in zip(chunk_ids, batch_out):
                        analyses[i] = res
                except Exception:
                    for i in chunk_ids:
                        if _is_open_superseded(cancel_gen):
                            raise RequestSupersededError()
                        try:
                            analyses[i] = joint.analyze_sentence(
                                sent_words_all[i],
                                with_probs=cal_active,
                                domain="literary" if cal_active else None,
                                long_input="windowed",
                            )
                        except Exception as exc:
                            analyses[i] = None
                            sent_warnings[i] = (
                                f"neural analysis failed ({type(exc).__name__}: {exc}); "
                                "fell back to offline baseline"
                            )

    with _NLP_STATE_LOCK:
        for s_idx, idxs in enumerate(sent_groups):
            words = sent_words_all[s_idx]
            ana = analyses[s_idx]
            sent_warning = sent_warnings[s_idx]

            sent_toks_out: list[dict[str, Any]] = []
            for pos_in_s, global_i in enumerate(idxs):
                tok = enriched[global_i]
                ann = tok.get("annotations") or {}
                surface = tok["text"]
                lookup_surface = _strip_edge_punct(surface)

                gold_lem = str(ann.get("lemma") or "")
                gold_upos = str(ann.get("upos") or "")
                gold_morph = str(ann.get("morph") or "")
                gold_strongs = str(ann.get("strongs") or "")
                gold_gloss = str(ann.get("gloss") or "")

                robinson = (
                    gold_morph
                    if (gold_morph and ("-" in gold_morph or gold_morph in _ROB_POS))
                    else ""
                )
                robinson_decoded = decode_robinson(robinson) if robinson else {}

                if ana is not None:
                    n_upos = ana.upos[pos_in_s]
                    n_xpos = ana.xpos[pos_in_s]
                    n_feats = ana.feats[pos_in_s]
                    n_lem = ana.lemma[pos_in_s]
                    n_head = int(ana.head[pos_in_s])
                    n_rel = ana.deprel[pos_in_s]
                    n_src = ana.lemma_source[pos_in_s].value if ana.lemma_source else "neural"
                    cal_confs = _workspace.extract_live_calibrated_confidences(
                        ana, pos_in_s, cal_active=cal_active
                    )
                    lemma = gold_lem if (prefer_gold and gold_lem) else n_lem
                    upos = gold_upos if (prefer_gold and gold_upos) else n_upos
                    xpos = n_xpos
                    feats = n_feats
                    head_rel_sent = n_head
                    relation = n_rel
                    lemma_source = "corpus-gold" if (prefer_gold and gold_lem) else n_src
                else:
                    if sent_warning is not None:
                        from ..greek.runtime import GreekPipeline, _bind

                        with _bind(GreekPipeline()):
                            lemma = gold_lem or lemmatize(lookup_surface)
                            upos = (
                                gold_upos
                                or (
                                    gold_morph
                                    if gold_morph
                                    in {
                                        "NOUN",
                                        "VERB",
                                        "ADJ",
                                        "ADV",
                                        "ADP",
                                        "DET",
                                        "PRON",
                                        "CCONJ",
                                        "SCONJ",
                                        "PART",
                                        "NUM",
                                        "INTJ",
                                        "PROPN",
                                        "AUX",
                                        "PUNCT",
                                        "X",
                                    }
                                    else ""
                                )
                                or pos_tag(lookup_surface)
                            )
                    else:
                        lemma = gold_lem or lemmatize(lookup_surface)
                        upos = (
                            gold_upos
                            or (
                                gold_morph
                                if gold_morph
                                in {
                                    "NOUN",
                                    "VERB",
                                    "ADJ",
                                    "ADV",
                                    "ADP",
                                    "DET",
                                    "PRON",
                                    "CCONJ",
                                    "SCONJ",
                                    "PART",
                                    "NUM",
                                    "INTJ",
                                    "PROPN",
                                    "AUX",
                                    "PUNCT",
                                    "X",
                                }
                                else ""
                            )
                            or pos_tag(lookup_surface)
                        )
                    xpos = str(ann.get("xpos") or "")
                    feats = str(ann.get("feats") or "")
                    head_rel_sent = _workspace.parse_head_int(ann.get("head"))
                    raw_rel = str(ann.get("deprel") or ann.get("relation") or "").strip()
                    relation = "" if raw_rel == "_" else raw_rel
                    lemma_source = str(
                        ann.get("lemma_source")
                        or ann.get("annotation_source")
                        or ("corpus-gold" if gold_lem else "offline-rule")
                    )
                    cal_confs = _workspace.extract_persisted_confidences(ann)

                rev_meta = _workspace.extract_persisted_review_meta(ann)
                if (
                    ana is not None
                    and not rev_meta["lemma_verified"]
                    and ana.lemma_verified
                    and pos_in_s < len(ana.lemma_verified)
                ):
                    rev_meta["lemma_verified"] = bool(ana.lemma_verified[pos_in_s])

                cache_key = (lookup_surface, lemma)
                if cache_key not in gloss_cache:
                    gloss_cache[cache_key] = _short_gloss(
                        lookup_surface,
                        lemma,
                        gold_gloss or None,
                        preferred_lexica=preferred_lexica,
                        is_biblical=is_biblical,
                    )
                gloss_val, resolved_strongs = gloss_cache[cache_key]
                raw_strongs = gold_strongs or resolved_strongs
                if raw_strongs:
                    from ..greek.bible import normalize_strongs_id

                    strongs_val = normalize_strongs_id(raw_strongs) or raw_strongs
                else:
                    strongs_val = ""

                head_global: int | None = None
                if head_rel_sent > 0 and (head_rel_sent - 1) < len(idxs):
                    head_global = idxs[head_rel_sent - 1]

                tok.update(
                    {
                        "id": global_i,
                        "text": surface,
                        "lemma": lemma,
                        "lemma_folded": _fold(lemma),
                        "lemma_source": lemma_source,
                        "upos": upos,
                        "xpos": xpos,
                        "xpos_decoded": decode_xpos(xpos),
                        "feats": feats,
                        "robinson": robinson,
                        "robinson_decoded": robinson_decoded,
                        "head_sent": head_rel_sent,
                        "head_global": head_global,
                        "relation": relation,
                        "gloss": gloss_val,
                        "strongs": strongs_val,
                        "confidence_pos": cal_confs["confidence_pos"],
                        "confidence_lemma": cal_confs["confidence_lemma"],
                        "confidence_morph": cal_confs["confidence_morph"],
                        "confidence_head": cal_confs["confidence_head"],
                        "confidence_deprel": cal_confs["confidence_deprel"],
                        "sentence_index": s_idx,
                        "sentence_token_index": pos_in_s,
                        **rev_meta,
                    }
                )
                tok.pop("annotations", None)
                sent_toks_out.append(
                    {
                        "id": global_i,
                        "index": pos_in_s + 1,
                        "text": surface,
                        "lemma": lemma,
                        "upos": upos,
                        "xpos": xpos,
                        "feats": feats,
                        "gloss": gloss_val,
                        "head": head_rel_sent,
                        "relation": relation,
                        "confidence_pos": cal_confs["confidence_pos"],
                        "confidence_lemma": cal_confs["confidence_lemma"],
                        "confidence_morph": cal_confs["confidence_morph"],
                        "confidence_head": cal_confs["confidence_head"],
                        "confidence_deprel": cal_confs["confidence_deprel"],
                    }
                )

            has_deps = any(t["relation"] for t in sent_toks_out)
            sent_constructions = (
                _workspace.recognize_sentence_constructions(sent_toks_out) if has_deps else []
            )
            sent_entry: dict[str, Any] = {
                "index": s_idx,
                "ref": enriched[idxs[0]].get("ref") if idxs else None,
                "text": " ".join(words),
                "token_ids": idxs,
                "has_dependencies": has_deps,
                "constructions": sent_constructions,
                "tokens": sent_toks_out,
            }
            if sent_warning is not None:
                sent_entry["warning"] = sent_warning
            sentences.append(sent_entry)

        return enriched, sentences


def _build_reader_payload(
    *,
    title: str,
    subtitle: str,
    target: str,
    doc_id: str,
    doc_index: int,
    documents_menu: list[dict[str, Any]],
    total_documents: int | None = None,
    raw_tokens: list[dict[str, Any]],
    total_tokens_in_doc: int,
    offset: int,
    max_tokens: int,
    provenance: dict[str, Any],
    context: dict[str, Any],
    doc_translations: list[str] | None = None,
    prefer_gold: bool = False,
    custom_translation: str | None = None,
    cancel_gen: int | None = None,
) -> dict[str, Any]:
    """Assemble the unified Reader JSON payload shared by corpus, Bible, and scratchpad views."""
    from ..greek import lexicons as _lex_mod

    is_biblical_ctx = bool(context.get("is_biblical"))
    tlg_id = _extract_tlg_id(context, target=target, doc_id=doc_id)
    if tlg_id and not context.get("tlg_id"):
        context["tlg_id"] = tlg_id

    lex_label, preferred_lexica = recommended_lexica_for_context(
        context, title=title, doc_id=doc_id, target=target
    )
    auto_activated = _auto_activate_cached_lexica(
        preferred_lexica, is_biblical=is_biblical_ctx
    )
    context["lexicon_profile"] = {
        "label": lex_label,
        "recommended": list(preferred_lexica),
        "auto_activated": auto_activated,
        "active": list(_lex_mod.active_lexica()),
    }

    enriched, sentences = _enrich_tokens_and_sentences(
        raw_tokens,
        prefer_gold=prefer_gold,
        is_biblical=is_biblical_ctx,
        preferred_lexica=preferred_lexica,
        cancel_gen=cancel_gen,
    )
    calibration_summary = _workspace.attach_uncertainty_fields(enriched, sentences)
    constructions_count = sum(len(s.get("constructions") or []) for s in sentences)
    warnings = list(dict.fromkeys(str(s["warning"]) for s in sentences if s.get("warning")))

    # Resolve parallel translations:
    # custom > NT/LXX cached or landmark > Classical SQLite > doc.translations / sample table
    translation_info: dict[str, Any] = {
        "available": False,
        "source": "",
        "license": "",
        "document_text": "",
        "by_ref": {},
        "range_labels": {},
        "downloadable_asset": "",
        "downloadable_label": "",
        "reason": "",
    }
    if custom_translation and custom_translation.strip():
        translation_info = {
            "available": True,
            "source": "User-supplied parallel translation",
            "license": "Local session",
            "document_text": custom_translation.strip(),
            "by_ref": {},
            "range_labels": {},
            "downloadable_asset": "",
            "downloadable_label": "",
            "reason": "",
        }
    else:
        refs_in_page = list(dict.fromkeys(str(t["ref"]) for t in enriched if t.get("ref")))
        is_lxx = context.get("testament") == "lxx"
        is_nt = context.get("testament") == "nt"
        v_trans = (
            lookup_verse_translations(refs_in_page, is_lxx=is_lxx)
            if (is_nt or is_lxx)
            else None
        )
        c_trans = (
            lookup_classical_translations(tlg_id, refs_in_page)
            if (v_trans is None and tlg_id and refs_in_page)
            else None
        )
        picked_ref_trans = v_trans if (v_trans is not None and v_trans.by_ref) else c_trans
        if picked_ref_trans is not None and picked_ref_trans.by_ref:
            translation_info = {
                "available": True,
                "source": picked_ref_trans.source,
                "license": picked_ref_trans.license,
                "document_text": " ".join(
                    picked_ref_trans.by_ref[r]
                    for r in refs_in_page
                    if r in picked_ref_trans.by_ref
                ),
                "by_ref": dict(picked_ref_trans.by_ref),
                "range_labels": dict(picked_ref_trans.range_labels or {}),
                "downloadable_asset": "",
                "downloadable_label": "",
                "reason": "",
            }
        else:
            d_trans = lookup_doc_translation(doc_id, doc_translations)
            if d_trans is not None and d_trans.document_text:
                translation_info = {
                    "available": True,
                    "source": d_trans.source,
                    "license": d_trans.license,
                    "document_text": d_trans.document_text,
                    "by_ref": {},
                    "range_labels": {},
                    "downloadable_asset": "",
                    "downloadable_label": "",
                    "reason": "",
                }
            else:
                hint = translation_availability_hint(
                    is_nt=is_nt, is_lxx=is_lxx, tlg_id=tlg_id
                )
                translation_info["downloadable_asset"] = str(
                    hint.get("downloadable_asset") or ""
                )
                translation_info["downloadable_label"] = str(
                    hint.get("downloadable_label") or ""
                )
                translation_info["reason"] = str(hint.get("reason") or "")

    # Build display blocks (grouped by verse ref for Biblical texts, or by line/paragraph for literary)
    blocks: list[dict[str, Any]] = []
    if any(t.get("ref") for t in enriched):
        by_ref_order: list[str] = []
        by_ref_toks: dict[str, list[dict[str, Any]]] = {}
        by_ref_mt: dict[str, str] = {}
        for t in enriched:
            r = str(t.get("ref") or doc_id)
            if r not in by_ref_toks:
                by_ref_order.append(r)
                by_ref_toks[r] = []
            by_ref_toks[r].append(t)
            if t.get("mt_ref"):
                by_ref_mt[r] = str(t["mt_ref"])
        range_labels = translation_info.get("range_labels") or {}
        for r in by_ref_order:
            blocks.append(
                {
                    "kind": "verse",
                    "ref": r,
                    "mt_ref": by_ref_mt.get(r),
                    "translation": translation_info["by_ref"].get(r, ""),
                    "translation_range": range_labels.get(r, ""),
                    "tokens": by_ref_toks[r],
                }
            )
    else:
        by_line_order: list[int] = []
        by_line_toks: dict[int, list[dict[str, Any]]] = {}
        for t in enriched:
            raw_ln = t.get("line_no")
            ln = int(raw_ln) if raw_ln is not None and raw_ln != "" else 1
            if ln not in by_line_toks:
                by_line_order.append(ln)
                by_line_toks[ln] = []
            by_line_toks[ln].append(t)
        for ln in by_line_order:
            blocks.append(
                {
                    "kind": "line",
                    "line_no": ln,
                    "ref": f"L{ln}",
                    "translation": "",
                    "tokens": by_line_toks[ln],
                }
            )

    # Document lexical statistics & clickable lemma frequency index
    pos_counts = Counter(t["upos"] for t in enriched if t.get("upos"))
    lemma_occ: dict[str, list[int]] = {}
    lemma_display: dict[str, str] = {}
    lemma_gloss: dict[str, str] = {}
    lemma_pos: dict[str, str] = {}
    for t in enriched:
        lf = t.get("lemma_folded") or _fold(t.get("lemma") or t["text"])
        if not lf or not any(ch.isalpha() for ch in lf):
            continue
        lemma_occ.setdefault(lf, []).append(t["id"])
        lemma_display.setdefault(lf, t.get("lemma") or t["text"])
        if t.get("gloss") and lf not in lemma_gloss:
            lemma_gloss[lf] = t["gloss"]
        if t.get("upos") and lf not in lemma_pos:
            lemma_pos[lf] = t["upos"]

    top_lemmas = [
        {
            "lemma": lemma_display[lf],
            "folded": lf,
            "count": len(ids),
            "upos": lemma_pos.get(lf, ""),
            "gloss": lemma_gloss.get(lf, ""),
            "token_ids": ids,
        }
        for lf, ids in sorted(lemma_occ.items(), key=lambda kv: (-len(kv[1]), kv[0]))[:60]
    ]

    return {
        "title": title,
        "subtitle": subtitle,
        "target": target,
        "doc_id": doc_id,
        "doc_index": doc_index,
        "documents": documents_menu,
        "total_documents": total_documents if total_documents is not None else len(documents_menu),
        "pagination": {
            "offset": offset,
            "limit": max_tokens,
            "returned_tokens": len(enriched),
            "total_tokens": total_tokens_in_doc,
            "has_more": (offset + len(enriched)) < total_tokens_in_doc,
        },
        "blocks": blocks,
        "sentences": sentences,
        "constructions_count": constructions_count,
        "calibration_summary": calibration_summary,
        "warnings": warnings,
        "translation": translation_info,
        "stats": {
            "tokens": len(enriched),
            "unique_lemmas": len(lemma_occ),
            "sentences": len(sentences),
            "constructions_count": constructions_count,
            "pos_counts": dict(pos_counts.most_common()),
            "top_lemmas": top_lemmas,
            "hapax_count": sum(1 for ids in lemma_occ.values() if len(ids) == 1),
        },
        "provenance": provenance,
        "context": context,
        "engine": engine_status_payload(),
    }


def _file_stat_sig(raw_target: str) -> tuple[int, int] | None:
    try:
        p = Path(raw_target)
        if p.is_file():
            st = p.stat()
            return (st.st_mtime_ns, st.st_size)
    except OSError:
        return None
    return None


def document_payload(
    target: str,
    *,
    doc_index: int = 0,
    ref: str | None = None,
    edition: str = "nestle1904",
    source_key: str | None = None,
    numbering: str = "lxx",
    max_tokens: int = 500,
    offset: int = 0,
    offline: bool = False,
) -> dict[str, Any]:
    """Load any PyAegean Greek corpus, Bible passage, collection work, or file for the visual reader."""
    import aegean
    from ..data import cache_dir
    from ..greek import bible
    from ..scripts.greek._collections import (
        collection_works,
        edition_candidates,
        resolve_collection_work,
    )

    raw_target = (target or "John 1:1-18").strip()
    raw_source_key = (source_key or "").strip() or None
    safe_limit = max(25, min(int(max_tokens), 1200))
    safe_offset = max(0, int(offset))
    cache_root = str(cache_dir().resolve())
    open_gen = _next_open_gen()
    fstat_top = _file_stat_sig(raw_target)
    from ..data import _REMOTE as _DATA_REMOTE_CHK, is_downloaded as _is_dl_chk

    c_root_chk = cache_dir()
    greek_upgrade_sig: tuple[bool, bool] | None = None
    if raw_target.lower() == "greek":
        greek_upgrade_sig = (
            _is_dl_chk(_DATA_REMOTE_CHK["classical-greek-corpus"], c_root_chk),
            _is_dl_chk(_DATA_REMOTE_CHK["homer-scholia-corpus"], c_root_chk),
        )
    trans_cache_sig = (
        _is_dl_chk(_DATA_REMOTE_CHK["nt-translations"], c_root_chk),
        _is_dl_chk(_DATA_REMOTE_CHK["lxx-translations"], c_root_chk),
        _is_dl_chk(_DATA_REMOTE_CHK["classical-translations"], c_root_chk),
    )

    def _make_page_cache_key() -> tuple[Any, ...]:
        return (
            cache_root,
            raw_target,
            int(doc_index),
            ref,
            edition,
            raw_source_key,
            numbering,
            safe_limit,
            safe_offset,
            bool(offline),
            fstat_top,
            _engine_cache_sig(),
            greek_upgrade_sig,
            trans_cache_sig,
        )

    page_cache_key = _make_page_cache_key()
    with _PAGE_CACHE_LOCK:
        cached_page = _PAGE_CACHE.get(page_cache_key)
        if cached_page is not None:
            _PAGE_CACHE.move_to_end(page_cache_key)
            return copy.deepcopy(cached_page)

    context: dict[str, Any] = {
        "is_biblical": False,
        "testament": None,
        "book": None,
        "ref": ref,
        "edition": edition,
        "source_key": raw_source_key,
        "numbering": numbering,
        "related_commentaries": [],
        "related_works": [],
        "work_meta": None,
    }

    bible_parsed = _try_parse_bible_target(raw_target, ref, edition, numbering)
    prefer_gold = False
    cache_key: tuple[Any, ...]
    override_docs_menu: list[dict[str, Any]] | None = None
    override_doc_index: int | None = None

    if bible_parsed is not None:
        testament, book_name, eff_ref, eff_num = bible_parsed
        context["is_biblical"] = True
        context["testament"] = testament
        context["book"] = book_name
        context["ref"] = eff_ref
        context["numbering"] = eff_num
        if testament == "nt":
            nt_ref = _normalize_nt_ref(eff_ref)
            cache_key = (cache_root, "nt", book_name, nt_ref, edition, bool(offline))
            corpus = _cached_corpus(
                cache_key,
                lambda: bible.load_nt(book_name, nt_ref, edition=edition, offline=offline),
            )
            prefer_gold = edition == "nestle1904"
            title = f"{book_name} {eff_ref or ''}".strip()
            subtitle = f"Greek New Testament · {edition}"
        else:
            cache_key = (cache_root, "lxx", book_name, eff_ref, eff_num, bool(offline))
            corpus = _cached_corpus(
                cache_key,
                lambda: bible.load_lxx(
                    book_name,
                    eff_ref,
                    numbering=eff_num,
                    interlinear=True,
                    offline=offline,
                ),
            )
            spec = bible.resolve_lxx_book(book_name)
            title = f"{spec.title} {eff_ref or ''}".strip()
            subtitle = f"Greek Septuagint (Swete LXX{' · Masoretic numbering' if eff_num == 'mt' else ''})"
        # Attach linked patristic commentaries for this Biblical book!
        try:
            comms = bible.patristic_commentaries(book=book_name)
            context["related_commentaries"] = _json_safe(comms[:40])
        except Exception:
            context["related_commentaries"] = []
    else:
        from ..core.catalog import CORPUS_BY_ID
        from ..data import _REMOTE as _DATA_REMOTE, is_downloaded as _is_downloaded
        from ..scripts.greek import perseus as _perseus_mod
        from ..scripts.greek._collections import (
            COLLECTION_IDS,
            collections as _greek_collections,
            load_collection_work,
        )

        raw_low = raw_target.lower()
        fstat = _file_stat_sig(raw_target)
        work_meta: dict[str, Any] | None = None
        eff_work_ref: str | None = ref.strip() if ref and ref.strip() else None

        col_slug = raw_low.removesuffix("-corpus")
        is_tlg_id = bool(re.match(r"^tlg\d{4}\.tlg\d{3}$", raw_low))
        is_pg_vol = bool(re.match(r"^pg\d+$", raw_low))
        is_known_corpus = col_slug in CORPUS_BY_ID or raw_low in CORPUS_BY_ID
        installed_cols = {
            str(c["id"]) for c in _greek_collections() if bool(c.get("installed"))
        }

        explicit_ogc_spec = raw_source_key or ""
        if not explicit_ogc_spec and edition:
            ed_clean = edition.strip()
            ed_low = ed_clean.lower()
            if ed_low.startswith("ogc") or (
                ":" in ed_low
                and ed_low.partition(":")[0].strip().removesuffix("-corpus") in COLLECTION_IDS
            ):
                explicit_ogc_spec = ed_clean

        if explicit_ogc_spec:
            col_hint = col_slug if col_slug in COLLECTION_IDS else None
            work_meta = resolve_collection_work(
                explicit_ogc_spec,
                collection_id=col_hint,
                strict=True,
            )
            wid_pick = str(work_meta["source_key"])
            col_pick = str(work_meta["collection"])
            cache_key = (cache_root, "ogc-work", col_pick, wid_pick, eff_work_ref, bool(offline))
            corpus = _cached_corpus(
                cache_key,
                lambda: load_collection_work(
                    wid_pick,
                    collection_id=col_pick,
                    ref=eff_work_ref,
                    offline=offline,
                    strict=True,
                ),
            )
        elif col_slug in COLLECTION_IDS:
            # Never materialize all 684–1,078 works in RAM just to render 1 work!
            col_list = collection_works(col_slug)
            if not col_list:
                raise ValueError(f"no works indexed in Greek collection {col_slug!r}")
            pick_idx = max(0, min(int(doc_index), len(col_list) - 1))
            work_meta = col_list[pick_idx]
            override_doc_index = pick_idx
            override_docs_menu = [
                {
                    "index": i,
                    "id": str(w["work_id"]),
                    "name": (
                        f"{w['author']}: {w['title']} ({w['english_title']})"
                        if w.get("english_title")
                        else f"{w['author']}: {w['title']}"
                    ),
                    "period": str(w.get("period") or ""),
                    "tokens": int(w.get("tokens") or 0),
                }
                for i, w in enumerate(col_list[:200])
            ]
            if pick_idx >= 200:
                w = work_meta
                override_docs_menu.append(
                    {
                        "index": pick_idx,
                        "id": str(w["work_id"]),
                        "name": (
                            f"{w['author']}: {w['title']} ({w['english_title']})"
                            if w.get("english_title")
                            else f"{w['author']}: {w['title']}"
                        ),
                        "period": str(w.get("period") or ""),
                        "tokens": int(w.get("tokens") or 0),
                    }
                )
            wid_pick = str(work_meta["source_key"])
            cache_key = (cache_root, "ogc-work", col_slug, wid_pick, eff_work_ref, bool(offline))
            corpus = _cached_corpus(
                cache_key,
                lambda: load_collection_work(
                    wid_pick,
                    collection_id=col_slug,
                    ref=eff_work_ref,
                    offline=offline,
                    strict=True,
                ),
            )
        elif raw_low.startswith("ogc") or (
            ":" in raw_target and raw_target.partition(":")[0].strip().lower().removesuffix("-corpus") in COLLECTION_IDS
        ):
            try:
                work_meta = resolve_collection_work(raw_target)
            except Exception:
                work_meta = None
            if work_meta is not None:
                wid_pick = str(work_meta["source_key"])
                col_pick = str(work_meta["collection"])
                cache_key = (cache_root, "ogc-work", col_pick, wid_pick, eff_work_ref, bool(offline))
                corpus = _cached_corpus(
                    cache_key,
                    lambda: load_collection_work(
                        wid_pick,
                        collection_id=col_pick,
                        ref=eff_work_ref,
                        offline=offline,
                        strict=True,
                    ),
                )
            else:
                cache_key = (cache_root, "open", raw_target, fstat, bool(offline))
                corpus = _cached_corpus(
                    cache_key,
                    lambda: aegean.open(raw_target, offline=offline),
                )
        elif is_tlg_id:
            # Prefer cached standalone TEI XML if already fetched; otherwise serve instantly
            # from an installed OGC collection bundle when available locally.
            has_tei = _perseus_mod._find_cached_xml(raw_target) is not None
            ogc_fallback: dict[str, Any] | None = None
            if not has_tei:
                try:
                    all_cands = edition_candidates(raw_target)
                    installed_cands = [
                        c for c in all_cands if str(c.get("collection") or "") in installed_cols
                    ]
                    if installed_cands:
                        chosen = dict(installed_cands[0])
                        chosen["ambiguous_tlg"] = len(all_cands) > 1
                        chosen["edition_candidates"] = all_cands if len(all_cands) > 1 else []
                        ogc_fallback = chosen
                except Exception:
                    ogc_fallback = None
            if ogc_fallback is not None:
                work_meta = ogc_fallback
                wid_pick = str(work_meta["source_key"])
                col_pick = str(work_meta["collection"])
                cache_key = (cache_root, "ogc-work", col_pick, wid_pick, eff_work_ref, True)
                corpus = _cached_corpus(
                    cache_key,
                    lambda: load_collection_work(
                        wid_pick,
                        collection_id=col_pick,
                        ref=eff_work_ref,
                        offline=True,
                        strict=True,
                    ),
                )
            else:
                cache_key = (cache_root, "open", raw_target, eff_work_ref, bool(offline))
                corpus = _cached_corpus(
                    cache_key,
                    lambda: (
                        _perseus_mod.load_work(raw_target, ref=eff_work_ref, offline=offline)
                        if eff_work_ref
                        else aegean.open(raw_target, offline=offline)
                    ),
                )
        else:
            # Allow human work titles & locus refs in Quick Jump (e.g. "Iliad", "Iliad 1.1-50",
            # "Odyssey", "Republic", "Herodotus Histories") when not a file/corpus/PG target.
            if fstat is None and not is_known_corpus and not is_pg_vol and len(raw_target) >= 3:
                title_cand = raw_target
                parsed_ref: str | None = eff_work_ref
                split_res = _split_title_and_ref(raw_target) if not parsed_ref else None
                if split_res is not None:
                    try:
                        work_meta = resolve_collection_work(split_res[0])
                        parsed_ref = split_res[1]
                    except Exception:
                        work_meta = None
                if work_meta is None:
                    try:
                        work_meta = resolve_collection_work(title_cand)
                    except Exception:
                        work_meta = None
                if work_meta is not None:
                    eff_work_ref = parsed_ref
                    wid_pick = str(work_meta["source_key"])
                    col_pick = str(work_meta["collection"])
                    cache_key = (cache_root, "ogc-work", col_pick, wid_pick, eff_work_ref, bool(offline))
                    corpus = _cached_corpus(
                        cache_key,
                        lambda: load_collection_work(
                            wid_pick,
                            collection_id=col_pick,
                            ref=eff_work_ref,
                            offline=offline,
                            strict=True,
                        ),
                    )

            if work_meta is None:
                if fstat is not None and Path(raw_target).suffix.lower() in {".db", ".sqlite", ".sqlite3"}:
                    context["source_db_path"] = str(Path(raw_target).resolve())
                cache_key = (cache_root, "open", raw_target, fstat, bool(offline))
                corpus = _cached_corpus(
                    cache_key,
                    lambda: aegean.open(raw_target, offline=offline),
                )

        if work_meta is not None:
            context["work_meta"] = _json_safe(work_meta)
            if eff_work_ref:
                context["ref"] = eff_work_ref
            author = str(work_meta.get("author") or "")
            col_id = str(work_meta.get("collection") or "")
            if author:
                related = [
                    w
                    for w in collection_works(col_id or None, query=author)
                    if w.get("work_id") != work_meta.get("work_id")
                ][:12]
                context["related_works"] = _json_safe(related)

        title = raw_target
        subtitle = corpus.provenance.source if corpus.provenance else "Greek Corpus"
        if work_meta is not None:
            en_title = str(work_meta.get("english_title") or "")
            en_author = str(work_meta.get("english_author") or "")
            disp_author = en_author or str(work_meta.get("author") or "")
            base_title = str(work_meta.get("title") or raw_target)
            disp_title = f"{en_title} ({base_title})" if en_title else base_title
            if eff_work_ref:
                disp_title = f"{disp_title} {eff_work_ref}"
            title = f"{disp_author} — {disp_title}".strip(" —")
            subtitle = f"{work_meta.get('collection', '')} · {work_meta.get('period', '')} · {work_meta.get('license', '')}".strip(" ·")

    docs = list(corpus.documents)
    if not docs:
        raise ValueError(f"no documents found in {raw_target!r}")

    safe_doc_idx = max(0, min(int(doc_index), len(docs) - 1))
    doc = docs[safe_doc_idx]

    def _doc_menu_entry(i: int, d: Any) -> dict[str, Any]:
        return {
            "index": i,
            "id": d.id,
            "name": (d.meta.name if d.meta and d.meta.name else d.id),
            "period": (d.meta.period if d.meta and d.meta.period else ""),
            "tokens": len(d.tokens),
        }

    if not context["is_biblical"] and override_docs_menu is not None:
        docs_menu = override_docs_menu
        safe_doc_idx = override_doc_index if override_doc_index is not None else 0
    else:
        docs_menu = [_doc_menu_entry(i, d) for i, d in enumerate(docs[:200])]
        if safe_doc_idx >= 200:
            docs_menu.append(_doc_menu_entry(safe_doc_idx, doc))

    if doc.meta and doc.meta.name and not context["is_biblical"] and context["work_meta"] is None:
        title = doc.meta.name
    if doc.meta and doc.meta.period:
        context["period"] = doc.meta.period
    if doc.meta and doc.meta.site:
        context["site"] = doc.meta.site

    # Related classical/literary hints + explicit full-work upgrade links for bundled `greek` samples
    if not context["is_biblical"]:
        doc_low = f"{doc.id} {title}".lower()
        if not context["related_works"]:
            if "iliad" in doc_low or "homer" in doc_low:
                context["related_works"] = _json_safe(collection_works("classical-greek", query="Homer")[:8])
            elif "herodotus" in doc_low:
                context["related_works"] = _json_safe(collection_works("classical-greek", query="Herodotus")[:8])
            elif "sappho" in doc_low:
                context["related_works"] = _json_safe(collection_works("classical-greek", query="Sappho")[:8])
            elif "heraclitus" in doc_low:
                context["related_works"] = _json_safe(collection_works("classical-greek", query="Plato")[:8])

        if raw_target.lower() == "greek":
            c_root = cache_dir()
            has_classical = _is_downloaded(_DATA_REMOTE["classical-greek-corpus"], c_root)
            has_homer_sch = _is_downloaded(_DATA_REMOTE["homer-scholia-corpus"], c_root)
            if "iliad" in doc_low:
                actions: list[dict[str, Any]] = [
                    {
                        "label": (
                            "Open Full Iliad (15,683 lines · 111,868 words)"
                            if has_classical
                            else "Open Full Iliad (fetches classical-greek-corpus)"
                        ),
                        "target": "ogc001826",
                        "installed": has_classical,
                    }
                ]
                if has_homer_sch:
                    actions.append(
                        {
                            "label": "Open Venetus A Iliad & Scholia (24 books)",
                            "target": "homer-scholia",
                            "installed": True,
                        }
                    )
                context["sample_upgrade"] = {
                    "note": (
                        f"You are viewing the bundled {len(doc.tokens)}-word sample excerpt from the seed `greek` corpus."
                    ),
                    "actions": actions,
                }
            elif "herodotus" in doc_low:
                context["sample_upgrade"] = {
                    "note": f"You are viewing the bundled {len(doc.tokens)}-word sample excerpt from the seed `greek` corpus.",
                    "actions": [
                        {
                            "label": (
                                "Open Full Herodotus, Histories (184K words)"
                                if has_classical
                                else "Open Full Herodotus (fetches classical-greek-corpus)"
                            ),
                            "target": "ogc001719",
                            "installed": has_classical,
                        }
                    ],
                }
            elif "sappho" in doc_low:
                context["sample_upgrade"] = {
                    "note": f"You are viewing the bundled {len(doc.tokens)}-word sample excerpt from the seed `greek` corpus.",
                    "actions": [
                        {
                            "label": (
                                "Open Full Sappho, Fragments"
                                if has_classical
                                else "Open Full Sappho (fetches classical-greek-corpus)"
                            ),
                            "target": "ogc003134",
                            "installed": has_classical,
                        }
                    ],
                }
            elif "john" in doc_low:
                context["sample_upgrade"] = {
                    "note": f"You are viewing the bundled {len(doc.tokens)}-word sample excerpt from the seed `greek` corpus.",
                    "actions": [
                        {
                            "label": "Open Full John 1:1–18 (NT Reader)",
                            "target": "John 1:1-18",
                            "installed": True,
                        }
                    ],
                }

    all_doc_tokens = list(doc.tokens)
    sliced = all_doc_tokens[safe_offset : safe_offset + safe_limit]
    raw_tokens: list[dict[str, Any]] = []
    for tok_offset, tok in enumerate(sliced):
        ann = dict(tok.annotations or {})
        raw_tokens.append(
            {
                "text": tok.text,
                "line_no": tok.line_no if tok.line_no is not None else 1,
                "token_order": safe_offset + tok_offset,
                "position": tok.position,
                "ref": ann.get("ref"),
                "mt_ref": ann.get("mt_ref"),
                "annotations": ann,
            }
        )

    doc_notes_kv: dict[str, str] = {}
    if doc.meta and doc.meta.notes:
        for note in doc.meta.notes:
            if "=" in note:
                k, _, v = note.partition("=")
                k_s = k.strip()
                v_s = v.strip()
                if k_s and v_s and k_s not in doc_notes_kv:
                    doc_notes_kv[k_s] = v_s
    prov_notes_kv: dict[str, str] = {}
    if corpus.provenance and corpus.provenance.notes:
        for note in corpus.provenance.notes:
            if "=" in note:
                k, _, v = note.partition("=")
                k_s = k.strip()
                v_s = v.strip()
                if k_s and v_s and k_s not in prov_notes_kv:
                    prov_notes_kv[k_s] = v_s

    wm_raw = context.get("work_meta")
    wm_dict: dict[str, Any] = wm_raw if isinstance(wm_raw, dict) else {}
    edition_license = (
        doc_notes_kv.get("license")
        or prov_notes_kv.get("edition_license")
        or str(wm_dict.get("license") or "").strip()
    )
    ed_col = doc_notes_kv.get("collection") or str(wm_dict.get("collection") or "").strip()
    collection_license = prov_notes_kv.get("collection_license") or ""
    if not collection_license and ed_col:
        col_spec = _DATA_REMOTE_CHK.get(f"{ed_col}-corpus")
        if col_spec is not None:
            collection_license = col_spec.license
    if (
        not collection_license
        and corpus.provenance is not None
        and corpus.provenance.license
        and corpus.provenance.license != edition_license
    ):
        collection_license = corpus.provenance.license

    prov_dict: dict[str, Any] = {}
    if corpus.provenance is not None:
        prov_dict = {
            "source": corpus.provenance.source,
            "license": edition_license or corpus.provenance.license,
            "url": corpus.provenance.url,
            "notes": list(corpus.provenance.notes),
        }
    elif edition_license:
        prov_dict = {
            "source": "",
            "license": edition_license,
            "url": "",
            "notes": [],
        }
    if edition_license:
        prov_dict["edition_license"] = edition_license
    if collection_license:
        prov_dict["collection_license"] = collection_license
    ed_source = doc_notes_kv.get("source") or str(wm_dict.get("source") or "").strip()
    if ed_source:
        prov_dict["edition_source"] = ed_source
    ed_label = doc_notes_kv.get("edition") or ""
    if ed_label:
        prov_dict["edition"] = ed_label
    ed_key = (
        doc_notes_kv.get("source_key")
        or doc_notes_kv.get("work_id")
        or str(wm_dict.get("source_key") or wm_dict.get("work_id") or "").strip()
    )
    if ed_key:
        prov_dict["source_key"] = ed_key
        context["source_key"] = ed_key
    if ed_col:
        prov_dict["collection"] = ed_col

    doc_tlg = _extract_tlg_id(context, doc=doc, target=raw_target, doc_id=doc.id)
    if doc_tlg:
        context["tlg_id"] = doc_tlg

    result = _build_reader_payload(
        title=title,
        subtitle=subtitle,
        target=raw_target,
        doc_id=doc.id,
        doc_index=safe_doc_idx,
        documents_menu=docs_menu,
        total_documents=len(docs),
        raw_tokens=raw_tokens,
        total_tokens_in_doc=len(all_doc_tokens),
        offset=safe_offset,
        max_tokens=safe_limit,
        provenance=prov_dict,
        context=context,
        doc_translations=list(doc.translations or ()),
        prefer_gold=prefer_gold,
        cancel_gen=open_gen,
    )
    post_cache_key = _make_page_cache_key()
    with _PAGE_CACHE_LOCK:
        _PAGE_CACHE[post_cache_key] = copy.deepcopy(result)
        _PAGE_CACHE.move_to_end(post_cache_key)
        while len(_PAGE_CACHE) > _PAGE_CACHE_MAX:
            _PAGE_CACHE.popitem(last=False)
    return result


def analyze_text_payload(
    text: str,
    *,
    betacode: bool = False,
    translation: str | None = None,
    title: str = "Custom Greek Passage",
) -> dict[str, Any]:
    """Analyze arbitrary pasted Greek (or Beta Code) text for interactive reading & inspection."""
    from ..greek import betacode_to_unicode, normalize, tokenize

    src = (text or "").strip()
    if not src:
        raise ValueError("text must be non-empty")
    if betacode:
        src = betacode_to_unicode(src)
    src = normalize(src, form="NFC")

    raw_tokens: list[dict[str, Any]] = []
    for line_no, raw_line in enumerate(src.splitlines(), start=1):
        line = raw_line.strip()
        if not line:
            continue
        for tok in tokenize(line):
            has_alnum = any(ch.isalpha() or ch.isdigit() for ch in tok.text)
            if has_alnum:
                raw_tokens.append(
                    {
                        "text": tok.text,
                        "line_no": line_no,
                        "ref": None,
                        "mt_ref": None,
                        "annotations": {},
                    }
                )
            elif any(ch in _KEEP_PUNCT for ch in tok.text):
                # Preserve Greek/Unicode sentence & clause punctuation on the preceding
                # word token (matching NT token shape) so multi-sentence passages split
                # cleanly without creating empty punctuation-only interlinear cards.
                kept = "".join(ch for ch in tok.text if ch in _KEEP_PUNCT)
                if kept and raw_tokens and raw_tokens[-1]["line_no"] == line_no:
                    raw_tokens[-1]["text"] += kept
    if not raw_tokens:
        raise ValueError("no analyzable Greek tokens found in input")

    return _build_reader_payload(
        title=title,
        subtitle="Interactive Greek Workbench · Custom Passage" + (" (from Beta Code)" if betacode else ""),
        target="scratchpad",
        doc_id="scratchpad",
        doc_index=0,
        documents_menu=[{"index": 0, "id": "scratchpad", "name": title, "period": "", "tokens": len(raw_tokens)}],
        total_documents=1,
        raw_tokens=raw_tokens,
        total_tokens_in_doc=len(raw_tokens),
        offset=0,
        max_tokens=len(raw_tokens),
        provenance={"source": "Local scratchpad input", "license": "User text", "url": "", "notes": []},
        context={
            "is_biblical": False,
            "testament": None,
            "book": None,
            "ref": None,
            "related_commentaries": [],
            "related_works": [],
            "input_unicode": src,
        },
        custom_translation=translation,
    )


# ── Deep Word Inspector (Grammar + Lexica + Strong's + Phonology + Study) ────

def analyze_word_payload(
    surface: str,
    *,
    lemma: str | None = None,
    upos: str | None = None,
    xpos: str | None = None,
    feats: str | None = None,
    robinson: str | None = None,
    strongs: str | None = None,
    lemma_source: str | None = None,
    sentence_text: str | None = None,
    sentence_tokens: Sequence[Mapping[str, Any]] | None = None,
    token_index: int | None = None,
    zero_based_index: int | None = None,
    book: str | None = None,
    include_study: bool = True,
    preferred_lexica: Sequence[str] | None = None,
    is_biblical: bool = False,
) -> dict[str, Any]:
    """Return deep linguistic, grammatical, lexical, etymological, and concordance data for one word."""
    from ..greek import (
        accent,
        bible,
        explain as _explain_mod,
        inflect,
        joint,
        lemmatize,
        lexicon,
        lexicons,
        morphology,
        normalize,
        pos_tag,
        syllabify,
        to_ipa,
        unicode_to_betacode,
    )
    from ..greek.lemmatize import LemmaSource, needs_review as _needs_review
    from ..greek.runtime import GreekPipeline, _bind

    word = normalize((surface or "").strip(), form="NFC")
    if not word:
        raise ValueError("word must be non-empty")
    lookup_word = _strip_edge_punct(word)

    with _NLP_STATE_LOCK:
        neural_active = joint.active() is not None
        with _bind(GreekPipeline()):
            resolved_lemma = (lemma or "").strip() or lemmatize(lookup_word)
            resolved_upos = (upos or "").strip() or pos_tag(lookup_word)

            # 1. Orthography, syllables, accentuation, and 3-period IPA pronunciation
            try:
                acc = accent.accentuation(lookup_word)
                accent_dict = _json_safe(acc)
            except Exception:
                accent_dict = {}

            try:
                syls = list(syllabify(lookup_word))
            except Exception:
                syls = []

            ipa: dict[str, str] = {}
            for period in ("attic", "koine"):
                try:
                    ipa[period] = to_ipa(lookup_word, period=period)  # type: ignore[arg-type]
                except Exception:
                    ipa[period] = ""

            try:
                betacode = unicode_to_betacode(lookup_word)
            except Exception:
                betacode = ""

            # 2. Morphological candidates & paradigm inflections
            try:
                morph_cands = [_json_safe(a) for a in morphology.analyze(lookup_word)[:8]]
            except Exception:
                morph_cands = []

            paradigm_forms: list[str] = []
            try:
                forms = inflect(resolved_lemma)
                paradigm_forms = list(dict.fromkeys(forms))[:18]
            except Exception:
                paradigm_forms = []

            # 3. Strong's & Etymological Root Tree (zero-ONNX offline binding)
            s_entry = bible.strongs_entry(strongs or resolved_lemma, allow_fetch=False)
            if s_entry is None and _fold(lookup_word) != _fold(resolved_lemma):
                s_entry = bible.strongs_entry(lookup_word, allow_fetch=False)

            roots_tree: dict[str, Any] | None = None
            if s_entry is not None:
                try:
                    roots_tree = _json_safe(bible.strongs_roots(s_entry.strongs))
                except Exception:
                    roots_tree = None

            # 4. Multi-dictionary entries across all active hosted lexica + valency sense narrowing
            pref_list = [
                str(x).strip().lower()
                for x in (preferred_lexica or ())
                if str(x).strip()
            ]
            raw_active = list(lexicons.active_lexica())
            active_lex_ids = [lid for lid in pref_list if lid in raw_active]
            for lid in raw_active:
                if lid not in active_lex_ids:
                    active_lex_ids.append(lid)
            lex_entries: list[dict[str, Any]] = []
            raw_lex_objects: list[Any] = []
            lsj_backend = lexicon.active()
            if lsj_backend is None and "lsj" in lexicons._ACTIVE:
                lsj_backend = getattr(lexicons._ACTIVE["lsj"], "_b", None)

            for lex_id in active_lex_ids:
                hit = None
                raw_obj: Any = None
                for cand in (resolved_lemma, lookup_word):
                    if not cand:
                        continue
                    if lex_id == "lsj" and lsj_backend is not None and raw_obj is None:
                        try:
                            lsj_hit = lsj_backend.lookup(cand)
                            if lsj_hit is not None:
                                raw_obj = lsj_hit
                        except Exception:
                            raw_obj = None
                    try:
                        hit = lexicons.entry(cand, dictionary=lex_id)
                        if hit is not None:
                            break
                    except Exception:
                        hit = None
                if hit is not None:
                    lex_entries.append(_json_safe(hit))
                    raw_lex_objects.append(raw_obj if raw_obj is not None else hit)
                elif raw_obj is not None:
                    raw_lex_objects.append(raw_obj)

        valency_context: dict[str, Any] | None = None
        narrowed_lexicon_entries: list[dict[str, Any]] = []
        if sentence_tokens is not None:
            if (
                not isinstance(sentence_tokens, Sequence)
                or isinstance(sentence_tokens, (str, bytes))
                or not all(isinstance(t, Mapping) for t in sentence_tokens)
            ):
                raise ValueError("'sentence_tokens' must be a list of token objects")
            resolved_idx = _workspace.resolve_sentence_token_index(
                sentence_tokens,
                word,
                resolved_lemma,
                token_index,
                zero_based_hint=zero_based_index,
            )
            if resolved_idx is not None:
                valency_context, narrowed_lexicon_entries = (
                    _workspace.valency_and_narrowed_lexicon(
                        sentence_tokens,
                        resolved_idx,
                        raw_lex_objects,
                    )
                )

        external_links: list[dict[str, str]] = []
        for label, svc in (
            ("Logeion (LSJ / Middle Liddell / Bailly / DGE)", "logeion"),
            ("Perseus Word Study Tool", "perseus"),
            ("Liddell-Scott-Jones (LSJ)", "lsj"),
        ):
            try:
                url = lexicons.lexicon_link(resolved_lemma, service=svc, lemmatize=False)
                external_links.append({"label": label, "service": svc, "url": url})
            except Exception:
                pass

        # 5. Offline Biblical Word Study summary (NT + LXX distribution)
        study_summary: dict[str, Any] | None = None
        if include_study:
            try:
                ws = bible.word_study(s_entry.strongs if s_entry else resolved_lemma, offline=True)
                wsd = ws.to_dict()
                study_summary = {
                    "lemma": wsd.get("lemma"),
                    "strongs": wsd.get("strongs"),
                    "scope": wsd.get("scope"),
                    "total_occurrences": wsd.get("total_occurrences", 0),
                    "by_book": dict(list((wsd.get("by_book") or {}).items())[:12]),
                    "lxx_total": wsd.get("lxx_total", 0),
                    "lxx_by_book": dict(list((wsd.get("lxx_by_book") or {}).items())[:12]),
                    "sample_occurrences": (wsd.get("occurrences") or [])[:6],
                    "sample_lxx_occurrences": (wsd.get("lxx_occurrences") or [])[:6],
                }
            except Exception:
                study_summary = None

        # 6. Decision explanation trace: when lemma_source is already known from the rendered
        # token, derive the human-readable provenance note directly without re-running the
        # 213 MB neural model on every single word click.
        explanation: dict[str, Any] | None = None
        src_clean = (lemma_source or "").strip()
        if src_clean:
            try:
                src_enum = LemmaSource(src_clean)
                if src_enum is LemmaSource.NEURAL:
                    exp_note = (
                        _explain_mod._NEURAL_JOINT
                        if neural_active
                        else _explain_mod._NEURAL_BACKEND
                    )
                elif src_enum is LemmaSource.IDENTITY:
                    exp_note = (
                        _explain_mod._IDENTITY_JOINT
                        if neural_active
                        else _explain_mod._IDENTITY_BACKEND
                    )
                else:
                    exp_note = _explain_mod._NOTES.get(src_enum, src_clean)
                explanation = {
                    "token": word,
                    "upos": resolved_upos,
                    "lemma": resolved_lemma,
                    "lemma_source": src_enum.value,
                    "needs_review": _needs_review(src_enum),
                    "morphology": feats or None,
                    "note": exp_note,
                }
            except ValueError:
                explanation = {
                    "token": word,
                    "upos": resolved_upos,
                    "lemma": resolved_lemma,
                    "lemma_source": src_clean,
                    "needs_review": False,
                    "morphology": feats or None,
                    "note": (
                        "gold annotation from curated corpus edition"
                        if src_clean == "corpus-gold"
                        else f"resolved via {src_clean}"
                    ),
                }
        elif sentence_text and sentence_text.strip():
            try:
                from ..greek import explain_pipeline

                exp_rows = explain_pipeline(sentence_text.strip())
                wf = _fold(lookup_word)
                exp_idx = zero_based_index if zero_based_index is not None else token_index

                def _row_matches(r: Any) -> bool:
                    rt = _strip_edge_punct(str(r.token))
                    return r.token == word or rt == lookup_word or _fold(rt) == wf

                matched_exp: Any = None
                if exp_idx is not None and 0 <= exp_idx < len(exp_rows):
                    cand_exp = exp_rows[exp_idx]
                    if _row_matches(cand_exp):
                        matched_exp = cand_exp
                if matched_exp is None and exp_idx is not None:
                    # Pick the matching occurrence closest to `exp_idx` (handles
                    # punctuation-split offsets between sentence tokens and explain_pipeline).
                    word_rows = [
                        (pos, r)
                        for pos, r in enumerate(
                            r for r in exp_rows if any(ch.isalpha() or ch.isdigit() for ch in r.token)
                        )
                    ]
                    if 0 <= exp_idx < len(word_rows) and _row_matches(word_rows[exp_idx][1]):
                        matched_exp = word_rows[exp_idx][1]
                    else:
                        cands = [
                            (abs(i - exp_idx), r)
                            for i, r in enumerate(exp_rows)
                            if _row_matches(r)
                        ]
                        if cands:
                            cands.sort(key=lambda pair: pair[0])
                            matched_exp = cands[0][1]
                if matched_exp is None:
                    matched_exp = next((r for r in exp_rows if _row_matches(r)), None)
                if matched_exp is not None:
                    explanation = {
                        "token": matched_exp.token,
                        "upos": matched_exp.upos,
                        "lemma": matched_exp.lemma,
                        "lemma_source": matched_exp.lemma_source.value,
                        "needs_review": matched_exp.needs_review,
                        "morphology": matched_exp.morphology,
                        "note": matched_exp.note,
                    }
            except Exception:
                explanation = None

        # 7. Linked commentaries for book if applicable
        linked_commentaries: list[dict[str, Any]] = []
        if book:
            try:
                linked_commentaries = _json_safe(bible.patristic_commentaries(book=book)[:10])
            except Exception:
                linked_commentaries = []

        all_lex_infos = list(lexicons.lexica())
        pref_rank = {lid: i for i, lid in enumerate(pref_list)}
        ordered_avail = sorted(
            all_lex_infos,
            key=lambda info: (pref_rank.get(info.id, len(pref_rank)), info.id),
        )
        return {
            "surface": word,
            "folded": _fold(lookup_word),
            "betacode": betacode,
            "lemma": resolved_lemma,
            "upos": resolved_upos,
            "xpos": xpos or "",
            "xpos_decoded": decode_xpos(xpos),
            "feats": feats or "",
            "robinson": robinson or "",
            "robinson_decoded": decode_robinson(robinson),
            "syllables": syls,
            "accent": accent_dict,
            "ipa": ipa,
            "morph_candidates": morph_cands,
            "paradigm_forms": paradigm_forms,
            "strongs": _json_safe(s_entry) if s_entry is not None else None,
            "roots": roots_tree,
            "lexicon_entries": lex_entries,
            "valency_context": valency_context,
            "narrowed_lexicon_entries": narrowed_lexicon_entries,
            "active_lexica": active_lex_ids,
            "preferred_lexica": pref_list,
            "is_biblical": bool(is_biblical),
            "available_lexica": [
                {"id": info.id, "name": info.name, "scope": info.scope, "hosted": info.hosted}
                for info in ordered_avail
            ],
            "external_links": external_links,
            "word_study": study_summary,
            "explanation": explanation,
            "linked_commentaries": linked_commentaries,
        }


def _normalize_nt_ref(ref: str | None) -> str | None:
    """Convert natural colon/shorthand NT refs (``1:1-18`` -> ``1.1-1.18``) for ``bible.load_nt``."""
    if ref is None or not ref.strip():
        return None
    s = ref.strip().replace(":", ".")
    if "-" in s:
        lo, _, hi = s.partition("-")
        lo = lo.strip()
        hi = hi.strip()
        if "." in lo and "." not in hi and hi.isdigit():
            chap = lo.split(".", 1)[0]
            return f"{lo}-{chap}.{hi}"
        return f"{lo}-{hi}"
    return s


# ── Biblical Context Tools (Editions, Witnesses, Commentaries, Psalms) ───────

def bible_editions_payload(book: str, ref: str, *, offline: bool = False) -> dict[str, Any]:
    """Compare available Greek NT editions word-by-word for a book & passage."""
    from ..greek import bible

    cmp = bible.compare_editions(book, _normalize_nt_ref(ref) or ref, offline=offline)
    return _json_safe(cmp)  # type: ignore[no-any-return]


def bible_witnesses_payload(book: str, ref: str, *, offline: bool = False) -> dict[str, Any]:
    """Compare 2nd–5th c. Greek NT manuscript witnesses (CNTR MES) for a passage."""
    from ..greek import bible

    rows = bible.compare_witnesses(
        book, _normalize_nt_ref(ref) or ref, expand_nomina_sacra=True, offline=offline
    )
    return {"book": book, "ref": ref, "verses": _json_safe(rows)}


def bible_commentaries_payload(book: str | None = None, kind: str | None = None) -> dict[str, Any]:
    """List patristic commentaries (Catenae, Origen, John Chrysostom, Cyril PG)."""
    from ..greek import bible

    rows = bible.patristic_commentaries(book=book or None, kind=kind or None)
    return {"book": book, "kind": kind, "total": len(rows), "commentaries": _json_safe(rows)}


def _is_commentary_cached(wid: str) -> bool:
    """Return True iff the backing asset/work for commentary ``wid`` is already cached locally."""
    from ..data import _REMOTE, cache_dir, is_downloaded

    cdir = cache_dir()
    w_up = wid.strip().upper()
    if w_up.startswith("PG"):
        spec = _REMOTE.get("patrologia-graeca-corpus")
        return spec is not None and is_downloaded(spec, cdir)
    if wid.strip().lower().startswith("ogc"):
        from ..scripts.greek._collections import resolve_collection_work

        try:
            resolved = resolve_collection_work(wid)
        except Exception:
            return False
        asset = f"{resolved['collection']}-corpus"
        spec = _REMOTE.get(asset)
        return spec is not None and is_downloaded(spec, cdir)
    from ..greek import list_fetched_works

    fetched = {str(w["id"]).lower() for w in list_fetched_works()}
    return wid.strip().lower() in fetched


def bible_commentary_excerpt_payload(
    book: str,
    *,
    work_id: str | None = None,
    query: str | None = None,
    ref: str | None = None,
    limit: int = 5,
    offline: bool = False,
) -> dict[str, Any]:
    """Fetch Greek patristic commentary excerpts for a Biblical book/work/term."""
    from ..greek import bible

    if offline:
        target_wid = (work_id or "").strip()
        if not target_wid:
            candidates = bible.patristic_commentaries(book=book)
            if not candidates:
                raise ValueError(f"no Greek patristic commentary matched book={book!r}")
            target_wid = str(candidates[0]["work_id"])
        if not _is_commentary_cached(target_wid):
            raise PermissionError(
                f"commentary {target_wid!r} is not cached locally and cannot be downloaded in --offline mode"
            )

    excerpts = bible.commentary_excerpt(
        book,
        work_id=work_id or None,
        query=query or None,
        ref=ref or None,
        limit=max(1, min(limit, 15)),
    )
    return {
        "book": book,
        "work_id": work_id,
        "query": query,
        "excerpts": _json_safe(excerpts),
    }


def bible_psalm_payload(number: int, direction: str = "mt_to_lxx") -> dict[str, Any]:
    """Convert Psalm numbers between Masoretic (Hebrew/English) and Septuagint (LXX)."""
    from ..greek import bible

    dir_clean = (direction or "mt_to_lxx").strip().lower()
    if dir_clean == "lxx_to_mt":
        target = bible.psalm_lxx_to_mt(int(number))
    elif dir_clean == "mt_to_lxx":
        target = bible.psalm_mt_to_lxx(int(number))
    else:
        raise ValueError(
            f"unsupported psalm conversion direction {direction!r}; expected 'mt_to_lxx' or 'lxx_to_mt'"
        )
    return {"number": int(number), "direction": dir_clean, "mapped": list(target)}


# ── Metrical Scansion, Search, Word Study, Lexicon & Library Management ──────

def scan_lines_payload(lines: list[str], *, meter: str = "hexameter") -> dict[str, Any]:
    """Scan one or more lines of Greek verse across PyAegean's metrical scanners."""
    from ..greek import scan_line

    results: list[dict[str, Any]] = []
    for raw in lines[:40]:
        line = raw.strip()
        if not line:
            continue
        try:
            sc = scan_line(line, meter=meter)
            results.append(
                {
                    "line": line,
                    "meter": sc.meter,
                    "pattern": str(sc),
                    "caesura": sc.caesura,
                    "caesura_index": sc.caesura_index,
                    "ambiguous": sc.ambiguous,
                    "feet": [
                        {
                            "name": f.name,
                            "syllables": list(f.syllables),
                            "quantities": list(f.quantities),
                        }
                        for f in sc.feet
                    ],
                    "error": None,
                }
            )
        except Exception as exc:
            results.append({"line": line, "meter": meter, "pattern": "", "feet": [], "error": str(exc)})
    return {"meter": meter, "results": results}


def _format_hit_open_target(source: str, ref: str, fallback_target: str) -> str:
    """Compute a jumpable browser target string for a semantic or hybrid search hit."""
    src = (source or "").strip().lower()
    if src in ("nt", "lxx") or src.startswith("nt:"):
        base = "lxx" if src == "lxx" else "nt"
        if " " in ref:
            book_part, _, tail = ref.partition(" ")
            tail = tail.split(" (", 1)[0].strip()
            return f"{base}:{book_part} {tail}".strip()
        if "." in ref:
            book_part, _, tail = ref.partition(".")
            return f"{base}:{book_part} {tail}".strip()
    return fallback_target


def embed_status_payload() -> dict[str, Any]:
    """Return offline status of the optional ``grc-embed-v1`` semantic encoder."""
    from ..greek.embed import embed_backend_info

    return _json_safe(embed_backend_info())  # type: ignore[no-any-return]


def search_payload(
    query: str,
    *,
    target: str = "bible",
    limit: int = 30,
    mode: str = "lexical",
    dim: int = 256,
    offline: bool = True,
) -> dict[str, Any]:
    """Search Greek NT/LXX or any FTS5/semantic-indexed corpus and return jump-ready hits."""
    from ..greek import bible
    from ..search import search_text

    q = (query or "").strip()
    if not q:
        raise ValueError("search query must be non-empty")
    safe_limit = max(1, min(int(limit), 100))
    mode_norm = (mode or "lexical").strip().lower()
    if mode_norm not in ("lexical", "semantic", "hybrid"):
        raise ValueError(f"unknown search mode {mode!r}; expected 'lexical', 'semantic', or 'hybrid'")

    if mode_norm in ("semantic", "hybrid"):
        shits = search_text(
            q,
            target,
            limit=safe_limit,
            offline=offline,
            mode=mode_norm,  # type: ignore[arg-type]
            dim=max(16, min(int(dim), 768)),
        )
        out_hits: list[dict[str, Any]] = []
        for sh in shits:
            meta = dict(sh.meta or {})
            out_hits.append(
                {
                    "source": sh.source,
                    "doc_id": sh.doc_id,
                    "ref": sh.ref,
                    "open_target": _format_hit_open_target(sh.source, sh.ref, target),
                    "text": sh.text,
                    "snippet": sh.snippet,
                    "score": sh.score,
                    "mode": mode_norm,
                    "semantic_score": meta.get("semantic_score"),
                    "lexical_score": meta.get("lexical_score"),
                    "meta": _json_safe(meta),
                }
            )
        return {
            "query": q,
            "target": target,
            "mode": mode_norm,
            "dim": int(dim),
            "count": len(out_hits),
            "hits": out_hits,
        }

    from ..greek.transliterate import resolve_greek_query

    resolved_q, was_translit = resolve_greek_query(
        q, include_installed=_translit_installed_ready()
    )
    translit_meta: dict[str, Any] = {}
    if was_translit:
        translit_meta = {"resolved_query": resolved_q, "transliterated_from": q}

    if target in ("bible", "both", "nt+lxx"):
        hits = bible.search_bible(resolved_q, corpus="both", limit=safe_limit, offline=offline)
        nt_names = {b["name"] for b in bible.nt_books()}
        out_hits = []
        for h in hits:
            src_kind = "nt" if h.book in nt_names else "lxx"
            ref_tail = h.ref.split(" ", 1)[1] if " " in h.ref else (h.ref.split(".", 1)[1] if "." in h.ref else h.ref)
            out_hits.append(
                {
                    "source": src_kind,
                    "book": h.book,
                    "ref": h.ref,
                    "open_target": f"{src_kind}:{h.book} {ref_tail}".strip(),
                    "text": h.verse_text,
                    "snippet": h.verse_text,
                    "surface": h.surface,
                    "lemma": h.lemma,
                    "strongs": h.strongs,
                }
            )
        return {
            "query": q,
            "target": "bible",
            "mode": "lexical",
            "count": len(out_hits),
            "hits": out_hits,
            **translit_meta,
        }

    shits = search_text(resolved_q, target, limit=safe_limit, offline=offline)
    doc_index_by_id: dict[str, int] = {}
    if shits:
        try:
            import aegean
            from ..data import cache_dir

            cache_root = str(cache_dir().resolve())
            fstat = _file_stat_sig(target)
            corp = _cached_corpus(
                (cache_root, "open", target, fstat, bool(offline)),
                lambda: aegean.open(target, offline=offline),
            )
            doc_index_by_id = {d.id: i for i, d in enumerate(corp.documents)}
        except Exception:
            doc_index_by_id = {}

    return {
        "query": q,
        "target": target,
        "mode": "lexical",
        "count": len(shits),
        "hits": [
            {
                "source": h.source,
                "doc_id": h.doc_id,
                "doc_index": doc_index_by_id.get(h.doc_id),
                "ref": h.ref,
                "open_target": target,
                "text": h.text,
                "snippet": h.snippet,
            }
            for h in shits
        ],
        **(translit_meta if shits else {}),
    }


_TRANSLIT_WARM_LOCK = threading.Lock()
_TRANSLIT_WARMING_KEYS: set[Any] = set()


def _maybe_warm_installed_translit(key: Any) -> None:
    """Warm the full installed-lexicon transliteration index once in a daemon thread."""
    from ..greek import transliterate as _tr

    with _TRANSLIT_WARM_LOCK:
        if key in _TRANSLIT_WARMING_KEYS:
            return
        _TRANSLIT_WARMING_KEYS.add(key)

    def _run() -> None:
        try:
            _tr._get_index(True, None)
        except Exception:
            pass
        finally:
            with _TRANSLIT_WARM_LOCK:
                _TRANSLIT_WARMING_KEYS.discard(key)

    threading.Thread(target=_run, name="aegean-translit-warm", daemon=True).start()


def _translit_installed_ready() -> bool:
    """Return True if the installed-lexicon transliteration index is warm; else warm async."""
    from ..greek import transliterate as _tr

    inst_key = _tr._cache_key(True, None)
    if not inst_key[0]:
        return False
    with _tr._INDEX_LOCK:
        if inst_key in _tr._INDEX_CACHE:
            return True
    _maybe_warm_installed_translit(inst_key)
    return False


def transliterate_suggest_payload(
    query: str,
    *,
    limit: int = 8,
) -> dict[str, Any]:
    """Return real-time Latin/Beta Code → Greek transliteration and predictive lemma suggestions."""
    from ..greek import transliterate as _tr

    q = (query or "").strip()
    safe_limit = max(1, min(int(limit), 20))
    if not q:
        return {"query": "", "converted": "", "skeleton": "", "suggestions": []}
    converted = _tr.latin_to_greek(q, mode="auto")
    suggestions = _tr.suggest_greek(
        q, limit=safe_limit, include_installed=_translit_installed_ready()
    )
    return {
        "query": q,
        "converted": converted,
        "skeleton": _tr.greek_phonetic_skeleton(q),
        "suggestions": [s.to_dict() for s in suggestions],
    }


def _fold_suggest_text(text: str) -> str:
    nfd = unicodedata.normalize("NFD", text or "")
    return "".join(ch for ch in nfd if unicodedata.category(ch) != "Mn").lower().replace("ς", "σ")


_SUGGEST_WORKS_INDEX: list[tuple[dict[str, Any], str, str, str, str, str, str, int]] | None = None
_SUGGEST_AUTHORS_INDEX: list[tuple[str, str, str, str, int]] | None = None
_SUGGEST_PERSEUS_INDEX: list[tuple[dict[str, Any], str, str, str, str]] | None = None


def _suggest_works_index() -> list[tuple[dict[str, Any], str, str, str, str, str, str, int]]:
    """Build and cache pre-folded static metadata for the 3,844 bundled OGC works."""
    global _SUGGEST_WORKS_INDEX
    if _SUGGEST_WORKS_INDEX is not None:
        return _SUGGEST_WORKS_INDEX
    from ..scripts.greek._collections import collection_works

    rows: list[tuple[dict[str, Any], str, str, str, str, str, str, int]] = []
    for w in collection_works():
        en_t = _fold_suggest_text(str(w.get("english_title") or ""))
        lat_t = _fold_suggest_text(str(w.get("title") or ""))
        grk_t = _fold_suggest_text(str(w.get("greek_title") or ""))
        en_a = _fold_suggest_text(str(w.get("english_author") or ""))
        lat_a = _fold_suggest_text(str(w.get("author") or ""))
        hay = " ".join(
            part
            for part in (
                _fold_suggest_text(str(w.get("work_id") or "")),
                _fold_suggest_text(str(w.get("tlg") or "")),
                en_a,
                lat_a,
                en_t,
                lat_t,
                grk_t,
            )
            if part
        )
        rows.append((w, en_t, lat_t, grk_t, en_a, lat_a, hay, int(w.get("tokens") or 0)))
    _SUGGEST_WORKS_INDEX = rows
    return rows


def _suggest_authors_index() -> list[tuple[str, str, str, str, int]]:
    """Build and cache pre-folded author counts for the 1,414 OGC authors."""
    global _SUGGEST_AUTHORS_INDEX
    if _SUGGEST_AUTHORS_INDEX is not None:
        return _SUGGEST_AUTHORS_INDEX
    counts: dict[str, tuple[int, str]] = {}
    for w, *_ in _suggest_works_index():
        a = str(w.get("author") or "").strip()
        ea = str(w.get("english_author") or "").strip()
        if not a:
            continue
        prev_n, prev_ea = counts.get(a, (0, ea))
        counts[a] = (prev_n + 1, prev_ea or ea)
    rows = [(a, ea, _fold_suggest_text(a), _fold_suggest_text(ea), n) for a, (n, ea) in counts.items()]
    _SUGGEST_AUTHORS_INDEX = rows
    return rows


def _suggest_perseus_index() -> list[tuple[dict[str, Any], str, str, str, str]]:
    """Build and cache pre-folded static metadata for the 1,778 Perseus/First1K works."""
    global _SUGGEST_PERSEUS_INDEX
    if _SUGGEST_PERSEUS_INDEX is not None:
        return _SUGGEST_PERSEUS_INDEX
    from ..scripts.greek import perseus as _perseus_mod

    rows: list[tuple[dict[str, Any], str, str, str, str]] = []
    for row in _perseus_mod.catalog():
        rid = _fold_suggest_text(str(row.get("id") or ""))
        ra = _fold_suggest_text(str(row.get("author") or ""))
        rt = _fold_suggest_text(str(row.get("title") or ""))
        rg = _fold_suggest_text(str(row.get("greek_title") or ""))
        rows.append((row, rid, ra, rt, rg))
    _SUGGEST_PERSEUS_INDEX = rows
    return rows


def catalog_suggest_payload(
    query: str,
    *,
    scope: str = "jump",
    limit: int = 8,
) -> dict[str, Any]:
    """Return fast offline predictive suggestions for browser search, Quick Jump, and filter bars."""
    from ..core.catalog import CORPORA
    from ..greek import bible
    from ..greek.transliterate import latin_to_greek
    from ..library import list_items

    q = (query or "").strip()
    sc = (scope or "jump").strip().lower()
    safe_limit = max(1, min(int(limit), 15))
    if not q:
        return {"query": "", "scope": sc, "suggestions": []}

    _f = _fold_suggest_text

    def _nt_label(book: dict[str, Any]) -> str:
        aliases = book.get("aliases") or []
        raw = str(aliases[0]) if aliases else str(book.get("name") or "")
        m = re.match(r"^([1-3])([a-z])(.*)$", raw.lower())
        if m:
            return f"{m.group(1)} {m.group(2).upper()}{m.group(3)}"
        return raw.capitalize() if raw else str(book.get("name") or "")

    q_fold = _f(q)
    q_parts = [p for p in q_fold.split() if p]
    q_grk = latin_to_greek(q, mode="auto") if (q.isascii() and len(q) >= 3 and q.isalpha()) else ""
    q_grk_fold = _f(q_grk) if q_grk else ""

    scored: list[tuple[int, int, dict[str, Any]]] = []
    seen: set[str] = set()

    def _add(score: int, tie: int, item: dict[str, Any]) -> None:
        key = f"{item.get('value', '')}|{item.get('open_target', '')}".lower()
        if key in seen:
            return
        seen.add(key)
        scored.append((score, tie, item))

    def _match_and_score_works(*, exact_bonus: int, tag_mode: str) -> None:
        for w, en_t, lat_t, grk_t, en_a, lat_a, hay, toks in _suggest_works_index():
            matched_latin = all(p in hay for p in q_parts)
            matched_grk = bool(q_grk_fold and grk_t and q_grk_fold in grk_t)
            if not matched_latin and not matched_grk:
                continue
            if q_fold in {en_t, lat_t, grk_t} or (matched_grk and q_grk_fold == grk_t):
                s = exact_bonus
            elif (
                en_t.startswith(q_fold)
                or lat_t.startswith(q_fold)
                or grk_t.startswith(q_fold)
                or (matched_grk and grk_t.startswith(q_grk_fold))
            ):
                s = 98
            elif en_a.startswith(q_fold) or lat_a.startswith(q_fold):
                s = 88
            else:
                s = 70
            en_title = str(w.get("english_title") or "")
            en_author = str(w.get("english_author") or "")
            lat_title = str(w.get("title") or "")
            lat_author = str(w.get("author") or "")
            grk_title = str(w.get("greek_title") or "")
            disp_a = en_author or lat_author
            disp_t = f"{en_title} ({lat_title})" if en_title else lat_title
            if tag_mode == "jump":
                sub = f"{w['work_id']} · {toks:,} tok · {w['collection']}"
                tag = "work"
            else:
                sub = f"{w['work_id']} · {toks:,} tok{(' · ' + grk_title) if grk_title else ''}"
                tag = str(w["collection"])
            _add(
                s,
                -toks,
                {
                    "value": en_title or lat_title or str(w["work_id"]),
                    "label": f"{disp_a} — {disp_t}".strip(" —"),
                    "sub": sub,
                    "tag": tag,
                    "open_target": str(w["work_id"]),
                },
            )

    if sc == "jump":
        # 1. NT books
        for b in bible.nt_books():
            bname = str(b.get("name") or "")
            btitle = _nt_label(b)
            aliases = [_f(str(a)) for a in (b.get("aliases") or [])]
            fn, ft = _f(bname), _f(btitle)
            if (
                fn.startswith(q_fold)
                or ft.startswith(q_fold)
                or any(a.startswith(q_fold) for a in aliases)
            ):
                exact = fn == q_fold or ft == q_fold or q_fold in aliases
                _add(
                    112 if exact else 95,
                    0,
                    {
                        "value": f"{bname} 1:1-18",
                        "label": f"{btitle} 1",
                        "sub": "Greek New Testament",
                        "tag": "NT",
                        "open_target": f"{bname} 1:1-18",
                    },
                )
        # 2. LXX books
        for lb in bible.lxx_books():
            lname = str(lb.get("name") or "")
            ltitle = str(lb.get("title") or lname)
            aliases = [_f(str(a)) for a in (lb.get("aliases") or [])]
            fn, ft = _f(lname), _f(ltitle)
            if (
                fn.startswith(q_fold)
                or ft.startswith(q_fold)
                or any(a.startswith(q_fold) for a in aliases)
            ):
                exact = fn == q_fold or ft == q_fold or q_fold in aliases
                _add(
                    110 if exact else 92,
                    0,
                    {
                        "value": f"{lname} 1:1-10",
                        "label": f"{ltitle} 1",
                        "sub": "Greek Septuagint (LXX)",
                        "tag": "LXX",
                        "open_target": f"{lname} 1:1-10",
                    },
                )
        # 3. Registered Greek corpora
        for cspec in CORPORA:
            if cspec.script_id != "greek":
                continue
            cid = cspec.id
            ctitle = cspec.title
            fc, ft = _f(cid), _f(ctitle)
            if fc.startswith(q_fold) or ft.startswith(q_fold) or q_fold in fc or q_fold in ft:
                sc_val = 105 if fc == q_fold else (90 if fc.startswith(q_fold) else 72)
                _add(
                    sc_val,
                    0,
                    {
                        "value": cid,
                        "label": ctitle,
                        "sub": cid,
                        "tag": "corpus",
                        "open_target": cid,
                    },
                )
        # 4. Open Greek works (English, Latin, Greek titles & authors)
        _match_and_score_works(exact_bonus=115, tag_mode="jump")
        # 5. Native Linear A Archive & inscription IDs
        if q_fold in {"lineara", "linear a", "linear-a"} or "lineara".startswith(q_fold) and len(q_fold) >= 4:
            _add(
                108,
                0,
                {
                    "value": "lineara:HT13",
                    "label": "Linear A Archive (1,721 inscriptions)",
                    "sub": "Facsimiles, photographs & Younger commentary",
                    "tag": "Linear A",
                    "open_target": "lineara:HT13",
                },
            )
        if ":" not in q and len(q) >= 2:
            from . import _lineara as _la

            q_up = re.sub(r"\s+", "", q).upper()
            q_alnum = re.sub(r"[^A-Z0-9]", "", q_up)
            la_hits = 0
            if q_up and q_up[0].isalpha() and not q_up.startswith(("OGC", "TLG")):
                la_idx = _la._corpus_index()
                by_id = la_idx["by_id"]
                for rid in la_idx["ordered_ids"]:
                    rid_up = rid.upper()
                    rid_alnum = re.sub(r"[^A-Z0-9]", "", rid_up)
                    if rid_up == q_up or (q_alnum and rid_alnum == q_alnum):
                        score_la = 114
                    elif rid_up.startswith(q_up) and any(ch.isdigit() for ch in q_up):
                        score_la = 96
                    else:
                        continue
                    doc_la = by_id[rid]
                    sub_parts = [
                        p
                        for p in (doc_la.meta.site, doc_la.meta.support, doc_la.meta.period)
                        if p
                    ]
                    _add(
                        score_la,
                        -len(doc_la.tokens),
                        {
                            "value": rid,
                            "label": f"{rid} — {doc_la.meta.site or 'Linear A'}",
                            "sub": " · ".join(sub_parts) or "Linear A inscription",
                            "tag": "Linear A",
                            "open_target": f"lineara:{rid}",
                        },
                    )
                    la_hits += 1
                    if la_hits >= 5:
                        break

    elif sc == "works":
        _match_and_score_works(exact_bonus=110, tag_mode="works")

    elif sc == "authors":
        for a, ea, fa, fea, n_works in _suggest_authors_index():
            if q_fold in fa or (fea and q_fold in fea):
                if fa == q_fold or (fea and fea == q_fold):
                    s = 115
                elif fa.startswith(q_fold) or (fea and fea.startswith(q_fold)):
                    s = 100
                elif any(tok.startswith(q_fold) for tok in fa.split()) or (
                    fea and any(tok.startswith(q_fold) for tok in fea.split())
                ):
                    s = 88
                else:
                    s = 72
                _add(
                    s,
                    -n_works,
                    {
                        "value": a,
                        "label": f"{ea} ({a})" if ea else a,
                        "sub": f"{n_works} work{'s' if n_works != 1 else ''}",
                        "tag": "author",
                    },
                )

    elif sc == "perseus":
        for row, rid, ra, rt, rg in _suggest_perseus_index():
            hay = f"{rid} {ra} {rt} {rg}"
            matched_latin = all(p in hay for p in q_parts)
            matched_grk = bool(q_grk_fold and rg and q_grk_fold in rg)
            if not matched_latin and not matched_grk:
                continue
            if rt == q_fold or (matched_grk and rg == q_grk_fold):
                s = 110
            elif rt.startswith(q_fold) or ra.startswith(q_fold) or (matched_grk and rg.startswith(q_grk_fold)):
                s = 95
            else:
                s = 72
            raw_id = str(row.get("id") or "")
            raw_a = str(row.get("author") or "")
            raw_t = str(row.get("title") or "")
            raw_g = str(row.get("greek_title") or "")
            _add(
                s,
                0,
                {
                    "value": raw_t or raw_id,
                    "label": f"{raw_a} — {raw_t}".strip(" —"),
                    "sub": f"{raw_id}{(' · ' + raw_g) if raw_g and raw_g != raw_t else ''}",
                    "tag": str(row.get("source") or "perseus"),
                    "open_target": raw_id,
                },
            )

    elif sc == "commentaries":
        for c in bible.patristic_commentaries():
            c_title = str(c.get("title") or "")
            c_auth = str(c.get("author") or "")
            c_book = str(c.get("book") or "")
            c_wid = str(c.get("work_id") or "")
            c_kind = str(c.get("kind") or "commentary")
            fa, fb = _f(c_auth), _f(c_book)
            hay = _f(f"{c_auth} {c_book} {c_title} {c_wid}")
            if q_fold in hay:
                if fa.startswith(q_fold) or fb.startswith(q_fold):
                    s = 105
                elif any(tok.startswith(q_fold) for tok in fa.split()):
                    s = 95
                else:
                    s = 72
                _add(
                    s,
                    0,
                    {
                        "value": c_title,
                        "label": f"{c_auth} on {c_book}",
                        "sub": c_title,
                        "tag": c_kind,
                        "open_target": c_wid,
                    },
                )

    elif sc == "corpora":
        for cspec in CORPORA:
            if cspec.script_id != "greek" and cspec.id != "lineara":
                continue
            cid = cspec.id
            ctitle = cspec.title
            ccat = cspec.category
            cblurb = cspec.blurb
            fc, ft, fcat = _f(cid), _f(ctitle), _f(ccat)
            if fc == q_fold or ft == q_fold:
                s = 110
            elif fc.startswith(q_fold) or ft.startswith(q_fold) or fcat.startswith(q_fold):
                s = 95
            elif q_fold in fc or q_fold in ft or q_fold in fcat or q_fold in _f(cblurb):
                s = 72
            else:
                continue
            _add(
                s,
                0,
                {
                    "value": cid,
                    "label": ctitle,
                    "sub": cid,
                    "tag": ccat,
                },
            )

    elif sc == "datasets":
        for it in list_items(include_works=False):
            fid, ft = _f(it.id), _f(it.title)
            f_aliases = [_f(a) for a in it.aliases]
            if fid == q_fold or q_fold in f_aliases:
                s = 110
            elif fid.startswith(q_fold) or ft.startswith(q_fold) or any(a.startswith(q_fold) for a in f_aliases):
                s = 95
            elif (
                q_fold in fid
                or q_fold in ft
                or q_fold in _f(it.category)
                or q_fold in _f(it.description)
                or q_fold in _f(it.license)
            ):
                s = 72
            else:
                continue
            _add(
                s,
                0,
                {
                    "value": it.id,
                    "label": it.title,
                    "sub": f"{it.id} · {it.status}",
                    "tag": it.category,
                },
            )

    scored.sort(key=lambda t: (-t[0], t[1], str(t[2].get("label") or "").lower()))
    suggestions = [item for _, _, item in scored[:safe_limit]]
    return {"query": q, "scope": sc, "suggestions": _json_safe(suggestions)}


def parallels_payload(
    passage: str,
    *,
    target: str | Sequence[str] = "nt",
    top_k: int = 10,
    dim: int = 256,
    min_similarity: float = 0.25,
    exclude_self: bool = True,
    exclude_refs: Sequence[str] | None = None,
    offline: bool = True,
) -> dict[str, Any]:
    """Find intertextual parallel passages with Greek content-stem diff highlights."""
    from ..greek.embed import find_parallels

    q = (passage or "").strip()
    if not q:
        raise ValueError("passage must be non-empty")
    safe_k = max(1, min(int(top_k), 50))
    safe_dim = max(16, min(int(dim), 768))
    hits = find_parallels(
        q,
        target,
        top_k=safe_k,
        dim=safe_dim,
        min_similarity=float(min_similarity),
        exclude_self=bool(exclude_self),
        exclude_refs=exclude_refs,
        offline=offline,
    )
    fallback_target = target if isinstance(target, str) else (str(target[0]) if target else "nt")
    parallels_out: list[dict[str, Any]] = []
    for h in hits:
        d = h.to_dict()
        d["open_target"] = _format_hit_open_target(h.source, h.ref, fallback_target)
        parallels_out.append(_json_safe(d))
    return {
        "passage": q,
        "target": target if isinstance(target, str) else list(target),
        "dim": safe_dim,
        "count": len(parallels_out),
        "parallels": parallels_out,
    }


def restore_status_payload() -> dict[str, Any]:
    """Return offline status of the optional ``grc-restore-v1`` lacuna restorer."""
    from ..greek.restore import restore_backend_info

    return _json_safe(restore_backend_info())  # type: ignore[no-any-return]


def restore_lacuna_payload(
    *,
    masked_text: str | None = None,
    left_context: str | None = None,
    right_context: str | None = None,
    lacuna_length: int | None = None,
    domain: str = "unknown",
    diplomatic: bool = False,
    beam_size: int = 5,
    top_k: int = 5,
    offline: bool = True,
) -> dict[str, Any]:
    """Run exploratory exact-length Greek lacuna restoration for the browser workspace."""
    from ..greek.restore import (
        make_diplomatic_uppercase,
        parse_leiden_lacuna,
        restore_lacuna,
    )

    if masked_text is not None and masked_text.strip():
        left_ctx, right_ctx, lac_len = parse_leiden_lacuna(masked_text)
    elif lacuna_length is not None:
        left_ctx = left_context or ""
        right_ctx = right_context or ""
        lac_len = int(lacuna_length)
    else:
        raise ValueError(
            "provide 'text' with an exact-length Leiden lacuna (e.g. '[.....]') or "
            "'left'/'right'/'lacuna_length'"
        )

    eff_domain = str(domain or "unknown").strip().lower()
    if diplomatic:
        left_ctx = make_diplomatic_uppercase(left_ctx)
        right_ctx = make_diplomatic_uppercase(right_ctx)
        eff_domain = "diplomatic_upper"

    safe_beam = max(1, min(int(beam_size), 12))
    safe_k = max(1, min(int(top_k), safe_beam))
    res = restore_lacuna(
        left_ctx,
        right_ctx,
        lac_len,
        domain=eff_domain,
        beam_size=safe_beam,
        top_k=safe_k,
        offline=offline,
    )
    return _json_safe(res.to_dict())  # type: ignore[no-any-return]


def word_study_payload(query: str, *, offline: bool = True) -> dict[str, Any]:
    """Run a unified Strong's + NT + LXX word study for any Greek lemma or Strong's ID."""
    from ..greek import bible

    q = (query or "").strip()
    if not q:
        raise ValueError("query must be non-empty")
    ws = bible.word_study(q, offline=offline)
    return _json_safe(ws.to_dict())  # type: ignore[no-any-return]


def activate_lexicon_payload(lexicon_id: str, *, offline: bool = False) -> dict[str, Any]:
    """Activate (fetching to cache if needed) a hosted Greek dictionary or Extended Strong's."""
    from ..data import _REMOTE, cache_dir, is_downloaded
    from ..greek import bible, lexicons

    lid = (lexicon_id or "").strip().lower()
    if not lid:
        raise ValueError("lexicon id must be non-empty")
    with _NLP_STATE_LOCK:
        if lid in ("strongs", "strongs-greek"):
            if offline and not bible.strongs_loaded():
                raise PermissionError(
                    "strongs-greek is not cached locally and cannot be downloaded in --offline mode; "
                    "run `aegean library install strongs-greek` when online"
                )
            count = bible.use_strongs(fetch=not offline)
            _MANUAL_LEXICON_OVERRIDES["strongs-greek"] = True
            _clear_page_cache()
            return {
                "id": "strongs-greek",
                "status": "active",
                "entries": count,
                "engine": engine_status_payload(),
            }
        info = next((item for item in lexicons.lexica() if item.id == lid), None)
        if info is not None and info.hosted and lid != "dodson" and offline:
            cdir = cache_dir()
            asset_name = f"{lid}-index"
            spec = _REMOTE.get(asset_name)
            cached = (spec is not None and is_downloaded(spec, cdir)) or (
                cdir / f"{lid}-index.json.gz"
            ).exists()
            if not cached:
                raise PermissionError(
                    f"lexicon {lid!r} is not cached locally and cannot be downloaded in --offline mode; "
                    f"run `aegean library install {lid}` when online"
                )
            lexicons.use_lexicon(lid, build=False)
        else:
            lexicons.use_lexicon(lid)
        _MANUAL_LEXICON_OVERRIDES[lid] = True
        _clear_page_cache()
        return {
            "id": lid,
            "status": "active",
            "engine": engine_status_payload(),
        }


def deactivate_lexicon_payload(lexicon_id: str) -> dict[str, Any]:
    """Deactivate a Greek dictionary and record the manual override against auto-activation."""
    from ..greek import lexicons

    lid = (lexicon_id or "").strip().lower()
    if not lid:
        raise ValueError("lexicon id must be non-empty")
    with _NLP_STATE_LOCK:
        if lid in ("strongs", "strongs-greek"):
            _MANUAL_LEXICON_OVERRIDES["strongs-greek"] = False
            _clear_page_cache()
            return {
                "id": "strongs-greek",
                "status": "inactive",
                "engine": engine_status_payload(),
            }
        known = {item.id for item in lexicons.lexica()}
        if lid not in known:
            raise KeyError(f"unknown lexicon {lid!r}; see greek.lexica()")
        lexicons.disable_lexicon(lid)
        _MANUAL_LEXICON_OVERRIDES[lid] = False
        _clear_page_cache()
        return {
            "id": lid,
            "status": "inactive",
            "engine": engine_status_payload(),
        }


_NON_GREEK_OPEN_SPECS: frozenset[str] = frozenset(
    {"lineara", "linearb", "cypriot", "cyprominoan", "damos", "sigla"}
)

_LIBRARY_CATEGORY_LABELS: tuple[tuple[str, str], ...] = (
    ("bible", "Bible"),
    ("patristics", "Patristics"),
    ("classical", "Classical"),
    ("byzantine", "Byzantine"),
    ("lexicon", "Lexica"),
    ("model", "Models"),
    ("corpus", "Corpora"),
    ("work", "Works"),
    ("commentary", "Commentaries"),
    ("other", "Other"),
)

_SHAREALIKE_RE = re.compile(r"\bSA\b|BY-SA|SHAREALIKE", re.IGNORECASE)

_SHELF_DEFS: tuple[dict[str, str], ...] = (
    {
        "id": "biblical",
        "label": "Biblical & Second Temple",
        "span": "3rd c. BCE – 1st c. CE",
        "description": "Greek New Testament (9 editions, 13 early manuscripts), 56-book Septuagint (LXX), Strong's, and Pseudepigrapha.",
        "accent": "accent",
    },
    {
        "id": "patristics",
        "label": "Church Fathers & Patristics",
        "span": "2nd – 15th c. CE",
        "description": "John Chrysostom, Early & Post-Nicene Fathers, Patrologia Graeca, and Open Apostolic Fathers.",
        "accent": "indigo",
    },
    {
        "id": "classical",
        "label": "Archaic & Classical Greek",
        "span": "8th – 4th c. BCE",
        "description": "Homer, tragedians, historians, Plato, Aristotle, Attic orators, and Homer Multitext scholia.",
        "accent": "olive",
    },
    {
        "id": "hellenistic_imperial",
        "label": "Hellenistic & Imperial Greek",
        "span": "3rd c. BCE – 3rd c. CE",
        "description": "Polybius, Philo, Plutarch, Galen, Lucian, Josephus, Epictetus, Pausanias, and fragmentary historians.",
        "accent": "ochre",
    },
    {
        "id": "late_antique_byzantine",
        "label": "Late Antique & Byzantine",
        "span": "4th – 15th c. CE",
        "description": "Neoplatonists, Libanius, Procopius, Anna Comnena, Psellus, Suda, and Byzantine vernacular verse.",
        "accent": "indigo",
    },
    {
        "id": "epigraphy_papyri",
        "label": "Epigraphy & Documentary Papyri",
        "span": "7th c. BCE – Byzantine",
        "description": "Seven regional Greek epigraphic archives (Sicily to Crimea) and 57,331 DDbDP documentary papyri.",
        "accent": "ochre",
    },
    {
        "id": "aegean",
        "label": "Aegean Syllabic Scripts",
        "span": "c. 1800 – 300 BCE",
        "description": "Linear A (1,721 bundled + SigLA), Linear B (DAMOS ~5,900 tablets), Cypriot syllabary, and Cypro-Minoan.",
        "accent": "accent",
    },
    {
        "id": "lexica",
        "label": "Lexica & Reference",
        "span": "Homeric, Attic & Koine",
        "description": "Eight hosted Greek dictionaries (LSJ, Middle Liddell, Cunliffe, Autenrieth, Abbott-Smith, Thayer, Bétant, Mather) plus paradigms.",
        "accent": "olive",
    },
    {
        "id": "syntax_models",
        "label": "Syntax DBs, Models & Benchmarks",
        "span": "ONNX & Pre-parsed SQLite",
        "description": "Pre-parsed NT/LXX/Classical syntactic databases, local ONNX models (parse, embed, restore), and evaluation folds.",
        "accent": "indigo",
    },
)

_SHELF_OVERRIDES: dict[str, str] = {
    "nt-corpus": "biblical",
    "nt-editions": "biblical",
    "nt-witnesses": "biblical",
    "strongs-greek": "biblical",
    "lxx-corpus": "biblical",
    "pseudepigrapha-corpus": "biblical",
    "chrysostom-corpus": "patristics",
    "church-fathers-early-corpus": "patristics",
    "church-fathers-late-corpus": "patristics",
    "patrologia-graeca-corpus": "patristics",
    "apostolic-fathers-corpus": "patristics",
    "greek": "classical",
    "classical-greek-corpus": "classical",
    "homer-scholia-corpus": "classical",
    "hellenistic-greek-corpus": "hellenistic_imperial",
    "imperial-greek-corpus": "hellenistic_imperial",
    "late-antique-greek-corpus": "late_antique_byzantine",
    "byzantine-lit-corpus": "late_antique_byzantine",
    "byzantine-corpus": "late_antique_byzantine",
    "isicily-corpus": "epigraphy_papyri",
    "iip-corpus": "epigraphy_papyri",
    "iospe-corpus": "epigraphy_papyri",
    "igcyr-corpus": "epigraphy_papyri",
    "aphrodisias-corpus": "epigraphy_papyri",
    "crete-corpus": "epigraphy_papyri",
    "edh-corpus": "epigraphy_papyri",
    "ddbdp-corpus": "epigraphy_papyri",
    "ddbdp-uris": "epigraphy_papyri",
    "lineara": "aegean",
    "linearb": "aegean",
    "cypriot": "aegean",
    "cyprominoan": "aegean",
    "damos-corpus": "aegean",
    "sigla-corpus": "aegean",
    "lineara-images": "aegean",
    "lineara-commentary": "aegean",
    "workbench-app": "aegean",
    "linearb-corpus": "aegean",
    "grc-paradigms": "lexica",
    "nt-syntax-db": "syntax_models",
    "lxx-syntax-db": "syntax_models",
    "classical-core-syntax-db": "syntax_models",
    "apostolic-fathers-syntax-db": "syntax_models",
    "patristic-core-syntax-db": "syntax_models",
    "hellenistic-imperial-syntax-db": "syntax_models",
}

_SHELF_LABEL_MAP: dict[str, str] = {s["id"]: s["label"] for s in _SHELF_DEFS}

_NT_CANON_GROUPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("Gospels", ("Matt", "Mark", "Luke", "John")),
    ("History", ("Acts",)),
    (
        "Pauline Epistles",
        (
            "Rom",
            "1Cor",
            "2Cor",
            "Gal",
            "Eph",
            "Phil",
            "Col",
            "1Thess",
            "2Thess",
            "1Tim",
            "2Tim",
            "Titus",
            "Phlm",
        ),
    ),
    ("General Epistles", ("Heb", "Jas", "1Pet", "2Pet", "1John", "2John", "3John", "Jude")),
    ("Apocalypse", ("Rev",)),
)


def _dataset_shelf(ds_id: str, category: str) -> str:
    if ds_id in _SHELF_OVERRIDES:
        return _SHELF_OVERRIDES[ds_id]
    if category == "lexicon":
        return "lexica"
    if category == "bible":
        return "biblical"
    if category == "patristics":
        return "patristics"
    if category == "byzantine":
        return "late_antique_byzantine"
    if category == "classical":
        return "classical"
    return "syntax_models"


def _license_tier(license_text: str) -> str:
    from .._setup import _is_noncommercial_license

    low = (license_text or "").strip()
    if not low:
        return "other"
    if "bring-your-own" in low.lower() or "academic reference" in low.lower():
        return "restricted"
    if _is_noncommercial_license(low):
        return "noncommercial"
    if _SHAREALIKE_RE.search(low):
        return "sharealike"
    return "permissive"


def _format_bytes(n: int | None) -> str:
    """Format a byte count compactly for display in the browser UI."""
    if n is None or n <= 0:
        return "0 B"
    val = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if val < 1024.0 or unit == "GB":
            return f"{int(val)} B" if unit == "B" else f"{val:.1f} {unit}"
        val /= 1024.0
    return f"{val:.1f} GB"


_SYNTAX_DB_META: dict[str, tuple[str, str, str]] = {
    "nt-syntax-db": ("nt-syntax", "John 1:1-18", "Open NT in Reader"),
    "lxx-syntax-db": ("lxx-syntax", "Gen 1:1-5", "Open LXX in Reader"),
    "classical-core-syntax-db": ("classical-core-syntax", "Iliad 1.1-50", "Open Iliad in Reader"),
    "apostolic-fathers-syntax-db": ("apostolic-fathers-syntax", "apostolic-fathers", "Open Apostolic Fathers"),
    "patristic-core-syntax-db": ("patristic-core-syntax", "church-fathers-early", "Open Church Fathers"),
    "hellenistic-imperial-syntax-db": ("hellenistic-imperial-syntax", "hellenistic-greek", "Open Hellenistic Greek"),
}

_COMPANION_ACTION_META: dict[str, tuple[str, str, dict[str, Any], str]] = {
    "nt-editions": (
        "Open NT in Reader",
        "John 1:1-18",
        {"inspector_tab": "context"},
        "Unlocks 9 NT editions in the Reader edition switcher",
    ),
    "nt-witnesses": (
        "Open NT Witnesses",
        "John 1:1-18",
        {"inspector_tab": "context"},
        "Unlocks 13 early NT manuscript witnesses in Context",
    ),
    "nt-translations": (
        "Open NT with English",
        "John 1:1-18",
        {"show_translation": True},
        "Powers parallel English translation for all 27 NT books",
    ),
    "lxx-translations": (
        "Open LXX with English",
        "Gen 1:1-5",
        {"show_translation": True},
        "Powers parallel English translation for 54 LXX books",
    ),
    "classical-translations": (
        "Open Iliad with English",
        "Iliad 1.1-50",
        {"show_translation": True},
        "Powers parallel English translations for 584 Classical works",
    ),
}

_MODEL_ACTION_META: dict[str, tuple[str, str, str]] = {
    "grc-joint": (
        "open_engine",
        "Engine Settings",
        "Powers Neural Tagging, Lemmatization & Syntax Arcs",
    ),
    "grc-embed": (
        "open_semantic",
        "Semantic Search",
        "Powers Semantic Search & Intertextual Parallels",
    ),
    "grc-restore": (
        "open_restore",
        "Open Lacuna Restorer",
        "Powers Exploratory Lacuna Restoration in the Reader",
    ),
    "grc-paradigms": (
        "info",
        "",
        "Active automatically in Grammar & Morphology inspector",
    ),
    "agdt-derived": (
        "open_engine",
        "Engine Settings",
        "Optional Classical treebank lexicon in Engine Settings",
    ),
}

_AEGEAN_ITEM_NOTES: dict[str, str] = {
    "lineara": "Undeciphered Aegean script (1,721 inscriptions) — browse directly in the Linear A Archive",
    "linearb": "Mycenaean syllabic script — inspect via Python API or CLI (aegean info linearb)",
    "cypriot": "Cypriot syllabary — inspect via Python API or CLI (aegean info cypriot)",
    "cyprominoan": "Undeciphered Cypro-Minoan script — inspect via Python API or CLI",
    "damos-corpus": "Linear B tablet archive — inspect via Python API or CLI (aegean info damos)",
    "sigla-corpus": "Linear A sign-level archive — inspect via Python API or CLI (aegean info sigla)",
    "linearb-corpus": "Bring-your-own Linear B export slot — use Python API or CLI",
    "lineara-images": "3,397 Linear A facsimiles & photographs for the Linear A Archive",
    "lineara-commentary": "Younger's 1,694 Linear A commentaries & 42 inline drawings for the Linear A Archive",
    "workbench-app": "Standalone Linear A Workbench web app (launch via aegean workbench)",
}

_RESOURCE_KIND_LABELS: dict[str, str] = {
    "corpus": "Greek Corpus",
    "lexicon": "Dictionary",
    "companion": "Reader Companion",
    "syntax_db": "Syntax DB",
    "model": "NLP Model",
    "aegean": "Aegean Script",
    "benchmark": "Benchmark Fold",
    "reference": "Reference Data",
}

_CLEAN_DESC_TAIL_RE = re.compile(
    r"(?:\s*Load via aegean\.load\([^)]*\)\.?"
    r"|\s*use_lexicon\([^)]*\)\s*prefers it\.?"
    r"|\s*;\s*(?:derived index,\s*)?(?:fetched,\s*)?never bundled"
    r"|\s*;\s*read-only SQLite)"
    r"",
    re.IGNORECASE,
)


def _clean_library_description(desc: str) -> str:
    """Return human-friendly card copy without raw Python/packaging boilerplate."""
    text = _CLEAN_DESC_TAIL_RE.sub("", desc or "").strip()
    text = re.sub(r"\s{2,}", " ", text)
    text = re.sub(r"\s*;\s*$", "", text).strip()
    if text and text[0].islower():
        text = text[0].upper() + text[1:]
    return text


def library_payload() -> dict[str, Any]:
    """Return local PyAegean Library Manager status (datasets, shelves, categories, and curated packs)."""
    from .. import library
    from ..greek import lexicons
    from ..scripts.greek._collections import COLLECTION_IDS

    items = library.list_items()
    raw_summary = library.summary()
    packs_raw = library.list_packs()
    with _NLP_STATE_LOCK:
        active_lex = set(lexicons.active_lexica())
        strongs_enabled = _MANUAL_LEXICON_OVERRIDES.get("strongs-greek", True) is not False
    lex_asset_to_id = {f"{info.id}-index": info.id for info in lexicons.lexica() if info.hosted}
    lex_asset_to_id["strongs-greek"] = "strongs-greek"

    from ..data import _REMOTE, _env_url_var, _resolve_url

    enriched_items: list[dict[str, Any]] = []
    cat_counts: dict[str, int] = {}
    shelf_totals: dict[str, int] = {}
    shelf_installed: dict[str, int] = {}
    available_count = 0
    for it in items:
        d = _json_safe(it)
        status = str(d.get("status") or "")
        kind = str(d.get("kind") or "")
        cat = str(d.get("category") or "other")
        open_spec = d.get("open_spec")
        ds_id = str(d.get("id") or "")
        spec = _REMOTE.get(ds_id) if kind == "dataset" else None
        has_download_url = bool(_resolve_url(spec)) if spec is not None else True
        can_download = bool(status == "available" and has_download_url)
        cat_counts[cat] = cat_counts.get(cat, 0) + 1
        if can_download:
            available_count += 1
        shelf_id = _dataset_shelf(ds_id, cat)
        shelf_totals[shelf_id] = shelf_totals.get(shelf_id, 0) + 1
        if status in {"installed", "bundled"}:
            shelf_installed[shelf_id] = shelf_installed.get(shelf_id, 0) + 1
        lex_id = lex_asset_to_id.get(ds_id)
        item_bytes = d.get("bytes")
        is_ready = status in {"bundled", "installed"}
        can_open = bool(
            open_spec
            and is_ready
            and str(open_spec) not in _NON_GREEK_OPEN_SPECS
        )

        # Classify every resource cleanly so every card has either a direct GUI action
        # or an explicit, plain-English explanation of where it is used.
        resource_kind = "reference"
        action_kind: str | None = None
        action_label: str | None = None
        action_target: str | None = None
        action_meta: dict[str, Any] = {}
        secondary_open_target: str | None = None
        secondary_open_label: str | None = None
        collection_id: str | None = None
        usage_hint: str | None = None
        non_reader_note: str | None = None

        if ds_id in _AEGEAN_ITEM_NOTES or (open_spec and str(open_spec) in _NON_GREEK_OPEN_SPECS):
            resource_kind = "aegean"
            non_reader_note = _AEGEAN_ITEM_NOTES.get(
                ds_id,
                "Aegean syllabic script — inspect via Python API or CLI",
            )
            if ds_id == "lineara":
                action_kind = "open_lineara_archive"
                action_label = "Open Linear A Archive"
                action_target = "manuscripts"
            elif ds_id == "lineara-images" and is_ready:
                action_kind = "open_lineara_archive"
                action_label = "Open Plate Gallery"
                action_target = "gallery"
            elif ds_id == "lineara-commentary" and is_ready:
                action_kind = "open_lineara_archive"
                action_label = "Open Linear A Archive"
                action_target = "manuscripts"
        elif ds_id in _SYNTAX_DB_META:
            resource_kind = "syntax_db"
            syn_target, open_t, open_lbl = _SYNTAX_DB_META[ds_id]
            usage_hint = "Pre-parsed SQLite database for instant Structural Syntax Search"
            if is_ready:
                action_kind = "syntax_search"
                action_label = "Search Syntax"
                action_target = syn_target
                secondary_open_target = open_t
                secondary_open_label = open_lbl
        elif ds_id in _COMPANION_ACTION_META:
            resource_kind = "companion"
            act_lbl, open_t, act_meta, hint = _COMPANION_ACTION_META[ds_id]
            usage_hint = hint
            if is_ready:
                action_kind = "open_reader_feature"
                action_label = act_lbl
                action_target = open_t
                action_meta = dict(act_meta)
        elif lex_id is not None:
            resource_kind = "lexicon"
            usage_hint = "Powers interlinear glosses & Lexicon inspector"
        elif ds_id in _MODEL_ACTION_META:
            resource_kind = "model"
            m_kind, m_lbl, m_hint = _MODEL_ACTION_META[ds_id]
            usage_hint = m_hint
            if is_ready and m_kind != "info":
                action_kind = m_kind
                action_label = m_lbl
            elif is_ready:
                non_reader_note = m_hint
        elif open_spec:
            resource_kind = "corpus"
            if str(open_spec) in COLLECTION_IDS:
                collection_id = str(open_spec)
            if can_open:
                action_kind = "open_reader"
                action_label = "Open in Reader"
                action_target = str(open_spec)
        elif "fold" in ds_id or ds_id.startswith("papygreek-"):
            resource_kind = "benchmark"
            non_reader_note = "Evaluation benchmark fold — used by CLI & Python benchmark tools"
        elif ds_id == "ddbdp-uris":
            resource_kind = "reference"
            non_reader_note = "Document-URI lookup table — used automatically during RDF export"
        else:
            resource_kind = "reference"
            non_reader_note = "Supporting data asset — accessed via Python API or CLI"

        d["shelf"] = shelf_id
        d["shelf_label"] = _SHELF_LABEL_MAP.get(shelf_id, "Other")
        d["license_tier"] = _license_tier(str(d.get("license") or ""))
        d["can_download"] = can_download
        d["byo_env_var"] = _env_url_var(ds_id) if (spec is not None and not has_download_url) else None
        d["can_open"] = can_open
        d["can_remove"] = bool(status == "installed" and kind != "bundled")
        d["lexicon_id"] = lex_id
        d["lexicon_active"] = bool(
            (lex_id == "strongs-greek" and is_ready and strongs_enabled)
            or (lex_id and lex_id != "strongs-greek" and lex_id in active_lex)
        )
        d["resource_kind"] = resource_kind
        d["resource_kind_label"] = _RESOURCE_KIND_LABELS.get(resource_kind, "Resource")
        d["clean_description"] = _clean_library_description(str(d.get("description") or ""))
        d["license_display"] = _clean_library_description(str(d.get("license") or ""))
        d["action_kind"] = action_kind
        d["action_label"] = action_label
        d["action_target"] = action_target
        d["action_meta"] = action_meta
        d["secondary_open_target"] = secondary_open_target
        d["secondary_open_label"] = secondary_open_label
        d["collection_id"] = collection_id
        d["usage_hint"] = usage_hint
        d["non_reader_note"] = non_reader_note
        d["size_display"] = (
            _format_bytes(int(item_bytes))
            if isinstance(item_bytes, int) and item_bytes > 0
            else str(d.get("size_hint") or "")
        )
        enriched_items.append(d)

    enriched_packs: list[dict[str, Any]] = []
    for ps in packs_raw:
        p = ps.pack
        inst_ids = list(ps.installed_ids)
        miss_ids = list(ps.missing_ids)
        total_cnt = len(p.items)
        inst_bytes = int(ps.installed_bytes)
        enriched_packs.append(
            {
                "id": p.id,
                "title": p.title,
                "description": p.description,
                "size_hint": p.size_hint,
                "items": list(p.items),
                "installed_ids": inst_ids,
                "missing_ids": miss_ids,
                "installed_count": len(inst_ids),
                "total_count": total_cnt,
                "installed_bytes": inst_bytes,
                "installed_size": _format_bytes(inst_bytes),
                "complete": len(miss_ids) == 0 and total_cnt > 0,
            }
        )

    categories: list[dict[str, Any]] = [
        {"id": "all", "label": "All", "count": len(enriched_items)}
    ]
    for cid, label in _LIBRARY_CATEGORY_LABELS:
        if cat_counts.get(cid, 0) > 0:
            categories.append({"id": cid, "label": label, "count": cat_counts[cid]})

    kind_counts: dict[str, int] = {}
    for row in enriched_items:
        rk = str(row.get("resource_kind") or "reference")
        kind_counts[rk] = kind_counts.get(rk, 0) + 1
    _kind_order = (
        ("corpus", "Greek Corpora"),
        ("lexicon", "Dictionaries"),
        ("companion", "Translations & Editions"),
        ("syntax_db", "Syntax DBs"),
        ("model", "NLP Models"),
        ("aegean", "Aegean Scripts"),
        ("benchmark", "Benchmarks"),
        ("reference", "Reference"),
    )
    resource_kinds: list[dict[str, Any]] = [
        {"id": "all", "label": "All Types", "count": len(enriched_items)}
    ]
    for kid, label in _kind_order:
        if kind_counts.get(kid, 0) > 0:
            resource_kinds.append({"id": kid, "label": label, "count": kind_counts[kid]})

    shelves: list[dict[str, Any]] = []
    for sdef in _SHELF_DEFS:
        sid = sdef["id"]
        shelves.append(
            {
                **sdef,
                "total_count": shelf_totals.get(sid, 0),
                "installed_count": shelf_installed.get(sid, 0),
            }
        )

    summary = {
        "store_path": str(raw_summary.get("store_path") or ""),
        "bundled_count": int(raw_summary.get("bundled_count") or 0),
        "downloaded_count": int(raw_summary.get("downloaded_count") or 0),
        "available_count": available_count,
        "installed_bytes": int(raw_summary.get("installed_bytes") or 0),
        "installed_size": str(raw_summary.get("installed_size") or "0 B"),
        "greek_collection_works": int(raw_summary.get("greek_collection_works") or 0),
        "pack_count": len(enriched_packs),
    }

    return {
        "summary": summary,
        "categories": categories,
        "resource_kinds": resource_kinds,
        "shelves": shelves,
        "items": enriched_items,
        "packs": enriched_packs,
    }


def explorer_overview_payload() -> dict[str, Any]:
    """Return offline overview metadata powering the full-width collapsible Library Explorer."""
    from ..greek import bible, list_fetched_works
    from ..scripts.greek import perseus
    from ..scripts.greek._collections import collection_works, collections as greek_collections

    lib = library_payload()
    item_by_id = {str(it.get("id") or ""): it for it in lib["items"]}

    all_works = collection_works()
    col_top_authors: dict[str, dict[str, int]] = {}
    author_agg: dict[str, dict[str, Any]] = {}
    period_counts: dict[str, int] = {}

    for w in all_works:
        cid = str(w.get("collection") or "")
        author = str(w.get("author") or "Anonymous").strip() or "Anonymous"
        period = str(w.get("period") or "Unspecified").strip() or "Unspecified"
        tokens = int(w.get("tokens") or 0)

        period_counts[period] = period_counts.get(period, 0) + 1
        col_authors = col_top_authors.setdefault(cid, {})
        col_authors[author] = col_authors.get(author, 0) + 1

        entry = author_agg.get(author)
        if entry is None:
            ch = author[:1].upper()
            entry = {
                "name": author,
                "works": 0,
                "tokens": 0,
                "collections": set(),
                "periods": set(),
                "letter": ch if ch.isalpha() else "#",
            }
            author_agg[author] = entry
        entry["works"] += 1
        entry["tokens"] += tokens
        if cid:
            entry["collections"].add(cid)
        if period:
            entry["periods"].add(period)

    enriched_collections: list[dict[str, Any]] = []
    for col in greek_collections():
        cid = str(col["id"])
        asset_name = str(col.get("asset_name") or f"{cid}-corpus")
        ds_meta = item_by_id.get(asset_name, {})
        top_a = sorted(col_top_authors.get(cid, {}).items(), key=lambda kv: (-kv[1], kv[0].lower()))[:8]
        enriched_collections.append(
            {
                **col,
                "size_display": ds_meta.get("size_display") or ds_meta.get("size_hint") or "",
                "description": ds_meta.get("description") or "",
                "license": ds_meta.get("license") or "",
                "shelf": _dataset_shelf(asset_name, str(col.get("category") or "classical")),
                "top_authors": [{"name": name, "works": cnt} for name, cnt in top_a],
            }
        )

    authors_list: list[dict[str, Any]] = []
    letter_counts: dict[str, int] = {}
    for entry in author_agg.values():
        ltr = str(entry["letter"])
        letter_counts[ltr] = letter_counts.get(ltr, 0) + 1
        authors_list.append(
            {
                "name": entry["name"],
                "works": entry["works"],
                "tokens": entry["tokens"],
                "collections": sorted(entry["collections"]),
                "periods": sorted(entry["periods"]),
                "letter": ltr,
            }
        )
    authors_by_works = sorted(authors_list, key=lambda a: (-int(a["works"]), -int(a["tokens"]), str(a["name"]).lower()))
    authors_alpha = sorted(authors_list, key=lambda a: str(a["name"]).lower())

    periods_sorted = [
        {"period": p, "works": c}
        for p, c in sorted(period_counts.items(), key=lambda kv: (-kv[1], kv[0].lower()))
    ]

    # Bible book groupings
    nt_books_raw = {str(b["name"]): b for b in bible.nt_books()}
    nt_groups: list[dict[str, Any]] = []
    for grp_name, book_names in _NT_CANON_GROUPS:
        books_out: list[dict[str, Any]] = []
        for bk in book_names:
            meta = nt_books_raw.get(bk)
            if meta is None:
                continue
            aliases = list(meta.get("aliases") or [])
            display = str(aliases[0]).title() if aliases else bk
            books_out.append(
                {
                    "name": bk,
                    "label": display,
                    "open_target": f"nt:{bk} 1:1-18" if bk == "John" else f"nt:{bk} 1",
                }
            )
        nt_groups.append({"group": grp_name, "books": books_out})

    lxx_groups_map: dict[str, list[dict[str, Any]]] = {}
    for b in bible.lxx_books():
        sec = str(b.get("section") or "Other")
        lxx_groups_map.setdefault(sec, []).append(
            {
                "name": str(b["name"]),
                "title": str(b.get("title") or b["name"]),
                "work_id": str(b.get("work_id") or ""),
                "open_target": f"lxx:{b['name']} 1",
            }
        )
    lxx_groups = [{"group": sec, "books": bks} for sec, bks in lxx_groups_map.items()]

    # Patristic commentaries
    comm_raw = bible.patristic_commentaries()
    comm_author_counts: dict[str, int] = {}
    comm_book_counts: dict[str, int] = {}
    comm_items: list[dict[str, Any]] = []
    for c in comm_raw:
        row = dict(c)
        wid = str(row.get("work_id") or "")
        row["cached"] = _is_commentary_cached(wid) if wid else False
        auth = str(row.get("author") or "Unknown")
        bk = str(row.get("book") or "")
        comm_author_counts[auth] = comm_author_counts.get(auth, 0) + 1
        if bk:
            comm_book_counts[bk] = comm_book_counts.get(bk, 0) + 1
        comm_items.append(row)

    # Perseus / First1KGreek summary
    p_all = perseus.catalog()
    fetched_ids = {str(w.get("id") or "").lower() for w in list_fetched_works()}
    p_perseus = sum(1 for r in p_all if r.get("source") == "perseus")
    p_first1k = sum(1 for r in p_all if r.get("source") == "first1k")
    p_fetched = sum(1 for r in p_all if str(r.get("id") or "").lower() in fetched_ids)

    return {
        "library": lib,
        "collections": _json_safe(enriched_collections),
        "authors": {
            "total": len(authors_list),
            "top": authors_by_works[:48],
            "all": authors_alpha,
            "letters": dict(sorted(letter_counts.items())),
        },
        "periods": periods_sorted,
        "bible": {
            "nt_groups": nt_groups,
            "nt_editions": _json_safe(bible.nt_editions()),
            "lxx_groups": lxx_groups,
            "lxx_loaded": bible.lxx_loaded(),
        },
        "commentaries": {
            "total": len(comm_items),
            "items": _json_safe(comm_items),
            "authors": [
                {"name": a, "count": cnt}
                for a, cnt in sorted(comm_author_counts.items(), key=lambda kv: (-kv[1], kv[0].lower()))
            ],
            "books": [
                {"book": bk, "count": cnt}
                for bk, cnt in sorted(comm_book_counts.items(), key=lambda kv: (-kv[1], kv[0].lower()))
            ],
        },
        "perseus_summary": {
            "total": len(p_all),
            "perseus": p_perseus,
            "first1k": p_first1k,
            "installed": p_fetched,
        },
    }


def library_fetch_payload(dataset: str) -> dict[str, Any]:
    """Install a PyAegean dataset, Greek work, or curated pack into the local cache."""
    from .. import library

    name = (dataset or "").strip()
    if not name:
        raise ValueError("dataset or pack name must be non-empty")
    results = library.install([name])
    clear_translation_caches()
    _clear_corpus_cache()
    serialized = [_json_safe(r) for r in results]
    failed = [r for r in serialized if r.get("status") == "failed"]
    installed = [r for r in serialized if r.get("status") in {"installed", "already_installed", "bundled"}]
    return {
        "requested": name,
        "results": serialized,
        "installed_count": len(installed),
        "failed": failed,
        "library": library_payload(),
    }


def library_remove_payload(dataset: str) -> dict[str, Any]:
    """Remove a downloaded PyAegean dataset, Greek work, or pack from the local cache."""
    from .. import library

    name = (dataset or "").strip()
    if not name:
        raise ValueError("dataset or pack name must be non-empty")
    results = library.remove([name])
    clear_translation_caches()
    _clear_corpus_cache()
    serialized = [_json_safe(r) for r in results]
    removed = [r for r in serialized if r.get("status") == "removed"]
    reclaimed = sum(int(r.get("bytes_reclaimed") or 0) for r in serialized)
    return {
        "requested": name,
        "results": serialized,
        "removed_count": len(removed),
        "bytes_reclaimed": reclaimed,
        "reclaimed_size": _format_bytes(reclaimed),
        "library": library_payload(),
    }


def setup_plan_payload(
    profile: str = "all",
    *,
    exclude_nc: bool = False,
) -> dict[str, Any]:
    """Return the predetermined staged setup plan (core/scholar/all) for one-click browser installs."""
    from .. import library

    plan = library.setup_plan(profile=profile, exclude_nc=exclude_nc)
    payload = plan.to_dict()
    profiles_summary: list[dict[str, Any]] = []
    for p in library.SETUP_PROFILES:
        pp = plan if p == plan.profile else library.setup_plan(profile=p, exclude_nc=exclude_nc)
        profiles_summary.append(
            {
                "id": p,
                "total_items": pp.total_items,
                "installed_count": pp.installed_count,
                "missing_count": pp.missing_count,
                "stage_count": len(pp.stages),
            }
        )
    payload["profiles"] = profiles_summary
    return payload


def _conllu_field(value: Any, *, allow_spaces: bool = False) -> str:
    """Sanitize a CoNLL-U column value (never empty, never contains tabs or newlines)."""
    raw = str(value or "").replace("\t", " ").replace("\r", " ").replace("\n", " ").strip()
    if not allow_spaces:
        raw = re.sub(r"\s+", "_", raw)
    return raw or "_"


def _conllu_misc_value(value: Any) -> str:
    """Sanitize a CoNLL-U MISC value so ``|``, ``=``, tabs, and whitespace never corrupt MISC."""
    raw = str(value or "").replace("|", "/").replace("=", ":")
    raw = re.sub(r"\s+", "_", raw.strip())
    return raw.strip("_")


def _sentence_has_valid_conllu_tree(sent_tokens: list[dict[str, Any]]) -> bool:
    """Return True iff every token in ``sent_tokens`` carries a valid acyclic UD basic tree."""
    n = len(sent_tokens)
    if n == 0:
        return False
    heads: list[int] = []
    roots = 0
    for tok in sent_tokens:
        rel = str(tok.get("relation") or "").strip()
        if not rel or rel == "_":
            return False
        raw_head = tok.get("head_sent")
        if raw_head is None or isinstance(raw_head, bool):
            return False
        try:
            head = int(raw_head)
        except (TypeError, ValueError):
            return False
        if not (0 <= head <= n):
            return False
        if head == 0:
            roots += 1
        heads.append(head)
    if roots != 1:
        return False
    for idx in range(1, n + 1):
        seen: set[int] = set()
        cur = heads[idx - 1]
        while cur != 0:
            if cur in seen or cur == idx:
                return False
            seen.add(cur)
            cur = heads[cur - 1]
    return True


def export_payload(
    *,
    fmt: str,
    title: str,
    sentences: list[dict[str, Any]],
    blocks: list[dict[str, Any]],
    subtitle: str = "",
    provenance: Mapping[str, Any] | None = None,
    translation: Mapping[str, Any] | str | None = None,
    sentence_index: int | None = None,
    theme: str = "light",
    highlight_uncertainty_below: float | None = None,
) -> tuple[str | bytes, str, str]:
    """Export currently viewed tokens as JSON, CoNLL-U, CSV, scholarly handouts, or diagrams.

    Returns ``(content, content_type, filename)`` where ``content`` is ``str`` for text
    formats and ``bytes`` for binary OOXML ``.docx`` formats.
    """
    if not isinstance(sentences, list) or not all(isinstance(s, dict) for s in sentences):
        raise ValueError("'sentences' must be a list of objects")
    if not isinstance(blocks, list) or not all(isinstance(b, dict) for b in blocks):
        raise ValueError("'blocks' must be a list of objects")

    safe_stem = re.sub(r"[^A-Za-z0-9_.-]+", "_", (title or "passage").strip()).strip("_") or "passage"
    kind = (fmt or "json").strip().lower()

    extended = _workspace.scholarly_export_payload(
        fmt=kind,
        title=title,
        sentences=sentences,
        blocks=blocks,
        subtitle=subtitle,
        provenance=provenance,
        translation=translation,
        sentence_index=sentence_index,
        theme=theme,
        highlight_uncertainty_below=highlight_uncertainty_below,
    )
    if extended is not None:
        return extended

    if kind == "conllu":
        sent_blocks: list[str] = []
        tok_by_id: dict[int, dict[str, Any]] = {}
        for blk in blocks:
            for t in blk.get("tokens") or []:
                if isinstance(t, dict) and "id" in t:
                    tok_by_id[int(t["id"])] = t

        used_sent_ids: set[str] = set()
        for s_pos, s in enumerate(sentences):
            raw_tids = s.get("token_ids") or []
            if not raw_tids:
                continue
            sent_tokens = [tok_by_id.get(int(tid), {}) for tid in raw_tids]
            has_valid_tree = _sentence_has_valid_conllu_tree(sent_tokens)

            raw_sid = str(s.get("ref") or f"s{int(s.get('index', s_pos)) + 1}")
            base_sid = re.sub(r"\s+", "_", raw_sid.strip()) or f"s{s_pos + 1}"
            sid = base_sid
            suffix = 2
            while sid in used_sent_ids:
                sid = f"{base_sid}.{suffix}"
                suffix += 1
            used_sent_ids.add(sid)

            sent_text = " ".join(str(s.get("text") or "").splitlines()).strip()
            sent_lines = [f"# sent_id = {sid}", f"# text = {sent_text}"]
            for i, t in enumerate(sent_tokens, start=1):
                misc_parts: list[str] = []
                if t.get("gloss"):
                    clean_gloss = _conllu_misc_value(t["gloss"])
                    if clean_gloss:
                        misc_parts.append(f"Gloss={clean_gloss}")
                if t.get("strongs"):
                    clean_strongs = _conllu_misc_value(t["strongs"])
                    if clean_strongs:
                        misc_parts.append(f"Strongs={clean_strongs}")
                misc = "|".join(misc_parts) or "_"
                if has_valid_tree:
                    head_col = str(int(t["head_sent"]))
                    deprel_col = _conllu_field(t.get("relation"))
                else:
                    head_col = "_"
                    deprel_col = "_"
                row = [
                    str(i),
                    _conllu_field(t.get("text"), allow_spaces=True),
                    _conllu_field(t.get("lemma"), allow_spaces=True),
                    _conllu_field(t.get("upos")),
                    _conllu_field(t.get("xpos")),
                    _conllu_field(t.get("feats")),
                    head_col,
                    deprel_col,
                    "_",
                    misc,
                ]
                sent_lines.append("\t".join(row))
            sent_blocks.append("\n".join(sent_lines) + "\n\n")
        return ("".join(sent_blocks), "text/plain; charset=utf-8", f"{safe_stem}.conllu")

    if kind == "csv":
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(["ref", "token", "lemma", "upos", "xpos", "feats", "robinson", "head", "relation", "strongs", "gloss"])
        for blk in blocks:
            ref = blk.get("ref") or ""
            for t in blk.get("tokens") or []:
                writer.writerow(
                    [
                        t.get("ref") or ref,
                        t.get("text") or "",
                        t.get("lemma") or "",
                        t.get("upos") or "",
                        t.get("xpos") or "",
                        t.get("feats") or "",
                        t.get("robinson") or "",
                        t.get("head_sent") or 0,
                        t.get("relation") or "",
                        t.get("strongs") or "",
                        t.get("gloss") or "",
                    ]
                )
        return (buf.getvalue(), "text/csv; charset=utf-8", f"{safe_stem}.csv")

    if kind == "json":
        payload = json.dumps({"title": title, "blocks": blocks, "sentences": sentences}, indent=2, ensure_ascii=False)
        return (payload, "application/json; charset=utf-8", f"{safe_stem}.json")

    raise ValueError(f"unsupported export format: {fmt!r}")


# ── Scholarly Workspace Service Wrappers ─────────────────────────────────────


def diagram_payload(
    sentence_tokens: Sequence[Mapping[str, Any]],
    *,
    constructions: Sequence[Any] = (),
    mode: str = "arcs",
    theme: str = "light",
    title: str | None = None,
    highlight_uncertainty_below: float | None = None,
) -> dict[str, Any]:
    """Render SVG dependency arcs, clause tree, text outline, and standalone HTML."""
    return _workspace.diagram_payload(
        sentence_tokens,
        constructions=constructions,
        mode=mode,
        theme=theme,
        title=title,
        highlight_uncertainty_below=highlight_uncertainty_below,
    )


def discourse_payload(
    sentences: Sequence[Any],
    *,
    blocks: Sequence[Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """Run exploratory discourse, pro-drop, and anaphora tracking over displayed sentences."""
    return _workspace.discourse_payload(sentences, blocks=blocks)


def apply_annotation_edit(
    token: Mapping[str, Any],
    edits: Mapping[str, Any],
    *,
    reviewer: str = "scholar",
    sentence_tokens: Sequence[Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """Apply validated inline edits with reviewer provenance and refreshed constructions."""
    return _workspace.apply_annotation_edit(
        token,
        edits,
        reviewer=reviewer,
        sentence_tokens=sentence_tokens,
    )


def save_annotations_to_sqlite(
    db_path: str | Path,
    *,
    doc_id: str,
    title: str,
    blocks: Sequence[Mapping[str, Any]],
    sentences: Sequence[Mapping[str, Any]],
    reviewer: str = "scholar",
    provenance: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Save edited browser annotations into a PyAegean SQLite database and clear corpus cache."""
    result = _workspace.save_annotations_to_sqlite(
        db_path,
        doc_id=doc_id,
        title=title,
        blocks=blocks,
        sentences=sentences,
        reviewer=reviewer,
        provenance=provenance,
    )
    _clear_corpus_cache()
    return result


def export_annotations_bundle(
    *,
    title: str,
    doc_id: str,
    blocks: Sequence[Mapping[str, Any]],
    sentences: Sequence[Mapping[str, Any]],
    provenance: Mapping[str, Any] | None = None,
    reviewer: str = "scholar",
    dataset: str | None = None,
) -> tuple[bytes, str, str]:
    """Package annotated browser text into a verified ``.aegean-bundle.zip`` archive."""
    return _workspace.export_annotations_bundle(
        title=title,
        doc_id=doc_id,
        blocks=blocks,
        sentences=sentences,
        provenance=provenance,
        reviewer=reviewer,
        dataset=dataset,
    )


def syntax_patterns_payload() -> dict[str, Any]:
    """Return built-in named Ancient Greek syntactic search patterns."""
    return _workspace.syntax_patterns_payload()


def syntax_search_payload(
    query: str,
    *,
    target: str | None = None,
    sentences: Sequence[Mapping[str, Any]] | None = None,
    blocks: Sequence[Mapping[str, Any]] | None = None,
    limit: int = 30,
    offline: bool = True,
) -> dict[str, Any]:
    """Run structural syntactic search over displayed sentences, a local DB/CoNLL-U, or corpus."""
    return _workspace.syntax_search_payload(
        query,
        target=target,
        sentences=sentences,
        blocks=blocks,
        limit=limit,
        offline=offline,
    )


_MAX_LOCAL_TRANSLATE_CHARS = 24000

_LOCAL_MT_DL_LOCK = threading.RLock()
_LOCAL_MT_DL_STATE: dict[str, Any] = {
    "status": "idle",
    "quant": None,
    "filename": None,
    "bytes_done": 0,
    "bytes_total": 0,
    "percent": 0.0,
    "error": None,
    "path": None,
    "ollama_registered": False,
    "ollama_model_name": None,
    "ollama_error": None,
}


def local_translate_download_status_payload() -> dict[str, Any]:
    """Return a snapshot of the background local translator GGUF download state."""
    with _LOCAL_MT_DL_LOCK:
        return dict(_LOCAL_MT_DL_STATE)


def start_local_translate_download(
    quant: str = "Q5_K_M",
    *,
    auto_ollama: bool = False,
    model_name: str = "pyaegean-grc-12b",
    force: bool = False,
) -> dict[str, Any]:
    """Start a background, SHA-256-verified download of a pinned local translator GGUF.

    Only pinned quant keys from ``LOCAL_MT_MODELS`` are accepted (no arbitrary URLs).
    If a download is already running, returns the active progress snapshot cleanly.
    """
    import shutil

    from ..translate import (
        LOCAL_MT_MODELS,
        download_local_mt_model,
        register_ollama_model,
    )
    from ..translate._local import _OLLAMA_MODEL_NAME_RE, _normalize_quant

    q_norm = _normalize_quant(quant)
    clean_model = (model_name or "pyaegean-grc-12b").strip()
    if not _OLLAMA_MODEL_NAME_RE.match(clean_model):
        raise ValueError(
            f"invalid Ollama model name {model_name!r}; use letters, digits, '.', '_', ':', or '-'"
        )
    spec = LOCAL_MT_MODELS[q_norm]

    with _LOCAL_MT_DL_LOCK:
        if _LOCAL_MT_DL_STATE.get("status") in ("downloading", "registering"):
            return dict(_LOCAL_MT_DL_STATE)
        _LOCAL_MT_DL_STATE.update(
            {
                "status": "downloading",
                "quant": spec.quant,
                "filename": spec.filename,
                "bytes_done": 0,
                "bytes_total": int(spec.bytes),
                "percent": 0.0,
                "error": None,
                "path": None,
                "ollama_registered": False,
                "ollama_model_name": clean_model if auto_ollama else None,
                "ollama_error": None,
            }
        )
        initial = dict(_LOCAL_MT_DL_STATE)

    def _progress(done: int, total: int) -> None:
        denom = total if total > 0 else spec.bytes
        pct = min(100.0, round((done / denom) * 100.0, 1)) if denom > 0 else 0.0
        with _LOCAL_MT_DL_LOCK:
            _LOCAL_MT_DL_STATE["bytes_done"] = int(done)
            _LOCAL_MT_DL_STATE["bytes_total"] = int(denom)
            _LOCAL_MT_DL_STATE["percent"] = pct

    def _worker() -> None:
        try:
            dest = download_local_mt_model(
                q_norm,
                force=force,
                write_modelfile=True,
                progress_cb=_progress,
            )
            with _LOCAL_MT_DL_LOCK:
                _LOCAL_MT_DL_STATE["bytes_done"] = int(spec.bytes)
                _LOCAL_MT_DL_STATE["bytes_total"] = int(spec.bytes)
                _LOCAL_MT_DL_STATE["percent"] = 100.0
                _LOCAL_MT_DL_STATE["path"] = str(dest)

            if auto_ollama and shutil.which("ollama") is not None:
                with _LOCAL_MT_DL_LOCK:
                    _LOCAL_MT_DL_STATE["status"] = "registering"
                try:
                    reg = register_ollama_model(q_norm, model_name=clean_model)
                    with _LOCAL_MT_DL_LOCK:
                        _LOCAL_MT_DL_STATE["ollama_registered"] = True
                        _LOCAL_MT_DL_STATE["ollama_model_name"] = str(reg["model_name"])
                except Exception as exc:
                    with _LOCAL_MT_DL_LOCK:
                        _LOCAL_MT_DL_STATE["ollama_error"] = str(exc)

            with _LOCAL_MT_DL_LOCK:
                _LOCAL_MT_DL_STATE["status"] = "done"
        except Exception as exc:
            with _LOCAL_MT_DL_LOCK:
                _LOCAL_MT_DL_STATE["status"] = "error"
                _LOCAL_MT_DL_STATE["error"] = str(exc)

    thread = threading.Thread(
        target=_worker,
        name=f"pyaegean-local-mt-dl-{spec.quant}",
        daemon=True,
    )
    thread.start()
    return initial


def local_translate_ollama_register_payload(
    quant: str = "Q5_K_M",
    *,
    model_name: str = "pyaegean-grc-12b",
) -> dict[str, Any]:
    """Register a cached local translator GGUF with Ollama for the browser UI."""
    from ..translate import register_ollama_model

    return register_ollama_model(quant, model_name=model_name)


def local_study_notes_payload(
    text: str,
    *,
    register: str | None = None,
) -> dict[str, Any]:
    """Build deterministic plain-English Study Notes for an Ancient Greek passage."""
    from ..translate import LOCAL_MT_REGISTERS, build_plain_study_notes

    clean = (text or "").strip()
    if not clean:
        raise ValueError("'text' must be a non-empty Ancient Greek passage")
    if len(clean) > _MAX_LOCAL_TRANSLATE_CHARS:
        raise ValueError(
            f"'text' exceeds {_MAX_LOCAL_TRANSLATE_CHARS} characters; select a shorter passage or single section"
        )
    if register is not None and register.strip().lower() not in LOCAL_MT_REGISTERS:
        known = ", ".join(sorted(LOCAL_MT_REGISTERS))
        raise ValueError(f"unknown register {register!r}; expected one of: {known}")
    return build_plain_study_notes(clean, register=register)


def local_translate_status_payload(*, probe_servers: bool = True) -> dict[str, Any]:
    """Return local Ancient Greek translation model/server readiness for the browser UI."""
    from ..translate import (
        LOCAL_MT_FRIENDLY_REGISTERS,
        LOCAL_MT_STYLES,
        local_mt_status,
    )

    payload = local_mt_status(probe_servers=probe_servers)
    payload["download"] = local_translate_download_status_payload()
    payload["styles"] = dict(LOCAL_MT_STYLES)
    payload["friendly_registers"] = dict(LOCAL_MT_FRIENDLY_REGISTERS)
    return payload


def _validate_local_translate_args(
    text: str,
    *,
    register: str | None,
    style: str | None,
    backend: str,
    base_url: str | None,
    max_tokens: int,
    chunk_chars: int,
) -> str:
    from ..translate import LOCAL_MT_REGISTERS, LOCAL_MT_STYLES

    clean = text.strip()
    if not clean:
        raise ValueError("'text' must be a non-empty Ancient Greek passage")
    if len(clean) > _MAX_LOCAL_TRANSLATE_CHARS:
        raise ValueError(
            f"'text' exceeds {_MAX_LOCAL_TRANSLATE_CHARS} characters; select a shorter passage or single section"
        )
    if register is not None and register.strip().lower() not in LOCAL_MT_REGISTERS:
        known = ", ".join(sorted(LOCAL_MT_REGISTERS))
        raise ValueError(f"unknown register {register!r}; expected one of: {known}")
    if style is not None and style.strip() and style.strip().lower() not in LOCAL_MT_STYLES:
        known_styles = ", ".join(sorted(LOCAL_MT_STYLES))
        raise ValueError(f"unknown style {style!r}; expected one of: {known_styles}")
    if backend not in ("auto", "server", "llama_cpp"):
        raise ValueError("'backend' must be 'auto', 'server', or 'llama_cpp'")
    if max_tokens < 1 or max_tokens > 2048:
        raise ValueError("'max_tokens' must be between 1 and 2048")
    if chunk_chars < 0 or chunk_chars > 4000:
        raise ValueError("'chunk_chars' must be between 0 and 4000")

    # Guard against browser-origin SSRF: only allow loopback base_url overrides from browser UI
    if base_url is not None and base_url.strip():
        from urllib.parse import urlparse

        parsed = urlparse(base_url.strip())
        host = (parsed.hostname or "").lower()
        if parsed.scheme not in ("http", "https") or host not in ("localhost", "127.0.0.1", "::1"):
            raise ValueError(
                "browser local translation only accepts loopback URLs (localhost, 127.0.0.1, or ::1)"
            )
    return clean


def local_translate_payload(
    text: str,
    *,
    register: str | None = None,
    style: str | None = None,
    include_notes: bool = False,
    grounded: bool = True,
    translation_memory: bool = False,
    chunk_chars: int = 900,
    backend: str = "auto",
    base_url: str | None = None,
    model: str | None = None,
    quant: str = "Q5_K_M",
    max_tokens: int = 640,
) -> dict[str, Any]:
    """Run an exploratory local Ancient Greek translation for the browser Translation pane."""
    from ..translate import translate_local

    clean = _validate_local_translate_args(
        text,
        register=register,
        style=style,
        backend=backend,
        base_url=base_url,
        max_tokens=max_tokens,
        chunk_chars=chunk_chars,
    )
    res = translate_local(
        clean,
        register=register,
        style=style,
        include_notes=include_notes,
        grounded=grounded,
        translation_memory=translation_memory,
        chunk_chars=chunk_chars,
        backend=cast(Literal["auto", "server", "llama_cpp"], backend),
        base_url=base_url,
        model=model,
        quant=quant,
        max_tokens=max_tokens,
    )
    return {
        "text": res.text,
        "exploratory": True,
        "provider": res.provider,
        "model": res.model,
        "prompt_version": res.prompt_version,
        "data": res.data,
        "grounding_runtime": res.grounding_runtime,
    }


def local_translate_stream_events(
    text: str,
    *,
    register: str | None = None,
    style: str | None = None,
    include_notes: bool = False,
    grounded: bool = True,
    translation_memory: bool = False,
    chunk_chars: int = 900,
    backend: str = "auto",
    base_url: str | None = None,
    model: str | None = None,
    quant: str = "Q5_K_M",
    max_tokens: int = 640,
) -> Any:
    """Validate inputs and return the streaming event iterator for SSE local translation."""
    from ..translate import translate_local_stream

    clean = _validate_local_translate_args(
        text,
        register=register,
        style=style,
        backend=backend,
        base_url=base_url,
        max_tokens=max_tokens,
        chunk_chars=chunk_chars,
    )
    return translate_local_stream(
        clean,
        register=register,
        style=style,
        include_notes=include_notes,
        grounded=grounded,
        translation_memory=translation_memory,
        chunk_chars=chunk_chars,
        backend=cast(Literal["auto", "server", "llama_cpp"], backend),
        base_url=base_url,
        model=model,
        quant=quant,
        max_tokens=max_tokens,
    )


