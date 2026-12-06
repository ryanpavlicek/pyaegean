#!/usr/bin/env python3
"""Build reproducible, SHA-256-verifiable prebuilt Greek lexicon indexes.

Builds gzipped lemma→entry indexes directly from pinned public-domain / permissive
upstream commits (Thayer 1889 CC0, Bétant 1843–1847 MIT, Mather & Hewitt 1910 MIT)
into an output directory, emitting a JSON checksum manifest.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from aegean.greek import scaife_lex, thayer  # noqa: E402


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def build_all(out_dir: Path, names: list[str]) -> dict[str, dict[str, object]]:
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest: dict[str, dict[str, object]] = {}
    with tempfile.TemporaryDirectory(prefix="pyaegean-lexica-build-") as td:
        old_cache = os.environ.get("PYAEGEAN_CACHE")
        os.environ["PYAEGEAN_CACHE"] = td
        try:
            for name in names:
                if name == "thayer":
                    built = thayer.build_index(force=True)
                    out_name = "thayer-index.json.gz"
                elif name in ("betant", "mather", "middle-liddell", "cunliffe"):
                    built = scaife_lex.build_index(name, force=True)
                    out_name = f"{name}-index.json.gz"
                else:
                    raise SystemExit(f"Unsupported lexicon name: {name!r}")
                dst = out_dir / out_name
                dst.write_bytes(built.read_bytes())
                data = json.loads(gzip.open(dst, "rt", encoding="utf-8").read())
                sha = _sha256(dst)
                size = dst.stat().st_size
                manifest[out_name] = {
                    "lexicon": name,
                    "entries": len(data),
                    "bytes": size,
                    "sha256": sha,
                }
                print(
                    f"OK {out_name:24s} entries={len(data):6d} bytes={size:9d} sha256={sha}",
                    flush=True,
                )
        finally:
            if old_cache is None:
                os.environ.pop("PYAEGEAN_CACHE", None)
            else:
                os.environ["PYAEGEAN_CACHE"] = old_cache
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description="Build prebuilt Greek lexicon indexes.")
    parser.add_argument(
        "--out",
        type=Path,
        default=Path("dist-lexica"),
        help="Output directory for built .json.gz indexes",
    )
    parser.add_argument(
        "--lexica",
        nargs="+",
        default=["thayer", "betant", "mather"],
        help="Lexicon IDs to build (default: thayer betant mather)",
    )
    args = parser.parse_args()
    build_all(args.out, list(args.lexica))


if __name__ == "__main__":
    main()
