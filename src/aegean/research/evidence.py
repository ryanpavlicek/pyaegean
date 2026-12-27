"""A lossless, local SQLite index for archaeological evidence and reading proposals."""

from __future__ import annotations

import json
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


def annotate(db: sqlite3.Connection, edition: str, rows: Iterable[dict[str, Any]]) -> None:
    """Import reviewed occurrence proposals. Never overwrite an existing attribution."""
    db.execute("PRAGMA foreign_keys = ON")
    with db:
        for p in rows:
            if not p["source"].strip() or not p["reading"].strip():
                raise ValueError("Reading and source required")
            rect = p.get("rect")
            if rect is not None:
                x, y, w, h = rect
                if not (0 <= x < x + w <= 1 and 0 <= y < y + h <= 1):
                    raise ValueError("Expected normalized x,y,width,height")
            db.execute("INSERT INTO proposal VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                       (edition, p["id"], p["line"], p["token"], p["position"], p["source"],
                        p["reading"], p.get("variant"), p.get("probability"),
                        p.get("image"), json.dumps(rect), p.get("notes")))


def link(db: sqlite3.Connection, edition: str, a: str, b: str, kind: str, source: str) -> None:
    """Assert a cited join, duplicate, parallel, fragment or account relationship."""
    if not source.strip() or a == b or kind not in {"join", "fragment", "parallel", "account", "duplicate"}:
        raise ValueError("Two different records, a supported relation and citation required")
    db.execute("PRAGMA foreign_keys = ON")
    with db:
        db.execute("INSERT INTO relation VALUES (?,?,?,?,?)", (edition, a, b, kind, source))
