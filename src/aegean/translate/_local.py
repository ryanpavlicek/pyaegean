"""Local Ancient Greek to English philological translation (GGUF / local LLM runtime).

Connects ``pyaegean``'s specialist Ancient Greek translation model
(``ryanpavlicek/pyaegean-grc-gemma4-12b-gguf``, fine-tuned from
``google/gemma-4-12B-it`` with a native +8,192 polytonic Greek BPE vocabulary)
through two local execution paths without adding any hard dependencies to core:

1. **Zero-dependency local HTTP server (default):** talks to Ollama, LM Studio,
   ``llama.cpp``'s ``llama-server``, or any OpenAI-compatible loopback endpoint
   using Python's stdlib ``urllib.request``.
2. **Optional in-process GGUF runner:** uses ``llama-cpp-python`` when installed
   via ``pip install 'pyaegean[local-mt]'`` to load a cached SHA-256-verified
   ``.gguf`` directly inside Python with thread-safe ``RLock`` serialization.

When ``grounded=True`` (the default), ``translate_local`` builds the exact
morphosyntactic and lexical scaffold format the model was trained on using any
already-cached ``grc-joint`` neural model and cached lexica (Cunliffe, Autenrieth,
Middle Liddell, LSJ, Abbott-Smith, Dodson) without triggering implicit network
downloads. Every output is returned as an explicitly labeled ``ExploratoryResult``.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import pathlib
import re
import shutil
import subprocess
import threading
import unicodedata
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any, Literal

from .._atomic import atomic_path
from .._locking import FileLock
from ..ai.cache import ResponseCache
from ..ai.client import AIError, ExploratoryResult, ProviderCallError, ProviderNotInstalled
from ..ai.grounding import GroundingItem
from ..ai.providers import LocalClient, _validate_http_url
from ..data import _REMOTE, _urlopen_verified, cache_dir, present_paths

LOCAL_MT_REPO = "ryanpavlicek/pyaegean-grc-gemma4-12b-gguf"
LOCAL_MT_DEFAULT_QUANT = "Q5_K_M"
LOCAL_MT_PROMPT_VERSION = "local-mt-v3"

LOCAL_MT_SYSTEM_PROMPT = (
    "You are an expert Ancient Greek philologist and translator. "
    "Translate the Ancient Greek passage into accurate, natural English matching the requested style, "
    "faithfully preserving voice, tense-aspect, case roles, negation, particles, and register. "
    "Output ONLY the English translation with no commentary or notes."
)

LOCAL_MT_STYLES: dict[str, str] = {
    "modern": "Clear Modern English",
    "traditional": "Traditional / Literary English",
}

LOCAL_MT_REGISTERS: dict[str, str] = {
    "koine_nt": "Koine Greek (New Testament)",
    "lxx_koine": "Hellenistic Koine Greek (Septuagint)",
    "epic_verse": "Archaic / Epic Greek Verse",
    "drama": "Classical Attic Drama (Tragedy / Comedy)",
    "philosophy_oratory": "Classical Greek Philosophy / Oratory",
    "history_prose": "Classical / Imperial Greek History & Prose",
    "technical": "Ancient Greek Technical, Medical & Scientific Prose",
    "patristic": "Patristic Greek (Church Fathers)",
    "classical": "Classical Greek",
    "koine": "Koine Greek",
    "documentary": "Documentary Greek (Papyri & Epigraphy)",
    "verse": "Ancient Greek Verse",
}

LOCAL_MT_FRIENDLY_REGISTERS: dict[str, str] = {
    "classical": "General Classical Greek",
    "koine_nt": "New Testament (Koine)",
    "lxx_koine": "Septuagint / Greek Old Testament",
    "patristic": "Church Fathers (Patristic)",
    "epic_verse": "Homer & Ancient Poetry",
    "drama": "Greek Plays (Tragedy & Comedy)",
    "philosophy_oratory": "Philosophy & Speeches",
    "history_prose": "Ancient History & Prose",
    "technical": "Medicine, Science & Math",
    "documentary": "Ancient Letters, Contracts & Stone Inscriptions",
    "koine": "Koine Greek",
    "verse": "Ancient Greek Poetry",
}

_KOINE_REGISTERS: frozenset[str] = frozenset(
    {"koine_nt", "lxx_koine", "koine", "patristic", "documentary"}
)
_EPIC_REGISTERS: frozenset[str] = frozenset({"epic_verse", "verse"})

_OLLAMA_MODEL_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}$")

_CASE_PLAIN: dict[str, str] = {
    "Nom": "subject (nominative)",
    "Gen": "possessive / 'of' (genitive)",
    "Dat": "indirect / 'to, for, in, by' (dative)",
    "Acc": "direct object (accusative)",
    "Voc": "direct address (vocative)",
}
_VOICE_PLAIN: dict[str, str] = {
    "Act": "active",
    "Mid": "middle",
    "Pass": "passive",
    "MidPass": "middle/passive",
}
_MOOD_PLAIN: dict[str, str] = {
    "Ind": "indicative",
    "Sub": "subjunctive",
    "Opt": "optative",
    "Imp": "imperative (command)",
}
_NUM_PLAIN: dict[str, str] = {"Sing": "singular", "Plur": "plural", "Dual": "dual"}
_RECIPIENT_VERBS: frozenset[str] = frozenset(
    {"λέγω", "γράφω", "δίδωμι", "χαίρω", "εἶπον", "ἀποκρίνομαι", "πέμπω", "ἐπιστέλλω", "λαλέω"}
)
_CONSTRUCTION_PLAIN: dict[str, str] = {
    "genitive_absolute": "sets the background circumstance ('when / after / since…')",
    "accusative_absolute": "impersonal background clause ('it being possible / fitting…')",
    "articular_infinitive": "turns a verb into a noun phrase ('the act of…')",
    "accusative_infinitive": "indirect statement or clause with its own subject",
    "complementary_infinitive": "completes the main verb ('able to…', 'wanted to…')",
    "supplementary_participle": "completes a verb of perception or state ('happened to be…')",
    "circumstantial_participle": "gives time, cause, or manner ('while / after / because…')",
    "attributive_participle": "describes a noun like an adjective ('the one who…')",
    "substantive_participle": "acts as a noun ('the one doing…', 'those who…')",
    "periphrastic_tense": "uses 'be' + participle for an ongoing or emphasized state",
    "conditional_simple": "states a straightforward 'if…' condition",
    "conditional_general_or_future_vivid": "states a likely or general 'if / whenever…' condition",
    "conditional_contrary_to_fact": "expresses an unreal 'if it had been…' condition",
    "conditional_future_less_vivid": "expresses a hypothetical 'if it should…' condition",
    "purpose_clause": "states the goal or intended result ('in order that / so that…')",
    "result_clause": "states the actual or natural outcome ('so that…')",
    "indirect_statement_hoti": "reports speech, thought, or fact ('that…')",
    "attributive_position": "the adjective directly modifies the noun ('the good man')",
    "predicative_position": "the adjective makes a statement about the noun ('the man is good')",
    "substantive_adjective": "the article turns an adjective into a noun ('the wise one / the good things')",
    "dative_of_possession": "with 'to be', shows who owns or has something ('belongs to…')",
    "dative_of_agent": "with a passive or perfect verb, marks who performed the action ('by…')",
    "dative_of_means_or_manner": "shows the means or way something is done ('by / with…')",
}
_JUNK_STUDY_GLOSS_RE = re.compile(
    r"^(?:doric|ionic|attic|aeolic|epic|poet\.?|subj\.?|opt\.?|impf\.?|aor\.?|pf\.?|plupf\.?|fut\.?|pass\.?|mid\.?|"
    r"genit\.?|dativ\.?|accus\.?|nomin\.?|vocat\.?|voc\.?|abl\.?|ablat\.?|iterat\.?|iterative\b|indecl\.?|"
    r"(?:nom|gen|dat|acc)\.\s*(?:sing|sg|pl|du|masc|fem|neut)\b|"
    r"pa\.?\s+(?:iterative|aor|impf|pf|fut|pres)\b|"
    r"root\b|is\s+the\s+root\b|(?:is\s+)?(?:syncopated|redupl\.?)\b|c\.\s+|for\s+the\b|for\s+words\s+compounded\s+with\b|"
    r"cf\.?|see\b|v\.|=\s*|dim\.\s+of|fem\.\s+of|masc\.\s+of|neut\.\s+of|contr\.\s+for|late\s+form|"
    r"collat\.?\s*form\b|collat\.?$|only\s+(?:aor|pf|impf|fut|pres|mid|pass|in\s+phrase)\b|"
    r"form\s+of|also\s+written|apocop\.?\s+for\b|cret\.?\s+for\b|cognate\s+with\b|folld\.?\s+by\b|"
    r"an\s+abbreviated\s+form\b|properly\s+(?:imperat|a\s+part)\b|"
    r"[123]\s+(?:sing|sg|pl|du)\.?\b|"
    r"(?:[123]\s+)?(?:sing|pl|du)\.?\s+(?:pa|aor|pf|plupf|impf|fut|pres|opt|subj|ind|imp|mid|pass|act|iterat)\.?|"
    r"so\s+in\s+mid|of\s+(?:persons|(?:other\s+)?(?:deities|gods|things|places))\b|a_copul\b|deriv\.?\s+uncertain|"
    r"the\s+(?:first|second|last|final|penult\.?)\s+(?:syllable|fem|masc|neut|is)\b|"
    r"the\s+(?:ionic|attic|doric|aeolic|epic)\s+(?:declension|form)\b|"
    r"the\s+(?:obl\.?|oblique)\s+cases?\b|the\s+(?:orig\.?\s+form|root\s+is|latter)\b|"
    r"before\s+(?:a\s+)?vowels?\b|crasis\s+with\b|"
    r"metrical\s+variant\b|metathesis\s+of\b|peculiar\s+forms?\b|besides\s+(?:the\s+usual|reg\.?|regular)\s+forms?\b|"
    r"(?:short|long)\s+in\s+epic\b|(?:short|long)$|old\s+(?:acc|gen|dat|nom|form)\b|and\s+(?:pass|mid|act)\.?$|"
    r"a\s+(?:genit|dativ|accus|nomin|vocat|part|form)\b|"
    r"in\s+(?:late\s+poets|form\s+comp|(?:nom|gen|dat|acc)\.\s*(?:sg|pl))\b|"
    r"enclit(?:ic)?\.?\s*(?:genit|particle)?$|pronoun\.?\s*see\b|anaphoric\s+pronoun\b|"
    r"this\s+and\b|with\s+adjectives\b|in\s+reference\s+to\b|b\.\s*\d+\b|"
    r"[A-Z]\.\s+[A-Z][A-Za-z]*\.?\s*\d|"
    r"(?:il|od|hes|hdt|thuc|xen|plat|soph|eur|aesch)\.\s*\d)",
    re.IGNORECASE,
)
_XREF_GREEK_RE = re.compile(
    r"(?:^|[:\s])(?:=|see\b|(?:poet(?:ic)?\.?|epic|ionic|doric|attic|aeolic|contr\.?|form)\s+for\b)\s*([\u0370-\u03ff\u1f00-\u1fff]{2,})",
    re.IGNORECASE,
)
_STUDY_ML_PREAMBLE_RE = re.compile(
    r"^(?:(?:orig\.|radical|lit\.|strictly|prop\.)\s*(?:sense\s*)?[,:\-]\s*|"
    r"Dep\.?\s+|"
    r"(?:[mfn]\.,\s+)+|"
    r"is\s+(?:aor\d?|impf|pf|fut|pres)\.?[\s,]+(?:subj|opt|ind|inf|part|imp|mid|pass|act)?\.?[\s,:]+|"
    r"Lat\.\s+[a-zA-Z\-]+[,;:\s]+|"
    r"Root\s+[^!.;:,]+[!.;:,]\s*|"
    r"(?:sing|pl|plur)\.,\s+|"
    r"only\s+in\s+(?:(?:nom|gen|dat|acc|sg|pl|and)\.?\s*)+|"
    r"of\s+Number,\s+|"
    r"[^()]{1,28}\)[,.;:\s]+|"
    r"\d+\)[,.;:\s]+)+",
    re.IGNORECASE,
)
_STUDY_TRAILING_CITE_RE = re.compile(
    r"(?:,\s*|\s+)(?:Hom|Il|Od|Hes|Hdt|Thuc|Plat|Xen|Soph|Eur|Aesch|Ar|Dem|Arist|Plut|Pind|Polyb|Batr|NT|LXX|opp|cf|prov|etc)\.?\s*$"
    r"|;\s*(?:often|usu\.?|also|as|esp\.?)\s+(?:w|c|mid|pass|act)\.?\s*$"
    r"|;\s*the\s+word\s+needs\b.*$",
    re.IGNORECASE,
)
_DANGLING_TAIL_WORDS: frozenset[str] = frozenset(
    {
        "and",
        "or",
        "of",
        "in",
        "to",
        "for",
        "with",
        "from",
        "by",
        "as",
        "the",
        "a",
        "an",
        "at",
        "on",
        "into",
        "that",
        "which",
        "who",
        "whom",
        "than",
        "between",
        "generally",
        "mostly",
        "specially",
        "joined",
        "serving",
        "answering",
        "see",
        "often",
        "w",
        "c",
        "mid",
        "pass",
        "prov",
        "batr",
    }
)


def _trim_gloss_word_boundary(text: str, max_len: int = 48) -> str:
    """Trim a concise English gloss to <= max_len on a clause or word boundary."""
    s = re.sub(r"\.\s+[a-d]$", "", text.strip(" ,;:…")).strip(" ,;:…")
    if len(s) > max_len:
        cut = s[:max_len]
        for sep in ("; ", ", "):
            idx = cut.rfind(sep)
            if idx >= 14:
                s = cut[:idx].rstrip(" ,;:…")
                break
        else:
            sp = cut.rfind(" ")
            s = cut[:sp].rstrip(" ,;:…") if sp >= 12 else cut.rstrip(" ,;:…")
    if "(" in s and s.count("(") > s.count(")"):
        before_p = s[: s.rfind("(")].rstrip(" ,;:-…")
        if len(before_p) >= 3:
            s = before_p
    for _ in range(4):
        parts = s.split()
        if len(parts) < 2:
            break
        tail = parts[-1].rstrip(".,;:—–-…").lower()
        if tail in _DANGLING_TAIL_WORDS:
            s = " ".join(parts[:-1]).rstrip(" ,;:—–-…")
        else:
            break
    return s

_SHORT_FEATS: dict[str, dict[str, str]] = {
    "Case": {"Nom": "Nom", "Gen": "Gen", "Dat": "Dat", "Acc": "Acc", "Voc": "Voc"},
    "Number": {"Sing": "Sg", "Plur": "Pl", "Dual": "Du"},
    "Gender": {"Masc": "M", "Fem": "F", "Neut": "N"},
    "Tense": {"Pres": "Pres", "Imp": "Impf", "Past": "Aor", "Fut": "Fut", "Pqp": "Plpf", "Perf": "Perf"},
    "Aspect": {"Perf": "Perf", "Imp": "Impf"},
    "Voice": {"Act": "Act", "Mid": "Mid", "Pass": "Pass", "MidPass": "MP"},
    "Mood": {"Ind": "Ind", "Sub": "Subj", "Opt": "Opt", "Imp": "Impv"},
    "VerbForm": {"Part": "Ptcp", "Inf": "Inf"},
    "Person": {"1": "1", "2": "2", "3": "3"},
}

_SENT_END_TOKENS: frozenset[str] = frozenset({".", ";", "?", "!", "\u037e"})
_THINK_BLOCK_RE = re.compile(
    r"<\|channel>thought\b.*?<channel\|>\s*|<think>.*?</think>\s*",
    re.DOTALL | re.IGNORECASE,
)
_STOP_TAG_RE = re.compile(r"<\|turn>.*|<end_of_turn>.*", re.DOTALL)

_DEFAULT_LOOPBACK_SERVERS: tuple[tuple[str, str], ...] = (
    ("ollama", "http://127.0.0.1:11434/v1"),
    ("lmstudio", "http://127.0.0.1:1234/v1"),
    ("llama-server", "http://127.0.0.1:8080/v1"),
)


@dataclass(frozen=True, slots=True)
class LocalMTModelSpec:
    """Pinned metadata for one quantized GGUF release of the local Greek translator."""

    quant: str
    filename: str
    bytes: int
    sha256: str
    min_vram_gb: int
    min_ram_gb: int
    recommended: bool
    summary: str
    repo: str = LOCAL_MT_REPO

    @property
    def url(self) -> str:
        return f"https://huggingface.co/{self.repo}/resolve/main/{self.filename}"

    @property
    def gib(self) -> float:
        return round(self.bytes / (1024**3), 2)

    def to_dict(self) -> dict[str, Any]:
        return {
            "quant": self.quant,
            "filename": self.filename,
            "bytes": self.bytes,
            "gib": self.gib,
            "sha256": self.sha256,
            "min_vram_gb": self.min_vram_gb,
            "min_ram_gb": self.min_ram_gb,
            "recommended": self.recommended,
            "summary": self.summary,
            "repo": self.repo,
            "url": self.url,
        }


LOCAL_MT_MODELS: dict[str, LocalMTModelSpec] = {
    "Q4_K_M": LocalMTModelSpec(
        quant="Q4_K_M",
        filename="pyaegean-grc-gemma4-12b-v3-Q4_K_M.gguf",
        bytes=7_407_588_096,
        sha256="891f7b6e5ac04593345ac2ea03cd26e08b780399a05f82dd2c3786ec006c3d13",
        min_vram_gb=8,
        min_ram_gb=16,
        recommended=False,
        summary="Fastest v3 tier with zero empty outputs; fits 8 GB VRAM GPUs or 16 GB unified memory.",
    ),
    "Q5_K_M": LocalMTModelSpec(
        quant="Q5_K_M",
        filename="pyaegean-grc-gemma4-12b-v3-Q5_K_M.gguf",
        bytes=8_573_473_536,
        sha256="44069fed76b530a8a4cb8f7b56b7e1033c24070e416d4d1e28a753f705186110",
        min_vram_gb=10,
        min_ram_gb=16,
        recommended=True,
        summary="Recommended v3 default; balanced 9-domain quality with contextual epic grounding and zero empty outputs at 7.98 GiB.",
    ),
    "Q6_K": LocalMTModelSpec(
        quant="Q6_K",
        filename="pyaegean-grc-gemma4-12b-v3-Q6_K.gguf",
        bytes=9_812_226_816,
        sha256="451bd1b31c4bbc224c2d204551a552313dab8d7f3c87dd43c994837bfb8a04d4",
        min_vram_gb=12,
        min_ram_gb=24,
        recommended=False,
        summary="High-precision v3 tier for 12-16 GB VRAM GPUs or 24 GB unified memory.",
    ),
    "Q8_0": LocalMTModelSpec(
        quant="Q8_0",
        filename="pyaegean-grc-gemma4-12b-v3-Q8_0.gguf",
        bytes=12_703_470_336,
        sha256="44436d83ac5c8e074b9e3a6a4a6488c2b8f86971fad885be5982e3013e279a30",
        min_vram_gb=16,
        min_ram_gb=32,
        recommended=False,
        summary="Near-lossless 8-bit v3 reference (29/35 philological traps, 96.7% probes) for 16-24 GB VRAM GPUs or 32 GB+ RAM.",
    ),
}

# Thread-safe in-process cache for optional llama-cpp-python Llama instances
_LLAMA_LOCK = threading.RLock()
_LLAMA_CACHE: dict[tuple[str, int, int], Any] = {}


def _normalize_quant(quant: str) -> str:
    q = quant.strip().upper()
    if q not in LOCAL_MT_MODELS:
        known = ", ".join(LOCAL_MT_MODELS)
        raise ValueError(f"unknown local translation quant {quant!r}; expected one of: {known}")
    return q


def _local_mt_dir() -> pathlib.Path:
    return cache_dir() / "local-mt"


def local_mt_models() -> tuple[LocalMTModelSpec, ...]:
    """Return all SHA-256-pinned quantized GGUF tiers for the local Greek translator."""
    return tuple(LOCAL_MT_MODELS.values())


def local_mt_path(quant: str = LOCAL_MT_DEFAULT_QUANT) -> pathlib.Path:
    """Return the local cache path for a quantized GGUF file (does not download)."""
    spec = LOCAL_MT_MODELS[_normalize_quant(quant)]
    return _local_mt_dir() / spec.filename


def render_ollama_modelfile(gguf_path: str | pathlib.Path) -> str:
    """Render a ready-to-use Ollama ``Modelfile`` targeting ``gguf_path``."""
    p = pathlib.Path(gguf_path)
    return (
        "# Ollama Modelfile for pyaegean Ancient Greek -> English v3 (Gemma 4 12B, 9 domains)\n"
        f"FROM {p}\n\n"
        "PARAMETER temperature 0.0\n"
        "PARAMETER top_p 1.0\n"
        "PARAMETER top_k 1\n"
        "PARAMETER num_ctx 8192\n"
        "PARAMETER num_predict 640\n\n"
        f'SYSTEM """{LOCAL_MT_SYSTEM_PROMPT}"""\n'
    )


def _sha256_file(path: pathlib.Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(4 << 20):
            h.update(chunk)
    return h.hexdigest()


def _cached_gguf_verified(spec: LocalMTModelSpec, path: pathlib.Path) -> bool:
    if not path.is_file():
        return False
    try:
        if path.stat().st_size != spec.bytes:
            return False
    except OSError:
        return False
    stamp = path.with_suffix(".gguf.sha256")
    try:
        if stamp.is_file() and stamp.read_text(encoding="ascii").strip() == spec.sha256:
            return True
    except (OSError, UnicodeError):
        pass
    # Present with exact size even if placed manually by user without a sidecar stamp
    return True


def download_local_mt_model(
    quant: str = LOCAL_MT_DEFAULT_QUANT,
    *,
    force: bool = False,
    write_modelfile: bool = True,
    token: str | None = None,
    url_override: str | None = None,
    progress_cb: Callable[[int, int], None] | None = None,
) -> pathlib.Path:
    """Download and SHA-256-verify a pinned local Ancient Greek GGUF into ``PYAEGEAN_CACHE``.

    Streams atomically under a cross-process ``FileLock``, verifies both exact
    byte size and exact SHA-256 against ``LOCAL_MT_MODELS`` before committing
    the file into place, and optionally writes a sibling Ollama ``Modelfile``.
    """
    spec = LOCAL_MT_MODELS[_normalize_quant(quant)]
    dest_dir = _local_mt_dir()
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / spec.filename
    stamp = dest.with_suffix(".gguf.sha256")
    lock_path = dest_dir / f".{spec.quant}.lock"

    url = _validate_http_url(url_override) if url_override else spec.url
    auth_token = (
        token
        or os.environ.get("HF_TOKEN")
        or os.environ.get("HUGGINGFACE_ACCESS_TOKEN")
        or ""
    ).strip()

    with FileLock(lock_path, timeout=300.0):
        if not force and dest.is_file() and dest.stat().st_size == spec.bytes:
            if stamp.is_file() and stamp.read_text(encoding="ascii").strip() == spec.sha256:
                if write_modelfile:
                    (dest_dir / f"Modelfile.{spec.quant}").write_text(
                        render_ollama_modelfile(dest), encoding="utf-8"
                    )
                return dest
            if _sha256_file(dest) == spec.sha256:
                stamp.write_text(spec.sha256 + "\n", encoding="ascii")
                if write_modelfile:
                    (dest_dir / f"Modelfile.{spec.quant}").write_text(
                        render_ollama_modelfile(dest), encoding="utf-8"
                    )
                return dest

        headers = {"User-Agent": "pyaegean-local-mt (+https://github.com/ryanpavlicek/pyaegean)"}
        if auth_token:
            headers["Authorization"] = f"Bearer {auth_token}"
        req = urllib.request.Request(url, headers=headers, method="GET")

        h = hashlib.sha256()
        written = 0
        with atomic_path(dest) as tmp:
            try:
                with _urlopen_verified(req, timeout=300) as resp:
                    total = int(resp.headers.get("Content-Length") or spec.bytes)
                    with tmp.open("wb") as out_fh:
                        while buf := resp.read(1 << 20):
                            out_fh.write(buf)
                            h.update(buf)
                            written += len(buf)
                            if progress_cb is not None:
                                progress_cb(written, total)
            except urllib.error.HTTPError as exc:
                hint = (
                    " (if the Hugging Face repository is private, set HF_TOKEN or HUGGINGFACE_ACCESS_TOKEN)"
                    if exc.code in (401, 403, 404)
                    else ""
                )
                raise AIError(
                    f"failed to download {spec.filename} (HTTP {exc.code}){hint}"
                ) from exc
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                raise AIError(f"failed to download {spec.filename}: {exc}") from exc

            got_sha = h.hexdigest()
            if written != spec.bytes:
                raise AIError(
                    f"downloaded size mismatch for {spec.filename}: got {written:,} B, expected {spec.bytes:,} B"
                )
            if got_sha != spec.sha256:
                raise AIError(
                    f"SHA-256 mismatch for {spec.filename}: got {got_sha}, expected {spec.sha256}"
                )

        stamp.write_text(spec.sha256 + "\n", encoding="ascii")
        if write_modelfile:
            (dest_dir / f"Modelfile.{spec.quant}").write_text(
                render_ollama_modelfile(dest), encoding="utf-8"
            )
        return dest


def register_ollama_model(
    quant: str = LOCAL_MT_DEFAULT_QUANT,
    *,
    model_name: str = "pyaegean-grc-12b",
    timeout: float = 300.0,
) -> dict[str, Any]:
    """Register a cached, verified local GGUF model with Ollama via ``ollama create``.

    Eliminates manual Modelfile / terminal steps for users who have Ollama installed.
    """
    q_norm = _normalize_quant(quant)
    clean_name = (model_name or "").strip()
    if not _OLLAMA_MODEL_NAME_RE.match(clean_name):
        raise ValueError(
            f"invalid Ollama model name {model_name!r}; use letters, digits, '.', '_', ':', or '-'"
        )
    ollama_bin = shutil.which("ollama")
    if not ollama_bin:
        raise AIError(
            "Ollama was not found on your computer. Download it from https://ollama.com, "
            "open it once, and try again."
        )
    spec = LOCAL_MT_MODELS[q_norm]
    dest_dir = _local_mt_dir()
    gguf_path = dest_dir / spec.filename
    if not _cached_gguf_verified(spec, gguf_path):
        raise AIError(
            f"The {spec.quant} translator file is not downloaded yet. "
            "Download it first, then set it up in Ollama."
        )
    mf_path = dest_dir / f"Modelfile.{spec.quant}"
    mf_path.write_text(render_ollama_modelfile(gguf_path), encoding="utf-8")
    try:
        proc = subprocess.run(
            [ollama_bin, "create", clean_name, "-f", str(mf_path)],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise AIError(f"Ollama took longer than {int(timeout)}s to register {clean_name}.") from exc
    except OSError as exc:
        raise AIError(f"Could not launch Ollama ({ollama_bin}): {exc}") from exc

    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        if len(detail) > 260:
            detail = detail[:257] + "..."
        raise AIError(
            f"Ollama could not register {clean_name}: {detail or f'exit code {proc.returncode}'}. "
            "Make sure the Ollama app is open and running."
        )
    return {
        "ok": True,
        "model_name": clean_name,
        "quant": spec.quant,
        "gguf_path": str(gguf_path),
        "modelfile": str(mf_path),
    }


def _probe_one_server(name: str, base_url: str, timeout: float) -> dict[str, Any] | None:
    req = urllib.request.Request(
        f"{base_url}/models",
        headers={"Accept": "application/json"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read(65536)
        data = json.loads(raw.decode("utf-8"))
    except Exception:
        return None
    models: list[str] = []
    if isinstance(data, dict) and isinstance(data.get("data"), list):
        for entry in data["data"]:
            if isinstance(entry, dict) and entry.get("id"):
                models.append(str(entry["id"]))
    return {"name": name, "base_url": base_url, "models": models}


def probe_local_servers(
    urls: tuple[tuple[str, str], ...] | None = None,
    *,
    timeout: float = 2.0,
) -> list[dict[str, Any]]:
    """Probe loopback OpenAI-compatible local servers (Ollama, LM Studio, llama-server).

    Queries configured loopback URLs concurrently with a bounded timeout (default
    ``2.0`` s so cold Ollama ``/v1/models`` responses are detected reliably while
    unreachable loopback ports still refuse in milliseconds). Never contacts
    external hosts or raises on connection refusal.
    """
    candidates: list[tuple[str, str]] = []
    seen: set[str] = set()
    env_url = os.environ.get("PYAEGEAN_LOCAL_URL", "").strip()
    if env_url:
        try:
            norm = _validate_http_url(env_url)
            candidates.append(("configured", norm))
            seen.add(norm)
        except ValueError:
            pass
    for name, url in (urls if urls is not None else _DEFAULT_LOOPBACK_SERVERS):
        norm = url.rstrip("/")
        if norm not in seen:
            candidates.append((name, norm))
            seen.add(norm)

    if not candidates:
        return []
    if len(candidates) == 1:
        hit = _probe_one_server(candidates[0][0], candidates[0][1], timeout)
        return [hit] if hit is not None else []

    with ThreadPoolExecutor(max_workers=min(4, len(candidates))) as pool:
        futs = [pool.submit(_probe_one_server, name, base_url, timeout) for name, base_url in candidates]
        found = [res for fut in futs if (res := fut.result()) is not None]
    return found


def _is_asset_cached_offline(asset_id: str) -> bool:
    spec = _REMOTE.get(asset_id)
    if spec is None:
        return False
    return bool(present_paths(spec, cache_dir()))


def _translation_memory_ready_offline() -> bool:
    """Return True when grc-embed-v1 is ready offline and at least one semantic index is ready."""
    try:
        from ..greek.embed import embed_backend_info, semantic_index_status

        info = embed_backend_info()
        if not info.get("ready_offline"):
            return False
        for target in ("nt", "lxx", "classical-greek"):
            try:
                if semantic_index_status(target, offline=True).ready:
                    return True
            except Exception:
                continue
        return False
    except Exception:
        return False


def local_mt_status(*, probe_servers: bool = False) -> dict[str, Any]:
    """Return local Ancient Greek translation readiness, cached GGUFs, and grounding state."""
    cdir = _local_mt_dir()
    cached_tiers: list[dict[str, Any]] = []
    all_tiers: list[dict[str, Any]] = []
    for spec in LOCAL_MT_MODELS.values():
        p = cdir / spec.filename
        present = _cached_gguf_verified(spec, p)
        entry = {**spec.to_dict(), "cached": present, "path": str(p) if present else None}
        all_tiers.append(entry)
        if present:
            cached_tiers.append(entry)

    llama_cpp_installed = importlib.util.find_spec("llama_cpp") is not None
    ollama_cli_found = shutil.which("ollama") is not None
    servers = probe_local_servers() if probe_servers else []
    env_url = os.environ.get("PYAEGEAN_LOCAL_URL", "").strip() or None
    env_model = os.environ.get("PYAEGEAN_LOCAL_MODEL", "").strip() or None

    tm_ready = _translation_memory_ready_offline()
    grounding_assets = {
        "grc_joint_cached": _is_grc_joint_cached_offline()
        and importlib.util.find_spec("onnxruntime") is not None,
        "autenrieth_cached": _is_asset_cached_offline("autenrieth-index"),
        "middle_liddell_cached": _is_asset_cached_offline("middle-liddell-index"),
        "dodson_bundled": True,
        "translation_memory_ready": tm_ready,
    }

    ready = bool(
        servers
        or (env_url and env_model)
        or (llama_cpp_installed and cached_tiers)
    )
    return {
        "repo": LOCAL_MT_REPO,
        "default_quant": LOCAL_MT_DEFAULT_QUANT,
        "cache_dir": str(cdir),
        "ready": ready,
        "llama_cpp_installed": llama_cpp_installed,
        "ollama_cli_found": ollama_cli_found,
        "env_url": env_url,
        "env_model": env_model,
        "detected_servers": servers,
        "cached_models": cached_tiers,
        "models": all_tiers,
        "grounding": grounding_assets,
        "translation_memory_ready": tm_ready,
    }


def _compact_feats(feats: str | dict[str, str], *, schema: str = "agdt_perseus") -> str:
    if not feats or feats == "_":
        return ""
    if isinstance(feats, str):
        kv: dict[str, str] = {}
        for part in feats.split("|"):
            if "=" in part:
                k, v = part.split("=", 1)
                kv[k] = v
    else:
        kv = dict(feats)

    def _resolve_tense() -> str:
        t = kv.get("Tense", "")
        a = kv.get("Aspect", "")
        if t == "Past":
            if a == "Imp":
                return "Impf"
            if a == "Perf":
                # In UD PROIEL (koine_proiel), Aspect=Perf marks perfective (aorist) aspect,
                # whereas in UD Perseus (agdt_perseus) Aorist omits Aspect=Perf and Perfect carries it.
                return "Aor" if schema == "koine_proiel" else "Perf"
            return "Aor"
        if t and t in _SHORT_FEATS["Tense"]:
            return _SHORT_FEATS["Tense"][t]
        if a and a in _SHORT_FEATS["Aspect"]:
            if a == "Perf" and schema == "koine_proiel":
                return "Aor"
            return _SHORT_FEATS["Aspect"][a]
        return ""

    out: list[str] = []
    if kv.get("VerbForm") in ("Part", "Inf"):
        t_tok = _resolve_tense()
        if t_tok:
            out.append(t_tok)
        for k in ("Voice", "VerbForm", "Case", "Number", "Gender"):
            val = kv.get(k)
            if val and val in _SHORT_FEATS.get(k, {}):
                out.append(_SHORT_FEATS[k][val])
    elif "Mood" in kv or "Person" in kv:
        t_tok = _resolve_tense()
        if t_tok:
            out.append(t_tok)
        for k in ("Voice", "Mood", "Person", "Number"):
            val = kv.get(k)
            if val and val in _SHORT_FEATS.get(k, {}):
                out.append(_SHORT_FEATS[k][val])
    else:
        for k in ("Case", "Number", "Gender"):
            val = kv.get(k)
            if val and val in _SHORT_FEATS.get(k, {}):
                out.append(_SHORT_FEATS[k][val])
    return ".".join(out)


def _clean_gloss(raw: str, max_len: int = 44) -> str:
    if not raw:
        return ""
    s = raw.strip()
    if ";" in s:
        s = s.split(";", 1)[0].strip()
    if "," in s and len(s) > max_len:
        s = s.split(",", 1)[0].strip()
    s = re.sub(r"\s+", " ", s).strip(" .,:;")
    if len(s) > max_len:
        s = s[: max_len - 1].rstrip() + "\u2026"
    return s


def _load_cached_lexica_offline() -> dict[str, Any]:
    """Load already-active or already-cached open lexica strictly offline without network I/O."""
    return _load_study_lexica_offline()


def _is_grc_joint_cached_offline() -> bool:
    """Return True iff the current pinned grc-joint bundle is materialized locally."""
    from ..data import _EMBEDDED_EXTRACT_STAMP, _env_url_var, is_downloaded

    env_path = os.environ.get("PYAEGEAN_GRC_JOINT_PATH", "").strip()
    if env_path and pathlib.Path(env_path).exists():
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


def _lookup_gloss_offline(
    lemma: str,
    lex_map: dict[str, Any],
    *,
    is_epic: bool = False,
    is_koine: bool = False,
    register: str | None = None,
) -> str:
    """Return a clean concise English gloss for prompt scaffolding (exact parity with Study Notes)."""
    eff_reg = register or ("epic_verse" if is_epic else ("koine" if is_koine else "classical"))
    return _lookup_study_gloss_offline(lemma, lex_map, register=eff_reg)


def _split_for_scaffold(
    tokens: list[str], *, max_non_punct: int = 96, max_seg_len: int = 56
) -> list[list[str]]:
    segs: list[list[str]] = []
    cur: list[str] = []
    non_punct = 0
    for tok in tokens:
        cur.append(tok)
        if any(ch.isalpha() for ch in tok):
            non_punct += 1
        if tok in _SENT_END_TOKENS or len(cur) >= max_seg_len:
            segs.append(cur)
            cur = []
            if non_punct >= max_non_punct:
                break
    if cur and non_punct > 0:
        segs.append(cur)
    if not segs and tokens:
        segs.append(tokens[:max_seg_len])
    return segs


_TRIVIAL_SCAFFOLD_LEMMAS: frozenset[str] = frozenset(
    {"εἰμί", "πᾶς", "πολύς", "μέγας", "οὕτως", "νῦν", "ἔτι", "μάλα", "αὖ", "αὖτε", "δή", "ἄρα"}
)


def _compact_scaffold_for_prompt(
    scaffold: str, *, max_lines: int = 38, max_chars: int = 2600
) -> str:
    """Keep high-value morphosyntactic & lexical items across the entire passage.

    Unlike blind prefix truncation (which dropped trailing lines of 5–8 line verse
    blocks), this retains tmesis, simile guards, onomasticon/PROPN/NUM entries, verbs,
    rare content nouns/adjectives, and gender-bearing pronouns across the full span
    before falling back to common stop-lemmas if budget remains.
    """
    if not scaffold:
        return ""
    lines = [ln.strip() for ln in scaffold.splitlines() if ln.strip()]
    content = [
        ln
        for ln in lines
        if any(f"| {pos}" in ln for pos in ("VERB", "NOUN", "ADJ", "PROPN", "ADV", "AUX", "PRON", "NUM"))
        or "tmesis=" in ln
        or "obl:cmp(simile)" in ln
    ]
    chosen_pool = content if content else lines
    if len(chosen_pool) <= max_lines and sum(len(x) + 1 for x in chosen_pool) <= max_chars:
        return "\n".join(chosen_pool)

    # Priority-select while preserving original reading order
    def _priority(ln: str) -> int:
        if "tmesis=" in ln or "obl:cmp(simile)" in ln or "[DUAL" in ln:
            return 0
        if "| PROPN" in ln or "| NUM" in ln or "(M)" in ln or "(F)" in ln or ln[:1].isupper():
            return 1
        if "| VERB" in ln:
            return 2
        if "| PRON" in ln:
            return 3
        # Check if lemma inside brackets is a common trivial word
        m_lem = re.search(r"\[([^\s|\]]+)", ln)
        if m_lem and m_lem.group(1) in _TRIVIAL_SCAFFOLD_LEMMAS:
            return 6
        if "| NOUN" in ln:
            return 4
        return 5

    ranked_indices = sorted(range(len(chosen_pool)), key=lambda idx: (_priority(chosen_pool[idx]), idx))
    kept_indices: list[int] = []
    used = 0
    for idx in ranked_indices:
        if len(kept_indices) >= max_lines:
            break
        ln = chosen_pool[idx]
        if used + len(ln) + 1 > max_chars and kept_indices:
            continue
        kept_indices.append(idx)
        used += len(ln) + 1
    kept_indices.sort()
    return "\n".join(chosen_pool[idx] for idx in kept_indices)


_LOCAL_NEURAL_LOCK = threading.RLock()
_LOCAL_NEURAL_CACHE: dict[str, Any] = {}


def _analyze_sentences_isolated_offline(
    segs: list[list[str]],
    *,
    schema: str,
) -> list[Any] | None:
    """Run grc-joint-v4 strictly offline without mutating global facade state.

    Uses an already-active global ``joint.active()`` session when present;
    otherwise lazily loads and caches a private isolated ``GreekPipeline.neural()``
    instance keyed by ``cache_dir()`` so callers (such as ``aegean browse`` in
    Baseline mode or concurrent test workers) are never silently switched into
    neural mode.
    """
    try:
        from ..greek import joint

        if joint.active() is not None:
            return joint.analyze_sentences(
                segs,
                batch_size=8,
                length_bucket=True,
                with_probs=False,
                long_input="windowed",
                schema=schema,
            )
        if not _is_grc_joint_cached_offline() or importlib.util.find_spec("onnxruntime") is None:
            return None

        cache_key = str(cache_dir().resolve())
        with _LOCAL_NEURAL_LOCK:
            pipe = _LOCAL_NEURAL_CACHE.get(cache_key)
            if pipe is None:
                from ..greek.runtime import GreekPipeline

                pipe = GreekPipeline.neural()
                _LOCAL_NEURAL_CACHE[cache_key] = pipe
        return list(
            pipe.analyze_sentences(
                segs,
                batch_size=8,
                length_bucket=True,
                with_probs=False,
                long_input="windowed",
                schema=schema,
            )
        )
    except Exception:
        return None


_EPIC_PRON_GLOSS: dict[str, str] = {
    "μιν": "him/her (3.Sg.Acc)",
    "σφωε": "the two of them (Dual)",
    "σφῶϊ": "you two (Dual)",
    "σφῶϊν": "to/for you two (Dual)",
    "νῶϊ": "we two (Dual)",
    "νῶϊν": "to/for us two (Dual)",
    "τώ": "the two of them (Dual)",
    "τοῖιν": "of/to the two (Dual)",
}


def _build_offline_scaffold(
    text: str,
    *,
    register: str,
) -> tuple[str, dict[str, Any], tuple[GroundingItem, ...]]:
    """Build the morphosyntactic and lexical scaffold strictly from cached local assets."""
    from ..core.model import TokenKind
    from ..greek.tokenize import tokenize
    from ._discourse import analyze_epic_syntax, lookup_epic_entity

    norm_text = unicodedata.normalize("NFC", text.strip())
    toks = [
        unicodedata.normalize("NFC", t.text)
        for t in tokenize(norm_text)
        if t.kind is TokenKind.PUNCT or any(ch.isalpha() for ch in t.text)
    ]
    if not toks:
        return "", {"mode": "raw", "reason": "no_greek_tokens", "lexica": []}, ()

    lex_map = _load_cached_lexica_offline()
    is_epic = register in _EPIC_REGISTERS
    is_koine = register in _KOINE_REGISTERS
    schema = "koine_proiel" if is_koine else "agdt_perseus"

    # Try cached grc-joint-v4 neural analysis strictly offline without mutating global facade state
    segs = _split_for_scaffold(toks, max_non_punct=96, max_seg_len=56)
    joint_analyses = _analyze_sentences_isolated_offline(segs, schema=schema)
    backend_used = "grc-joint-v4" if joint_analyses is not None else "baseline"

    items: list[str] = []
    grounding_items: list[GroundingItem] = []
    tmesis_count = 0
    simile_count = 0

    if joint_analyses is not None:
        for forms, sa in zip(segs, joint_analyses):
            n = len(forms)
            clause_lemmas = frozenset((sa.lemma[k] or forms[k]) for k in range(n))
            epic_syn = None
            if is_epic:
                epic_syn = analyze_epic_syntax(
                    forms,
                    list(sa.lemma),
                    list(sa.upos),
                    list(sa.head),
                    list(sa.deprel),
                    list(sa.feats),
                    gloss_lookup=lambda cand: _lookup_contextual_gloss_offline(
                        cand, lex_map, register=register
                    ),
                )
                tmesis_count += len(epic_syn.tmesis_by_verb)
                simile_count += len(epic_syn.simile_by_noun)

            for i in range(n):
                upos = sa.upos[i]
                if upos == "PUNCT":
                    continue
                if epic_syn is not None and i in epic_syn.tmesis_preverb_indices:
                    continue

                form = forms[i]
                lemma = sa.lemma[i] or form
                feats_raw = sa.feats[i]
                kv = _parse_feats_dict(feats_raw)
                mf = _compact_feats(feats_raw, schema=schema)
                deprel = sa.deprel[i]
                h_idx = sa.head[i]
                head_str = "ROOT" if h_idx == 0 else (forms[h_idx - 1] if 1 <= h_idx <= n else str(h_idx))

                # Handle gender-bearing / dual pronouns on epic verse (and duals everywhere)
                is_dual = kv.get("Number") == "Dual"
                if upos == "PRON":
                    low_f = form.lower()
                    if not (is_epic and (is_dual or kv.get("Gender") in ("Masc", "Fem") or low_f in _EPIC_PRON_GLOSS)):
                        continue
                    pron_g = _EPIC_PRON_GLOSS.get(low_f, "")
                    if not pron_g and is_dual:
                        pron_g = "dual (two)"
                    elif not pron_g and kv.get("Case") in ("Nom", "Acc", "Dat") and lemma in ("ὁ", "ὅς", "οὗτος", "αὐτός"):
                        if kv.get("Number") == "Plur":
                            g_lbl = "they/them"
                        else:
                            g_lbl = {"Masc": "he/him", "Fem": "she/her"}.get(kv.get("Gender", ""), "")
                        pron_g = f"demonstrative/pronoun ({g_lbl})" if g_lbl else ""
                    if not pron_g:
                        continue
                    tag = f"{upos}:{mf}" if mf else upos
                    if is_dual:
                        tag += " [DUAL:two]"
                    items.append(f"{form} [{lemma} | {tag} | {deprel}->{head_str} | '{pron_g}']")
                    continue

                if upos not in ("VERB", "AUX", "NOUN", "ADJ", "ADV", "PROPN", "NUM"):
                    continue

                # 1. Tmesis compound override (e.g. ἐκ ... ἔβαλον -> ἐκβάλλω)
                if epic_syn is not None and i in epic_syn.tmesis_by_verb:
                    th = epic_syn.tmesis_by_verb[i]
                    tag = f"{upos}:{mf}" if mf else upos
                    if is_dual:
                        tag += " [DUAL:two]"
                    items.append(
                        f"{th.preverb_form} … {form} [tmesis={th.compound_lemma} | {tag} | "
                        f"{deprel}->{head_str} | '{th.gloss}']"
                    )
                    continue

                # 2. Simile subject guard override (e.g. ἠΰτʼ ὀμίχλη -> obl:cmp(simile))
                display_form = form
                display_rel = f"{deprel}->{head_str}"
                if epic_syn is not None and i in epic_syn.simile_by_noun:
                    sh = epic_syn.simile_by_noun[i]
                    display_form = f"{sh.marker_form} {form}"
                    display_rel = f"obl:cmp(simile)->{head_str}"

                # 3. Context-aware gloss lookup (voice/gender/collocation + Ionic fallback + Onomasticon)
                g = _lookup_contextual_gloss_offline(
                    lemma,
                    lex_map,
                    register=register,
                    form=form,
                    upos=upos,
                    feats=kv,
                    clause_lemmas=clause_lemmas,
                )
                if is_epic:
                    ent = lookup_epic_entity(
                        form,
                        lemma,
                        gender=kv.get("Gender"),
                        number=kv.get("Number"),
                        prefer_person=(upos == "PROPN" or form[:1].isupper()),
                    )
                    if ent is not None and (
                        upos == "PROPN"
                        or form[:1].isupper()
                        or ent.canonical in ("Patroclus", "Briareus / Aegaeon", "Chryses", "Chryseis", "Briseis", "Thetis")
                    ):
                        raw_ent = f"{ent.short_label}: {ent.role}" if ent.role else ent.short_label
                        g = _trim_gloss_word_boundary(raw_ent, max_len=52)

                tag = f"{upos}:{mf}" if mf else upos
                if is_dual:
                    tag += " [DUAL:two]"
                if epic_syn is not None and i in epic_syn.prodrop_verbs:
                    display_rel += " [pro-drop subject from discourse]"
                line = (
                    f"{display_form} [{lemma} | {tag} | {display_rel} | '{g}']"
                    if g
                    else f"{display_form} [{lemma} | {tag} | {display_rel}]"
                )
                items.append(line)
                if len(items) >= 72:
                    break
            if len(items) >= 72:
                break
    else:
        # Pure-stdlib baseline fallback when grc-joint is not installed/cached
        from ..greek.lemmatize import lemmatize
        from ..greek.pos import pos_tag

        words = [t for t in toks if any(ch.isalpha() for ch in t)][:64]
        clause_lemmas = frozenset(lemmatize(w) or w for w in words)
        for form in words:
            lemma = lemmatize(form) or form
            upos = pos_tag(form) or "X"
            g = ""
            if upos in ("VERB", "AUX", "NOUN", "ADJ", "ADV", "PROPN"):
                g = _lookup_contextual_gloss_offline(
                    lemma,
                    lex_map,
                    register=register,
                    form=form,
                    upos=upos,
                    feats={},
                    clause_lemmas=clause_lemmas,
                )
            line = f"{form} [{lemma} | {upos} | '{g}']" if g else f"{form} [{lemma} | {upos}]"
            items.append(line)

    compact = _compact_scaffold_for_prompt("\n".join(items))
    if compact:
        grounding_items.append(
            GroundingItem(
                content=compact,
                source=backend_used,
                ref=f"register:{register};schema:{schema}",
                status="predicted",
            )
        )
    runtime: dict[str, Any] = {
        "mode": "grounded" if compact else "raw",
        "backend": backend_used,
        "schema": schema,
        "lexica": sorted(lex_map.keys()),
        "scaffold_lines": len(compact.splitlines()) if compact else 0,
        "tmesis_hits": tmesis_count,
        "simile_guards": simile_count,
    }
    return compact, runtime, tuple(grounding_items)


def _describe_tense_plain(kv: dict[str, str], *, schema: str = "agdt_perseus") -> str:
    t = kv.get("Tense", "")
    a = kv.get("Aspect", "")
    if t == "Imp" or (t == "Past" and a == "Imp"):
        return "imperfect (ongoing past)"
    if t == "Past":
        if a == "Perf" and schema != "koine_proiel":
            return "perfect (completed with ongoing effect)"
        return "aorist (completed past)"
    if t == "Pres":
        return "present"
    if t == "Fut":
        return "future"
    if t == "Perf":
        return "perfect (completed with ongoing effect)"
    if t == "Pqp":
        return "pluperfect"
    return ""


def _parse_feats_dict(feats: str | dict[str, str]) -> dict[str, str]:
    if not feats or feats == "_":
        return {}
    if isinstance(feats, dict):
        return dict(feats)
    kv: dict[str, str] = {}
    for part in feats.split("|"):
        if "=" in part:
            k, v = part.split("=", 1)
            kv[k] = v
    return kv


_STUDY_LEXICA_LOCK = threading.RLock()
_STUDY_LEXICA_CACHE: dict[str, dict[str, Any]] = {}


def _load_study_lexica_offline() -> dict[str, Any]:
    """Load cached offline lexica for prompts and plain-English Study Notes without network I/O."""
    from ..greek import koine, lexicons

    cdir = cache_dir()
    cache_key = str(cdir.resolve())
    with _STUDY_LEXICA_LOCK:
        cached = _STUDY_LEXICA_CACHE.get(cache_key)
        loaded: dict[str, Any] = dict(cached) if cached is not None else {}

    active_map = lexicons._active_map()
    for lid in ("dodson", "abbott-smith", "cunliffe", "autenrieth", "middle-liddell", "lsj"):
        if lid in active_map:
            loaded[lid] = active_map[lid]
    if "dodson" not in loaded:
        try:
            loaded["dodson"] = lexicons._DodsonAdapter(koine.DodsonLexicon.load())
        except Exception:
            pass
    for lid, asset_id in (
        ("abbott-smith", "abbott-smith-index"),
        ("cunliffe", "cunliffe-index"),
        ("autenrieth", "autenrieth-index"),
        ("middle-liddell", "middle-liddell-index"),
    ):
        if lid in loaded:
            continue
        spec = _REMOTE.get(asset_id)
        if spec is None:
            continue
        paths = present_paths(spec, cdir)
        if not paths:
            continue
        try:
            from ..greek.lexindex import IndexLexicon, load_index

            lex_spec = lexicons._SPECS[lid]
            loaded[lid] = IndexLexicon(lex_spec.info, load_index(paths[0]))
        except Exception:
            continue
    if "lsj" not in loaded:
        lsj_spec = _REMOTE.get("lsj-index")
        lsj_paths = present_paths(lsj_spec, cdir) if lsj_spec is not None else []
        if lsj_paths:
            try:
                from ..greek import lexicon as _grc_lexicon

                loaded["lsj"] = lexicons._LSJAdapter(_grc_lexicon.LSJLexicon.load(lsj_paths[0]))
            except Exception:
                pass
    with _STUDY_LEXICA_LOCK:
        _STUDY_LEXICA_CACHE[cache_key] = dict(loaded)
    return loaded


_DIALECT_LEMMA_EQUIV: dict[str, tuple[str, ...]] = {
    "ὀρεύς": ("οὐρεύς",),
    "οὐρεύς": ("ὀρεύς",),
    "ὁμίχλη": ("ὀμίχλη",),
    "ὀμίχλη": ("ὁμίχλη",),
    "ἔισος": ("ἐΐση", "ἴσος", "εἶσος"),
    "ἐΐση": ("ἴσος", "ἔισος"),
    "σκίδνημι": ("σκεδάννυμι",),
    "σκεδάννυμι": ("σκίδνημι",),
    "προβούλομαι": ("προβέβουλα", "βούλομαι"),
    "εἰρύομαι": ("ἐρύομαι", "ἐρύω"),
    "ἐρύομαι": ("εἰρύομαι", "ἐρύω"),
    "νοῦσος": ("νόσος",),
    "νόσος": ("νοῦσος",),
    "ξεῖνος": ("ξένος",),
    "ξένος": ("ξεῖνος",),
    "μοῦνος": ("μόνος",),
    "μόνος": ("μοῦνος",),
    "οὔνομα": ("ὄνομα",),
    "νηῦς": ("ναῦς",),
    "ναῦς": ("νηῦς",),
    "ἰητήρ": ("ἰατρός",),
    "θώρηξ": ("θώραξ",),
    "πρήσσω": ("πράσσω",),
    "κεῖνος": ("ἐκεῖνος",),
    "γούνατα": ("γόνυ",),
    "δοῦρυ": ("δόρυ",),
    "πόλις": ("πτόλις",),
    "πόλεμος": ("πτόλεμος",),
    "γαίω": ("γαίων",),
    "εἶμι": ("εἶμι",),
    "ἀπολιμπάνω": ("ἀπολείπω",),
}

_NAUTICAL_COLLOCATES: frozenset[str] = frozenset(
    {"ναῦς", "νηῦς", "πρυμνήσιος", "λιμήν", "πλέω", "ἅλς", "θάλασσα", "πόντος", "ἱστίον", "ἐκβάλλω", "βάλλω", "ἱστός"}
)
_WEALTH_MATERIAL_COLLOCATES: frozenset[str] = frozenset(
    {"χρυσός", "χρύσεος", "ἄργυρος", "ἤλεκτρον", "χαλκός", "κλίνη", "οἰκία", "θρόνος", "τράπεζα", "στέφανος"}
)
_BOTANICAL_COLLOCATES: frozenset[str] = frozenset(
    {"πόα", "κλών", "φύλλον", "ἄνθος", "ῥίζα", "καρπός", "βλαστός", "στέλεχος", "δένδρον", "ἕρπω"}
)


def _toggle_initial_breathing(word: str) -> str:
    """Flip initial smooth<->rough breathing (e.g., ὁμίχλη <-> ὀμίχλη)."""
    if not word:
        return ""
    nfd = unicodedata.normalize("NFD", word)
    out = list(nfd)
    changed = False
    for idx in range(1, min(len(out), 4)):
        if unicodedata.category(out[idx]) != "Mn":
            break
        if out[idx] == "\u0313":
            out[idx] = "\u0314"
            changed = True
            break
        if out[idx] == "\u0314":
            out[idx] = "\u0313"
            changed = True
            break
    return unicodedata.normalize("NFC", "".join(out)) if changed else ""


def _strip_greek_diacritics(word: str) -> str:
    return "".join(ch for ch in unicodedata.normalize("NFD", word.strip()) if unicodedata.category(ch) != "Mn")


def _initial_breathing(word: str) -> str:
    """Return '\\u0313' (smooth) or '\\u0314' (rough) if the first letter carries a breathing mark."""
    nfd = unicodedata.normalize("NFD", word.strip())
    seen_base = False
    for ch in nfd:
        if unicodedata.category(ch) != "Mn":
            if seen_base:
                break
            seen_base = True
        elif seen_base and ch in ("\u0313", "\u0314"):
            return ch
    return ""


def _dialect_lemma_candidates(lemma: str) -> list[str]:
    """Generate ordered primary + voice + Ionic/Attic/breathing lookup candidates."""
    cands: list[str] = []

    def _add(w: str) -> None:
        nfc = unicodedata.normalize("NFC", w.strip())
        if nfc and nfc not in cands:
            cands.append(nfc)

    _add(lemma)
    for eq in _DIALECT_LEMMA_EQUIV.get(lemma, ()):
        _add(eq)
    if lemma.endswith("ω") and len(lemma) > 2:
        _add(lemma[:-1] + "ομαι")
    elif lemma.endswith("ομαι") and len(lemma) > 5:
        _add(lemma[:-4] + "ω")
    if lemma.startswith("ξυν") and len(lemma) > 4:
        _add("συν" + lemma[3:])
    elif lemma.startswith("συν") and len(lemma) > 4:
        _add("ξυν" + lemma[3:])
    if "σσ" in lemma:
        _add(lemma.replace("σσ", "ττ"))
    elif "ττ" in lemma:
        _add(lemma.replace("ττ", "σσ"))
    bare = _strip_greek_diacritics(lemma)
    if len(bare) >= 5:
        if bare.endswith("ειη"):
            _add(bare[:-3] + "εια")
        elif bare.endswith("ιη"):
            _add(bare[:-2] + "εια")
            _add(bare[:-2] + "ια")
        elif bare.endswith("εις") and not bare.endswith("τεις"):
            _add(bare[:-3] + "ης")
    alt_br = _toggle_initial_breathing(lemma)
    if alt_br:
        _add(alt_br)
    return cands


def _lookup_study_gloss_offline(
    lemma: str,
    lex_map: dict[str, Any],
    *,
    register: str,
    _depth: int = 0,
) -> str:
    from ..greek import lexicons

    if not lemma or not lex_map:
        return ""
    clean_gloss_fn: Callable[..., str | None] | None
    try:
        from ..browser._service import _clean_concise_gloss

        clean_gloss_fn = _clean_concise_gloss
    except Exception:
        clean_gloss_fn = None

    order: tuple[str, ...]
    if register in _EPIC_REGISTERS:
        order = ("cunliffe", "autenrieth", "middle-liddell", "lsj", "dodson")
    elif register in _KOINE_REGISTERS:
        order = ("abbott-smith", "dodson", "middle-liddell", "lsj", "autenrieth")
    else:
        order = ("dodson", "abbott-smith", "middle-liddell", "lsj", "cunliffe", "autenrieth")

    lemma_cands = _dialect_lemma_candidates(lemma)
    orig_br = _initial_breathing(lemma)
    bare_cands: list[str] = []
    for cand in lemma_cands:
        bc = _strip_greek_diacritics(cand)
        if len(bc) >= 5 and bc != cand and bc not in bare_cands:
            bare_cands.append(bc)

    xref_targets: list[str] = []
    for use_bare in (False, True):
        cands_pass = bare_cands if use_bare else lemma_cands
        if not cands_pass:
            continue
        for lid in order:
            lex = lex_map.get(lid)
            if lex is None:
                continue
            entry = None
            for cand in cands_pass:
                try:
                    cand_entry = lexicons._direct_lookup(lex, cand)
                except Exception:
                    cand_entry = None
                if cand_entry is None or not cand_entry.gloss:
                    continue
                if use_bare and orig_br:
                    hw_br = _initial_breathing(str(getattr(cand_entry, "headword", "") or ""))
                    if hw_br and hw_br != orig_br:
                        continue
                entry = cand_entry
                break
            if entry is None or not entry.gloss:
                continue
            raw = str(entry.gloss)
            if _depth == 0:
                m_xr = _XREF_GREEK_RE.search(raw[:90])
                if m_xr:
                    xr_lem = m_xr.group(1).strip()
                    if xr_lem and xr_lem != lemma and xr_lem not in xref_targets:
                        xref_targets.append(xr_lem)
            cleaned = (
                (clean_gloss_fn(raw, lex_id=lid) or "")
                if clean_gloss_fn is not None
                else _clean_gloss(raw, max_len=64)
            ).strip(" .,:;")
            cleaned = _STUDY_ML_PREAMBLE_RE.sub("", cleaned).strip(" .,:;!")
            cleaned = _STUDY_TRAILING_CITE_RE.sub("", cleaned).strip(" .,:;!")
            if not cleaned or len(cleaned) < 3 or _JUNK_STUDY_GLOSS_RE.match(cleaned):
                continue
            if cleaned.endswith("\u2026") and len(cleaned.split()) < 2:
                continue
            alphas = [ch for ch in cleaned if ch.isalpha()]
            if not alphas:
                continue
            lat = sum(1 for ch in alphas if "a" <= ch.lower() <= "z") / len(alphas)
            if lat < 0.85:
                continue
            parts = [p.strip() for p in re.split(r"[;]", cleaned) if p.strip()]
            parts = [_STUDY_TRAILING_CITE_RE.sub("", p).strip(" .,:;!") for p in parts]
            parts = [p for p in parts if len(p) >= 3 and not _JUNK_STUDY_GLOSS_RE.match(p)]
            if not parts:
                continue
            if len(parts) >= 2:
                p0, p1 = parts[0].lower(), parts[1].lower()
                if p1.startswith(p0):
                    concise = parts[1]
                elif p0.startswith(p1):
                    concise = parts[0]
                else:
                    concise = f"{parts[0]}; {parts[1]}"
            else:
                concise = parts[0]
            concise = _trim_gloss_word_boundary(
                parts[0] if len(concise) > 48 else concise,
                max_len=48,
            )
            if concise and not _JUNK_STUDY_GLOSS_RE.match(concise):
                return concise

    # Up to 2-hop fallback for pure cross-reference entries (e.g. δέρας -> '= δέρος' -> 'poetic for δέρμα')
    if _depth < 2:
        for xr_lem in xref_targets:
            resolved = _lookup_study_gloss_offline(xr_lem, lex_map, register=register, _depth=_depth + 1)
            if resolved:
                return resolved
    return ""


def _lookup_contextual_gloss_offline(
    lemma: str,
    lex_map: dict[str, Any],
    *,
    register: str,
    form: str = "",
    upos: str = "",
    feats: dict[str, str] | None = None,
    clause_lemmas: frozenset[str] = frozenset(),
) -> str:
    """Resolve clean glosses using voice, gender, stem, and domain collocates for homographs."""
    kv = feats or {}
    voice = kv.get("Voice", "")
    gender = kv.get("Gender", "")
    is_mid = voice in ("Mid", "Pass", "MidPass")
    is_epic = register in _EPIC_REGISTERS
    form_low = unicodedata.normalize("NFC", form.strip().lower())

    # 1. Voice- & stem-disambiguated high-impact homographs
    if lemma in ("δεύω", "δεύομαι"):
        if is_mid or form_low.startswith(("δευομ", "ἐδευ", "δευησ")):
            return "lack, be deprived of, fall short of"
        return "wet, moisten, drench"

    if lemma in ("δέω", "δέομαι"):
        # Distinguish δέω I ('bind, tie, moor') vs δέω/δέομαι II ('lack, need, beg')
        if is_mid or form_low.startswith(("δευ", "ἐδευ", "δεομ", "δεησ", "ἐδεη")):
            return "lack, need, be in want of"
        if form_low.startswith(("δησ", "ἔδη", "δεδ", "δῆσ")):
            return "bind, tie, fasten, moor"
        return "bind, tie; (mid.) lack, need"

    if lemma in ("ἐρύω", "εἰρύομαι", "ἐρύομαι"):
        if is_mid and (is_epic or form_low.startswith(("εἰρυ", "εἴρυ", "ἐρυο", "ἐρυσ"))):
            return "guard, protect, uphold, rescue"

    if lemma == "δαίνυμι" and is_mid:
        return "feast, banquet"

    if lemma == "εἶμι":
        return "go, come, advance"

    if lemma == "γαίω":
        return "exult, glory, rejoice in"

    if lemma in ("προβούλομαι", "προβέβουλα"):
        return "prefer, choose rather than"

    if lemma == "ἀνάγω" and is_mid and (is_epic or (clause_lemmas & _NAUTICAL_COLLOCATES)):
        return "put to sea, set sail"

    # 2. Gender-disambiguated homographs
    if lemma == "ἅλς":
        if gender == "Fem" or is_epic:
            return "the sea, brine (fem.)"
        if gender == "Masc":
            return "salt (masc.)"

    if lemma == "σκάφος":
        if gender == "Neut" or not gender:
            return "hull of a ship, vessel (neut.)"

    # 3. Domain / collocation-disambiguated senses (Epic + Classical + Technical)
    if lemma == "εὐνή" and (clause_lemmas & _NAUTICAL_COLLOCATES):
        return "anchor-stone (nautical); mooring weight"

    if lemma in ("δέρας", "δέρος"):
        return "skin, hide, fleece"

    if lemma in ("ῥίγιον", "ῥίγιστος", "ῥιγίων") and is_epic:
        return "more dreadful, worse, more terrible"

    if lemma in ("κνίση", "κνίσσα", "κνῖσα"):
        return "savory fat and smoke of burnt sacrifice"

    if lemma == "ἐλέφας" and (clause_lemmas & _WEALTH_MATERIAL_COLLOCATES):
        return "ivory"

    if lemma == "γόνυ" and (clause_lemmas & _BOTANICAL_COLLOCATES):
        return "stem-node, joint of a plant"

    if lemma in ("εὐήθης", "εὔηθες"):
        return "simple-minded, foolish, naive"

    if lemma == "ὀρεύς" or lemma == "οὐρεύς":
        return "mule"

    if lemma in ("ὁμίχλη", "ὀμίχλη"):
        return "mist, fog"

    if lemma in ("ἔισος", "ἐΐση"):
        return "equal, evenly balanced, well-proportioned"

    if lemma == "σκίδνημι":
        return "scatter, disperse"

    if lemma == "ἔσχατος" and register == "technical":
        return "extreme, utmost, severest"

    if lemma in ("Οὐῆρος", "Οὐῖρος", "Οὐήρος") or form_low.startswith("οὐήρ"):
        return "Verus (Roman proper name)"

    if lemma in ("μηρία", "μηρίον"):
        return "thigh-pieces (of sacrificial victims)"

    if lemma == "ἀπολιμπάνω":
        return "leave behind, depart from, be parted from"

    if lemma == "προΐημι":
        return "send forth, dispatch, let go"

    return _lookup_study_gloss_offline(lemma, lex_map, register=register)


def build_plain_study_notes(
    text: str,
    *,
    register: str | None = None,
    max_grammar: int = 4,
    max_words: int = 6,
) -> dict[str, Any]:
    """Build deterministic, plain-English Study Notes strictly from offline local assets.

    Combines cached ``grc-joint-v4`` (or pure-stdlib baseline when uncached),
    Smyth/BDF grammatical construction recognition, and cleaned offline dictionary
    glosses into everyday explanations with zero cryptic UD tag dumps.
    """
    from ..core.model import TokenKind
    from ..greek.tokenize import tokenize

    norm_text = unicodedata.normalize("NFC", (text or "").strip())
    reg = (register or "classical").strip().lower()
    if reg not in LOCAL_MT_REGISTERS:
        reg = "classical"
    toks = [
        unicodedata.normalize("NFC", t.text)
        for t in tokenize(norm_text)
        if t.kind is TokenKind.PUNCT or any(ch.isalpha() for ch in t.text)
    ]
    if not toks or not any(any(ch.isalpha() for ch in t) for t in toks):
        return {"grammar_highlights": [], "key_words": [], "markdown": "", "backend": "none"}

    lex_map = _load_study_lexica_offline()
    is_koine = reg in _KOINE_REGISTERS
    schema = "koine_proiel" if is_koine else "agdt_perseus"
    segs = _split_for_scaffold(toks, max_non_punct=72, max_seg_len=48)
    joint_analyses = _analyze_sentences_isolated_offline(segs, schema=schema)
    backend_used = "grc-joint-v4" if joint_analyses is not None else "baseline"

    grammar_highlights: list[dict[str, str]] = []
    key_words: list[dict[str, str]] = []
    seen_c: set[tuple[str, str]] = set()
    seen_lem: set[str] = set()

    if joint_analyses is not None:
        rec_fn: Callable[[Any], list[Any]] | None
        try:
            from ..greek import recognize_constructions

            rec_fn = recognize_constructions
        except Exception:
            rec_fn = None

        if rec_fn is not None:
            for sa in joint_analyses:
                if len(grammar_highlights) >= max_grammar:
                    break
                try:
                    matches = rec_fn(sa)
                except Exception:
                    matches = []
                for c in matches:
                    if c.kind == "dative_of_means_or_manner":
                        h_i = c.head_index - 1
                        if 0 <= h_i < len(sa.upos) and sa.upos[h_i] == "PROPN":
                            continue
                        if (c.features or {}).get("governor_lemma", "") in _RECIPIENT_VERBS:
                            continue
                    ck = (c.kind, c.span_text)
                    if ck in seen_c:
                        continue
                    seen_c.add(ck)
                    ref = c.bdf_ref if (is_koine and c.bdf_ref) else c.smyth_ref
                    grammar_highlights.append(
                        {
                            "label": str(c.label),
                            "span": str(c.span_text),
                            "explanation": _CONSTRUCTION_PLAIN.get(c.kind, str(c.explanation)),
                            "reference": str(ref or ""),
                        }
                    )
                    if len(grammar_highlights) >= max_grammar:
                        break

        for target_pos in (("VERB",), ("NOUN", "ADJ")):
            for forms, sa in zip(segs, joint_analyses):
                clause_lemmas = frozenset((sa.lemma[k] or forms[k]) for k in range(len(forms)))
                for i, form in enumerate(forms):
                    upos = sa.upos[i]
                    if upos not in target_pos:
                        continue
                    lemma = sa.lemma[i] or form
                    lem_key = lemma.lower()
                    if lem_key in seen_lem:
                        continue
                    kv = _parse_feats_dict(sa.feats[i])
                    gloss = _lookup_contextual_gloss_offline(
                        lemma,
                        lex_map,
                        register=reg,
                        form=form,
                        upos=upos,
                        feats=kv,
                        clause_lemmas=clause_lemmas,
                    )
                    if not gloss:
                        continue
                    seen_lem.add(lem_key)
                    if upos == "VERB":
                        vf = kv.get("VerbForm", "")
                        tense = _describe_tense_plain(kv, schema=schema)
                        voice = _VOICE_PLAIN.get(kv.get("Voice", ""), "")
                        if vf == "Part":
                            gram = " ".join(x for x in (tense, voice, "participle") if x)
                        elif vf == "Inf":
                            gram = " ".join(x for x in (tense, voice, "infinitive") if x)
                        else:
                            mood = _MOOD_PLAIN.get(kv.get("Mood", ""), "")
                            gram = " ".join(x for x in (tense, voice, mood) if x)
                        gram = gram or "verb"
                    else:
                        case = _CASE_PLAIN.get(kv.get("Case", ""), "")
                        num = _NUM_PLAIN.get(kv.get("Number", ""), "")
                        gram = ", ".join(x for x in (case, num) if x) or upos.lower()
                    key_words.append(
                        {"form": form, "lemma": lemma, "gloss": gloss, "grammar": gram}
                    )
                    if len(key_words) >= max_words:
                        break
                if len(key_words) >= max_words:
                    break
            if len(key_words) >= max_words:
                break
    else:
        from ..greek.lemmatize import lemmatize
        from ..greek.pos import pos_tag

        words = [t for t in toks if any(ch.isalpha() for ch in t)]
        clause_lemmas = frozenset(lemmatize(w) or w for w in words)
        for form in words:
            upos = pos_tag(form) or "X"
            if upos not in ("VERB", "NOUN", "ADJ"):
                continue
            lemma = lemmatize(form) or form
            lem_key = lemma.lower()
            if lem_key in seen_lem:
                continue
            gloss = _lookup_contextual_gloss_offline(
                lemma,
                lex_map,
                register=reg,
                form=form,
                upos=upos,
                feats={},
                clause_lemmas=clause_lemmas,
            )
            if not gloss:
                continue
            seen_lem.add(lem_key)
            pos_plain = {"VERB": "verb", "NOUN": "noun", "ADJ": "adjective"}.get(upos, upos.lower())
            key_words.append({"form": form, "lemma": lemma, "gloss": gloss, "grammar": pos_plain})
            if len(key_words) >= max_words:
                break

    md_lines: list[str] = []
    for gh in grammar_highlights:
        ref_part = f" ({gh['reference']})" if gh["reference"] else ""
        md_lines.append(f"- **{gh['label']}** (`{gh['span']}`): {gh['explanation']}{ref_part}.")
    for kw in key_words:
        md_lines.append(f"- `{kw['form']}` ({kw['lemma']}, '{kw['gloss']}'): {kw['grammar']}.")
    return {
        "grammar_highlights": grammar_highlights,
        "key_words": key_words,
        "markdown": ("Study Notes:\n" + "\n".join(md_lines)) if md_lines else "",
        "backend": backend_used,
    }


DEFAULT_CHUNK_CHARS = 900

_TM_TARGETS_BY_REGISTER: dict[str, tuple[str, ...]] = {
    "koine_nt": ("nt", "lxx"),
    "lxx_koine": ("lxx", "nt"),
    "patristic": ("nt", "lxx", "classical-greek"),
    "koine": ("nt", "lxx", "classical-greek"),
    "documentary": ("nt", "lxx", "classical-greek"),
    "epic_verse": ("classical-greek", "nt"),
    "drama": ("classical-greek", "nt"),
    "history_prose": ("classical-greek", "nt"),
    "philosophy_oratory": ("classical-greek", "nt"),
    "technical": ("classical-greek", "nt"),
    "classical": ("classical-greek", "nt"),
    "verse": ("classical-greek", "nt"),
}


@dataclass(frozen=True, slots=True)
class TranslationMemoryMatch:
    """One offline parallel Greek/English example retrieved via ``grc-embed-v1``."""

    ref: str
    source: str
    greek: str
    english: str
    translation_source: str
    similarity: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "ref": self.ref,
            "source": self.source,
            "greek": self.greek,
            "english": self.english,
            "translation_source": self.translation_source,
            "similarity": round(float(self.similarity), 4),
        }


def _truncate_tm_text(raw: str, max_chars: int) -> str:
    clean = re.sub(r"\s+", " ", (raw or "").strip())
    if len(clean) <= max_chars:
        return clean
    cut = clean[: max_chars - 1].rsplit(" ", 1)[0].rstrip(" ,;:")
    return (cut if len(cut) >= max_chars // 2 else clean[: max_chars - 1].rstrip()) + "\u2026"


def _resolve_hit_english_offline(
    *,
    source: str,
    doc_id: str,
    ref: str,
    meta: dict[str, Any],
) -> tuple[str, str] | None:
    """Resolve a cached parallel English translation for one semantic hit strictly offline."""
    from ..browser._translations import (
        lookup_classical_translations,
        lookup_doc_translation,
        lookup_verse_translations,
    )

    src_low = (source or "").strip().lower()
    if src_low == "nt" or src_low.startswith("nt:") or src_low.startswith("nt-"):
        pt = lookup_verse_translations([ref], is_lxx=False)
        if pt is not None and pt.by_ref and ref in pt.by_ref:
            return pt.by_ref[ref], pt.source
        return None
    if src_low == "lxx" or src_low.startswith("lxx:") or src_low.startswith("lxx-"):
        pt = lookup_verse_translations([ref], is_lxx=True)
        if pt is not None and pt.by_ref and ref in pt.by_ref:
            return pt.by_ref[ref], pt.source
        return None
    if "classical" in src_low:
        tlg_id = str(meta.get("tlg_id") or meta.get("work_id") or doc_id or "").strip()
        if tlg_id:
            pt = lookup_classical_translations(tlg_id, [ref])
            if pt is not None:
                if pt.by_ref and ref in pt.by_ref:
                    return pt.by_ref[ref], pt.source
                if pt.document_text:
                    return pt.document_text, pt.source
        return None
    pt_doc = lookup_doc_translation(doc_id)
    if pt_doc is not None and pt_doc.document_text:
        return pt_doc.document_text, pt_doc.source
    return None


def retrieve_translation_memory(
    text: str,
    *,
    register: str | None = None,
    limit: int = 2,
    min_similarity: float = 0.52,
) -> list[TranslationMemoryMatch]:
    """Retrieve up to ``limit`` similar cached Greek/English parallel passages strictly offline.

    Uses already-cached ``grc-embed-v1`` + pre-built semantic indexes and cached
    English translation bundles (``nt-translations``, ``lxx-translations``,
    ``classical-translations``). Never triggers network downloads or on-the-fly
    corpus indexing; returns ``[]`` cleanly when assets are absent.
    """
    clean = unicodedata.normalize("NFC", (text or "").strip())
    if not clean or limit <= 0:
        return []
    reg = (register or "classical").strip().lower()
    candidates = _TM_TARGETS_BY_REGISTER.get(reg, ("classical-greek", "nt", "lxx"))

    try:
        from ..greek.embed import embed_backend_info, find_parallels, semantic_index_status
    except Exception:
        return []

    try:
        info = embed_backend_info()
        if not info.get("ready_offline"):
            return []
        ready_targets: list[str] = []
        for target in candidates:
            try:
                if semantic_index_status(target, offline=True).ready:
                    ready_targets.append(target)
            except Exception:
                continue
        if not ready_targets:
            return []
        hits = find_parallels(
            clean,
            target=ready_targets,
            top_k=max(limit * 4, 6),
            min_similarity=float(min_similarity),
            exclude_self=True,
            offline=True,
            auto_build=False,
        )
    except Exception:
        return []

    matches: list[TranslationMemoryMatch] = []
    seen_refs: set[str] = set()
    for hit in hits:
        key = f"{hit.source}:{hit.ref}".lower()
        if key in seen_refs:
            continue
        resolved = _resolve_hit_english_offline(
            source=hit.source,
            doc_id=hit.doc_id,
            ref=hit.ref,
            meta=hit.meta,
        )
        if resolved is None:
            continue
        eng_raw, tr_src = resolved
        grc = _truncate_tm_text(hit.text, 220)
        eng = _truncate_tm_text(eng_raw, 240)
        if not grc or not eng:
            continue
        seen_refs.add(key)
        matches.append(
            TranslationMemoryMatch(
                ref=hit.ref,
                source=hit.source,
                greek=grc,
                english=eng,
                translation_source=tr_src,
                similarity=float(hit.similarity),
            )
        )
        if len(matches) >= limit:
            break
    return matches


def _split_long_sentence(sentence: str, max_chars: int) -> list[str]:
    """Split an overlong Greek sentence at clause/comma or word boundaries."""
    s = sentence.strip()
    if len(s) <= max_chars:
        return [s] if s else []
    # Try splitting after ano teleia / colon / comma first
    clauses = re.split(r"(?<=[\u0387\u00b7,:])\s+", s)
    if len(clauses) > 1:
        grouped: list[str] = []
        buf = ""
        for cl in clauses:
            cl = cl.strip()
            if not cl:
                continue
            cand = f"{buf} {cl}".strip() if buf else cl
            if len(cand) <= max_chars:
                buf = cand
            else:
                if buf:
                    grouped.append(buf)
                if len(cl) <= max_chars:
                    buf = cl
                else:
                    grouped.extend(_split_by_words(cl, max_chars))
                    buf = ""
        if buf:
            grouped.append(buf)
        if grouped:
            return grouped
    return _split_by_words(s, max_chars)


def _split_by_words(text: str, max_chars: int) -> list[str]:
    words = text.split()
    out: list[str] = []
    buf = ""
    for w in words:
        cand = f"{buf} {w}".strip() if buf else w
        if len(cand) <= max_chars or not buf:
            buf = cand
        else:
            out.append(buf)
            buf = w
    if buf:
        out.append(buf)
    return out


def chunk_greek_passage(
    text: str,
    *,
    max_chunk_chars: int = DEFAULT_CHUNK_CHARS,
) -> list[tuple[str, bool]]:
    """Split a Greek passage into paragraph- and sentence-aware chunks.

    Returns ``(chunk_text, starts_new_paragraph)`` pairs. Short single-paragraph
    passages (``<= max_chunk_chars``) stay untouched as one chunk; ``max_chunk_chars=0``
    disables chunking.
    """
    clean = unicodedata.normalize("NFC", text.strip())
    if not clean:
        raise ValueError("text to translate must not be empty")
    if max_chunk_chars < 0:
        raise ValueError("max_chunk_chars must be non-negative")
    if max_chunk_chars == 0:
        return [(clean, True)]

    raw_paras = [p.strip() for p in re.split(r"\n\s*\n+", clean) if p.strip()]
    if len(raw_paras) == 1 and len(raw_paras[0]) <= max_chunk_chars:
        return [(raw_paras[0], True)]

    chunks: list[tuple[str, bool]] = []
    for para in raw_paras:
        if len(para) <= max_chunk_chars:
            chunks.append((para, True))
            continue
        # Split on sentence-ending punctuation (. ; ? ! Greek question mark \u037e)
        sents = [s.strip() for s in re.split(r"(?<=[.;?!\u037e])\s+", para) if s.strip()]
        buf = ""
        first_in_para = True
        for sent in sents:
            pieces = _split_long_sentence(sent, max_chunk_chars)
            for piece in pieces:
                cand = f"{buf} {piece}".strip() if buf else piece
                if len(cand) <= max_chunk_chars:
                    buf = cand
                else:
                    if buf:
                        chunks.append((buf, first_in_para))
                        first_in_para = False
                    buf = piece
        if buf:
            chunks.append((buf, first_in_para))
    return chunks or [(clean, True)]


def _normalize_style(style: str | None) -> str | None:
    if style is None:
        return None
    s = style.strip().lower()
    if not s:
        return None
    if s not in LOCAL_MT_STYLES:
        known = ", ".join(sorted(LOCAL_MT_STYLES))
        raise ValueError(f"unknown style {style!r}; expected one of: {known}")
    return s


def build_local_mt_prompt(
    text: str,
    *,
    register: str | None = None,
    style: str | None = None,
    grounded: bool = True,
    translation_memory: bool = False,
    tm_limit: int = 2,
    context_before: str = "",
    context_after: str = "",
    discourse_state: str = "",
) -> tuple[str, dict[str, Any], tuple[GroundingItem, ...]]:
    """Build the local specialist user prompt, runtime metadata, and grounding items."""
    clean_text = unicodedata.normalize("NFC", text.strip())
    if not clean_text:
        raise ValueError("text to translate must not be empty")
    reg = (register or "classical").strip().lower()
    if reg not in LOCAL_MT_REGISTERS:
        known = ", ".join(sorted(LOCAL_MT_REGISTERS))
        raise ValueError(f"unknown register {register!r}; expected one of: {known}")
    reg_label = LOCAL_MT_REGISTERS[reg]
    norm_style = _normalize_style(style)
    style_line = f"Style: {LOCAL_MT_STYLES[norm_style]}\n" if norm_style else ""
    disc_clean = unicodedata.normalize("NFC", discourse_state.strip()) if discourse_state else ""
    disc_line = f"Discourse: {disc_clean}\n" if disc_clean else ""

    ctx_before = unicodedata.normalize("NFC", context_before.strip()) if context_before else ""
    ctx_after = unicodedata.normalize("NFC", context_after.strip()) if context_after else ""
    ctx_block = ""
    if ctx_before or ctx_after:
        ctx_parts = [
            "Surrounding Context (for disambiguating subjects, pronouns, and narrative only; "
            "do NOT translate this context):"
        ]
        if ctx_before:
            ctx_parts.append(f"Preceding: {ctx_before}")
        if ctx_after:
            ctx_parts.append(f"Following: {ctx_after}")
        ctx_block = "\n".join(ctx_parts) + "\n\n"
    target_hdr = "Ancient Greek (translate ONLY this target passage):" if ctx_block else "Ancient Greek:"

    tm_matches: list[TranslationMemoryMatch] = []
    tm_block = ""
    tm_items: list[GroundingItem] = []
    if translation_memory:
        tm_matches = retrieve_translation_memory(clean_text, register=reg, limit=tm_limit)
        if tm_matches:
            lines = [
                f"- [{m.ref} ({m.translation_source})]\n  Greek: {m.greek}\n  English: {m.english}"
                for m in tm_matches
            ]
            tm_block = (
                "Reference Parallel Translations (for terminology and register guidance only; "
                "translate the target passage above faithfully):\n"
                + "\n".join(lines)
                + "\n\n"
            )
            for m in tm_matches:
                tm_items.append(
                    GroundingItem(
                        content=f"{m.greek} => {m.english}",
                        source="translation-memory",
                        ref=f"{m.source}:{m.ref} ({m.translation_source}; sim={m.similarity:.2f})",
                        status="reference",
                    )
                )

    if not grounded:
        runtime_raw: dict[str, Any] = {
            "mode": "raw",
            "backend": "none",
            "register": reg,
            "style": norm_style,
            "discourse_state": disc_clean,
            "lexica": [],
            "translation_memory": [m.to_dict() for m in tm_matches],
        }
        prompt = f"Register: {reg_label}\n{style_line}{disc_line}{ctx_block}{target_hdr}\n{clean_text}\n\n{tm_block}Translate into English:"
        return prompt, runtime_raw, tuple(tm_items)

    scaffold, runtime, items = _build_offline_scaffold(clean_text, register=reg)
    runtime["register"] = reg
    runtime["style"] = norm_style
    runtime["discourse_state"] = disc_clean
    runtime["translation_memory"] = [m.to_dict() for m in tm_matches]
    all_items = (*items, *tm_items)
    if not scaffold:
        prompt = f"Register: {reg_label}\n{style_line}{disc_line}{ctx_block}{target_hdr}\n{clean_text}\n\n{tm_block}Translate into English:"
        return prompt, runtime, all_items

    header_src = runtime.get("backend", "grc-joint-v4")
    translate_instr = (
        "Using the grammatical analysis and surrounding context above to disambiguate morphology, syntax, "
        "subjects, and rare vocabulary, translate ONLY the target passage into accurate, natural English:"
        if (ctx_block or disc_line)
        else (
            "Using the grammatical analysis above to disambiguate morphology, syntax, and rare vocabulary, "
            "translate the passage into accurate, natural English:"
        )
    )
    prompt = (
        f"Register: {reg_label}\n"
        f"{style_line}"
        f"{disc_line}"
        f"{ctx_block}"
        f"{target_hdr}\n{clean_text}\n\n"
        f"Key Morphosyntactic & Lexical Analysis ({header_src}):\n{scaffold}\n\n"
        f"{tm_block}"
        f"{translate_instr}"
    )
    return prompt, runtime, all_items


def _clean_local_output(text: str) -> str:
    cleaned = _THINK_BLOCK_RE.sub("", text or "")
    cleaned = _STOP_TAG_RE.sub("", cleaned)
    return cleaned.strip()


class _StreamCleaner:
    """Incremental filter that strips Gemma 4 thinking blocks and turn stop tags live."""

    _MAX_TAG_HOLD = 18
    _THINK_OPEN = (("<|channel>thought", "<channel|>"), ("<think>", "</think>"))
    _STOP_TAGS = ("<|turn>", "<end_of_turn>", "<turn|>")

    def __init__(self) -> None:
        self._buf = ""
        self._in_think_close: str | None = None
        self._stopped = False
        self._leading = True

    def feed(self, piece: str) -> str:
        if self._stopped or not piece:
            return ""
        self._buf += piece
        return self._drain(final=False)

    def flush(self) -> str:
        if self._stopped:
            self._buf = ""
            return ""
        return self._drain(final=True)

    def _drain(self, *, final: bool) -> str:
        out: list[str] = []
        while self._buf:
            if self._in_think_close is not None:
                low = self._buf.lower()
                idx = low.find(self._in_think_close)
                if idx == -1:
                    if final:
                        self._buf = ""
                    else:
                        # Keep only tail long enough to detect closing tag across boundary
                        keep = len(self._in_think_close)
                        if len(self._buf) > keep:
                            self._buf = self._buf[-keep:]
                    break
                self._buf = self._buf[idx + len(self._in_think_close) :].lstrip()
                self._in_think_close = None
                continue

            low = self._buf.lower()
            # Find earliest start of any thinking or stop tag
            earliest_idx: int | None = None
            earliest_kind: str = ""
            earliest_close: str = ""
            earliest_len: int = 0
            for open_tag, close_tag in self._THINK_OPEN:
                pos = low.find(open_tag)
                if pos != -1 and (earliest_idx is None or pos < earliest_idx):
                    earliest_idx = pos
                    earliest_kind = "think"
                    earliest_close = close_tag
                    earliest_len = len(open_tag)
            for stag in self._STOP_TAGS:
                pos = low.find(stag)
                if pos != -1 and (earliest_idx is None or pos < earliest_idx):
                    earliest_idx = pos
                    earliest_kind = "stop"
                    earliest_len = len(stag)

            if earliest_idx is not None:
                if earliest_idx > 0:
                    out.append(self._buf[:earliest_idx])
                if earliest_kind == "stop":
                    self._stopped = True
                    self._buf = ""
                    break
                self._buf = self._buf[earliest_idx + earliest_len :]
                self._in_think_close = earliest_close
                continue

            if final:
                out.append(self._buf)
                self._buf = ""
                break

            # Hold back only if a '<' starts a potential tag near the end of buffer
            lt_pos = self._buf.rfind("<")
            if lt_pos != -1 and len(self._buf) - lt_pos < self._MAX_TAG_HOLD:
                if lt_pos > 0:
                    out.append(self._buf[:lt_pos])
                    self._buf = self._buf[lt_pos:]
                break
            out.append(self._buf)
            self._buf = ""
            break

        text = "".join(out)
        if self._leading and text:
            text = text.lstrip()
            if text:
                self._leading = False
        return text


def _pick_server_model(models: list[str], preferred: str | None = None) -> str | None:
    if preferred:
        return preferred
    for m in models:
        low = m.lower()
        if "pyaegean" in low or "grc" in low:
            return m
    if models:
        return models[0]
    return None


def _load_llama_cpp(gguf_path: pathlib.Path, *, n_gpu_layers: int, n_ctx: int) -> Any:
    try:
        import llama_cpp
    except ImportError as exc:
        raise ProviderNotInstalled(
            "llama-cpp-python is not installed — install via `pip install 'pyaegean[local-mt]'` "
            "or run Ollama / LM Studio / llama-server (zero extra Python deps needed)."
        ) from exc

    if not gguf_path.is_file():
        raise AIError(
            f"GGUF model file not found at {gguf_path}; run `aegean ai local-setup --download` "
            "or pass gguf_path=."
        )

    key = (str(gguf_path.resolve()), int(n_gpu_layers), int(n_ctx))
    llm = _LLAMA_CACHE.get(key)
    if llm is None:
        try:
            llm = llama_cpp.Llama(
                model_path=str(gguf_path),
                n_gpu_layers=n_gpu_layers,
                n_ctx=n_ctx,
                verbose=False,
            )
        except Exception as exc:
            raise ProviderCallError(
                f"llama-cpp-python could not load {gguf_path.name}: {exc}. "
                "If your installed llama-cpp-python build does not yet support Gemma 4 GGUFs, "
                "run the downloaded GGUF with Ollama (`ollama create`) or prebuilt `llama-server` "
                "(both work with zero Python compilation)."
            ) from exc
        _LLAMA_CACHE[key] = llm
    return llm


def _complete_llama_cpp(
    gguf_path: pathlib.Path,
    *,
    system: str,
    prompt: str,
    max_tokens: int,
    temperature: float,
    n_gpu_layers: int,
    n_ctx: int,
    top_p: float = 1.0,
    top_k: int = 1,
) -> str:
    with _LLAMA_LOCK:
        llm = _load_llama_cpp(gguf_path, n_gpu_layers=n_gpu_layers, n_ctx=n_ctx)
        try:
            resp = llm.create_chat_completion(
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": prompt},
                ],
                temperature=temperature,
                top_p=top_p,
                top_k=top_k,
                max_tokens=max_tokens,
            )
        except Exception as exc:
            raise ProviderCallError(
                f"local llama_cpp inference failed ({gguf_path.name}): {exc}"
            ) from exc

    choices = resp.get("choices") if isinstance(resp, dict) else None
    if not isinstance(choices, list) or not choices:
        raise ProviderCallError(f"local llama_cpp returned no choices ({gguf_path.name})")
    msg = choices[0].get("message") if isinstance(choices[0], dict) else None
    return str(msg.get("content") or "") if isinstance(msg, dict) else ""


def _stream_llama_cpp(
    gguf_path: pathlib.Path,
    *,
    system: str,
    prompt: str,
    max_tokens: int,
    temperature: float,
    n_gpu_layers: int,
    n_ctx: int,
    top_p: float = 1.0,
    top_k: int = 1,
) -> Iterator[str]:
    with _LLAMA_LOCK:
        llm = _load_llama_cpp(gguf_path, n_gpu_layers=n_gpu_layers, n_ctx=n_ctx)
        try:
            stream = llm.create_chat_completion(
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": prompt},
                ],
                temperature=temperature,
                top_p=top_p,
                top_k=top_k,
                max_tokens=max_tokens,
                stream=True,
            )
            for chunk in stream:
                if not isinstance(chunk, dict):
                    continue
                choices = chunk.get("choices")
                if not isinstance(choices, list) or not choices:
                    continue
                first = choices[0]
                if not isinstance(first, dict):
                    continue
                delta = first.get("delta")
                if isinstance(delta, dict):
                    piece = delta.get("content")
                    if isinstance(piece, str) and piece:
                        yield piece
        except ProviderCallError:
            raise
        except Exception as exc:
            raise ProviderCallError(
                f"local llama_cpp streaming inference failed ({gguf_path.name}): {exc}"
            ) from exc


def _resolve_local_backend(
    *,
    backend: Literal["auto", "server", "llama_cpp"],
    model: str | None,
    base_url: str | None,
    quant: str,
    gguf_path: str | pathlib.Path | None,
) -> tuple[Literal["server", "llama_cpp"], str | None, str | None, pathlib.Path | None]:
    q_norm = _normalize_quant(quant)
    resolved_backend: str = backend
    resolved_url = (base_url or "").strip() or os.environ.get("PYAEGEAN_LOCAL_URL", "").strip() or None
    if resolved_url is not None:
        resolved_url = _validate_http_url(resolved_url)
    resolved_model = (model or "").strip() or os.environ.get("PYAEGEAN_LOCAL_MODEL", "").strip() or None
    resolved_gguf: pathlib.Path | None = pathlib.Path(gguf_path) if gguf_path is not None else None

    if resolved_backend == "auto":
        if resolved_gguf is not None:
            resolved_backend = "llama_cpp"
        elif resolved_url is not None or resolved_model is not None:
            resolved_backend = "server"
        else:
            servers = probe_local_servers()
            if servers:
                resolved_backend = "server"
                chosen = servers[0]
                for srv in servers:
                    if any("pyaegean" in m.lower() or "grc" in m.lower() for m in srv["models"]):
                        chosen = srv
                        break
                resolved_url = str(chosen["base_url"])
                resolved_model = _pick_server_model(chosen["models"])
            else:
                pref_path = local_mt_path(q_norm)
                if pref_path.is_file():
                    resolved_gguf = pref_path
                else:
                    for spec in LOCAL_MT_MODELS.values():
                        cand = _local_mt_dir() / spec.filename
                        if cand.is_file():
                            resolved_gguf = cand
                            break
                if resolved_gguf is not None and importlib.util.find_spec("llama_cpp") is not None:
                    resolved_backend = "llama_cpp"
                else:
                    raise AIError(
                        "No running local translation server (Ollama / LM Studio / llama-server) "
                        "or local llama-cpp-python + cached GGUF model was detected. "
                        "Run `aegean ai local-setup --download --quant Q5_K_M` to fetch the GGUF "
                        "and generate an Ollama Modelfile / llama-server command, or install "
                        "`pip install 'pyaegean[local-mt]'` for in-process inference."
                    )

    if resolved_backend == "server":
        if not resolved_model:
            servers = probe_local_servers(
                urls=(("target", resolved_url),) if resolved_url else None
            )
            if servers:
                resolved_url = resolved_url or str(servers[0]["base_url"])
                resolved_model = _pick_server_model(servers[0]["models"])
        if not resolved_model:
            raise ProviderCallError(
                "no model name detected on the local server; pass model= (e.g. 'pyaegean-grc-12b') "
                "or set $PYAEGEAN_LOCAL_MODEL"
            )
        return "server", resolved_url, resolved_model, None

    if resolved_gguf is None:
        resolved_gguf = local_mt_path(q_norm)
    return "llama_cpp", None, None, resolved_gguf


_EMPTY_RETRY_TEMPERATURE = 0.15


def _server_extra_body(*, retry: bool = False) -> dict[str, Any]:
    # llama-server / vLLM read chat_template_kwargs; Ollama reads reasoning_effort="none".
    return {
        "top_p": 0.95 if retry else 1.0,
        "top_k": 20 if retry else 1,
        "chat_template_kwargs": {"enable_thinking": False},
        "reasoning_effort": "none",
    }


def _join_translated_chunks(pieces: list[tuple[str, bool]]) -> str:
    out_parts: list[str] = []
    for idx, (txt, new_para) in enumerate(pieces):
        clean = txt.strip()
        if not clean:
            continue
        if not out_parts:
            out_parts.append(clean)
        elif new_para:
            out_parts.append("\n\n" + clean)
        else:
            out_parts.append(" " + clean)
    return "".join(out_parts)


def translate_local(
    text: str,
    *,
    register: str | None = None,
    style: str | None = "modern",
    include_notes: bool = False,
    grounded: bool = True,
    translation_memory: bool = False,
    chunk_chars: int = DEFAULT_CHUNK_CHARS,
    backend: Literal["auto", "server", "llama_cpp"] = "auto",
    model: str | None = None,
    base_url: str | None = None,
    quant: str = LOCAL_MT_DEFAULT_QUANT,
    gguf_path: str | pathlib.Path | None = None,
    max_tokens: int = 640,
    temperature: float = 0.0,
    n_gpu_layers: int = -1,
    n_ctx: int = 8192,
    timeout: float = 240.0,
    cache: ResponseCache | None = None,
) -> ExploratoryResult:
    """Translate Ancient Greek locally using the specialist GGUF model or a local LLM server.

    Automatically splits long multi-paragraph or multi-sentence passages cleanly
    at paragraph/sentence boundaries (``chunk_chars=900``; pass ``0`` to disable),
    builds morphosyntactic and lexical scaffolds per chunk from cached
    ``grc-joint-v4`` and cached lexica (with optional offline ``grc-embed-v1``
    translation-memory parallels via ``translation_memory=True``), defaults to
    ``style="modern"`` (or ``"traditional"`` for literary English), and optionally
    attaches deterministic plain-English Study Notes (``include_notes=True``).
    If a quantized GGUF emits an empty greedy response at ``temperature=0.0``,
    performs one automatic low-temperature retry (``0.15``) to recover output.
    Always returns an explicitly labeled ``ExploratoryResult`` with full provenance.
    """
    if backend not in ("auto", "server", "llama_cpp"):
        raise ValueError("backend must be 'auto', 'server', or 'llama_cpp'")
    if max_tokens <= 0:
        raise ValueError("max_tokens must be positive")
    if temperature < 0:
        raise ValueError("temperature must be non-negative")
    _normalize_quant(quant)
    norm_style = _normalize_style(style)

    chunks = chunk_greek_passage(text, max_chunk_chars=chunk_chars)
    built_chunks = [
        (
            *build_local_mt_prompt(
                chunk_text,
                register=register,
                style=norm_style,
                grounded=grounded,
                translation_memory=translation_memory,
            ),
            new_para,
        )
        for chunk_text, new_para in chunks
    ]

    resolved_backend, resolved_url, resolved_model, resolved_gguf = _resolve_local_backend(
        backend=backend,
        model=model,
        base_url=base_url,
        quant=quant,
        gguf_path=gguf_path,
    )

    all_ground_items: list[GroundingItem] = []
    all_lexica: set[str] = set()
    all_tm: list[dict[str, Any]] = []
    first_rt = dict(built_chunks[0][1])
    reg_resolved = str(first_rt.get("register", register or "classical"))
    translated_pieces: list[tuple[str, bool]] = []
    empty_retries = 0

    if resolved_backend == "server":
        assert resolved_model is not None
        client = LocalClient(
            model=resolved_model,
            base_url=resolved_url,
            temperature=temperature,
            extra_body=_server_extra_body(),
            timeout=timeout,
            cache=cache,
        )
        retry_client: LocalClient | None = None
        out_model = resolved_model
        for user_prompt, g_rt, g_items, new_para in built_chunks:
            all_ground_items.extend(g_items)
            all_lexica.update(g_rt.get("lexica") or ())
            all_tm.extend(g_rt.get("translation_memory") or ())
            resp = client.complete(
                user_prompt,
                system=LOCAL_MT_SYSTEM_PROMPT,
                max_tokens=max_tokens,
            )
            out_model = resp.model
            cleaned = _clean_local_output(resp.text)
            if not cleaned and temperature == 0.0:
                if retry_client is None:
                    retry_client = LocalClient(
                        model=resolved_model,
                        base_url=resolved_url,
                        temperature=_EMPTY_RETRY_TEMPERATURE,
                        extra_body=_server_extra_body(retry=True),
                        timeout=timeout,
                        cache=None,
                    )
                retry_resp = retry_client.complete(
                    user_prompt,
                    system=LOCAL_MT_SYSTEM_PROMPT,
                    max_tokens=max_tokens,
                )
                out_model = retry_resp.model
                cleaned = _clean_local_output(retry_resp.text)
                empty_retries += 1
            translated_pieces.append((cleaned, new_para))

        merged_rt = dict(first_rt)
        merged_rt["lexica"] = sorted(all_lexica)
        merged_rt["chunks"] = len(built_chunks)
        merged_rt["translation_memory"] = all_tm
        if empty_retries:
            merged_rt["empty_retries"] = empty_retries
        data_srv: dict[str, Any] = {
            "mode": "local_specialist",
            "backend": "server",
            "base_url": client.base_url,
            "register": reg_resolved,
            "style": norm_style,
            "grounded": merged_rt.get("mode") == "grounded",
            "chunks": len(built_chunks),
            "translation_memory_hits": len(all_tm),
        }
        if include_notes:
            data_srv["study_notes"] = build_plain_study_notes(text, register=reg_resolved)
        return ExploratoryResult(
            text=_join_translated_chunks(translated_pieces),
            kind="translate",
            provider="local",
            model=out_model,
            prompt_version=LOCAL_MT_PROMPT_VERSION,
            grounding=tuple(all_ground_items),
            exploratory=True,
            data=data_srv,
            grounding_runtime=merged_rt,
        )

    assert resolved_gguf is not None
    for user_prompt, g_rt, g_items, new_para in built_chunks:
        all_ground_items.extend(g_items)
        all_lexica.update(g_rt.get("lexica") or ())
        all_tm.extend(g_rt.get("translation_memory") or ())
        raw_out = _complete_llama_cpp(
            resolved_gguf,
            system=LOCAL_MT_SYSTEM_PROMPT,
            prompt=user_prompt,
            max_tokens=max_tokens,
            temperature=temperature,
            n_gpu_layers=n_gpu_layers,
            n_ctx=n_ctx,
        )
        cleaned = _clean_local_output(raw_out)
        if not cleaned and temperature == 0.0:
            raw_retry = _complete_llama_cpp(
                resolved_gguf,
                system=LOCAL_MT_SYSTEM_PROMPT,
                prompt=user_prompt,
                max_tokens=max_tokens,
                temperature=_EMPTY_RETRY_TEMPERATURE,
                n_gpu_layers=n_gpu_layers,
                n_ctx=n_ctx,
                top_p=0.95,
                top_k=20,
            )
            cleaned = _clean_local_output(raw_retry)
            empty_retries += 1
        translated_pieces.append((cleaned, new_para))

    merged_rt = dict(first_rt)
    merged_rt["lexica"] = sorted(all_lexica)
    merged_rt["chunks"] = len(built_chunks)
    merged_rt["translation_memory"] = all_tm
    if empty_retries:
        merged_rt["empty_retries"] = empty_retries
    data_cpp: dict[str, Any] = {
        "mode": "local_specialist",
        "backend": "llama_cpp",
        "gguf_path": str(resolved_gguf),
        "register": reg_resolved,
        "style": norm_style,
        "grounded": merged_rt.get("mode") == "grounded",
        "chunks": len(built_chunks),
        "translation_memory_hits": len(all_tm),
    }
    if include_notes:
        data_cpp["study_notes"] = build_plain_study_notes(text, register=reg_resolved)
    return ExploratoryResult(
        text=_join_translated_chunks(translated_pieces),
        kind="translate",
        provider="local-llama-cpp",
        model=resolved_gguf.name,
        prompt_version=LOCAL_MT_PROMPT_VERSION,
        grounding=tuple(all_ground_items),
        exploratory=True,
        data=data_cpp,
        grounding_runtime=merged_rt,
    )


def translate_local_stream(
    text: str,
    *,
    register: str | None = None,
    style: str | None = "modern",
    include_notes: bool = False,
    grounded: bool = True,
    translation_memory: bool = False,
    chunk_chars: int = DEFAULT_CHUNK_CHARS,
    backend: Literal["auto", "server", "llama_cpp"] = "auto",
    model: str | None = None,
    base_url: str | None = None,
    quant: str = LOCAL_MT_DEFAULT_QUANT,
    gguf_path: str | pathlib.Path | None = None,
    max_tokens: int = 640,
    temperature: float = 0.0,
    n_gpu_layers: int = -1,
    n_ctx: int = 8192,
    timeout: float = 240.0,
) -> Iterator[dict[str, Any]]:
    """Stream local Ancient Greek translation events incrementally.

    Yields structured event dictionaries:
    - ``{"event": "start", "chunks": N, "provider": ..., "model": ..., "register": ..., "grounded": ...}``
    - ``{"event": "chunk_start", "chunk": i, "total": N, "grounding_runtime": ...}``
    - ``{"event": "delta", "text": "...", "chunk": i}``
    - ``{"event": "done", "result": <ExploratoryResult.to_dict()>}``
    """
    if backend not in ("auto", "server", "llama_cpp"):
        raise ValueError("backend must be 'auto', 'server', or 'llama_cpp'")
    if max_tokens <= 0:
        raise ValueError("max_tokens must be positive")
    if temperature < 0:
        raise ValueError("temperature must be non-negative")
    _normalize_quant(quant)
    norm_style = _normalize_style(style)

    chunks = chunk_greek_passage(text, max_chunk_chars=chunk_chars)
    built_chunks = [
        (
            *build_local_mt_prompt(
                chunk_text,
                register=register,
                style=norm_style,
                grounded=grounded,
                translation_memory=translation_memory,
            ),
            new_para,
        )
        for chunk_text, new_para in chunks
    ]

    resolved_backend, resolved_url, resolved_model, resolved_gguf = _resolve_local_backend(
        backend=backend,
        model=model,
        base_url=base_url,
        quant=quant,
        gguf_path=gguf_path,
    )

    provider_name = "local" if resolved_backend == "server" else "local-llama-cpp"
    client: LocalClient | None = None
    retry_client: LocalClient | None = None
    if resolved_backend == "server":
        assert resolved_model is not None
        client = LocalClient(
            model=resolved_model,
            base_url=resolved_url,
            temperature=temperature,
            extra_body=_server_extra_body(),
            timeout=timeout,
        )
        model_label = resolved_model
    else:
        assert resolved_gguf is not None
        model_label = resolved_gguf.name

    first_rt = dict(built_chunks[0][1])
    reg_resolved = str(first_rt.get("register", register or "classical"))
    total_chunks = len(built_chunks)
    yield {
        "event": "start",
        "chunks": total_chunks,
        "provider": provider_name,
        "model": model_label,
        "register": reg_resolved,
        "style": norm_style,
        "include_notes": bool(include_notes),
        "grounded": first_rt.get("mode") == "grounded",
        "exploratory": True,
    }

    all_ground_items: list[GroundingItem] = []
    all_lexica: set[str] = set()
    all_tm: list[dict[str, Any]] = []
    translated_pieces: list[tuple[str, bool]] = []
    emitted_any = False
    empty_retries = 0

    for idx, (user_prompt, g_rt, g_items, new_para) in enumerate(built_chunks, start=1):
        all_ground_items.extend(g_items)
        all_lexica.update(g_rt.get("lexica") or ())
        all_tm.extend(g_rt.get("translation_memory") or ())
        yield {
            "event": "chunk_start",
            "chunk": idx,
            "total": total_chunks,
            "grounding_runtime": g_rt,
        }
        if emitted_any:
            sep = "\n\n" if new_para else " "
            yield {"event": "delta", "text": sep, "chunk": idx}

        cleaner = _StreamCleaner()
        chunk_buf: list[str] = []
        if client is not None:
            raw_iter = client.stream_complete(
                user_prompt,
                system=LOCAL_MT_SYSTEM_PROMPT,
                max_tokens=max_tokens,
            )
        else:
            assert resolved_gguf is not None
            raw_iter = _stream_llama_cpp(
                resolved_gguf,
                system=LOCAL_MT_SYSTEM_PROMPT,
                prompt=user_prompt,
                max_tokens=max_tokens,
                temperature=temperature,
                n_gpu_layers=n_gpu_layers,
                n_ctx=n_ctx,
            )

        for raw_piece in raw_iter:
            clean_piece = cleaner.feed(raw_piece)
            if clean_piece:
                emitted_any = True
                chunk_buf.append(clean_piece)
                yield {"event": "delta", "text": clean_piece, "chunk": idx}
        tail = cleaner.flush()
        if tail:
            emitted_any = True
            chunk_buf.append(tail)
            yield {"event": "delta", "text": tail, "chunk": idx}

        chunk_text_out = "".join(chunk_buf).strip()
        if not chunk_text_out and temperature == 0.0:
            retry_cleaner = _StreamCleaner()
            retry_buf: list[str] = []
            if client is not None:
                assert resolved_model is not None
                if retry_client is None:
                    retry_client = LocalClient(
                        model=resolved_model,
                        base_url=resolved_url,
                        temperature=_EMPTY_RETRY_TEMPERATURE,
                        extra_body=_server_extra_body(retry=True),
                        timeout=timeout,
                    )
                retry_iter = retry_client.stream_complete(
                    user_prompt,
                    system=LOCAL_MT_SYSTEM_PROMPT,
                    max_tokens=max_tokens,
                )
            else:
                assert resolved_gguf is not None
                retry_iter = _stream_llama_cpp(
                    resolved_gguf,
                    system=LOCAL_MT_SYSTEM_PROMPT,
                    prompt=user_prompt,
                    max_tokens=max_tokens,
                    temperature=_EMPTY_RETRY_TEMPERATURE,
                    n_gpu_layers=n_gpu_layers,
                    n_ctx=n_ctx,
                    top_p=0.95,
                    top_k=20,
                )
            for raw_piece in retry_iter:
                clean_piece = retry_cleaner.feed(raw_piece)
                if clean_piece:
                    emitted_any = True
                    retry_buf.append(clean_piece)
                    yield {"event": "delta", "text": clean_piece, "chunk": idx}
            retry_tail = retry_cleaner.flush()
            if retry_tail:
                emitted_any = True
                retry_buf.append(retry_tail)
                yield {"event": "delta", "text": retry_tail, "chunk": idx}
            chunk_text_out = "".join(retry_buf).strip()
            empty_retries += 1

        translated_pieces.append((chunk_text_out, new_para))

    merged_rt = dict(first_rt)
    merged_rt["lexica"] = sorted(all_lexica)
    merged_rt["chunks"] = total_chunks
    merged_rt["translation_memory"] = all_tm
    if empty_retries:
        merged_rt["empty_retries"] = empty_retries
    data_payload: dict[str, Any] = {
        "mode": "local_specialist",
        "backend": resolved_backend,
        "register": reg_resolved,
        "style": norm_style,
        "grounded": merged_rt.get("mode") == "grounded",
        "chunks": total_chunks,
        "translation_memory_hits": len(all_tm),
    }
    if client is not None:
        data_payload["base_url"] = client.base_url
    elif resolved_gguf is not None:
        data_payload["gguf_path"] = str(resolved_gguf)
    if include_notes:
        data_payload["study_notes"] = build_plain_study_notes(text, register=reg_resolved)

    final_res = ExploratoryResult(
        text=_join_translated_chunks(translated_pieces),
        kind="translate",
        provider=provider_name,
        model=model_label,
        prompt_version=LOCAL_MT_PROMPT_VERSION,
        grounding=tuple(all_ground_items),
        exploratory=True,
        data=data_payload,
        grounding_runtime=merged_rt,
    )
    yield {"event": "done", "result": final_res.to_dict()}


__all__ = [
    "DEFAULT_CHUNK_CHARS",
    "LOCAL_MT_DEFAULT_QUANT",
    "LOCAL_MT_FRIENDLY_REGISTERS",
    "LOCAL_MT_MODELS",
    "LOCAL_MT_PROMPT_VERSION",
    "LOCAL_MT_REGISTERS",
    "LOCAL_MT_REPO",
    "LOCAL_MT_STYLES",
    "LOCAL_MT_SYSTEM_PROMPT",
    "LocalMTModelSpec",
    "TranslationMemoryMatch",
    "build_local_mt_prompt",
    "build_plain_study_notes",
    "chunk_greek_passage",
    "download_local_mt_model",
    "local_mt_models",
    "local_mt_path",
    "local_mt_status",
    "probe_local_servers",
    "register_ollama_model",
    "render_ollama_modelfile",
    "retrieve_translation_memory",
    "translate_local",
    "translate_local_stream",
]
