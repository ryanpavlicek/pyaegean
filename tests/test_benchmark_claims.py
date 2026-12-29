"""The published benchmark numbers stay pinned to their evidence registry.

Every measured figure in docs/benchmarks.md (and its README / wiki echoes) must match
training/results/published-claims.json, the single canonical registry. This makes number
drift a test failure instead of a silent divergence: editing a doc number without
re-measuring (or re-measuring without updating the docs) fails here. The registry itself
is checked against reality by ``scripts/check_benchmarks.py --measure`` (weekly CI + the
pre-cut gate), which re-runs the offline-stack rows; the neural rows are pinned by the
immutable sha256 release asset and the training/results evidence files.
"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_V4_EVIDENCE = "training/results/v4-locked-test-qualification-2026-11-30.json"


def _claims() -> dict:
    return json.loads((ROOT / "training/results/published-claims.json").read_text(encoding="utf-8"))


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def test_registry_agrees_with_the_remeasure_evidence() -> None:
    """Every neural accuracy row must equal the newest full-protocol evidence file
    (the 2026-11-30 grc-joint-v4 one-shot locked-test qualification). Earlier v3 files
    remain immutable historical evidence for their own historical diagnostics."""
    claims = _claims()
    ev = json.loads(_read(_V4_EVIDENCE))
    res = ev["results_full_precision"]
    row = claims["neural_ud_perseus_test"]
    for metric in ("lemma", "uas", "las", "upos", "ufeats", "xpos", "clas"):
        assert row[metric] == round(res["perseus_test"][metric] * 100, 2), metric
    for metric in ("tokens", "sentences", "upos", "xpos", "ufeats", "lemma", "lemma_with_oov_reranker", "uas", "las"):
        assert row["raw_text"][metric] == round(res["perseus_test_raw_text"][metric] * 100, 2), metric

    prow = claims["neural_ud_proiel_test"]
    assert prow["schema"] == "koine_proiel"
    for metric in ("lemma", "uas", "las", "upos", "ufeats", "clas"):
        assert prow[metric] == round(res["proiel_ud_test_koine_proiel"][metric] * 100, 2), metric
        assert prow["default_agdt_schema"][metric] == round(
            res["proiel_ud_test_agdt_perseus"][metric] * 100, 2
        ), f"default_agdt_schema.{metric}"

    nt_res = res["nt_whole"]
    nt = claims["neural_nt"]
    assert nt["lemma"] == round(nt_res["lemma"] * 100, 2)
    assert nt["lemma_with_oov_reranker"] == round(nt_res["lemma_with_oov_reranker"] * 100, 2)
    assert nt["upos_reconciled"] == round(nt_res["upos_reconciled"] * 100, 2)
    assert nt["n_tokens"] == nt_res["n_tokens"]


def test_doc_confidence_intervals_match_the_bootstrap_evidence() -> None:
    """The stated 95% CI cells must come from the recorded bootstrap evidence file,
    and the evidence's point estimates must agree with the registry pins."""
    claims = _claims()["neural_ud_perseus_test"]
    doc = _read("docs/benchmarks.md")
    page = _read("wiki/Benchmarks.md")
    ev = json.loads(_read(_V4_EVIDENCE))
    for metric, interval in ev["perseus_bootstrap_95_percent"].items():
        assert round(interval["point"] * 100, 2) == claims[metric], metric
        cell = f"[{interval['low'] * 100:.2f}, {interval['high'] * 100:.2f}]"
        assert cell in doc, f"{metric} CI {cell} missing from docs/benchmarks.md"
        assert cell in page, f"{metric} CI {cell} missing from wiki/Benchmarks.md"


def test_calibration_doc_cells_match_the_registry_and_evidence() -> None:
    """The calibration section's temperatures and ECE percentages must derive from the
    registry block, which must itself match the evidence file (full precision)."""
    reg = _claims()["calibration_ece"]
    ev = json.loads(_read(_V4_EVIDENCE))
    cal = ev["calibration_scalar"]["calibration"]
    te = ev["calibration_scalar"]["perseus_test_ece"]
    assert round(cal["temperature"]["upos"], 4) == reg["upos_temperature"]
    assert round(cal["temperature"]["lemma"], 4) == reg["lemma_temperature"]
    assert round(cal["ece_before"]["upos"], 4) == reg["dev_ece_upos_before"]
    assert round(cal["ece_after"]["upos"], 4) == reg["dev_ece_upos_after"]
    assert round(cal["ece_before"]["lemma"], 4) == reg["dev_ece_lemma_before"]
    assert round(cal["ece_after"]["lemma"], 4) == reg["dev_ece_lemma_after"]
    assert round(te["test_ece_upos_uncalibrated"], 4) == reg["test_ece_upos_uncalibrated"]
    assert round(te["test_ece_upos"], 4) == reg["test_ece_upos"]
    assert round(te["test_ece_lemma_uncalibrated"], 4) == reg["test_ece_lemma_uncalibrated"]
    assert round(te["test_ece_lemma"], 4) == reg["test_ece_lemma"]
    for rel in ("docs/benchmarks.md", "wiki/Benchmarks.md"):
        doc = _read(rel)
        assert f"| UPOS | {reg['upos_temperature']:.2f} | " in doc, rel
        assert f"| Lemma | {reg['lemma_temperature']:.2f} | " in doc, rel
        for key, pct in (
            ("dev_ece_upos_before", "0.96%"), ("dev_ece_upos_after", "0.21%"),
            ("dev_ece_lemma_before", "2.39%"), ("dev_ece_lemma_after", "2.73%"),
            ("test_ece_upos_uncalibrated", "1.94%"), ("test_ece_upos", "0.82%"),
            ("test_ece_lemma", "3.51%"),
        ):
            assert f"{reg[key] * 100:.2f}%" == pct, key
            assert pct in doc, f"{key} ({pct}) missing from {rel}"
    # the shipped bundled calibration carries exactly the fitted temperatures
    bundled = json.loads(_read("src/aegean/data/bundled/greek/calibration.json"))
    assert bundled["temperature"] == cal["temperature"]


def test_papygreek_row_matches_registry_and_evidence() -> None:
    from aegean.data import _REMOTE

    claims = _claims()["neural_papygreek_test"]
    ev = json.loads(_read(_V4_EVIDENCE))
    res = ev["results_full_precision"]["papygreek_regularized"]
    for metric in ("upos", "xpos", "ufeats", "lemma", "uas", "las", "clas"):
        assert claims[metric] == round(res[metric] * 100, 2), metric
    assert claims["n_words"] == res["n_words"]
    assert claims["n_sentences"] == res["n_sentences"]
    correction = json.loads(
        _read("training/results/papygreek-work-disjoint-correction.json")
    )
    assert correction["counts"]["new_regularized_tokens"] == res["n_words"]
    assert correction["counts"]["new_regularized_sentences"] == res["n_sentences"]
    assert correction["artifacts"]["new_regularized"]["sha256"] == _REMOTE["papygreek-fold"].sha256
    assert correction["counts"]["removed_sentences"] == 145
    assert correction["counts"]["removed_tokens"] == 1878
    assert "complete coverage" in ev["protocol"]
    for rel in ("docs/benchmarks.md", "wiki/Benchmarks.md"):
        doc = _read(rel)
        for metric in ("upos", "xpos", "ufeats", "lemma", "uas", "las", "clas"):
            assert f"{claims[metric]:.2f}" in doc, f"papygreek {metric} missing from {rel}"
        assert f"{claims['n_words']:,}" in doc, rel


def test_papygreek_decomposition_matches_registry_and_evidence() -> None:
    """The historical grc-joint-v3 PapyGreek convention decomposition (measurement only)
    stays pinned: registry block == evidence file == the doc echoes."""
    reg = _claims()["papygreek_convention_decomposition"]
    ev = json.loads(
        _read("training/results/papygreek-convention-decomp-v2-2026-07-15.json")
    )
    x = ev["xpos_decomposition"]
    assert reg["xpos_gap_points"] == round(x["gap_pct"], 2)
    assert reg["xpos_coordinator_points"] == round(
        x["buckets_points"]["coordinator_poscode"], 2
    )
    assert reg["xpos_common_gender_points"] == round(
        x["buckets_points"]["common_gender"], 2
    )
    assert reg["xpos_underscore_encoding_points"] == round(
        x["buckets_points"]["underscore_encoding"], 2
    )
    assert reg["xpos_residual_real_points"] == round(
        x["buckets_points"]["residual_real"], 2
    )
    assert reg["xpos_convention_encoding_subtotal_points"] == round(
        x["convention_encoding_subtotal_points"], 2
    )
    assert reg["xpos_forgiving_convention_pct"] == round(
        x["xpos_forgiving_convention_pct"], 2
    )
    u = ev["upos_decomposition"]
    assert reg["upos_gap_points"] == round(u["gap_pct"], 2)
    assert reg["upos_coordinator_points"] == round(u["coordinator_gap_points"], 2)
    assert reg["coordinator_share_of_upos_errors"] == round(
        u["coordinator_share_of_upos_errors_pct"], 2
    )
    assert "historical grc-joint-v3" in reg["protocol"]
    for doc in ("docs/benchmarks.md", "wiki/Benchmarks.md"):
        text = _read(doc)
        for token in ("58.79", "13.31", "90.50"):
            assert token in text, f"{token} missing from {doc}"


def test_proiel_decomposition_is_labeled_as_a_batched_diagnostic() -> None:
    """The historical grc-joint-v3 PROIEL convention buckets remain pinned while the
    one-token difference from the historical v3 sequential headline is explicit."""
    reg = _claims()["proiel_convention_decomposition"]
    old = json.loads(_read("training/results/proiel-convention-decomp-2026-07-11.json"))
    v3_ref = json.loads(_read("training/results/decoder-v2-remeasure-2026-07-18.json"))
    assert reg["ufeats_gap_points"] == round(old["ufeats_decomposition"]["gap_total_pts"], 1)
    assert reg["label_only_tokens"] == old["las_decomposition"]["label_only_errors"]
    diagnostic = v3_ref["proiel_convention_diagnostic"]
    diagnostic_uas = diagnostic["uas"]
    assert round(diagnostic_uas * 100, 4) == old["recomputed"]["uas"]
    sequential_uas = v3_ref["results_full_precision"]["proiel_ud_test"]["uas"]
    assert round(abs(diagnostic_uas - sequential_uas) * old["n_words"]) == 1
    assert diagnostic["difference_from_sequential_headline"]["correct_tokens"] == 1
    assert "batch-size-32 diagnostic" in reg["protocol"]
    assert "not represented as an exact reproduction" in reg["protocol"]


def test_documentary_lever_variants_match_registry_and_evidence() -> None:
    """The opt-in documentary-lever variant row stays pinned to its one-shot
    sequential test-fold evidence; the baseline PapyGreek row is untouched by it."""
    row = _claims()["neural_papygreek_test"]
    ev = json.loads(_read(row["variant_evidence"]))
    assert row["variant_evidence"] in _read("docs/benchmarks.md")
    res = ev["results_full_precision"]["papygreek_documentary_reconciliation"]
    rec = row["documentary_reconciliation"]
    for metric in ("upos", "xpos", "ufeats", "lemma", "uas", "las", "clas"):
        assert rec[metric] == round(res[metric] * 100, 2), f"documentary_reconciliation.{metric}"
    assert rec["reconciled_upos_cells"] == res["reconciled_cells"]["upos"] == 102
    assert rec["reconciled_xpos_cells"] == res["reconciled_cells"]["xpos"] == 99
    # Lever A shares every metric with the baseline except UPOS and XPOS
    assert rec["ufeats"] == row["ufeats"] and rec["lemma"] == row["lemma"]
    assert rec["uas"] == row["uas"] and rec["las"] == row["las"]
    for rel in ("docs/benchmarks.md", "wiki/Benchmarks.md"):
        doc = _read(rel)
        assert f"{rec['upos']:.2f}" in doc and f"{rec['xpos']:.2f}" in doc, rel


def test_verse_fold_row_matches_registry_and_evidence() -> None:
    """The small-sample verse row (a leakage-clean tragedy evaluation) stays pinned
    to the canonical sequential evidence. The fold is tragedy-only since v2."""
    reg = _claims()["neural_verse_test"]
    ev = json.loads(_read(_V4_EVIDENCE))
    res = ev["results_full_precision"]["verse_tragedy"]
    for metric in ("upos", "xpos", "ufeats", "lemma", "uas", "las", "clas"):
        assert reg["tragedy"][metric] == round(res[metric] * 100, 2), metric
    assert reg["tragedy"]["n_words"] == res["n_words"] == 735
    assert reg["tragedy"]["las_ci_95"] == res["bootstrap_999"]["las_ci_95"]
    assert "hexameter" not in reg, "the prose-paraphrase sliver must never be a pinned track"
    assert "all" not in reg, "the fold is tragedy-only; an 'all' row would duplicate tragedy"
    assert "small-sample" in reg["note"]
    for rel in ("docs/benchmarks.md", "wiki/Benchmarks.md"):
        doc = _read(rel)
        for token in (
            f"{reg['tragedy']['upos']:.2f}",
            f"{reg['tragedy']['ufeats']:.2f}",
            f"{reg['tragedy']['lemma']:.2f}",
            f"{reg['tragedy']['uas']:.2f}",
            f"{reg['tragedy']['las']:.2f}",
        ):
            assert token in doc, f"verse tragedy {token} missing from {rel}"


def test_orig_layer_and_dbbe_rows_match_registry_and_evidence() -> None:
    """The diplomatic-orthography and Byzantine-tagging rows stay pinned to their
    one-shot sequential evidence, and each carries its caveat note."""
    reg = _claims()
    row = reg["neural_papygreek_test"]["orig_layer"]
    ev = json.loads(_read(row["source_evidence"]))
    for metric in ("upos", "xpos", "ufeats", "lemma", "uas", "las", "clas"):
        value = ev["results_full_precision"]["papygreek_diplomatic"][metric]
        assert row[metric] == round(value * 100, 2), metric
    drow = reg["neural_dbbe_test"]
    ev2 = json.loads(_read(drow["source_evidence"]))
    for metric in ("upos", "xpos", "ufeats", "lemma", "lemma_with_oov_reranker"):
        assert drow[metric] == round(ev2["results_full_precision"]["dbbe_test"][metric] * 100, 2), metric
    assert all(drow.get(metric) is None for metric in ("uas", "las", "clas"))
    assert "tagging only" in drow["note"]
    doc = _read("docs/benchmarks.md")
    assert row["source_evidence"] in doc and drow["source_evidence"] in doc
    precision = ev["results_full_precision"]
    lemma_delta = (precision["papygreek_regularized"]["lemma"] - precision["papygreek_diplomatic"]["lemma"]) * 100
    assert f"−{lemma_delta:.2f} points" in doc
    for rel in ("docs/benchmarks.md", "wiki/Benchmarks.md"):
        text = _read(rel)
        for token in (
            f"{row['lemma']:.2f}",
            f"{row['las']:.2f}",
            f"{drow['upos']:.2f}",
            f"{drow['xpos']:.2f}",
            f"{drow['ufeats']:.2f}",
            f"{drow['lemma']:.2f}",
        ):
            assert token in text, f"{token} missing from {rel}"


def test_procrustes_null_matches_registry_and_evidence() -> None:
    """The measured Procrustes null (an exploratory negative result) stays pinned."""
    reg = _claims()["procrustes_null"]
    ev = json.loads(_read("training/results/procrustes-null-2026-07-11.json"))
    loo = ev["leave_one_out_null"]
    assert reg["loo_top1"] == loo["top1"]
    assert reg["loo_top5"] == round(loo["top5"], 4)
    assert reg["loo_median_rank"] == loo["median_rank"]
    assert reg["chance_median"] == loo["chance_median"]
    assert reg["n_pairs"] == loo["n_pairs"]
    assert reg["n_targets"] == loo["n_targets"]
    ident = ev["identity_sanity_floor"]
    assert reg["identity_top1"] == round(ident["top1_recovery"], 4)
    assert reg["identity_top5"] == round(ident["top5_recovery"], 4)


def test_registry_agrees_with_the_quantize_size_evidence() -> None:
    claims = _claims()
    ev = json.loads(_read(_V4_EVIDENCE))
    q = claims["quantization"]
    assert q["tar_gz_bytes"] == ev["model"]["tar_gz_bytes"]
    assert q["onnx_bytes"] == ev["model"]["onnx_bytes"]
    assert q["fp32_onnx_bytes"] == ev["model"]["fp32_onnx_bytes"]
    assert q["min_18_head_parity"] == ev["quantization_parity"]["perseus_dev_200sent_3931tok_min_18_head_parity"]
    assert q["dynamic_batch4_parity"] == ev["quantization_parity"]["dynamic_batch4_64sent_1280tok_min_18_head_parity"]
    assert q["gpu_vs_cpu_parity"] == ev["quantization_parity"]["gpu_vs_cpu_200sent_3931tok_min_18_head_parity"]


def test_registry_agrees_with_the_seed_replicate_evidence() -> None:
    claims = _claims()["neural_seed_replicates"]
    summary = json.loads(_read("training/results/seed-grc-joint-v2/summary.json"))
    assert round(summary["las"]["mean"], 2) == claims["las_mean"]
    assert round(summary["las"]["std"], 2) == claims["las_std"]
    assert round(summary["uas"]["mean"], 2) == claims["uas_mean"]
    assert round(summary["uas"]["std"], 2) == claims["uas_std"]
    assert claims["decoder"] == "pyaegean-release-single-root-mst-v1"
    assert "historical training evidence" in claims["claim_status"]


def test_benchmarks_doc_carries_the_neural_rows() -> None:
    claims = _claims()
    doc = _read("docs/benchmarks.md")
    for metric, v in claims["neural_ud_perseus_test"].items():
        if isinstance(v, float):
            assert f"{v:.2f}" in doc, f"Perseus {metric} {v} missing from docs/benchmarks.md"
    for metric in ("lemma", "uas", "las", "upos", "ufeats"):
        v = claims["neural_ud_proiel_test"][metric]
        assert f"{v:.2f}" in doc, f"PROIEL koine_proiel {metric} {v} missing from docs/benchmarks.md"
        vd = claims["neural_ud_proiel_test"]["default_agdt_schema"][metric]
        assert f"{vd:.2f}" in doc, f"PROIEL agdt_perseus {metric} {vd} missing from docs/benchmarks.md"
    seeds = claims["neural_seed_replicates"]
    assert f"LAS {seeds['las_mean']:.2f} ± {seeds['las_std']:.2f}" in doc
    assert "historical decoder-v1 training replication" in doc.lower()


def test_benchmarks_doc_carries_the_offline_baseline_rows() -> None:
    claims = _claims()["offline_baseline_ud"]
    doc = _read("docs/benchmarks.md")
    for fold in ("perseus_test", "proiel_test"):
        for metric, v in claims[fold].items():
            assert f"{v:.2f}" in doc, f"baseline {fold} {metric} {v} missing from docs/benchmarks.md"
    assert f"{claims['proiel_lemma_with_neural_lemmatizer']:.2f}" in doc


def test_benchmarks_doc_carries_the_nt_row() -> None:
    claims = _claims()["neural_nt"]
    doc = _read("docs/benchmarks.md")
    assert f"{claims['lemma']:.2f}" in doc
    assert f"{claims['lemma_with_oov_reranker']:.2f}" in doc
    assert f"{claims['upos_reconciled']:.2f}" in doc
    assert f"{claims['n_tokens']:,}" in doc


def test_benchmarks_doc_quantization_sizes_match_evidence() -> None:
    q = _claims()["quantization"]
    for rel in ("docs/benchmarks.md", "wiki/Benchmarks.md"):
        doc = _read(rel)
        # the docs state rounded decimal MB figures; they must round from the measured bytes
        for label, b in (
            ("179 MB", q["tar_gz_bytes"]),
            ("190 MB", q["onnx_bytes"]),
            ("579 MB", q["fp32_onnx_bytes"]),
        ):
            assert label in doc, f"{label} missing from {rel}"
            assert int(label.split()[0]) == round(b / 1e6) or int(label.split()[0]) == b // 10**6, label


def test_throughput_claims_match_the_registry() -> None:
    """The CPU-throughput figures (quantized range + fp32 comparison) must match the
    registry wherever they are stated."""
    t = _claims()["throughput_cpu"]
    rng = t["quantized_words_per_s"]
    for rel in ("docs/benchmarks.md", "wiki/Greek-NLP.md"):
        assert f"{rng} words/s" in _read(rel).replace("words/second", "words/s"), rel
    assert f"{t['fp32_words_per_s_approx']} words/s" in _read("docs/benchmarks.md")


def test_benchmarks_doc_bootstrap_count_matches_the_default() -> None:
    """The stated resample count must be bootstrap_ud's actual default, so the
    documented reproduction command runs the documented protocol."""
    import inspect

    from aegean import greek

    n = _claims()["bootstrap"]["n_resamples"]
    default = inspect.signature(greek.bootstrap_ud).parameters["n_resamples"].default
    assert default == n
    assert f"{n} resamples" in _read("docs/benchmarks.md")


def test_benchmarks_doc_out_of_domain_lead_is_reconstructible() -> None:
    """The stated lead must be derivable from the two datapoints the doc itself cites."""
    lead = _claims()["out_of_domain_lead"]
    doc = _read("docs/benchmarks.md")
    assert round(lead["pyaegean_proiel_uas"] - lead["stanza_perseus_proiel_uas"]) == lead["stated_lead"]
    assert f"{lead['pyaegean_proiel_uas']:.2f}" in doc
    assert f"{lead['stanza_perseus_proiel_uas']:.2f}" in doc
    assert f"~{lead['stated_lead']} UAS" in doc


def test_readme_and_wiki_echoes_match_the_registry() -> None:
    """The 1-decimal headline echoes outside docs/benchmarks.md must round from the
    FULL-PRECISION evidence, not from the registry's 2-decimal cells, because
    re-rounding an already-rounded pin can change the displayed tenth."""
    ev = json.loads(_read(_V4_EVIDENCE))
    per = ev["results_full_precision"]["perseus_test"]
    row = _claims()["neural_ud_perseus_test"]
    rounded = {m: f"{per[m] * 100:.1f}" for m in ("upos", "ufeats", "lemma", "uas", "las")}
    for m, v in rounded.items():
        assert abs(float(v) - row[m]) < 0.06, m
    prose = f"{rounded['upos']} UPOS / {rounded['ufeats']} UFeats / {rounded['lemma']} lemma"
    for rel in ("README.md", "wiki/Home.md"):
        text = _read(rel)
        assert prose in text, f"{rel} headline echo does not match the registry"
        assert f"{rounded['uas']} UAS" in text
        assert f"{rounded['las']} LAS" in text
    table_row = f"**{rounded['upos']}** | **{rounded['ufeats']}** | **{rounded['lemma']}** | **{rounded['uas']}** | **{rounded['las']}**"
    assert table_row in _read("wiki/Greek-NLP.md"), (
        "wiki/Greek-NLP.md neural table row does not match the registry"
    )


def test_limitations_offline_lemma_claim_matches_the_registry() -> None:
    claims = _claims()["offline_nt_lemma"]
    text = _read("wiki/Limitations.md")
    assert f"~{round(claims['lemma'])}%" in text  # "~67% on the full NT"
    lift = f"{claims['with_paradigms']:.2f}%"
    assert lift in text
    assert lift in _read("wiki/Benchmarks.md")
    ev = json.loads(_read("training/results/paradigms-guards-2026-07-11.json"))
    assert round(ev["results"]["with_paradigms_lemma"] * 100, 2) == claims["with_paradigms"]
    assert round(ev["results"]["baseline_lemma"] * 100, 2) == claims["lemma"]


def test_wiki_benchmarks_page_matches_the_registry() -> None:
    """The public wiki Benchmarks page must keep every measured figure pinned to the
    registry, exactly as for docs/benchmarks.md."""
    claims = _claims()
    page = _read("wiki/Benchmarks.md")
    for metric, v in claims["neural_ud_perseus_test"].items():
        if isinstance(v, float):
            assert f"{v:.2f}" in page, f"Perseus {metric} {v} missing from wiki/Benchmarks.md"
    for metric in ("lemma", "uas", "las", "upos", "ufeats"):
        v = claims["neural_ud_proiel_test"][metric]
        assert f"{v:.2f}" in page, f"PROIEL koine_proiel {metric} {v} missing from wiki/Benchmarks.md"
        vd = claims["neural_ud_proiel_test"]["default_agdt_schema"][metric]
        assert f"{vd:.2f}" in page, f"PROIEL agdt_perseus {metric} {vd} missing from wiki/Benchmarks.md"
    for fold in ("perseus_test", "proiel_test"):
        for metric, v in claims["offline_baseline_ud"][fold].items():
            assert f"{v:.2f}" in page, f"baseline {fold} {metric} {v} missing from wiki/Benchmarks.md"
    assert f"{claims['neural_nt']['lemma']:.2f}" in page
    assert f"{claims['neural_nt']['lemma_with_oov_reranker']:.2f}" in page
    assert f"{claims['neural_nt']['upos_reconciled']:.2f}" in page
    assert f"~{round(claims['offline_nt_lemma']['lemma'])}%" in page


def test_oov_reranker_and_schema2_calibration_match_registry_and_evidence() -> None:
    """The opt-in OOV lemma reranker and Schema-2 calibration registry tables stay pinned
    to their immutable evidence file and bundled SHA-256 artifacts."""
    from aegean.greek.confidence import CalibrationRegistry
    from aegean.greek.lemma_rerank import LemmaRerankerConfig

    claims = _claims()
    ev = json.loads(_read(_V4_EVIDENCE))
    doc = _read("docs/benchmarks.md")
    wiki_doc = _read("wiki/Benchmarks.md")

    rerank_reg = claims["oov_lemma_reranker_v1"]
    assert LemmaRerankerConfig.bundled().sha256 == rerank_reg["bundled_config_sha256"]
    assert ev["artifacts"]["bundled_reranker_sha256"] == rerank_reg["bundled_config_sha256"]
    assert rerank_reg["aggregate_tokens"] == ev["aggregate_oov_weighted_top10"]["tokens"]
    assert rerank_reg["aggregate_helped"] == ev["aggregate_oov_weighted_top10"]["helped"]
    assert rerank_reg["aggregate_harmed"] == ev["aggregate_oov_weighted_top10"]["harmed"]
    assert rerank_reg["aggregate_net"] == ev["aggregate_oov_weighted_top10"]["net"]
    assert f"{rerank_reg['aggregate_tokens']:,}" in doc
    assert f"{rerank_reg['aggregate_helped']:,}" in doc
    assert f"+{rerank_reg['aggregate_net']:,}" in doc

    cal_reg = claims["calibration_registry_v2"]
    assert CalibrationRegistry.bundled().sha256 == cal_reg["bundled_registry_sha256"]
    assert ev["artifacts"]["bundled_calibration_registry_sha256"] == cal_reg["bundled_registry_sha256"]

    for fold in ("perseus_test", "proiel_test", "verse_tragedy", "papygreek_test_reg", "papygreek_test_orig"):
        ev_fold = ev["folds"][fold]
        rr_row = rerank_reg["folds"][fold]
        assert rr_row["v4_baseline"] == round(ev_fold["reranking"]["v4_baseline"]["accuracy"] * 100, 2)
        assert rr_row["unique_deterministic"] == round(
            ev_fold["reranking"]["oov_unique_deterministic"]["accuracy"] * 100, 2,
        )
        assert rr_row["weighted_top10"] == round(
            ev_fold["reranking"]["oov_weighted_top10"]["accuracy"] * 100, 2,
        )
        assert f"**{rr_row['weighted_top10']:.2f}**" in doc, fold
        assert f"**{rr_row['weighted_top10']:.2f}**" in wiki_doc, fold

        cal_row = cal_reg["folds"][fold]
        assert cal_row["lemma_raw_ece15"] == round(ev_fold["calibration_tasks"]["lemma"]["raw_ece15"] * 100, 2)
        assert cal_row["lemma_cal_ece15"] == round(ev_fold["calibration_tasks"]["lemma"]["cal_ece15"] * 100, 2)
        assert cal_row["review_10pct_schema2_recall"] == round(
            ev_fold["review_budgets"]["schema2_calibrated_per_route"]["budget_10pct"]["error_recall"] * 100,
            1,
        )
        assert f"**{cal_row['lemma_cal_ece15']:.2f}%**" in doc, fold
        assert f"**{cal_row['review_10pct_schema2_recall']:.1f}%**" in doc, fold
        assert f"**{cal_row['lemma_cal_ece15']:.2f}%**" in wiki_doc, fold


def test_grc_embed_v1_claims_match_evidence_and_docs() -> None:
    """The grc-embed-v1 locked-test retrieval benchmarks stay pinned across
    published-claims.json, the evidence JSON, _REMOTE['grc-embed'], and docs."""
    from aegean.data import _REMOTE

    reg = _claims()["neural_embed_v1"]
    ev = json.loads(_read(reg["source_evidence"]))
    assert ev["locked_test_touched"] is True
    assert reg["asset_sha256"] == ev["model"]["asset_sha256"] == _REMOTE["grc-embed"].sha256
    assert reg["tar_gz_bytes"] == ev["model"]["tar_gz_bytes"]
    assert reg["onnx_bytes"] == ev["model"]["onnx_bytes"]
    assert reg["n_test_pairs"] == ev["dataset_receipt"]["test_pairs"] == 6531
    assert reg["gallery_size"] == ev["locked_test_results"]["onnx_quant"]["gallery_size"] == 6483

    qp = ev["quantization_parity"]
    assert reg["fp32_vs_onnx_cpu_mean_cosine"] == round(qp["fp32_vs_onnx_cpu"]["mean_cosine"], 4)
    assert reg["fp32_vs_onnx_cpu_top10_overlap"] == round(qp["fp32_vs_onnx_cpu"]["top_k_overlap"] * 100, 1)
    assert reg["cpu_batch1_vs_batch8_mean_cosine"] == round(qp["cpu_batch1_vs_batch8"]["mean_cosine"], 4)
    assert reg["cpu_vs_cuda_mean_cosine"] == round(qp["cpu_vs_cuda"]["mean_cosine"], 4)

    for key in ("onnx_quant", "lexical_baseline"):
        ev_ov = ev["locked_test_results"][key]["overall"]
        reg_ov = reg[key]
        assert reg_ov["mrr_at_10"] == round(ev_ov["mrr_at_10"], 4), key
        assert reg_ov["ndcg_at_10"] == round(ev_ov["ndcg_at_10"], 4), key
        for pct_k in ("recall_at_1", "recall_at_5", "recall_at_10", "hard_neg_win_rate"):
            assert reg_ov[pct_k] == round(ev_ov[pct_k] * 100, 2), f"{key}.{pct_k}"

    for dim_s, reg_m in reg["matryoshka"].items():
        ev_m = ev["locked_test_results"]["onnx_quant"]["matryoshka"][dim_s]
        assert reg_m["mrr_at_10"] == round(ev_m["mrr_at_10"], 4), dim_s
        for pct_k in ("recall_at_5", "recall_at_10", "hard_neg_win_rate"):
            assert reg_m[pct_k] == round(ev_m[pct_k] * 100, 2), f"matryoshka.{dim_s}.{pct_k}"

    for src, reg_s in reg["by_source_kind_mrr_at_10"].items():
        ev_onx = ev["locked_test_results"]["onnx_quant"]["by_source_kind"][src]
        ev_lex = ev["locked_test_results"]["lexical_baseline"]["by_source_kind"][src]
        assert reg_s["count"] == ev_onx["count"] == ev_lex["count"], src
        assert reg_s["onnx_quant"] == round(ev_onx["mrr_at_10"], 4), src
        assert reg_s["lexical"] == round(ev_lex["mrr_at_10"], 4), src

    for rel in ("docs/benchmarks.md", "wiki/Benchmarks.md"):
        text = _read(rel)
        assert reg["source_evidence"] in text, rel
        for tok in (
            f"{reg['onnx_quant']['mrr_at_10']:.4f}",
            f"{reg['onnx_quant']['recall_at_1']:.2f}",
            f"{reg['onnx_quant']['recall_at_5']:.2f}",
            f"{reg['onnx_quant']['recall_at_10']:.2f}",
            f"{reg['onnx_quant']['ndcg_at_10']:.4f}",
            f"{reg['onnx_quant']['hard_neg_win_rate']:.2f}",
            f"{reg['lexical_baseline']['mrr_at_10']:.4f}",
            f"{reg['matryoshka']['256']['mrr_at_10']:.4f}",
            "115 MB",
            "128 MB",
        ):
            assert tok in text, f"grc-embed-v1 metric {tok} missing from {rel}"

    # 3-decimal MRR / 1-decimal percentage headline echoes in README and wiki/Home
    ev_onx_ov = ev["locked_test_results"]["onnx_quant"]["overall"]
    ev_lex_ov = ev["locked_test_results"]["lexical_baseline"]["overall"]
    headline_mrr = f"{ev_onx_ov['mrr_at_10']:.3f}"
    headline_r5 = f"{ev_onx_ov['recall_at_5'] * 100:.1f}%"
    headline_hn = f"{ev_onx_ov['hard_neg_win_rate'] * 100:.1f}%"
    headline_lex = f"{ev_lex_ov['mrr_at_10']:.3f}"
    for rel in ("README.md", "wiki/Home.md"):
        text = _read(rel)
        for tok in ("grc-embed-v1", headline_mrr, headline_r5, headline_hn, headline_lex):
            assert tok in text, f"grc-embed-v1 echo {tok} missing from {rel}"


def test_grc_restore_v1_claims_match_evidence_and_docs() -> None:
    """The grc-restore-v1 locked-test exploratory restoration benchmarks stay pinned across
    published-claims.json, the evidence JSON, _REMOTE['grc-restore'], and docs."""
    from aegean.data import _REMOTE

    reg = _claims()["neural_restore_v1"]
    ev = json.loads(_read(reg["source_evidence"]))
    assert ev["locked_test_touched"] is True
    assert ev["exploratory"] is True
    assert reg["exploratory"] is True
    assert reg["asset_sha256"] == ev["model"]["asset_sha256"] == _REMOTE["grc-restore"].sha256
    assert reg["tar_gz_bytes"] == ev["model"]["tar_gz_bytes"]
    assert reg["encoder_onnx_mib"] == ev["model"]["encoder_onnx_mib"]
    assert reg["decoder_onnx_mib"] == ev["model"]["decoder_onnx_mib"]
    assert reg["total_onnx_mib"] == ev["model"]["total_onnx_mib"]
    assert reg["n_test_examples"] == ev["dataset_receipt"]["test_examples"] == 5725
    assert reg["total_target_chars"] == ev["locked_test_results"]["onnx_quant"]["overall"]["total_target_chars"] == 42846
    assert reg["n_diplomatic_examples"] == ev["locked_test_results"]["onnx_quant"]["diplomatic_uppercase_view"]["count"] == 1000
    assert reg["exact_length_compliance"] == round(
        ev["locked_test_results"]["onnx_quant"]["overall"]["exact_length_compliance"] * 100, 1
    ) == 100.0

    qp = ev["quantization_parity"]
    assert reg["cpu_vs_cuda_top1_agreement"] == round(qp["cpu_vs_cuda_ep"]["top1_agreement"] * 100, 2)
    assert reg["cpu_vs_cuda_top5_overlap"] == round(qp["cpu_vs_cuda_ep"]["top_k_overlap"] * 100, 2)
    assert reg["cpu_vs_cuda_cer_drift_pp"] == round(qp["cpu_vs_cuda_ep"]["poly_cer_drift_pp"], 2)
    assert reg["fp32_vs_onnx_cpu_top1_agreement"] == round(qp["fp32_vs_onnx_cpu"]["top1_agreement"] * 100, 1)
    assert reg["fp32_vs_onnx_cpu_top5_overlap"] == round(qp["fp32_vs_onnx_cpu"]["top_k_overlap"] * 100, 1)
    assert reg["fp32_vs_onnx_cpu_poly_cer_drift_pp"] == round(qp["fp32_vs_onnx_cpu"]["poly_cer_drift_pp"], 2)
    assert reg["fp32_vs_onnx_cpu_folded_cer_drift_pp"] == round(qp["fp32_vs_onnx_cpu"]["folded_cer_drift_pp"], 2)

    for key in ("onnx_quant", "lexical_baseline"):
        ev_ov = ev["locked_test_results"][key]["overall"]
        reg_ov = reg[key]
        for metric_k in ("cer_micro", "cer_macro", "top1_acc", "top5_acc", "top5_oracle_cer_micro"):
            assert reg_ov["polytonic"][metric_k] == round(ev_ov["polytonic"][metric_k] * 100, 2), f"{key}.poly.{metric_k}"
            assert reg_ov["folded_epigraphic"][metric_k] == round(
                ev_ov["folded_epigraphic"][metric_k] * 100, 2
            ), f"{key}.folded.{metric_k}"
        assert reg_ov["polytonic"]["ece_top1"] == round(ev_ov["polytonic"]["ece_top1"], 4), f"{key}.ece"

        dip_key = "diplomatic_uppercase_view" if key == "onnx_quant" else "diplomatic_uppercase_view_matched_1000"
        ev_dip = ev["locked_test_results"][key][dip_key]["folded_epigraphic"]
        reg_dip = reg_ov["diplomatic_uppercase_1000"]
        for metric_k in ("cer_micro", "top1_acc", "top5_acc", "top5_oracle_cer_micro"):
            assert reg_dip[metric_k] == round(ev_dip[metric_k] * 100, 2), f"{key}.dip.{metric_k}"

    for dom, reg_d in reg["by_domain"].items():
        ev_onx = ev["locked_test_results"]["onnx_quant"]["by_domain"][dom]
        ev_lex = ev["locked_test_results"]["lexical_baseline"]["by_domain"][dom]
        assert reg_d["count"] == ev_onx["count"] == ev_lex["count"], dom
        assert reg_d["onnx_poly_cer"] == round(ev_onx["polytonic"]["cer_micro"] * 100, 2), dom
        assert reg_d["onnx_poly_top1"] == round(ev_onx["polytonic"]["top1_acc"] * 100, 2), dom
        assert reg_d["onnx_poly_top5"] == round(ev_onx["polytonic"]["top5_acc"] * 100, 2), dom
        assert reg_d["onnx_folded_cer"] == round(ev_onx["folded_epigraphic"]["cer_micro"] * 100, 2), dom
        assert reg_d["onnx_folded_top5"] == round(ev_onx["folded_epigraphic"]["top5_acc"] * 100, 2), dom
        assert reg_d["lexical_poly_cer"] == round(ev_lex["polytonic"]["cer_micro"] * 100, 2), dom
        assert reg_d["lexical_poly_top5"] == round(ev_lex["polytonic"]["top5_acc"] * 100, 2), dom

    for bucket, reg_b in reg["by_length_bucket"].items():
        ev_onx = ev["locked_test_results"]["onnx_quant"]["by_length_bucket"][bucket]
        ev_lex = ev["locked_test_results"]["lexical_baseline"]["by_length_bucket"][bucket]
        assert reg_b["count"] == ev_onx["count"] == ev_lex["count"], bucket
        assert reg_b["onnx_poly_cer"] == round(ev_onx["polytonic"]["cer_micro"] * 100, 2), bucket
        assert reg_b["onnx_poly_top1"] == round(ev_onx["polytonic"]["top1_acc"] * 100, 2), bucket
        assert reg_b["onnx_poly_top5"] == round(ev_onx["polytonic"]["top5_acc"] * 100, 2), bucket
        assert reg_b["lexical_poly_cer"] == round(ev_lex["polytonic"]["cer_micro"] * 100, 2), bucket
        assert reg_b["lexical_poly_top5"] == round(ev_lex["polytonic"]["top5_acc"] * 100, 2), bucket

    for rel in ("docs/benchmarks.md", "wiki/Benchmarks.md"):
        text = _read(rel)
        assert reg["source_evidence"] in text, rel
        for tok in (
            f"{reg['onnx_quant']['polytonic']['cer_micro']:.2f}",
            f"{reg['onnx_quant']['polytonic']['top1_acc']:.2f}",
            f"{reg['onnx_quant']['polytonic']['top5_acc']:.2f}",
            f"{reg['onnx_quant']['polytonic']['ece_top1']:.4f}",
            f"{reg['onnx_quant']['folded_epigraphic']['cer_micro']:.2f}",
            f"{reg['onnx_quant']['folded_epigraphic']['top5_acc']:.2f}",
            f"{reg['lexical_baseline']['polytonic']['cer_micro']:.2f}",
            f"{reg['lexical_baseline']['polytonic']['top5_acc']:.2f}",
            f"{reg['onnx_quant']['diplomatic_uppercase_1000']['cer_micro']:.2f}",
            f"{reg['onnx_quant']['diplomatic_uppercase_1000']['top5_acc']:.2f}",
            "134 MB",
            "140.8 MiB",
            "exploratory=True",
        ):
            assert tok in text, f"grc-restore-v1 metric {tok} missing from {rel}"

    # 1-decimal percentage headline echoes (rounded directly from full precision) in README and wiki/Home
    ev_onx_poly = ev["locked_test_results"]["onnx_quant"]["overall"]["polytonic"]
    ev_lex_poly = ev["locked_test_results"]["lexical_baseline"]["overall"]["polytonic"]
    headline_cer = f"{ev_onx_poly['cer_micro'] * 100:.1f}%"
    headline_top5 = f"{ev_onx_poly['top5_acc'] * 100:.1f}%"
    headline_lex_cer = f"{ev_lex_poly['cer_micro'] * 100:.1f}%"
    for rel in ("README.md", "wiki/Home.md"):
        text = _read(rel)
        for tok in ("grc-restore-v1", headline_cer, headline_top5, headline_lex_cer):
            assert tok in text, f"grc-restore-v1 echo {tok} missing from {rel}"


def test_grc_local_mt_v1_claims_match_evidence_and_docs() -> None:
    """Historical v1 local translation locked-test evidence stays pinned to its immutable
    qualification record after v2 supersedes the default in v0.85.0."""
    from aegean.translate import LOCAL_MT_REPO

    reg = _claims()["grc_local_mt_v1"]
    ev = json.loads(_read(reg["source_evidence"]))
    assert ev["locked_test_touched"] is True
    assert ev["exploratory"] is True
    assert reg["exploratory"] is True
    assert reg["model_id"] == ev["model_id"] == LOCAL_MT_REPO
    assert "historical v1" in reg["claim_status"]
    assert reg["n_passages"] == ev["locked_test_slice"]["n_passages"] == 270
    assert reg["unique_works"] == ev["locked_test_slice"]["unique_works"] == 13

    ev_arts = {a["quant"]: a for a in ev["gguf_artifacts"]}
    for q in ("Q4_K_M", "Q5_K_M", "Q6_K", "Q8_0"):
        assert reg["artifacts"][q]["bytes"] == ev_arts[q]["bytes"], q
        assert reg["artifacts"][q]["sha256"] == ev_arts[q]["sha256"], q

    for variant in (
        "stock_gemma4_12b_q4_k_m",
        "pyaegean_v5_q4_k_m",
        "pyaegean_v5_q5_k_m",
        "pyaegean_v5_q8_0",
    ):
        for mode in ("raw", "grounded"):
            ev_m = ev["locked_test_results"][variant][mode]
            reg_m = reg[variant][mode]
            assert reg_m["chrf_pp"] == round(ev_m["overall"]["chrf_pp"], 2), f"{variant}.{mode}.chrf_pp"
            assert reg_m["bleu"] == round(ev_m["overall"]["bleu"], 2), f"{variant}.{mode}.bleu"
            assert reg_m["probes_weighted_fidelity"] == round(
                ev_m["probes_weighted_fidelity"] * 100, 1
            ), f"{variant}.{mode}.fidelity"
            assert reg_m["tok_per_s"] == round(ev_m["perf"]["tok_per_s"], 1), f"{variant}.{mode}.tok_per_s"


def test_grc_local_mt_v2_claims_match_evidence_and_docs() -> None:
    """Historical v2 local translation locked-test evidence stays pinned to its immutable
    qualification record after v3 supersedes the default in v0.87.0."""
    from aegean.translate import LOCAL_MT_REPO

    reg = _claims()["grc_local_mt_v2"]
    ev = json.loads(_read(reg["source_evidence"]))
    assert ev["locked_test_touched"] is True
    assert ev["exploratory"] is True
    assert reg["exploratory"] is True
    assert reg["release_version"] == ev["release_version"] == "v2"
    assert reg["model_id"] == ev["model_id"] == LOCAL_MT_REPO
    assert "historical v2" in reg["claim_status"]
    assert reg["n_passages"] == ev["locked_test_slice"]["n_passages"] == 360
    assert reg["per_register"] == ev["locked_test_slice"]["per_register"] == 40
    assert reg["n_registers"] == len(ev["locked_test_slice"]["registers"]) == 9
    assert reg["unique_works"] == ev["locked_test_slice"]["unique_works"] == 60

    ev_arts = {a["quant"]: a for a in ev["gguf_artifacts"]}
    for q in ("Q4_K_M", "Q5_K_M", "Q6_K", "Q8_0"):
        assert reg["artifacts"][q]["filename"] == ev_arts[q]["filename"], q
        assert reg["artifacts"][q]["bytes"] == ev_arts[q]["bytes"], q
        assert reg["artifacts"][q]["sha256"] == ev_arts[q]["sha256"], q

    for variant in (
        "stock_gemma4_12b_q4_k_m",
        "pyaegean_v1_q5_k_m",
        "pyaegean_v2_q4_k_m",
        "pyaegean_v2_q5_k_m",
        "pyaegean_v2_q8_0",
    ):
        for mode in ("raw", "grounded"):
            ev_m = ev["locked_test_results"][variant][mode]
            reg_m = reg[variant][mode]
            assert reg_m["chrf_pp"] == round(ev_m["overall"]["chrf_pp"], 2), f"{variant}.{mode}.chrf_pp"
            assert reg_m["bleu"] == round(ev_m["overall"]["bleu"], 2), f"{variant}.{mode}.bleu"
            assert reg_m["probes_weighted_fidelity"] == round(
                ev_m["probes_weighted_fidelity"] * 100, 1
            ), f"{variant}.{mode}.fidelity"
            assert reg_m["tok_per_s"] == round(ev_m["perf"]["tok_per_s"], 1), f"{variant}.{mode}.tok_per_s"
            assert reg_m["empty_outputs"] == ev_m["perf"]["empty_count"], f"{variant}.{mode}.empty"
            assert reg_m["template_leaks"] == ev_m["perf"]["template_or_thinking_leak_count"]


def test_grc_local_mt_v3_claims_match_evidence_and_docs() -> None:
    """The pyaegean-grc-gemma4-12b v3 local translation locked-test benchmarks stay pinned
    across published-claims.json, the v3 evidence JSON, LOCAL_MT_MODELS, and public docs."""
    from aegean.translate import LOCAL_MT_DEFAULT_QUANT, LOCAL_MT_MODELS, LOCAL_MT_REPO

    reg = _claims()["grc_local_mt_v3"]
    ev = json.loads(_read(reg["source_evidence"]))
    assert ev["locked_test_touched"] is True
    assert ev["exploratory"] is True
    assert reg["exploratory"] is True
    assert reg["release_version"] == ev["release_version"] == "v3"
    assert reg["model_id"] == ev["model_id"] == LOCAL_MT_REPO
    assert reg["default_quant"] == LOCAL_MT_DEFAULT_QUANT == "Q5_K_M"
    assert reg["extended_vocab_size"] == ev["vocabulary"]["extended_vocab_size"] == 270336
    assert reg["added_polytonic_greek_tokens"] == ev["vocabulary"]["added_polytonic_greek_tokens"] == 8192
    assert reg["n_passages"] == ev["locked_test_slice"]["n_passages"] == 360
    assert reg["per_register"] == ev["locked_test_slice"]["per_register"] == 40
    assert reg["n_registers"] == len(ev["locked_test_slice"]["registers"]) == 9
    assert reg["unique_works"] == ev["locked_test_slice"]["unique_works"] == 60
    assert reg["zero_empty_outputs_all_v3_quants"] is ev["protocol"]["zero_empty_outputs_all_v3_quants"] is True
    assert reg["zero_template_leaks_all_models"] is ev["protocol"]["zero_template_leaks_all_models"] is True
    assert (
        reg["zero_entity_swaps_all_v3_quants_traps35"]
        is ev["protocol"]["zero_entity_swaps_all_v3_quants_traps35"]
        is True
    )

    ev_arts = {a["quant"]: a for a in ev["gguf_artifacts"]}
    for q in ("Q4_K_M", "Q5_K_M", "Q6_K", "Q8_0"):
        assert reg["artifacts"][q]["filename"] == ev_arts[q]["filename"] == LOCAL_MT_MODELS[q].filename, q
        assert reg["artifacts"][q]["bytes"] == ev_arts[q]["bytes"] == LOCAL_MT_MODELS[q].bytes, q
        assert reg["artifacts"][q]["sha256"] == ev_arts[q]["sha256"] == LOCAL_MT_MODELS[q].sha256, q

    for variant in (
        "stock_gemma4_12b_q4_k_m",
        "pyaegean_v2_q5_k_m",
        "pyaegean_v3_q4_k_m",
        "pyaegean_v3_q5_k_m",
        "pyaegean_v3_q8_0",
    ):
        for mode in ("raw", "grounded"):
            ev_m = ev["locked_test_results"][variant][mode]
            reg_m = reg[variant][mode]
            assert reg_m["chrf_pp"] == round(ev_m["overall"]["chrf_pp"], 2), f"{variant}.{mode}.chrf_pp"
            assert reg_m["bleu"] == round(ev_m["overall"]["bleu"], 2), f"{variant}.{mode}.bleu"
            assert reg_m["probes_weighted_fidelity"] == round(
                ev_m["probes_weighted_fidelity"] * 100, 1
            ), f"{variant}.{mode}.fidelity"
            assert reg_m["tok_per_s"] == round(ev_m["perf"]["tok_per_s"], 1), f"{variant}.{mode}.tok_per_s"
            assert reg_m["empty_outputs"] == ev_m["perf"]["empty_count"], f"{variant}.{mode}.empty"
            assert reg_m["template_leaks"] == ev_m["perf"]["template_or_thinking_leak_count"]
            if variant.startswith("pyaegean_v3_"):
                assert reg_m["non_epic_8_macro_chrf_pp"] == round(
                    ev_m["non_epic_8_domains"]["macro_chrf_pp"], 2
                ), f"{variant}.{mode}.non_epic_8_macro"

    for v3_variant in ("pyaegean_v3_q4_k_m", "pyaegean_v3_q5_k_m", "pyaegean_v3_q8_0"):
        ev_tr = ev["locked_test_results"][v3_variant]["traps_35"]
        reg_tr = reg[v3_variant]["traps_35"]
        assert reg_tr["passed"] == ev_tr["passed"], v3_variant
        assert reg_tr["total"] == ev_tr["total"] == 35, v3_variant
        assert reg_tr["entity_swap_fails"] == ev_tr["entity_swap_fails"] == 0, v3_variant
        assert reg_tr["numeral_fails"] == ev_tr["numeral_fails"] == 0, v3_variant

    ev_q5_reg = ev["locked_test_results"]["pyaegean_v3_q5_k_m"]["grounded"]["per_register"]
    ev_v2_reg = ev["locked_test_results"]["pyaegean_v2_q5_k_m"]["grounded"]["per_register"]
    ev_st_reg = ev["locked_test_results"]["stock_gemma4_12b_q4_k_m"]["grounded"]["per_register"]
    for rname, reg_r in reg["by_register_grounded_q5_k_m"].items():
        assert reg_r["chrf_pp"] == round(ev_q5_reg[rname]["chrf_pp"], 2), rname
        assert reg_r["bleu"] == round(ev_q5_reg[rname]["bleu"], 2), rname
        assert reg_r["v2_chrf_pp"] == round(ev_v2_reg[rname]["chrf_pp"], 2), rname
        assert reg_r["v2_bleu"] == round(ev_v2_reg[rname]["bleu"], 2), rname
        assert reg_r["stock_chrf_pp"] == round(ev_st_reg[rname]["chrf_pp"], 2), rname
        assert reg_r["stock_bleu"] == round(ev_st_reg[rname]["bleu"], 2), rname

    sn_q5 = reg["pyaegean_v3_q5_k_m"]["study_notes"]
    assert sn_q5["structured_ok"] == sn_q5["total"] == 27
    assert sn_q5["ud_tag_leaks"] == 0

    for rel in ("docs/benchmarks.md", "wiki/Benchmarks.md"):
        text = _read(rel)
        assert reg["source_evidence"] in text, rel
        for tok in (
            "pyaegean-grc-gemma4-12b",
            f"{reg['pyaegean_v3_q5_k_m']['grounded']['chrf_pp']:.2f}",
            f"{reg['pyaegean_v3_q5_k_m']['grounded']['bleu']:.2f}",
            f"{reg['pyaegean_v3_q4_k_m']['grounded']['chrf_pp']:.2f}",
            f"{reg['pyaegean_v3_q4_k_m']['grounded']['bleu']:.2f}",
            f"{reg['pyaegean_v3_q8_0']['grounded']['chrf_pp']:.2f}",
            f"{reg['pyaegean_v3_q8_0']['grounded']['bleu']:.2f}",
            f"{reg['pyaegean_v2_q5_k_m']['grounded']['chrf_pp']:.2f}",
            f"{reg['pyaegean_v2_q5_k_m']['grounded']['bleu']:.2f}",
            f"{reg['stock_gemma4_12b_q4_k_m']['grounded']['chrf_pp']:.2f}",
            f"{reg['stock_gemma4_12b_q4_k_m']['grounded']['bleu']:.2f}",
            "93.4%",
            "96.7%",
            "27/27",
            "29/35",
            "7.98 GiB",
            "6.90 GiB",
            "exploratory=True",
        ):
            assert tok in text, f"grc_local_mt_v3 metric {tok} missing from {rel}"

    # 1-decimal headline echoes (rounded directly from full precision) in README and wiki/Home
    ev_q5 = ev["locked_test_results"]["pyaegean_v3_q5_k_m"]["grounded"]["overall"]
    ev_st = ev["locked_test_results"]["stock_gemma4_12b_q4_k_m"]["grounded"]["overall"]
    hl_chrf = f"{ev_q5['chrf_pp']:.1f}"
    hl_bleu = f"{ev_q5['bleu']:.1f}"
    hl_d_chrf = f"+{ev_q5['chrf_pp'] - ev_st['chrf_pp']:.1f}"
    hl_d_bleu = f"+{ev_q5['bleu'] - ev_st['bleu']:.1f}"
    for rel in ("README.md", "wiki/Home.md"):
        text = _read(rel)
        for tok in ("pyaegean-grc-gemma4-12b", hl_chrf, hl_bleu, hl_d_chrf, hl_d_bleu, "93.4%", "96.7%"):
            assert tok in text, f"grc_local_mt_v3 echo {tok} missing from {rel}"
