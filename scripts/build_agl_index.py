"""Refresh the small offline discovery list. No readings or translations enter the wheel."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from aegean import agl
from aegean.scripts.greek._collections import collection_works

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, help="Local PyAegean store with a validated catalog")
    args = parser.parse_args()
    current = agl.refresh() if args.root is None else None
    works = agl.catalog(root=args.root, release=current, offline=True)
    existing = {entry["work_id"] for entry in collection_works()}
    keys = ("id", "work_id", "author", "title", "license", "collection")
    # Overlaps stay discoverable through the existing offline OGC index.
    rows = [
        {key: w[key] for key in keys} for w in works.values() if w.get("source_key") not in existing
    ]
    target = Path(agl.__file__).parent / "data/bundled/greek/agl_discovery.json"
    target.write_text(
        "[\n" + ",\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + "\n]\n",
        encoding="utf-8",
    )
    print(f"{len(rows)} discovery records, {len(works) - len(rows)} native collection matches")
