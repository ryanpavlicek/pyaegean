# Data card: Greek neural training and evaluation

## Scope

This card describes the data roles behind the shipped `grc-joint-v4` joint pipeline and
`grc-embed-v1` semantic encoder, together with their published Greek NLP measurements.
It does not describe every corpus loadable through pyaegean. The broader catalogue,
provenance, and licensing record is the wiki's
[Data and Provenance](https://github.com/ryanpavlicek/pyaegean/wiki/Data-and-Provenance)
page.

## Data roles

### `grc-joint-v4` (joint tagging, morphology, lemmatization, and parsing)

| Role | Sources | Use |
| --- | --- | --- |
| Training | AGDT, Gorman, Pedalion, plus leakage-filtered open CC-licensed Greek corpora | Continued pretraining, joint tags, morphology, dependency parsing, lemma learning, and 5-teacher silver distillation |
| Development | UD Ancient Greek Perseus development material and work-disjoint PapyGreek development folds | Early stopping, model selection, OOV reranker weight fitting, calibration fitting, and quantization gating |
| Primary locked test | UD Ancient Greek Perseus test | In-family report after candidate freeze |
| Out-of-domain test | UD Ancient Greek PROIEL test | Separate generalization and convention-sensitive report; never a training source |
| Additional evaluation | Greek New Testament, documentary PapyGreek, a small tragedy fold, Byzantine verse, and DBBE where the task is supported | Domain-specific rows reported separately, with their own tasks and caveats |

### `grc-embed-v1` (dense semantic and intertextual retrieval)

| Role | Sources | Use |
| --- | --- | --- |
| Training (121,078 pairs) | Open-licensed (Public Domain, CC0, CC BY, CC BY-SA) Ancient Greek corpora, parallel English translations, lexica, and attested textual relations; zero NonCommercial (NC) sources | Contrastive Multiple Negatives Ranking (MNR) with hard negatives and Matryoshka (`128/256/384/768`) fine-tuning |
| Development (7,843 pairs) | Work-disjoint held-out open-licensed pairs | Checkpoint selection and ONNX quantization parity gating |
| Locked test (6,531 pairs, 6,483-passage gallery) | Work-disjoint held-out open-licensed pairs across biblical, classical/patristic, discourse, lexicon, quotation, variant, and cross-author echo slices | One-shot CPU retrieval report after candidate freeze against a diacritic-folded TF-IDF lexical baseline |

The exact folds, revisions, checksums, token and pair counts, evaluator identity, and
scoring rules are in [`docs/benchmarks.md`](../docs/benchmarks.md). This summary must not
be used to substitute one fold for another.

## Separation and leakage controls

For `grc-joint-v4`, UD Perseus development and test sentences are removed from training
by normalized form-sequence identity, not only by repository or filename. PapyGreek adds
a source-native work-identity exclusion before sentence-level comparisons. Evaluation
folds are kept separate because genre, register, orthography, available labels, and
annotation scheme differ.

For `grc-embed-v1`, work-level partitioning plus exact and folded text-and-reference
isolation enforce zero split overlap across train (121,078), dev (7,843), and locked test
(6,531), verified by SHA-256 dataset receipt (`zero_split_overlap_verified = true`,
`cross_split_text_and_ref_isolation = true`).

Development evidence may guide candidate choices. Locked test evidence may not. A
future candidate is selected against a predeclared development population and policy,
then evaluated once on the locked matrix after freeze. Historical `grc-joint-v3`
evidence remains archived and immutable alongside the shipped `grc-joint-v4` and
`grc-embed-v1` records.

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
truncated at Matryoshka dimensions (`128`, `256`, `384`, `768`). Dense similarity reflects
trained cross-lingual and thematic alignment rather than exact lexical identity.

## Licenses and distribution

| Material | Distribution boundary |
| --- | --- |
| AGDT, Gorman, Pedalion training sources | ShareAlike-compatible training sources; their attribution and license obligations pass to `grc-joint-v4` |
| `grc-embed-v1` pair sources | Public Domain, CC0, CC BY, and CC BY-SA open-licensed sources only (zero NC data); ShareAlike obligations pass to `grc-embed-v1` |
| UD Perseus and PROIEL evaluation folds | CC BY-NC-SA; fetched for research evaluation, never bundled or used for training |
| `grc-joint-v4` neural bundle | CC BY-SA 4.0; fetched because of size and kept outside the Apache-2.0 wheel |
| `grc-embed-v1` neural bundle | CC BY-SA 4.0; fetched because of size and kept outside the Apache-2.0 wheel |
| Project-authored offline review fixture | Included under the project's Apache-2.0 license; a regression fixture, not neural gold evidence |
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
- Historical corpora reproduce editorial choices and annotation errors as well as
  linguistic evidence.
- Ancient corpora do not provide demographic balance in the sense expected of modern
  person-centered datasets; their surviving genres, authors, periods, and regions are
  uneven.

## Privacy, sensitive content, and foreseeable harm

The sources are historical texts and scholarly annotations rather than private modern
records. The main foreseeable harms are epistemic: presenting a model prediction as a
settled reading, treating a retrieved semantic parallel as proof of literary dependence,
erasing editorial uncertainty, comparing incompatible schemes as if they were identical,
or generalizing a prose score to an unsupported register. Users should retain source forms
and provenance and route consequential readings to expert review.

## Maintenance and correction

Each changed fact needs an upstream citation, a compatible license, the relevant
provenance or notice update, and a focused test. Evaluation values change only through
the locked benchmark process. Report a data or protocol discrepancy through the
[independent review kit](README.md); contribute a sourced fact through
[`CONTRIBUTING.md`](../CONTRIBUTING.md).
