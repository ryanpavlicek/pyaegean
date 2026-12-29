# Ancient Greek Library

A work published in the [Ancient Greek Library](https://ancientgreeklibrary.github.io/)
can be fetched from its reading edition. You can use PyAegean's tokenization,
analysis and corpus exports on the result. The Library serves the texts. An
installed PyAegean client can discover later publication waves without an upgrade.

## Find and read a text

```python
import aegean

pin = aegean.agl.refresh()
for hit in aegean.agl.search("Rhetorius", release=pin):
    print(hit["id"], hit["title"], hit["license"])

corpus = aegean.open("agl:grws.rhetorius_planets", release=pin)
print(corpus.documents[0].source_text)
print(corpus.provenance)
```

Importing PyAegean and ordinary `aegean.library.search("Rhetorius")` both
work offline. The package includes a small starter list of titles. An explicit
`agl:` search or `aegean.agl.search` uses the external catalog, checks for
updates hourly and populates local discovery. Use `refresh()` for an immediate
check. A missing identifier triggers one recheck on an unpinned online request.

From a terminal with the CLI extra installed, try

```console
aegean library search 'agl:Rhetorius'
aegean library install agl:grws.rhetorius_planets
aegean library info agl:grws.rhetorius_planets
```

## Choose an edition

An ordinary identifier such as `tlg0012.tlg001` still selects the native
loader. `agl:tlg0012.tlg001` selects the Library's Iliad, including Library
corrections and optional English. The Library also recognizes the source key
`agl:ogc001826` and the permanent edition key `agl:classical-greek:ogc001826`.

- Save the edition key returned in `id`. A work identifier or a TLG link can
  point to multiple editions. For example, `agl:tlg1270.tlg001` requires a
  choice between `agl:ogc000794` and `agl:ogc000795`.
- `agl:Gen` and `agl:f1k.tlg0527.tlg001` are separate readings of Genesis.
  A matching CTS identifier alone does not establish identical wording.
- `parallel` flags possible overlap. The `same_text` comparison normalizes
  whitespace while retaining word boundaries. `check_spacing` requires
  removing spaces to obtain a match. Check these records before combining
  corpora for statistics. References, licenses and translations remain
  specific to each edition.
- For documentary collections, use a reference such as
  `aegean.open("agl:ins.aio", ref="AIO_1019")` or
  `aegean.open("agl:ddbdp", ref="analpap.31.48")`. The latter covers the
  Library's published papyrus selection. The native DDbDP corpus is larger.

To audit overlaps, call `aegean.agl.crosswalk(release=pin)`. Each edition
maps to a native identifier, a related downloadable dataset and a Perseus or
First1K catalog ID when a corresponding record exists. Empty fields mean no
verified identifier match in this installation. For example,
`crosswalk["classical-greek:ogc001826"]` links both the collection record
and the Iliad's CTS identifier. Dataset links for papyri and inscriptions
indicate a related collection. Coverage and boundaries may differ.

## Compare human translations

Greek is always available separately. Request one witness by its key. A request
for `human` selects the primary human translation. A missing witness raises an
error. The reader never substitutes an AI draft.

```python
import aegean

pin = aegean.agl.refresh()
john = aegean.agl.lookup("John", release=pin)
for key, witness in john["translations"].items():
    if witness["kind"] == "human":
        print(key, witness["label"], witness["count"], witness["license"])

for key in ("web", "asv"):
    verse = aegean.open("agl:John", translation=key, ref="John.1.1", release=pin)
    print(key, verse.documents[0].translations)
```

Only `translation="ai"` selects the exploratory draft. It carries the model
credit and per-row source verification state. Source matching does not
measure translation quality. Follow the Greek and English credit and license
fields separately before redistributing material.

## Preserve alignment

`aegean.agl.fetch` provides the underlying reading without tokenizing a
whole work. Greek rows contain a reference, text, relative section link and
an optional caption. An English row gives the zero-based offset of its
starting Greek row, the text, a range label and optional source metadata.

```python
import aegean

reading = aegean.agl.fetch("tlg0012.tlg001", translation="butler1")
for offset, english, span, *source in reading.english[:2]:
    print(reading.greek[offset][0], span, english[:100])
print(reading.release)
```

A range can cover a book, a chapter or several lines. `wholeOnly` indicates a
whole-work reader option. Text appears at its published starting row, so an
empty translation slot inside a range does not imply lost text. English-only
references stay in `reading.after` and in document notes. A repeated Greek
reference produces distinct documents. A missing Greek passage has an empty
source string. `ref=` accepts an exact reference or a dot-delimited prefix.
It selects Greek rows and translations anchored on those rows.

## Repeat an analysis offline

```python
import aegean

r = aegean.agl.fetch("John", translation="web")
print(r.work["id"], r.release, r.work["greek"]["sha256"])
saved = aegean.open("agl:nt:John", ref="John.1.1", translation="web",
                    release=r.release, offline=True)
```

Save the release, edition ID, translation key and reference with your results.
`aegean.data.fetch("agl:John", version=r.release)` returns the compressed Greek
JSON path. `offline=True` permits no network requests or writes. Missing or
damaged objects raise an error. An online fetch can repair them.

The store is under `aegean.data.cache_dir() / "agl" / "v1"`.
The [release pointer](https://ancientgreeklibrary.github.io/agl/v1/latest.json)
names the SHA-256 of the decompressed catalog, which pins each decompressed
reading object. Only requested works and translations are downloaded.
Pins use immutable content addresses. An explicit pin leaves the default
release unchanged. For archival work, preserve a copy of the local store.
