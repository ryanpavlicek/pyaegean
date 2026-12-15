# `aegean.library`

Unified manager for every corpus, Biblical text bundle, Greek literary work,
patristic commentary, lexicon, parallel translation bundle, and neural model
supported by pyaegean. On the command line, `aegean library` consolidates dataset
and cache management (`status`, `packs`, `list`, `search`, `info`, `install` with
`--all`/`--version`, `remove` with `--all`/`--version`, `store`, and `versions`)
alongside `aegean setup`.

```python
from aegean import library

# Local inventory and pack completion (12 named packs)
print(library.summary()["installed_size"])
for pack in library.list_packs():
    print(pack.pack.id, f"{pack.installed_count}/{pack.total_count}")

# Search across all 61 hosted datasets, 3,844 Greek collection works, 1,778 Perseus/First1KGreek works, 112 commentaries, lexica, and models
hits = library.search("Chrysostom", limit=5)

# Install by pack name, alias, dataset ID, work title, TLG/OGC ID, or author:<name>
library.install("biblical")
library.install(["church-fathers", "Iliad"])

# Safely delete downloaded files to reclaim disk space
library.remove("damos")

# One-stop staged download planner and runner (smallest-first, resumable)
plan = library.setup_plan(profile="scholar", exclude_nc=False)
print(plan.profile, f"{plan.installed_count}/{plan.total_items} installed")
result = library.setup(profile="core", dry_run=True)
```

## One-stop staged setup (`setup` and `setup_plan`)

`library.setup(profile="all", *, exclude_nc=False, force=False, dry_run=False, progress=None, root=None)`
and `library.setup_plan(profile="all", *, exclude_nc=False, root=None)` (CLI:
`aegean setup --profile core|scholar|all --dry-run --exclude-nc`) orchestrate
downloads across `SETUP_STAGES` in smallest-first order, skipping already-verified
files and unhosted bring-your-own slots (`linearb-corpus`):

- **`core`** (`5` stages, `25` items): `lexica` (8 hosted dictionaries),
  `aegean` (`damos-corpus`, `sigla-corpus`), `biblical` (7 bundles: Greek NT,
  9 collated NT editions, early witnesses, Extended Strong's, 56-book LXX, and
  NT/LXX English translations), `models-core` (`grc-paradigms`, `agdt-derived`,
  `grc-joint`, `grc-embed`, `grc-restore`), and `syntax` (3 core pre-parsed
  SQLite syntactic databases: NT, LXX, and Classical Core).
- **`scholar`** (`7` stages, `51` items): all `core` stages plus
  `corpora-literary` (17 items: 13 literary, patristic, and Byzantine collections,
  Classical English translations, and 3 additional pre-parsed syntax databases)
  and `corpora-documentary` (9 items: 7 epigraphic corpora, DDbDP documentary
  papyri, and DDbDP URIs).
- **`all`** (`8` stages, `60` downloadable items): all `scholar` stages plus
  `extras` (9 items: Linear A commentary and imagery, `workbench-app`, and
  evaluation folds).

Pass `exclude_nc=True` (`--exclude-nc` on the CLI) to skip NonCommercial and
academic-reference-only datasets. Return records are typed dataclasses:
`SetupPlan`, `SetupStagePlan`, `SetupStage`, and `SetupResult` (each with
`.to_dict()`), alongside `SETUP_PROFILES` and `SETUP_STAGES`.

::: aegean.library
