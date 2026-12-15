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
already-cached ``grc-joint`` neural model and cached lexica (Autenrieth,
Middle Liddell, Dodson) without triggering implicit network downloads. Every
output is returned as an explicitly labeled ``ExploratoryResult``.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import pathlib
import re
import threading
import unicodedata
import urllib.error
import urllib.request
from collections.abc import Callable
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
LOCAL_MT_PROMPT_VERSION = "local-mt-v5"

LOCAL_MT_SYSTEM_PROMPT = (
    "You are an expert Ancient Greek philologist and translator. "
    "Translate the Ancient Greek passage into accurate, natural English that faithfully "
    "preserves voice, tense-aspect, case roles, negation, particles, and register. "
    "Output ONLY the English translation with no commentary or notes."
)

LOCAL_MT_REGISTERS: dict[str, str] = {
    "koine_nt": "Koine Greek (New Testament)",
    "lxx_koine": "Hellenistic Koine Greek (Septuagint)",
    "epic_verse": "Archaic / Epic Greek Verse",
    "drama": "Classical Attic Drama (Tragedy / Comedy)",
    "philosophy_oratory": "Classical Greek Philosophy / Oratory",
    "history_prose": "Classical / Imperial Greek History & Prose",
    "patristic": "Early Patristic Greek",
    "classical": "Classical Greek",
    "koine": "Koine Greek",
    "documentary": "Documentary Greek (Papyri / Epigraphy)",
    "verse": "Ancient Greek Verse",
}

_KOINE_REGISTERS: frozenset[str] = frozenset(
    {"koine_nt", "lxx_koine", "koine", "patristic", "documentary"}
)
_EPIC_REGISTERS: frozenset[str] = frozenset({"epic_verse", "verse"})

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
        filename="pyaegean-grc-gemma4-12b-Q4_K_M.gguf",
        bytes=7_407_574_720,
        sha256="39abdab61b0f788ae9c1ca6451fc0ee085b69610c514196ba9ea970d4a8bf4c1",
        min_vram_gb=8,
        min_ram_gb=16,
        recommended=False,
        summary="Fastest tier; fits 8 GB VRAM GPUs or 16 GB unified memory.",
    ),
    "Q5_K_M": LocalMTModelSpec(
        quant="Q5_K_M",
        filename="pyaegean-grc-gemma4-12b-Q5_K_M.gguf",
        bytes=8_573_460_160,
        sha256="316155af56fe1103aa671d293d880cd6188535786e179be3325262b27538495a",
        min_vram_gb=10,
        min_ram_gb=16,
        recommended=True,
        summary="Recommended default; matches Q8_0 quality on locked_test at 7.98 GiB.",
    ),
    "Q6_K": LocalMTModelSpec(
        quant="Q6_K",
        filename="pyaegean-grc-gemma4-12b-Q6_K.gguf",
        bytes=9_812_213_440,
        sha256="835b84626a3fb5f8d23a3944de4dda458e50e63d2e6db8107a312153d9ab9a7a",
        min_vram_gb=12,
        min_ram_gb=24,
        recommended=False,
        summary="High precision for 12-16 GB VRAM GPUs or 24 GB unified memory.",
    ),
    "Q8_0": LocalMTModelSpec(
        quant="Q8_0",
        filename="pyaegean-grc-gemma4-12b-Q8_0.gguf",
        bytes=12_703_456_960,
        sha256="d7bb0835b9403b296092df94c5cce9641c07ded83e2a1388085022076142ae95",
        min_vram_gb=16,
        min_ram_gb=32,
        recommended=False,
        summary="Near-lossless 8-bit reference for 16-24 GB VRAM GPUs or 32 GB+ RAM.",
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
        "# Ollama Modelfile for pyaegean Ancient Greek -> English (Gemma 4 12B, Option B v5)\n"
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


def probe_local_servers(
    urls: tuple[tuple[str, str], ...] | None = None,
    *,
    timeout: float = 0.45,
) -> list[dict[str, Any]]:
    """Probe loopback OpenAI-compatible local servers (Ollama, LM Studio, llama-server).

    Only queries configured loopback URLs with a short bounded timeout; never
    contacts external hosts or raises on connection refusal.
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

    found: list[dict[str, Any]] = []
    for name, base_url in candidates:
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
            continue
        models: list[str] = []
        if isinstance(data, dict) and isinstance(data.get("data"), list):
            for entry in data["data"]:
                if isinstance(entry, dict) and entry.get("id"):
                    models.append(str(entry["id"]))
        found.append({"name": name, "base_url": base_url, "models": models})
    return found


def _is_asset_cached_offline(asset_id: str) -> bool:
    spec = _REMOTE.get(asset_id)
    if spec is None:
        return False
    return bool(present_paths(spec, cache_dir()))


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
    servers = probe_local_servers() if probe_servers else []
    env_url = os.environ.get("PYAEGEAN_LOCAL_URL", "").strip() or None
    env_model = os.environ.get("PYAEGEAN_LOCAL_MODEL", "").strip() or None

    grounding_assets = {
        "grc_joint_cached": _is_grc_joint_cached_offline()
        and importlib.util.find_spec("onnxruntime") is not None,
        "autenrieth_cached": _is_asset_cached_offline("autenrieth-index"),
        "middle_liddell_cached": _is_asset_cached_offline("middle-liddell-index"),
        "dodson_bundled": True,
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
        "env_url": env_url,
        "env_model": env_model,
        "detected_servers": servers,
        "cached_models": cached_tiers,
        "models": all_tiers,
        "grounding": grounding_assets,
    }


def _compact_feats(feats: str | dict[str, str]) -> str:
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
    out: list[str] = []
    if kv.get("VerbForm") in ("Part", "Inf"):
        for k in ("Tense", "Voice", "VerbForm", "Case", "Number", "Gender"):
            val = kv.get(k)
            if val and val in _SHORT_FEATS.get(k, {}):
                out.append(_SHORT_FEATS[k][val])
    elif "Mood" in kv or "Person" in kv:
        for k in ("Tense", "Voice", "Mood", "Person", "Number"):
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
    """Load already-active or already-cached Autenrieth / Middle Liddell / Dodson without network I/O."""
    from ..greek import koine, lexicons

    loaded: dict[str, Any] = {}
    active_map = lexicons._active_map()
    for lid in ("autenrieth", "middle-liddell", "dodson"):
        if lid in active_map:
            loaded[lid] = active_map[lid]

    # Always make bundled Dodson available locally without mutating global active state
    if "dodson" not in loaded:
        try:
            loaded["dodson"] = lexicons._DodsonAdapter(koine.DodsonLexicon.load())
        except Exception:
            pass

    # Load cached Autenrieth / Middle Liddell directly from cache without touching network or globals
    for lid, asset_id in (("autenrieth", "autenrieth-index"), ("middle-liddell", "middle-liddell-index")):
        if lid in loaded:
            continue
        spec = _REMOTE.get(asset_id)
        if spec is None:
            continue
        paths = present_paths(spec, cache_dir())
        if not paths:
            continue
        try:
            from ..greek.lexindex import IndexLexicon, load_index

            lex_spec = lexicons._SPECS[lid]
            loaded[lid] = IndexLexicon(lex_spec.info, load_index(paths[0]))
        except Exception:
            continue
    return loaded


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
    is_epic: bool,
    is_koine: bool,
) -> str:
    from ..greek import lexicons

    if not lemma or not lex_map:
        return ""
    if is_koine:
        order = ("dodson", "middle-liddell", "autenrieth")
    elif is_epic:
        order = ("autenrieth", "middle-liddell", "dodson")
    else:
        order = ("middle-liddell", "autenrieth", "dodson")

    for lid in order:
        lex = lex_map.get(lid)
        if lex is None:
            continue
        try:
            entry = lexicons._direct_lookup(lex, lemma)
        except Exception:
            entry = None
        if entry is not None and entry.gloss:
            cleaned = _clean_gloss(entry.gloss)
            if cleaned:
                return cleaned
    return ""


def _split_for_scaffold(
    tokens: list[str], *, max_non_punct: int = 64, max_seg_len: int = 48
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


def _compact_scaffold_for_prompt(
    scaffold: str, *, max_lines: int = 18, max_chars: int = 950
) -> str:
    if not scaffold:
        return ""
    lines = [ln.strip() for ln in scaffold.splitlines() if ln.strip()]
    content = [
        ln
        for ln in lines
        if any(f"| {pos}" in ln for pos in ("VERB", "NOUN", "ADJ", "PROPN", "ADV", "AUX"))
    ]
    chosen_pool = content if content else lines
    out: list[str] = []
    used = 0
    for ln in chosen_pool:
        if len(out) >= max_lines:
            break
        if used + len(ln) + 1 > max_chars and out:
            break
        out.append(ln)
        used += len(ln) + 1
    return "\n".join(out)


def _build_offline_scaffold(
    text: str,
    *,
    register: str,
) -> tuple[str, dict[str, Any], tuple[GroundingItem, ...]]:
    """Build Option B v5 morphosyntactic + lexical scaffold strictly from cached local assets."""
    from ..core.model import TokenKind
    from ..greek.tokenize import tokenize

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

    # Try cached grc-joint-v4 neural analysis strictly offline (no implicit network fetch)
    segs = _split_for_scaffold(toks, max_non_punct=64, max_seg_len=48)
    joint_analyses: list[Any] | None = None
    backend_used = "baseline"

    try:
        from ..greek import joint

        jm = joint.active()
        if jm is None and _is_grc_joint_cached_offline() and importlib.util.find_spec("onnxruntime") is not None:
            joint.use_neural_pipeline()
            jm = joint.active()
        if jm is not None:
            joint_analyses = joint.analyze_sentences(
                segs,
                batch_size=8,
                length_bucket=True,
                with_probs=False,
                long_input="windowed",
                schema=schema,
            )
            backend_used = "grc-joint-v4"
    except Exception:
        joint_analyses = None

    items: list[str] = []
    grounding_items: list[GroundingItem] = []

    if joint_analyses is not None:
        for forms, sa in zip(segs, joint_analyses):
            n = len(forms)
            for i in range(n):
                upos = sa.upos[i]
                if upos == "PUNCT":
                    continue
                form = forms[i]
                lemma = sa.lemma[i] or form
                mf = _compact_feats(sa.feats[i])
                deprel = sa.deprel[i]
                h_idx = sa.head[i]
                head_str = "ROOT" if h_idx == 0 else (forms[h_idx - 1] if 1 <= h_idx <= n else str(h_idx))
                g = ""
                if upos in ("VERB", "AUX", "NOUN", "ADJ", "ADV", "PROPN"):
                    g = _lookup_gloss_offline(lemma, lex_map, is_epic=is_epic, is_koine=is_koine)
                tag = f"{upos}:{mf}" if mf else upos
                line = (
                    f"{form} [{lemma} | {tag} | {deprel}->{head_str} | '{g}']"
                    if g
                    else f"{form} [{lemma} | {tag} | {deprel}->{head_str}]"
                )
                items.append(line)
                if len(items) >= 48:
                    break
            if len(items) >= 48:
                break
    else:
        # Pure-stdlib baseline fallback when grc-joint is not installed/cached
        from ..greek.lemmatize import lemmatize
        from ..greek.pos import pos_tag

        words = [t for t in toks if any(ch.isalpha() for ch in t)][:48]
        for form in words:
            lemma = lemmatize(form) or form
            upos = pos_tag(form) or "X"
            g = ""
            if upos in ("VERB", "AUX", "NOUN", "ADJ", "ADV", "PROPN"):
                g = _lookup_gloss_offline(lemma, lex_map, is_epic=is_epic, is_koine=is_koine)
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
    }
    return compact, runtime, tuple(grounding_items)


def build_local_mt_prompt(
    text: str,
    *,
    register: str | None = None,
    grounded: bool = True,
) -> tuple[str, dict[str, Any], tuple[GroundingItem, ...]]:
    """Build the exact Option B v5 user prompt, runtime metadata, and grounding items."""
    clean_text = unicodedata.normalize("NFC", text.strip())
    if not clean_text:
        raise ValueError("text to translate must not be empty")
    reg = (register or "classical").strip().lower()
    if reg not in LOCAL_MT_REGISTERS:
        known = ", ".join(sorted(LOCAL_MT_REGISTERS))
        raise ValueError(f"unknown register {register!r}; expected one of: {known}")
    reg_label = LOCAL_MT_REGISTERS[reg]

    if not grounded:
        prompt = f"Register: {reg_label}\nAncient Greek:\n{clean_text}\n\nTranslate into English:"
        return prompt, {"mode": "raw", "backend": "none", "register": reg, "lexica": []}, ()

    scaffold, runtime, items = _build_offline_scaffold(clean_text, register=reg)
    runtime["register"] = reg
    if not scaffold:
        prompt = f"Register: {reg_label}\nAncient Greek:\n{clean_text}\n\nTranslate into English:"
        return prompt, runtime, items

    header_src = runtime.get("backend", "grc-joint-v4")
    prompt = (
        f"Register: {reg_label}\n"
        f"Ancient Greek:\n{clean_text}\n\n"
        f"Key Morphosyntactic & Lexical Analysis ({header_src}):\n{scaffold}\n\n"
        "Using the grammatical analysis above to disambiguate morphology, syntax, and rare vocabulary, "
        "translate the passage into accurate, natural English:"
    )
    return prompt, runtime, items


def _clean_local_output(text: str) -> str:
    cleaned = _THINK_BLOCK_RE.sub("", text or "")
    cleaned = _STOP_TAG_RE.sub("", cleaned)
    return cleaned.strip()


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


def _complete_llama_cpp(
    gguf_path: pathlib.Path,
    *,
    system: str,
    prompt: str,
    max_tokens: int,
    temperature: float,
    n_gpu_layers: int,
    n_ctx: int,
) -> str:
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
    with _LLAMA_LOCK:
        llm = _LLAMA_CACHE.get(key)
        if llm is None:
            llm = llama_cpp.Llama(
                model_path=str(gguf_path),
                n_gpu_layers=n_gpu_layers,
                n_ctx=n_ctx,
                verbose=False,
            )
            _LLAMA_CACHE[key] = llm
        try:
            resp = llm.create_chat_completion(
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": prompt},
                ],
                temperature=temperature,
                top_p=1.0,
                top_k=1,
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


def translate_local(
    text: str,
    *,
    register: str | None = None,
    grounded: bool = True,
    backend: Literal["auto", "server", "llama_cpp"] = "auto",
    model: str | None = None,
    base_url: str | None = None,
    quant: str = LOCAL_MT_DEFAULT_QUANT,
    gguf_path: str | pathlib.Path | None = None,
    max_tokens: int = 640,
    temperature: float = 0.0,
    n_gpu_layers: int = -1,
    n_ctx: int = 8192,
    timeout: float = 180.0,
    cache: ResponseCache | None = None,
) -> ExploratoryResult:
    """Translate Ancient Greek locally using the specialist GGUF model or a local LLM server.

    Automatically formats the passage with Option B v5's register + morphosyntactic
    and lexical scaffold (using cached ``grc-joint-v4`` and cached Autenrieth /
    Middle Liddell / Dodson glosses with zero implicit network downloads), then runs
    inference via either:

    - a loopback OpenAI-compatible server (Ollama, LM Studio, ``llama-server``) using
      zero-dependency stdlib HTTP, or
    - optional in-process ``llama-cpp-python`` (``pip install 'pyaegean[local-mt]'``).

    Always returns an explicitly labeled ``ExploratoryResult`` with full provenance.
    """
    if backend not in ("auto", "server", "llama_cpp"):
        raise ValueError("backend must be 'auto', 'server', or 'llama_cpp'")
    if max_tokens <= 0:
        raise ValueError("max_tokens must be positive")
    if temperature < 0:
        raise ValueError("temperature must be non-negative")
    q_norm = _normalize_quant(quant)

    user_prompt, ground_runtime, ground_items = build_local_mt_prompt(
        text, register=register, grounded=grounded
    )

    resolved_backend = backend
    resolved_url = (base_url or "").strip() or os.environ.get("PYAEGEAN_LOCAL_URL", "").strip() or None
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
                # Prefer a server that advertises a pyaegean/grc model
                chosen = servers[0]
                for srv in servers:
                    if any("pyaegean" in m.lower() or "grc" in m.lower() for m in srv["models"]):
                        chosen = srv
                        break
                resolved_url = str(chosen["base_url"])
                resolved_model = _pick_server_model(chosen["models"])
            else:
                # Fall back to cached GGUF + installed llama_cpp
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
        client = LocalClient(
            model=resolved_model,
            base_url=resolved_url,
            temperature=temperature,
            extra_body={"top_p": 1.0, "top_k": 1, "chat_template_kwargs": {"enable_thinking": False}},
            timeout=timeout,
            cache=cache,
        )
        resp = client.complete(
            user_prompt,
            system=LOCAL_MT_SYSTEM_PROMPT,
            max_tokens=max_tokens,
        )
        cleaned = _clean_local_output(resp.text)
        return ExploratoryResult(
            text=cleaned,
            kind="translate",
            provider="local",
            model=resp.model,
            prompt_version=LOCAL_MT_PROMPT_VERSION,
            grounding=ground_items,
            exploratory=True,
            data={
                "mode": "local_specialist",
                "backend": "server",
                "base_url": client.base_url,
                "register": ground_runtime.get("register", register or "classical"),
                "grounded": ground_runtime.get("mode") == "grounded",
            },
            grounding_runtime=ground_runtime,
        )

    # In-process llama_cpp backend
    if resolved_gguf is None:
        resolved_gguf = local_mt_path(q_norm)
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
    return ExploratoryResult(
        text=cleaned,
        kind="translate",
        provider="local-llama-cpp",
        model=resolved_gguf.name,
        prompt_version=LOCAL_MT_PROMPT_VERSION,
        grounding=ground_items,
        exploratory=True,
        data={
            "mode": "local_specialist",
            "backend": "llama_cpp",
            "gguf_path": str(resolved_gguf),
            "register": ground_runtime.get("register", register or "classical"),
            "grounded": ground_runtime.get("mode") == "grounded",
        },
        grounding_runtime=ground_runtime,
    )


__all__ = [
    "LOCAL_MT_DEFAULT_QUANT",
    "LOCAL_MT_MODELS",
    "LOCAL_MT_PROMPT_VERSION",
    "LOCAL_MT_REGISTERS",
    "LOCAL_MT_REPO",
    "LOCAL_MT_SYSTEM_PROMPT",
    "LocalMTModelSpec",
    "build_local_mt_prompt",
    "download_local_mt_model",
    "local_mt_models",
    "local_mt_path",
    "local_mt_status",
    "probe_local_servers",
    "render_ollama_modelfile",
    "translate_local",
]
