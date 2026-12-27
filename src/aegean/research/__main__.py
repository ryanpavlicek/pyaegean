"""Run a reproducible study or save the linked evidence database locally."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from ..data import load_bundled_json
from . import annotate, benchmark, control, index_evidence, operators, paradigms, screen, unpaired


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--database", type=Path, help="New local SQLite evidence file")
    p.add_argument("--review", type=Path, help="Workbench evidence JSON to add to this new edition")
    p.add_argument("--seed", type=int, default=271828)
    p.add_argument("--out", type=Path)
    args = p.parse_args()
    if args.review and not args.database:
        p.error("--review requires --database")
    manifest = load_bundled_json("lineara", "manifest.json")
    edition = "lineara-" + manifest["paritySha256"]
    proposals: list[dict[str, Any]] = []
    audit = None
    if args.review:
        pack = json.loads(args.review.read_text(encoding="utf-8"))
        if pack["edition"] != edition:
            p.error("Review belongs to another edition")
        proposals = pack["proposals"]
        if "reviews" in pack:
            audit = pack
    if args.out and (args.out.exists() or args.out == args.database):
        p.error("Use a new output path distinct from the database")
    if args.database:
        if args.database.exists():
            p.error("Use a new database path")
        db = index_evidence(args.database)
        try:
            annotate(db, edition, proposals, audit=audit)
        finally:
            db.close()
    rows = [dict(r) for r in load_bundled_json("lineara", "inscriptions.json")]
    objects = load_bundled_json("lineara", "evidence.json")["object"]
    for r in rows:
        r["object"] = objects.get(r["id"], r["id"])
    checks = screen(rows)
    result = dict(method="evidence-2", edition=edition, seed=args.seed,
                  records=len(rows), units=len({r["object"] for r in rows}),
                  predictions=[benchmark(rows, group=g, seed=args.seed)
                               for g in ("object", "site", "scribe", "formula")],
                  checks=len(checks), operators=operators(checks),
                  balances=[c for c in checks if c["agrees"]],
                  suffixes=paradigms(rows), prefixes=paradigms(rows, prefix=True),
                  unpaired=[unpaired(s, seed=args.seed, disjoint=d)
                            for s in ("linearb", "cypriot") for d in (False, True)],
                  controls=[control(s, seed=args.seed, shuffle=shuffle)
                            for s in ("linearb", "cypriot") for shuffle in (False, True)])
    payload = json.dumps(result, ensure_ascii=False, sort_keys=True, indent=2)
    if args.out:
        with args.out.open("x", encoding="utf-8") as f:
            f.write(payload + "\n")
    else:
        print(payload)


if __name__ == "__main__":
    main()
