"""Ancient Greek Library reading editions, downloaded on demand.

Search returns metadata. Fetch adds the exact reading and optionally an English
witness. Save Reading.release to repeat a lookup after the Library changes.
"""

from __future__ import annotations

import json
import unicodedata
from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ._agl_store import Record, directory, load, object_name, snapshot
from ._library_meta import LibraryItem, format_size
from .data import DataNotAvailableError

if TYPE_CHECKING:
    from .core.corpus import Corpus
    from .core.model import Document

__all__ = ["Reading", "catalog", "crosswalk", "fetch", "lookup", "refresh", "search"]


def refresh(*, root: Path | None = None) -> str:
    """Refresh and validate the discovery index only. Return the release SHA-256."""
    return snapshot(release=None, offline=False, root=root, refresh=True)[0]


def catalog(
    *, release: str | None = None, offline: bool = False, root: Path | None = None
) -> dict[str, Record]:
    """Return the edition index. Latest is rechecked hourly unless offline or pinned."""
    return snapshot(release=release, offline=offline, root=root)[1]


def crosswalk(
    *, release: str | None = None, offline: bool = False, root: Path | None = None
) -> dict[str, Record]:
    """Link Library keys to native identifiers using the installed indexes.

    A common identifier or collection indicates a related source. It does not
    assert that editions have the same wording or that references align.
    """
    from .data import _REMOTE
    from .greek import nt_books
    from .greek.bible import lxx_books
    from .scripts.greek._collections import collection_works
    from .scripts.greek.patrologia import patrologia_volumes
    from .scripts.greek.perseus import catalog as native_catalog

    collections = {row["work_id"]: row["collection"] for row in collection_works()}
    cts = {item["id"] for item in native_catalog()}
    books = {"nt": {b["name"] for b in nt_books()}, "lxx": {b["name"] for b in lxx_books()}}
    pg = {vol["id"] for vol in patrologia_volumes()}
    result: dict[str, Record] = {}
    for key, w in catalog(release=release, offline=offline, root=root).items():
        group = key.partition(":")[0]
        wid = w["work_id"]
        source = w.get("source_key") or wid
        native = ""
        dataset = ""
        if source in collections and collections[source] == group:
            native = source
            dataset = group + "-corpus"
        elif group in books and wid in books[group]:
            native = wid
            dataset = group + "-corpus"
        elif group == "patrologia-graeca" and wid.removeprefix("cgpg.").upper() in pg:
            native = wid.removeprefix("cgpg.").upper()
            dataset = group + "-corpus"
        elif key in (
            "apostolic-fathers:apostolic-fathers",
            "pseudepigrapha:pseudepigrapha",
            "ddbdp:ddbdp",
        ):
            dataset = group + "-corpus"
        elif group == "inscriptions" and wid.startswith("ins."):
            candidate = wid[4:] + "-corpus"
            if candidate in _REMOTE:
                dataset = candidate
        result[key] = {
            "native_id": native,
            "dataset": dataset,
            "cts_id": next((item for item in _aliases(w) if item in cts), ""),
            "parallel": w.get("parallel", {}),
        }
    return result


def _key(value: str) -> str:
    return value[4:] if value[:4].lower() == "agl:" else value


def _aliases(work: Record) -> tuple[str, ...]:
    return tuple(
        dict.fromkeys(
            work[key] for key in ("work_id", "source_key", "catalog_id", "cts") if work.get(key)
        )
    )


def _resolve(works: dict[str, Record], identifier: str) -> Record:
    key = _key(identifier.strip())
    if not key:
        raise ValueError("Supply an Ancient Greek Library edition id")
    if key in works:
        return works[key]
    folded = key.casefold()
    matches = [
        w
        for k, w in works.items()
        if folded == k.casefold() or any(folded == alias.casefold() for alias in _aliases(w))
    ]
    if not matches:
        raise KeyError(f"Unknown Library edition {key!r}")
    if len(matches) > 1:
        choices = ", ".join("agl:" + w["id"] for w in matches)
        raise ValueError(f"Ambiguous Library identifier {key!r}. Choose one of {choices}")
    return matches[0]


def _lookup(
    identifier: str, release: str | None, offline: bool, root: Path | None
) -> tuple[str, Record]:
    current, works = snapshot(release=release, offline=offline, root=root)
    try:
        return current, _resolve(works, identifier)
    except KeyError:
        if offline or release is not None:
            raise
        current, works = snapshot(release=None, offline=False, root=root, refresh=True)
        return current, _resolve(works, identifier)


def lookup(
    identifier: str, *, release: str | None = None, offline: bool = False, root: Path | None = None
) -> Record:
    """Get one edition, including its citations, related texts and English choices."""
    return _lookup(identifier, release, offline, root)[1]


def _fold(value: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFD", value.casefold()) if not unicodedata.combining(c)
    )


def search(
    query: str = "",
    *,
    translation: str | None = None,
    release: str | None = None,
    offline: bool = False,
    root: Path | None = None,
) -> list[Record]:
    """Search titles, Greek keywords, authors, and IDs. Filter by human, ai, or edition key."""
    needle = _fold(_key(query.strip()))
    result = []
    for work in catalog(release=release, offline=offline, root=root).values():
        if translation and not (
            work["primary"] if translation == "human" else translation in work["translations"]
        ):
            continue
        fields = (
            work["id"],
            work["author"],
            work["title"],
            work.get("collection", ""),
            *_aliases(work),
            work.get("keywords", ""),
        )
        if not needle or any(needle in _fold(x) for x in fields):
            result.append(work)
    return result


@dataclass(frozen=True)
class Reading:
    """A verified edition. English row indexes are zero-based offsets into greek.

    Greek rows are [ref, text, section link, optional caption]. English rows are
    [offset, text, range label, optional source details]. An empty range means the
    published reading has no range label. The after field holds English-only references.
    """

    release: str
    work: Record
    path: Path
    greek: list[list[Any]]
    translation: str | None
    english: list[list[Any]]
    after: dict[str, dict[str, str]]

    def _documents(self, ref: str | None) -> Iterator[Document]:
        from .core.model import Document, DocumentMeta
        from .greek.tokenize import tokenize_aligned

        work = self.work
        witness = work["translations"].get(self.translation, {})
        rows = {row[0]: row for row in self.english}
        seen: Counter[str] = Counter()
        for index, source in enumerate(self.greek):
            label, text, link = source[:3]
            if ref is not None and label != ref and not label.startswith(ref + "."):
                continue
            seen[label] += 1
            suffix = "" if seen[label] == 1 else f"~{seen[label]}"
            doc_id = f"agl:{work['id']}:{label}{suffix}"
            notes = [f"ref={label}", work["url"].rsplit("/", 1)[0] + "/" + link]
            if len(source) > 3:
                notes.append(source[3])
            if not text:
                notes.append("Greek unavailable in the published edition")
            translations = []
            if index in rows:
                entry = rows[index]
                body, span = entry[1:3]
                if span:
                    notes.append(f"Translation range: {span}")
                if len(entry) > 3:
                    notes.append(json.dumps(entry[3], ensure_ascii=False, sort_keys=True))
                if witness["kind"] == "ai":
                    body = "[Exploratory AI draft] " + body
                translations.append(body)
            if label in self.after and seen[label] == 1:
                notes.append(
                    "English-only readings following this reference: "
                    + json.dumps(self.after[label], ensure_ascii=False)
                )
            tokens = tokenize_aligned(text, document_id=doc_id) if text else []
            for token in tokens:
                token.annotations["ref"] = label
            yield Document(
                id=doc_id,
                script_id="greek",
                tokens=tokens,
                lines=[list(range(len(tokens)))] if tokens else [],
                source_text=text,
                transcription=text,
                translations=translations,
                meta=DocumentMeta(
                    name=f"{work['title']} — {label}",
                    period=work.get("period", ""),
                    notes=tuple(notes),
                ),
            )

    def corpus(self, ref: str | None = None) -> Corpus:
        """Tokenize all or part of the reading. Preserve repeated references and gaps."""
        from .core.corpus import Corpus
        from .core.provenance import Provenance

        work = self.work
        docs = list(self._documents(ref))
        if not docs:
            raise KeyError(f"No reference {ref!r} in {work['id']}")
        notes = [work["credit"], "Greek SHA-256: " + work["greek"]["sha256"]]
        if self.translation:
            witness = work["translations"][self.translation]
            notes.append(
                f"English {self.translation}: "
                + json.dumps(witness, ensure_ascii=False, sort_keys=True)
            )
        provenance = Provenance(
            source="Ancient Greek Library / agl:" + work["id"],
            license=work["license"],
            citation=f"{work['author']} — {work['title']}",
            url=work["url"],
            data_version=self.release,
            edition_fidelity="Library reading text",
            notes=tuple(notes),
        )
        return Corpus(documents=docs, script_id="greek", provenance=provenance)


def fetch(
    identifier: str,
    *,
    translation: str | None = None,
    release: str | None = None,
    offline: bool = False,
    root: Path | None = None,
    force: bool = False,
    abort: Callable[[], bool] | None = None,
    progress: Callable[[int, int], None] | None = None,
) -> Reading:
    """Cache Greek and optionally a named human translation or explicit ai draft.

    translation="human" selects the primary human witness. Missing choices raise
    instead of substituting another translation. No other edition is fetched.
    """
    if offline and force:
        raise ValueError("force and offline are incompatible")
    current, work = _lookup(identifier, release, offline, root)
    if (
        translation
        and not offline
        and release is None
        and not (work["primary"] if translation == "human" else translation in work["translations"])
    ):
        # A new witness can be published for a work we already know about.
        current, works = snapshot(release=None, offline=False, root=root, refresh=True)
        work = _resolve(works, identifier)
    versions = work["translations"]
    if translation == "human":
        translation = work["primary"]
    if translation is not None and translation not in versions:
        raise ValueError(
            f"No such translation for {work['id']}. Available: {', '.join(versions) or 'none'}"
        )

    def get(item: Record) -> Any:
        return load(
            item["sha256"],
            item["size"],
            root=root,
            offline=offline,
            force=force,
            abort=abort,
            progress=progress,
        )

    spec = work["greek"]
    greek = get(spec)
    if (
        not isinstance(greek, list)
        or len(greek) != spec["count"]
        or not all(
            isinstance(row, list)
            and len(row) in (3, 4)
            and all(isinstance(v, str) for v in row)
            and row[0]
            for row in greek
        )
    ):
        raise DataNotAvailableError("Invalid AGL readings")
    english: list[list[Any]] = []
    after: dict[str, dict[str, str]] = {}
    if translation:
        item = versions[translation]
        data = get(item)
        if not isinstance(data, dict) or not isinstance(data.get("rows"), list):
            raise DataNotAvailableError("Invalid AGL translation")
        english = data["rows"]
        after = data.get("after", {})
        if (
            len(english) != item["count"]
            or not all(
                isinstance(row, list)
                and len(row) in (3, 4)
                and type(row[0]) is int
                and 0 <= row[0] < len(greek)
                and isinstance(row[1], str)
                and isinstance(row[2], str)
                and (len(row) == 3 or isinstance(row[3], dict))
                for row in english
            )
            or len({row[0] for row in english}) != len(english)
        ):
            raise DataNotAvailableError("Invalid AGL alignment")
        if (
            not isinstance(after, dict)
            or not set(after).issubset(row[0] for row in greek)
            or not all(
                isinstance(values, dict)
                and all(isinstance(value, str) for value in values.values())
                for values in after.values()
            )
        ):
            raise DataNotAvailableError("Invalid AGL English-only references")
    return Reading(
        current,
        work,
        directory(root) / object_name(spec["sha256"]),
        greek,
        translation,
        english,
        after,
    )


def _item(work: Record, root: Path | None) -> LibraryItem:
    spec = work["greek"]
    installed = (directory(root) / object_name(spec["sha256"])).is_file()
    identifier = "agl:" + work["id"]
    return LibraryItem(
        id=identifier,
        title=f"{work['author']} — {work['title']}",
        category="work",
        kind="work",
        status="installed" if installed else "available",
        bytes=spec["size"],
        size_hint=format_size(spec["size"]) + " uncompressed",
        license=work["license"],
        description=work["collection"]
        + " · English: "
        + (", ".join(work["translations"]) or "none"),
        aliases=tuple("agl:" + k for k in _aliases(work)),
        tags=("work", "agl"),
        work_id=identifier,
        asset_name=identifier,
        open_spec=identifier,
        author=work["author"],
        source="agl",
    )


def _discovery(
    root: Path | None, native: set[str], *, installed_only: bool
) -> Iterator[LibraryItem]:
    """Merge Library-only discoveries into the local index without a network request."""
    if (directory(root) / "latest.json").is_file():
        try:
            works = catalog(root=root, offline=True)
        except DataNotAvailableError:
            # A corrupt optional cache must not break native discovery.
            pass
        else:
            for work in works.values():
                if not installed_only and work.get("source_key") in native:
                    continue
                item = _item(work, root)
                if item.installed or not installed_only:
                    yield item
            return
    if not installed_only:
        from importlib.resources import files

        resource = files("aegean").joinpath("data/bundled/greek/agl_discovery.json")
        for work in json.loads(resource.read_bytes()):
            identifier = "agl:" + work["id"]
            yield LibraryItem(
                id=identifier,
                title=f"{work['author']} — {work['title']}",
                category="work",
                kind="work",
                status="available",
                bytes=None,
                size_hint="on demand",
                license=work["license"],
                description=work["collection"],
                aliases=("agl:" + work["work_id"],),
                tags=("work", "agl"),
                work_id=identifier,
                asset_name=identifier,
                open_spec=identifier,
                author=work["author"],
                source="agl",
            )


def _summary(root: Path) -> dict[str, int] | None:
    store = directory(root)
    if not store.is_dir():
        return None
    present = {
        path.name.split(".")[0]: path.stat().st_size
        for path in (store / "objects").glob("*/*.json.gz")
    }
    try:
        works = catalog(root=root, offline=True)
    except DataNotAvailableError:
        works = {}
    installed = sum(w["greek"]["sha256"] in present for w in works.values())
    return {
        "bundled": 0,
        "downloaded": installed,
        "available": len(works) - installed,
        "total": len(works),
        "bytes": sum(present.values()),
    }


def _remove(identifier: str, root: Path | None, release: str | None) -> int:
    """Drop unshared downloads. A different cached edition or pin may still need them."""
    current, work = _lookup(identifier, release, True, root)
    store = directory(root)

    def assets(w: Record) -> set[str]:
        return {item["sha256"] for item in (w["greek"], *w["translations"].values())}

    exclusive = assets(work)
    for entry in (store / "catalogs").glob("*/*.json.gz"):
        pin = entry.name.split(".")[0]
        for other in catalog(release=pin, offline=True, root=root).values():
            if pin != current or other["id"] != work["id"]:
                exclusive.difference_update(assets(other))
    if work["greek"]["sha256"] not in exclusive:
        raise DataNotAvailableError("Greek content shared by another Library edition or pin")
    reclaimed = 0
    for sha in exclusive:
        path = store / object_name(sha)
        if path.is_file():
            reclaimed += path.stat().st_size
            path.unlink()
    return reclaimed


def _clear(root: Path | None) -> int:
    """Only for an explicit library remove --all. Leave unrelated files alone."""
    store = directory(root)
    size = 0
    for subdir in ("catalogs", "objects"):
        for path in (store / subdir).glob("*/*.json.gz"):
            if path.parent.is_symlink() or path.parent.parent.is_symlink():
                continue
            try:
                name = object_name(path.name.split(".")[0], catalog=subdir == "catalogs")
            except ValueError:
                continue
            if path == store / name and path.is_file():
                size += path.stat().st_size
                path.unlink()
    (store / "latest.json").unlink(missing_ok=True)
    return size
