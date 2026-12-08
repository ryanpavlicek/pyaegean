"""Staged library installer for one-command setup of pyaegean assets.

Provides a predetermined, smallest-first staged download sequence across three
profiles (``core``, ``scholar``, and ``all``), with dry-run planning,
NonCommercial license filtering, automatic skipping of unhosted bring-your-own
slots, and fault-tolerant execution across stages.

Pure stdlib; wired into :mod:`aegean.library` and higher-level surfaces.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ._library_meta import _DATASET_META, InstallResult
from .data._registry import _REMOTE as _REGISTRY_REMOTE

__all__ = [
    "SETUP_PROFILES",
    "SETUP_STAGES",
    "SetupPlan",
    "SetupResult",
    "SetupStage",
    "SetupStagePlan",
    "run_setup",
    "setup_plan",
]

SETUP_PROFILES: tuple[str, ...] = ("core", "scholar", "all")

_NC_NEGATION_RE = re.compile(
    r"\b(?:zero|no|without)\s+(?:non-?commercial|nc)\b",
    re.IGNORECASE,
)
_NC_LICENSE_RE = re.compile(
    r"\bNC\b|BY-NC|NON-?COMMERCIAL|ACADEMIC\s+REFERENCE\s+ONLY",
    re.IGNORECASE,
)


def _is_noncommercial_license(license_text: str) -> bool:
    """Return ``True`` when ``license_text`` indicates NonCommercial or academic-only terms.

    Uses word-boundary matching so ordinary words containing ``nc`` (such as
    ``French``, ``Princeton``, or ``Sciences``) stay unaffected, and ignores
    explicit negations such as ``zero NonCommercial texts``.
    """
    cleaned = _NC_NEGATION_RE.sub("", license_text or "")
    return bool(_NC_LICENSE_RE.search(cleaned))


def _normalize_profile(profile: str) -> str:
    """Validate and normalize a setup profile name."""
    if not isinstance(profile, str):
        raise ValueError(
            f"unknown setup profile {profile!r}; choose from {', '.join(SETUP_PROFILES)}"
        )
    normalized = profile.strip().lower()
    if normalized not in SETUP_PROFILES:
        raise ValueError(
            f"unknown setup profile {profile!r}; choose from {', '.join(SETUP_PROFILES)}"
        )
    return normalized


def _dataset_title(dataset_id: str) -> str:
    """Look up the display title for a registered dataset."""
    meta = _DATASET_META.get(dataset_id)
    return meta[0] if meta is not None else dataset_id


@dataclass(frozen=True, slots=True)
class SetupStage:
    """Static definition of one download stage in :data:`SETUP_STAGES`."""

    id: str
    title: str
    description: str
    profiles: tuple[str, ...]
    items: tuple[str, ...]
    size_hint: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "description": self.description,
            "profiles": list(self.profiles),
            "items": list(self.items),
            "size_hint": self.size_hint,
        }


@dataclass(frozen=True, slots=True)
class SetupStagePlan:
    """Resolved installation plan for a single :class:`SetupStage`."""

    id: str
    title: str
    description: str
    items: tuple[str, ...]
    installed_ids: tuple[str, ...]
    missing_ids: tuple[str, ...]
    skipped_ids: tuple[str, ...]
    installed_bytes: int
    size_hint: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "description": self.description,
            "items": list(self.items),
            "installed_ids": list(self.installed_ids),
            "missing_ids": list(self.missing_ids),
            "skipped_ids": list(self.skipped_ids),
            "installed_bytes": self.installed_bytes,
            "size_hint": self.size_hint,
        }


@dataclass(frozen=True, slots=True)
class SetupPlan:
    """Full staged installation plan computed without performing downloads."""

    profile: str
    exclude_nc: bool
    store_path: str
    stages: tuple[SetupStagePlan, ...]
    total_items: int
    installed_count: int
    missing_count: int
    skipped_items: tuple[dict[str, str], ...]
    installed_bytes: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "profile": self.profile,
            "exclude_nc": self.exclude_nc,
            "store_path": self.store_path,
            "stages": [stage.to_dict() for stage in self.stages],
            "total_items": self.total_items,
            "installed_count": self.installed_count,
            "missing_count": self.missing_count,
            "skipped_items": [dict(entry) for entry in self.skipped_items],
            "installed_bytes": self.installed_bytes,
        }


@dataclass(frozen=True, slots=True)
class SetupResult:
    """Outcome returned by :func:`run_setup`."""

    profile: str
    exclude_nc: bool
    dry_run: bool
    stages_completed: tuple[str, ...]
    installed: tuple[InstallResult, ...]
    already_installed: tuple[InstallResult, ...]
    skipped: tuple[dict[str, str], ...]
    failed: tuple[InstallResult, ...]
    total_bytes_installed: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "profile": self.profile,
            "exclude_nc": self.exclude_nc,
            "dry_run": self.dry_run,
            "stages_completed": list(self.stages_completed),
            "installed": [res.to_dict() for res in self.installed],
            "already_installed": [res.to_dict() for res in self.already_installed],
            "skipped": [dict(entry) for entry in self.skipped],
            "failed": [res.to_dict() for res in self.failed],
            "total_bytes_installed": self.total_bytes_installed,
        }


_STATIC_STAGES: tuple[SetupStage, ...] = (
    SetupStage(
        id="lexica",
        title="Greek Lexica",
        description=(
            "All 8 hosted Ancient Greek dictionaries: LSJ, Middle Liddell, Cunliffe, "
            "Autenrieth, Bétant, Mather & Hewitt, Thayer, and Abbott-Smith."
        ),
        profiles=("core", "scholar", "all"),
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
    ),
    SetupStage(
        id="aegean",
        title="Aegean Syllabic Corpora",
        description="Full DAMOS Linear B (~5,900 tablets) and SigLA Linear A (802 documents).",
        profiles=("core", "scholar", "all"),
        items=(
            "damos-corpus",
            "sigla-corpus",
        ),
        size_hint="~4.3 MB",
    ),
    SetupStage(
        id="biblical",
        title="Biblical & Koine Greek",
        description=(
            "Complete Greek NT (Nestle 1904), 8 additional NT editions, 13 early manuscript "
            "witnesses, Extended Strong's lexicon, all 56 Septuagint (LXX) books, and "
            "parallel English translations (World English Bible NT & Updated Brenton LXX)."
        ),
        profiles=("core", "scholar", "all"),
        items=(
            "nt-corpus",
            "nt-editions",
            "nt-witnesses",
            "strongs-greek",
            "lxx-corpus",
            "nt-translations",
            "lxx-translations",
        ),
        size_hint="~28.5 MB",
    ),
    SetupStage(
        id="models-core",
        title="Core Greek Models & Tables",
        description=(
            "UniMorph Greek paradigms, prebuilt AGDT statistical models, and the compact ONNX "
            "neural stack (grc-joint, grc-embed, grc-restore)."
        ),
        profiles=("core", "scholar", "all"),
        items=(
            "grc-paradigms",
            "agdt-derived",
            "grc-joint",
            "grc-embed",
            "grc-restore",
        ),
        size_hint="~432 MB",
    ),
    SetupStage(
        id="syntax",
        title="Pre-parsed Syntactic Databases",
        description=(
            "Pre-parsed SQLite syntactic databases (2.17M tokens) for the Greek New Testament, "
            "56-book Septuagint, and 37 core Classical Greek works."
        ),
        profiles=("core", "scholar", "all"),
        items=(
            "nt-syntax-db",
            "lxx-syntax-db",
            "classical-core-syntax-db",
        ),
        size_hint="~332 MB",
    ),
    SetupStage(
        id="corpora-literary",
        title="Literary, Patristic & Byzantine Corpora",
        description=(
            "Apostolic Fathers, Pseudepigrapha, Patrologia Graeca, John Chrysostom, Early and "
            "Late Church Fathers, Homer Multitext scholia, Archaic through Byzantine literary "
            "collections, Byzantine vernacular Greek, 584 Perseus Classical English translations, "
            "and Wave 2 pre-parsed syntactic databases (Apostolic Fathers, Patristic Core, "
            "Hellenistic & Imperial)."
        ),
        profiles=("scholar", "all"),
        items=(
            "apostolic-fathers-corpus",
            "pseudepigrapha-corpus",
            "patrologia-graeca-corpus",
            "chrysostom-corpus",
            "church-fathers-early-corpus",
            "church-fathers-late-corpus",
            "homer-scholia-corpus",
            "classical-greek-corpus",
            "hellenistic-greek-corpus",
            "imperial-greek-corpus",
            "late-antique-greek-corpus",
            "byzantine-lit-corpus",
            "byzantine-corpus",
            "classical-translations",
            "apostolic-fathers-syntax-db",
            "patristic-core-syntax-db",
            "hellenistic-imperial-syntax-db",
        ),
        size_hint="~724 MB",
    ),
    SetupStage(
        id="corpora-documentary",
        title="Epigraphic & Documentary Papyri Corpora",
        description=(
            "Seven Greek inscription archives (I.Sicily, IIP, IOSPE, IGCyr/GVCyr, Aphrodisias, "
            "Crete, EDH) plus the DDbDP documentary papyri SQLite archive and URI map."
        ),
        profiles=("scholar", "all"),
        items=(
            "isicily-corpus",
            "iip-corpus",
            "iospe-corpus",
            "igcyr-corpus",
            "aphrodisias-corpus",
            "crete-corpus",
            "edh-corpus",
            "ddbdp-corpus",
            "ddbdp-uris",
        ),
        size_hint="~228 MB",
    ),
)

_STATIC_STAGE_IDS: frozenset[str] = frozenset(
    item_id for stage in _STATIC_STAGES for item_id in stage.items
)


def _resolve_extra_items(remote: Mapping[str, Any]) -> tuple[str, ...]:
    """Return every downloadable dataset in ``remote`` not assigned to stages 1 through 7."""
    return tuple(
        sorted(
            name
            for name, spec in remote.items()
            if name not in _STATIC_STAGE_IDS and bool(spec.url)
        )
    )


SETUP_STAGES: tuple[SetupStage, ...] = (
    *_STATIC_STAGES,
    SetupStage(
        id="extras",
        title="Additional Models, Imagery & Evaluation Folds",
        description=(
            "All remaining hosted datasets: GreTa seq2seq lemmatizer, Linear A facsimile images, "
            "workbench web app, and evaluation folds."
        ),
        profiles=("all",),
        items=_resolve_extra_items(_REGISTRY_REMOTE),
        size_hint="~353 MB",
    ),
)


def setup_plan(
    profile: str = "all",
    *,
    exclude_nc: bool = False,
    root: Path | None = None,
) -> SetupPlan:
    """Compute a staged installation plan for ``profile`` without downloading anything.

    Parameters
    ----------
    profile:
        One of ``"core"``, ``"scholar"``, or ``"all"`` (case-insensitive).
    exclude_nc:
        When ``True``, exclude datasets whose license specifies NonCommercial or
        academic-only terms and record them in ``skipped_items`` with reason
        ``"non-commercial-excluded"``.
    root:
        Optional local store directory override (defaults to
        :func:`aegean.data.cache_dir`).
    """
    from . import data

    normalized = _normalize_profile(profile)
    store_root = data.cache_dir() if root is None else Path(root)
    remote = data._REMOTE

    stage_plans: list[SetupStagePlan] = []
    skipped_items: list[dict[str, str]] = []
    recorded_skipped: set[str] = set()
    total_installed_bytes = 0

    for stage in SETUP_STAGES:
        if normalized not in stage.profiles:
            continue

        if stage.id == "extras":
            stage_items = _resolve_extra_items(remote)
        else:
            stage_items = tuple(iid for iid in stage.items if iid in remote)

        installed_ids: list[str] = []
        missing_ids: list[str] = []
        skipped_ids: list[str] = []
        stage_bytes = 0

        for iid in stage_items:
            spec = remote[iid]
            if not spec.url:
                skipped_ids.append(iid)
                if iid not in recorded_skipped:
                    recorded_skipped.add(iid)
                    skipped_items.append(
                        {"id": iid, "reason": "byo-manual", "detail": spec.note}
                    )
                continue

            if exclude_nc and _is_noncommercial_license(spec.license):
                skipped_ids.append(iid)
                if iid not in recorded_skipped:
                    recorded_skipped.add(iid)
                    skipped_items.append(
                        {
                            "id": iid,
                            "reason": "non-commercial-excluded",
                            "detail": spec.license,
                        }
                    )
                continue

            if data.is_downloaded(spec, store_root):
                installed_ids.append(iid)
                stage_bytes += data.downloaded_bytes(spec, store_root)
            else:
                missing_ids.append(iid)

        total_installed_bytes += stage_bytes
        stage_plans.append(
            SetupStagePlan(
                id=stage.id,
                title=stage.title,
                description=stage.description,
                items=stage_items,
                installed_ids=tuple(installed_ids),
                missing_ids=tuple(missing_ids),
                skipped_ids=tuple(skipped_ids),
                installed_bytes=stage_bytes,
                size_hint=stage.size_hint,
            )
        )

    if normalized == "all":
        for name, spec in sorted(remote.items()):
            if not spec.url and name not in recorded_skipped:
                recorded_skipped.add(name)
                skipped_items.append(
                    {"id": name, "reason": "byo-manual", "detail": spec.note}
                )

    installed_count = sum(len(stage.installed_ids) for stage in stage_plans)
    missing_count = sum(len(stage.missing_ids) for stage in stage_plans)
    total_items = installed_count + missing_count

    return SetupPlan(
        profile=normalized,
        exclude_nc=bool(exclude_nc),
        store_path=str(store_root),
        stages=tuple(stage_plans),
        total_items=total_items,
        installed_count=installed_count,
        missing_count=missing_count,
        skipped_items=tuple(skipped_items),
        installed_bytes=total_installed_bytes,
    )


def run_setup(
    profile: str = "all",
    *,
    exclude_nc: bool = False,
    force: bool = False,
    dry_run: bool = False,
    progress: Callable[[str], None] | None = None,
    root: Path | None = None,
) -> SetupResult:
    """Execute the staged setup sequence for ``profile``.

    Parameters
    ----------
    profile:
        One of ``"core"``, ``"scholar"``, or ``"all"`` (case-insensitive).
    exclude_nc:
        When ``True``, skip datasets with NonCommercial or academic-only licenses.
    force:
        When ``True``, reinstall already-downloaded non-skipped items in each stage.
    dry_run:
        When ``True``, perform zero downloads and return the planned skipped items
        while optionally emitting a per-stage summary through ``progress``.
    progress:
        Optional callback receiving human-readable progress lines.
    root:
        Optional local store directory override.
    """
    plan = setup_plan(profile, exclude_nc=exclude_nc, root=root)
    total_stages = len(plan.stages)

    if dry_run:
        if progress is not None:
            for idx, stage in enumerate(plan.stages, start=1):
                active_count = len(stage.installed_ids) + len(stage.missing_ids)
                to_fetch = active_count if force else len(stage.missing_ids)
                progress(
                    f"[Stage {idx}/{total_stages}: {stage.title}] dry-run: "
                    f"{to_fetch} to download, {len(stage.installed_ids)} installed, "
                    f"{len(stage.skipped_ids)} skipped ({stage.size_hint})"
                )
        return SetupResult(
            profile=plan.profile,
            exclude_nc=plan.exclude_nc,
            dry_run=True,
            stages_completed=(),
            installed=(),
            already_installed=(),
            skipped=tuple(dict(entry) for entry in plan.skipped_items),
            failed=(),
            total_bytes_installed=0,
        )

    from . import data, library

    store_root = data.cache_dir() if root is None else Path(root)
    stages_completed: list[str] = []
    installed: list[InstallResult] = []
    already_installed: list[InstallResult] = []
    failed: list[InstallResult] = []

    for idx, stage in enumerate(plan.stages, start=1):
        skipped_set = set(stage.skipped_ids)
        if force:
            targets = [iid for iid in stage.items if iid not in skipped_set]
        else:
            for iid in stage.installed_ids:
                spec = data._REMOTE.get(iid)
                nbytes = data.downloaded_bytes(spec, store_root) if spec is not None else None
                already_installed.append(
                    InstallResult(
                        id=iid,
                        title=_dataset_title(iid),
                        kind="dataset",
                        status="already_installed",
                        bytes=nbytes,
                    )
                )
            targets = list(stage.missing_ids)

        if not targets:
            if progress is not None:
                if stage.installed_ids:
                    progress(
                        f"[Stage {idx}/{total_stages}: {stage.title}] "
                        f"already installed ({len(stage.installed_ids)} item(s))"
                    )
                else:
                    progress(
                        f"[Stage {idx}/{total_stages}: {stage.title}] "
                        f"skipped ({len(stage.skipped_ids)} item(s))"
                    )
            stages_completed.append(stage.id)
            continue

        if progress is not None:
            verb = "reinstalling" if force else "installing"
            progress(
                f"[Stage {idx}/{total_stages}: {stage.title}] "
                f"{verb} {len(targets)} item(s) ({stage.size_hint})..."
            )

        try:
            stage_results = library.install(
                targets,
                force=force,
                root=root,
                progress=progress,
            )
        except data.FetchAborted:
            raise
        except Exception as exc:
            stage_results = [
                InstallResult(
                    id=iid,
                    title=_dataset_title(iid),
                    kind="dataset",
                    status="failed",
                    error=str(exc),
                )
                for iid in targets
            ]

        stage_failed = False
        for res in stage_results:
            if res.status == "installed":
                installed.append(res)
            elif res.status == "already_installed":
                already_installed.append(res)
            elif res.status == "failed":
                failed.append(res)
                stage_failed = True
            else:
                already_installed.append(res)

        if not stage_failed:
            stages_completed.append(stage.id)

    total_bytes = sum(res.bytes or 0 for res in installed)
    return SetupResult(
        profile=plan.profile,
        exclude_nc=plan.exclude_nc,
        dry_run=False,
        stages_completed=tuple(stages_completed),
        installed=tuple(installed),
        already_installed=tuple(already_installed),
        skipped=tuple(dict(entry) for entry in plan.skipped_items),
        failed=tuple(failed),
        total_bytes_installed=total_bytes,
    )
