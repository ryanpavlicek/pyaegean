# aegean.analysis

Quantitative and structural analysis over the core `Corpus` model across 12
zero-dependency modules:

- `accounting`: exact rational `KU-RO` / `to-so` ledger reconciliation (`balance_check`, `account_lines`, `checkable_accounts`).
- `patterns`: wildcard sign-sequence search (`word_matches_sign_pattern`, `compile_sign_pattern`).
- `distance`, `align`, `compare`: configurable phonetic schemes, sequence and phonetic alignment (`align_phonetic`, `align_sequences`), and cross-script comparison (`phonetic_compare`, `nearest`, `to_phonemes`).
- `collocation`, `commodity`: 2x2 association tests (`chi_squared_2x2`, `log_likelihood_ratio_2x2`, `fishers_exact`), Wilson and PMI intervals, sign-bigram PMI, and ideogram exclusivity.
- `morphology`: suffix-based morphological word-family clustering (`find_morphological_clusters`).
- `stats`: corpus dispersion (`dispersion`, `dispersions`), log-likelihood keyness (`keyness`), lexical richness (`shannon_entropy`, `miller_madow_entropy`, `chao1`, `mattr`, `fit_heaps`, `fit_zipf_mandelbrot_mle`), rank correlation (`spearman_rho`), and bootstrap intervals.
- `significance`: paired system comparisons (`mcnemar`, `paired_bootstrap`).
- `structure`: rule-based Aegean document structure classification (`classify_structure`, `classify_corpus`).
- `query`: typed compound filtering (`FilterRow`, `run_query`, `eval_query`, `build_word_index`, `build_cooccurrence_map`).

Analyses over undeciphered scripts (Linear A and Cypro-Minoan) surface
exploratory leads for specialist review.

::: aegean.analysis
