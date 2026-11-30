"""Fill a Greek corpus's per-token annotations from the analysis pipeline.

The review workflow (`aegean.io.review`) exports and re-imports a corpus's
``Token.annotations``; for a corpus that has none yet (any imported text, unlike the
gold-annotated NT), this runs the tagger/lemmatizer over its word tokens and writes the
lemma, POS, and the lemma's evidence class back onto each token, aligned 1:1 (it tags the
document's existing word tokens directly, never re-tokenizing). The result is a new corpus;
the input is not mutated.

Word tokens are grouped by their physical line; punctuation and numerals remain untouched.
Opt-in ``with_dependencies`` analyzes complete neural document token groups, preserves
punctuation in the dependency index domain, and persists morphology, syntax, and receipts.
With built-in annotation, ``with_evidence`` also records exact ``lemma_source``, ``lemma_resolved``,
``lemma_verified``, and ``review_recommended`` fields so review triage does not overload
one boolean. The deprecated ``lemma_known`` compatibility annotation remains during its
deprecation cycle (see `aegean.greek.LemmaSource`)."""

from __future__ import annotations

import json
from dataclasses import replace
from uuid import uuid4
from typing import TYPE_CHECKING, Any, Callable, Literal

from .heldout import TagSentence

if TYPE_CHECKING:
    from ..core.corpus import Corpus
    from ..core.model import Document

__all__ = ["annotate_corpus"]

_PREDICTION_EVIDENCE_KEYS = frozenset({
    "lemma_source", "lemma_resolved", "lemma_verified", "review_recommended", "lemma_known",
    "upos_verified",
    "neural_analyzed", "analysis_complete", "analysis_warning",
    "analysis_receipt", "analysis_generation", "analysis_kind", "analysis_configuration",
    "confidence_lemma", "confidence_pos", "confidence_morph",
    "confidence_head", "confidence_deprel",
    "confidence_lemma_unavailable", "confidence_pos_unavailable",
    "confidence_morph_unavailable", "confidence_head_unavailable",
    "confidence_deprel_unavailable",
    "confidence_domain", "confidence_calibration_ids",
})


def _prediction_annotations(
    annotations: dict[str, str], *, lemma: str, upos: str,
    replaced: tuple[str, ...] = ("lemma", "upos"),
) -> dict[str, str]:
    """Start a fresh prediction while retaining unrelated source and review-history fields."""
    ann = {
        key: value for key, value in annotations.items()
        if key not in _PREDICTION_EVIDENCE_KEYS
    }
    # A review approves a particular analysis, including its context/source. A
    # fresh prediction must not inherit that approval even if the strings agree.
    # Keep the decision details and audit history available for comparison, while
    # marking only the fields this annotator replaces as no longer current.
    for field in replaced:
        ann.pop(f"{field}_verified", None)
        decision_key = f"{field}_review_decision"
        if decision_key in ann:
            ann[decision_key] = "stale"
    ann.update(lemma=lemma, upos=upos)
    return ann


def _capture_backend_identity(
    *,
    tag_sentence: TagSentence | None,
    joint_model: Any,
) -> dict[str, Any]:
    """Return a JSON-serializable snapshot of the active annotation backend."""
    if tag_sentence is not None:
        return {
            "kind": "custom",
            "callable_module": getattr(tag_sentence, "__module__", None),
            "callable_qualname": getattr(
                tag_sentence, "__qualname__", type(tag_sentence).__qualname__
            ),
        }
    if joint_model is not None:
        from . import documentary, lemma_rerank

        oov_cfg: Any = None
        doc_cfg: Any = None
        manifest: Any = None
        variant: Any = None
        base_model: Any = joint_model
        seen: set[int] = set()
        cur: Any = joint_model
        while cur is not None and id(cur) not in seen:
            seen.add(id(cur))
            if isinstance(cur, lemma_rerank._OovRerankModel):
                enabled, cfg = cur._state()
                if enabled:
                    oov_cfg = (
                        cfg.to_dict()
                        if cfg is not None and hasattr(cfg, "to_dict")
                        else {"mode": "unique"}
                    )
            elif isinstance(cur, documentary._DocumentaryModel):
                reconcile, rescue, aggressive = cur._state()
                if reconcile or rescue:
                    doc_cfg = {
                        "reconciliation": bool(reconcile),
                        "reconciliation_aggressive": bool(aggressive),
                        "lemma_rescue": bool(rescue),
                    }
            else:
                if oov_cfg is None:
                    raw_oov = getattr(cur, "_oov_config", None)
                    if raw_oov is not None:
                        oov_cfg = getattr(raw_oov, "to_dict", lambda: repr(raw_oov))()
                if doc_cfg is None:
                    raw_doc = getattr(cur, "_documentary_config", None)
                    if raw_doc is not None:
                        doc_cfg = getattr(raw_doc, "to_dict", lambda: repr(raw_doc))()
            if manifest is None:
                manifest = getattr(cur, "manifest", None)
            if variant is None:
                variant = getattr(cur, "runtime_variant", None)
            nxt = getattr(cur, "inner", None)
            if nxt is None:
                base_model = cur
                break
            cur = nxt
        return {
            "kind": "neural",
            "model_id": getattr(manifest, "model_id", None)
            if manifest is not None
            else type(base_model).__qualname__,
            "dataset": getattr(manifest, "dataset", None),
            "manifest_sha256": getattr(manifest, "manifest_sha256", None),
            "asset_sha256": getattr(manifest, "asset_sha256", None),
            "runtime_variant": getattr(variant, "label", None),
            "documentary": doc_cfg,
            "oov_reranker": oov_cfg,
        }
    from . import lemmatizer, paradigms, tagger, treebank

    return {
        "kind": "baseline",
        "treebank_active": treebank.active() is not None,
        "tagger_active": tagger.active() is not None,
        "lemmatizer_active": lemmatizer.active() is not None,
        "paradigms_active": paradigms.active() is not None,
    }


class _DocumentAnnotator:
    """Shared per-document annotation engine for collected and resumable jobs."""

    def __init__(
        self,
        *,
        tag_sentence: TagSentence | None = None,
        with_evidence: bool = True,
        with_dependencies: bool = False,
        with_confidence: bool = False,
        confidence_domain: str | None = None,
        long_input: Literal["strict", "partial", "windowed"] = "strict",
        generation: str | None = None,
    ) -> None:
        from . import joint
        from .runtime import _bound_pipeline

        self.tag_sentence = tag_sentence
        self.with_evidence = with_evidence
        self.with_dependencies = with_dependencies
        self.with_confidence = with_confidence
        self.confidence_domain = confidence_domain
        self.long_input = long_input
        active_joint = None if tag_sentence is not None else joint.active()
        self._joint_model = (
            joint._stream_backend(active_joint) if active_joint is not None else None
        )
        bound_pipe = _bound_pipeline()
        self._calibration_override = (
            bound_pipe._calibration_override if bound_pipe is not None else None
        )
        self.use_joint = self._joint_model is not None

        if confidence_domain is not None and not with_confidence:
            raise ValueError("confidence_domain requires with_confidence=True")
        if with_confidence and not self.use_joint:
            raise ValueError("with_confidence=True requires the active neural Greek pipeline")
        if with_dependencies and not self.use_joint:
            raise ValueError("with_dependencies=True requires the active neural Greek pipeline")
        if long_input != "strict" and not self.use_joint:
            raise ValueError(
                f"long_input={long_input!r} requires the active neural Greek pipeline"
            )

        if generation is not None:
            if not isinstance(generation, str) or not generation.strip():
                raise ValueError("generation must be a non-empty string")
            self.generation = generation
        else:
            # Generation describes an actual invocation, not just a content hash. Re-running
            # the same model with identical outputs still requires a fresh review snapshot.
            self.generation = uuid4().hex

        self.kind = (
            "neural"
            if self.use_joint
            else "custom"
            if tag_sentence is not None
            else "baseline"
        )
        config_payload: dict[str, Any] = {
            "annotator": "aegean.greek.annotate_corpus",
            "with_evidence": with_evidence,
            "long_input": long_input,
            "with_dependencies": with_dependencies,
            "replaced_fields": (
                ["lemma", "upos", "morph", "feats", "head", "deprel", "xpos"]
                if with_dependencies
                else ["lemma", "upos"]
            ),
            "custom_callable_identity": "unknown" if tag_sentence is not None else None,
        }
        if with_confidence:
            config_payload["with_confidence"] = True
            config_payload["confidence_domain"] = confidence_domain
        self.configuration = json.dumps(config_payload, sort_keys=True, separators=(",", ":"))
        self.backend_identity = _capture_backend_identity(
            tag_sentence=tag_sentence,
            joint_model=self._joint_model,
        )

    def _identity(self, ann: dict[str, str], receipt: str = "unknown") -> None:
        ann.update(
            analysis_generation=self.generation,
            analysis_kind=self.kind,
            analysis_configuration=self.configuration,
            analysis_receipt=receipt,
        )

    def _evidence(self, ann: dict[str, str], source: Any) -> None:
        from .lemmatize import lemma_resolved, lemma_verified, needs_review

        if self.with_evidence:
            ann["lemma_source"] = source.value
            ann["lemma_resolved"] = "true" if lemma_resolved(source) else "false"
            ann["lemma_verified"] = "true" if lemma_verified(source) else "false"
            ann["review_recommended"] = "true" if needs_review(source) else "false"
            # Existing deprecated field; new code uses the explicit evidence fields above.
            ann["lemma_known"] = "false" if needs_review(source) else "true"

    def annotate_document(self, doc: "Document") -> "Document":
        """Return a new `Document` with updated word-token annotations."""
        from ..core.model import TokenKind
        from .lemmatize import lemmatize_sourced
        from .pipeline import _select_token_form, pipeline_tokens
        from .pos import pos_tag
        from .runtime import _bind_backend

        new_tokens = list(doc.tokens)
        groups: dict[int, list[int]] = {}
        if (
            self.use_joint
            and self.with_dependencies
            and any(tok.kind is TokenKind.WORD for tok in doc.tokens)
        ):
            # Keep the complete parse domain, including punctuation and source
            # sentences spanning physical lines. The pipeline owns segmentation.
            groups[0] = list(range(len(doc.tokens)))
        else:
            for i, tok in enumerate(doc.tokens):
                if tok.kind is TokenKind.WORD:
                    groups.setdefault(tok.line_no if tok.line_no is not None else 0, []).append(i)
        receipt_cache: dict[int, tuple[Any, str]] = {}
        for idxs in groups.values():
            selected = [_select_token_form(doc.tokens[i]) for i in idxs]
            forms = [form for form, _ in selected]
            if self.tag_sentence is not None:
                tagged = list(self.tag_sentence(forms))
                if len(tagged) != len(idxs):
                    raise ValueError(
                        "tag_sentence returned a different token count than the input"
                    )
                for i, (lemma, upos), (_, form_state) in zip(idxs, tagged, selected):
                    ann = _prediction_annotations(
                        doc.tokens[i].annotations, lemma=lemma, upos=upos,
                    )
                    self._identity(ann)
                    new_tokens[i] = replace(
                        doc.tokens[i], annotations=ann, form_state=form_state
                    )
            elif self.use_joint:
                with _bind_backend(
                    self._joint_model,
                    calibration_override=self._calibration_override,
                ):
                    if self.with_confidence:
                        analyzed = pipeline_tokens(
                            [doc.tokens[i] for i in idxs],
                            with_confidence=True,
                            confidence_domain=self.confidence_domain,
                            long_input=self.long_input,
                            document_id=f"{doc.id}:line-{idxs[0] if idxs else 0}",
                        )
                    else:
                        analyzed = pipeline_tokens(
                            [doc.tokens[i] for i in idxs],
                            long_input=self.long_input,
                            document_id=f"{doc.id}:line-{idxs[0] if idxs else 0}",
                        )
                if len(analyzed) != len(idxs):
                    raise ValueError(
                        "typed-token analysis returned a different token count than the input"
                    )
                for rec, i in zip(analyzed, idxs):
                    ann = _prediction_annotations(
                        doc.tokens[i].annotations,
                        lemma=rec.lemma,
                        upos=rec.upos,
                        replaced=(
                            ("lemma", "upos", "morph", "feats", "head", "deprel", "xpos")
                            if self.with_dependencies
                            else ("lemma", "upos")
                        ),
                    )
                    if self.with_dependencies:
                        # Complete-token syntax owns these outputs; ordinary lemma/POS
                        # annotation continues to preserve source morphology and parses.
                        for key in ("morph", "feats", "head", "deprel", "xpos"):
                            ann.pop(key, None)
                        for key, value in (
                            ("feats", rec.feats),
                            ("head", rec.head),
                            ("deprel", rec.relation),
                            ("xpos", rec.xpos),
                        ):
                            if value is not None:
                                ann[key] = str(value)
                        ann["dependency_sentence_id"] = (
                            f"{doc.id}:analysis-sentence:{rec.sentence}"
                        )
                        ann["dependency_index"] = str(rec.index)
                    receipt_obj = rec.analysis_receipt
                    if receipt_obj is None:
                        receipt_json = "unknown"
                    else:
                        cached_receipt = receipt_cache.get(id(receipt_obj))
                        if cached_receipt is not None and cached_receipt[0] is receipt_obj:
                            receipt_json = cached_receipt[1]
                        else:
                            receipt_json = receipt_obj.to_json()
                            receipt_cache[id(receipt_obj)] = (receipt_obj, receipt_json)
                    self._identity(ann, receipt_json)
                    self._evidence(ann, rec.lemma_source)
                    if self.with_evidence and self.use_joint:
                        ann["neural_analyzed"] = (
                            "true" if rec.neural_analyzed is not False else "false"
                        )
                        ann["analysis_complete"] = (
                            "true" if rec.analysis_complete else "false"
                        )
                        if rec.analysis_warning:
                            ann["analysis_warning"] = rec.analysis_warning
                    if self.with_confidence:
                        self._record_confidence(ann, rec)
                    new_tokens[i] = replace(
                        doc.tokens[i], annotations=ann, form_state=rec.form_state
                    )
            else:
                # Preserve the established rule-based annotation contract: the
                # pre-A6 path tagged each word independently.  The typed form is
                # additive input selection, not permission to switch the default
                # annotator to the contextual ``pos_tags`` path.
                for i, (form, form_state) in zip(idxs, selected, strict=True):
                    lemma, source = lemmatize_sourced(form)
                    ann = _prediction_annotations(
                        doc.tokens[i].annotations, lemma=lemma, upos=pos_tag(form),
                    )
                    self._evidence(ann, source)
                    self._identity(ann)
                    new_tokens[i] = replace(
                        doc.tokens[i], annotations=ann, form_state=form_state
                    )
        return replace(doc, tokens=new_tokens)

    def _record_confidence(self, ann: dict[str, str], rec: Any) -> None:
        """Persist calibrated per-field confidences and explicit unavailability reasons."""
        tc = getattr(rec, "token_confidence", None)
        cal_ids: dict[str, str] = {}
        flat_fallbacks = {
            "lemma": getattr(rec, "lemma_confidence", None),
            "pos": getattr(rec, "upos_confidence", None),
        }
        if tc is not None:
            pairs: list[tuple[str, Any]] = [
                ("lemma", tc.lemma),
                ("pos", tc.upos),
            ]
            if self.with_dependencies:
                pairs.extend(
                    [
                        ("morph", tc.feats),
                        ("head", tc.head),
                        ("deprel", tc.relation),
                    ]
                )
            for field_name, cres in pairs:
                flat_val = flat_fallbacks.get(field_name)
                if cres is None:
                    if flat_val is not None:
                        ann[f"confidence_{field_name}"] = f"{float(flat_val):.6f}"
                    continue
                if cres.available and cres.value is not None:
                    ann[f"confidence_{field_name}"] = f"{float(cres.value):.6f}"
                    if cres.calibration_id:
                        cal_ids[field_name] = str(cres.calibration_id)
                elif cres.reason == "missing_calibration" and flat_val is not None:
                    ann[f"confidence_{field_name}"] = f"{float(flat_val):.6f}"
                elif cres.reason:
                    ann[f"confidence_{field_name}_unavailable"] = str(cres.reason)
        else:
            if flat_fallbacks["lemma"] is not None:
                ann["confidence_lemma"] = f"{float(flat_fallbacks['lemma']):.6f}"
            if flat_fallbacks["pos"] is not None:
                ann["confidence_pos"] = f"{float(flat_fallbacks['pos']):.6f}"
        if self.confidence_domain is not None:
            ann["confidence_domain"] = self.confidence_domain
        if cal_ids:
            ann["confidence_calibration_ids"] = json.dumps(
                cal_ids, sort_keys=True, separators=(",", ":")
            )


def annotate_corpus(
    corpus: "Corpus",
    *,
    tag_sentence: TagSentence | None = None,
    with_evidence: bool = True,
    with_dependencies: bool = False,
    with_confidence: bool = False,
    confidence_domain: str | None = None,
    long_input: Literal["strict", "partial", "windowed"] = "strict",
    progress: Callable[[int, int], None] | None = None,
) -> "Corpus":
    """Return a copy of ``corpus`` with each word token's ``lemma`` / ``upos`` annotations
    filled by the pipeline (plus opt-in neural morphology/syntax, calibrated confidences,
    receipt identity, and explicit lemma provenance/review fields when
    ``with_evidence``).

    ``tag_sentence`` overrides the tagger (a ``forms -> [(lemma, upos)]`` callable); it carries
    no evidence class, so ``lemma_source`` is written only by the built-in paths. The default
    is the active pipeline: the neural joint model if loaded, else the offline lemmatize + POS
    baseline. Each word's new lemma/POS replaces the prior prediction and clears its
    lemma evidence, confidence, and neural coverage fields, even when the predicted strings agree.
    Built-in paths record fresh evidence only when ``with_evidence=True``; custom
    ``tag_sentence`` or ``with_evidence=False`` leaves those fields absent. Unrelated
    keys, such as source morphology, and review history remain. Field-level lemma
    and POS review decisions become ``stale``; their reviewer details are retained
    as history. Baseline/custom reviews of unchanged source morphology remain current;
    ``with_dependencies=True`` requires the active neural pipeline and replaces
    morphology/syntax for complete token groups, invalidating their decisions too.
    ``with_confidence=True`` requires the active neural pipeline and an active calibration
    (legacy `use_calibration` or Schema-2 `use_calibration_registry`), persisting only
    calibrated per-field probabilities (never raw softmax) and explicit unavailability
    reasons for calibrated review prioritization.
    Every actual invocation records a fresh analysis generation, even for identical outputs;
    no-op review export or review replay does not generate an analysis. Unknown model
    identity is explicit for baseline/custom paths. Keep the original
    corpus separately when comparing source annotations with these predictions.
    Neural input is strict by default. Pass ``long_input="partial"`` only when explicitly
    marked placeholder annotations are useful, or ``long_input="windowed"`` to reconcile
    supported long lines from overlapping whole-word windows; inspect
    ``analysis_complete`` and the analysis receipt in either non-default mode.
    ``progress`` is called as ``progress(done, total)`` once per document (a large corpus under
    the neural pipeline is a long run)."""
    from ..core.corpus import Corpus

    annotator = _DocumentAnnotator(
        tag_sentence=tag_sentence,
        with_evidence=with_evidence,
        with_dependencies=with_dependencies,
        with_confidence=with_confidence,
        confidence_domain=confidence_domain,
        long_input=long_input,
    )
    total = len(corpus.documents)
    new_docs = []
    for done, doc in enumerate(corpus.documents, start=1):
        new_docs.append(annotator.annotate_document(doc))
        if progress is not None:
            progress(done, total)
    return Corpus(new_docs, corpus.sign_inventory, corpus.provenance, corpus.script_id)
