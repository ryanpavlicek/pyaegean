"""Exploratory length-constrained Ancient Greek epigraphic and papyrological lacuna restoration.

Serves the opt-in ``[neural]`` ``grc-restore-v1`` model (torch-free two-graph ONNX,
``~128 MiB`` download) for probabilistic character-level restoration of damaged Ancient
Greek inscriptions and papyri:

- **Exact-length restoration** (:func:`restore_lacuna`, :func:`restore_leiden`) over
  lacunae of ``1`` to ``20`` NFC Greek characters, enforcing ``100%`` exact character-length
  compliance through length-conditioned countdown decoding and constrained beam search.
- **Two-stream GreBerta-512 + Character-Boundary architecture**: runs ``encoder.onnx``
  once per lacuna over surrounding Greek context plus a 97-character local boundary window
  (48 characters on each side of the break) with direct boundary-edge conditioning, then
  runs ``decoder.onnx`` across ``L`` fast autoregressive beam steps.
- **Polytonic and diplomatic stone Greek**: supports polytonic papyri (DDbDP), polytonic
  epigraphy (I.Sicily, IOSPE, Aphrodisias, EDH), and unaccented uppercase diplomatic
  inscriptions (via ``domain="diplomatic_upper"`` and :func:`make_diplomatic_uppercase`).
- **Mandatory exploratory provenance**: every returned candidate and result carries
  ``exploratory=True`` and :data:`EXPLORATORY_RESTORATION_NOTE`. Neural restorations are
  probabilistic hypotheses conditioned on character count and surrounding context, never
  attested ancient readings.

Zero heavy third-party dependencies are imported at module load time (``numpy``,
``onnxruntime``, and ``tokenizers`` load lazily on use), keeping ``import aegean``
instant and Pyodide-safe.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import math
import os
import re
import threading
import unicodedata
from collections.abc import Callable, Mapping, Sequence
from contextlib import nullcontext
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from . import _ort

__all__ = [
    "CONTEXT_GAP_TOKEN",
    "DEFAULT_BEAM_SIZE",
    "DEFAULT_TOP_K",
    "EXPLORATORY_RESTORATION_NOTE",
    "MAX_LACUNA_LENGTH",
    "RESTORE_DATASET",
    "RESTORE_DOMAINS",
    "GreekRestoreVocab",
    "GreekRestorer",
    "RestorationCandidate",
    "RestorationResult",
    "RestoreBundleError",
    "RestoreManifest",
    "RestorerNotLoadedError",
    "disable_restorer",
    "fold_greek_epigraphic",
    "get_restorer",
    "length_constrained_beam_search",
    "make_diplomatic_uppercase",
    "parse_leiden_lacuna",
    "restore_backend_info",
    "restore_lacuna",
    "restore_leiden",
    "use_restorer",
]

RESTORE_DATASET: str = "grc-restore"
RESTORE_DOMAINS: tuple[str, ...] = ("unknown", "papyrus", "epigraphy", "diplomatic_upper")
_DOMAIN_TO_ID: dict[str, int] = {
    "unknown": 0,
    "papyrus": 1,
    "epigraphy": 2,
    "diplomatic_upper": 3,
}
DEFAULT_BEAM_SIZE: int = 5
DEFAULT_TOP_K: int = 5
MAX_LACUNA_LENGTH: int = 20
CONTEXT_GAP_TOKEN: str = "[…]"
EXPLORATORY_RESTORATION_NOTE: str = (
    "EXPLORATORY: grc-restore-v1 outputs are probabilistic lacuna restoration hypotheses "
    "conditioned on character length, never attested epigraphic or papyrological readings."
)

_MANIFEST_FORMAT: str = "pyaegean-grc-restore-onnx/1"
_ENV_RESTORE_DIR: str = "PYAEGEAN_GRC_RESTORE_DIR"

_PAD_ID: int = 0
_BOS_ID: int = 1
_GAP_ID: int = 4
_BOUNDARY_SEP_ID: int = 5
_UNK_ID: int = 3

# Matches exact Leiden dot-count lacunae like ``[.....]`` or explicit numeric counts
# like ``[5]`` or ``[..5..]`` while leaving ``[…]`` (U+2026 context gap) intact.
_LEIDEN_LACUNA_RE = re.compile(r"\[(\.+|\.{0,3}(\d{1,2})\.{0,3})\]")


class RestorerNotLoadedError(RuntimeError):
    """Raised when lacuna restoration requires the ``[neural]`` extra or an unloaded restorer."""


class RestoreBundleError(RuntimeError):
    """Raised when a ``grc-restore`` ONNX model bundle fails manifest or SHA-256 verification."""


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _canonical_json_sha256(obj: dict[str, Any]) -> str:
    payload = {k: v for k, v in obj.items() if k != "manifest_sha256"}
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode(
        "utf-8"
    )
    return hashlib.sha256(raw).hexdigest()


def fold_greek_epigraphic(text: str) -> str:
    """Fold Greek text to uppercase, diacritic-stripped, sigma-unified stone form.

    Preserves exact 1-to-1 NFC character length for canonical Ancient Greek letters,
    spaces, and elision apostrophes (converting final and lunate sigma to ``Σ``).
    """
    if not text:
        return ""
    out: list[str] = []
    for ch in unicodedata.normalize("NFC", text):
        if ch in (" ", "’"):
            out.append(ch)
            continue
        decomp = unicodedata.normalize("NFD", ch)
        base = "".join(c for c in decomp if unicodedata.combining(c) == 0)
        if not base:
            continue
        b0 = base[0].upper()
        if b0 in ("ς", "Ϲ", "ϲ"):
            b0 = "Σ"
        out.append(b0)
    return "".join(out)


def make_diplomatic_uppercase(text: str) -> str:
    """Convert Greek text to diplomatic uppercase stone form while preserving ``[…]`` gaps."""
    if not text:
        return ""
    parts = text.split(CONTEXT_GAP_TOKEN)
    return CONTEXT_GAP_TOKEN.join(fold_greek_epigraphic(part) for part in parts)


def parse_leiden_lacuna(
    masked_text: str,
    *,
    max_lacuna_length: int = MAX_LACUNA_LENGTH,
) -> tuple[str, str, int]:
    """Parse a Leiden-bracketed lacuna string into ``(left_context, right_context, length)``.

    Accepts exact dot-count brackets (e.g. ``"ἔδοξεν τῇ βουλῇ [.......] δήμῳ"`` for
    7 characters) as well as explicit numeric counts (``"[7]"`` or ``"[..7..]"``).
    Additional unspecified breaks in surrounding context may be marked with ``[…]``
    (Unicode horizontal ellipsis U+2026), which is preserved verbatim in context.

    Raises :class:`ValueError` if zero or multiple target lacunae are present, or if
    the requested length falls outside ``[1, max_lacuna_length]``.
    """
    if not isinstance(masked_text, str) or not masked_text.strip():
        raise ValueError("masked_text must be a non-empty string containing a Leiden lacuna")
    text = unicodedata.normalize("NFC", masked_text)
    matches = list(_LEIDEN_LACUNA_RE.finditer(text))
    if len(matches) == 0:
        raise ValueError(
            "no exact-length Leiden lacuna found; mark missing characters with ASCII dots "
            "such as '[.....]' (5 chars) or an explicit count such as '[..5..]'."
        )
    if len(matches) > 1:
        raise ValueError(
            f"expected exactly one target lacuna, found {len(matches)}; mark other "
            f"unspecified breaks in surrounding context with {CONTEXT_GAP_TOKEN!r}."
        )
    m = matches[0]
    inner = m.group(1)
    num_group = m.group(2)
    lacuna_length = int(num_group) if num_group is not None else len(inner)
    if not (1 <= lacuna_length <= max_lacuna_length):
        raise ValueError(
            f"lacuna length {lacuna_length} is outside supported range [1, {max_lacuna_length}]"
        )
    left_context = text[: m.start()]
    right_context = text[m.end() :]
    if not (left_context.strip() or right_context.strip()):
        raise ValueError("provide Greek context on at least one side of the lacuna")
    return left_context, right_context, lacuna_length


class GreekRestoreVocab:
    """Canonical NFC polytonic Ancient Greek character vocabulary for ``grc-restore-v1``."""

    def __init__(self, tokens: Sequence[str], output_end_exclusive: int) -> None:
        self.id_to_token: tuple[str, ...] = tuple(tokens)
        self.token_to_id: dict[str, int] = {tok: idx for idx, tok in enumerate(self.id_to_token)}
        self.output_start_id: int = 6
        self.output_end_exclusive: int = int(output_end_exclusive)
        if not (0 < self.output_start_id < self.output_end_exclusive <= len(self.id_to_token)):
            raise RestoreBundleError(
                f"invalid char_vocab output range [{self.output_start_id}, "
                f"{self.output_end_exclusive}) for vocab size {len(self.id_to_token)}"
            )
        self.allowed_output_ids: tuple[int, ...] = tuple(
            range(self.output_start_id, self.output_end_exclusive)
        )
        self.allowed_output_chars: frozenset[str] = frozenset(
            self.id_to_token[i] for i in self.allowed_output_ids
        )

    @property
    def size(self) -> int:
        return len(self.id_to_token)

    def decode_ids(self, ids: Sequence[int]) -> str:
        """Decode output-allowed character IDs back into an NFC Greek string."""
        parts: list[str] = []
        for tid in ids:
            idx = int(tid)
            if not (self.output_start_id <= idx < self.output_end_exclusive):
                raise ValueError(f"decoded non-output token id {idx}")
            parts.append(self.id_to_token[idx])
        return "".join(parts)

    def encode_context_segment(self, text: str) -> list[int]:
        """Encode a context string to character IDs, mapping ``[…]`` to the gap token."""
        nfc = unicodedata.normalize("NFC", text)
        ids: list[int] = []
        i = 0
        n = len(nfc)
        gap_len = len(CONTEXT_GAP_TOKEN)
        while i < n:
            if nfc.startswith(CONTEXT_GAP_TOKEN, i):
                ids.append(_GAP_ID)
                i += gap_len
                continue
            ids.append(self.token_to_id.get(nfc[i], _UNK_ID))
            i += 1
        return ids

    def encode_boundary_window(
        self,
        left_context: str,
        right_context: str,
        *,
        side_chars: int = 48,
    ) -> tuple[list[int], list[int]]:
        """Encode fixed-width ``(left_tail, <BOUNDARY_SEP>, right_head)`` character tensors."""
        left_ids = self.encode_context_segment(left_context)[-side_chars:]
        right_ids = self.encode_context_segment(right_context)[:side_chars]

        left_pad = side_chars - len(left_ids)
        right_pad = side_chars - len(right_ids)
        ids = (
            [_PAD_ID] * left_pad
            + left_ids
            + [_BOUNDARY_SEP_ID]
            + right_ids
            + [_PAD_ID] * right_pad
        )
        mask = [0] * left_pad + [1] * len(left_ids) + [1] + [1] * len(right_ids) + [0] * right_pad
        return ids, mask

    @classmethod
    def load(cls, path: Path | str) -> GreekRestoreVocab:
        p = Path(path)
        try:
            payload = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise RestoreBundleError(f"could not parse char_vocab.json at {p}: {exc}") from exc
        if not isinstance(payload, dict) or not isinstance(payload.get("tokens"), list):
            raise RestoreBundleError(f"malformed char_vocab.json at {p}")
        return cls(
            tokens=[str(t) for t in payload["tokens"]],
            output_end_exclusive=int(payload["output_end_exclusive"]),
        )


@dataclass(frozen=True, slots=True)
class RestoreManifest:
    """Validated metadata and cryptographic hashes for a ``grc-restore`` ONNX bundle."""

    format: str
    model_id: str
    architecture: str
    use_edge_ctx: bool
    exploratory: bool
    exploratory_note: str
    max_bpe_length: int
    boundary_side_chars: int
    max_lacuna_length: int
    bpe_mask_token: str
    d_model: int
    n_heads: int
    num_char_enc_layers: int
    num_dec_layers: int
    char_vocab_size: int
    output_vocab_size: int
    temperature: float
    domains: dict[str, int]
    quantization: dict[str, Any]
    files: dict[str, str]
    manifest_sha256: str
    dataset_receipt_sha256: str
    bundle_dir: Path

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["bundle_dir"] = str(self.bundle_dir)
        return d

    @classmethod
    def load(cls, model_dir: Path, *, verify_sha256: bool = True) -> RestoreManifest:
        """Load and validate ``manifest.json`` and all four required bundle files."""
        manifest_path = model_dir / "manifest.json"
        if not manifest_path.is_file():
            raise RestoreBundleError(
                f"missing manifest.json in {model_dir}; re-fetch with "
                f"`aegean library remove {RESTORE_DATASET}` and `aegean library install {RESTORE_DATASET}`."
            )
        try:
            raw = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise RestoreBundleError(f"could not parse {manifest_path}: {exc}") from exc
        if not isinstance(raw, dict):
            raise RestoreBundleError(f"manifest.json in {model_dir} must be a JSON object")

        fmt = str(raw.get("format") or "")
        if fmt != _MANIFEST_FORMAT:
            raise RestoreBundleError(
                f"unsupported grc-restore manifest format {fmt!r}; expected {_MANIFEST_FORMAT!r}"
            )
        model_id = str(raw.get("model_id") or "").strip()
        if not model_id:
            raise RestoreBundleError("manifest.json is missing a non-empty 'model_id'")

        max_bpe = int(raw.get("max_bpe_length") or 0)
        side_chars = int(raw.get("boundary_side_chars") or 0)
        max_lac = int(raw.get("max_lacuna_length") or 0)
        char_v = int(raw.get("char_vocab_size") or 0)
        out_v = int(raw.get("output_vocab_size") or 0)
        if min(max_bpe, side_chars, max_lac, char_v, out_v) <= 0:
            raise RestoreBundleError(
                f"manifest.json has invalid dimensions: max_bpe={max_bpe}, "
                f"side_chars={side_chars}, max_lac={max_lac}, vocab={char_v}/{out_v}"
            )

        required_files = ("encoder.onnx", "decoder.onnx", "tokenizer.json", "char_vocab.json")
        raw_files = raw.get("files")
        files_map: dict[str, str] = (
            {str(k): str(v).strip().lower() for k, v in raw_files.items()}
            if isinstance(raw_files, dict)
            else {}
        )
        for fname in required_files:
            fp = model_dir / fname
            if not fp.is_file():
                raise RestoreBundleError(f"missing {fname} in {model_dir}")
            if verify_sha256:
                expected = files_map.get(fname, "")
                if not expected:
                    raise RestoreBundleError(
                        f"manifest.json in {model_dir} is missing SHA-256 entry for {fname}"
                    )
                actual = _sha256_file(fp)
                if actual != expected:
                    raise RestoreBundleError(
                        f"{fname} SHA-256 mismatch in {model_dir}: expected {expected}, "
                        f"got {actual}. Run `aegean library remove {RESTORE_DATASET}` and re-fetch."
                    )

        man_sha = str(raw.get("manifest_sha256") or "").strip().lower()
        if verify_sha256 and man_sha:
            actual_man = _canonical_json_sha256(raw)
            if actual_man != man_sha:
                raise RestoreBundleError(
                    f"manifest.json integrity check failed in {model_dir}: "
                    f"expected {man_sha}, got {actual_man}"
                )

        raw_domains = raw.get("domains")
        domains = (
            {str(k): int(v) for k, v in raw_domains.items()}
            if isinstance(raw_domains, dict) and raw_domains
            else dict(_DOMAIN_TO_ID)
        )
        raw_quant = raw.get("quantization")
        quantization = dict(raw_quant) if isinstance(raw_quant, dict) else {}

        return cls(
            format=fmt,
            model_id=model_id,
            architecture=str(raw.get("architecture") or ""),
            use_edge_ctx=bool(raw.get("use_edge_ctx", False)),
            exploratory=True,
            exploratory_note=str(raw.get("exploratory_note") or EXPLORATORY_RESTORATION_NOTE),
            max_bpe_length=max_bpe,
            boundary_side_chars=side_chars,
            max_lacuna_length=max_lac,
            bpe_mask_token=str(raw.get("bpe_mask_token") or "<mask>"),
            d_model=int(raw.get("d_model") or 384),
            n_heads=int(raw.get("n_heads") or 6),
            num_char_enc_layers=int(raw.get("num_char_enc_layers") or 3),
            num_dec_layers=int(raw.get("num_dec_layers") or 4),
            char_vocab_size=char_v,
            output_vocab_size=out_v,
            temperature=float(raw.get("temperature") or 1.0),
            domains=domains,
            quantization=quantization,
            files=files_map,
            manifest_sha256=man_sha,
            dataset_receipt_sha256=str(raw.get("dataset_receipt_sha256") or ""),
            bundle_dir=model_dir,
        )


@dataclass(frozen=True, slots=True)
class RestorationCandidate:
    """One ranked exact-length exploratory lacuna restoration hypothesis."""

    text: str
    log_prob: float
    per_char_log_prob: float
    confidence: float
    lacuna_length: int
    exploratory: bool = True
    exploratory_note: str = EXPLORATORY_RESTORATION_NOTE

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class RestorationResult:
    """Complete exploratory restoration output for one epigraphic or papyrological lacuna."""

    left_context: str
    right_context: str
    lacuna_length: int
    domain: str
    beam_size: int
    model_id: str
    candidates: tuple[RestorationCandidate, ...]
    exploratory: bool = True
    exploratory_note: str = EXPLORATORY_RESTORATION_NOTE

    @property
    def masked_text(self) -> str:
        """Return the Leiden dot-bracketed query text."""
        return f"{self.left_context}[{'.' * self.lacuna_length}]{self.right_context}"

    @property
    def top(self) -> RestorationCandidate | None:
        """Return the highest-ranked restoration hypothesis, if any."""
        return self.candidates[0] if self.candidates else None

    def format_leiden(self, rank: int = 0) -> str:
        """Format the ``rank``-th hypothesis inline inside Leiden restoration brackets."""
        if not (0 <= rank < len(self.candidates)):
            raise IndexError(f"candidate rank {rank} out of range (count={len(self.candidates)})")
        return f"{self.left_context}[{self.candidates[rank].text}]{self.right_context}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "masked_text": self.masked_text,
            "left_context": self.left_context,
            "right_context": self.right_context,
            "lacuna_length": self.lacuna_length,
            "domain": self.domain,
            "beam_size": self.beam_size,
            "model_id": self.model_id,
            "exploratory": self.exploratory,
            "exploratory_note": self.exploratory_note,
            "candidates": [
                {**c.to_dict(), "leiden_preview": f"{self.left_context}[{c.text}]{self.right_context}"}
                for c in self.candidates
            ],
        }


def length_constrained_beam_search(
    step_logits_fn: Callable[[Any], Any],
    vocab: GreekRestoreVocab,
    lacuna_length: int,
    *,
    beam_size: int = DEFAULT_BEAM_SIZE,
    top_k: int = DEFAULT_TOP_K,
    temperature: float = 1.0,
) -> tuple[RestorationCandidate, ...]:
    """Run exact-length deterministic beam search over any step-logits callable.

    Non-output special tokens and context punctuation are masked to ``-1e9`` before
    log-softmax, and exactly ``lacuna_length`` decoding steps run, guaranteeing ``100%``
    exact NFC character-length compliance.
    """
    try:
        import numpy as np
    except ModuleNotFoundError as exc:  # pragma: no cover - import guard
        raise RestorerNotLoadedError(
            "Greek lacuna restoration requires the optional [neural] dependencies: "
            'pip install "pyaegean[neural]"'
        ) from exc

    if lacuna_length < 1:
        raise ValueError(f"lacuna_length must be >= 1, got {lacuna_length}")
    if beam_size < 1 or beam_size > 32:
        raise ValueError(f"beam_size must be between 1 and 32, got {beam_size}")
    if top_k < 1:
        raise ValueError(f"top_k must be >= 1, got {top_k}")

    eff_beam = max(int(beam_size), int(top_k))
    temp = max(0.05, float(temperature))

    allowed_mask = np.zeros(vocab.size, dtype=bool)
    allowed_mask[vocab.output_start_id : vocab.output_end_exclusive] = True
    n_allowed = int(np.sum(allowed_mask))

    seq_ids = np.full((1, 1), _BOS_ID, dtype=np.int64)
    beam_scores = np.zeros((1,), dtype=np.float64)

    for _step in range(lacuna_length):
        logits = np.asarray(step_logits_fn(seq_ids), dtype=np.float64)
        if logits.ndim != 2 or logits.shape[1] != vocab.size:
            raise ValueError(f"unexpected logits shape {logits.shape}; expected [B, {vocab.size}]")
        if not np.all(np.isfinite(logits)):
            raise RuntimeError(
                "ONNX restoration decoder returned non-finite logits (NaN/Inf); "
                "retry with PYAEGEAN_ORT_PROVIDERS=CPUExecutionProvider."
            )

        scaled = logits / temp
        scaled[:, ~allowed_mask] = -1e9
        max_l = np.max(scaled, axis=-1, keepdims=True)
        log_probs = scaled - max_l - np.log(np.sum(np.exp(scaled - max_l), axis=-1, keepdims=True))

        cand_scores = beam_scores[:, None] + log_probs
        b_cur, v_size = cand_scores.shape
        flat = cand_scores.reshape(-1)
        k_take = min(eff_beam, n_allowed * b_cur)
        top_flat = np.argsort(-flat, kind="mergesort")[:k_take]

        next_seqs = np.empty((k_take, seq_ids.shape[1] + 1), dtype=np.int64)
        next_scores = np.empty((k_take,), dtype=np.float64)
        for rank, flat_idx in enumerate(top_flat):
            parent = int(flat_idx // v_size)
            tok_id = int(flat_idx % v_size)
            next_seqs[rank, :-1] = seq_ids[parent]
            next_seqs[rank, -1] = tok_id
            next_scores[rank] = float(flat[flat_idx])
        seq_ids = next_seqs
        beam_scores = next_scores

    final_k = min(int(top_k), seq_ids.shape[0])
    top_scores = beam_scores[:final_k]
    max_sc = float(np.max(top_scores))
    probs = np.exp(np.clip(top_scores - max_sc, -60.0, 0.0))
    probs = probs / max(1e-12, float(np.sum(probs)))

    results: list[RestorationCandidate] = []
    for i in range(final_k):
        tok_ids = seq_ids[i, 1:].tolist()
        text = vocab.decode_ids(tok_ids)
        if len(text) != lacuna_length:
            raise RuntimeError(
                f"internal length violation: decoded {len(text)} chars for lacuna_length={lacuna_length}"
            )
        lp = float(top_scores[i])
        results.append(
            RestorationCandidate(
                text=text,
                log_prob=round(lp, 6),
                per_char_log_prob=round(lp / lacuna_length, 6),
                confidence=round(float(probs[i]), 6),
                lacuna_length=lacuna_length,
                exploratory=True,
                exploratory_note=EXPLORATORY_RESTORATION_NOTE,
            )
        )
    return tuple(results)


def _resolve_bundle_dir(root: Path) -> Path:
    """Resolve flat or single-nested-directory model bundle layouts."""
    if (root / "encoder.onnx").is_file() and (root / "decoder.onnx").is_file():
        return root
    if root.is_dir():
        nested = [d for d in root.iterdir() if d.is_dir() and not d.name.startswith(".")]
        if (
            len(nested) == 1
            and (nested[0] / "encoder.onnx").is_file()
            and (nested[0] / "decoder.onnx").is_file()
        ):
            return nested[0]
    return root


class GreekRestorer:
    """Thread-safe, torch-free ONNX Runtime lacuna restorer (``grc-restore-v1``)."""

    def __init__(
        self,
        model_dir: Path | str,
        *,
        providers: list[str] | None = None,
        verify_sha256: bool = True,
    ) -> None:
        try:
            import numpy as np
            import onnxruntime as ort
            from tokenizers import Tokenizer
        except ModuleNotFoundError as exc:  # pragma: no cover - import guard
            raise RestorerNotLoadedError(
                "Greek lacuna restoration requires the optional [neural] dependencies: "
                'pip install "pyaegean[neural]"'
            ) from exc

        self._np = np
        resolved_dir = _resolve_bundle_dir(Path(model_dir))
        self.manifest = RestoreManifest.load(resolved_dir, verify_sha256=verify_sha256)
        self.vocab = GreekRestoreVocab.load(resolved_dir / "char_vocab.json")
        if self.vocab.size != self.manifest.char_vocab_size:
            raise RestoreBundleError(
                f"char_vocab.json size {self.vocab.size} does not match manifest "
                f"char_vocab_size={self.manifest.char_vocab_size}"
            )

        opts = _ort.configure_session_options(ort.SessionOptions())
        chosen_providers = list(providers) if providers is not None else _ort.resolve_providers()
        enc_path = resolved_dir / "encoder.onnx"
        dec_path = resolved_dir / "decoder.onnx"
        try:
            self._enc_sess = ort.InferenceSession(str(enc_path), opts, providers=chosen_providers)
            self._dec_sess = ort.InferenceSession(str(dec_path), opts, providers=chosen_providers)
        except Exception as exc:
            raise RestorerNotLoadedError(
                f"could not load grc-restore ONNX graphs in {resolved_dir} (onnxruntime: {exc}). "
                f"Re-fetch with `aegean library remove {RESTORE_DATASET}` and retry."
            ) from exc

        self._providers: tuple[str, ...] = tuple(self._enc_sess.get_providers())
        self._has_edge_ctx: bool = "edge_ctx" in {i.name for i in self._dec_sess.get_inputs()}

        tok_path = resolved_dir / "tokenizer.json"
        try:
            self._tok = Tokenizer.from_file(str(tok_path))
        except Exception as exc:
            raise RestorerNotLoadedError(
                f"could not load tokenizer.json at {tok_path} ({exc}); "
                'install a compatible tokenizers release with `pip install "tokenizers>=0.20,<1"`.'
            ) from exc
        if not callable(getattr(self._tok, "encode", None)):
            raise RestorerNotLoadedError(
                "incompatible tokenizers version installed (tokenizers 1.0+ removed the "
                "0.x Tokenizer.encode API); install a compatible release with: "
                'pip install "tokenizers>=0.20,<1"'
            )

        bos_id = self._tok.token_to_id("<s>")
        eos_id = self._tok.token_to_id("</s>")
        mask_id = self._tok.token_to_id(self.manifest.bpe_mask_token)
        if bos_id is None or eos_id is None or mask_id is None:
            raise RestoreBundleError(
                f"tokenizer.json in {resolved_dir} is missing required <s>, </s>, or "
                f"{self.manifest.bpe_mask_token!r} tokens"
            )
        self._bos_id: int = int(bos_id)
        self._eos_id: int = int(eos_id)
        self._mask_id: int = int(mask_id)
        self._session_lock = threading.RLock()

    def _inference_guard(self) -> Any:
        lock = getattr(self, "_session_lock", None)
        return lock if lock is not None else nullcontext()

    def info(self) -> dict[str, Any]:
        """Return runtime metadata and exploratory provenance for this restorer."""
        return {
            "model_id": self.manifest.model_id,
            "architecture": self.manifest.architecture,
            "use_edge_ctx": self.manifest.use_edge_ctx,
            "quantization": dict(self.manifest.quantization),
            "max_bpe_length": self.manifest.max_bpe_length,
            "boundary_side_chars": self.manifest.boundary_side_chars,
            "max_lacuna_length": self.manifest.max_lacuna_length,
            "temperature": self.manifest.temperature,
            "domains": list(RESTORE_DOMAINS),
            "exploratory": True,
            "exploratory_note": self.manifest.exploratory_note,
            "bundle_dir": str(self.manifest.bundle_dir),
            "providers": list(self._providers),
        }

    def _encode_bpe_pair(self, left_context: str, right_context: str) -> tuple[Any, Any]:
        np = self._np
        half_budget = max(16, (self.manifest.max_bpe_length - 3) // 2)
        self._tok.no_padding()
        self._tok.no_truncation()
        left_ids = self._tok.encode(left_context, add_special_tokens=False).ids[-half_budget:]
        right_ids = self._tok.encode(right_context, add_special_tokens=False).ids[:half_budget]
        seq = [self._bos_id, *left_ids, self._mask_id, *right_ids, self._eos_id]
        seq = seq[: self.manifest.max_bpe_length]
        ids_arr = np.asarray([seq], dtype=np.int64)
        mask_arr = np.ones_like(ids_arr, dtype=np.int64)
        return ids_arr, mask_arr

    def restore(
        self,
        left_context: str,
        right_context: str,
        lacuna_length: int,
        *,
        domain: str = "unknown",
        beam_size: int = DEFAULT_BEAM_SIZE,
        top_k: int = DEFAULT_TOP_K,
        temperature: float | None = None,
    ) -> RestorationResult:
        """Predict top-k exact-length exploratory restoration hypotheses for a lacuna."""
        if not isinstance(left_context, str) or not isinstance(right_context, str):
            raise TypeError("left_context and right_context must be strings")
        if isinstance(lacuna_length, bool) or not isinstance(lacuna_length, int):
            raise TypeError("lacuna_length must be an integer")
        if not (1 <= lacuna_length <= self.manifest.max_lacuna_length):
            raise ValueError(
                f"lacuna_length={lacuna_length} outside supported range "
                f"[1, {self.manifest.max_lacuna_length}]"
            )
        left_nfc = unicodedata.normalize("NFC", left_context)
        right_nfc = unicodedata.normalize("NFC", right_context)
        if not (left_nfc.strip() or right_nfc.strip()):
            raise ValueError("provide Greek context on at least one side of the lacuna")

        dom = str(domain or "unknown").strip().lower()
        if dom not in self.manifest.domains:
            raise ValueError(
                f"unknown domain {domain!r}; expected one of {', '.join(RESTORE_DOMAINS)}"
            )
        dom_id = int(self.manifest.domains[dom])

        if isinstance(beam_size, bool) or not (1 <= int(beam_size) <= 20):
            raise ValueError(f"beam_size must be between 1 and 20, got {beam_size}")
        if isinstance(top_k, bool) or not (1 <= int(top_k) <= 20):
            raise ValueError(f"top_k must be between 1 and 20, got {top_k}")
        eff_beam = max(int(beam_size), int(top_k))
        temp = self.manifest.temperature if temperature is None else float(temperature)
        if temp <= 0.0:
            raise ValueError(f"temperature must be > 0, got {temp}")

        np = self._np
        with self._inference_guard():
            bpe_ids, bpe_mask = self._encode_bpe_pair(left_nfc, right_nfc)
            bnd_ids_list, bnd_mask_list = self.vocab.encode_boundary_window(
                left_nfc, right_nfc, side_chars=self.manifest.boundary_side_chars
            )
            bnd_ids = np.asarray([bnd_ids_list], dtype=np.int64)
            bnd_mask = np.asarray([bnd_mask_list], dtype=np.int64)
            dom_arr = np.asarray([dom_id], dtype=np.int64)
            len_arr = np.asarray([lacuna_length], dtype=np.int64)

            enc_outs = self._enc_sess.run(
                None,
                {
                    "bpe_input_ids": bpe_ids,
                    "bpe_attention_mask": bpe_mask,
                    "boundary_char_ids": bnd_ids,
                    "boundary_char_mask": bnd_mask,
                    "domain_id": dom_arr,
                    "lacuna_length": len_arr,
                },
            )
            cross_k, cross_v, enc_mask = enc_outs[0], enc_outs[1], enc_outs[2]
            edge_ctx = enc_outs[3] if self._has_edge_ctx and len(enc_outs) >= 4 else None

            tiled_cache: dict[int, tuple[Any, Any, Any, Any, Any]] = {}

            def _step_logits(dec_input_ids: Any) -> Any:
                b_cur = int(dec_input_ids.shape[0])
                if b_cur not in tiled_cache:
                    ck_b = np.repeat(cross_k, b_cur, axis=0)
                    cv_b = np.repeat(cross_v, b_cur, axis=0)
                    em_b = np.repeat(enc_mask, b_cur, axis=0)
                    ll_b = np.full((b_cur,), lacuna_length, dtype=np.int64)
                    ec_b = np.repeat(edge_ctx, b_cur, axis=0) if edge_ctx is not None else None
                    tiled_cache[b_cur] = (ck_b, cv_b, em_b, ll_b, ec_b)
                ck_b, cv_b, em_b, ll_b, ec_b = tiled_cache[b_cur]
                feeds: dict[str, Any] = {
                    "dec_input_ids": dec_input_ids,
                    "lacuna_length": ll_b,
                    "cross_k": ck_b,
                    "cross_v": cv_b,
                    "enc_mask": em_b,
                }
                if ec_b is not None:
                    feeds["edge_ctx"] = ec_b
                logits = self._dec_sess.run(None, feeds)[0]
                return logits[:, -1, :]

            cands = length_constrained_beam_search(
                _step_logits,
                self.vocab,
                lacuna_length,
                beam_size=eff_beam,
                top_k=int(top_k),
                temperature=temp,
            )

        return RestorationResult(
            left_context=left_nfc,
            right_context=right_nfc,
            lacuna_length=lacuna_length,
            domain=dom,
            beam_size=eff_beam,
            model_id=self.manifest.model_id,
            candidates=cands,
            exploratory=True,
            exploratory_note=self.manifest.exploratory_note,
        )

    def restore_leiden(
        self,
        masked_text: str,
        *,
        domain: str = "unknown",
        beam_size: int = DEFAULT_BEAM_SIZE,
        top_k: int = DEFAULT_TOP_K,
        temperature: float | None = None,
    ) -> RestorationResult:
        """Restore a Leiden-bracketed string like ``"ἔδοξεν τῇ βουλῇ [.......] δήμῳ"``."""
        left, right, lac_len = parse_leiden_lacuna(
            masked_text, max_lacuna_length=self.manifest.max_lacuna_length
        )
        return self.restore(
            left,
            right,
            lac_len,
            domain=domain,
            beam_size=beam_size,
            top_k=top_k,
            temperature=temperature,
        )


# ── Singleton Lifecycle & Strict Offline Resolution ──────────────────────────

_RESTORER_LOCK = threading.RLock()
_ACTIVE_RESTORER: GreekRestorer | None = None


def _resolve_model_dir(
    *,
    path: Path | str | None = None,
    offline: bool = False,
    force: bool = False,
) -> Path:
    from ..data import (
        _REMOTE,
        DataNotAvailableError,
        _cache_root_readonly,
        fetch,
        present_paths,
    )

    if path is not None:
        p = Path(path)
        if not p.exists():
            raise FileNotFoundError(f"grc-restore model directory not found: {p}")
        return p

    env_dir = os.environ.get(_ENV_RESTORE_DIR, "").strip()
    if env_dir:
        p = Path(env_dir)
        if not p.exists():
            raise FileNotFoundError(f"{_ENV_RESTORE_DIR} points to missing directory: {p}")
        return p

    spec = _REMOTE.get(RESTORE_DATASET)
    if spec is None:
        raise DataNotAvailableError(
            f"dataset {RESTORE_DATASET!r} is not registered in aegean.data._REMOTE"
        )
    if offline:
        paths = present_paths(spec, _cache_root_readonly())
        if not paths:
            raise DataNotAvailableError(
                f"{RESTORE_DATASET} is not installed locally; run "
                f"`aegean library install {RESTORE_DATASET}` or omit offline=True."
            )
        return paths[0]
    return fetch(RESTORE_DATASET, force=force)


def use_restorer(
    *,
    path: Path | str | None = None,
    offline: bool = False,
    force: bool = False,
    providers: list[str] | None = None,
    verify_sha256: bool = True,
) -> GreekRestorer:
    """Load and activate the global ``grc-restore-v1`` ONNX lacuna restorer."""
    global _ACTIVE_RESTORER
    model_dir = _resolve_model_dir(path=path, offline=offline, force=force)
    restorer = GreekRestorer(model_dir, providers=providers, verify_sha256=verify_sha256)
    with _RESTORER_LOCK:
        _ACTIVE_RESTORER = restorer
    return restorer


def get_restorer(*, offline: bool = False, auto_load: bool = True) -> GreekRestorer:
    """Return the active global :class:`GreekRestorer`, loading it on demand if allowed."""
    with _RESTORER_LOCK:
        if _ACTIVE_RESTORER is not None:
            return _ACTIVE_RESTORER
    if not auto_load:
        raise RestorerNotLoadedError(
            "Greek lacuna restorer is not active; call aegean.greek.use_restorer() first."
        )
    return use_restorer(offline=offline)


def disable_restorer() -> None:
    """Release the active global :class:`GreekRestorer` instance."""
    global _ACTIVE_RESTORER
    with _RESTORER_LOCK:
        _ACTIVE_RESTORER = None


def _inspect_restore_bundle(candidate_dir: Path) -> str | None:
    """Validate cached ``grc-restore`` manifest and required files strictly offline.

    Checks manifest schema, canonical ``manifest_sha256``, presence and non-zero size
    of all four required files, and ``char_vocab.json`` validity without hashing large
    ONNX weights or constructing ONNX Runtime sessions.
    """
    bundle_dir = _resolve_bundle_dir(candidate_dir)
    if not bundle_dir.is_dir():
        return f"grc-restore path {bundle_dir} is not a directory"
    try:
        manifest = RestoreManifest.load(bundle_dir, verify_sha256=False)
    except RestoreBundleError as exc:
        return str(exc)
    manifest_path = bundle_dir / "manifest.json"
    try:
        raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return f"could not parse {manifest_path}: {exc}"
    man_sha = str(raw.get("manifest_sha256") or "").strip().lower()
    if man_sha:
        actual_man = _canonical_json_sha256(raw)
        if actual_man != man_sha:
            return (
                f"manifest.json integrity check failed in {bundle_dir}: "
                f"expected {man_sha}, got {actual_man}"
            )
    for fname in ("encoder.onnx", "decoder.onnx", "tokenizer.json", "char_vocab.json"):
        fp = bundle_dir / fname
        try:
            if not fp.is_file() or fp.stat().st_size <= 0:
                return f"invalid or empty {fname} in {bundle_dir}"
        except OSError as exc:
            return f"could not stat {fname} in {bundle_dir}: {exc}"
    try:
        vocab = GreekRestoreVocab.load(bundle_dir / "char_vocab.json")
    except RestoreBundleError as exc:
        return str(exc)
    if vocab.size != manifest.char_vocab_size:
        return (
            f"char_vocab.json size {vocab.size} disagrees with manifest "
            f"char_vocab_size {manifest.char_vocab_size}"
        )
    return None


def restore_backend_info(*, cache_root: Path | None = None) -> dict[str, Any]:
    """Return offline environment and activation status for ``grc-restore-v1``."""
    from ..data import _REMOTE, _cache_root_readonly, present_paths

    missing_extras = [
        mod
        for mod in ("onnxruntime", "tokenizers", "numpy")
        if importlib.util.find_spec(mod) is None
    ]
    spec = _REMOTE.get(RESTORE_DATASET)
    env_dir = os.environ.get(_ENV_RESTORE_DIR, "").strip()
    found_paths: list[str] = []
    candidate_dir: Path | None = None
    error: str | None = None
    if env_dir:
        p = Path(env_dir)
        if p.exists():
            candidate_dir = p
            found_paths = [str(p)]
        else:
            error = f"{_ENV_RESTORE_DIR} points to missing directory: {p}"
    elif spec is not None:
        try:
            paths = present_paths(spec, _cache_root_readonly(cache_root))
        except OSError as exc:
            paths = []
            error = str(exc)
        if paths:
            candidate_dir = paths[0]
            found_paths = [str(p) for p in paths]
    else:
        error = f"dataset {RESTORE_DATASET!r} is not registered"

    downloaded = False
    if candidate_dir is not None:
        bundle_err = _inspect_restore_bundle(candidate_dir)
        if bundle_err is None:
            downloaded = True
        else:
            error = bundle_err
    elif error is None:
        error = f"{RESTORE_DATASET} is not cached locally"

    with _RESTORER_LOCK:
        active = _ACTIVE_RESTORER

    if missing_extras and error is None:
        error = f"missing optional dependencies: {', '.join(missing_extras)}"
    elif active is not None and not missing_extras:
        error = None

    payload: dict[str, Any] = {
        "active": active is not None,
        "dataset": RESTORE_DATASET,
        "extras_installed": not missing_extras,
        "missing_extras": missing_extras,
        "model_downloaded": downloaded,
        "ready_offline": (not missing_extras) and (active is not None or downloaded),
        "paths": found_paths,
        "error": error,
        "max_lacuna_length": MAX_LACUNA_LENGTH,
        "domains": list(RESTORE_DOMAINS),
        "exploratory": True,
        "exploratory_note": EXPLORATORY_RESTORATION_NOTE,
        "install_hint": (
            'pip install "pyaegean[neural]" && aegean library install grc-restore'
            if missing_extras
            else "aegean library install grc-restore"
            if not downloaded
            else ""
        ),
    }
    if active is not None:
        payload["model"] = active.info()
    return payload


def _validate_restore_args(
    left_context: str,
    right_context: str,
    lacuna_length: int,
    *,
    domain: str,
    beam_size: int,
    top_k: int,
    temperature: float | None,
    max_lacuna_length: int = MAX_LACUNA_LENGTH,
    domains: Mapping[str, int] = _DOMAIN_TO_ID,
) -> None:
    if not isinstance(left_context, str) or not isinstance(right_context, str):
        raise TypeError("left_context and right_context must be strings")
    if isinstance(lacuna_length, bool) or not isinstance(lacuna_length, int):
        raise TypeError("lacuna_length must be an integer")
    if not (1 <= lacuna_length <= max_lacuna_length):
        raise ValueError(
            f"lacuna_length={lacuna_length} outside supported range [1, {max_lacuna_length}]"
        )
    left_nfc = unicodedata.normalize("NFC", left_context)
    right_nfc = unicodedata.normalize("NFC", right_context)
    if not (left_nfc.strip() or right_nfc.strip()):
        raise ValueError("provide Greek context on at least one side of the lacuna")
    dom = str(domain or "unknown").strip().lower()
    if dom not in domains:
        raise ValueError(
            f"unknown domain {domain!r}; expected one of {', '.join(RESTORE_DOMAINS)}"
        )
    if isinstance(beam_size, bool) or not isinstance(beam_size, int) or not (1 <= beam_size <= 20):
        raise ValueError(f"beam_size must be between 1 and 20, got {beam_size}")
    if isinstance(top_k, bool) or not isinstance(top_k, int) or not (1 <= top_k <= 20):
        raise ValueError(f"top_k must be between 1 and 20, got {top_k}")
    if temperature is not None:
        if isinstance(temperature, bool) or not isinstance(temperature, (int, float)):
            raise ValueError(f"temperature must be > 0, got {temperature!r}")
        if not math.isfinite(float(temperature)) or float(temperature) <= 0.0:
            raise ValueError(f"temperature must be > 0, got {temperature}")


def restore_lacuna(
    left_context: str,
    right_context: str,
    lacuna_length: int,
    *,
    domain: str = "unknown",
    beam_size: int = DEFAULT_BEAM_SIZE,
    top_k: int = DEFAULT_TOP_K,
    temperature: float | None = None,
    offline: bool = False,
    restorer: GreekRestorer | None = None,
) -> RestorationResult:
    """Restore an exact-length Ancient Greek lacuna between ``left_context`` and ``right_context``.

    All returned hypotheses are explicitly marked ``exploratory=True`` (probabilistic
    restoration suggestions conditioned on character count, never attested readings).
    """
    max_len = restorer.manifest.max_lacuna_length if restorer is not None else MAX_LACUNA_LENGTH
    domains = restorer.manifest.domains if restorer is not None else _DOMAIN_TO_ID
    _validate_restore_args(
        left_context,
        right_context,
        lacuna_length,
        domain=domain,
        beam_size=beam_size,
        top_k=top_k,
        temperature=temperature,
        max_lacuna_length=max_len,
        domains=domains,
    )
    r = restorer if restorer is not None else get_restorer(offline=offline)
    return r.restore(
        left_context,
        right_context,
        lacuna_length,
        domain=domain,
        beam_size=beam_size,
        top_k=top_k,
        temperature=temperature,
    )


def restore_leiden(
    masked_text: str,
    *,
    domain: str = "unknown",
    beam_size: int = DEFAULT_BEAM_SIZE,
    top_k: int = DEFAULT_TOP_K,
    temperature: float | None = None,
    offline: bool = False,
    restorer: GreekRestorer | None = None,
) -> RestorationResult:
    """Restore a Leiden-bracketed Greek lacuna (e.g. ``"ἔδοξεν τῇ βουλῇ [.......] δήμῳ"``).

    All returned hypotheses are explicitly marked ``exploratory=True`` (probabilistic
    restoration suggestions conditioned on character count, never attested readings).
    """
    max_len = restorer.manifest.max_lacuna_length if restorer is not None else MAX_LACUNA_LENGTH
    domains = restorer.manifest.domains if restorer is not None else _DOMAIN_TO_ID
    left, right, lac_len = parse_leiden_lacuna(masked_text, max_lacuna_length=max_len)
    _validate_restore_args(
        left,
        right,
        lac_len,
        domain=domain,
        beam_size=beam_size,
        top_k=top_k,
        temperature=temperature,
        max_lacuna_length=max_len,
        domains=domains,
    )
    r = restorer if restorer is not None else get_restorer(offline=offline)
    return r.restore_leiden(
        masked_text,
        domain=domain,
        beam_size=beam_size,
        top_k=top_k,
        temperature=temperature,
    )
