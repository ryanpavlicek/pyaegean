"""Tests for the ``grc-joint-v4`` runtime codec, 18-head manifest, and joint inference."""

from __future__ import annotations

import json
import unicodedata
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from aegean.greek._joint_types import _extract_top_k_edits_for_word
from aegean.greek._v4_codec import (
    PROIEL_EXTRA_FEAT_VOCAB,
    PROIEL_EXTRA_HEADS,
    PROIEL_EXTRA_OUTPUT_HEADS,
    SCHEMA_IDS,
    PreverbStemCodec,
    build_v4_lookup_indices,
    is_accentually_illicit_oov_lemma,
    join_greek_preverb,
    match_surface_preverb,
    render_proiel_ud_feats,
    resolve_schema_id,
    safe_koine_phonetic_key,
    select_licit_v4_lemma_backoff,
    strip_diacritics_iota_adscript,
)
from aegean.greek.confidence import CalibrationRegistry
from aegean.greek.joint import _JointModel, _compose_lemma_detail
from aegean.greek.lemmatize import LemmaSource
from aegean.greek.neural_contract import (
    ModelBundleError,
    ModelBundleManifest,
    build_schema1_manifest,
    write_schema1_manifest,
)
from aegean.greek.neural_preprocessing import (
    ANNOTATION_PROFILE,
    NORMALIZATION,
    PREPROCESSING_VERSION,
    SEGMENTATION,
    SPECIAL_TOKEN_POLICY,
    TAG_HEADS,
)


def _nfc(s: str) -> str:
    return unicodedata.normalize("NFC", s)


def test_resolve_schema_id_names_ints_and_trained_fallback() -> None:
    assert resolve_schema_id(None) == 0
    assert resolve_schema_id("agdt_perseus") == 0
    assert resolve_schema_id("KOINE_PROIEL") == 4
    assert resolve_schema_id(4) == 4
    # Untrained documentary schema (3) falls back to agdt_perseus (0) when not in trained set
    assert resolve_schema_id("documentary", trained_schema_ids=[0, 1, 2, 4]) == 0
    assert resolve_schema_id("documentary", trained_schema_ids=[1, 4]) == 1
    assert resolve_schema_id("koine_proiel", trained_schema_ids=[0, 1, 2, 4]) == 4
    with pytest.raises(ValueError, match="unknown schema"):
        resolve_schema_id("not_a_schema")
    with pytest.raises(ValueError, match="unknown schema id"):
        resolve_schema_id(99)
    with pytest.raises(ValueError, match="invalid schema"):
        resolve_schema_id(True)


def test_preverb_stem_codec_roundtrip_and_sandhi() -> None:
    assert join_greek_preverb("κατα", "ἵστημι") == _nfc("καθίστημι")
    assert join_greek_preverb("ἀπο", "αἱρέω") == _nfc("ἀφαιρέω")
    assert join_greek_preverb("ἐκ", "ἄγω") == _nfc("ἐξάγω")
    assert join_greek_preverb("συν", "βάλλω") == _nfc("συμβάλλω")
    assert join_greek_preverb("συν", "λέγω") == _nfc("συλλέγω")
    assert join_greek_preverb("ἐν", "γράφω") == _nfc("ἐγγράφω")

    script = PreverbStemCodec.build("συνετάξαμεν", "συντάσσω")
    assert isinstance(script, list) and script[0] == "pv"
    assert PreverbStemCodec.apply(script, "συνετάξαμεν") == _nfc("συντάσσω")
    # Preverb-factored transfer to an unseen compound sharing the same stem script!
    assert PreverbStemCodec.apply(script, "προσετάξαμεν") == _nfc("προστάσσω")
    assert PreverbStemCodec.apply(script, "ἐπετάξαμεν") == _nfc("ἐπιτάσσω")

    # Match rejects bogus "συ" split unless next base letter is ζ or σ
    assert all(c[1] != "συ" for c in match_surface_preverb("συνετάξαμεν"))


def test_smyth_single_accent_check_and_koine_keys() -> None:
    assert not is_accentually_illicit_oov_lemma("προστάσσω")
    assert not is_accentually_illicit_oov_lemma("συντάσσω")
    assert is_accentually_illicit_oov_lemma("προσέτάσσω")
    assert is_accentually_illicit_oov_lemma("χέρὶς")

    assert strip_diacritics_iota_adscript("λόγωι") == "λογω"
    assert safe_koine_phonetic_key("χέριν") == safe_koine_phonetic_key("χαίρειν")
    assert safe_koine_phonetic_key("πένψω") == safe_koine_phonetic_key("πέμψω")
    assert safe_koine_phonetic_key("Ἀμωνιανῶι") == safe_koine_phonetic_key("Ἀμμωνιανῷ")
    assert safe_koine_phonetic_key("κηρίων") != safe_koine_phonetic_key("κύριος")


def test_render_proiel_ud_feats_article_aorist_adj_and_lexical_person() -> None:
    # Article DET always gets Definite=Def|PronType=Dem
    det = render_proiel_ud_feats(
        "l-s---mn-", "DET", "ὁ", {"Definite": "_", "PronType": "_", "Polarity": "_", "Reflex": "_", "Poss": "_"}
    )
    assert det == "Case=Nom|Definite=Def|Gender=Masc|Number=Sing|PronType=Dem"

    # Aorist VERB gets Aspect=Perf alongside Tense=Past
    aor = render_proiel_ud_feats("v1paia---", "VERB", "συντάσσω", {})
    assert "Aspect=Perf" in aor and "Tense=Past" in aor

    # Positive ADJ gets Degree=Pos
    adj = render_proiel_ud_feats("a-s---mn-", "ADJ", "ἀγαθός", {})
    assert "Degree=Pos" in adj

    # Strict possessive adjective gets Poss=Yes and lexical Person=1
    poss = render_proiel_ud_feats("a-s---mn-", "ADJ", "ἐμός", {"PronType": "Prs"})
    assert "Poss=Yes" in poss and "Person=1" in poss and "PronType=" not in poss

    # Non-article CCONJ strips Polarity
    cconj = render_proiel_ud_feats("c--------", "CCONJ", "οὔτε", {"Polarity": "Neg"})
    assert cconj == "_"


def test_compose_lemma_detail_v4_koine_and_smyth_backoff() -> None:
    model = object.__new__(_JointModel)
    model._np = np
    model._use_preverb_scripts = True
    model.lookup_form = {"χαίρειν": "χαίρω", "προστάσσω": "προστάσσω"}
    model.lookup_form_upos = {"χαίρειν|VERB": "χαίρω", "προστάσσω|VERB": "προστάσσω"}
    model.lookup_lower = {}
    (
        model._known_lemmas,
        model._folded_upos,
        model._safe_koine_upos,
        model._safe_koine_any,
    ) = build_v4_lookup_indices(model.lookup_form, model.lookup_form_upos)

    bad_ghost_script = PreverbStemCodec.build("χέριν", "χέρις")
    illicit_script = PreverbStemCodec.build("προσετάξαμεν", "προσέτάσσω")
    good_pv_script = PreverbStemCodec.build("συνετάξαμεν", "συντάσσω")
    model.trees = [bad_ghost_script, illicit_script, good_pv_script]

    # 1. Diplomatic "χέριν" mis-tagged as NOUN must resolve via safe_koine_any -> "χαίρω", NOT ghost "χέρις"
    lem, resolved, source, path = _compose_lemma_detail(
        "χέριν", "NOUN", 0, model, lemma_logits_row=np.array([5.0, 0.0, 0.0])
    )
    assert lem == "χαίρω"
    assert resolved is True
    assert source is LemmaSource.NEURAL_LOOKUP
    assert path == "lookup_koine_any"

    # 2. Double-accented OOV script "προσέτάσσω" triggers Smyth backoff to top-K licit script -> "προστάσσω"
    lem2, resolved2, source2, path2 = _compose_lemma_detail(
        "προσετάξαμεν", "VERB", 1, model, lemma_logits_row=np.array([-5.0, 10.0, 9.0])
    )
    assert lem2 == _nfc("προστάσσω")
    assert resolved2 is True
    assert source2 is LemmaSource.NEURAL_EDIT
    assert path2 == "edit_script"

    # 3. Direct top-K edit extraction dispatches ["pv", ...] scripts via PreverbStemCodec
    top_edits = _extract_top_k_edits_for_word(
        "προσετάξαμεν", np.array([-5.0, 0.0, 10.0]), model.trees, np, 3
    )
    assert top_edits[0][0] == _nfc("προστάσσω")

    # 4. Direct helper select_licit_v4_lemma_backoff prefers known licit lemmas
    picked = select_licit_v4_lemma_backoff(
        "προσετάξαμεν",
        np.array([-5.0, 10.0, 9.0]),
        model.trees,
        known_lemmas=model._known_lemmas,
        np=np,
        top_k=3,
    )
    assert picked == _nfc("προστάσσω")


def _write_minimal_bundle(
    root: Path, *, include_proiel_extra: bool, max_subwords: int = 512
) -> None:
    root.mkdir(parents=True, exist_ok=True)
    maps: dict[str, dict[str, int]] = {
        "upos": {"DET": 0, "NOUN": 1, "VERB": 2},
        "deprel": {"root": 0, "det": 1, "nsubj": 2},
        "x0": {"-": 0, "l": 1, "n": 2, "v": 3},
        "x1": {"-": 0, "1": 1},
        "x2": {"-": 0, "s": 1, "p": 2},
        "x3": {"-": 0, "a": 1},
        "x4": {"-": 0, "i": 1},
        "x5": {"-": 0, "a": 1},
        "x6": {"-": 0, "m": 1},
        "x7": {"-": 0, "n": 1},
        "x8": {"-": 0},
    }
    labels: dict[str, Any] = {
        "format": "pyaegean-joint-v4-checkpoint/1" if include_proiel_extra else "legacy",
        "tag_heads": list(TAG_HEADS),
        "maps": maps,
        "n_scripts": 1,
        "max_subwords": max_subwords,
    }
    if include_proiel_extra:
        labels["proiel_extra_heads"] = {
            h: list(PROIEL_EXTRA_FEAT_VOCAB[h]) for h in PROIEL_EXTRA_HEADS
        }
        labels["trained_schema_ids"] = [0, 1, 2, 4]
        labels["use_preverb_scripts"] = True
    (root / "labels.json").write_text(json.dumps(labels), encoding="utf-8")
    (root / "lemma-scripts.json").write_text(json.dumps(["[]"]), encoding="utf-8")
    (root / "lemma-lookup.json").write_text(
        json.dumps({"form": {}, "form_upos": {}, "form_lower": {}}), encoding="utf-8"
    )
    (root / "model.onnx").write_bytes(b"fake-onnx")
    tokenizer = {
        "version": "1.0",
        "truncation": {
            "direction": "Right",
            "max_length": max_subwords,
            "strategy": "LongestFirst",
            "stride": 0,
        },
        "post_processor": {
            "type": "RobertaProcessing",
            "sep": ["</s>", 2],
            "cls": ["<s>", 0],
            "trim_offsets": True,
            "add_prefix_space": True,
        },
    }
    (root / "tokenizer.json").write_text(json.dumps(tokenizer), encoding="utf-8")


def test_schema1_manifest_supports_13_head_and_18_head_bundles(tmp_path: Path) -> None:
    v3_like = tmp_path / "b13"
    _write_minimal_bundle(v3_like, include_proiel_extra=False, max_subwords=256)
    m13 = write_schema1_manifest(
        v3_like,
        model_id="grc-joint-custom-13",
        annotation_profile=ANNOTATION_PROFILE,
        normalization=NORMALIZATION,
        segmentation=SEGMENTATION,
        preprocessing_version=PREPROCESSING_VERSION,
        metadata={"max_subwords": 256, "special_token_policy": SPECIAL_TOKEN_POLICY},
    )
    assert len(m13["output_heads"]) == 13
    loaded13 = ModelBundleManifest.load(v3_like)
    assert len(loaded13.output_heads) == 13

    v4_like = tmp_path / "b18"
    _write_minimal_bundle(v4_like, include_proiel_extra=True, max_subwords=512)
    m18 = write_schema1_manifest(
        v4_like,
        model_id="grc-joint-v4-test",
        annotation_profile=ANNOTATION_PROFILE,
        normalization=NORMALIZATION,
        segmentation=SEGMENTATION,
        preprocessing_version=PREPROCESSING_VERSION,
        metadata={"max_subwords": 512, "special_token_policy": SPECIAL_TOKEN_POLICY},
    )
    assert len(m18["output_heads"]) == 18
    assert tuple(m18["output_heads"][13:]) == PROIEL_EXTRA_OUTPUT_HEADS
    loaded18 = ModelBundleManifest.load(v4_like)
    assert loaded18.max_subwords == 512
    assert len(loaded18.output_heads) == 18

    # Manifest claiming 13 heads when labels.json declares proiel_extra_heads must fail
    bad_manifest = dict(m18)
    bad_manifest["output_heads"] = m13["output_heads"]
    (v4_like / "manifest.json").write_text(json.dumps(bad_manifest), encoding="utf-8")
    with pytest.raises(ModelBundleError, match="disagrees with labels.json"):
        ModelBundleManifest.load(v4_like)

    # Invalid proiel_extra_heads structure fails build_schema1_manifest
    bad_labels = json.loads((v4_like / "labels.json").read_text(encoding="utf-8"))
    bad_labels["proiel_extra_heads"] = {"Definite": ["_", "Def"]}
    (v4_like / "labels.json").write_text(json.dumps(bad_labels), encoding="utf-8")
    with pytest.raises(ModelBundleError, match="proiel_extra_heads"):
        build_schema1_manifest(
            v4_like,
            model_id="grc-joint-v4-bad",
            annotation_profile=ANNOTATION_PROFILE,
            normalization=NORMALIZATION,
            segmentation=SEGMENTATION,
            preprocessing_version=PREPROCESSING_VERSION,
        )


def test_fake_v4_model_feeds_schema_ids_and_decodes_proiel_feats() -> None:
    feeds_seen: list[dict[str, Any]] = []

    class _FakeOut:
        def __init__(self, name: str) -> None:
            self.name = name

    class _FakeSession:
        def get_outputs(self) -> list[_FakeOut]:
            return [_FakeOut(n) for n in (*TAG_HEADS, "arc", "rel", "lemma", *PROIEL_EXTRA_OUTPUT_HEADS)]

        def run(self, _names: Any, feed: dict[str, Any]) -> list[np.ndarray]:
            feeds_seen.append(dict(feed))
            bsz, seq = feed["input_ids"].shape
            w = feed["word_pos"].shape[1]
            outs: list[np.ndarray] = []
            # upos: 0=DET, 1=NOUN, 2=VERB -> [DET, VERB]
            upos = np.zeros((bsz, seq, 3), dtype=np.float32)
            upos[:, 1, 0] = 5.0
            if seq > 2:
                upos[:, 2, 2] = 5.0
            outs.append(upos)
            # x0..x8: token0 = "l-s---mn-", token1 = "v1paia---"
            x_shapes = [4, 2, 3, 2, 2, 2, 2, 2, 1]
            t0 = [1, 0, 1, 0, 0, 0, 1, 1, 0]
            t1 = [3, 1, 2, 1, 1, 1, 0, 0, 0]
            for xi, nc in enumerate(x_shapes):
                arr = np.zeros((bsz, seq, nc), dtype=np.float32)
                arr[:, 1, t0[xi]] = 5.0
                if seq > 2:
                    arr[:, 2, t1[xi]] = 5.0
                outs.append(arr)
            # arc [B, W, W+1]: token1 is root (0), token0 attaches to 2
            arc = np.full((bsz, w, w + 1), -5.0, dtype=np.float32)
            arc[:, 0, min(2, w)] = 5.0
            if w > 1:
                arc[:, 1, 0] = 5.0
            else:
                arc[:, 0, 0] = 5.0
            outs.append(arc)
            # rel [B, R, W, W+1]
            rel = np.zeros((bsz, 3, w, w + 1), dtype=np.float32)
            rel[:, 1, :, :] = 5.0
            outs.append(rel)
            # lemma [B, W, 1]
            outs.append(np.zeros((bsz, w, 1), dtype=np.float32))
            # pfeat_* [B, W, C]
            for h in PROIEL_EXTRA_HEADS:
                nc = len(PROIEL_EXTRA_FEAT_VOCAB[h])
                pf = np.zeros((bsz, w, nc), dtype=np.float32)
                if h == "Definite":
                    pf[:, 0, 1] = 5.0
                elif h == "PronType":
                    pf[:, 0, 3] = 5.0  # Dem
                else:
                    pf[:, :, 0] = 5.0
                outs.append(pf)
            return outs

    model = object.__new__(_JointModel)
    model._np = np
    model._sess = _FakeSession()
    model._output_names = tuple(o.name for o in model._sess.get_outputs())
    model._accepts_schema_ids = True
    model._trained_schema_ids = (0, 1, 2, 4)
    model._use_preverb_scripts = True
    model._proiel_extra_heads = dict(PROIEL_EXTRA_FEAT_VOCAB)
    model.inv = {
        "upos": {0: "DET", 1: "NOUN", 2: "VERB"},
        "deprel": {0: "root", 1: "det", 2: "nsubj"},
        "x0": {0: "-", 1: "l", 2: "n", 3: "v"},
        "x1": {0: "-", 1: "1"},
        "x2": {0: "-", 1: "s", 2: "p"},
        "x3": {0: "-", 1: "a"},
        "x4": {0: "-", 1: "i"},
        "x5": {0: "-", 1: "a"},
        "x6": {0: "-", 1: "m"},
        "x7": {0: "-", 1: "n"},
        "x8": {0: "-"},
    }
    model.trees = [PreverbStemCodec.build("συνετάξαμεν", "συντάσσω")]
    model.lookup_form = {"ὁ": "ὁ"}
    model.lookup_form_upos = {"ὁ|DET": "ὁ"}
    model.lookup_lower = {}
    (
        model._known_lemmas,
        model._folded_upos,
        model._safe_koine_upos,
        model._safe_koine_any,
    ) = build_v4_lookup_indices(model.lookup_form, model.lookup_form_upos)
    model._encode = lambda words: (  # type: ignore[method-assign]
        [0, *[10 + i for i in range(len(words))], 2],
        [1 + i for i in range(len(words))],
        list(range(len(words))),
    )

    res_p = model.analyze(["ὁ", "συνετάξαμεν"])
    assert feeds_seen[-1]["schema_ids"].tolist() == [SCHEMA_IDS["agdt_perseus"]]
    assert res_p.lemma == ("ὁ", "συντάσσω")
    assert "Definite=Def" not in res_p.feats[0]

    res_k = model.analyze(["ὁ", "συνετάξαμεν"], schema="koine_proiel")
    assert feeds_seen[-1]["schema_ids"].tolist() == [SCHEMA_IDS["koine_proiel"]]
    assert res_k.feats[0] == "Case=Nom|Definite=Def|Gender=Masc|Number=Sing|PronType=Dem"
    assert "Aspect=Perf" in res_k.feats[1]

    # Batch path also forwards schema_ids vector of length batch_size
    batch_res = model.analyze_batch([["ὁ", "συνετάξαμεν"], ["ὁ", "συνετάξαμεν"]], schema="koine_proiel")
    assert feeds_seen[-1]["schema_ids"].tolist() == [4, 4]
    assert len(batch_res) == 2 and batch_res[0].feats[0] == res_k.feats[0]

    # Untrained schema "documentary" resolves to 0
    model.analyze(["ὁ", "συνετάξαμεν"], schema="documentary")
    assert feeds_seen[-1]["schema_ids"].tolist() == [0]


def test_calibration_registry_from_legacy_detects_v4_model_id() -> None:
    from aegean.greek.calibrate import Calibration

    cal = Calibration(
        temperature={"upos": 1.2, "lemma": 1.5},
        fitted_on="grc-joint-v4-candidate (perseus-dev)",
        ece_before={"upos": 0.05, "lemma": 0.08},
        ece_after={"upos": 0.01, "lemma": 0.02},
        n={"upos": 1000, "lemma": 1000},
    )
    reg = CalibrationRegistry.from_legacy(cal.to_dict())
    assert all(e.model == "grc-joint-v4" for e in reg.entries)

    cal_v3 = Calibration(
        temperature={"upos": 1.1, "lemma": 1.3},
        fitted_on="grc-joint-v3 (perseus-dev)",
        ece_before={"upos": 0.05, "lemma": 0.08},
        ece_after={"upos": 0.01, "lemma": 0.02},
        n={"upos": 1000, "lemma": 1000},
    )
    reg_v3 = CalibrationRegistry.from_legacy(cal_v3.to_dict())
    assert all(e.model == "grc-joint-v3" for e in reg_v3.entries)


def test_eval_cli_schema_flag_forwards_and_validates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from typer.testing import CliRunner

    from aegean import greek
    from aegean.cli import _build_app

    seen: list[dict[str, Any]] = []
    monkeypatch.setattr(greek, "use_neural_pipeline", lambda **_k: None)

    def _fake_eval_ud(**kwargs: Any) -> dict[str, Any]:
        seen.append(kwargs)
        return {"las": 0.7437, "ufeats": 0.8810}

    monkeypatch.setattr(greek, "evaluate_on_ud", _fake_eval_ud)
    runner = CliRunner()
    app = _build_app()

    ok = runner.invoke(
        app,
        ["greek", "eval", "ud", "--fold", "proiel", "--schema", "koine_proiel", "--neural", "--json"],
    )
    assert ok.exit_code == 0, ok.output
    assert seen and seen[-1].get("schema") == "koine_proiel"

    # Reject unknown schema cleanly before activating the model
    bad_schema = runner.invoke(app, ["greek", "eval", "ud", "--schema", "bogus_schema"])
    assert bad_schema.exit_code != 0
    assert "--schema must be one of" in bad_schema.output

    # Reject --schema on non-ud targets
    bad_target = runner.invoke(app, ["greek", "eval", "nt", "--schema", "koine_proiel"])
    assert bad_target.exit_code != 0
    assert "--schema applies to" in bad_target.output

