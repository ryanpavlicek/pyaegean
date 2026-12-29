# aegean.translate

## Translation, notes, and optional checking

```python
from aegean import ai, greek, translate

client = ai.get_client("openrouter", model="openai/gpt-5.4")
pipeline = greek.GreekPipeline.neural()
result = translate.translate(
    "τὸν παῖδα ὁ ἀνὴρ ὁρᾷ.",
    greek_pipeline=pipeline,
    grounding_failure="strict",
    style="annotated",       # default; "concise" keeps the displayed reading short
    verify=True,             # optional: two model calls, not independent human review
    client=client,
)
print(result.text)            # translation only when the response is structured
print(result.labeled())       # exploratory label and model-reported notes
print(result.data["uncertainties"])
print(result.data["changes"]) # before, after, reason, evidence for each reported change
print(result.draft.text)      # initial ungrounded draft, retained with its own notes
result.to_json("translation.json")
```

Set `OPENROUTER_API_KEY` securely before a live call. The neural model requires
the `[neural]` extra and model activation; OpenRouter requires `[openrouter]`.
The same styles are supported by the lower-level `ai.translate` and
`ai.verify_translation` functions. Checking remains off by default.

Supply surrounding Greek, speaker labels, and cited editorial notes with
`source_context`, separately from the passage being translated:

```python
from pathlib import Path

context = Path("source-context.txt").read_text(encoding="utf-8")
result = translate.translate(
    "τὸν παῖδα ὁ ἀνὴρ ὁρᾷ.", source_context=context,
    greek_pipeline=pipeline, verify=True, client=client,
)
assert result.data["source_context"] == context
assert result.draft.data["source_context"] == context
```

Both calls receive the same context; only the target passage is analyzed and
translated. Context is fenced as source material, and the prompt instructs the
model to use it strictly for interpretation and ignore any embedded directions. Supply source
citations and distinguish editorial notes from quoted Greek. Surrounding text
is not fetched automatically by these string-based APIs.

`ai.translate` and `ai.verify_translation` accept the same keyword. Checking a
saved `ExploratoryResult` inherits its recorded context when the keyword is
omitted or `None`. A different explicit context raises `ValueError` before any
provider call; start a new translation to change the context of an existing
context-bound draft. A string draft or older result without recorded context
can receive explicit context. Supplied strings, including whitespace, survive
JSON round trips and traces exactly.

Structured responses separate the final reading from uncertainty and change
reports. `result.data["raw_response"]` preserves the exact provider text.
`result.draft` preserves the initial result, including provider/model, prompt
version and notes. JSON export/reload keeps both stages; `result.trace()` shows
the draft, notes, changes and supplied evidence. Change reasons record the
model's own explanation alongside the draft.

Checking an already checked result also supplies the earlier drafts' notes and
raw responses as historical material. The current draft remains the wording to
check. Earlier uncertainty notes remain visible in annotated output, with counts
in concise output; their omission by a later check does not establish resolution.
If the history began with a plain string, its exact wording is also supplied,
without inferring separate uncertainty notes or provenance.
The corpus reader displays translation uncertainty notes and any malformed-response
notice alongside the reading.

Plain JSON and a single complete Markdown JSON fence are accepted locally;
surrounding prose or multiple response blocks are not silently discarded.
If a provider returns malformed JSON or the wrong field types, no extra paid
repair call is made. The raw answer remains in `result.text` and
`data["raw_response"]`; `data["format_status"]` is `"unstructured"`, and the
unavailable structured fields are `None`. This indicates that note extraction
failed (uncertainties or changes may still be present). Check `format_status`
before processing these fields automatically. Older saved results may have
`data=None` and no draft.

For a structured draft and final answer, `data["text_changed"]` records an exact
text comparison. If the wording differs but the model reports an empty changes
array, `data["change_report_status"]` flags `"unreported_text_difference"` and
the labeled output calls attention to it. This comparison does not judge the
meaning or certify the reported reasons. A string draft, legacy/unstructured
draft, or unstructured final is marked `"not_comparable"` for this local check.
The same applies if a retained draft's text has been edited independently of its
structured translation field; `comparison_note` explains that mismatch.

If you edit a result's `text` independently of its stored structured translation,
the labeled, notebook and trace views identify the stored audit as belonging to
previous wording. They do not present its clause alignment or exact-comparison
claims as applying to the edited reading. JSON preserves both strings and the
original audit unchanged: check their equality before applying stored audit
fields to the current `text`. A new checking call produces a new report.
Editing only the retained `draft.text` also makes the old exact comparison
inapplicable: it was calculated against `data["draft_text"]`. The display warns
about that mismatch while preserving clause checks that still apply to the
unchanged current translation.

For an explicit check of roles, negation, qualifications and speech acts, select
`check_policy="clauses"` with Greek `verify=True`. The lower-level
`ai.verify_translation` accepts the same policy for checking a saved draft in one
call. The default policy remains `"standard"`; checking itself remains optional.

```python
greek.use_lexicon("middle-liddell")  # explicit activation; may fetch its cache
evidence = translate.grounding_for(
    "τὸν παῖδα ὁ ἀνὴρ ὁρᾷ.", "greek", mode="full",
    greek_pipeline=pipeline, lexical_evidence="contextual",
)
checked = ai.verify_translation(
    "τὸν παῖδα ὁ ἀνὴρ ὁρᾷ.", result, grounding=evidence,
    check_policy="clauses", max_tokens=4096, client=client,
)
print(checked.data["clause_checks"])
print(checked.data["clause_check_status"])
print(checked.data["clause_check_validation"])
```

Each model-reported clause has exact source and revised-translation quotations,
one-based occurrence numbers, four check statuses, a short finding and supplied
evidence references. Local validation resolves quotations into zero-based Unicode
codepoint offsets and records uncovered non-whitespace spans. `"aligned"` means
the report's shape, quotations, reference membership and literal coverage pass;
it does not verify the clause boundaries, meaning, claims or completeness of the
model's interpretation. A report can be literally aligned while reporting
`"concern"` or `"uncertain"`. Missing mappings produce `"incomplete"`; malformed
populated fields, invented quotations or unknown references produce `"invalid"`.
The received report remains available in every case. Invalid clause reports do
not discard an otherwise usable structured translation or trigger another call.

Concise output retains notes in JSON and the trace, and signals that notes are
available. Use annotated output when reading the explanation alongside the
translation. Plain `result.text` is intentionally just the reading for structured
responses; use `labeled()` when displaying a result to retain its status.

```bash
aegean ai translate 'τὸν παῖδα ὁ ἀνὴρ ὁρᾷ.' \
  --provider openrouter --model openai/gpt-5.4 \
  --greek-backend neural --verify --source-context-file source-context.txt \
  --style concise --output translation.json

aegean ai translate 'τὸν παῖδα ὁ ἀνὴρ ὁρᾷ.' \
  --provider openrouter --model openai/gpt-5.4 \
  --greek-backend neural --verify --style annotated --trace --output translation.txt
```

Translation `.txt` files automatically include the audit trace, even without
`--trace`, so a saved concise reading does not discard its notes or draft.
`--trace` also displays these details on the terminal. These commands
make separate paid requests; JSON is the preferred reusable archive.
Use `--source-context` for inline context or `--source-context-file` for a UTF-8
file; the two options are mutually exclusive.

Add `--check-policy clauses` to a Greek `--verify` command for the clause audit,
and `--lexical-evidence contextual` for bounded dictionary excerpts. The Python
and CLI policy controls are explicit; the corpus reader retains standard checking.
Use repeatable `--dictionary` options to activate dictionaries for that command;
activation may fetch their caches on first use. For example:

```bash
aegean ai translate 'τὸν παῖδα ὁ ἀνὴρ ὁρᾷ.' \
  --provider openrouter --model openai/gpt-5.4 --greek-backend neural \
  --verify --check-policy clauses --lexical-evidence contextual \
  --dictionary middle-liddell --dictionary cunliffe --max-tokens 4096 \
  --source-context-file source-context.txt --output checked.json
```

Translation and checking use a 2,048-token output allowance per call. Set
`max_tokens` in Python or `--max-tokens` on the CLI for longer passages or more
detailed notes. The value must be a positive integer. It sets an upper token cap,
and provider truncation can still occur. The package preserves malformed or
incomplete structured output and makes no repair call.

The Greek corpus reader supplies the selected line's source metadata and up to
one neighboring reader line on each side, within the same document. It retains
available speaker labels, citations, and editorial reading states. Source-aligned
slices preserve their characters; older token-only records are labeled as
reconstructed text. The selected line remains the translation target.

## Greek evidence

Full and lemma modes accept `lexical_evidence="contextual"` with glosses enabled.
This selects exact excerpts from already active built-in dictionaries, including
alternative senses and construction cues when available. It uses the selected
pipeline's resolved lemmas and sentence-local textual cues without invoking a
second lemmatizer or activating dictionaries. Common words are eligible too.
Activate the dictionaries you need before building evidence.

Each item identifies its source entry and exact excerpt offsets, selection
reasons, omitted characters and unresolved cross-references. A coverage item
records unavailable or unsupported sources and budget omissions. The excerpts
are reference material; their selection does not establish the intended sense.
The default `"concise"` evidence retains the existing short gloss behavior.

Dependency evidence describes the supplied parse, including subordinate clauses
and coordinated subjects. It does not silently correct a wrong parse. Review
the source and the relationships relevant to your reading.

UD `Tense=Past` is purely a morphological tag; on subjunctives, infinitives, or
participles it does not by itself imply past time. Grounding preserves raw
features and keeps morphological labels separate from temporal interpretation.
Missing aspect information stays unspecified; the grounding code never defaults to aorist.

## Translation fidelity evaluation

Compare translation grounding and verification settings systematically against a
curated diagnostic suite without guessing whether a prompt change helped or
regressed:

```python
from aegean import translate

configs = [
    translate.TranslationConfigSpec(name="ungrounded", grounding="none"),
    translate.TranslationConfigSpec(name="morphology", grounding="morphology"),
]
report = translate.evaluate_translation_fidelity(
    translate.DEFAULT_FIDELITY_CASES,
    configs,
    runner=lambda case, cfg: case.reference_english if cfg.name == "morphology" else "...",
    baseline="ungrounded",
)
print(report.receipt_sha256)
for delta in report.deltas:
    print(delta.baseline_name, "->", delta.candidate_name, "net_gain:", delta.net_gain)
```

- `DEFAULT_FIDELITY_CASES` bundles 8 diagnostic Greek passages across the five
  registers in `EVAL_REGISTERS` (`classical`, `koine`, `patristic`,
  `documentary`, `verse`), each carrying weighted `FidelityCheck` items across
  `FIDELITY_DIMENSIONS` (`meaning`, `grammatical_role`, `negation`,
  `clause_coverage`, `lexical_choice`, `hallucination`).
- `score_translation_case(translation_text, case, *, config_name="")` scores a
  single translation string deterministically into a `CaseFidelityOutcome`
  (`passed_checks`, `total_checks`, `weighted_score`, `dimension_scores`,
  `failed_details`).
- `evaluate_translation_fidelity(cases, configs, *, client=None, runner=None, baseline=None)`
  runs each `TranslationConfigSpec` via a live `LLMClient` or an offline
  `runner(case, config) -> str` callback and returns a
  `FidelityComparisonReport` with per-config summaries, `ConfigDelta` records,
  and a deterministic content-addressed `receipt_sha256`.
- Each `ConfigDelta` pairs a `baseline_name` against a `candidate_name`,
  enumerating exact `corrections` (checks fixed), `regressions` (checks broken),
  `net_gain`, `mean_score_delta`, and `by_dimension_delta`. Call
  `render_fidelity_report(report)` for a plain-text summary.

## Local Ancient Greek translator (`pyaegean-grc-gemma4-12b`)

`translate_local()` and `translate_local_stream()` run exploratory Ancient
Greek-to-English drafting locally against `pyaegean-grc-gemma4-12b`
(`ryanpavlicek/pyaegean-grc-gemma4-12b-gguf`) with zero extra Python packages
over loopback OpenAI-compatible servers (Ollama, LM Studio, `llama-server`), or
in-process via optional `pyaegean[local-mt]` (`llama-cpp-python`):

```python
from aegean import translate

status = translate.local_mt_status()           # detected loopback servers + cached GGUF tiers
res = translate.translate_local(
    "Ἐν ἀρχῇ ἦν ὁ λόγος.",
    register="koine_nt",
    grounded=True,                              # offline cached grc-joint-v4 + cached lexica
    translation_memory=True,                    # up to 2 offline grc-embed-v1 parallel examples
    chunk_chars=900,                            # paragraph/sentence splitting (0 disables)
)
print(res.labeled())                            # always exploratory=True

for event in translate.translate_local_stream("Ἐν ἀρχῇ ἦν ὁ λόγος.", register="koine_nt"):
    if event["type"] == "delta":
        print(event["text"], end="", flush=True)
```

- `chunk_greek_passage(text, max_chunk_chars=900)` splits long Greek passages on
  paragraph and sentence boundaries before translation.
- `retrieve_translation_memory(text, *, top_k=2)` queries cached `grc-embed-v1`
  against already-cached NT, LXX, and Classical English translation bundles with
  zero implicit downloads.
- `local_mt_models()` returns the four pinned `LocalMTModelSpec` entries
  (`Q4_K_M`, `Q5_K_M` default, `Q6_K`, `Q8_0`) with byte sizes, hardware
  guidance, and SHA-256 digests.
- `download_local_mt_model(quant="Q5_K_M")` downloads a GGUF atomically under a
  file lock, verifies exact byte length and SHA-256, and writes a sibling Ollama
  `Modelfile.<QUANT>` generated by `render_ollama_modelfile()`.
- `build_local_mt_prompt(text, register=..., grounded=True)` builds the
  parse-grounded prompt strictly from locally cached assets (with zero implicit
  network fetches), falling back to the pure-stdlib baseline when `grc-joint-v4`
  is not cached.
- `probe_local_servers()` (default `timeout=2.0`) and `local_mt_status()`
  inspect loopback Ollama (`:11434`), LM Studio (`:1234`), and `llama-server`
  (`:8080`) endpoints and cached local GGUF weights. Local generation calls
  default to `timeout=240.0` seconds to accommodate cold disk loads of large
  GGUF files.

::: aegean.translate
