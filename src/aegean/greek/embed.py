"""Ancient Greek dense semantic embeddings, compact vector search, and intertextuality.

Serves the opt-in ``[neural]`` ``grc-embed-v1`` encoder (torch-free int8 ONNX,
``~110 MiB`` download) for:

- **Dense Greek & cross-lingual EN->GRC embeddings** (:func:`embed_texts`,
  :func:`embed_text`, :func:`semantic_similarity`) with Matryoshka dimensions
  ``(128, 256, 384, 768)`` (``256d`` retains >99% of ``768d`` retrieval quality
  at 3x smaller vector storage).
- **Compact atomic semantic sidecar indexes** (:func:`build_semantic_index`,
  :func:`semantic_index_status`, :func:`clear_semantic_cache`) stored under
  ``PYAEGEAN_CACHE/embed/`` as ``float16`` L2-normalized chunks inside one
  atomically-swapped SQLite file, automatically invalidated on source or model
  changes.
- **Dense & hybrid semantic search** (:func:`semantic_search`, :func:`fuse_rrf`)
  powering ``aegean.search.search_text(..., mode="semantic" | "hybrid")`` across
  any bundled, hosted, or local corpus without requiring FAISS or external vector
  databases.
- **Intertextuality & parallel passage retrieval** (:func:`find_parallels`,
  :func:`highlight_greek_overlap`) pairing dense cosine similarity with Greek
  content-stem overlap and word-level diff highlights to distinguish verbal
  quotations from thematic paraphrases.

Zero heavy third-party dependencies are imported at module load time (``numpy``,
``onnxruntime``, ``tokenizers``, and ``sqlite3`` load lazily on use), keeping
``import aegean`` instant and Pyodide-safe.
"""

from __future__ import annotations

import functools
import hashlib
import importlib.util
import json
import os
import re
import tempfile
import threading
import unicodedata
from collections import OrderedDict
from collections.abc import Callable, Collection, Iterable, Sequence
from contextlib import nullcontext
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from ..core.corpus import Corpus
    from ..search import SearchHit

from . import _ort

__all__ = [
    "DEFAULT_EMBED_DIM",
    "DEFAULT_INDEX_DIM",
    "DEFAULT_MAX_LENGTH",
    "EMBED_DATASET",
    "MATRYOSHKA_DIMS",
    "EmbedBundleError",
    "EmbedManifest",
    "EmbedderNotLoadedError",
    "GreekEmbedder",
    "ParallelHit",
    "SemanticHit",
    "SemanticIndexStatus",
    "build_semantic_index",
    "clear_semantic_cache",
    "disable_embedder",
    "embed_backend_info",
    "embed_text",
    "embed_texts",
    "find_parallels",
    "fuse_rrf",
    "get_embedder",
    "highlight_greek_overlap",
    "semantic_index_path",
    "semantic_index_status",
    "semantic_search",
    "semantic_similarity",
    "use_embedder",
]

EMBED_DATASET: str = "grc-embed"
MATRYOSHKA_DIMS: tuple[int, ...] = (128, 256, 384, 768)
DEFAULT_EMBED_DIM: int = 768
DEFAULT_INDEX_DIM: int = 256
DEFAULT_MAX_LENGTH: int = 512
_DEFAULT_INDEX_MAX_LENGTH: int = 256
_INDEX_SCHEMA_VERSION: str = "1"
_MANIFEST_FORMAT: str = "pyaegean-grc-embed-manifest/1"
_VECTOR_CHUNK_ROWS: int = 4096
_ENV_EMBED_DIR: str = "PYAEGEAN_GRC_EMBED_DIR"

_WORD_SPLIT_RE = re.compile(r"([^\W_]+|\s+|[^\w\s]+)", re.UNICODE)
_GREEK_LETTER_RE = re.compile(r"[\u0370-\u03ff\u1f00-\u1fff]")

# High-frequency Ancient / Koine Greek function words excluded from content-stem overlap.
_GREEK_STOPWORDS: frozenset[str] = frozenset(
    {
        "ο", "η", "το", "οι", "αι", "τα", "του", "τησ", "των", "τω", "τη", "τοισ", "ταισ",
        "τον", "την", "τουσ", "τασ", "και", "δε", "τε", "γαρ", "ουν", "αλλα", "αλλ", "μεν",
        "οτι", "ωσ", "ει", "εαν", "αν", "ινα", "οπωσ", "ου", "ουκ", "ουχ", "ουχι", "μη",
        "μηδε", "ουδε", "ουτε", "μητε", "εν", "εισ", "εκ", "εξ", "επι", "επ", "εφ", "προσ",
        "απο", "απ", "αφ", "δια", "δι", "κατα", "κατ", "καθ", "μετα", "μετ", "μεθ", "παρα",
        "παρ", "περι", "υπο", "υπ", "υφ", "υπερ", "συν", "αντι", "προ", "ανα", "αυτοσ",
        "αυτου", "αυτω", "αυτον", "αυτη", "αυτησ", "αυτην", "αυτο", "αυτοι", "αυτων",
        "αυτοισ", "αυτουσ", "αυτα", "ουτοσ", "τουτου", "τουτω", "τουτον", "αυται", "ταυτα",
        "ταυτησ", "ταυτην", "εκεινοσ", "εκεινου", "εκεινω", "εκεινον", "εκεινη", "εκεινο",
        "οσ", "ον", "ων", "οισ", "ουσ", "α", "ησ", "ην", "τισ", "τι", "τινοσ", "τινι",
        "τινα", "τινεσ", "τινων", "εγω", "μου", "μοι", "με", "εμου", "εμοι", "εμε", "ημεισ",
        "ημων", "ημιν", "ημασ", "συ", "σου", "σοι", "σε", "υμεισ", "υμων", "υμιν", "υμασ",
        "ειμι", "εστι", "εστιν", "εισι", "εισιν", "ην", "ησαν", "εσται", "ειναι", "ων",
        "ουσα", "ον", "οντοσ", "γε", "δη", "τοι", "νυν", "ουν", "αρα", "που", "πωσ", "οταν",
    }
)


class EmbedderNotLoadedError(RuntimeError):
    """Raised when semantic embedding requires the ``[neural]`` extra or an unloaded embedder."""


class EmbedBundleError(RuntimeError):
    """Raised when a ``grc-embed`` ONNX model bundle fails manifest or SHA-256 verification."""


@dataclass(frozen=True, slots=True)
class EmbedManifest:
    """Validated metadata and cryptographic hashes for a ``grc-embed`` ONNX bundle."""

    format: str
    model_id: str
    quant_mode: str
    pooling: str
    embedding_dim: int
    matryoshka_dims: tuple[int, ...]
    max_length: int
    onnx_sha256: str
    tokenizer_sha256: str
    manifest_sha256: str
    bundle_dir: Path

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["bundle_dir"] = str(self.bundle_dir)
        return d

    @classmethod
    def load(cls, model_dir: Path, *, verify_sha256: bool = True) -> "EmbedManifest":
        """Load and validate ``manifest.json`` and its ``model.onnx`` / ``tokenizer.json`` files."""
        manifest_path = model_dir / "manifest.json"
        if not manifest_path.is_file():
            raise EmbedBundleError(
                f"missing manifest.json in {model_dir}; re-fetch with `aegean library remove {EMBED_DATASET}` "
                f"and `aegean library install {EMBED_DATASET}`."
            )
        try:
            raw = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise EmbedBundleError(f"could not parse {manifest_path}: {exc}") from exc
        if not isinstance(raw, dict):
            raise EmbedBundleError(f"manifest.json in {model_dir} must be a JSON object")

        fmt = str(raw.get("format") or "")
        if fmt != _MANIFEST_FORMAT:
            raise EmbedBundleError(
                f"unsupported grc-embed manifest format {fmt!r}; expected {_MANIFEST_FORMAT!r}"
            )
        model_id = str(raw.get("model_id") or "").strip()
        if not model_id:
            raise EmbedBundleError("manifest.json is missing a non-empty 'model_id'")
        embedding_dim = int(raw.get("embedding_dim") or 0)
        max_length = int(raw.get("max_length") or 0)
        if embedding_dim <= 0 or max_length <= 0:
            raise EmbedBundleError(
                f"manifest.json has invalid dimensions: embedding_dim={embedding_dim}, max_length={max_length}"
            )
        raw_mdims = raw.get("matryoshka_dims")
        if isinstance(raw_mdims, list) and raw_mdims:
            mdims = tuple(int(x) for x in raw_mdims)
        else:
            mdims = (embedding_dim,)
        onnx_sha = str(raw.get("onnx_sha256") or "").strip().lower()
        tok_sha = str(raw.get("tokenizer_sha256") or "").strip().lower()
        man_sha = str(raw.get("manifest_sha256") or "").strip().lower()

        model_path = model_dir / "model.onnx"
        tok_path = model_dir / "tokenizer.json"
        if not model_path.is_file():
            raise EmbedBundleError(f"missing model.onnx in {model_dir}")
        if not tok_path.is_file():
            raise EmbedBundleError(f"missing tokenizer.json in {model_dir}")

        if verify_sha256:
            if onnx_sha:
                got_onnx = _sha256_file(model_path)
                if got_onnx != onnx_sha:
                    raise EmbedBundleError(
                        f"model.onnx SHA-256 mismatch in {model_dir}: expected {onnx_sha}, got {got_onnx}. "
                        f"Run `aegean library remove {EMBED_DATASET}` and re-fetch."
                    )
            if tok_sha:
                got_tok = _sha256_file(tok_path)
                if got_tok != tok_sha:
                    raise EmbedBundleError(
                        f"tokenizer.json SHA-256 mismatch in {model_dir}: expected {tok_sha}, got {got_tok}. "
                        f"Run `aegean library remove {EMBED_DATASET}` and re-fetch."
                    )

        return cls(
            format=fmt,
            model_id=model_id,
            quant_mode=str(raw.get("quant_mode") or ""),
            pooling=str(raw.get("pooling") or "mean_l2"),
            embedding_dim=embedding_dim,
            matryoshka_dims=mdims,
            max_length=max_length,
            onnx_sha256=onnx_sha,
            tokenizer_sha256=tok_sha,
            manifest_sha256=man_sha,
            bundle_dir=model_dir,
        )


@dataclass(frozen=True, slots=True)
class SemanticHit:
    """One ranked semantic or hybrid passage match."""

    source: str
    doc_id: str
    ref: str
    snippet: str
    text: str
    score: float
    mode: str = "semantic"
    semantic_score: float | None = None
    lexical_score: float | None = None
    shared_stems: tuple[str, ...] = ()
    meta: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class ParallelHit:
    """One intertextual parallel passage match with Greek stem-overlap diff highlights."""

    source: str
    doc_id: str
    ref: str
    text: str
    snippet: str
    similarity: float
    shared_stems: tuple[str, ...] = ()
    query_highlights: tuple[dict[str, Any], ...] = ()
    target_highlights: tuple[dict[str, Any], ...] = ()
    lexical_overlap: float = 0.0
    meta: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class SemanticIndexStatus:
    """On-disk status of a compact semantic vector sidecar index."""

    target: str
    index_path: str
    ready: bool
    rows: int = 0
    dim: int = DEFAULT_INDEX_DIM
    model_id: str = ""
    onnx_sha256: str = ""
    bytes: int = 0
    stale: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _fold_greek_local(text: str) -> str:
    """Lowercase and strip Unicode combining marks; fold final sigma ``ς -> σ``."""
    nfd = unicodedata.normalize("NFD", text)
    stripped = "".join(ch for ch in nfd if unicodedata.category(ch) != "Mn")
    return stripped.lower().replace("ς", "σ")


@functools.lru_cache(maxsize=8192)
def _greek_content_stem(raw_word: str) -> str:
    """Compute a normalized Greek content stem for intertextual overlap highlighting."""
    folded = _fold_greek_local(raw_word)
    if not folded or len(folded) < 2 or folded in _GREEK_STOPWORDS:
        return ""
    if not _GREEK_LETTER_RE.search(folded):
        # For Latin/English tokens keep lowercase words >= 4 chars
        return folded if len(folded) >= 4 else ""
    try:
        from .lemmatize import lemmatize

        lem = _fold_greek_local(lemmatize(raw_word))
        if lem and lem not in _GREEK_STOPWORDS and len(lem) >= 2:
            return lem[:6] if len(lem) > 6 else lem
    except Exception:
        pass
    return folded[:5] if len(folded) > 5 else folded


def highlight_greek_overlap(
    query_text: str,
    target_text: str,
) -> tuple[tuple[str, ...], float, tuple[dict[str, Any], ...], tuple[dict[str, Any], ...]]:
    """Compare two Greek passages by content stems and produce word-level diff highlights.

    Returns ``(shared_stems, jaccard_overlap, query_highlights, target_highlights)`` where
    each highlight entry is ``{"text": str, "shared": bool, "stem": str}``.
    """

    def _tokenize_with_stems(text: str) -> tuple[list[tuple[str, str]], set[str]]:
        parts = _WORD_SPLIT_RE.findall(unicodedata.normalize("NFC", text or ""))
        out: list[tuple[str, str]] = []
        stems: set[str] = set()
        for piece in parts:
            if piece.strip() and any(ch.isalpha() for ch in piece):
                stem = _greek_content_stem(piece)
                out.append((piece, stem))
                if stem:
                    stems.add(stem)
            else:
                out.append((piece, ""))
        return out, stems

    q_toks, q_stems = _tokenize_with_stems(query_text)
    t_toks, t_stems = _tokenize_with_stems(target_text)
    shared = q_stems & t_stems
    union = q_stems | t_stems
    jaccard = round(len(shared) / len(union), 4) if union else 0.0

    # Preserve first-seen order in target text for readable shared-stem display.
    ordered_shared: list[str] = []
    seen_shared: set[str] = set()
    for _piece, stem in t_toks:
        if stem and stem in shared and stem not in seen_shared:
            seen_shared.add(stem)
            ordered_shared.append(stem)

    q_hl = tuple(
        {"text": piece, "shared": bool(stem and stem in shared), "stem": stem}
        for piece, stem in q_toks
    )
    t_hl = tuple(
        {"text": piece, "shared": bool(stem and stem in shared), "stem": stem}
        for piece, stem in t_toks
    )
    return tuple(ordered_shared), jaccard, q_hl, t_hl


def _resolve_bundle_dir(root: Path) -> Path:
    """Resolve flat or single-nested-directory model bundle layouts."""
    if (root / "model.onnx").is_file():
        return root
    if root.is_dir():
        nested = [d for d in root.iterdir() if d.is_dir() and not d.name.startswith(".")]
        if len(nested) == 1 and (nested[0] / "model.onnx").is_file():
            return nested[0]
    return root


class GreekEmbedder:
    """Torch-free ONNX Runtime dense semantic encoder for Ancient Greek (``grc-embed-v1``)."""

    def __init__(
        self,
        model_dir: Path | str,
        *,
        max_length: int = DEFAULT_MAX_LENGTH,
        default_dim: int = DEFAULT_EMBED_DIM,
        providers: list[str] | None = None,
        verify_sha256: bool = True,
    ) -> None:
        try:
            import numpy as np
            import onnxruntime as ort
            from tokenizers import Tokenizer
        except ModuleNotFoundError as exc:  # pragma: no cover - import guard
            raise EmbedderNotLoadedError(
                "Greek semantic embeddings require the optional [neural] dependencies: "
                'pip install "pyaegean[neural]"'
            ) from exc

        self._np = np
        resolved_dir = _resolve_bundle_dir(Path(model_dir))
        self.manifest = EmbedManifest.load(resolved_dir, verify_sha256=verify_sha256)
        if not 1 <= default_dim <= self.manifest.embedding_dim:
            raise ValueError(
                f"default_dim must be between 1 and {self.manifest.embedding_dim}, got {default_dim}"
            )
        if not 1 <= max_length <= self.manifest.max_length:
            raise ValueError(
                f"max_length must be between 1 and {self.manifest.max_length}, got {max_length}"
            )
        self.default_dim = int(default_dim)
        self.max_length = int(max_length)

        opts = _ort.configure_session_options(ort.SessionOptions())
        chosen_providers = list(providers) if providers is not None else _ort.resolve_providers()
        model_path = resolved_dir / "model.onnx"
        try:
            self._sess = ort.InferenceSession(str(model_path), opts, providers=chosen_providers)
        except Exception as exc:
            raise EmbedderNotLoadedError(
                f"could not load grc-embed ONNX model at {model_path} (onnxruntime: {exc}). "
                f"Re-fetch with `aegean library remove {EMBED_DATASET}` and retry."
            ) from exc

        self._providers: tuple[str, ...] = tuple(self._sess.get_providers())
        self._input_names: frozenset[str] = frozenset(i.name for i in self._sess.get_inputs())
        tok_path = resolved_dir / "tokenizer.json"
        try:
            self._tok = Tokenizer.from_file(str(tok_path))
        except Exception as exc:
            raise EmbedderNotLoadedError(
                f"could not load tokenizer.json at {tok_path} ({exc}); "
                'install a compatible tokenizers release with `pip install "tokenizers>=0.20,<1"`.'
            ) from exc
        if not callable(getattr(self._tok, "encode_batch", None)):
            raise EmbedderNotLoadedError(
                "incompatible tokenizers version installed (tokenizers 1.0+ removed the "
                "0.x Tokenizer.encode_batch API); install a compatible release with: "
                'pip install "tokenizers>=0.20,<1"'
            )
        self._pad_id: int = int(self._tok.token_to_id("<pad>") or self._tok.token_to_id("[PAD]") or 1)
        self._session_lock = threading.RLock()

    def _inference_guard(self) -> Any:
        lock = getattr(self, "_session_lock", None)
        return lock if lock is not None else nullcontext()

    def info(self) -> dict[str, Any]:
        """Return runtime metadata for this loaded embedder."""
        return {
            "model_id": self.manifest.model_id,
            "quant_mode": self.manifest.quant_mode,
            "pooling": self.manifest.pooling,
            "embedding_dim": self.manifest.embedding_dim,
            "matryoshka_dims": list(self.manifest.matryoshka_dims),
            "default_dim": self.default_dim,
            "max_length": self.max_length,
            "onnx_sha256": self.manifest.onnx_sha256,
            "tokenizer_sha256": self.manifest.tokenizer_sha256,
            "bundle_dir": str(self.manifest.bundle_dir),
            "providers": list(self._providers),
        }

    def encode(
        self,
        texts: Sequence[str],
        *,
        dim: int | None = None,
        batch_size: int = 32,
        max_length: int | None = None,
        normalize: bool = True,
        length_bucket: bool = True,
        progress_callback: Callable[[int, int], None] | None = None,
    ) -> Any:
        """Encode a sequence of texts into an ``(N, dim)`` ``float32`` NumPy array."""
        if isinstance(texts, (str, bytes)):
            raise TypeError(
                "texts must be a sequence of strings, not a single str/bytes; "
                "use encode_one() or embed_text() for a single string."
            )
        np = self._np
        target_dim = self.default_dim if dim is None else int(dim)
        if not 1 <= target_dim <= self.manifest.embedding_dim:
            raise ValueError(
                f"dim must be between 1 and {self.manifest.embedding_dim}, got {target_dim}"
            )
        eff_max_len = self.max_length if max_length is None else int(max_length)
        if not 1 <= eff_max_len <= self.manifest.max_length:
            raise ValueError(
                f"max_length must be between 1 and {self.manifest.max_length}, got {eff_max_len}"
            )
        bs = max(1, int(batch_size))
        n = len(texts)
        if n == 0:
            return np.zeros((0, target_dim), dtype=np.float32)

        cleaned = [unicodedata.normalize("NFC", str(t)) for t in texts]
        with self._inference_guard():
            self._tok.no_padding()
            self._tok.enable_truncation(max_length=eff_max_len)
            encs = self._tok.encode_batch(cleaned)

        all_ids = [e.ids for e in encs]
        if length_bucket and n > bs:
            order = sorted(range(n), key=lambda idx: len(all_ids[idx]), reverse=True)
        else:
            order = list(range(n))

        out = np.empty((n, target_dim), dtype=np.float32)
        done = 0
        for start in range(0, n, bs):
            batch_indices = order[start : start + bs]
            batch_ids = [all_ids[i] for i in batch_indices]
            max_seq = max((len(seq) for seq in batch_ids), default=1)
            max_seq = max(1, max_seq)
            b_size = len(batch_indices)
            input_ids = np.full((b_size, max_seq), self._pad_id, dtype=np.int64)
            attention_mask = np.zeros((b_size, max_seq), dtype=np.int64)
            for row_i, seq in enumerate(batch_ids):
                if seq:
                    L = len(seq)
                    input_ids[row_i, :L] = seq
                    attention_mask[row_i, :L] = 1
            feed: dict[str, Any] = {
                "input_ids": input_ids,
                "attention_mask": attention_mask,
            }
            if "token_type_ids" in self._input_names:
                feed["token_type_ids"] = np.zeros((b_size, max_seq), dtype=np.int64)

            with self._inference_guard():
                raw_out = self._sess.run(None, feed)[0]

            arr = np.asarray(raw_out, dtype=np.float32)
            if arr.ndim == 3:
                mask_f = attention_mask[:, :, None].astype(np.float32)
                denom = np.maximum(mask_f.sum(axis=1), 1e-12)
                arr = (arr * mask_f).sum(axis=1) / denom
            if arr.ndim != 2 or arr.shape[1] < target_dim:
                raise RuntimeError(
                    f"unexpected ONNX embedding output shape {arr.shape}; expected (*, >={target_dim})"
                )
            arr = arr[:, :target_dim]
            if not np.isfinite(arr).all():
                raise RuntimeError(
                    "ONNX embedding session returned non-finite values (NaN/Inf); "
                    "retry with PYAEGEAN_ORT_PROVIDERS=CPUExecutionProvider."
                )
            if normalize:
                norms = np.linalg.norm(arr, axis=1, keepdims=True)
                arr = arr / np.maximum(norms, 1e-12)
            out[batch_indices] = arr
            done += b_size
            if progress_callback is not None:
                progress_callback(done, n)
        return out

    def encode_one(
        self,
        text: str,
        *,
        dim: int | None = None,
        max_length: int | None = None,
        normalize: bool = True,
    ) -> Any:
        """Encode one text into a 1D ``(dim,)`` ``float32`` NumPy vector."""
        return self.encode(
            [text],
            dim=dim,
            batch_size=1,
            max_length=max_length,
            normalize=normalize,
            length_bucket=False,
        )[0]

    def similarity(self, text_a: str, text_b: str, *, dim: int | None = None) -> float:
        """Return cosine similarity in ``[-1.0, 1.0]`` between two passages."""
        vecs = self.encode([text_a, text_b], dim=dim, batch_size=2, normalize=True, length_bucket=False)
        sim = float(self._np.dot(vecs[0], vecs[1]))
        return max(-1.0, min(1.0, sim))


# ── Singleton Lifecycle & Strict Offline Resolution ──────────────────────────

_EMBEDDER_LOCK = threading.RLock()
_ACTIVE_EMBEDDER: GreekEmbedder | None = None


def _resolve_model_dir(
    *,
    path: Path | str | None = None,
    offline: bool = False,
    force: bool = False,
) -> Path:
    from ..data import _REMOTE, DataNotAvailableError, cache_dir, fetch, present_paths

    if path is not None:
        p = Path(path)
        if not p.exists():
            raise FileNotFoundError(f"grc-embed model directory not found: {p}")
        return p

    env_dir = os.environ.get(_ENV_EMBED_DIR, "").strip()
    if env_dir:
        p = Path(env_dir)
        if not p.exists():
            raise FileNotFoundError(f"{_ENV_EMBED_DIR} points to missing directory: {p}")
        return p

    spec = _REMOTE.get(EMBED_DATASET)
    if spec is None:
        raise DataNotAvailableError(
            f"dataset {EMBED_DATASET!r} is not registered in aegean.data._REMOTE"
        )
    if offline:
        paths = present_paths(spec, cache_dir())
        if not paths:
            raise DataNotAvailableError(
                f"{EMBED_DATASET} is not installed locally; run `aegean library install {EMBED_DATASET}` "
                "or omit offline=True."
            )
        return paths[0]
    return fetch(EMBED_DATASET, force=force)


def use_embedder(
    *,
    path: Path | str | None = None,
    offline: bool = False,
    force: bool = False,
    providers: list[str] | None = None,
    verify_sha256: bool = True,
) -> GreekEmbedder:
    """Load and activate the global ``grc-embed-v1`` ONNX semantic embedder."""
    global _ACTIVE_EMBEDDER
    model_dir = _resolve_model_dir(path=path, offline=offline, force=force)
    emb = GreekEmbedder(model_dir, providers=providers, verify_sha256=verify_sha256)
    with _EMBEDDER_LOCK:
        _ACTIVE_EMBEDDER = emb
    return emb


def get_embedder(*, offline: bool = False, auto_load: bool = True) -> GreekEmbedder:
    """Return the active global :class:`GreekEmbedder`, loading it on demand if allowed."""
    with _EMBEDDER_LOCK:
        if _ACTIVE_EMBEDDER is not None:
            return _ACTIVE_EMBEDDER
    if not auto_load:
        raise EmbedderNotLoadedError(
            "Greek semantic embedder is not active; call aegean.greek.use_embedder() first."
        )
    return use_embedder(offline=offline)


def disable_embedder() -> None:
    """Release the active global :class:`GreekEmbedder` instance."""
    global _ACTIVE_EMBEDDER
    with _EMBEDDER_LOCK:
        _ACTIVE_EMBEDDER = None


def embed_backend_info() -> dict[str, Any]:
    """Return offline environment and activation status for ``grc-embed-v1``."""
    from ..data import _REMOTE, cache_dir, present_paths

    missing_extras = [
        mod
        for mod in ("onnxruntime", "tokenizers", "numpy")
        if importlib.util.find_spec(mod) is None
    ]
    spec = _REMOTE.get(EMBED_DATASET)
    env_dir = os.environ.get(_ENV_EMBED_DIR, "").strip()
    if env_dir and Path(env_dir).exists():
        downloaded = True
    elif spec is not None:
        try:
            downloaded = bool(present_paths(spec, cache_dir()))
        except OSError:
            downloaded = False
    else:
        downloaded = False

    with _EMBEDDER_LOCK:
        active = _ACTIVE_EMBEDDER

    payload: dict[str, Any] = {
        "active": active is not None,
        "dataset": EMBED_DATASET,
        "extras_installed": not missing_extras,
        "missing_extras": missing_extras,
        "model_downloaded": downloaded,
        "ready_offline": (not missing_extras) and (active is not None or downloaded),
        "default_dim": DEFAULT_EMBED_DIM,
        "default_index_dim": DEFAULT_INDEX_DIM,
        "matryoshka_dims": list(MATRYOSHKA_DIMS),
        "install_hint": (
            'pip install "pyaegean[neural]" && aegean library install grc-embed'
            if missing_extras
            else "aegean library install grc-embed"
            if not downloaded
            else ""
        ),
    }
    if active is not None:
        payload["model"] = active.info()
    return payload


def embed_texts(
    texts: Sequence[str],
    *,
    dim: int = DEFAULT_EMBED_DIM,
    batch_size: int = 32,
    max_length: int | None = None,
    normalize: bool = True,
    offline: bool = False,
    embedder: GreekEmbedder | None = None,
) -> Any:
    """Embed a sequence of Greek or English passages into an ``(N, dim)`` float32 array."""
    emb = embedder if embedder is not None else get_embedder(offline=offline)
    return emb.encode(
        texts,
        dim=dim,
        batch_size=batch_size,
        max_length=max_length,
        normalize=normalize,
    )


def embed_text(
    text: str,
    *,
    dim: int = DEFAULT_EMBED_DIM,
    max_length: int | None = None,
    normalize: bool = True,
    offline: bool = False,
    embedder: GreekEmbedder | None = None,
) -> Any:
    """Embed one Greek or English passage into a 1D ``(dim,)`` float32 vector."""
    emb = embedder if embedder is not None else get_embedder(offline=offline)
    return emb.encode_one(text, dim=dim, max_length=max_length, normalize=normalize)


def semantic_similarity(
    text_a: str,
    text_b: str,
    *,
    dim: int = DEFAULT_EMBED_DIM,
    offline: bool = False,
    embedder: GreekEmbedder | None = None,
) -> float:
    """Compute cosine similarity between two passages using ``grc-embed-v1``."""
    emb = embedder if embedder is not None else get_embedder(offline=offline)
    return emb.similarity(text_a, text_b, dim=dim)


# ── Compact Atomic Semantic Vector Sidecar Index ─────────────────────────────

_VEC_CACHE_LOCK = threading.RLock()
_VEC_CACHE: OrderedDict[
    tuple[str, int, int],
    tuple[Any, tuple[int, ...], tuple[str, ...], tuple[str, ...]],
] = OrderedDict()
_VEC_CACHE_MAX = 4

_CORPUS_VEC_CACHE_LOCK = threading.RLock()
_CORPUS_VEC_CACHE: OrderedDict[
    tuple[str, str, int, int],
    tuple[list[tuple[str, str, str, str, str]], Any],
] = OrderedDict()
_CORPUS_VEC_CACHE_MAX = 4


def _embed_cache_dir() -> Path:
    from ..data import cache_dir

    d = cache_dir() / "embed"
    d.mkdir(parents=True, exist_ok=True)
    return d


def semantic_index_path(
    source_path: Path | str,
    *,
    tag: str = "",
    dim: int = DEFAULT_INDEX_DIM,
) -> Path:
    """Return the sidecar semantic vector index path for an on-disk corpus file."""
    path = Path(source_path)
    key_src = f"{path.resolve()}::{tag}::d{int(dim)}::v{_INDEX_SCHEMA_VERSION}"
    digest = hashlib.sha256(key_src.encode("utf-8")).hexdigest()[:16]
    stem = re.sub(r"[^A-Za-z0-9_.-]+", "_", path.name)[:48]
    return _embed_cache_dir() / f"{stem}.d{int(dim)}.{digest}.sem.db"


def clear_semantic_cache() -> int:
    """Delete all cached semantic vector sidecar files; return bytes reclaimed."""
    with _VEC_CACHE_LOCK:
        _VEC_CACHE.clear()
    with _CORPUS_VEC_CACHE_LOCK:
        _CORPUS_VEC_CACHE.clear()
    d = _embed_cache_dir()
    reclaimed = 0
    for path in d.glob("*.sem.db*"):
        try:
            reclaimed += path.stat().st_size
            path.unlink()
        except OSError:
            pass
    return reclaimed


def _iter_sqlite_rows(db_path: Path, *, source_label: str) -> Iterable[tuple[str, str, str, str, str]]:
    """Yield ``(doc_id, ref, scope, raw_text, meta_json)`` rows from a PyAegean SQLite DB."""
    import sqlite3

    con = sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True)
    con.execute("PRAGMA busy_timeout = 30000")
    try:
        tables = {
            str(r[0]) for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        if "tokens" not in tables:
            return
        doc_meta_map: dict[str, str] = {}
        if "documents" in tables:
            cols = {str(r[1]) for r in con.execute("PRAGMA table_info(documents)")}
            if "id" in cols:
                meta_cols = [c for c in ("site", "period", "name", "meta_json") if c in cols]
                if meta_cols:
                    q_cols = ", ".join(["id", *meta_cols])
                    for row in con.execute(f"SELECT {q_cols} FROM documents"):
                        did = str(row[0])
                        meta_d: dict[str, Any] = {}
                        for cname, val in zip(meta_cols, row[1:]):
                            if not val:
                                continue
                            if cname == "meta_json" and isinstance(val, str):
                                try:
                                    parsed = json.loads(val)
                                    if isinstance(parsed, dict):
                                        meta_d.update(parsed)
                                except ValueError:
                                    pass
                            else:
                                meta_d[cname] = val
                        doc_meta_map[did] = json.dumps(meta_d, ensure_ascii=False)

        cur_doc: str | None = None
        words: list[str] = []
        for doc_id, tok_text in con.execute("SELECT doc_id, text FROM tokens ORDER BY doc_id, rowid"):
            did = str(doc_id)
            if cur_doc is not None and did != cur_doc:
                raw = " ".join(w for w in words if w).strip()
                if raw:
                    yield (
                        cur_doc,
                        cur_doc,
                        cur_doc.lower(),
                        raw,
                        doc_meta_map.get(cur_doc, "{}"),
                    )
                words = []
            cur_doc = did
            if tok_text:
                words.append(str(tok_text))
        if cur_doc is not None and words:
            raw = " ".join(w for w in words if w).strip()
            if raw:
                yield (
                    cur_doc,
                    cur_doc,
                    cur_doc.lower(),
                    raw,
                    doc_meta_map.get(cur_doc, "{}"),
                )
    finally:
        con.close()


def _iter_corpus_rows(corpus: "Corpus", *, source_label: str) -> list[tuple[str, str, str, str, str]]:
    """Extract passage rows from an in-memory :class:`~aegean.core.corpus.Corpus`."""
    rows: list[tuple[str, str, str, str, str]] = []
    for doc in corpus:
        grouped: dict[str, list[str]] = {}
        has_refs = False
        for tok in doc.tokens:
            vref = tok.annotations.get("ref")
            if vref:
                has_refs = True
                grouped.setdefault(str(vref), []).append(tok.text)
        meta: dict[str, Any] = {}
        if getattr(doc.meta, "site", None):
            meta["site"] = doc.meta.site
        if getattr(doc.meta, "period", None):
            meta["period"] = doc.meta.period
        if getattr(doc.meta, "name", None):
            meta["name"] = doc.meta.name
        meta_j = json.dumps(meta, ensure_ascii=False)
        if has_refs:
            book_scope = (doc.id.split()[0] if doc.id else source_label).lower()
            for vref, ws in grouped.items():
                raw = " ".join(w for w in ws if w).strip()
                if raw:
                    rows.append((doc.id, vref, book_scope, raw, meta_j))
        else:
            raw = " ".join(t.text for t in doc.tokens if t.text).strip()
            if raw:
                rows.append((doc.id, doc.id, doc.id.lower(), raw, meta_j))
    return rows


@dataclass(frozen=True, slots=True)
class _ResolvedTarget:
    kind: str  # "json" | "sqlite" | "corpus"
    source_label: str
    path: Path | None = None
    corpus: Any = None
    scope_filter: str | None = None
    edition: str | None = None


def _resolve_targets(
    target: str | Path | "Corpus" | Sequence[str],
    *,
    book: str | None = None,
    edition: str | None = None,
    offline: bool = False,
) -> list[_ResolvedTarget]:
    """Resolve one or more search targets into indexable file or in-memory sources."""
    from ..core.catalog import CORPORA, CORPUS_BY_ID
    from ..search import (
        _OGC_RE,
        _PG_RE,
        _TLG_RE,
        _get_bundled_corpus,
        _resolve_cached_asset,
    )

    # In-memory Corpus instance
    if hasattr(target, "documents") and hasattr(target, "__iter__") and not isinstance(target, (str, bytes, Path)):
        label = getattr(target, "script_id", None) or "corpus"
        return [_ResolvedTarget(kind="corpus", source_label=str(label), corpus=target)]

    # Sequence of targets
    if not isinstance(target, (str, bytes, Path)) and isinstance(target, Sequence):
        out: list[_ResolvedTarget] = []
        for item in target:
            out.extend(_resolve_targets(item, book=book, edition=edition, offline=offline))
        return out

    t = str(target).strip()
    tl = t.lower()

    if tl in ("bible", "both", "nt+lxx"):
        return [
            *_resolve_targets("nt", book=book, edition=edition, offline=offline),
            *_resolve_targets("lxx", book=book, edition=None, offline=offline),
        ]

    # 1. Local file path
    p = Path(t)
    if p.exists() and p.is_file():
        suf = "".join(p.suffixes).lower()
        if p.suffix.lower() in (".db", ".sqlite", ".sqlite3"):
            return [
                _ResolvedTarget(
                    kind="sqlite",
                    source_label=p.name,
                    path=p,
                    scope_filter=book.lower() if book else None,
                )
            ]
        if suf.endswith(".json") or suf.endswith(".json.gz"):
            return [
                _ResolvedTarget(
                    kind="json",
                    source_label=p.name,
                    path=p,
                    scope_filter=book.lower() if book else None,
                    edition=edition,
                )
            ]

    # 2. Patrologia Graeca
    if _PG_RE.match(t) or tl in ("patrologia", "pg", "patrologia-graeca", "patrologia-graeca-corpus"):
        scope = t.lower() if _PG_RE.match(t) else (book.lower() if book else None)
        asset_path = _resolve_cached_asset("patrologia-graeca-corpus", offline=offline)
        return [
            _ResolvedTarget(
                kind="json",
                source_label="patrologia",
                path=asset_path,
                scope_filter=scope,
            )
        ]

    # 3. Septuagint
    if tl in ("lxx", "septuagint", "lxx-corpus"):
        from .bible import load_lxx, lxx_loaded, resolve_lxx_book

        if offline and not lxx_loaded():
            corp = load_lxx(book or "Gen", offline=True)
            return [_ResolvedTarget(kind="corpus", source_label="lxx", corpus=corp)]
        asset_path = _resolve_cached_asset("lxx-corpus", offline=offline)
        scope = resolve_lxx_book(book).name.lower() if book else None
        return [
            _ResolvedTarget(
                kind="json",
                source_label="lxx",
                path=asset_path,
                scope_filter=scope,
            )
        ]

    # 4. NT editions
    if tl in ("nt-editions", "editions") or (tl == "nt" and edition is not None):
        from .bible import resolve_edition

        ed = resolve_edition(edition) if edition is not None else "sblgnt"
        if tl in ("nt-editions", "editions") and ed == "nestle1904":
            raise ValueError(
                "edition 'nestle1904' belongs to target='nt', not 'nt-editions'; "
                "pass target='nt' or one of the 8 nt-editions"
            )
        if ed != "nestle1904":
            asset_path = _resolve_cached_asset("nt-editions", offline=offline)
            scope = None
            if book:
                from ..scripts.greek.nt import _resolve_book

                scope = f"{ed}:{_resolve_book(book).lower()}"
            return [
                _ResolvedTarget(
                    kind="json",
                    source_label=f"nt:{ed}",
                    path=asset_path,
                    scope_filter=scope,
                    edition=ed,
                )
            ]

    # 5. DDbDP SQLite papyri
    if tl in ("ddbdp", "ddbdp-corpus"):
        if offline:
            from ..data import _REMOTE, DataNotAvailableError, cache_dir, is_downloaded

            if not is_downloaded(_REMOTE["ddbdp-corpus"], cache_dir()):
                raise DataNotAvailableError(
                    "ddbdp-corpus is not installed locally; run `aegean library install ddbdp-corpus` "
                    "or omit offline=True."
                )
        from ..scripts.greek.ddbdp import ddbdp_db

        return [
            _ResolvedTarget(
                kind="sqlite",
                source_label="ddbdp",
                path=ddbdp_db(),
                scope_filter=book.lower() if book else None,
            )
        ]

    # 5b. Open Greek Corpus work ID
    _ogc_collections = {
        "chrysostom",
        "church-fathers-early",
        "church-fathers-late",
        "classical-greek",
        "hellenistic-greek",
        "imperial-greek",
        "late-antique-greek",
        "byzantine-lit",
    }
    if _OGC_RE.match(t) or (":" in t and t.partition(":")[0].strip().lower().removesuffix("-corpus") in _ogc_collections):
        from ..scripts.greek._collections import resolve_collection_work

        resolved = resolve_collection_work(t)
        cid = resolved["collection"]
        wid = resolved["work_id"]
        asset_path = _resolve_cached_asset(f"{cid}-corpus", offline=offline)
        return [
            _ResolvedTarget(
                kind="json",
                source_label=cid,
                path=asset_path,
                scope_filter=wid.lower(),
            )
        ]

    # 6. Registered catalog corpora
    spec = CORPUS_BY_ID.get(tl) or CORPUS_BY_ID.get(tl.removesuffix("-corpus"))
    if spec is None:
        for cand in CORPORA:
            if tl in (a.lower() for a in cand.aliases):
                spec = cand
                break
    if spec is not None:
        if spec.bundled:
            return [
                _ResolvedTarget(
                    kind="corpus",
                    source_label=spec.id,
                    corpus=_get_bundled_corpus(spec.id),
                )
            ]
        if spec.id == "nt" and offline:
            from ..data import _REMOTE, cache_dir, is_downloaded

            if not is_downloaded(_REMOTE["nt-corpus"], cache_dir()):
                from .bible import load_nt

                corp = load_nt(book or "John", offline=True)
                return [_ResolvedTarget(kind="corpus", source_label="nt", corpus=corp)]
        if spec.asset_name:
            asset_path = _resolve_cached_asset(spec.asset_name, offline=offline)
            scope = book.lower() if book else None
            if spec.id == "nt" and book:
                from ..scripts.greek.nt import _resolve_book

                scope = _resolve_book(book).lower()
            return [
                _ResolvedTarget(
                    kind="json",
                    source_label=spec.id,
                    path=asset_path,
                    scope_filter=scope,
                )
            ]

    # 7. Perseus / First1KGreek CTS work
    if _TLG_RE.match(t):
        from . import load_work

        corp = load_work(t, offline=offline)
        return [_ResolvedTarget(kind="corpus", source_label=t, corpus=corp)]

    # 8. NT or LXX book name directly
    try:
        from ..scripts.greek.nt import _resolve_book

        osis = _resolve_book(t)
        return _resolve_targets("nt", book=osis, edition=edition, offline=offline)
    except ValueError:
        pass
    try:
        from .bible import resolve_lxx_book

        lxx_book = resolve_lxx_book(t)
        return _resolve_targets("lxx", book=lxx_book.name, offline=offline)
    except ValueError:
        pass

    from ..core.resolve import CorpusNotFound, suggest

    candidates = sorted(set(CORPUS_BY_ID) | {"lxx", "nt-editions", "bible"})
    close = suggest(t, candidates, n=2)
    hint = f" — did you mean {' or '.join(repr(c) for c in close)}?" if close else ""
    raise CorpusNotFound(
        f"unknown semantic search target {target!r}{hint}; pass a corpus id "
        "(nt, lxx, bible, greek, apostolic-fathers, chrysostom, classical-greek, ...), "
        "a PG volume (PG073), a work id (ogc002060, tlg0012.tlg001), or a .json/.db path."
    )


def _read_index_meta(idx_path: Path) -> dict[str, str] | None:
    import sqlite3

    if not idx_path.is_file():
        return None
    try:
        con = sqlite3.connect(f"file:{idx_path}?mode=ro", uri=True)
        try:
            return dict(con.execute("SELECT k, v FROM _meta").fetchall())
        finally:
            con.close()
    except sqlite3.Error:
        return None


def _is_index_fresh(
    meta: dict[str, str] | None,
    source_path: Path,
    *,
    dim: int,
    onnx_sha256: str | None = None,
) -> bool:
    if not meta:
        return False
    st = source_path.stat()
    if (
        meta.get("schema_version") != _INDEX_SCHEMA_VERSION
        or meta.get("mtime_ns") != str(st.st_mtime_ns)
        or meta.get("size") != str(st.st_size)
        or meta.get("dim") != str(int(dim))
    ):
        return False
    if onnx_sha256 and meta.get("onnx_sha256") != onnx_sha256:
        return False
    return True


def _ensure_file_semantic_index(
    resolved: _ResolvedTarget,
    *,
    embedder: GreekEmbedder,
    dim: int = DEFAULT_INDEX_DIM,
    batch_size: int = 32,
    max_length: int = _DEFAULT_INDEX_MAX_LENGTH,
    force: bool = False,
    auto_build: bool = True,
    progress_callback: Callable[[int, int], None] | None = None,
) -> Path:
    """Return a valid, up-to-date semantic vector sidecar path, building atomically if needed."""
    import numpy as np
    import sqlite3

    from ..search import _iter_json_rows

    assert resolved.path is not None
    source_path = resolved.path
    tag = resolved.edition or ""
    idx_path = semantic_index_path(source_path, tag=tag, dim=dim)
    model_sha = embedder.manifest.onnx_sha256

    if not force:
        meta = _read_index_meta(idx_path)
        if _is_index_fresh(meta, source_path, dim=dim, onnx_sha256=model_sha):
            return idx_path

    if not auto_build:
        raise FileNotFoundError(
            f"semantic vector index for {resolved.source_label!r} (dim={dim}) is not built yet; "
            f"run `aegean greek index-semantic {resolved.source_label}` or pass auto_build=True."
        )

    st = source_path.stat()
    if resolved.kind == "sqlite":
        rows = list(_iter_sqlite_rows(source_path, source_label=resolved.source_label))
    else:
        rows = list(
            _iter_json_rows(
                source_path,
                source_label=resolved.source_label,
                edition=resolved.edition,
            )
        )

    texts = [unicodedata.normalize("NFC", r[3]) for r in rows]
    vecs_f32 = embedder.encode(
        texts,
        dim=dim,
        batch_size=batch_size,
        max_length=max_length,
        normalize=True,
        length_bucket=True,
        progress_callback=progress_callback,
    )
    vecs_f16 = np.ascontiguousarray(vecs_f32, dtype=np.float16)

    idx_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".sem-build-", suffix=".db", dir=str(idx_path.parent))
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        con = sqlite3.connect(str(tmp_path))
        try:
            con.execute("PRAGMA journal_mode=OFF")
            con.execute("PRAGMA synchronous=OFF")
            con.execute("CREATE TABLE _meta (k TEXT PRIMARY KEY, v TEXT NOT NULL)")
            con.execute(
                "CREATE TABLE docs ("
                "id INTEGER PRIMARY KEY, "
                "doc_id TEXT NOT NULL, "
                "ref TEXT NOT NULL, "
                "scope TEXT NOT NULL, "
                "raw_text TEXT NOT NULL, "
                "meta_json TEXT NOT NULL)"
            )
            con.execute(
                "CREATE TABLE vector_chunks ("
                "chunk_id INTEGER PRIMARY KEY, "
                "start_id INTEGER NOT NULL, "
                "count INTEGER NOT NULL, "
                "dim INTEGER NOT NULL, "
                "dtype TEXT NOT NULL, "
                "data BLOB NOT NULL)"
            )

            batch_docs: list[tuple[int, str, str, str, str, str]] = []
            for row_i, (doc_id, ref, scope, raw_text, meta_json) in enumerate(rows, start=1):
                raw_nfc = unicodedata.normalize("NFC", raw_text)
                batch_docs.append((row_i, doc_id, ref, scope, raw_nfc, meta_json))
                if len(batch_docs) >= 2000:
                    con.executemany("INSERT INTO docs VALUES (?,?,?,?,?,?)", batch_docs)
                    batch_docs.clear()
            if batch_docs:
                con.executemany("INSERT INTO docs VALUES (?,?,?,?,?,?)", batch_docs)

            chunk_id = 0
            n_rows = len(rows)
            for start in range(0, n_rows, _VECTOR_CHUNK_ROWS):
                end = min(n_rows, start + _VECTOR_CHUNK_ROWS)
                chunk_id += 1
                blob = vecs_f16[start:end].tobytes()
                con.execute(
                    "INSERT INTO vector_chunks VALUES (?,?,?,?,?,?)",
                    (chunk_id, start + 1, end - start, int(dim), "float16", blob),
                )

            con.executemany(
                "INSERT INTO _meta VALUES (?, ?)",
                [
                    ("schema_version", _INDEX_SCHEMA_VERSION),
                    ("source_path", str(source_path.resolve())),
                    ("mtime_ns", str(st.st_mtime_ns)),
                    ("size", str(st.st_size)),
                    ("source_label", resolved.source_label),
                    ("edition", tag),
                    ("model_id", embedder.manifest.model_id),
                    ("onnx_sha256", model_sha),
                    ("dim", str(int(dim))),
                    ("max_length", str(int(max_length))),
                    ("rows", str(n_rows)),
                ],
            )
            con.commit()
        finally:
            con.close()
        os.replace(tmp_path, idx_path)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise

    # Evict stale in-process LRU entries for this path.
    with _VEC_CACHE_LOCK:
        for k in [k for k in _VEC_CACHE if k[0] == str(idx_path)]:
            _VEC_CACHE.pop(k, None)
    return idx_path


def _load_cached_vectors(
    idx_path: Path,
) -> tuple[Any, tuple[int, ...], tuple[str, ...], tuple[str, ...]]:
    """Load ``(vectors_f16, row_ids, scopes, doc_ids)`` from a ``.sem.db`` with LRU caching."""
    import numpy as np
    import sqlite3

    st = idx_path.stat()
    cache_key = (str(idx_path), st.st_mtime_ns, st.st_size)
    with _VEC_CACHE_LOCK:
        hit = _VEC_CACHE.get(cache_key)
        if hit is not None:
            _VEC_CACHE.move_to_end(cache_key)
            return hit

    con = sqlite3.connect(f"file:{idx_path}?mode=ro", uri=True)
    try:
        meta = dict(con.execute("SELECT k, v FROM _meta").fetchall())
        dim = int(meta.get("dim") or DEFAULT_INDEX_DIM)
        rows = con.execute("SELECT id, scope, doc_id FROM docs ORDER BY id").fetchall()
        row_ids = tuple(int(r[0]) for r in rows)
        scopes = tuple(str(r[1]) for r in rows)
        doc_ids = tuple(str(r[2]) for r in rows)

        chunks: list[Any] = []
        for count, cdim, blob in con.execute(
            "SELECT count, dim, data FROM vector_chunks ORDER BY chunk_id"
        ):
            arr = np.frombuffer(blob, dtype=np.float16).reshape(int(count), int(cdim))
            chunks.append(arr.copy())
        if chunks:
            vecs = np.concatenate(chunks, axis=0)
        else:
            vecs = np.zeros((0, dim), dtype=np.float16)
    finally:
        con.close()

    entry = (vecs, row_ids, scopes, doc_ids)
    with _VEC_CACHE_LOCK:
        _VEC_CACHE[cache_key] = entry
        _VEC_CACHE.move_to_end(cache_key)
        while len(_VEC_CACHE) > _VEC_CACHE_MAX:
            _VEC_CACHE.popitem(last=False)
    return entry


def _scope_matches(scope: str, doc_id: str, scope_filter: str | None) -> bool:
    if not scope_filter:
        return True
    sf = scope_filter.strip().lower()
    sc = scope.lower()
    return sc == sf or sc.endswith(f":{sf}") or doc_id.lower() == sf


def _query_file_semantic_index(
    idx_path: Path,
    query_vec: Any,
    query_text: str,
    *,
    source_label: str,
    limit: int = 25,
    min_score: float = -1.0,
    scope_filter: str | None = None,
) -> list[SemanticHit]:
    import numpy as np
    import sqlite3

    from ..search import _extract_snippet

    vecs_f16, row_ids, scopes, doc_ids = _load_cached_vectors(idx_path)
    n = len(row_ids)
    if n == 0:
        return []

    q = np.asarray(query_vec, dtype=np.float32)
    if q.ndim != 1 or q.shape[0] != vecs_f16.shape[1]:
        raise ValueError(
            f"query vector dim {q.shape} does not match index dim {vecs_f16.shape[1]}"
        )

    if scope_filter:
        mask_idx = [
            i
            for i in range(n)
            if _scope_matches(scopes[i], doc_ids[i], scope_filter)
        ]
        if not mask_idx:
            return []
        sub_vecs = vecs_f16[mask_idx].astype(np.float32)
        sims = sub_vecs @ q
        candidate_pairs = [
            (float(sims[j]), row_ids[mask_idx[j]])
            for j in range(len(mask_idx))
            if float(sims[j]) >= min_score
        ]
    else:
        sims = vecs_f16.astype(np.float32) @ q
        cap = int(limit)
        if cap > 0 and n > cap * 2:
            top_k = min(n, max(cap * 2, cap + 16))
            part = np.argpartition(sims, -top_k)[-top_k:]
            candidate_pairs = [
                (float(sims[i]), row_ids[int(i)])
                for i in part
                if float(sims[i]) >= min_score
            ]
        else:
            candidate_pairs = [
                (float(sims[i]), row_ids[i])
                for i in range(n)
                if float(sims[i]) >= min_score
            ]

    candidate_pairs.sort(key=lambda x: (-x[0], x[1]))
    if limit > 0:
        candidate_pairs = candidate_pairs[: int(limit)]
    if not candidate_pairs:
        return []

    needed_ids = [rid for _score, rid in candidate_pairs]
    con = sqlite3.connect(f"file:{idx_path}?mode=ro", uri=True)
    try:
        placeholders = ",".join("?" for _ in needed_ids)
        rows_by_id: dict[int, tuple[str, str, str, str]] = {}
        for rid, doc_id, ref, raw_text, meta_json in con.execute(
            f"SELECT id, doc_id, ref, raw_text, meta_json FROM docs WHERE id IN ({placeholders})",
            needed_ids,
        ):
            rows_by_id[int(rid)] = (str(doc_id), str(ref), str(raw_text), str(meta_json))
    finally:
        con.close()

    hits: list[SemanticHit] = []
    for sim_score, rid in candidate_pairs:
        rec = rows_by_id.get(rid)
        if rec is None:
            continue
        doc_id, ref, raw_text, meta_json = rec
        meta = json.loads(meta_json) if meta_json else {}
        rounded = round(float(sim_score), 4)
        hits.append(
            SemanticHit(
                source=source_label,
                doc_id=doc_id,
                ref=ref,
                snippet=_extract_snippet(raw_text, query_text),
                text=raw_text[:2000],
                score=rounded,
                mode="semantic",
                semantic_score=rounded,
                meta=meta,
            )
        )
    return hits


def _query_corpus_semantic(
    resolved: _ResolvedTarget,
    query_vec: Any,
    query_text: str,
    *,
    embedder: GreekEmbedder,
    dim: int = DEFAULT_INDEX_DIM,
    limit: int = 25,
    min_score: float = -1.0,
    max_length: int = _DEFAULT_INDEX_MAX_LENGTH,
) -> list[SemanticHit]:
    import numpy as np

    from ..search import _extract_snippet

    rows = _iter_corpus_rows(resolved.corpus, source_label=resolved.source_label)
    if not rows:
        return []
    fp_hash = hashlib.sha256(
        "\x1f".join(f"{r[0]}:{r[1]}:{len(r[3])}" for r in rows).encode("utf-8")
    ).hexdigest()[:16]
    cache_key = (fp_hash, embedder.manifest.onnx_sha256, int(dim), int(max_length))
    with _CORPUS_VEC_CACHE_LOCK:
        cached = _CORPUS_VEC_CACHE.get(cache_key)
        if cached is not None:
            _CORPUS_VEC_CACHE.move_to_end(cache_key)
    if cached is None:
        texts = [unicodedata.normalize("NFC", r[3]) for r in rows]
        vecs = embedder.encode(
            texts,
            dim=dim,
            batch_size=32,
            max_length=max_length,
            normalize=True,
            length_bucket=True,
        )
        vecs_f16 = np.ascontiguousarray(vecs, dtype=np.float16)
        with _CORPUS_VEC_CACHE_LOCK:
            _CORPUS_VEC_CACHE[cache_key] = (rows, vecs_f16)
            _CORPUS_VEC_CACHE.move_to_end(cache_key)
            while len(_CORPUS_VEC_CACHE) > _CORPUS_VEC_CACHE_MAX:
                _CORPUS_VEC_CACHE.popitem(last=False)
    else:
        rows, vecs_f16 = cached

    q = np.asarray(query_vec, dtype=np.float32)
    sims = vecs_f16.astype(np.float32) @ q
    scored: list[tuple[float, int]] = []
    for i, sim in enumerate(sims):
        val = float(sim)
        if val < min_score:
            continue
        doc_id, _ref, scope, _raw, _mj = rows[i]
        if not _scope_matches(scope, doc_id, resolved.scope_filter):
            continue
        scored.append((val, i))
    scored.sort(key=lambda x: (-x[0], x[1]))
    if limit > 0:
        scored = scored[: int(limit)]

    hits: list[SemanticHit] = []
    for sim_val, idx in scored:
        doc_id, ref, _scope, raw_text, meta_json = rows[idx]
        meta = json.loads(meta_json) if meta_json else {}
        rounded = round(float(sim_val), 4)
        hits.append(
            SemanticHit(
                source=resolved.source_label,
                doc_id=doc_id,
                ref=ref,
                snippet=_extract_snippet(raw_text, query_text),
                text=raw_text[:2000],
                score=rounded,
                mode="semantic",
                semantic_score=rounded,
                meta=meta,
            )
        )
    return hits


def build_semantic_index(
    target: str | Path,
    *,
    dim: int = DEFAULT_INDEX_DIM,
    batch_size: int = 32,
    max_length: int = _DEFAULT_INDEX_MAX_LENGTH,
    book: str | None = None,
    edition: str | None = None,
    offline: bool = False,
    force: bool = False,
    embedder: GreekEmbedder | None = None,
    progress_callback: Callable[[int, int], None] | None = None,
) -> SemanticIndexStatus:
    """Build or refresh the compact on-disk semantic vector sidecar index for ``target``."""
    emb = embedder if embedder is not None else get_embedder(offline=offline)
    resolved_list = _resolve_targets(target, book=book, edition=edition, offline=offline)
    if len(resolved_list) != 1:
        raise ValueError(
            f"build_semantic_index expects one target corpus (got {len(resolved_list)} from {target!r}); "
            "index each corpus individually (e.g. 'nt', then 'lxx')."
        )
    resolved = resolved_list[0]
    if resolved.kind == "corpus" or resolved.path is None:
        rows = _iter_corpus_rows(resolved.corpus, source_label=resolved.source_label)
        return SemanticIndexStatus(
            target=resolved.source_label,
            index_path="",
            ready=True,
            rows=len(rows),
            dim=int(dim),
            model_id=emb.manifest.model_id,
            onnx_sha256=emb.manifest.onnx_sha256,
            bytes=0,
            stale=False,
        )

    idx_path = _ensure_file_semantic_index(
        resolved,
        embedder=emb,
        dim=dim,
        batch_size=batch_size,
        max_length=max_length,
        force=force,
        auto_build=True,
        progress_callback=progress_callback,
    )
    meta = _read_index_meta(idx_path) or {}
    return SemanticIndexStatus(
        target=resolved.source_label,
        index_path=str(idx_path),
        ready=True,
        rows=int(meta.get("rows") or 0),
        dim=int(meta.get("dim") or dim),
        model_id=str(meta.get("model_id") or emb.manifest.model_id),
        onnx_sha256=str(meta.get("onnx_sha256") or emb.manifest.onnx_sha256),
        bytes=idx_path.stat().st_size if idx_path.is_file() else 0,
        stale=False,
    )


def semantic_index_status(
    target: str | Path,
    *,
    dim: int = DEFAULT_INDEX_DIM,
    edition: str | None = None,
    offline: bool = True,
) -> SemanticIndexStatus:
    """Inspect whether a compact semantic vector sidecar index is built and fresh."""
    resolved_list = _resolve_targets(target, edition=edition, offline=offline)
    if len(resolved_list) != 1:
        raise ValueError(
            f"semantic_index_status expects a single corpus target, got {target!r}"
        )
    resolved = resolved_list[0]
    if resolved.kind == "corpus" or resolved.path is None:
        rows = _iter_corpus_rows(resolved.corpus, source_label=resolved.source_label)
        return SemanticIndexStatus(
            target=resolved.source_label,
            index_path="",
            ready=True,
            rows=len(rows),
            dim=int(dim),
            stale=False,
        )
    idx_path = semantic_index_path(resolved.path, tag=resolved.edition or "", dim=dim)
    meta = _read_index_meta(idx_path)
    if meta is None:
        return SemanticIndexStatus(
            target=resolved.source_label,
            index_path=str(idx_path),
            ready=False,
            dim=int(dim),
            stale=False,
        )
    fresh = _is_index_fresh(meta, resolved.path, dim=dim)
    return SemanticIndexStatus(
        target=resolved.source_label,
        index_path=str(idx_path),
        ready=fresh,
        rows=int(meta.get("rows") or 0),
        dim=int(meta.get("dim") or dim),
        model_id=str(meta.get("model_id") or ""),
        onnx_sha256=str(meta.get("onnx_sha256") or ""),
        bytes=idx_path.stat().st_size if idx_path.is_file() else 0,
        stale=not fresh,
    )


# ── Dense Semantic Search, Hybrid RRF Fusion & Parallel Passages ─────────────


def semantic_search(
    query: str,
    target: str | Path | "Corpus" | Sequence[str] = "nt",
    *,
    limit: int = 25,
    dim: int = DEFAULT_INDEX_DIM,
    min_score: float = -1.0,
    book: str | None = None,
    edition: str | None = None,
    offline: bool = False,
    auto_build: bool = True,
    embedder: GreekEmbedder | None = None,
) -> list[SemanticHit]:
    """Search one or more Greek corpora semantically using ``grc-embed-v1``.

    Accepts Greek queries (any dialect, orthography, or paraphrase) as well as
    English conceptual queries.
    """
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 0:
        raise ValueError(f"limit must be a non-negative integer, got {limit!r}")
    q = (query or "").strip()
    if not q:
        return []
    emb = embedder if embedder is not None else get_embedder(offline=offline)
    resolved_targets = _resolve_targets(target, book=book, edition=edition, offline=offline)
    q_vec = emb.encode_one(q, dim=dim, max_length=_DEFAULT_INDEX_MAX_LENGTH, normalize=True)

    per_target_cap = max(int(limit), 25) if limit > 0 else 0
    merged: list[SemanticHit] = []
    for res in resolved_targets:
        if res.kind == "corpus" or res.path is None:
            hits = _query_corpus_semantic(
                res,
                q_vec,
                q,
                embedder=emb,
                dim=dim,
                limit=per_target_cap,
                min_score=min_score,
            )
        else:
            idx_path = _ensure_file_semantic_index(
                res,
                embedder=emb,
                dim=dim,
                auto_build=auto_build,
            )
            hits = _query_file_semantic_index(
                idx_path,
                q_vec,
                q,
                source_label=res.source_label,
                limit=per_target_cap,
                min_score=min_score,
                scope_filter=res.scope_filter,
            )
        merged.extend(hits)

    merged.sort(key=lambda h: (-h.score, h.source, h.ref))
    if limit > 0:
        merged = merged[: int(limit)]
    return merged


def fuse_rrf(
    lexical_hits: Sequence["SearchHit"],
    semantic_hits: Sequence[SemanticHit],
    *,
    limit: int = 25,
    rrf_k: int = 60,
    lexical_weight: float = 1.0,
    semantic_weight: float = 1.0,
) -> list["SearchHit"]:
    """Fuse FTS5 lexical hits and dense semantic hits with Reciprocal Rank Fusion (RRF)."""
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 0:
        raise ValueError(f"limit must be a non-negative integer, got {limit!r}")
    if isinstance(rrf_k, bool) or not isinstance(rrf_k, int) or rrf_k < 1:
        raise ValueError(f"rrf_k must be a positive integer >= 1, got {rrf_k!r}")
    from ..search import SearchHit

    k = int(rrf_k)
    w_lex = float(lexical_weight)
    w_sem = float(semantic_weight)

    def _hit_key(source: str, doc_id: str, ref: str) -> tuple[str, str, str]:
        return (source.strip().lower(), doc_id.strip().lower(), ref.strip().lower())

    fused_scores: dict[tuple[str, str, str], float] = {}
    records: dict[tuple[str, str, str], dict[str, Any]] = {}

    for rank, lh in enumerate(lexical_hits, start=1):
        key = _hit_key(lh.source, lh.doc_id, lh.ref)
        fused_scores[key] = fused_scores.get(key, 0.0) + w_lex / (k + rank)
        rec = records.setdefault(
            key,
            {
                "source": lh.source,
                "doc_id": lh.doc_id,
                "ref": lh.ref,
                "snippet": lh.snippet,
                "text": lh.text,
                "meta": dict(lh.meta),
            },
        )
        rec["meta"]["lexical_score"] = lh.score
        rec["meta"]["lexical_rank"] = rank

    for rank, sh in enumerate(semantic_hits, start=1):
        key = _hit_key(sh.source, sh.doc_id, sh.ref)
        fused_scores[key] = fused_scores.get(key, 0.0) + w_sem / (k + rank)
        if key not in records:
            records[key] = {
                "source": sh.source,
                "doc_id": sh.doc_id,
                "ref": sh.ref,
                "snippet": sh.snippet,
                "text": sh.text,
                "meta": dict(sh.meta),
            }
        else:
            for mk, mv in sh.meta.items():
                records[key]["meta"].setdefault(mk, mv)
        records[key]["meta"]["semantic_score"] = sh.score
        records[key]["meta"]["semantic_rank"] = rank

    ordered = sorted(
        fused_scores.items(),
        key=lambda item: (
            -item[1],
            records[item[0]]["meta"].get("semantic_rank", 10**9),
            records[item[0]]["meta"].get("lexical_rank", 10**9),
            records[item[0]]["ref"],
        ),
    )
    if limit > 0:
        ordered = ordered[: int(limit)]

    out: list[SearchHit] = []
    for key, rrf_score in ordered:
        rec = records[key]
        meta = dict(rec["meta"])
        meta["search_mode"] = "hybrid"
        out.append(
            SearchHit(
                source=rec["source"],
                doc_id=rec["doc_id"],
                ref=rec["ref"],
                snippet=rec["snippet"],
                text=rec["text"],
                score=round(float(rrf_score), 6),
                meta=meta,
            )
        )
    return out


def find_parallels(
    passage: str,
    target: str | Path | "Corpus" | Sequence[str] = "nt",
    *,
    top_k: int = 10,
    dim: int = DEFAULT_INDEX_DIM,
    min_similarity: float = 0.25,
    exclude_self: bool = True,
    exclude_refs: Collection[str] | None = None,
    book: str | None = None,
    edition: str | None = None,
    offline: bool = False,
    auto_build: bool = True,
    embedder: GreekEmbedder | None = None,
) -> list[ParallelHit]:
    """Find intertextual parallel passages across Greek corpora with stem-overlap diff highlights.

    Pairs ``grc-embed-v1`` dense cosine similarity with Greek content-stem matching so
    scholars can separate direct verbal quotations (high similarity + high ``lexical_overlap``)
    from thematic paraphrases and allusions (high similarity + low ``lexical_overlap``).
    """
    q = (passage or "").strip()
    if not q:
        return []
    k = int(top_k)
    if k < 0:
        raise ValueError(f"top_k must be >= 0, got {top_k}")
    fetch_cap = 0 if k == 0 else k + (len(exclude_refs) if exclude_refs else 0) + 12
    raw_hits = semantic_search(
        q,
        target,
        limit=fetch_cap,
        dim=dim,
        min_score=min_similarity,
        book=book,
        edition=edition,
        offline=offline,
        auto_build=auto_build,
        embedder=embedder,
    )
    q_folded = _fold_greek_local(q)
    excluded_norm = {r.strip().lower() for r in (exclude_refs or ())}

    out: list[ParallelHit] = []
    for hit in raw_hits:
        if hit.ref.strip().lower() in excluded_norm:
            continue
        if exclude_self and _fold_greek_local(hit.text) == q_folded:
            continue
        shared_stems, jaccard, q_hl, t_hl = highlight_greek_overlap(q, hit.text)
        out.append(
            ParallelHit(
                source=hit.source,
                doc_id=hit.doc_id,
                ref=hit.ref,
                text=hit.text,
                snippet=hit.snippet,
                similarity=hit.score,
                shared_stems=shared_stems,
                query_highlights=q_hl,
                target_highlights=t_hl,
                lexical_overlap=jaccard,
                meta=dict(hit.meta),
            )
        )
        if k > 0 and len(out) >= k:
            break
    return out
