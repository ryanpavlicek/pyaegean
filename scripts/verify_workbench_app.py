"""Fetch the pinned application through the normal installer and verify edition parity."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from aegean.data import available_versions, fetch, load_bundled_json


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
    from aegean.io.workbench import from_workbench_export, to_workbench

    api = root / "api/v1"
    full = read(api / "corpus.json")
    index = read(api / "index.json")
    if index["schemaVersion"] != 1 or len(index["files"]) != manifest["inscriptionCount"]:
        raise ValueError("API index disagrees with the corpus")
    if full["signs"] != read(root / "corpus/signs.json"):
        raise ValueError("Exported signs differ")
    states = {"unchecked": 0, "balanced": 0, "discrepancy": 0, "absent": 0}
    for row in full["inscriptions"]:
        if read(api / "inscriptions" / index["files"][row["id"]]) != row:
            raise ValueError("Individual API record differs for " + row["id"])
        balance = row["derived"].get("balance")
        if balance is None:
            states["absent"] += 1
            continue
        n = balance["totalsChecked"]
        expected = "unchecked" if n == 0 else ("balanced" if balance["allBalance"] else "discrepancy")
        if n != len(balance["checks"]) or balance["status"] != expected:
            raise ValueError("Accounting state differs for " + row["id"])
        states[expected] += 1
    exported = to_workbench(from_workbench_export(api / "corpus.json", script_id="lineara"))
    if [{k: row[k] for k in fields} for row in exported] != raw:
        raise ValueError("The Workbench round trip changed source fields")
    print("Verified API exports and accounting states", states)
    entry = (root / "index.html").read_text(encoding="utf-8")
    if "./assets/" not in entry or not (root / "sw.js").is_file():
        raise ValueError("Expected a relative-path production build and offline worker")
    version = available_versions("workbench-app")[0]["version"].removeprefix("v")
    if f'"{version}-' not in (root / "sw.js").read_text(encoding="utf-8"):
        raise ValueError("Installed service worker and pinned app version differ")
    print("Verified the installed Workbench app, both controls and",
          manifest["inscriptionCount"], "Linear A records", manifest["paritySha256"])


if __name__ == "__main__":
    main()
