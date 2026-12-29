# Data card: Greek neural training and evaluation

## Scope

This card describes the data roles behind the shipped `grc-joint-v4` joint pipeline,
`grc-embed-v1` semantic encoder, `grc-restore-v1` exploratory lacuna restorer, and
`pyaegean-grc-gemma4-12b` `v3` exploratory local Ancient Greek translator, together with
their published Greek NLP measurements. It does not describe every corpus loadable
through pyaegean. The broader catalogue, provenance, and licensing record is the wiki's
[Data and Provenance](https://github.com/ryanpavlicek/pyaegean/wiki/Data-and-Provenance)
page.

## Data roles

### `grc-joint-v4` (joint tagging, morphology, lemmatization, and parsing)

| Role | Sources | Use |
| --- | --- | --- |
| Training | AGDT, Gorman, Pedalion, plus leakage-filtered open CC-licensed Greek corpora | Continued pretraining, joint tags, morphology, dependency parsing, lemma learning, and 5-teacher silver distillation |
| Development | UD Ancient Greek Perseus development material and work-disjoint PapyGreek development folds | Early stopping, model selection, OOV reranker weight fitting, calibration fitting, and quantization gating |
| Primary locked test | UD Ancient Greek Perseus test | In-family report after candidate freeze |
| Out-of-domain test | UD Ancient Greek PROIEL test | Separate generalization and convention-sensitive report (excluded from training) |
| Additional evaluation | Greek New Testament, documentary PapyGreek, a small tragedy fold, Byzantine verse, and DBBE where the task is supported | Domain-specific rows reported separately, with their own tasks and caveats |

### `grc-embed-v1` (dense semantic and intertextual retrieval)

| Role | Sources | Use |
| --- | --- | --- |
| Training (121,078 pairs) | Open-licensed (Public Domain, CC0, CC BY, CC BY-SA) Ancient Greek corpora, parallel English translations, lexica, and attested textual relations; zero NonCommercial (NC) sources | Contrastive Multiple Negatives Ranking (MNR) with hard negatives and Matryoshka (`128/256/384/768`) fine-tuning |
| Development (7,843 pairs) | Work-disjoint held-out open-licensed pairs | Checkpoint selection and ONNX quantization parity gating |
| Locked test (6,531 pairs, 6,483-passage gallery) | Work-disjoint held-out open-licensed pairs across biblical, classical/patristic, discourse, lexicon, quotation, variant, and cross-author echo slices | One-shot CPU retrieval report after candidate freeze against a diacritic-folded TF-IDF lexical baseline |

### `grc-restore-v1` (exploratory epigraphic and papyrological lacuna restoration)

| Role | Sources | Use |
| --- | --- | --- |
| Training (148,252 spans across 51,116 document groups) | Open-licensed CC BY / CC BY-SA inscriptions (I.Sicily, IOSPE, IAph2007, EDH) and DDbDP documentary papyri (137,024 papyrus, 11,228 epigraphy); strictly attested `certain` targets only (zero editorial `[restored]` conjectures, zero NC corpora) | Character-level exact-length (`1..20` NFC chars) encoder-decoder training with domain conditioning and diplomatic uppercase augmentation |
| Development (5,526 spans across 1,856 groups) | Document-disjoint held-out open-licensed epigraphic (991) and papyrological (4,535) spans | Checkpoint selection, temperature calibration, and ONNX quantization/EP parity gating |
| Locked test (5,725 spans across 1,908 groups + 1,000 diplomatic uppercase view) | Document-disjoint held-out epigraphic (1,127: I.Sicily, IAph2007, IOSPE, EDH) and papyrological (4,598: DDbDP) spans | One-shot CPU restoration report after candidate freeze against an exact-length 5-gram character lexical baseline |

### `pyaegean-grc-gemma4-12b` `v3` (exploratory local Ancient Greek translation)

| Role | Sources | Use |
| --- | --- | --- |
| Training (9 domains) | Open-licensed (Public Domain, CC BY, CC BY-SA) Ancient Greek-to-English parallel corpora spanning documentary papyri and inscriptions, epic verse, drama, history prose, philosophy and oratory, technical and medical prose, patristics, Septuagint Koine, and New Testament Koine; zero NonCommercial (NC) sources | Fine-tuning `google/gemma-4-12B-it` with 8,192 added polytonic Greek BPE tokens (`270,336` total vocabulary), parse-grounded `grc-joint-v4` + six-lexicon prompts, Clear Modern / Traditional style control, and plain-English Study Notes |
| Development | Work-disjoint held-out development slices (including the 120-passage Hesiod *Theogony* + Homeric Hymns 2–5 contextual epic check) | Checkpoint selection, merge logit parity verification, and prompt/style QA before freeze |
| Locked test (360 passages across 9 registers and 60 unseen works) | Frozen work-disjoint balanced slice (40 passages per register across all 9 registers and 60 unseen works), plus 27 unseen Study Notes passages (3 per register) and the 35-case Epic and Cross-Genre philological trap suite | One-shot greedy qualification across `Q4_K_M`, `Q5_K_M`, and `Q8_0` against stock `google/gemma-4-12B-it` and prior `v2` (`grc-local-mt-v3-locked-test-qualification-2026-12-29.json`) |

The exact folds, revisions, checksums, token, pair, span, and passage counts,
evaluator identity, and scoring rules are in [`docs/benchmarks.md`](../docs/benchmarks.md).
This summary must not be used to substitute one fold for another.

## Separation and leakage controls

For `grc-joint-v4`, UD Perseus development and test sentences are removed from training
by normalized form-sequence identity in addition to repository and filename. PapyGreek adds
a source-native work-identity exclusion before sentence-level comparisons. Evaluation
folds are kept separate because genre, register, orthography, available labels, and
annotation scheme differ.

For `grc-embed-v1`, work-level partitioning plus exact and folded text-and-reference
isolation enforce zero split overlap across train (121,078), dev (7,843), and locked test
(6,531), verified by SHA-256 dataset receipt (`zero_split_overlap_verified = true`,
`cross_split_text_and_ref_isolation = true`).

For `grc-restore-v1`, physical document and Trismegistos (TM) work-ID partitioning plus
sentence-hash and 8-gram decontamination against all evaluation folds (plus local-window
deduplication) enforce zero split overlap across train (148,252), dev (5,526), and locked
test (5,725) across 55,169 accepted documents. NonCommercial inscription corpora (IIP,
IGCyr, Crete) and editorially restored (`[restored]`) text are excluded from targets and
training contexts.

For `pyaegean-grc-gemma4-12b` `v3`, work-level and text-level isolation enforce zero
train, development, and locked-test overlap across all 9 registers and 60 unseen works
(`v2_train_dev_overlap = 0`, `v3_train_work_overlap = 0`, `v3_train_text_overlap = 0`),
with the raw 360-passage locked-test slice pinned by SHA-256 to match the frozen `v2`
qualification benchmark.

Development evidence may guide candidate choices. Locked test evidence may not. A
future candidate is selected against a predeclared development population and policy,
then evaluated once on the locked matrix after freeze. Historical `grc-joint-v3` and
`pyaegean-grc-gemma4-12b` `v1`/`v2` records remain archived and immutable alongside the
shipped `grc-joint-v4`, `grc-embed-v1`, `grc-restore-v1`, and `pyaegean-grc-gemma4-12b`
`v3` records.

## Annotation and representation

The joint linguistic targets use the Universal Dependencies family of representations:
universal and treebank-specific part of speech, complete feature bundles, lemmas,
dependency heads, and relations where available. Different treebanks do not always
encode the same distinctions. Exact comparison of XPOS, UFeats, or relation labels can
therefore measure convention mismatch as well as model behavior.

Source text may be diplomatic, regularized, or otherwise normalized. Those forms are
not interchangeable. Domain reports state which representation was evaluated, and
documentary results keep regularized and diplomatic-orthography questions separate.

For `grc-embed-v1`, queries and passages are encoded into L2-normalized dense vectors
truncated at Matryoshka dimensions (`128`, `256`, `384`, `768`). Dense similarity
captures trained cross-lingual and thematic alignment, whereas exact string matching
requires lexical search.

For `grc-restore-v1`, target spans are strictly attested `certain` NFC Greek substrings
of 1 to 20 characters excised from clean context, evaluated both in polytonic form and in
uppercase diacritic-folded epigraphic form (`fold_greek_epigraphic`), plus a dedicated
1,000-span diplomatic uppercase input slice.

For `pyaegean-grc-gemma4-12b` `v3`, inputs are polytonic Greek passages tokenized with
the extended 270,336-token vocabulary (+8,192 Greek BPE tokens) paired optionally with
offline `grc-joint-v4` morphosyntactic scaffolds, six offline lexica, epic/discourse
hints, and target style selectors (`modern` or `traditional`, plus optional Study Notes).

## Licenses and distribution

| Material | Distribution boundary |
| --- | --- |
| AGDT, Gorman, Pedalion training sources | ShareAlike-compatible training sources; their attribution and license obligations pass to `grc-joint-v4` |
| `grc-embed-v1` pair sources | Public Domain, CC0, CC BY, and CC BY-SA open-licensed sources only (zero NC data); ShareAlike obligations pass to `grc-embed-v1` |
| `grc-restore-v1` epigraphic and papyrological sources | CC BY (I.Sicily, IOSPE, IAph2007, DDbDP) and CC BY-SA (EDH) sources only (zero NC data); ShareAlike obligations pass to `grc-restore-v1` |
| `pyaegean-grc-gemma4-12b` `v3` parallel sources | Public Domain, CC BY, and CC BY-SA open-licensed parallel corpora across 9 domains (zero NC sources) |
| UD Perseus and PROIEL evaluation folds | CC BY-NC-SA; fetched for research evaluation, never bundled or used for training |
| `grc-joint-v4` neural bundle | CC BY-SA 4.0; fetched because of size and kept outside the Apache-2.0 wheel |
| `grc-embed-v1` neural bundle | CC BY-SA 4.0; fetched because of size and kept outside the Apache-2.0 wheel |
| `grc-restore-v1` neural bundle | CC BY-SA 4.0; fetched because of size and kept outside the Apache-2.0 wheel |
| `pyaegean-grc-gemma4-12b` `v3` GGUF weights | Apache-2.0 (matching `google/gemma-4-12B-it`); hosted on Hugging Face (`ryanpavlicek/pyaegean-grc-gemma4-12b-gguf`) and kept outside the wheel |
| Project-authored offline review fixture | Included under the project's Apache-2.0 license as an offline regression fixture |
| Other evaluation sources | Governed by their recorded upstream license and task-specific protocol |

The authoritative per-asset notices are [`NOTICE`](../NOTICE), the package data
registry, and the source records named by the benchmark protocol.

## Known coverage limits

- The primary held-out literary parsing folds are prose. The leakage-clean tragedy sample
  is small, and no leakage-clean epic gold fold is currently available.
- Documentary, New Testament, and Byzantine material differ from the joint training mix
  in register, orthography, or annotation tradition.
- PROIEL feature and dependency-label scores are substantially affected by scheme
  differences.
- For `grc-embed-v1`, dense retrieval leads lexical search on cross-lingual queries,
  adjacent discourse, and lexicon definitions, but trails diacritic-folded lexical search
  on verbatim Greek quotations, orthographic variants, and rare-n-gram echoes; hybrid RRF
  is recommended for Greek-to-Greek search. Several locked-test retrieval categories
  (`synoptic_parallel` n=6, `lxx_nt_quotation` n=5, `lexicon_idiom_grc_en` n=3) are
  small-sample slices and are reported with their counts.
- For `grc-restore-v1`, training and locked-test spans come heavily from DDbDP documentary
  papyri (80.3% of locked test) alongside four open epigraphic corpora (19.7%), and every
  request requires a known or hypothesized target length of 1 to 20 NFC characters.
  Non-formulaic proper names, rare local magistracies, and long breaks have high character
  error rates; all outputs are tagged `exploratory=True`.
- For `pyaegean-grc-gemma4-12b` `v3`, every translation and Study Notes output is tagged
  `exploratory=True` and functions as a reading draft requiring verification against
  primary editions and lexica (including syntax, construction labels in free-form notes,
  proper names, and technical terminology). Reference-based scores (`chrF++`, `BLEU`)
  vary across registers and reflect lexical overlap with open English translations.
- Historical corpora reproduce editorial choices and annotation errors as well as
  linguistic evidence.
- Ancient corpora do not provide demographic balance in the sense expected of modern
  person-centered datasets; their surviving genres, authors, periods, and regions are
  uneven.

## Privacy, sensitive content, and foreseeable harm

The sources consist of historical texts and scholarly annotations, with no private modern
personal records. The main foreseeable harms are epistemic: presenting a model prediction,
local translation draft, or exploratory lacuna restoration as an attested ancient reading
or authoritative edition, treating a retrieved semantic parallel as proof of literary
dependence, erasing editorial uncertainty, comparing incompatible schemes as if they were
identical, or generalizing a prose score to an unsupported register. Users should retain
source forms and provenance and route consequential readings to expert review.

## Maintenance and correction

Each changed fact needs an upstream citation, a compatible license, the relevant
provenance or notice update, and a focused test. Evaluation values change only through
the locked benchmark process. Report a data or protocol discrepancy through the
[independent review kit](README.md); contribute a sourced fact through
[`CONTRIBUTING.md`](../CONTRIBUTING.md).
