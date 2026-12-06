"""Greek NLP pipeline: composable, individually-callable stages.

The dependency-free core covers ``normalize`` (NFC/NFD + Beta Code ↔ Unicode, with
a lenient OCR-repair mode), ``tokenize`` (word/sentence) and ``segment_text``
(source-preserving named domain policies), ``syllabify``, accent analysis
(``accentuation``), ``prosody``/``meter`` scansion, ``phonology`` (IPA), a seed+rule
``lemmatize``, baseline ``pos``, bundled Dodson Koine glosses (``use_dodson``), and a
rule-based ``morphology`` analyzer (``analyze``). ``pipeline`` runs the whole stack
over a text in one call.

``GreekPipeline`` instances isolate backend and profile configuration;
``pipeline_tokens`` analyzes typed corpus tokens without discarding editorial forms.
Neural calls expose explicit long-input policies, task support, exact receipts, and
manifest-validated runtime configuration. Lossless CoNLL-U document I/O retains
comments, multiword ranges, empty nodes, enhanced dependencies, and MISC alongside
the word-only predictive projection.

Opt-in backends layer on richer data and models:

- ``use_neural_pipeline`` (the ``[neural]`` extra) loads the joint neural model:
  one pass serving UPOS, full morphology (UD FEATS), UD dependency trees, and
  lemmas, with measured UD Ancient Greek (Perseus) results and comparisons in
  ``docs/benchmarks.md``. Once active, ``pos_tag``/``pos_tags``,
  ``lemmatize``, ``parse``, and ``pipeline`` all use it.
- ``use_oov_lemma_reranker`` layers opt-in out-of-vocabulary lemma reranking
  (including the bundled ``config="weighted"`` preset) over the joint neural pipeline
  without changing the underlying model weights.
- ``use_calibration_registry`` loads the bundled Schema-2 per-task/domain calibration
  registry for calibrated confidence and calibrated-risk review triage.
- ``use_paradigms`` loads a compact UniMorph-derived nominal paradigm table for
  offline irregular and third-declension coverage.
- ``use_lexicon`` / ``use_lsj`` activate fetched dictionaries from the multi-lexicon
  registry (LSJ, Middle Liddell, Cunliffe, Autenrieth, Abbott-Smith) for
  ``gloss``/``lookup``.
- ``use_treebank`` (Perseus AGDT) supplies attested, correctly-accented lemmas and
  full features for known forms.
- ``use_parser`` (``parse``; arc-eager + averaged perceptron, trained on the AGDT) is
  a projective dependency parser (~0.63 UAS / 0.53 LAS on projective text).
- ``use_tagger`` is an averaged-perceptron POS tagger (~84% on unseen forms).
- ``use_lemmatizer`` is an edit-tree lemmatizer (~40% on unseen forms).
- ``use_neural_lemmatizer`` (the ``[neural]`` extra) is a GreTa T5 seq2seq model
  served as int8 ONNX without torch; it pairs a gold lookup with seq2seq decoding and
  reaches 76.3% on unseen forms. ``lemmatize`` cascades neural pipeline ->
  treebank -> neural -> edit-tree -> seed table -> generalizing ending rules ->
  paradigm.

Every stage is a plain function so it can be used standalone::

    from aegean import greek
    greek.betacode_to_unicode("mh=nin")      # 'μῆνιν'
    greek.syllabify("ἄνθρωπος")              # ['ἄν', 'θρω', 'πος']
    greek.accentuation("λόγος").classification  # 'paroxytone'
    greek.pipeline("ἐν ἀρχῇ ἦν ὁ λόγος.")    # per-token records, one call
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from . import bible
    from .bible._editions import load_nt
    from ..scripts.greek._collections import (
        collection_works,
        collections,
        load_collection,
        load_collection_work,
        resolve_collection_work,
    )
    from .annotation_profiles import (
        AmbiguityDisclosure,
        AnalysisProfile,
        AnnotationProfile,
        DomainProfile,
        LabelMapping,
        PostprocessingStep,
        ProfileError,
        ProfileEvidence,
        ProfileMappingError,
        ProfileSchemaError,
        canonical_analysis_profile,
        get_annotation_profile,
        get_domain_profile,
        list_annotation_profiles,
        list_domain_profiles,
    )
    from .runtime import GreekPipeline, GreekPipelineConfig, default_pipeline
    from .constructions import (
        CONSTRUCTION_CATALOG,
        ConstructionMatch,
        NarrowedLexiconEntry,
        SenseMatch,
        TokenValencyContext,
        extract_valency_context,
        narrow_lexicon_senses,
        recognize_constructions,
    )
    from .diagrams import (
        ClauseNode,
        SentenceDiagram,
        build_clause_tree,
        diagram_sentence,
        render_clause_diagram_svg,
        render_clause_diagram_text,
        render_dependency_svg,
        render_sentence_html,
    )
    from .discourse import (
        AnaphoraLink,
        DiscourseAnalysis,
        EntityChain,
        EntityMention,
        ProDropSubject,
        render_discourse_report,
        track_discourse,
    )
    from .syntactic_search import (
        NAMED_SYNTACTIC_PATTERNS,
        PREBUILT_SYNTACTIC_CORPORA,
        SyntacticMatch,
        SyntacticNode,
        ValencyComparison,
        ValencyFrame,
        ValencyProfile,
        build_syntactic_index,
        compare_valency,
        list_named_patterns,
        named_pattern,
        parse_syntax_query,
        profile_valency,
        search_syntax,
        syntax_db_path,
        syntax_db_status,
        syntactic_index_status,
    )
    from .embed import (
        DEFAULT_EMBED_DIM,
        DEFAULT_INDEX_DIM,
        DEFAULT_MAX_LENGTH,
        EMBED_DATASET,
        MATRYOSHKA_DIMS,
        EmbedBundleError,
        EmbedManifest,
        EmbedderNotLoadedError,
        GreekEmbedder,
        ParallelHit,
        SemanticHit,
        SemanticIndexStatus,
        build_semantic_index,
        clear_semantic_cache,
        disable_embedder,
        embed_backend_info,
        embed_text,
        embed_texts,
        find_parallels,
        fuse_rrf,
        get_embedder,
        highlight_greek_overlap,
        semantic_index_path,
        semantic_index_status,
        semantic_search,
        semantic_similarity,
        use_embedder,
    )
    from .restore import (
        CONTEXT_GAP_TOKEN,
        DEFAULT_BEAM_SIZE,
        DEFAULT_TOP_K,
        EXPLORATORY_RESTORATION_NOTE,
        MAX_LACUNA_LENGTH,
        RESTORE_DATASET,
        RESTORE_DOMAINS,
        GreekRestoreVocab,
        GreekRestorer,
        RestorationCandidate,
        RestorationResult,
        RestoreBundleError,
        RestoreManifest,
        RestorerNotLoadedError,
        disable_restorer,
        fold_greek_epigraphic,
        get_restorer,
        length_constrained_beam_search,
        make_diplomatic_uppercase,
        parse_leiden_lacuna,
        restore_backend_info,
        restore_lacuna,
        restore_leiden,
        use_restorer,
    )

from . import benchmark  # noqa: F401 — CLTK benchmark harness (run_benchmark, compare_lemmatizers)
from .accent import AccentInfo, accentuation
from .accent_law import AccentPlacement, place_accent, persistent_accent, recessive_accent
from .sandhi import ResolvedForm, resolve_sandhi, resolve_sentence
from .inflect import (
    Inflector,
    InflectorNotLoadedError,
    disable_inflector,
    inflect,
    paradigm,
    use_inflector,
)
from .lemmatize import (
    LemmaSource,
    lemma_resolved,
    lemma_verified,
    lemmatize,
    lemmatize_sourced,
    lemmatize_verbose,
    needs_review,
)
from .morphology import Analysis, analyze, best_pos, lemmas
from .rarity import RarityResult, WordRarity, terminology_rarity
from .treebank import TreebankLexicon, disable_treebank, use_treebank
from .paradigms import ParadigmLexicon, disable_paradigms, use_paradigms
from .documentary import (
    COORDINATORS,
    disable_documentary_lemma_rescue,
    disable_documentary_reconciliation,
    documentary_lemma_rescue_active,
    documentary_reconciliation_active,
    rescue_lemma,
    use_documentary_lemma_rescue,
    use_documentary_reconciliation,
)
from .lemma_rerank import (
    LemmaRerankerConfig,
    TrainOnlyLemmaIndex,
    disable_oov_lemma_reranker,
    oov_lemma_reranker_active,
    rerank_analysis,
    use_oov_lemma_reranker,
)
from .lexicon import LSJEntry, LSJLexicon, LexiconNotLoadedError, disable_lsj, lookup, use_lsj
from .usage import UsageInfo, usage
from .syntax import (
    DepToken,
    DepTree,
    ParserNotLoadedError,
    disable_parser,
    evaluate as evaluate_parser,
    parse,
    use_parser,
)
from .tagger import TaggerNotLoadedError, disable_tagger, evaluate_tagger, use_tagger
from .lemmatizer import (
    LemmatizerNotLoadedError,
    disable_lemmatizer,
    evaluate_lemmatizer,
    use_lemmatizer,
)
from .neural_lemmatizer import (
    NeuralLemmatizerNotLoadedError,
    disable_neural_lemmatizer,
    use_neural_lemmatizer,
)
from .model_variants import (
    NeuralRuntimeVariant,
    NeuralVariantError,
    NeuralVariantLabel,
    NeuralVariantUnavailableError,
    neural_variant,
    neural_variants,
    variant_registry_sha256,
)
from .joint import (
    AnalysisReceipt,
    ModelBundleError,
    ModelBundleManifest,
    NeuralInputTooLongError,
    NeuralPipelineNotLoadedError,
    NeuralWindowingError,
    ReceiptMismatchError,
    SentenceAnalysis,
    analyze_sentence,
    analyze_sentences,
    iter_analyze_sentences,
    disable_neural_pipeline,
    neural_backend_info,
    use_neural_pipeline,
)
from .annotate import annotate_corpus
from .calibrate import (
    AbstentionPolicy,
    Calibration,
    CalibrationEntry,
    CalibrationRegistry,
    CalibrationResolution,
    ConfidenceResult,
    CoverageRiskPoint,
    PolicyDecision,
    SentenceConfidence,
    TokenConfidence,
    UncalibratedConfidenceError,
    active_registry,
    brier_score,
    canonical_json,
    canonical_sha256,
    coverage_risk_curve,
    disable_calibration,
    ece,
    fit_logit_affine,
    fit_temperature,
    temperature_softmax,
    top1_confidence,
    use_calibration,
    use_calibration_registry,
)
from .coverage import MissingForm, missing_forms
from .explain import TokenExplanation, explain_pipeline, render_explanations
from .profile import TextProfile, profile_text
from .erroranalysis import (
    ErrorAnalysis,
    PosStat,
    analyze_errors,
    heldout_error_analysis,
    nt_error_analysis,
    proiel_error_analysis,
    ud_error_analysis,
)
from .proiel import (
    ConventionReport,
    DeprelConfusion,
    DriftReport,
    FeatureConventionStat,
    evaluate_on_proiel,
    load_proiel_gold,
    proiel_convention_report,
    proiel_dir,
    proiel_drift,
)
from .ud import (
    UDComment,
    UDDependency,
    UDDocument,
    UDEmptyNode,
    UDItem,
    UDMiscEntry,
    UDMultiwordToken,
    UDNodeID,
    UDOpaqueRow,
    UDProjection,
    UDRow,
    UDSentence,
    UDToken,
    UnsupportedUDStructureError,
    agdt_ud_overlap,
    bootstrap_ud,
    dump_conllu,
    dumps_conllu,
    evaluate_by_genre,
    evaluate_on_ud,
    load_conllu,
    load_conllu_document,
    loads_conllu,
    write_conllu,
)
from .papygreek import (
    PapyGreekConventionReport,
    evaluate_on_papygreek,
    evaluate_on_papygreek_dev,
    papygreek_convention_report,
    papygreek_dev_path,
    papygreek_orig_path,
    papygreek_path,
)
from .dbbe import dbbe_path, evaluate_on_dbbe
from .verse_eval import evaluate_on_verse, verse_path
from .eval_receipt import EvalReceipt, eval_receipt
from .normalize import (
    NormalizationWarning,
    betacode_to_unicode,
    normalize,
    strip_diacritics,
    unicode_to_betacode,
)
from .transliterate import (
    GreekSuggestion,
    clear_transliteration_cache,
    greek_phonetic_skeleton,
    latin_to_greek,
    resolve_greek_query,
    suggest_greek,
)
from .koine import (
    DodsonEntry,
    DodsonNotLoadedError,
    gloss_nt,
    gloss_strongs,
    lookup_nt,
    use_dodson,
)
from .lexicons import (
    LexEntry,
    LexiconInfo,
    active_lexica,
    disable_lexicon,
    entry,
    gloss,
    lexica,
    lexicon_link,
    use_lexicon,
)
from . import abbott_smith, scaife_lex, thayer  # noqa: F401  -- register the new lexica
from .nt_eval import evaluate_on_nt
from .pipeline import TokenRecord, pipeline, pipeline_tokens
from ..scripts.greek.perseus import (
    GitHubRateLimitError,
    WorkFetchResult,
    catalog,
    fetch_works,
    list_fetched_works,
    citation_scheme,
    load_work,
    popular_works,
    remove_fetched_works,
)
from ..scripts.greek.nt import nt_books
from .prosody import scan, syllable_quantities
from .meter import (
    AEOLIC_LINES,
    Foot,
    LineScansion,
    ScansionError,
    ScansionScore,
    scan_aeolic,
    scan_hexameter,
    scan_line,
    scan_pentameter,
    scan_trimeter,
    score_scansion,
    syllable_options,
)
from .phonology import to_ipa
from .pos import pos_tag, pos_tags
from .syllabify import syllabify
from .sentence_segmentation import (
    RuleBasedSentenceSegmenter,
    POLICY_RULES,
    POLICY_IDS,
    SegmentationResult,
    SentenceBoundary,
    SentenceSegmenter,
    segment_sentences,
    segment_text,
    validate_segmentation_result,
)
from .tokenize import sentences, tokenize, tokenize_aligned, tokenize_words


_ANNOTATION_PROFILE_EXPORTS = frozenset(
    {
        "AmbiguityDisclosure",
        "AnalysisProfile",
        "AnnotationProfile",
        "DomainProfile",
        "LabelMapping",
        "PostprocessingStep",
        "ProfileError",
        "ProfileEvidence",
        "ProfileMappingError",
        "ProfileSchemaError",
        "canonical_analysis_profile",
        "get_annotation_profile",
        "get_domain_profile",
        "list_annotation_profiles",
        "list_domain_profiles",
    }
)


def __getattr__(name: str) -> Any:
    """Load the explicit pipeline API only when it is requested.

    The compatibility facade remains dependency-free and import-fast.  Importing
    the instance API still has normal module semantics, while plain
    ``import aegean`` does not pay for its configuration machinery.
    """
    if name in {"GreekPipeline", "GreekPipelineConfig", "default_pipeline"}:
        from .runtime import GreekPipeline, GreekPipelineConfig, default_pipeline

        exports = {
            "GreekPipeline": GreekPipeline,
            "GreekPipelineConfig": GreekPipelineConfig,
            "default_pipeline": default_pipeline,
        }
        globals().update(exports)
        return exports[name]
    if name in _ANNOTATION_PROFILE_EXPORTS:
        from . import annotation_profiles

        value = getattr(annotation_profiles, name)
        globals()[name] = value
        return value
    if name == "bible":
        from importlib import import_module

        mod = import_module(".bible", __name__)
        globals()["bible"] = mod
        return mod
    if name == "load_nt":
        from .bible._editions import load_nt as fn

        globals()["load_nt"] = fn
        return fn
    if name in {
        "collections",
        "collection_works",
        "load_collection",
        "load_collection_work",
        "resolve_collection_work",
    }:
        from ..scripts.greek import _collections as _col_mod

        val = getattr(_col_mod, name)
        globals()[name] = val
        return val
    _lazy_submodules: dict[str, str] = {
        "CONSTRUCTION_CATALOG": ".constructions",
        "ConstructionMatch": ".constructions",
        "NarrowedLexiconEntry": ".constructions",
        "SenseMatch": ".constructions",
        "TokenValencyContext": ".constructions",
        "extract_valency_context": ".constructions",
        "narrow_lexicon_senses": ".constructions",
        "recognize_constructions": ".constructions",
        "ClauseNode": ".diagrams",
        "SentenceDiagram": ".diagrams",
        "build_clause_tree": ".diagrams",
        "diagram_sentence": ".diagrams",
        "render_clause_diagram_svg": ".diagrams",
        "render_clause_diagram_text": ".diagrams",
        "render_dependency_svg": ".diagrams",
        "render_sentence_html": ".diagrams",
        "AnaphoraLink": ".discourse",
        "DiscourseAnalysis": ".discourse",
        "EntityChain": ".discourse",
        "EntityMention": ".discourse",
        "ProDropSubject": ".discourse",
        "render_discourse_report": ".discourse",
        "track_discourse": ".discourse",
        "NAMED_SYNTACTIC_PATTERNS": ".syntactic_search",
        "PREBUILT_SYNTACTIC_CORPORA": ".syntactic_search",
        "SyntacticMatch": ".syntactic_search",
        "SyntacticNode": ".syntactic_search",
        "ValencyComparison": ".syntactic_search",
        "ValencyFrame": ".syntactic_search",
        "ValencyProfile": ".syntactic_search",
        "build_syntactic_index": ".syntactic_search",
        "compare_valency": ".syntactic_search",
        "list_named_patterns": ".syntactic_search",
        "named_pattern": ".syntactic_search",
        "parse_syntax_query": ".syntactic_search",
        "profile_valency": ".syntactic_search",
        "search_syntax": ".syntactic_search",
        "syntax_db_path": ".syntactic_search",
        "syntax_db_status": ".syntactic_search",
        "syntactic_index_status": ".syntactic_search",
        "DEFAULT_EMBED_DIM": ".embed",
        "DEFAULT_INDEX_DIM": ".embed",
        "DEFAULT_MAX_LENGTH": ".embed",
        "EMBED_DATASET": ".embed",
        "MATRYOSHKA_DIMS": ".embed",
        "EmbedBundleError": ".embed",
        "EmbedManifest": ".embed",
        "EmbedderNotLoadedError": ".embed",
        "GreekEmbedder": ".embed",
        "ParallelHit": ".embed",
        "SemanticHit": ".embed",
        "SemanticIndexStatus": ".embed",
        "build_semantic_index": ".embed",
        "clear_semantic_cache": ".embed",
        "disable_embedder": ".embed",
        "embed_backend_info": ".embed",
        "embed_text": ".embed",
        "embed_texts": ".embed",
        "find_parallels": ".embed",
        "fuse_rrf": ".embed",
        "get_embedder": ".embed",
        "highlight_greek_overlap": ".embed",
        "semantic_index_path": ".embed",
        "semantic_index_status": ".embed",
        "semantic_search": ".embed",
        "semantic_similarity": ".embed",
        "use_embedder": ".embed",
        "CONTEXT_GAP_TOKEN": ".restore",
        "DEFAULT_BEAM_SIZE": ".restore",
        "DEFAULT_TOP_K": ".restore",
        "EXPLORATORY_RESTORATION_NOTE": ".restore",
        "MAX_LACUNA_LENGTH": ".restore",
        "RESTORE_DATASET": ".restore",
        "RESTORE_DOMAINS": ".restore",
        "GreekRestoreVocab": ".restore",
        "GreekRestorer": ".restore",
        "RestorationCandidate": ".restore",
        "RestorationResult": ".restore",
        "RestoreBundleError": ".restore",
        "RestoreManifest": ".restore",
        "RestorerNotLoadedError": ".restore",
        "disable_restorer": ".restore",
        "fold_greek_epigraphic": ".restore",
        "get_restorer": ".restore",
        "length_constrained_beam_search": ".restore",
        "make_diplomatic_uppercase": ".restore",
        "parse_leiden_lacuna": ".restore",
        "restore_backend_info": ".restore",
        "restore_lacuna": ".restore",
        "restore_leiden": ".restore",
        "use_restorer": ".restore",
    }
    submod_name = _lazy_submodules.get(name)
    if submod_name is not None:
        from importlib import import_module

        submod = import_module(submod_name, __name__)
        val = getattr(submod, name)
        globals()[name] = val
        return val
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

__all__ = [
    "normalize",
    "NormalizationWarning",
    "strip_diacritics",
    "betacode_to_unicode",
    "unicode_to_betacode",
    "GreekSuggestion",
    "greek_phonetic_skeleton",
    "latin_to_greek",
    "suggest_greek",
    "resolve_greek_query",
    "clear_transliteration_cache",
    "pipeline",
    "pipeline_tokens",
    "TokenRecord",
    "GreekPipeline",
    "GreekPipelineConfig",
    "default_pipeline",
    "citation_scheme",
    "load_work",
    "popular_works",
    "catalog",
    "fetch_works",
    "list_fetched_works",
    "remove_fetched_works",
    "WorkFetchResult",
    "GitHubRateLimitError",
    "collections",
    "collection_works",
    "load_collection",
    "load_collection_work",
    "resolve_collection_work",
    "load_nt",
    "nt_books",
    "use_dodson",
    "gloss_nt",
    "lookup_nt",
    "gloss_strongs",
    "DodsonEntry",
    "DodsonNotLoadedError",
    "evaluate_on_nt",
    "tokenize",
    "tokenize_aligned",
    "tokenize_words",
    "sentences",
    "segment_text",
    "segment_sentences",
    "SentenceSegmenter",
    "SentenceBoundary",
    "SegmentationResult",
    "RuleBasedSentenceSegmenter",
    "POLICY_RULES",
    "POLICY_IDS",
    "validate_segmentation_result",
    "syllabify",
    "accentuation",
    "AccentInfo",
    "place_accent",
    "recessive_accent",
    "persistent_accent",
    "AccentPlacement",
    "resolve_sandhi",
    "resolve_sentence",
    "ResolvedForm",
    "syllable_quantities",
    "scan",
    "scan_line",
    "scan_hexameter",
    "scan_pentameter",
    "scan_trimeter",
    "scan_aeolic",
    "score_scansion",
    "AEOLIC_LINES",
    "syllable_options",
    "LineScansion",
    "ScansionScore",
    "Foot",
    "ScansionError",
    "to_ipa",
    "pos_tag",
    "pos_tags",
    "lemmatize",
    "lemmatize_verbose",
    "lemmatize_sourced",
    "LemmaSource",
    "lemma_resolved",
    "lemma_verified",
    "needs_review",
    "analyze",
    "lemmas",
    "best_pos",
    "Analysis",
    "benchmark",
    "use_treebank",
    "disable_treebank",
    "TreebankLexicon",
    "use_paradigms",
    "disable_paradigms",
    "ParadigmLexicon",
    "use_documentary_reconciliation",
    "disable_documentary_reconciliation",
    "documentary_reconciliation_active",
    "use_documentary_lemma_rescue",
    "disable_documentary_lemma_rescue",
    "documentary_lemma_rescue_active",
    "rescue_lemma",
    "COORDINATORS",
    "use_oov_lemma_reranker",
    "disable_oov_lemma_reranker",
    "oov_lemma_reranker_active",
    "rerank_analysis",
    "LemmaRerankerConfig",
    "TrainOnlyLemmaIndex",
    "use_inflector",
    "disable_inflector",
    "inflect",
    "paradigm",
    "Inflector",
    "InflectorNotLoadedError",
    "terminology_rarity",
    "RarityResult",
    "WordRarity",
    "use_lsj",
    "disable_lsj",
    "gloss",
    "lookup",
    "usage",
    "UsageInfo",
    "entry",
    "LSJEntry",
    "LSJLexicon",
    "LexEntry",
    "LexiconInfo",
    "lexica",
    "use_lexicon",
    "disable_lexicon",
    "active_lexica",
    "lexicon_link",
    "parse",
    "use_parser",
    "disable_parser",
    "evaluate_parser",
    "DepTree",
    "DepToken",
    "use_tagger",
    "disable_tagger",
    "evaluate_tagger",
    "use_lemmatizer",
    "disable_lemmatizer",
    "evaluate_lemmatizer",
    "use_neural_lemmatizer",
    "disable_neural_lemmatizer",
    "bootstrap_ud",
    "UDComment",
    "UDDependency",
    "UDDocument",
    "UDEmptyNode",
    "UDItem",
    "UDMiscEntry",
    "UDMultiwordToken",
    "UDNodeID",
    "UDOpaqueRow",
    "UDProjection",
    "UDRow",
    "UDSentence",
    "UDToken",
    "UnsupportedUDStructureError",
    "dump_conllu",
    "dumps_conllu",
    "load_conllu",
    "load_conllu_document",
    "loads_conllu",
    "write_conllu",
    "evaluate_on_proiel",
    "proiel_drift",
    "DriftReport",
    "proiel_convention_report",
    "ConventionReport",
    "FeatureConventionStat",
    "DeprelConfusion",
    "ErrorAnalysis",
    "PosStat",
    "analyze_errors",
    "annotate_corpus",
    "missing_forms",
    "MissingForm",
    "explain_pipeline",
    "use_calibration",
    "use_calibration_registry",
    "active_registry",
    "disable_calibration",
    "Calibration",
    "CalibrationEntry",
    "CalibrationRegistry",
    "CalibrationResolution",
    "ConfidenceResult",
    "TokenConfidence",
    "SentenceConfidence",
    "CoverageRiskPoint",
    "PolicyDecision",
    "AbstentionPolicy",
    "UncalibratedConfidenceError",
    "brier_score",
    "canonical_json",
    "canonical_sha256",
    "coverage_risk_curve",
    "fit_temperature",
    "fit_logit_affine",
    "ece",
    "temperature_softmax",
    "top1_confidence",
    "profile_text",
    "list_annotation_profiles",
    "list_domain_profiles",
    "get_annotation_profile",
    "get_domain_profile",
    "canonical_analysis_profile",
    "AnnotationProfile",
    "DomainProfile",
    "LabelMapping",
    "AmbiguityDisclosure",
    "ProfileEvidence",
    "PostprocessingStep",
    "AnalysisProfile",
    "ProfileError",
    "ProfileSchemaError",
    "ProfileMappingError",
    "render_explanations",
    "TextProfile",
    "TokenExplanation",
    "proiel_error_analysis",
    "nt_error_analysis",
    "ud_error_analysis",
    "heldout_error_analysis",
    "evaluate_on_ud",
    "evaluate_by_genre",
    "evaluate_on_papygreek",
    "evaluate_on_papygreek_dev",
    "papygreek_path",
    "papygreek_orig_path",
    "papygreek_dev_path",
    "papygreek_convention_report",
    "PapyGreekConventionReport",
    "evaluate_on_dbbe",
    "dbbe_path",
    "evaluate_on_verse",
    "verse_path",
    "eval_receipt",
    "EvalReceipt",
    "use_neural_pipeline",
    "neural_variant",
    "neural_variants",
    "variant_registry_sha256",
    "disable_neural_pipeline",
    "analyze_sentence",
    "analyze_sentences",
    "iter_analyze_sentences",
    "neural_backend_info",
    "SentenceAnalysis",
    "AnalysisReceipt",
    "ModelBundleManifest",
    "ModelBundleError",
    "NeuralInputTooLongError",
    "NeuralWindowingError",
    "ReceiptMismatchError",
    "NeuralPipelineNotLoadedError",
    "NeuralRuntimeVariant",
    "NeuralVariantLabel",
    "NeuralVariantError",
    "NeuralVariantUnavailableError",
    "agdt_ud_overlap",
    "load_proiel_gold",
    "proiel_dir",
    "ParserNotLoadedError",
    "TaggerNotLoadedError",
    "LemmatizerNotLoadedError",
    "NeuralLemmatizerNotLoadedError",
    "LexiconNotLoadedError",
    "bible",
    "CONSTRUCTION_CATALOG",
    "ConstructionMatch",
    "NarrowedLexiconEntry",
    "SenseMatch",
    "TokenValencyContext",
    "extract_valency_context",
    "narrow_lexicon_senses",
    "recognize_constructions",
    "ClauseNode",
    "SentenceDiagram",
    "build_clause_tree",
    "diagram_sentence",
    "render_clause_diagram_svg",
    "render_clause_diagram_text",
    "render_dependency_svg",
    "render_sentence_html",
    "AnaphoraLink",
    "DiscourseAnalysis",
    "EntityChain",
    "EntityMention",
    "ProDropSubject",
    "render_discourse_report",
    "track_discourse",
    "NAMED_SYNTACTIC_PATTERNS",
    "PREBUILT_SYNTACTIC_CORPORA",
    "SyntacticMatch",
    "SyntacticNode",
    "ValencyComparison",
    "ValencyFrame",
    "ValencyProfile",
    "build_syntactic_index",
    "compare_valency",
    "list_named_patterns",
    "named_pattern",
    "parse_syntax_query",
    "profile_valency",
    "search_syntax",
    "syntax_db_path",
    "syntax_db_status",
    "syntactic_index_status",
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


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
