"""Fetch the pinned application through the normal installer and verify edition parity."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from aegean.data import fetch, load_bundled_json


def read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def main() -> None:
    root = fetch("workbench-app")
    manifest = read(root / "corpus/manifest.json")
    if manifest != load_bundled_json("lineara", "manifest.json"):
        raise ValueError("Workbench and wheel manifests differ")
    fields = manifest["parityFields"]
    for rows in [read(root / "corpus/inscriptions.json"),
                 load_bundled_json("lineara", "inscriptions.json")]:
        raw = [{k: r[k] for k in fields} for r in rows]
        data = json.dumps(raw, ensure_ascii=False, separators=(",", ":")).encode()
        if hashlib.sha256(data).hexdigest() != manifest["paritySha256"]:
            raise ValueError("Incorrect Linear A data")
    for script in ("linearb", "cypriot"):
        control = read(root / "controls" / (script + ".json"))
        if control["lexicon"] != load_bundled_json(script, "lexicon.json"):
            raise ValueError("Control lexicon differs for " + script)
        if control["sounds"] != load_bundled_json(script, "phonetic_map.json"):
            raise ValueError("Control readings differ for " + script)
    entry = (root / "index.html").read_text(encoding="utf-8")
    if "./assets/" not in entry or not (root / "sw.js").is_file():
        raise ValueError("Expected a relative-path production build and offline worker")
    print("Verified the installed Workbench app, both controls and",
          manifest["inscriptionCount"], "Linear A records", manifest["paritySha256"])


if __name__ == "__main__":
    main()
