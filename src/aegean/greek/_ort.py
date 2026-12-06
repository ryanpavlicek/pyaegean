"""Shared ONNX Runtime execution-provider selection for the neural backends.

Both neural sessions (the joint pipeline in `aegean.greek.joint` and the GreTa
lemmatizer in `aegean.greek.neural_lemmatizer`) build their ``InferenceSession``
through `resolve_providers`, so provider policy (the ``PYAEGEAN_ORT_PROVIDERS``
override, GPU auto-detection, and the CPU fallback) cannot drift between them.

The published benchmark numbers (``docs/benchmarks.md``) are measured on CPU
(``CPUExecutionProvider``); GPU execution is a throughput convenience only. The
shipped models are int8-quantized, and quantized ops may partition only partially
onto a GPU provider (onnxruntime assigns the unsupported nodes back to CPU).
"""

from __future__ import annotations

import os

from typing import Any

__all__ = [
    "configure_session_options",
    "resolve_intra_op_threads",
    "resolve_providers",
]

_ENV = "PYAEGEAN_ORT_PROVIDERS"
_INTRA_OP_ENV = "PYAEGEAN_ORT_INTRA_OP_THREADS"
_CPU_MEM_ARENA_ENV = "PYAEGEAN_ORT_CPU_MEM_ARENA"
_DEFAULT_MAX_INTRA_OP_THREADS = 4

# Auto-detect preference order. TensorrtExecutionProvider is deliberately absent:
# CUDA wheels list it even when no usable TensorRT install exists, so it is only
# ever selected through an explicit PYAEGEAN_ORT_PROVIDERS override.
_PREFERRED = ("CUDAExecutionProvider", "DmlExecutionProvider")
_CPU = "CPUExecutionProvider"


def resolve_intra_op_threads() -> int | None:
    """Optional positive integer override for ONNX Runtime ``intra_op_num_threads``.

    Returns ``None`` when ``PYAEGEAN_ORT_INTRA_OP_THREADS`` is unset or blank, letting
    `configure_session_options` apply its bounded default. A non-integer or non-positive
    value raises ``ValueError`` naming the environment variable.
    """
    raw = os.environ.get(_INTRA_OP_ENV)
    if raw is None or not raw.strip():
        return None
    stripped = raw.strip()
    try:
        value = int(stripped)
    except ValueError as exc:
        raise ValueError(
            f"{_INTRA_OP_ENV} must be a positive integer, got {raw!r}"
        ) from exc
    if value < 1:
        raise ValueError(f"{_INTRA_OP_ENV} must be a positive integer, got {raw!r}")
    return value


def _cpu_mem_arena_enabled() -> bool:
    raw = os.environ.get(_CPU_MEM_ARENA_ENV)
    if raw is None:
        return False
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def configure_session_options(opts: Any) -> Any:
    """Apply shared ONNX Runtime session options for bounded memory and responsive CPU usage.

    Disables ONNX Runtime's non-shrinking CPU BFC memory arena and static memory-pattern
    cache by default (set ``PYAEGEAN_ORT_CPU_MEM_ARENA=1`` to opt back in), disables
    busy-spinning on intra-op worker threads, and caps unset default CPU threads at 4 so
    interactive sessions stay responsive without ballooning RSS across variable-length
    sentences. Explicit ``PYAEGEAN_ORT_INTRA_OP_THREADS`` overrides are always honored.
    """
    opts.log_severity_level = 3
    use_arena = _cpu_mem_arena_enabled()
    opts.enable_cpu_mem_arena = use_arena
    opts.enable_mem_pattern = use_arena
    add_cfg = getattr(opts, "add_session_config_entry", None)
    if callable(add_cfg):
        try:
            add_cfg("session.intra_op.allow_spinning", "0")
        except Exception:
            pass
    threads = resolve_intra_op_threads()
    if threads is not None:
        opts.intra_op_num_threads = threads
    else:
        cpu_n = os.cpu_count() or 1
        opts.intra_op_num_threads = max(1, min(_DEFAULT_MAX_INTRA_OP_THREADS, cpu_n))
    return opts


def resolve_providers() -> list[str]:
    """The ONNX Runtime execution providers a neural session should use.

    ``PYAEGEAN_ORT_PROVIDERS`` (comma-separated provider names, e.g.
    ``CUDAExecutionProvider,CPUExecutionProvider``) is exact user intent: each name
    is validated against the installed onnxruntime's available providers and the
    list is passed through as given; nothing is appended, so naming a GPU provider
    without ``CPUExecutionProvider`` runs GPU-only. An unknown or unavailable name,
    or a value that names no providers at all, raises ``ValueError`` listing what
    this install offers (instead of a cryptic onnxruntime failure later).

    Without the override, auto-detect: prefer ``CUDAExecutionProvider``, then
    ``DmlExecutionProvider`` (DirectML) when available, always ending with
    ``CPUExecutionProvider`` as the fallback. ``TensorrtExecutionProvider`` is never
    auto-selected. On a plain CPU wheel this resolves to exactly
    ``["CPUExecutionProvider"]``, the configuration every published benchmark
    number is measured on; GPU execution is a throughput convenience, and the
    int8-quantized models may partition only partially onto a GPU provider."""
    import onnxruntime as ort  # the [neural] extra; lazy so `import aegean` stays clean

    available = list(ort.get_available_providers())
    override = os.environ.get(_ENV)
    if override is not None:
        wanted = [p.strip() for p in override.split(",") if p.strip()]
        if not wanted:
            raise ValueError(
                f"{_ENV} is set but names no providers; "
                f"available providers: {', '.join(available)}"
            )
        unknown = [p for p in wanted if p not in available]
        if unknown:
            raise ValueError(
                f"{_ENV} requests execution provider(s) not available in this "
                f"onnxruntime install: {', '.join(unknown)}; "
                f"available providers: {', '.join(available)}"
            )
        return wanted
    out = [p for p in _PREFERRED if p in available]
    if _CPU not in out:
        out.append(_CPU)
    return out
