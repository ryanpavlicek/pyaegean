"""A lossless, local SQLite index for archaeological evidence and reading proposals."""

from __future__ import annotations

import json
import math
import sqlite3
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from ..data import load_bundled_json

SCHEMA = """
PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS edition (id TEXT PRIMARY KEY, provenance TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS record (
 edition TEXT REFERENCES edition, id TEXT, object_id TEXT, face TEXT, site TEXT,
 support TEXT, hand TEXT, period TEXT, findspot TEXT, original TEXT NOT NULL,
 PRIMARY KEY(edition,id));
CREATE INDEX IF NOT EXISTS by_object ON record(edition,object_id);
CREATE TABLE IF NOT EXISTS occurrence (
 edition TEXT, record_id TEXT, line INTEGER, token INTEGER, position INTEGER, label TEXT,
 state TEXT, PRIMARY KEY(edition,record_id,line,token,position),
 FOREIGN KEY(edition,record_id) REFERENCES record(edition,id));
CREATE INDEX IF NOT EXISTS by_sign ON occurrence(edition,label);
CREATE TABLE IF NOT EXISTS proposal (
 edition TEXT, record_id TEXT, line INTEGER, token INTEGER, position INTEGER, source TEXT,
 reading TEXT, variant TEXT, probability REAL CHECK(probability BETWEEN 0 AND 1),
 image TEXT, rectangle TEXT, notes TEXT, PRIMARY KEY(edition,record_id,line,token,position,source,reading),
 FOREIGN KEY(edition,record_id,line,token,position)
 REFERENCES occurrence(edition,record_id,line,token,position));
CREATE TABLE IF NOT EXISTS visual_evidence (
 edition TEXT, record_id TEXT, line INTEGER, token INTEGER, position INTEGER, source TEXT,
 reading TEXT, features TEXT NOT NULL, light TEXT,
 PRIMARY KEY(edition,record_id,line,token,position,source,reading),
 FOREIGN KEY(edition,record_id,line,token,position,source,reading)
 REFERENCES proposal(edition,record_id,line,token,position,source,reading));
CREATE TABLE IF NOT EXISTS adjudication (
 edition TEXT REFERENCES edition, batch TEXT, evidence TEXT NOT NULL,
 PRIMARY KEY(edition,batch));
CREATE TABLE IF NOT EXISTS relation (
 edition TEXT, a TEXT, b TEXT, kind TEXT, source TEXT NOT NULL,
 PRIMARY KEY(edition,a,b,kind,source),
 FOREIGN KEY(edition,a) REFERENCES record(edition,id),
 FOREIGN KEY(edition,b) REFERENCES record(edition,id));
"""


def index_evidence(path: str | Path, rows: Iterable[dict[str, Any]] | None = None, *,
                   edition: str | None = None, metadata: dict[str, Any] | None = None,
                   objects: dict[str, str] | None = None) -> sqlite3.Connection:
    """Index a new edition atomically. Coordinates start at one. Existing editions are immutable."""
    if rows is None:
        rows = load_bundled_json("lineara", "inscriptions.json")
        metadata = load_bundled_json("lineara", "evidence.json")
        assert metadata is not None
        objects = metadata["object"]
        edition = "lineara-" + str(load_bundled_json("lineara", "manifest.json")["paritySha256"])
    if not edition or not edition.strip():
        raise ValueError("Supply a unique edition for imported records")
    db = sqlite3.connect(path)
    try:
        db.executescript(SCHEMA)
        with db:
            db.execute("INSERT INTO edition VALUES(?,?)", (edition, json.dumps(metadata or {})))
            for r in rows:
                key = r["id"]
                obj = (objects or {}).get(key, key)
                face = key[len(obj):] if key.startswith(obj) else ""
                db.execute("INSERT INTO record VALUES(?,?,?,?,?,?,?,?,?,?)",
                           (edition, key, obj, face, r.get("site"), r.get("support"),
                            r.get("scribe"), r.get("context"), r.get("findspot"),
                            json.dumps(r, ensure_ascii=False)))
                for i, line in enumerate(r.get("lines") or [r.get("words", [])], 1):
                    for j, word in enumerate(line, 1):
                        for k, label in enumerate(word.split("-") if word != "-" else [word], 1):
                            state = ("lost" if "\U0001076b" in label else
                                     "uncertain" if any(x in label for x in "[]?≈") else
                                     "numbered" if label.startswith("*") else "transcribed")
                            db.execute("INSERT INTO occurrence VALUES(?,?,?,?,?,?,?)",
                                       (edition, key, i, j, k, label, state))
    except BaseException:
        db.close()
        raise
    return db


def annotate(db: sqlite3.Connection, edition: str, rows: Iterable[dict[str, Any]], *,
             audit: dict[str, Any] | None = None) -> None:
    """Import reviewed occurrence proposals. Never overwrite an existing attribution."""
    db.execute("PRAGMA foreign_keys = ON")
    with db:
        if audit is not None:
            rows = list(rows)
            if audit.get("edition") != edition or rows != audit.get("proposals"):
                raise ValueError("Adjudication belongs to a different edition or proposal set")
            metrics = agreement(audit)
            db.execute("INSERT INTO adjudication VALUES(?,?,?)",
                       (edition, audit["batch"], json.dumps(dict(audit, verified=metrics), allow_nan=False)))
        for p in rows:
            if not p["source"].strip() or not p["reading"].strip():
                raise ValueError("Reading and source required")
            if any(type(p[key]) is not int or p[key] < 1 for key in ("line", "token", "position")):
                raise ValueError("Expected one-based integer coordinates")
            features, light = p.get("features", []), p.get("light")
            if not isinstance(features, list) or len(features) not in (0, 72) or any(
                type(x) not in (int, float) or not 0 <= x <= 1 for x in features
            ):
                raise ValueError("Invalid sign descriptor")
            if light is not None and (
                not isinstance(light, list) or len(light) != 2 or
                any(type(x) not in (int, float) for x in light) or
                not (0 <= light[0] <= 360 and 0 <= light[1] <= 90)
            ):
                raise ValueError("Invalid lighting coordinates")
            prob = p.get("probability")
            if prob is not None and (type(prob) not in (int, float) or not math.isfinite(prob)):
                raise ValueError("Expected a finite probability")
            rect = p.get("rect")
            if rect is not None:
                x, y, w, h = rect
                if not (0 <= x < x + w <= 1 and 0 <= y < y + h <= 1):
                    raise ValueError("Expected normalized x,y,width,height")
            db.execute("INSERT INTO proposal VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                       (edition, p["id"], p["line"], p["token"], p["position"], p["source"],
                        p["reading"], p.get("variant"), p.get("probability"),
                        p.get("image"), json.dumps(rect), p.get("notes")))
            if features or light is not None:
                db.execute("INSERT INTO visual_evidence VALUES(?,?,?,?,?,?,?,?,?)",
                           (edition, p["id"], p["line"], p["token"], p["position"], p["source"],
                            p["reading"], json.dumps(features), json.dumps(light)))


def link(db: sqlite3.Connection, edition: str, a: str, b: str, kind: str, source: str) -> None:
    """Assert a cited join, duplicate, parallel, fragment or account relationship."""
    if not source.strip() or a == b or kind not in {"join", "fragment", "parallel", "account", "duplicate"}:
        raise ValueError("Two different records, a supported relation and citation required")
    db.execute("PRAGMA foreign_keys = ON")
    with db:
        db.execute("INSERT INTO relation VALUES (?,?,?,?,?)", (edition, a, b, kind, source))


def context_paths(db: sqlite3.Connection, edition: str, form: str) -> list[dict[str, Any]]:
    """Return line-level paths with object and archaeological provenance for one exact token."""
    if not form.strip():
        raise ValueError("Expected a form")
    paths = []
    cursor = db.execute(
        "SELECT id,object_id,site,support,hand,period,findspot,original "
        "FROM record WHERE edition=? ORDER BY id", (edition,)
    )
    for key, obj, site, support, hand, period, findspot, original in cursor:
        row = json.loads(original)
        for number, tokens in enumerate(row.get("lines") or [row.get("words", [])], 1):
            if form in tokens:
                paths.append(dict(object=obj, id=key, line=number, site=site, support=support,
                                  hand=hand, period=period, findspot=findspot, tokens=tokens))
    return paths


def agreement(pack: dict[str, Any]) -> dict[str, Any]:
    """Recompute exact-label agreement and verify the chain from crop to proposal."""
    a, b = pack["reviews"]
    judge = pack["adjudicator"].strip()
    identities = {s.strip().casefold() for s in (a["reviewer"], b["reviewer"], judge)}
    if "" in identities or len(identities) != 3 or not pack["batch"]:
        raise ValueError("Two reviewers and a separate adjudicator required")
    codes = set(pack["decisions"])
    coords = {x["code"]: x for x in pack["coordinates"]}
    if not codes or codes != set(coords) or len(codes) != len(pack["coordinates"]):
        raise ValueError("Invalid crop coordinates")
    votes = []
    for report in (a, b):
        labels = {r["code"]: r["reading"].strip() for r in report["answers"]}
        if (report["batch"] != pack["batch"] or set(labels) != codes or
                len(report["answers"]) != len(codes) or not all(labels.values())):
            raise ValueError("Incomplete or mismatched report")
        votes.append(labels)
    accepted = {k for k, v in pack["decisions"].items() if v["reading"].strip() != "?"}
    for row in pack["proposals"]:
        key = row["code"]
        decision = pack["decisions"][key]
        if (key not in accepted or row["source"] != judge or
                row["reading"] != decision["reading"].strip() or
                row["probability"] != decision["confidence"] or
                row["notes"] != decision["reason"].strip() or
                any(row[field] != coords[key][field] for field in ("id", "line", "token", "position"))):
            raise ValueError("Proposal differs from adjudicated decision")
        accepted.remove(key)
    if accepted:
        raise ValueError("Missing accepted readings")
    pairs = [(votes[0][k], votes[1][k]) for k in codes if "?" not in (votes[0][k], votes[1][k])]
    n = len(pairs)
    hits = sum(x == y for x, y in pairs)
    chance = sum(x == y for x, _ in pairs for _, y in pairs)
    return dict(matches=hits, eligible=n, abstained=len(codes)-n,
                kappa=(n*hits-chance)/(n*n-chance) if n*n > chance else None)
