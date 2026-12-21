"""Instance-owned Greek NLP runtime configuration.

`GreekPipeline` is the explicit owner of a neural backend and its immutable,
serializable configuration. The historical module-level API is a facade over one
replaceable default instance. Instance calls bind through a `ContextVar`, so two
pipelines can analyze concurrently without observing or mutating one another.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, replace
from pathlib import Path
from threading import RLock
from typing import TYPE_CHECKING, Any, Literal

from .model_variants import (
    NeuralVariantLabel,
    NeuralVariantUnavailableError,
    neural_variant,
    variant_registry_sha256,
)

if TYPE_CHECKING:
    from ..core.model import Token
    from .calibrate import Calibration
    from .confidence import AbstentionPolicy, CalibrationRegistry
    from .joint import LongInputMode, SentenceAnalysis, _JointModel
    from .lemma_rerank import LemmaRerankerConfig
    from .neural_contract import AnalysisReceipt
    from .pipeline import TokenRecord
    from .sentence_segmentation import SegmenterLike

__all__ = [
    "GreekPipeline",
    "GreekPipelineConfig",
    "default_pipeline",
    "load_offline_neural_pipeline",
]

_CONFIG_SCHEMA = 2
_VARIANT_LABELS = {"default", "fast", "compact", "balanced"}
_OOV_MODES = {"unique", "weighted", "custom"}
_CALIBRATION_MODES = {"inherit", "disabled", "legacy", "registry"}
_V3_MODEL_ID = "grc-joint-v3"
_V3_DATASET = "grc-joint"
_OPT_UNSET: Any = object()


def _config_sha256(value: str | None, field: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or len(value) != 64 or any(
        char not in "0123456789abcdef" for char in value
    ):
        raise TypeError(f"{field} must be a lowercase SHA-256 string or null")
    return value


@dataclass(frozen=True, slots=True)
class GreekPipelineConfig:
    """Stable configuration identity for a `GreekPipeline` instance."""

    schema_version: int
    backend: Literal["baseline", "neural"]
    model_id: str | None
    dataset: str | None
    runtime_variant: NeuralVariantLabel | None
    variant_registry_sha256: str | None
    variant_award_sha256: str | None
    qualification_sha256: str | None
    bundle_manifest_sha256: str | None
    tokenizer_revision: str | None
    annotation_profile: str
    normalization: str
    segmentation: str
    preprocessing_version: str
    execution_providers: tuple[str, ...]
    oov_reranker: str | None = None
    oov_reranker_sha256: str | None = None
    oov_reranker_config_json: str | None = None
    documentary_reconciliation: bool = False
    documentary_reconciliation_aggressive: bool = False
    documentary_lemma_rescue: bool = False
    calibration_mode: Literal["inherit", "disabled", "legacy", "registry"] = "inherit"
    calibration_sha256: str | None = None

    def __post_init__(self) -> None:
        """Normalize and validate values so direct construction stays immutable and typed."""
        if not isinstance(self.schema_version, int) or isinstance(self.schema_version, bool):
            raise TypeError("schema_version must be an integer")
        if self.schema_version != _CONFIG_SCHEMA:
            raise ValueError(
                f"unsupported Greek pipeline configuration schema {self.schema_version!r}; "
                f"expected {_CONFIG_SCHEMA}"
            )
        if self.backend not in ("baseline", "neural"):
            raise ValueError(f"invalid Greek pipeline backend {self.backend!r}")
        providers = self.execution_providers
        if isinstance(providers, list):
            providers = tuple(providers)
            object.__setattr__(self, "execution_providers", providers)
        if not isinstance(providers, tuple) or not all(
            isinstance(provider, str) and provider for provider in providers
        ):
            raise TypeError("execution_providers must be a tuple of non-empty strings")
        optional = (
            "model_id",
            "dataset",
            "runtime_variant",
            "variant_registry_sha256",
            "variant_award_sha256",
            "qualification_sha256",
            "bundle_manifest_sha256",
            "tokenizer_revision",
        )
        for field in optional:
            value = getattr(self, field)
            if value is not None and (not isinstance(value, str) or not value):
                raise TypeError(f"{field} must be a non-empty string or null")
        for field in (
            "variant_registry_sha256",
            "variant_award_sha256",
            "qualification_sha256",
            "bundle_manifest_sha256",
            "oov_reranker_sha256",
            "calibration_sha256",
        ):
            _config_sha256(getattr(self, field), field)
        required = (
            "annotation_profile",
            "normalization",
            "segmentation",
            "preprocessing_version",
        )
        for field in required:
            value = getattr(self, field)
            if not isinstance(value, str) or not value:
                raise TypeError(f"{field} must be a non-empty string")
        if self.oov_reranker is not None and self.oov_reranker not in _OOV_MODES:
            raise ValueError(f"invalid oov_reranker mode {self.oov_reranker!r}")
        if self.oov_reranker_config_json is not None and (
            not isinstance(self.oov_reranker_config_json, str)
            or not self.oov_reranker_config_json.strip()
        ):
            raise TypeError("oov_reranker_config_json must be a non-empty string or null")
        if self.oov_reranker == "custom" and self.oov_reranker_config_json is None:
            raise ValueError("custom oov_reranker requires oov_reranker_config_json")
        if self.oov_reranker is None and (
            self.oov_reranker_sha256 is not None or self.oov_reranker_config_json is not None
        ):
            raise ValueError("oov_reranker metadata requires an active oov_reranker mode")
        for bool_field in (
            "documentary_reconciliation",
            "documentary_reconciliation_aggressive",
            "documentary_lemma_rescue",
        ):
            if not isinstance(getattr(self, bool_field), bool):
                raise TypeError(f"{bool_field} must be a bool")
        if self.documentary_reconciliation_aggressive and not self.documentary_reconciliation:
            raise ValueError(
                "documentary_reconciliation_aggressive=True requires "
                "documentary_reconciliation=True"
            )
        if self.calibration_mode not in _CALIBRATION_MODES:
            raise ValueError(f"invalid calibration_mode {self.calibration_mode!r}")
        if self.calibration_mode in ("inherit", "disabled") and self.calibration_sha256 is not None:
            raise ValueError(
                f"calibration_mode={self.calibration_mode!r} cannot declare calibration_sha256"
            )
        if self.backend == "baseline":
            if any(getattr(self, field) is not None for field in optional) or providers:
                raise ValueError("a baseline pipeline cannot declare a model or execution provider")
            if (
                self.oov_reranker is not None
                or self.documentary_reconciliation
                or self.documentary_reconciliation_aggressive
                or self.documentary_lemma_rescue
            ):
                raise ValueError(
                    "a baseline pipeline cannot declare neural post-processing options"
                )
        else:
            if (
                self.model_id is None
                or self.dataset is None
                or self.runtime_variant is None
                or self.variant_registry_sha256 is None
            ):
                raise ValueError(
                    "a neural pipeline requires model_id, dataset, runtime_variant, "
                    "and variant_registry_sha256"
                )
            if self.runtime_variant not in _VARIANT_LABELS:
                raise ValueError(f"invalid neural runtime variant {self.runtime_variant!r}")
            evidence = (self.variant_award_sha256, self.qualification_sha256)
            if (evidence[0] is None) != (evidence[1] is None):
                raise ValueError("variant award and qualification hashes must appear together")
            if evidence[0] is None and (
                self.runtime_variant != "default"
                or self.model_id not in {_V3_MODEL_ID, "grc-joint-v4"}
                or self.dataset != _V3_DATASET
            ):
                raise ValueError(
                    "only the immutable grc-joint-v4/grc-joint-v3 default may omit variant award evidence"
                )

    def to_dict(self) -> dict[str, Any]:
        """Return a stable JSON-compatible representation."""
        out: dict[str, Any] = {
            "schema_version": self.schema_version,
            "backend": self.backend,
            "model_id": self.model_id,
            "dataset": self.dataset,
            "runtime_variant": self.runtime_variant,
            "variant_registry_sha256": self.variant_registry_sha256,
            "variant_award_sha256": self.variant_award_sha256,
            "qualification_sha256": self.qualification_sha256,
            "bundle_manifest_sha256": self.bundle_manifest_sha256,
            "tokenizer_revision": self.tokenizer_revision,
            "annotation_profile": self.annotation_profile,
            "normalization": self.normalization,
            "segmentation": self.segmentation,
            "preprocessing_version": self.preprocessing_version,
            "execution_providers": list(self.execution_providers),
        }
        if self.oov_reranker is not None:
            out["oov_reranker"] = self.oov_reranker
        if self.oov_reranker_sha256 is not None:
            out["oov_reranker_sha256"] = self.oov_reranker_sha256
        if self.oov_reranker_config_json is not None:
            out["oov_reranker_config_json"] = self.oov_reranker_config_json
        if self.documentary_reconciliation:
            out["documentary_reconciliation"] = True
        if self.documentary_reconciliation_aggressive:
            out["documentary_reconciliation_aggressive"] = True
        if self.documentary_lemma_rescue:
            out["documentary_lemma_rescue"] = True
        if self.calibration_mode != "inherit":
            out["calibration_mode"] = self.calibration_mode
        if self.calibration_sha256 is not None:
            out["calibration_sha256"] = self.calibration_sha256
        return out

    def to_json(self) -> str:
        """Serialize canonically for storage or comparison."""
        return json.dumps(self.to_dict(), ensure_ascii=False, sort_keys=True, separators=(",", ":"))

    @classmethod
    def from_dict(cls, value: Mapping[str, Any]) -> GreekPipelineConfig:
        """Validate and deserialize configuration schema 2."""
        if not isinstance(value, Mapping):
            raise ValueError("invalid Greek pipeline configuration: expected an object")
        keys = set(value)
        if any(not isinstance(key, str) for key in keys):
            raise ValueError("invalid Greek pipeline configuration keys: keys must be strings")
        expected = {
            "schema_version",
            "backend",
            "model_id",
            "dataset",
            "runtime_variant",
            "variant_registry_sha256",
            "variant_award_sha256",
            "qualification_sha256",
            "bundle_manifest_sha256",
            "tokenizer_revision",
            "annotation_profile",
            "normalization",
            "segmentation",
            "preprocessing_version",
            "execution_providers",
        }
        optional_keys = {
            "oov_reranker",
            "oov_reranker_sha256",
            "oov_reranker_config_json",
            "documentary_reconciliation",
            "documentary_reconciliation_aggressive",
            "documentary_lemma_rescue",
            "calibration_mode",
            "calibration_sha256",
        }
        missing = expected - keys
        extra = keys - (expected | optional_keys)
        if missing or extra:
            raise ValueError(
                f"invalid Greek pipeline configuration keys: missing={sorted(missing)}, "
                f"extra={sorted(extra)}"
            )
        schema_version = value["schema_version"]
        if not isinstance(schema_version, int) or isinstance(schema_version, bool):
            raise ValueError("schema_version must be an integer")
        if schema_version != _CONFIG_SCHEMA:
            raise ValueError(
                f"unsupported Greek pipeline configuration schema "
                f"{value['schema_version']!r}; expected {_CONFIG_SCHEMA}"
            )
        backend = value["backend"]
        if backend not in ("baseline", "neural"):
            raise ValueError(f"invalid Greek pipeline backend {backend!r}")
        providers = value["execution_providers"]
        if not isinstance(providers, list) or not all(
            isinstance(provider, str) and provider for provider in providers
        ):
            raise ValueError("execution_providers must be a list of non-empty strings")

        def optional_string(name: str) -> str | None:
            item = value.get(name)
            if item is None:
                return None
            if not isinstance(item, str) or not item:
                raise ValueError(f"{name} must be a non-empty string or null")
            return item

        def required_string(name: str) -> str:
            item = value[name]
            if not isinstance(item, str) or not item:
                raise ValueError(f"{name} must be a non-empty string")
            return item

        def optional_bool(name: str) -> bool:
            item = value.get(name, False)
            if not isinstance(item, bool):
                raise ValueError(f"{name} must be a boolean")
            return item

        cal_mode = value.get("calibration_mode", "inherit")
        if not isinstance(cal_mode, str) or cal_mode not in _CALIBRATION_MODES:
            raise ValueError(f"invalid calibration_mode {cal_mode!r}")

        config = cls(
            schema_version=_CONFIG_SCHEMA,
            backend=backend,
            model_id=optional_string("model_id"),
            dataset=optional_string("dataset"),
            runtime_variant=optional_string("runtime_variant"),  # type: ignore[arg-type]
            variant_registry_sha256=optional_string("variant_registry_sha256"),
            variant_award_sha256=optional_string("variant_award_sha256"),
            qualification_sha256=optional_string("qualification_sha256"),
            bundle_manifest_sha256=optional_string("bundle_manifest_sha256"),
            tokenizer_revision=optional_string("tokenizer_revision"),
            annotation_profile=required_string("annotation_profile"),
            normalization=required_string("normalization"),
            segmentation=required_string("segmentation"),
            preprocessing_version=required_string("preprocessing_version"),
            execution_providers=tuple(providers),
            oov_reranker=optional_string("oov_reranker"),
            oov_reranker_sha256=optional_string("oov_reranker_sha256"),
            oov_reranker_config_json=optional_string("oov_reranker_config_json"),
            documentary_reconciliation=optional_bool("documentary_reconciliation"),
            documentary_reconciliation_aggressive=optional_bool(
                "documentary_reconciliation_aggressive"
            ),
            documentary_lemma_rescue=optional_bool("documentary_lemma_rescue"),
            calibration_mode=cal_mode,  # type: ignore[arg-type]
            calibration_sha256=optional_string("calibration_sha256"),
        )
        if config.backend == "baseline":
            if any(
                item is not None
                for item in (
                    config.model_id,
                    config.dataset,
                    config.runtime_variant,
                    config.variant_registry_sha256,
                    config.variant_award_sha256,
                    config.qualification_sha256,
                    config.bundle_manifest_sha256,
                    config.tokenizer_revision,
                )
            ) or config.execution_providers:
                raise ValueError("a baseline pipeline cannot declare a model or execution provider")
        return config

    @classmethod
    def from_json(cls, value: str) -> GreekPipelineConfig:
        """Deserialize a configuration JSON object."""
        try:
            raw = json.loads(value)
        except json.JSONDecodeError as exc:
            raise ValueError(f"invalid Greek pipeline configuration JSON: {exc}") from exc
        if not isinstance(raw, dict):
            raise ValueError("invalid Greek pipeline configuration JSON: expected an object")
        return cls.from_dict(raw)


_BASELINE_CONFIG = GreekPipelineConfig(
    schema_version=_CONFIG_SCHEMA,
    backend="baseline",
    model_id=None,
    dataset=None,
    runtime_variant=None,
    variant_registry_sha256=None,
    variant_award_sha256=None,
    qualification_sha256=None,
    bundle_manifest_sha256=None,
    tokenizer_revision=None,
    annotation_profile="pyaegean-baseline-v1",
    normalization="NFC",
    segmentation="pyaegean-punctuation-v1",
    preprocessing_version="pyaegean-baseline-v1",
    execution_providers=(),
)


def _config_for_backend(backend: Any) -> GreekPipelineConfig:
    manifest = backend.manifest
    variant = getattr(backend, "runtime_variant", None)
    if variant is None:
        raise ValueError("a neural backend must carry a registered runtime variant")
    return GreekPipelineConfig(
        schema_version=_CONFIG_SCHEMA,
        backend="neural",
        model_id=manifest.model_id,
        dataset=manifest.dataset,
        runtime_variant=variant.label,
        variant_registry_sha256=variant_registry_sha256(),
        variant_award_sha256=variant.award_sha256,
        qualification_sha256=variant.qualification_sha256,
        bundle_manifest_sha256=manifest.manifest_sha256,
        tokenizer_revision=manifest.tokenizer_revision,
        annotation_profile=manifest.annotation_profile,
        normalization=manifest.normalization,
        segmentation=manifest.segmentation,
        preprocessing_version=manifest.preprocessing_version,
        execution_providers=tuple(backend._sess.get_providers()),
    )


def _resolve_oov_option(
    value: "bool | str | LemmaRerankerConfig | None",
) -> tuple[bool, Any]:
    if value is None or value is False:
        return False, None
    if value is True:
        return True, None
    from .lemma_rerank import _resolve_reranker_config

    return True, _resolve_reranker_config(value)


def _resolve_calibration_options(
    calibration: "bool | str | Path | Calibration | dict[str, Any] | None",
    calibration_registry: "bool | str | Path | CalibrationRegistry | dict[str, Any] | None",
) -> tuple[Any, Any] | None:
    has_legacy = calibration is not None and calibration is not False
    has_registry = calibration_registry is not None and calibration_registry is not False
    if has_legacy and has_registry:
        raise ValueError("pass either calibration or calibration_registry, not both")
    if has_legacy:
        from .calibrate import _resolve_calibration_source

        cal_src = None if isinstance(calibration, bool) else calibration
        return _resolve_calibration_source(cal_src)
    if has_registry:
        from .calibrate import _resolve_registry_source

        reg_src = None if isinstance(calibration_registry, bool) else calibration_registry
        return None, _resolve_registry_source(reg_src)
    if calibration is False or calibration_registry is False:
        return None, None
    return None


def _compose_backend(
    base_backend: Any | None,
    *,
    oov_reranker: tuple[bool, Any],
    documentary_reconciliation: bool,
    documentary_reconciliation_aggressive: bool,
    documentary_lemma_rescue: bool,
) -> Any | None:
    if documentary_reconciliation_aggressive and not documentary_reconciliation:
        raise ValueError(
            "documentary_reconciliation_aggressive=True requires "
            "documentary_reconciliation=True"
        )
    wants_post = oov_reranker[0] or documentary_reconciliation or documentary_lemma_rescue
    if base_backend is None:
        if wants_post:
            from .joint import NeuralPipelineNotLoadedError

            raise NeuralPipelineNotLoadedError(
                "instance post-processing options require a neural GreekPipeline "
                "(create one with GreekPipeline.neural())."
            )
        return None
    effective = base_backend
    if oov_reranker[0]:
        from .lemma_rerank import _OovRerankModel

        effective = _OovRerankModel(effective, _frozen_state=(True, oov_reranker[1]))
    if documentary_reconciliation or documentary_lemma_rescue:
        from .documentary import _DocumentaryModel

        effective = _DocumentaryModel(
            effective,
            _frozen_state=(
                documentary_reconciliation,
                documentary_lemma_rescue,
                documentary_reconciliation_aggressive,
            ),
        )
    return effective


def _config_with_options(
    base_config: GreekPipelineConfig,
    *,
    oov_reranker: tuple[bool, Any],
    documentary_reconciliation: bool,
    documentary_reconciliation_aggressive: bool,
    documentary_lemma_rescue: bool,
    calibration_override: tuple[Any, Any] | None,
) -> GreekPipelineConfig:
    """Attach active instance-scoped post-processing and calibration metadata to a config."""
    oov_mode: str | None = None
    oov_sha: str | None = None
    oov_json: str | None = None
    if oov_reranker[0]:
        cfg = oov_reranker[1]
        if cfg is None:
            oov_mode = "unique"
        else:
            from .lemma_rerank import LemmaRerankerConfig

            bundled = LemmaRerankerConfig.bundled()
            oov_sha = cfg.sha256
            if cfg == bundled:
                oov_mode = "weighted"
            else:
                oov_mode = "custom"
                oov_json = json.dumps(
                    cfg.to_dict(), sort_keys=True, ensure_ascii=False, separators=(",", ":")
                )

    cal_mode: Literal["inherit", "disabled", "legacy", "registry"] = "inherit"
    cal_sha: str | None = None
    if calibration_override is not None:
        legacy_cal, reg_cal = calibration_override
        if legacy_cal is None and reg_cal is None:
            cal_mode = "disabled"
        elif reg_cal is not None:
            cal_mode = "registry"
            cal_sha = reg_cal.sha256
        elif legacy_cal is not None:
            from .confidence import canonical_sha256

            cal_mode = "legacy"
            cal_sha = canonical_sha256(legacy_cal.to_dict())

    return replace(
        base_config,
        oov_reranker=oov_mode,
        oov_reranker_sha256=oov_sha,
        oov_reranker_config_json=oov_json,
        documentary_reconciliation=bool(documentary_reconciliation),
        documentary_reconciliation_aggressive=bool(documentary_reconciliation_aggressive),
        documentary_lemma_rescue=bool(documentary_lemma_rescue),
        calibration_mode=cal_mode,
        calibration_sha256=cal_sha,
    )


def _options_from_config(config: GreekPipelineConfig) -> dict[str, Any]:
    """Translate persisted option fields on ``GreekPipelineConfig`` back to constructor kwargs."""
    oov_opt: Any = None
    if config.oov_reranker == "unique":
        oov_opt = "unique"
    elif config.oov_reranker == "weighted":
        oov_opt = "weighted"
    elif config.oov_reranker == "custom":
        from .lemma_rerank import LemmaRerankerConfig

        assert config.oov_reranker_config_json is not None
        oov_opt = LemmaRerankerConfig.from_dict(json.loads(config.oov_reranker_config_json))

    cal_opt: Any = None
    reg_opt: Any = None
    if config.calibration_mode == "disabled":
        cal_opt = False
    elif config.calibration_mode == "legacy":
        cal_opt = True
    elif config.calibration_mode == "registry":
        reg_opt = True

    return {
        "oov_reranker": oov_opt,
        "documentary_reconciliation": config.documentary_reconciliation,
        "documentary_reconciliation_aggressive": config.documentary_reconciliation_aggressive,
        "documentary_lemma_rescue": config.documentary_lemma_rescue,
        "calibration": cal_opt,
        "calibration_registry": reg_opt,
    }


class GreekPipeline:
    """An isolated Greek analysis pipeline with explicit backend ownership.

    Constructing without arguments creates the zero-dependency baseline. Use
    `GreekPipeline.neural()` to load an isolated neural instance without changing
    the module-level default selected by `use_neural_pipeline()`, and pass
    instance-scoped post-processing or calibration options directly (or derive
    configured views via `with_options()`) without mutating process-wide globals.
    """

    __slots__ = (
        "_base_backend",
        "_backend",
        "_config",
        "_oov_reranker",
        "_documentary_reconciliation",
        "_documentary_reconciliation_aggressive",
        "_documentary_lemma_rescue",
        "_calibration_override",
    )

    def __init__(self) -> None:
        self._base_backend: Any | None = None
        self._backend: Any | None = None
        self._config = _BASELINE_CONFIG
        self._oov_reranker: tuple[bool, Any] = (False, None)
        self._documentary_reconciliation = False
        self._documentary_reconciliation_aggressive = False
        self._documentary_lemma_rescue = False
        self._calibration_override: tuple[Any, Any] | None = None

    @classmethod
    def _from_backend(
        cls,
        backend: Any,
        *,
        config: GreekPipelineConfig | None = None,
        oov_reranker: "bool | str | LemmaRerankerConfig | None" = None,
        documentary_reconciliation: bool = False,
        documentary_reconciliation_aggressive: bool = False,
        documentary_lemma_rescue: bool = False,
        calibration: "bool | str | Path | Calibration | dict[str, Any] | None" = None,
        calibration_registry: "bool | str | Path | CalibrationRegistry | dict[str, Any] | None" = None,
    ) -> GreekPipeline:
        if backend is None:
            if config is not None and config.backend != "baseline":
                raise ValueError("a neural configuration requires an owned backend")
            base = cls()
            if (
                oov_reranker is not None
                or documentary_reconciliation
                or documentary_reconciliation_aggressive
                or documentary_lemma_rescue
                or calibration is not None
                or calibration_registry is not None
            ):
                return base.with_options(
                    oov_reranker=oov_reranker,
                    documentary_reconciliation=documentary_reconciliation,
                    documentary_reconciliation_aggressive=documentary_reconciliation_aggressive,
                    documentary_lemma_rescue=documentary_lemma_rescue,
                    calibration=calibration,
                    calibration_registry=calibration_registry,
                )
            return base
        if config is not None and config.backend != "neural":
            raise ValueError("an owned backend requires a neural configuration")
        oov_state = _resolve_oov_option(oov_reranker)
        cal_override = _resolve_calibration_options(calibration, calibration_registry)
        effective = _compose_backend(
            backend,
            oov_reranker=oov_state,
            documentary_reconciliation=bool(documentary_reconciliation),
            documentary_reconciliation_aggressive=bool(documentary_reconciliation_aggressive),
            documentary_lemma_rescue=bool(documentary_lemma_rescue),
        )
        base_config = config if config is not None else _config_for_backend(backend)
        instance = cls.__new__(cls)
        instance._base_backend = backend
        instance._backend = effective
        instance._config = _config_with_options(
            base_config,
            oov_reranker=oov_state,
            documentary_reconciliation=bool(documentary_reconciliation),
            documentary_reconciliation_aggressive=bool(documentary_reconciliation_aggressive),
            documentary_lemma_rescue=bool(documentary_lemma_rescue),
            calibration_override=cal_override,
        )
        instance._oov_reranker = oov_state
        instance._documentary_reconciliation = bool(documentary_reconciliation)
        instance._documentary_reconciliation_aggressive = bool(
            documentary_reconciliation_aggressive
        )
        instance._documentary_lemma_rescue = bool(documentary_lemma_rescue)
        instance._calibration_override = cal_override
        return instance

    @classmethod
    def neural(
        cls,
        *,
        variant: str = "default",
        force: bool = False,
        offline: bool = False,
        expected_receipt: AnalysisReceipt | None = None,
        oov_reranker: "bool | str | LemmaRerankerConfig | None" = None,
        documentary_reconciliation: bool = False,
        documentary_reconciliation_aggressive: bool = False,
        documentary_lemma_rescue: bool = False,
        calibration: "bool | str | Path | Calibration | dict[str, Any] | None" = None,
        calibration_registry: "bool | str | Path | CalibrationRegistry | dict[str, Any] | None" = None,
    ) -> GreekPipeline:
        """Load one explicit neural variant without changing the default facade.

        Pass ``offline=True`` to load strictly read-only from an already-cached
        model bundle via `aegean.data.present_paths` without calling `fetch()`,
        creating cache directories, or touching ``.lock`` files (safe on read-only
        mounts).

        Optional instance-scoped post-processing and calibration arguments configure
        this pipeline without mutating module-level globals:

        - ``oov_reranker``: ``"unique"`` / ``True``, ``"weighted"``, a
          `LemmaRerankerConfig`, or ``False`` / ``None`` (off).
        - ``documentary_reconciliation`` / ``documentary_reconciliation_aggressive``:
          Lever A closed-class coordinator reconciliation.
        - ``documentary_lemma_rescue``: Lever B offline lemma OOV rescue.
        - ``calibration`` / ``calibration_registry``: ``True`` for the bundled default
          (Schema-1 or Schema-2), a loaded object / JSON path / dict, ``False`` to
          disable calibration on this instance regardless of module globals, or
          ``None`` to inherit module-level calibration state.
        """
        from .joint import _load_neural_backend

        # Validate option combinations before loading or fetching model weights.
        _resolve_oov_option(oov_reranker)
        _resolve_calibration_options(calibration, calibration_registry)
        if documentary_reconciliation_aggressive and not documentary_reconciliation:
            raise ValueError(
                "documentary_reconciliation_aggressive=True requires "
                "documentary_reconciliation=True"
            )
        return cls._from_backend(
            _load_neural_backend(
                variant=variant,
                force=force,
                offline=offline,
                expected_receipt=expected_receipt,
            ),
            oov_reranker=oov_reranker,
            documentary_reconciliation=documentary_reconciliation,
            documentary_reconciliation_aggressive=documentary_reconciliation_aggressive,
            documentary_lemma_rescue=documentary_lemma_rescue,
            calibration=calibration,
            calibration_registry=calibration_registry,
        )

    def with_options(
        self,
        *,
        oov_reranker: Any = _OPT_UNSET,
        documentary_reconciliation: Any = _OPT_UNSET,
        documentary_reconciliation_aggressive: Any = _OPT_UNSET,
        documentary_lemma_rescue: Any = _OPT_UNSET,
        calibration: Any = _OPT_UNSET,
        calibration_registry: Any = _OPT_UNSET,
    ) -> GreekPipeline:
        """Return a new isolated `GreekPipeline` sharing the same underlying backend.

        Unspecified options inherit their values from ``self``. Changing post-processing
        or calibration options never reloads ONNX weights and never mutates ``self`` or
        module-level globals.
        """
        new_oov = (
            self._oov_reranker
            if oov_reranker is _OPT_UNSET
            else _resolve_oov_option(oov_reranker)
        )
        new_rec = (
            self._documentary_reconciliation
            if documentary_reconciliation is _OPT_UNSET
            else bool(documentary_reconciliation)
        )
        new_agg = (
            self._documentary_reconciliation_aggressive
            if documentary_reconciliation_aggressive is _OPT_UNSET
            else bool(documentary_reconciliation_aggressive)
        )
        if documentary_reconciliation is False and documentary_reconciliation_aggressive is _OPT_UNSET:
            new_agg = False
        new_rescue = (
            self._documentary_lemma_rescue
            if documentary_lemma_rescue is _OPT_UNSET
            else bool(documentary_lemma_rescue)
        )
        if calibration is _OPT_UNSET and calibration_registry is _OPT_UNSET:
            new_cal = self._calibration_override
        else:
            new_cal = _resolve_calibration_options(
                None if calibration is _OPT_UNSET else calibration,
                None if calibration_registry is _OPT_UNSET else calibration_registry,
            )
        effective = _compose_backend(
            self._base_backend,
            oov_reranker=new_oov,
            documentary_reconciliation=new_rec,
            documentary_reconciliation_aggressive=new_agg,
            documentary_lemma_rescue=new_rescue,
        )
        clone = type(self).__new__(type(self))
        clone._base_backend = self._base_backend
        clone._backend = effective
        clone._config = _config_with_options(
            self._config,
            oov_reranker=new_oov,
            documentary_reconciliation=new_rec,
            documentary_reconciliation_aggressive=new_agg,
            documentary_lemma_rescue=new_rescue,
            calibration_override=new_cal,
        )
        clone._oov_reranker = new_oov
        clone._documentary_reconciliation = new_rec
        clone._documentary_reconciliation_aggressive = new_agg
        clone._documentary_lemma_rescue = new_rescue
        clone._calibration_override = new_cal
        return clone

    @classmethod
    def from_config(
        cls, config: GreekPipelineConfig, *, force: bool = False, offline: bool = False
    ) -> GreekPipeline:
        """Recreate a pipeline and require its live configuration to match exactly."""
        if not isinstance(config, GreekPipelineConfig):
            raise TypeError("config must be a GreekPipelineConfig")
        opts = _options_from_config(config)
        if config.backend == "baseline":
            base_part = replace(
                config,
                calibration_mode="inherit",
                calibration_sha256=None,
            )
            if base_part != _BASELINE_CONFIG:
                raise ValueError("baseline configuration does not match this runtime")
            base = cls()
            if config.calibration_mode == "inherit":
                return base
            candidate = base.with_options(
                calibration=opts["calibration"],
                calibration_registry=opts["calibration_registry"],
            )
            if candidate.config != config:
                mismatches = [
                    f"{field}: expected {getattr(config, field)!r}, "
                    f"got {getattr(candidate.config, field)!r}"
                    for field in config.__dataclass_fields__
                    if getattr(config, field) != getattr(candidate.config, field)
                ]
                raise ValueError("Greek pipeline configuration mismatch: " + "; ".join(mismatches))
            return candidate
        assert config.runtime_variant is not None
        selected = neural_variant(config.runtime_variant)
        registry_sha = variant_registry_sha256()
        if config.variant_registry_sha256 != registry_sha:
            raise ValueError(
                "neural pipeline configuration mismatch: "
                f"variant_registry_sha256: expected {config.variant_registry_sha256!r}, "
                f"got {registry_sha!r}"
            )
        if not selected.available:
            raise NeuralVariantUnavailableError(
                f"neural runtime variant {selected.label!r} is reserved but unavailable"
            )
        early_fields = {
            "model_id": selected.model_id,
            "dataset": selected.dataset,
            "runtime_variant": selected.label,
            "variant_award_sha256": selected.award_sha256,
            "qualification_sha256": selected.qualification_sha256,
            "bundle_manifest_sha256": selected.bundle_manifest_sha256,
        }
        early_mismatches = [
            f"{field}: expected {getattr(config, field)!r}, got {actual!r}"
            for field, actual in early_fields.items()
            if getattr(config, field) != actual
        ]
        if early_mismatches:
            raise ValueError(
                "neural pipeline configuration mismatch: " + "; ".join(early_mismatches)
            )
        candidate = cls.neural(
            variant=config.runtime_variant,
            force=force,
            offline=offline,
            oov_reranker=opts["oov_reranker"],
            documentary_reconciliation=opts["documentary_reconciliation"],
            documentary_reconciliation_aggressive=opts["documentary_reconciliation_aggressive"],
            documentary_lemma_rescue=opts["documentary_lemma_rescue"],
            calibration=opts["calibration"],
            calibration_registry=opts["calibration_registry"],
        )
        if candidate.config != config:
            mismatches = [
                f"{field}: expected {getattr(config, field)!r}, "
                f"got {getattr(candidate.config, field)!r}"
                for field in config.__dataclass_fields__
                if getattr(config, field) != getattr(candidate.config, field)
            ]
            raise ValueError("Greek pipeline configuration mismatch: " + "; ".join(mismatches))
        return candidate

    @property
    def config(self) -> GreekPipelineConfig:
        """The immutable, serializable configuration identity."""
        return self._config

    @property
    def neural_active(self) -> bool:
        """Whether this instance owns a neural backend."""
        return self._backend is not None

    @property
    def oov_reranker_active(self) -> bool:
        """Whether instance-scoped OOV lemma reranking is enabled on this pipeline."""
        return self._oov_reranker[0]

    @property
    def documentary_reconciliation_active(self) -> bool:
        """Whether instance-scoped Lever A coordinator reconciliation is enabled."""
        return self._documentary_reconciliation

    @property
    def documentary_lemma_rescue_active(self) -> bool:
        """Whether instance-scoped Lever B offline lemma rescue is enabled."""
        return self._documentary_lemma_rescue

    @property
    def calibration_active(self) -> bool:
        """Whether calibrated confidence is active for this pipeline instance."""
        if self._calibration_override is not None:
            return (
                self._calibration_override[0] is not None
                or self._calibration_override[1] is not None
            )
        from . import calibrate

        legacy, registry = calibrate._active_state()
        return legacy is not None or registry is not None

    def analyze(
        self,
        text: str,
        *,
        parse: bool = False,
        with_confidence: bool = False,
        confidence_domain: str | None = None,
        confidence_policy: AbstentionPolicy | None = None,
        long_input: Literal["strict", "partial", "windowed"] = "strict",
        document_id: str = "input",
        sentence_policy: str = "default",
        segmenter: SegmenterLike | None = None,
    ) -> list[TokenRecord]:
        """Analyze text with this instance's backend and exact source alignment.

        ``document_id`` scopes the deterministic sentence and source-token IDs.
        ``sentence_policy`` controls document splitting independently of the model
        configuration's pretokenized-input segmentation contract. A caller-supplied
        ``segmenter`` is validated before its boundaries reach the backend.
        """
        from .pipeline import _analyze_bound

        if confidence_policy is not None and not with_confidence:
            raise ValueError("a confidence policy requires with_confidence=True")
        if confidence_domain is not None and not with_confidence:
            raise ValueError("a confidence domain requires with_confidence=True")
        with _bind(self):
            if confidence_domain is not None or confidence_policy is not None:
                return _analyze_bound(
                    text,
                    parse=parse,
                    with_confidence=with_confidence,
                    confidence_domain=confidence_domain,
                    confidence_policy=confidence_policy,
                    long_input=long_input,
                    document_id=document_id,
                    sentence_policy=sentence_policy,
                    segmenter=segmenter,
                )
            return _analyze_bound(
                text,
                parse=parse,
                with_confidence=with_confidence,
                long_input=long_input,
                document_id=document_id,
                sentence_policy=sentence_policy,
                segmenter=segmenter,
            )

    def analyze_tokens(
        self,
        tokens: Sequence[Token],
        *,
        parse: bool = False,
        with_confidence: bool = False,
        confidence_domain: str | None = None,
        confidence_policy: AbstentionPolicy | None = None,
        long_input: Literal["strict", "partial", "windowed"] = "strict",
        document_id: str = "input",
        sentence_policy: str = "default",
        segmenter: SegmenterLike | None = None,
    ) -> list[TokenRecord]:
        """Analyze typed tokens while retaining alignment and editorial form state.

        Complete, contiguous alignment sentence IDs are authoritative. Otherwise,
        ``sentence_policy`` or the validated external ``segmenter`` groups tokens.
        """
        from .pipeline import _analyze_bound

        if confidence_policy is not None and not with_confidence:
            raise ValueError("a confidence policy requires with_confidence=True")
        if confidence_domain is not None and not with_confidence:
            raise ValueError("a confidence domain requires with_confidence=True")
        with _bind(self):
            if confidence_domain is not None or confidence_policy is not None:
                return _analyze_bound(
                    "",
                    parse=parse,
                    with_confidence=with_confidence,
                    confidence_domain=confidence_domain,
                    confidence_policy=confidence_policy,
                    long_input=long_input,
                    document_id=document_id,
                    typed_tokens=tokens,
                    sentence_policy=sentence_policy,
                    segmenter=segmenter,
                )
            return _analyze_bound(
                "",
                parse=parse,
                with_confidence=with_confidence,
                long_input=long_input,
                document_id=document_id,
                typed_tokens=tokens,
                sentence_policy=sentence_policy,
                segmenter=segmenter,
            )

    def analyze_sentence(
        self,
        words: list[str],
        *,
        with_probs: bool = False,
        long_input: LongInputMode = "strict",
        confidence_domain: str | None = None,
        confidence_policy: AbstentionPolicy | None = None,
        schema: str | int | None = None,
    ) -> SentenceAnalysis:
        """Analyze one pre-tokenized sentence with this instance's neural backend."""
        from .joint import analyze_sentence

        if confidence_policy is not None and not with_probs:
            raise ValueError("a confidence policy requires with_probs=True")
        if confidence_domain is not None and not with_probs:
            raise ValueError("a confidence domain requires with_probs=True")
        kwargs: dict[str, Any] = {"with_probs": with_probs, "long_input": long_input}
        if confidence_domain is not None:
            kwargs["domain"] = confidence_domain
        if confidence_policy is not None:
            kwargs["policy"] = confidence_policy
        if schema is not None:
            kwargs["schema"] = schema
        with _bind(self):
            return analyze_sentence(words, **kwargs)

    def analyze_sentences(
        self,
        sentences: Iterable[Iterable[str]],
        *,
        batch_size: int | None = None,
        length_bucket: bool = False,
        with_probs: bool = False,
        long_input: LongInputMode = "strict",
        confidence_domain: str | None = None,
        confidence_policy: AbstentionPolicy | None = None,
        schema: str | int | None = None,
    ) -> list[SentenceAnalysis]:
        """Analyze pre-tokenized sentences with this instance's neural backend."""
        from .joint import analyze_sentences

        if confidence_policy is not None and not with_probs:
            raise ValueError("a confidence policy requires with_probs=True")
        if confidence_domain is not None and not with_probs:
            raise ValueError("a confidence domain requires with_probs=True")
        kwargs: dict[str, Any] = {
            "batch_size": batch_size,
            "length_bucket": length_bucket,
            "with_probs": with_probs,
            "long_input": long_input,
        }
        if confidence_domain is not None:
            kwargs["domain"] = confidence_domain
        if confidence_policy is not None:
            kwargs["policy"] = confidence_policy
        if schema is not None:
            kwargs["schema"] = schema
        with _bind(self):
            return analyze_sentences(sentences, **kwargs)

    def iter_analyze_sentences(
        self,
        sentences: Iterable[Iterable[str]],
        *,
        batch_size: int | None = None,
        with_probs: bool = False,
        long_input: LongInputMode = "strict",
        confidence_domain: str | None = None,
        confidence_policy: AbstentionPolicy | None = None,
        schema: str | int | None = None,
    ) -> Iterator[SentenceAnalysis]:
        """Yield analyses lazily from this instance's captured neural backend."""

        from .joint import iter_analyze_sentences

        if confidence_policy is not None and not with_probs:
            raise ValueError("a confidence policy requires with_probs=True")
        if confidence_domain is not None and not with_probs:
            raise ValueError("a confidence domain requires with_probs=True")
        # `iter_analyze_sentences` is a normal function returning a nested generator: it
        # captures this bound backend synchronously, so no ContextVar token spans yields or
        # follows the consumer to another thread.
        kwargs: dict[str, Any] = {
            "batch_size": batch_size,
            "with_probs": with_probs,
            "long_input": long_input,
        }
        if confidence_domain is not None:
            kwargs["domain"] = confidence_domain
        if confidence_policy is not None:
            kwargs["policy"] = confidence_policy
        if schema is not None:
            kwargs["schema"] = schema
        with _bind(self):
            return iter_analyze_sentences(sentences, **kwargs)


_BOUND: ContextVar[GreekPipeline | None] = ContextVar("pyaegean_greek_pipeline", default=None)
_DEFAULT_LOCK = RLock()
_DEFAULT = GreekPipeline()


@contextmanager
def _bind(pipeline: GreekPipeline) -> Iterator[None]:
    token = _BOUND.set(pipeline)
    try:
        override = pipeline._calibration_override
        if override is not None:
            from .calibrate import _bind_calibration

            with _bind_calibration(override[0], override[1]):
                yield
        else:
            yield
    finally:
        _BOUND.reset(token)


@contextmanager
def _bind_backend(
    backend: Any,
    *,
    calibration_override: tuple[Any, Any] | None = None,
) -> Iterator[None]:
    """Temporarily bind one snapshotted backend without touching module-level defaults."""
    ephemeral = GreekPipeline.__new__(GreekPipeline)
    ephemeral._base_backend = backend
    ephemeral._backend = backend
    ephemeral._config = _BASELINE_CONFIG
    ephemeral._oov_reranker = (False, None)
    ephemeral._documentary_reconciliation = False
    ephemeral._documentary_reconciliation_aggressive = False
    ephemeral._documentary_lemma_rescue = False
    ephemeral._calibration_override = calibration_override
    with _bind(ephemeral):
        yield


def _active_backend() -> _JointModel | None:
    bound = _BOUND.get()
    pipeline = bound if bound is not None else _DEFAULT
    return pipeline._backend


def default_pipeline() -> GreekPipeline:
    """The immutable instance used by the historical module-level facade."""
    return _DEFAULT


def load_offline_neural_pipeline(
    variant: str = "default",
    *,
    expected_receipt: AnalysisReceipt | None = None,
    oov_reranker: "bool | str | LemmaRerankerConfig | None" = None,
    documentary_reconciliation: bool = False,
    documentary_reconciliation_aggressive: bool = False,
    documentary_lemma_rescue: bool = False,
    calibration: "bool | str | Path | Calibration | dict[str, Any] | None" = None,
    calibration_registry: "bool | str | Path | CalibrationRegistry | dict[str, Any] | None" = None,
) -> GreekPipeline:
    """Load an isolated neural `GreekPipeline` strictly read-only from the local cache.

    Equivalent to ``GreekPipeline.neural(variant=variant, offline=True, ...)``. Never
    performs network I/O, never creates cache directories, and never writes ``.lock``
    files, making it safe on read-only mounts and offline service deployments.
    """
    return GreekPipeline.neural(
        variant=variant,
        offline=True,
        expected_receipt=expected_receipt,
        oov_reranker=oov_reranker,
        documentary_reconciliation=documentary_reconciliation,
        documentary_reconciliation_aggressive=documentary_reconciliation_aggressive,
        documentary_lemma_rescue=documentary_lemma_rescue,
        calibration=calibration,
        calibration_registry=calibration_registry,
    )


def _bound_pipeline() -> GreekPipeline | None:
    """Return the instance bound for the current call, if any.

    This tiny seam keeps the compatibility shim in :mod:`joint` from masking an
    explicitly bound instance.  It is private because callers should use a
    `GreekPipeline` method rather than relying on ambient state.
    """
    return _BOUND.get()


def _legacy_backends_allowed() -> bool:
    """Whether a legacy module-level backend may participate in this call.

    The default facade intentionally keeps the historical cascade of treebank,
    tagger, lemmatizer, paradigm, and parser globals. Any explicitly constructed
    isolated `GreekPipeline` (baseline or neural) must remain self-contained and
    never borrow ambient module-level legacy backends.
    """
    bound = _BOUND.get()
    return bound is None or bound is _DEFAULT


def _set_default_pipeline(pipeline: GreekPipeline) -> None:
    global _DEFAULT
    with _DEFAULT_LOCK:
        _DEFAULT = pipeline


def _replace_default_backend(backend: Any | None) -> None:
    _set_default_pipeline(
        GreekPipeline() if backend is None else GreekPipeline._from_backend(backend)
    )
