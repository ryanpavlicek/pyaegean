#!/usr/bin/env python3
"""Gazetteer-integrity check: every Pleiades-linked find-site sits near its Pleiades point.

The bundled geo gazetteer (``src/aegean/data/bundled/geo/site_coordinates.json``) hand-maintains a
coordinate for each Aegean find-site and, where the site aligns to a Pleiades place, its stable id.
A wrong coordinate (a transposed digit, a homonymous site, a copy-paste from the wrong place) silently
mislocates *where Aegean writing was physically found* on any map drawn from the gazetteer. This script
fetches each linked site's Pleiades representative point and fails when the stored coordinate has
drifted too far from it: the data analogue of the project's "correctness test, not a smoke test" rule.

It catches the class of bug found by hand in the past (Kardamoutsa was ~23 km off; Kythera, Pylos,
Zominthos, Skoteino and a mislinked Pyrgos each 8-39 km off). Sites with no Pleiades id (peak
sanctuaries, caves, the generic catch-alls) are honest nulls and are skipped, not failed.

The default run is **network**: it fetches each linked site's live Pleiades point and validates
every linked row, so newly-added rows (e.g. the Greek-epigraphy find-places) are covered
automatically. ``--offline`` instead validates the stored coordinates against the pinned points in
``scripts/gazetteer_pins.json`` (the reprPoints recorded when those rows were verified), with the
same >6 km rule and no network — this is what CI/tests run per-commit, while the network run stays
the weekly job. A linked site with no pin is reported (network-only), not failed.

Network + repo-only (never shipped in the wheel); run on demand or weekly by ``.github/workflows/assets.yml``.
Distance agreement cannot establish archaeological identity: inspect the place's
description, period, and references separately. Pylos' old point and identifier
agreed while referring to Classical Koryphasion instead of the Mycenaean palace.

    python scripts/check_gazetteer.py                  # validate every Pleiades-linked site (network)
    python scripts/check_gazetteer.py --fail-km 6 --warn-km 3
    python scripts/check_gazetteer.py --offline        # validate against pinned points, no network
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from aegean.data import _urlopen_verified
from aegean.geo import SiteCoord, site_coordinates

_UA = "pyaegean-gazetteer-check (+https://github.com/ryanpavlicek/pyaegean)"
_TIMEOUT = 60
_RETRIES = 3
_RETRY_BACKOFF_S = 1.0
_RETRYABLE_HTTP = frozenset({429, 500, 502, 503, 504})
_PINS = Path(__file__).resolve().parent / "gazetteer_pins.json"


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in km between two WGS84 points."""
    r = 6371.0088
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = math.radians(lat2 - lat1), math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def _pleiades_reprpoint(
    pid: int,
    *,
    retries: int = _RETRIES,
    backoff: float = _RETRY_BACKOFF_S,
) -> tuple[float, float, str]:
    """``(lat, lon, title)`` for a Pleiades place id, via its public JSON endpoint.

    Uses ``aegean.data._urlopen_verified`` with basic retry for transient network /
    5xx / 429 failures. Pleiades ``reprPoint`` is GeoJSON order ``[lon, lat]``."""
    url = f"https://pleiades.stoa.org/places/{pid}/json"
    req = urllib.request.Request(url, headers={"User-Agent": _UA})
    last_exc: Exception | None = None
    attempts = max(1, retries)
    for attempt in range(attempts):
        try:
            with _urlopen_verified(req, timeout=_TIMEOUT) as r:
                data = json.loads(r.read())
            break
        except urllib.error.HTTPError as exc:
            last_exc = exc
            if exc.code not in _RETRYABLE_HTTP or attempt + 1 >= attempts:
                raise
            if backoff > 0:
                time.sleep(backoff * (attempt + 1))
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_exc = exc
            if attempt + 1 >= attempts:
                raise
            if backoff > 0:
                time.sleep(backoff * (attempt + 1))
    else:  # pragma: no cover - defensive
        assert last_exc is not None
        raise last_exc
    rp = data.get("reprPoint")
    if not rp or len(rp) < 2:
        raise ValueError("place has no reprPoint")
    return float(rp[1]), float(rp[0]), str(data.get("title", ""))


def _load_pins() -> dict[int, tuple[float, float]]:
    """Pinned ``Pleiades id -> (lat, lon)`` reprPoints from ``scripts/gazetteer_pins.json``."""
    data = json.loads(_PINS.read_text(encoding="utf-8"))
    return {int(pid): (float(lat), float(lon)) for pid, (lat, lon) in data["points"].items()}


def _run_offline(linked: list[tuple[str, SiteCoord]], fail_km: float, warn_km: float) -> int:
    """Validate stored coords against the pinned reprPoints (no network). Returns exit code."""
    pins = _load_pins()
    print(f"== offline: validating {len(linked)} Pleiades-linked find-sites against "
          f"{len(pins)} pinned points (fail > {fail_km} km) ==")
    failures = 0
    unpinned: list[str] = []
    for name, sc in linked:
        pin = pins.get(int(sc.pleiades))  # type: ignore[arg-type]
        if pin is None:
            print(f"  [skip] {name:34} Pleiades {sc.pleiades}: no pin (network-only)")
            unpinned.append(f"{name} ({sc.pleiades})")
            continue
        km = _haversine_km(sc.lat, sc.lon, pin[0], pin[1])
        tag = "FAIL" if km > fail_km else ("warn" if km > warn_km else "OK ")
        print(f"  [{tag}] {name:34} {km:6.2f} km  (Pleiades {sc.pleiades})")
        failures += km > fail_km
    if unpinned:
        preview = ", ".join(unpinned[:10])
        suffix = f", ... (+{len(unpinned) - 10} more)" if len(unpinned) > 10 else ""
        print(
            f"\nWARNING: {len(unpinned)} Pleiades-linked find-site(s) have no offline pin "
            f"and were skipped: {preview}{suffix}"
        )
    if failures:
        print(f"\n{failures} pinned site(s) off by more than {fail_km} km — fix the coordinate or the pin")
        return 1
    print(f"\nOK  every pinned find-site is within {fail_km} km of its pin "
          f"({len(unpinned)} network-only site(s) skipped offline)")
    return 0


def _run_online(
    linked: list[tuple[str, SiteCoord]],
    fail_km: float,
    warn_km: float,
    skipped: int,
) -> int:
    """Validate stored coords against live Pleiades points, deduplicating shared Pleiades IDs."""
    print(f"== validating {len(linked)} Pleiades-linked find-sites "
          f"(fail > {fail_km} km; {skipped} unmapped sites skipped) ==")

    coord_failures = 0
    fetch_errors = 0
    cache: dict[int, tuple[float, float, str] | Exception] = {}

    for name, sc in linked:
        pid = int(sc.pleiades)  # type: ignore[arg-type]
        cached = cache.get(pid)
        if cached is None:
            try:
                cached = _pleiades_reprpoint(pid)
            except Exception as exc:  # pragma: no cover - network
                cached = exc
            cache[pid] = cached
        if isinstance(cached, Exception):
            print(f"  [ERR ] {name:22} Pleiades {pid}: cannot fetch ({type(cached).__name__})")
            fetch_errors += 1
            continue
        plat, plon, title = cached
        km = _haversine_km(sc.lat, sc.lon, plat, plon)
        tag = "FAIL" if km > fail_km else ("warn" if km > warn_km else "OK ")
        print(f"  [{tag}] {name:22} {km:6.2f} km  (Pleiades {pid} '{title}')")
        coord_failures += km > fail_km

    if coord_failures or fetch_errors:
        parts: list[str] = []
        if coord_failures:
            parts.append(f"{coord_failures} coordinate failure(s) > {fail_km} km")
        if fetch_errors:
            parts.append(f"{fetch_errors} network/fetch error(s)")
        print("\nFAIL  " + "; ".join(parts))
        return 1
    print(f"\nOK  every linked find-site is within {fail_km} km of its Pleiades point")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--fail-km", type=float, default=6.0,
                    help="fail a site whose stored coord is more than this far from its Pleiades point")
    ap.add_argument("--warn-km", type=float, default=3.0,
                    help="flag (but don't fail) a site beyond this distance — e.g. a parent-place link")
    ap.add_argument("--offline", action="store_true",
                    help="validate against scripts/gazetteer_pins.json instead of the live Pleiades API")
    args = ap.parse_args()

    coords = site_coordinates()
    linked = sorted((name, sc) for name, sc in coords.items() if sc.pleiades)
    skipped = sum(1 for sc in coords.values() if not sc.pleiades)

    if args.offline:
        return _run_offline(linked, args.fail_km, args.warn_km)
    return _run_online(linked, args.fail_km, args.warn_km, skipped)


if __name__ == "__main__":
    sys.exit(main())
