"""Data classes, static metadata tables, and pack definitions for :mod:`aegean.library`."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from typing import Any

CATEGORIES: tuple[str, ...] = (
    "corpus",
    "bible",
    "patristics",
    "classical",
    "byzantine",
    "work",
    "commentary",
    "lexicon",
    "model",
    "other",
)

_SIZE_RE = re.compile(r"(~?\d+(?:\.\d+)?\s*(?:GB|MB|KB|kB|B))")
_TLG_RE = re.compile(r"^tlg\d+\.tlg\d+$", re.IGNORECASE)
_OGC_RE = re.compile(r"^ogc\d{4,}$", re.IGNORECASE)


def format_size(n: int | None) -> str:
    """Format a byte count as a compact human-readable string."""
    if n is None:
        return ""
    if n >= 1_000_000_000:
        return f"{n / 1_000_000_000:.1f} GB"
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f} MB"
    if n >= 1_000:
        return f"{n / 1_000:.1f} KB"
    return f"{n} B"


@dataclass(frozen=True, slots=True)
class LibraryItem:
    """One resource managed by :mod:`aegean.library`."""

    id: str
    title: str
    category: str
    kind: str  # "bundled" | "dataset" | "work"
    status: str  # "bundled" | "installed" | "available"
    bytes: int | None
    size_hint: str
    license: str
    description: str
    aliases: tuple[str, ...] = ()
    tags: tuple[str, ...] = ()
    asset_name: str | None = None
    work_id: str | None = None
    open_spec: str | None = None
    author: str = ""
    greek_title: str = ""
    source: str = ""

    @property
    def installed(self) -> bool:
        """Whether this item is currently available offline on disk."""
        return self.status in ("bundled", "installed")

    @property
    def removable(self) -> bool:
        """Whether this item can be deleted from the local store."""
        return self.kind != "bundled" and self.status == "installed"

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["installed"] = self.installed
        d["removable"] = self.removable
        return d


@dataclass(frozen=True, slots=True)
class LibraryPack:
    """A named collection of related downloadable items."""

    id: str
    title: str
    description: str
    items: tuple[str, ...]
    size_hint: str
    aliases: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class PackStatus:
    """Runtime installation status for a :class:`LibraryPack`."""

    pack: LibraryPack
    installed_ids: tuple[str, ...]
    missing_ids: tuple[str, ...]
    installed_bytes: int

    @property
    def total_count(self) -> int:
        return len(self.pack.items)

    @property
    def installed_count(self) -> int:
        return len(self.installed_ids)

    @property
    def complete(self) -> bool:
        return len(self.missing_ids) == 0

    def to_dict(self) -> dict[str, Any]:
        return {
            **self.pack.to_dict(),
            "installed_ids": list(self.installed_ids),
            "missing_ids": list(self.missing_ids),
            "installed_count": self.installed_count,
            "total_count": self.total_count,
            "installed_bytes": self.installed_bytes,
            "complete": self.complete,
        }


@dataclass(frozen=True, slots=True)
class InstallResult:
    """Outcome of installing one item."""

    id: str
    title: str
    kind: str
    status: str  # "installed" | "already_installed" | "bundled" | "failed"
    path: str | None = None
    bytes: int | None = None
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class RemoveResult:
    """Outcome of removing one item."""

    id: str
    title: str
    kind: str
    status: str  # "removed" | "not_installed" | "bundled" | "failed"
    bytes_reclaimed: int = 0
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# ── Static metadata tables (zero network, derived from aegean.core.catalog) ──

from .core.catalog import CORPORA as _CATALOG_CORPORA  # noqa: E402

_BUNDLED_CORPORA: tuple[dict[str, Any], ...] = tuple(
    {
        "id": c.id,
        "title": c.title,
        "description": c.description,
        "license": c.license,
        "aliases": c.aliases,
        "open_spec": c.id,
    }
    for c in _CATALOG_CORPORA
    if c.bundled
)

# Dataset id -> (title, primary_category, extra_tags, aliases, open_spec, default_size_hint)
# Corpus entries are derived from aegean.core.catalog; non-corpus bundles, lexica,
# models, and media live below.
_DATASET_META: dict[str, tuple[str, str, tuple[str, ...], tuple[str, ...], str | None, str]] = {
    **{
        c.asset_name: (c.title, c.category, c.tags, c.aliases, c.id, c.size_hint)
        for c in _CATALOG_CORPORA
        if c.asset_name
    },
    # Non-corpus Biblical & Koine Greek bundles
    "nt-editions": (
        "Greek NT Multi-Edition Bundle (8 editions: SBLGNT, SRGNT, BHP, Tisch, WH, BYZ, Antoniades, TR)",
        "bible",
        ("bible",),
        ("editions", "sblgnt", "srgnt", "bhp", "tisch", "tischendorf", "wh", "byz", "antoniades", "tr"),
        None,
        "~3.3 MB",
    ),
    "nt-witnesses": (
        "Early Greek NT Manuscripts (13 uncials & papyri)",
        "bible",
        ("bible",),
        ("witnesses", "manuscripts", "mss", "papyri", "sinaiticus", "vaticanus"),
        None,
        "~2.0 MB",
    ),
    "strongs-greek": (
        "Extended Strong's Greek Lexicon (11,142 entries)",
        "bible",
        ("bible", "lexicon"),
        ("strongs", "strong", "tbesg"),
        None,
        "~1.5 MB",
    ),
    # Open-licensed parallel English translation bundles
    "nt-translations": (
        "Greek NT Parallel English Translation (World English Bible, 27 books)",
        "bible",
        ("bible", "translation"),
        ("nt-en", "web-nt", "nt-english"),
        None,
        "~318 KB",
    ),
    "lxx-translations": (
        "Septuagint (LXX) Parallel English Translation (Updated Brenton, 54 books)",
        "bible",
        ("bible", "translation"),
        ("lxx-en", "brenton", "lxx-english"),
        None,
        "~1.2 MB",
    ),
    "classical-translations": (
        "Classical Greek Parallel English Translations (Perseus, 584 works)",
        "classical",
        ("classical", "translation"),
        ("classical-en", "perseus-en", "english-translations"),
        None,
        "~22.3 MB",
    ),
    # Pre-parsed canonical Greek syntactic SQLite databases
    "nt-syntax-db": (
        "Pre-parsed Greek NT Syntactic SQLite Database (Nestle 1904, grc-joint-v4)",
        "bible",
        ("bible", "syntax"),
        ("nt-syntax",),
        None,
        "~27.5 MB",
    ),
    "lxx-syntax-db": (
        "Pre-parsed Septuagint (Swete LXX, 56 books) Syntactic SQLite Database (grc-joint-v4)",
        "bible",
        ("bible", "syntax"),
        ("lxx-syntax",),
        None,
        "~99.6 MB",
    ),
    "classical-core-syntax-db": (
        "Pre-parsed Core Classical Greek Canon (37 works) Syntactic SQLite Database (grc-joint-v4)",
        "classical",
        ("classical", "syntax"),
        ("classical-core-syntax", "classical-syntax"),
        None,
        "~205.1 MB",
    ),
    "apostolic-fathers-syntax-db": (
        "Pre-parsed Apostolic Fathers & Greek OT Pseudepigrapha (59 works) Syntactic SQLite Database (grc-joint-v4)",
        "patristics",
        ("patristic", "syntax"),
        ("apostolic-fathers-syntax", "af-syntax"),
        None,
        "~37.5 MB",
    ),
    "patristic-core-syntax-db": (
        "Pre-parsed Core Patristic Greek Canon (16 works) Syntactic SQLite Database (grc-joint-v4)",
        "patristics",
        ("patristic", "syntax"),
        ("patristic-core-syntax", "patristic-syntax"),
        None,
        "~184.5 MB",
    ),
    "hellenistic-imperial-syntax-db": (
        "Pre-parsed Hellenistic & Imperial Greek Canon (19 works) Syntactic SQLite Database (grc-joint-v4)",
        "classical",
        ("classical", "syntax"),
        ("hellenistic-imperial-syntax", "hellenistic-syntax", "imperial-syntax"),
        None,
        "~224.0 MB",
    ),
    # Lexica
    "lsj-index": (
        "Liddell-Scott-Jones (LSJ) Greek Lexicon",
        "lexicon",
        ("lexicon",),
        ("lsj",),
        None,
        "~15 MB",
    ),
    "middle-liddell-index": (
        "Middle Liddell Greek Lexicon",
        "lexicon",
        ("lexicon",),
        ("middle-liddell", "ml"),
        None,
        "~2.3 MB",
    ),
    "cunliffe-index": (
        "Cunliffe Homeric Greek Lexicon",
        "lexicon",
        ("lexicon",),
        ("cunliffe",),
        None,
        "~1.3 MB",
    ),
    "autenrieth-index": (
        "Autenrieth Homeric Greek Lexicon",
        "lexicon",
        ("lexicon",),
        ("autenrieth",),
        None,
        "~0.6 MB",
    ),
    "abbott-smith-index": (
        "Abbott-Smith Manual Greek Lexicon of the NT",
        "lexicon",
        ("lexicon", "bible"),
        ("abbott-smith",),
        None,
        "~130 KB",
    ),
    "thayer-index": (
        "Thayer Greek-English Lexicon of the NT (5,461 entries)",
        "lexicon",
        ("lexicon", "bible"),
        ("thayer",),
        None,
        "~2.0 MB",
    ),
    "betant-index": (
        "Bétant Lexicon Thucydideum (4,695 entries)",
        "lexicon",
        ("lexicon", "classical"),
        ("betant", "thucydides-lexicon"),
        None,
        "~394 KB",
    ),
    "mather-index": (
        "Mather & Hewitt Xenophon Anabasis Vocabulary (2,544 entries)",
        "lexicon",
        ("lexicon", "classical"),
        ("mather", "anabasis-lexicon"),
        None,
        "~141 KB",
    ),
    # Models & linguistic tables
    "grc-joint": (
        "Joint Neural Greek Tagger/Parser/Lemmatizer (grc-joint-v4)",
        "model",
        ("model",),
        ("joint", "neural-joint"),
        None,
        "~179 MB",
    ),
    "grc-embed": (
        "Dense Neural Greek Semantic & Intertextual Encoder (grc-embed-v1)",
        "model",
        ("model",),
        ("embed", "embeddings", "semantic", "parallels"),
        None,
        "~115 MB",
    ),
    "grc-restore": (
        "Exploratory Neural Greek Epigraphic & Papyrological Lacuna Restorer (grc-restore-v1)",
        "model",
        ("model",),
        ("restore", "lacuna", "epigraphy-restore"),
        None,
        "~128 MB",
    ),
    "grc-lemma-neural": (
        "Neural Greek Seq2Seq Lemmatizer (GreTa ONNX)",
        "model",
        ("model",),
        ("lemma-neural", "greta"),
        None,
        "~232 MB",
    ),
    "agdt-derived": (
        "AGDT Prebuilt Lexicon, Tagger, Lemmatizer & Parser",
        "model",
        ("model",),
        ("agdt",),
        None,
        "~10 MB",
    ),
    "grc-paradigms": (
        "UniMorph Ancient Greek Paradigm Table",
        "model",
        ("model",),
        ("paradigms", "unimorph"),
        None,
        "~234 KB",
    ),
    # Other / media / eval folds
    "lineara-images": (
        "Linear A Facsimile & Photo Archive (3,397 files)",
        "other",
        ("other",),
        ("images", "facsimiles", "lineara-plates"),
        None,
        "~118 MB",
    ),
    "lineara-commentary": (
        "Linear A Younger Commentary Archive (1,694 docs + 42 drawings)",
        "other",
        ("other",),
        ("younger", "younger-commentary", "la-commentary"),
        None,
        "~710 KB",
    ),
    "workbench-app": (
        "Linear A Research Workbench Web App",
        "other",
        ("other",),
        ("workbench",),
        None,
        "~3 MB",
    ),
    "ddbdp-uris": (
        "DDbDP Document-URI Map (for RDF export)",
        "other",
        ("other",),
        (),
        None,
        "~337 KB",
    ),
    "linearb-corpus": (
        "Bring-Your-Own Linear B Export Slot (use damos-corpus for hosted Linear B)",
        "other",
        ("other",),
        (),
        None,
        "BYO",
    ),
}

PACKS: tuple[LibraryPack, ...] = (
    LibraryPack(
        id="biblical",
        title="Biblical & Koine Greek Pack",
        description=(
            "Full 27-book Greek NT (Nestle 1904), 8 additional editions (SBLGNT, SRGNT, BHP, "
            "Tischendorf 8th, Westcott-Hort, Byzantine Majority, Antoniades 1904, TR), 13 early "
            "manuscripts, Extended Strong's (11,142 entries), and all 56 Septuagint books "
            "(Swete + Ecclesiastes)."
        ),
        items=("nt-corpus", "nt-editions", "nt-witnesses", "strongs-greek", "lxx-corpus"),
        size_hint="~27 MB",
        aliases=("bible", "koine", "nt-all"),
    ),
    LibraryPack(
        id="church-fathers",
        title="Greek Church Fathers & Saints Complete Pack",
        description=(
            "882 Greek works (17.98M tokens): John Chrysostom complete open corpus (155 works), "
            "Early & Nicene Fathers (432 works: Athanasius, Basil, Cappadocians, Origen, Eusebius), "
            "Post-Nicene & Eastern Fathers (280 works: Cyril, John of Damascus, Maximus, Photius, "
            "Palamas), and Open Apostolic Fathers (15 works)."
        ),
        items=(
            "chrysostom-corpus",
            "church-fathers-early-corpus",
            "church-fathers-late-corpus",
            "apostolic-fathers-corpus",
        ),
        size_hint="~61 MB",
        aliases=("fathers", "patristics-full", "saints"),
    ),
    LibraryPack(
        id="patristic",
        title="Patristic & Second Temple Pack",
        description=(
            "Open Apostolic Fathers (15 works), Greek Old Testament Pseudepigrapha (44 works), "
            "and Patrologia Graeca (33 volumes, 6.79M words, incl. 9 biblical commentary vols)."
        ),
        items=(
            "apostolic-fathers-corpus",
            "pseudepigrapha-corpus",
            "patrologia-graeca-corpus",
        ),
        size_hint="~27.2 MB",
        aliases=("second-temple",),
    ),
    LibraryPack(
        id="ancient-greek",
        title="Ancient, Classical, Hellenistic & Imperial Greek Pack",
        description=(
            "2,792 open-licensed Greek works (35.76M tokens, 8th c. BCE–6th c. CE): Archaic & "
            "Classical Greek (684 works), Hellenistic & DFHG historians (740 works), Imperial "
            "literature, philosophy & medicine (1,078 works), and Late Antique philosophy & scholia (290 works)."
        ),
        items=(
            "classical-greek-corpus",
            "hellenistic-greek-corpus",
            "imperial-greek-corpus",
            "late-antique-greek-corpus",
        ),
        size_hint="~123 MB",
        aliases=("classical-pack", "ancient-library"),
    ),
    LibraryPack(
        id="byzantine-pack",
        title="Byzantine Greek Complete Pack (6th–15th c. + Vernacular)",
        description=(
            "197 Byzantine Greek works (10.87M tokens): Byzantine history, literature & lexicography "
            "up to 1453 (185 works: Procopius, Anna Comnena, Psellus, Eustathius, Suda, Photius) "
            "plus 12 Byzantine & Early Modern vernacular works."
        ),
        items=("byzantine-lit-corpus", "byzantine-corpus"),
        size_hint="~41 MB",
        aliases=("byzantine-all", "medieval-greek"),
    ),
    LibraryPack(
        id="aegean",
        title="Aegean Scripts Pack",
        description="Full DAMOS Linear B (~5,900 tablets) and SigLA Linear A (802 documents).",
        items=("damos-corpus", "sigla-corpus"),
        size_hint="~4.3 MB",
        aliases=("scripts", "linear"),
    ),
    LibraryPack(
        id="epigraphy",
        title="Greek Epigraphy Pack",
        description=(
            "All 7 Greek inscription corpora: I.Sicily, IIP, IOSPE, IGCyr/GVCyr, "
            "Aphrodisias (IAph2007), Crete (Cretan Institutional Inscriptions), and EDH."
        ),
        items=(
            "isicily-corpus",
            "iip-corpus",
            "iospe-corpus",
            "igcyr-corpus",
            "aphrodisias-corpus",
            "crete-corpus",
            "edh-corpus",
        ),
        size_hint="~9.1 MB",
        aliases=("inscriptions",),
    ),
    LibraryPack(
        id="literary",
        title="Greek Literary & Scholia Pack",
        description=(
            "Homer Multitext Venetus A Iliad & Homeric Scholia (54 docs, 331K tokens) and "
            "Byzantine & Early Modern Vernacular Greek (12 works, 189K tokens)."
        ),
        items=("homer-scholia-corpus", "byzantine-corpus"),
        size_hint="~8.0 MB",
        aliases=("epic", "scholia"),
    ),
    LibraryPack(
        id="lexica",
        title="Greek Dictionaries Pack",
        description=(
            "All 8 hosted Greek lexica: LSJ, Middle Liddell, Cunliffe, Autenrieth, "
            "Bétant (Thucydides), Mather & Hewitt (Xenophon), Thayer (NT), and Abbott-Smith (NT)."
        ),
        items=(
            "lsj-index",
            "middle-liddell-index",
            "cunliffe-index",
            "autenrieth-index",
            "betant-index",
            "mather-index",
            "thayer-index",
            "abbott-smith-index",
        ),
        size_hint="~21.9 MB",
        aliases=("dictionaries", "lexicons"),
    ),
    LibraryPack(
        id="neural",
        title="Greek Neural NLP Pack",
        description="Joint neural tagger/parser/lemmatizer (grc-joint-v4) + UniMorph paradigms.",
        items=("grc-joint", "grc-paradigms"),
        size_hint="~179 MB",
        aliases=("models", "nlp"),
    ),
    LibraryPack(
        id="syntax",
        title="Pre-parsed Greek Syntactic Databases Pack",
        description=(
            "Pre-parsed grc-joint-v4 SQLite syntactic indexes (5.10M indexed tokens across 6 "
            "canonical databases): Greek New Testament, 56-book Swete Septuagint, 37 core "
            "Classical Greek works, 59 Apostolic Fathers & Greek OT Pseudepigrapha works, 16 core "
            "Patristic Greek works, and 19 Hellenistic & Imperial Greek works."
        ),
        items=(
            "nt-syntax-db",
            "lxx-syntax-db",
            "classical-core-syntax-db",
            "apostolic-fathers-syntax-db",
            "patristic-core-syntax-db",
            "hellenistic-imperial-syntax-db",
        ),
        size_hint="~778 MB",
        aliases=("syntax-db", "syntactic"),
    ),
    LibraryPack(
        id="translations",
        title="Parallel English Translations Pack (NT, LXX & 584 Classical Works)",
        description=(
            "Open-licensed side-by-side English translations for the visual browser: World English "
            "Bible NT (27 books, PD), Updated Brenton Septuagint (54 books, PD/CC0), and "
            "584 Perseus Classical Greek translations (Homer, Herodotus, Thucydides, Plato, "
            "Aristotle, Sophocles, Euripides, Xenophon; CC BY-SA 4.0)."
        ),
        items=("nt-translations", "lxx-translations", "classical-translations"),
        size_hint="~23.9 MB",
        aliases=("english", "parallel-translations", "en"),
    ),
)


