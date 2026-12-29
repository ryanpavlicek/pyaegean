"""Read the Ancient Greek Library v1 feed. Paths come from verified SHA-256 IDs only."""

from __future__ import annotations

import gzip
import hashlib
import io
import json
import os
import re
import tempfile
import time
import urllib.request
import zlib
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .data import DataNotAvailableError, FetchAborted, _cache_root_readonly, _urlopen_verified

_BASE = "https://ancientgreeklibrary.github.io/agl/v1/"
_FALLBACK = "https://raw.githubusercontent.com/ancientgreeklibrary/ancientgreeklibrary.github.io/main/agl/v1/"
_MAX = 128 * 1024**2
_TTL = 3600
Record = dict[str, Any]


def directory(root: Path | None) -> Path:
    return _cache_root_readonly(root) / "agl" / "v1"


def _sha(value: Any) -> str:
    if not isinstance(value, str) or not re.fullmatch("[0-9a-f]{64}", value):
        raise ValueError("Expected a Library release or object SHA-256 (64 lowercase hex digits)")
    return value


def object_name(sha: str, *, catalog: bool = False) -> str:
    return f"{'catalogs' if catalog else 'objects'}/{_sha(sha)[:2]}/{sha}.json.gz"


def _write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        try:
            stream.write(data)
        except BaseException:
            stream.close()
            temp.unlink(missing_ok=True)
            raise
    try:
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def _get(
    name: str,
    limit: int,
    abort: Callable[[], bool] | None = None,
    progress: Callable[[int, int], None] | None = None,
) -> bytes:
    for base in (_BASE, _FALLBACK):
        try:
            request = urllib.request.Request(base + name, headers={"User-Agent": "PyAegean/AGL-v1"})
            with _urlopen_verified(request, timeout=35) as response:
                if not response.geturl().startswith(base):
                    raise ValueError("Unexpected redirect from the Library")
                total = int(response.headers.get("Content-Length", -1))
                data = bytearray()
                while True:
                    if abort and abort():
                        raise FetchAborted("Library download canceled")
                    block = response.read(128 * 1024)
                    if not block:
                        return bytes(data)
                    data.extend(block)
                    if len(data) > limit:
                        raise ValueError("Library download exceeds size limit")
                    if progress:
                        progress(len(data), total)
        except OSError as exc:
            if base == _FALLBACK:
                raise DataNotAvailableError(f"Cannot download AGL {name}: {exc}") from exc
    raise AssertionError("missing Library source")


def _decode(blob: bytes, sha: str, size: int | None) -> bytes:
    limit = size if size is not None else _MAX
    if not 0 < limit <= _MAX:
        raise ValueError("Invalid Library object size")
    if blob.startswith(b"\x1f\x8b"):
        with gzip.GzipFile(fileobj=io.BytesIO(blob)) as stream:
            blob = stream.read(limit + 1)
    if len(blob) > limit or (size is not None and len(blob) != size):
        raise ValueError("Library object size mismatch")
    if hashlib.sha256(blob).hexdigest() != sha:
        raise ValueError("Library SHA-256 mismatch")
    return blob


def load(
    sha: str,
    size: int | None,
    *,
    root: Path | None,
    offline: bool,
    catalog: bool = False,
    force: bool = False,
    abort: Callable[[], bool] | None = None,
    progress: Callable[[int, int], None] | None = None,
) -> Any:
    name = object_name(sha, catalog=catalog)
    path = directory(root) / name
    if not force or offline:
        try:
            if path.stat().st_size > _MAX:
                raise ValueError("Oversized cache entry")
            return json.loads(_decode(path.read_bytes(), sha, size))
        except (OSError, EOFError, ValueError, zlib.error) as exc:
            if offline:
                raise DataNotAvailableError(
                    f"AGL offline cache missing or corrupt: {name} ({exc})"
                ) from exc
    try:
        data = _get(name, _MAX, abort, progress)
        raw = _decode(data, sha, size)
        result = json.loads(raw)
    except (OSError, EOFError, ValueError, zlib.error) as exc:
        raise DataNotAvailableError(f"Cannot verify AGL {name}: {exc}") from exc
    _write(path, data if data.startswith(b"\x1f\x8b") else gzip.compress(raw, mtime=0))
    return result


def _pointer(raw: bytes) -> tuple[str, int]:
    value = json.loads(raw)
    if not isinstance(value, dict) or value.get("schema") != 1:
        raise ValueError("Unsupported Library feed schema")
    size = value.get("size")
    if not isinstance(size, int) or not 0 < size <= _MAX:
        raise ValueError("Invalid Library catalog size")
    return _sha(value.get("release")), size


def _catalog(value: Any) -> dict[str, Record]:
    if (
        not isinstance(value, dict)
        or value.get("schema") != 1
        or not isinstance(value.get("works"), dict)
    ):
        raise ValueError("Unsupported Library catalog")
    works: dict[str, Record] = value["works"]
    if not works:
        raise ValueError("Empty Library catalog")
    for key, work in works.items():
        if not isinstance(work, dict) or not key or work.get("id") != key:
            raise ValueError("Invalid Library identity")
        for field in ("work_id", "collection", "title", "author", "license", "url", "credit"):
            if not isinstance(work.get(field), str):
                raise ValueError(f"Invalid Library metadata: {key}/{field}")
        primary = work.get("primary")
        versions = work.get("translations")
        if not isinstance(versions, dict) or not isinstance(work.get("greek"), dict):
            raise ValueError(f"Missing Library assets for {key}")
        if not isinstance(primary, str) or (
            primary and versions.get(primary, {}).get("kind") != "human"
        ):
            raise ValueError(f"Invalid primary translation for {key}")
        for name, item in versions.items():
            if not name or not isinstance(item, dict) or (name != "ai" and not item.get("license")):
                raise ValueError(f"Invalid translation credit for {key}/{name}")
            if item.get("kind") != ("ai" if name == "ai" else "human"):
                raise ValueError(f"Invalid translation type for {key}/{name}")
        for item in (work["greek"], *versions.values()):
            _sha(item.get("sha256"))
            if not 0 < item.get("size", 0) <= _MAX or not 0 < item.get("count", 0):
                raise ValueError(f"Invalid asset size for {key}")
    return works


def snapshot(
    *, release: str | None, offline: bool, root: Path | None, refresh: bool = False
) -> tuple[str, dict[str, Record]]:
    """Pin explicitly or update latest atomically after validating the whole index."""
    pointer = directory(root) / "latest.json"
    size: int | None = None
    update = False
    if release is not None:
        _sha(release)
    else:
        try:
            release, size = _pointer(pointer.read_bytes())
            age = time.time() - pointer.stat().st_mtime
            update = not offline and (refresh or not 0 <= age < _TTL)
        except (OSError, ValueError) as exc:
            if offline:
                raise DataNotAvailableError(
                    "No valid local AGL catalog. Run aegean.agl.refresh() online."
                ) from exc
            update = True
        if update:
            raw = _get("latest.json", 8192)
            try:
                release, size = _pointer(raw)
            except ValueError as exc:
                raise DataNotAvailableError(f"Invalid AGL release pointer: {exc}") from exc
    assert release is not None
    try:
        works = _catalog(load(release, size, root=root, offline=offline, catalog=True))
    except (TypeError, ValueError, AttributeError) as exc:
        raise DataNotAvailableError(f"Invalid AGL catalog: {exc}") from exc
    if update:
        _write(pointer, raw)
    return release, works
