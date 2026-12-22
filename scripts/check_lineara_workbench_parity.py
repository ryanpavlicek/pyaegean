"""Paired Linear A corpus parity verification between pyaegean and linearaworkbench.

Compares ``src/aegean/data/bundled/lineara/`` against a paired checkout of
``linearaworkbench/public/corpus/`` (plus optional built ``dist/api/v1/corpus.json``
round-trip through Python):

1. Both ``manifest.json`` files (``sourceRepo``, ``sourceCommit``, ``inscriptionCount``,
   ``signCount``, ``parityFields``, and ``paritySha256``).
2. Independent recomputation of the canonical ``parityFields`` projection and SHA-256
   digest over both ``inscriptions.json`` files, followed by record-by-record and
   field-by-field comparison reporting the first mismatching record ID and field even
   when a diverged copy updated its own local manifest.
3. Shared sign comparison by label across both ``signs.json`` files, excluding
   pyaegean's Unicode-only (``source == "ucd"``) sign entries and reporting the first
   mismatching sign label and field.
4. Optional round-trip verification of ``dist/api/v1/corpus.json`` through
   ``aegean.io.workbench.from_workbench_export`` against ``aegean.load("lineara")``.

Usage:
  python scripts/check_lineara_workbench_parity.py
  python scripts/check_lineara_workbench_parity.py --workbench-dir ../linearaworkbench/public/corpus
  python scripts/check_lineara_workbench_parity.py --require-dist --json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import sys
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parents[1]
DEFAULT_PYAEGEAN_DIR = ROOT / "src" / "aegean" / "data" / "bundled" / "lineara"
DEFAULT_WORKBENCH_DIR = ROOT.parent / "linearaworkbench" / "public" / "corpus"

BASELINE_INSCRIPTION_COUNT = 1721
BASELINE_PARITY_FIELD_COUNT = 12
BASELINE_SHARED_SIGN_COUNT = 97
BASELINE_PYTHON_ONLY_UCD_SIGN_COUNT = 245
BASELINE_PARITY_SHA256 = "02285c9b8201faa639c5c7283a80b4a4cac67b6597e956e73a31c4e28e6da0cb"

_MANIFEST_KEYS = (
    "sourceRepo",
    "sourceCommit",
    "inscriptionCount",
    "signCount",
    "parityFields",
    "paritySha256",
)
_SHARED_SIGN_FIELDS = (
    "label",
    "glyph",
    "codepoint",
    "phonetic",
    "sharedWithLinearB",
    "linearAOnly",
    "total",
    "confidence",
    "altGlyphs",
)


class ParityMismatchError(ValueError):
    """Raised when pyaegean and linearaworkbench Linear A corpus copies diverge."""


def _read_json(path: pathlib.Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ParityMismatchError(f"cannot read JSON file {path}: {exc}") from exc


def compute_projection_digest(
    records: list[dict[str, Any]],
    parity_fields: list[str],
) -> tuple[list[dict[str, Any]], str]:
    """Compute the canonical field projection and SHA-256 digest matching both repos."""
    projection = [{field: rec.get(field) for field in parity_fields} for rec in records]
    canonical = json.dumps(projection, ensure_ascii=False, separators=(",", ":"))
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return projection, digest


def _first_record_mismatch(
    py_proj: list[dict[str, Any]],
    wb_proj: list[dict[str, Any]],
    fields: list[str],
) -> tuple[str, str, Any, Any] | None:
    """Return ``(record_id, field, py_val, wb_val)`` for the first diverging record/field."""
    shared_len = min(len(py_proj), len(wb_proj))
    for idx in range(shared_len):
        py_rec = py_proj[idx]
        wb_rec = wb_proj[idx]
        rec_id = str(py_rec.get("id") or wb_rec.get("id") or f"index:{idx}")
        for field in fields:
            py_val = py_rec.get(field)
            wb_val = wb_rec.get(field)
            if py_val != wb_val:
                return (rec_id, field, py_val, wb_val)
    if len(py_proj) != len(wb_proj):
        extra = py_proj[shared_len] if len(py_proj) > len(wb_proj) else wb_proj[shared_len]
        extra_id = str(extra.get("id") or f"index:{shared_len}")
        return (extra_id, "inscriptionCount", len(py_proj), len(wb_proj))
    return None


def _record_image_refs(rec: dict[str, Any]) -> list[str]:
    """Return the combined ordered image reference list (facsimiles then photos)."""
    fac = rec.get("facsimileImages") or []
    imgs = rec.get("images") or []
    return [str(p) for p in fac] + [str(p) for p in imgs]


def _compare_image_references(
    py_recs: list[dict[str, Any]],
    wb_recs: list[dict[str, Any]],
) -> tuple[int, int]:
    """Compare combined image references (facsimileImages + images) record-by-record."""
    total_refs = 0
    has_image_count = 0
    for py_rec, wb_rec in zip(py_recs, wb_recs):
        rec_id = str(py_rec.get("id") or wb_rec.get("id") or "")
        py_imgs = _record_image_refs(py_rec)
        wb_imgs = _record_image_refs(wb_rec)
        if py_imgs != wb_imgs:
            raise ParityMismatchError(
                f"inscriptions.json image reference divergence at record id={rec_id!r}, "
                f"field='images': pyaegean={py_imgs!r} != workbench={wb_imgs!r}"
            )
        total_refs += len(py_imgs)
        if py_imgs:
            has_image_count += 1
    return total_refs, has_image_count


def _compare_inscriptions(
    py_dir: pathlib.Path,
    wb_dir: pathlib.Path,
    py_manifest: dict[str, Any],
    wb_manifest: dict[str, Any],
) -> tuple[int, list[str], str, int, int]:
    py_fields = list(py_manifest.get("parityFields") or [])
    wb_fields = list(wb_manifest.get("parityFields") or [])
    if not py_fields or not wb_fields:
        raise ParityMismatchError("manifest parityFields must be a non-empty list")

    py_recs = _read_json(py_dir / "inscriptions.json")
    wb_recs = _read_json(wb_dir / "inscriptions.json")
    if not isinstance(py_recs, list) or not isinstance(wb_recs, list):
        raise ParityMismatchError("inscriptions.json must be a JSON array on both sides")

    if len(py_recs) != py_manifest.get("inscriptionCount"):
        raise ParityMismatchError(
            f"pyaegean inscriptions.json count {len(py_recs)} != "
            f"manifest inscriptionCount {py_manifest.get('inscriptionCount')}"
        )
    if len(wb_recs) != wb_manifest.get("inscriptionCount"):
        raise ParityMismatchError(
            f"workbench inscriptions.json count {len(wb_recs)} != "
            f"manifest inscriptionCount {wb_manifest.get('inscriptionCount')}"
        )

    py_proj, py_sha = compute_projection_digest(py_recs, py_fields)
    wb_proj, wb_sha = compute_projection_digest(wb_recs, wb_fields)

    if py_sha != py_manifest.get("paritySha256"):
        raise ParityMismatchError(
            f"pyaegean inscriptions.json digest {py_sha} != "
            f"pyaegean manifest paritySha256 {py_manifest.get('paritySha256')}"
        )
    if wb_sha != wb_manifest.get("paritySha256"):
        raise ParityMismatchError(
            f"workbench inscriptions.json digest {wb_sha} != "
            f"workbench manifest paritySha256 {wb_manifest.get('paritySha256')}"
        )

    # Compare records field-by-field BEFORE checking manifest digest equality so a
    # diverged record reports its exact first mismatching ID and field even when the
    # diverged copy updated its own local manifest.
    shared_fields = py_fields if py_fields == wb_fields else [f for f in py_fields if f in wb_fields]
    mismatch = _first_record_mismatch(py_proj, wb_proj, shared_fields)
    if mismatch is not None:
        rec_id, field, py_val, wb_val = mismatch
        raise ParityMismatchError(
            f"inscriptions.json divergence at record id={rec_id!r}, field={field!r}: "
            f"pyaegean={py_val!r} != workbench={wb_val!r}"
        )

    if py_fields != wb_fields:
        raise ParityMismatchError(
            f"manifest parityFields differ: pyaegean={py_fields!r} != workbench={wb_fields!r}"
        )

    if py_sha != wb_sha:
        raise ParityMismatchError(
            f"recomputed projection digest differs: pyaegean={py_sha} != workbench={wb_sha}"
        )

    image_ref_count, has_image_count = _compare_image_references(py_recs, wb_recs)
    return len(py_recs), py_fields, py_sha, image_ref_count, has_image_count


def _compare_manifests(py_manifest: dict[str, Any], wb_manifest: dict[str, Any]) -> None:
    for key in _MANIFEST_KEYS:
        if py_manifest.get(key) != wb_manifest.get(key):
            raise ParityMismatchError(
                f"manifest.json mismatch on field={key!r}: "
                f"pyaegean={py_manifest.get(key)!r} != workbench={wb_manifest.get(key)!r}"
            )


def _compare_signs(
    py_dir: pathlib.Path,
    wb_dir: pathlib.Path,
    py_manifest: dict[str, Any],
) -> tuple[int, int]:
    py_signs_raw = _read_json(py_dir / "signs.json")
    wb_signs_raw = _read_json(wb_dir / "signs.json")
    if not isinstance(py_signs_raw, list) or not isinstance(wb_signs_raw, list):
        raise ParityMismatchError("signs.json must be a JSON array on both sides")

    py_shared_list = [s for s in py_signs_raw if isinstance(s, dict) and s.get("source") != "ucd"]
    py_ucd_count = sum(1 for s in py_signs_raw if isinstance(s, dict) and s.get("source") == "ucd")
    wb_list = [s for s in wb_signs_raw if isinstance(s, dict)]

    py_by_label = {str(s["label"]): s for s in py_shared_list if s.get("label")}
    wb_by_label = {str(s["label"]): s for s in wb_list if s.get("label")}

    if len(py_by_label) != len(py_shared_list):
        raise ParityMismatchError("pyaegean signs.json contains duplicate or empty shared sign labels")
    if len(wb_by_label) != len(wb_list):
        raise ParityMismatchError("workbench signs.json contains duplicate or empty sign labels")

    expected_signs = py_manifest.get("signCount")
    if len(py_by_label) != expected_signs:
        raise ParityMismatchError(
            f"pyaegean shared sign count {len(py_by_label)} != manifest signCount {expected_signs}"
        )
    if len(wb_by_label) != expected_signs:
        raise ParityMismatchError(
            f"workbench sign count {len(wb_by_label)} != manifest signCount {expected_signs}"
        )

    missing_in_wb = sorted(set(py_by_label) - set(wb_by_label))
    if missing_in_wb:
        raise ParityMismatchError(
            f"signs.json mismatch at sign label={missing_in_wb[0]!r}, field='label': "
            "present in pyaegean, missing in workbench"
        )
    missing_in_py = sorted(set(wb_by_label) - set(py_by_label))
    if missing_in_py:
        raise ParityMismatchError(
            f"signs.json mismatch at sign label={missing_in_py[0]!r}, field='label': "
            "present in workbench, missing in pyaegean"
        )

    for label in sorted(py_by_label):
        py_sign = py_by_label[label]
        wb_sign = wb_by_label[label]
        for field in _SHARED_SIGN_FIELDS:
            if py_sign.get(field) != wb_sign.get(field):
                raise ParityMismatchError(
                    f"signs.json mismatch at sign label={label!r}, field={field!r}: "
                    f"pyaegean={py_sign.get(field)!r} != workbench={wb_sign.get(field)!r}"
                )

    return len(py_by_label), py_ucd_count


def _verify_dist_corpus_round_trip(dist_path: pathlib.Path) -> int:
    import aegean
    from aegean.io.workbench import from_workbench_export

    try:
        rt_corpus = from_workbench_export(dist_path)
    except (OSError, ValueError) as exc:
        raise ParityMismatchError(f"cannot read built workbench corpus {dist_path}: {exc}") from exc
    py_corpus = aegean.load("lineara")
    if len(rt_corpus) != len(py_corpus):
        raise ParityMismatchError(
            f"dist corpus round-trip count {len(rt_corpus)} != pyaegean lineara count {len(py_corpus)}"
        )
    for rt_doc, py_doc in zip(rt_corpus, py_corpus):
        if rt_doc.id != py_doc.id:
            raise ParityMismatchError(
                f"dist corpus round-trip mismatch at id={py_doc.id!r}, field='id': "
                f"dist={rt_doc.id!r} != pyaegean={py_doc.id!r}"
            )
        rt_words = [t.text for t in rt_doc.tokens]
        py_words = [t.text for t in py_doc.tokens]
        if rt_words != py_words:
            raise ParityMismatchError(
                f"dist corpus round-trip mismatch at id={py_doc.id!r}, field='words': "
                f"dist={rt_words[:6]!r} != pyaegean={py_words[:6]!r}"
            )
        checks = (
            ("site", rt_doc.meta.site, py_doc.meta.site),
            ("support", rt_doc.meta.support, py_doc.meta.support),
            ("scribe", rt_doc.meta.scribe, py_doc.meta.scribe),
            ("findspot", rt_doc.meta.findspot, py_doc.meta.findspot),
            ("period", rt_doc.meta.period, py_doc.meta.period),
            ("name", rt_doc.meta.name, py_doc.meta.name),
            ("images", rt_doc.meta.images, py_doc.meta.images),
            ("translations", rt_doc.translations, py_doc.translations),
            ("glyphs", rt_doc.glyphs, py_doc.glyphs),
            ("transcription", rt_doc.transcription, py_doc.transcription),
        )
        for field, rt_val, py_val in checks:
            if rt_val != py_val:
                raise ParityMismatchError(
                    f"dist corpus round-trip mismatch at id={py_doc.id!r}, field={field!r}: "
                    f"dist={rt_val!r} != pyaegean={py_val!r}"
                )
    return len(rt_corpus)


def check_parity(
    pyaegean_dir: pathlib.Path = DEFAULT_PYAEGEAN_DIR,
    workbench_dir: pathlib.Path = DEFAULT_WORKBENCH_DIR,
    *,
    dist_corpus_path: pathlib.Path | None = None,
    require_dist: bool = False,
) -> dict[str, Any]:
    """Run the full paired Linear A corpus parity verification and return a summary dict."""
    py_manifest = _read_json(pyaegean_dir / "manifest.json")
    wb_manifest = _read_json(workbench_dir / "manifest.json")
    if not isinstance(py_manifest, dict) or not isinstance(wb_manifest, dict):
        raise ParityMismatchError("manifest.json must be a JSON object on both sides")

    # Compare inscriptions first so record/field divergences report exact id + field
    # even when one side updated its local manifest.json.
    rec_count, parity_fields, parity_sha, image_ref_count, has_image_count = _compare_inscriptions(
        pyaegean_dir, workbench_dir, py_manifest, wb_manifest
    )
    _compare_manifests(py_manifest, wb_manifest)
    shared_signs, ucd_signs = _compare_signs(pyaegean_dir, workbench_dir, py_manifest)

    resolved_dist = dist_corpus_path
    if resolved_dist is None:
        candidate = workbench_dir.parent.parent / "dist" / "api" / "v1" / "corpus.json"
        if candidate.is_file():
            resolved_dist = candidate

    dist_checked = False
    dist_count: int | None = None
    if resolved_dist is not None:
        if not resolved_dist.is_file():
            raise ParityMismatchError(f"built workbench corpus not found: {resolved_dist}")
        dist_count = _verify_dist_corpus_round_trip(resolved_dist)
        dist_checked = True
    elif require_dist:
        raise ParityMismatchError(
            "built workbench dist/api/v1/corpus.json was required but not found"
        )

    return {
        "source_repo": str(py_manifest["sourceRepo"]),
        "source_commit": str(py_manifest["sourceCommit"]),
        "inscription_count": rec_count,
        "parity_field_count": len(parity_fields),
        "parity_fields": parity_fields,
        "parity_sha256": parity_sha,
        "image_ref_count": image_ref_count,
        "has_image_count": has_image_count,
        "shared_sign_count": shared_signs,
        "python_only_ucd_sign_count": ucd_signs,
        "dist_corpus_checked": dist_checked,
        "dist_corpus_count": dist_count,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument(
        "--pyaegean-dir",
        type=pathlib.Path,
        default=DEFAULT_PYAEGEAN_DIR,
        help="Path to pyaegean bundled Linear A directory.",
    )
    ap.add_argument(
        "--workbench-dir",
        type=pathlib.Path,
        default=DEFAULT_WORKBENCH_DIR,
        help="Path to linearaworkbench public/corpus directory.",
    )
    ap.add_argument(
        "--dist-corpus",
        type=pathlib.Path,
        default=None,
        help="Optional explicit path to linearaworkbench dist/api/v1/corpus.json.",
    )
    ap.add_argument(
        "--require-dist",
        action="store_true",
        help="Fail if dist/api/v1/corpus.json is not present.",
    )
    ap.add_argument(
        "--json",
        action="store_true",
        help="Emit machine-readable JSON summary on success.",
    )
    args = ap.parse_args(argv)
    try:
        summary = check_parity(
            args.pyaegean_dir,
            args.workbench_dir,
            dist_corpus_path=args.dist_corpus,
            require_dist=args.require_dist,
        )
    except ParityMismatchError as exc:
        print(f"FAIL lineara-workbench-parity: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        dist_note = (
            f", dist round-trip OK ({summary['dist_corpus_count']} records)"
            if summary["dist_corpus_checked"]
            else ""
        )
        print(
            "OK  lineara-workbench-parity: "
            f"{summary['inscription_count']} records, "
            f"{summary['parity_field_count']} fields, "
            f"sha256={summary['parity_sha256']}, "
            f"{summary['image_ref_count']} image refs ({summary['has_image_count']} with imagery), "
            f"{summary['shared_sign_count']} shared signs "
            f"(+{summary['python_only_ucd_sign_count']} Python-only UCD){dist_note}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
