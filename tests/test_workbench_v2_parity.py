"""Cross-repo parity & bidirectional workbench bridge tests (linearaworkbench v2.0.0)."""

from __future__ import annotations

import json
import socketserver
import threading
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import pytest

import aegean
from aegean.analysis.structure import LIBATION_WORDS, classify_structure
from aegean.cli._workbench import (
    _build_launch_url,
    _is_loopback_origin,
    _load_corpus_bytes,
    _make_handler,
)
from aegean.core.model import Document, DocumentMeta, ReadingStatus, TokenKind
from aegean.io import (
    BACKUP_KIND,
    WorkbenchBackup,
    from_workbench_export,
    load_workbench_backup,
    save_workbench_backup,
    to_workbench,
)
from aegean.scripts.lineara.commodities import is_lexical_word
from aegean.scripts.lineara.loader import classify
from aegean.scripts.lineara.phonetic import phonetic_map


def _doc(words: list[str]) -> Document:
    tokens = [classify(w, 0, i) for i, w in enumerate(words)]
    return Document(
        id="TEST1",
        script_id="lineara",
        tokens=tokens,
        lines=[list(range(len(tokens)))] if tokens else [],
        meta=DocumentMeta(site="Haghia Triada"),
    )


class TestLinearAParityFixes:
    def test_ni_inside_hyphenated_words_is_lexical(self) -> None:
        assert is_lexical_word("MA-NI") is True
        assert is_lexical_word("KU-NI-SU") is True
        assert is_lexical_word("NI-KA-RA") is True
        assert is_lexical_word("NI") is False
        assert is_lexical_word("GRA-PA") is False

        corpus = aegean.load("lineara")
        ni_words = {
            t.text
            for d in corpus
            for t in d.tokens
            if "-" in t.text and "NI" in t.text.split("-") and is_lexical_word(t.text)
        }
        assert len(ni_words) == 45

    def test_phonetic_map_has_we_and_wo(self) -> None:
        pmap = phonetic_map()
        assert pmap["WE"] == "we"
        assert pmap["WO"] == "wo"
        assert len(pmap) == 52

    def test_structure_recognizes_all_14_libation_words_fractions_and_totals(self) -> None:
        assert len(LIBATION_WORDS) == 14
        for word in ("TA-NA-TE", "I-DA-MA-TE", "SI-RU-TE", "U-NA-KA-NA-SI", "I-PI-NA-MA"):
            assert word in LIBATION_WORDS
            assert classify_structure(_doc([word, "A-DI"])) == "libation"
        # Fraction-only numerals + >2 multi-sign words -> accounting
        assert classify_structure(_doc(["A-B", "C-D", "E-F", "³⁄₄"])) == "accounting"
        assert classify_structure(_doc(["A-B", "C-D", "E-F", "≈ ¹⁄₆"])) == "accounting"
        # KU-RA and PO-TO-KU-RO trigger accounting
        assert classify_structure(_doc(["DA-RO", "KU-RA"])) == "accounting"
        assert classify_structure(_doc(["DA-RO", "PO-TO-KU-RO"])) == "accounting"


class TestLosslessWorkbenchIOAndBackup:
    def test_from_workbench_export_restores_lineara_apparatus_inventory_and_rights(self) -> None:
        payload = {
            "_meta": {"tool": "Linear A Research Workbench", "schemaVersion": 1},
            "inscriptions": [
                {
                    "id": "HT999",
                    "site": "Haghia Triada",
                    "period": "LMIB",
                    "lines": [["KU-RO", "𐄁", "VIN", "𐝫", "VIR+[?]", "³⁄₄"]],
                    "images": {
                        "facsimile": ["images/HT999-Facsimile.jpg"],
                        "photograph": [],
                        "rights": "EFA",
                        "rightsUrl": "https://cefael.efa.gr/",
                    },
                }
            ],
        }
        corpus = from_workbench_export(payload)
        assert corpus.sign_inventory is not None
        assert corpus.sign_inventory.by_label("KU") is not None
        doc = corpus.get("HT999")
        assert doc is not None
        kinds = [t.kind for t in doc.tokens]
        statuses = [t.status for t in doc.tokens]
        assert kinds == [
            TokenKind.WORD,
            TokenKind.SEPARATOR,
            TokenKind.LOGOGRAM,
            TokenKind.UNKNOWN,
            TokenKind.LOGOGRAM,
            TokenKind.NUMERAL,
        ]
        assert statuses == [
            ReadingStatus.CERTAIN,
            ReadingStatus.CERTAIN,
            ReadingStatus.CERTAIN,
            ReadingStatus.LOST,
            ReadingStatus.UNCLEAR,
            ReadingStatus.CERTAIN,
        ]
        assert "imageRights: EFA" in doc.meta.notes
        assert "imageRightsURL: https://cefael.efa.gr/" in doc.meta.notes

        # Round-trip back through to_workbench preserves imageRights/imageRightsURL
        emitted = to_workbench(corpus)
        assert emitted[0]["imageRights"] == "EFA"
        assert emitted[0]["imageRightsURL"] == "https://cefael.efa.gr/"

    def test_backup_round_trip_and_query_conversion(self, tmp_path: Path) -> None:
        backup = WorkbenchBackup(
            annotations=[
                {"kind": "word", "value": "KU-RO", "meaning": "total", "confidence": "high"}
            ],
            collections=[{"id": "c1", "name": "HT ledgers", "items": ["HT13"]}],
            notes=[{"id": "n1", "title": "HT13", "body": "Checks KU-RO sum."}],
            saved_queries=[
                {
                    "name": "HT tablets",
                    "rows": [
                        {"rid": "1", "field": "site-is", "value": "Haghia Triada", "connector": "and"}
                    ],
                }
            ],
            tablet_categories={"HT13": "accounting"},
            extra={"settings": {"theme": "light"}, "lb-sign-frequencies": {"totalSigns": 100}},
        )
        out = tmp_path / "workspace.json"
        written = save_workbench_backup(backup, out)
        assert written["kind"] == BACKUP_KIND
        loaded = load_workbench_backup(out)
        assert loaded.annotations == backup.annotations
        assert loaded.collections == backup.collections
        assert loaded.notes == backup.notes
        assert loaded.tablet_categories == {"HT13": "accounting"}
        assert loaded.extra["settings"] == {"theme": "light"}

        rows = loaded.to_filter_rows("HT tablets")
        assert len(rows) == 1
        assert rows[0].field == "site-is"
        assert rows[0].value == "Haghia Triada"
        corpus = aegean.load("lineara")
        res = corpus.query(rows)
        assert len(res.inscriptions) > 100

    def test_backup_rejects_invalid_and_strips_prototype_keys(self) -> None:
        with pytest.raises(ValueError, match="kind"):
            load_workbench_backup({"kind": "wrong", "version": 1, "data": {}})
        with pytest.raises(ValueError, match="version"):
            load_workbench_backup({"kind": BACKUP_KIND, "version": 99, "data": {}})
        b = load_workbench_backup(
            {
                "kind": BACKUP_KIND,
                "version": 1,
                "data": {"__proto__": {"polluted": True}, "constructor": "bad", "ok": 1},
            }
        )
        assert "__proto__" not in b.extra
        assert "constructor" not in b.extra
        assert b.extra["ok"] == 1


class TestWorkbenchServerBridge:
    def test_launch_url_builder(self) -> None:
        assert _build_launch_url(8000) == "http://localhost:8000/"
        url = _build_launch_url(
            8123,
            has_corpus=True,
            has_damos=True,
            has_state=True,
            module="signref",
            site="Haghia Triada",
            period="LMIB",
        )
        assert url.startswith("http://localhost:8123/?")
        assert "corpus=%2Fapi%2Flocal%2Fcorpus.json" in url
        assert "damos=%2Fapi%2Flocal%2Fdamos-corpus.json" in url
        assert "localState=1" in url
        assert "#/m/signref?site=Haghia+Triada&period=LMIB" in url

        doc_url = _build_launch_url(8000, doc="HT13", module="arith", site="Haghia Triada")
        assert doc_url.endswith("#/i/HT13?m=arith&site=Haghia+Triada")

    def test_loopback_origin_guard(self) -> None:
        assert _is_loopback_origin(None) is True
        assert _is_loopback_origin("http://localhost:8000") is True
        assert _is_loopback_origin("http://127.0.0.1:5173") is True
        assert _is_loopback_origin("https://evil.example") is False
        assert _is_loopback_origin("http://127.0.0.1.evil.example") is False

    def test_live_local_api_endpoints(self, tmp_path: Path) -> None:
        static_dir = tmp_path / "dist"
        static_dir.mkdir()
        (static_dir / "index.html").write_text("<html>ok</html>", encoding="utf-8")
        damos_file = tmp_path / "damos-corpus.json"
        damos_file.write_text('{"documents": []}', encoding="utf-8")
        state_path = tmp_path / "workspace.json"
        corpus_bytes = _load_corpus_bytes("lineara")

        handler = _make_handler(
            static_dir,
            None,
            corpus_bytes=corpus_bytes,
            damos_path=damos_file,
            state_path=state_path,
        )
        server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), handler)
        server.daemon_threads = True
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            base = f"http://127.0.0.1:{port}"
            # 1. Mounted custom corpus (multi-script envelope)
            with urllib.request.urlopen(f"{base}/api/local/corpus.json") as r:
                assert r.status == 200
                assert r.headers.get("Cache-Control") == "no-store"
                bundle = json.loads(r.read().decode("utf-8"))
                assert bundle["_meta"]["script"] == "lineara"
                assert len(bundle["inscriptions"]) == 1721
                assert len(bundle["signs"]) > 80

            # 2. Mounted DAMOS file
            with urllib.request.urlopen(f"{base}/api/local/damos-corpus.json") as r:
                assert r.status == 200
                assert json.loads(r.read().decode("utf-8")) == {"documents": []}

            # 3. Backup GET returns 204 before first PUT
            with urllib.request.urlopen(f"{base}/api/local/backup") as r:
                assert r.status == 204

            # 4. Cross-origin PUT is rejected with 403
            backup_body = json.dumps(
                WorkbenchBackup(
                    notes=[{"id": "n1", "title": "Loopback", "body": "Saved via API"}]
                ).to_dict()
            ).encode("utf-8")
            bad_req = urllib.request.Request(
                f"{base}/api/local/backup",
                data=backup_body,
                method="PUT",
                headers={
                    "Content-Type": "application/json",
                    "Origin": "https://evil.example",
                },
            )
            with pytest.raises(urllib.error.HTTPError) as exc:
                urllib.request.urlopen(bad_req)
            assert exc.value.code == 403

            # 5. Valid loopback PUT persists atomically and GET reads it back
            good_req = urllib.request.Request(
                f"{base}/api/local/backup",
                data=backup_body,
                method="PUT",
                headers={
                    "Content-Type": "application/json",
                    "Origin": f"http://localhost:{port}",
                },
            )
            with urllib.request.urlopen(good_req) as r:
                assert r.status == 200
                assert json.loads(r.read().decode("utf-8")) == {"ok": True}

            with urllib.request.urlopen(f"{base}/api/local/backup") as r:
                assert r.status == 200
                saved = load_workbench_backup(json.loads(r.read().decode("utf-8")))
                assert saved.notes[0]["title"] == "Loopback"
            assert load_workbench_backup(state_path).notes[0]["title"] == "Loopback"
        finally:
            server.shutdown()
            server.server_close()

    def test_new_cli_options_wired(self) -> None:
        import click
        import typer

        from aegean.cli import _build_app

        app = _build_app()
        group = typer.main.get_command(app)
        cmd = group.get_command(click.Context(group), "workbench")
        assert cmd is not None
        opts = {opt for param in cmd.params for opt in param.opts}
        for flag in (
            "--port",
            "--auto-port",
            "--corpus",
            "--site",
            "--period",
            "--scribe",
            "--support",
            "--module",
            "--doc",
            "--damos",
            "--state",
            "--dir",
        ):
            assert flag in opts, f"missing CLI flag {flag}"

    def test_multi_script_bundle_and_launch_url(self) -> None:
        from aegean.cli._workbench import _load_corpus_payload
        from aegean.io.workbench import from_workbench_export, to_workbench_bundle

        cyp = aegean.load("cypriot")
        bundle = to_workbench_bundle(cyp)
        assert bundle["_meta"]["script"] == "cypriot"
        assert len(bundle["inscriptions"]) == len(cyp)
        assert len(bundle["signs"]) >= 50
        assert "phoneticMap" in bundle

        reloaded = from_workbench_export(bundle)
        assert reloaded.script_id == "cypriot"
        assert reloaded.sign_inventory is not None

        raw, sid = _load_corpus_payload("cyprominoan")
        assert sid == "cyprominoan"
        parsed = json.loads(raw.decode("utf-8"))
        assert parsed["_meta"]["script"] == "cyprominoan"

        url = _build_launch_url(8000, has_corpus=True, script_id="linearb")
        assert "corpus=%2Fapi%2Flocal%2Fcorpus.json" in url
        assert "script=linearb" in url

    def test_backup_etag_revision_guard_conflicts_and_concurrent_writers(
        self, tmp_path: Path
    ) -> None:
        import hashlib

        static_dir = tmp_path / "dist"
        static_dir.mkdir()
        (static_dir / "index.html").write_text("<html>ok</html>", encoding="utf-8")
        state_path = tmp_path / "workspace.json"

        handler = _make_handler(static_dir, None, state_path=state_path)
        server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), handler)
        server.daemon_threads = True
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()

        def _payload(title: str) -> bytes:
            return json.dumps(
                WorkbenchBackup(
                    notes=[{"id": "n1", "title": title, "body": f"Body: {title}"}]
                ).to_dict()
            ).encode("utf-8")

        def _put(
            base: str,
            body: bytes,
            extra_headers: dict[str, str] | None = None,
        ) -> tuple[int, dict[str, Any], str | None]:
            hdrs = {
                "Content-Type": "application/json",
                "Origin": f"http://localhost:{port}",
            }
            if extra_headers:
                hdrs.update(extra_headers)
            req = urllib.request.Request(
                f"{base}/api/local/backup",
                data=body,
                method="PUT",
                headers=hdrs,
            )
            try:
                with urllib.request.urlopen(req) as resp:
                    return (
                        resp.status,
                        json.loads(resp.read().decode("utf-8")),
                        resp.headers.get("ETag"),
                    )
            except urllib.error.HTTPError as err:
                return (
                    err.code,
                    json.loads(err.read().decode("utf-8")),
                    err.headers.get("ETag"),
                )

        try:
            base = f"http://127.0.0.1:{port}"

            # 1. Absent file: GET -> 204 with no ETag; If-Match on absent file -> 412
            with urllib.request.urlopen(f"{base}/api/local/backup") as r:
                assert r.status == 204
                assert r.headers.get("ETag") is None
                assert r.read() == b""

            code, body, etag_hdr = _put(base, _payload("Ghost"), {"If-Match": '"deadbeef"'})
            assert code == 412
            assert body["error"] == "conflict"
            assert body["etag"] is None
            assert etag_hdr is None
            assert not state_path.exists()

            # 2. Creation with If-None-Match: * succeeds (200 + strong ETag matching disk bytes)
            code, body, etag1 = _put(base, _payload("V1"), {"If-None-Match": "*"})
            assert code == 200
            assert body == {"ok": True}
            assert etag1 is not None and etag1.startswith('"') and etag1.endswith('"')
            disk_sha1 = f'"{hashlib.sha256(state_path.read_bytes()).hexdigest()}"'
            assert etag1 == disk_sha1

            # GET returns 200 with exact same strong ETag
            with urllib.request.urlopen(f"{base}/api/local/backup") as r:
                assert r.status == 200
                assert r.headers.get("ETag") == etag1
                assert load_workbench_backup(json.loads(r.read().decode("utf-8"))).notes[0]["title"] == "V1"

            # 3. Second If-None-Match: * against existing file fails with 412 + current ETag
            code, body, etag_412 = _put(base, _payload("Clobber"), {"If-None-Match": "*"})
            assert code == 412
            assert body["error"] == "conflict"
            assert body["etag"] == etag1
            assert etag_412 == etag1
            assert load_workbench_backup(state_path).notes[0]["title"] == "V1"

            # 4. Two writers starting from etag1: Writer A wins, stale Writer B gets 412
            code_a, body_a, etag2 = _put(base, _payload("WriterA"), {"If-Match": etag1})
            assert code_a == 200 and body_a == {"ok": True}
            assert etag2 is not None and etag2 != etag1

            code_b, body_b, etag_b = _put(base, _payload("StaleB"), {"If-Match": etag1})
            assert code_b == 412
            assert body_b["error"] == "conflict"
            assert body_b["etag"] == etag2
            assert etag_b == etag2
            # File on disk still holds WriterA's version
            assert load_workbench_backup(state_path).notes[0]["title"] == "WriterA"

            # Weak or empty If-Match is rejected with 412
            code_w, _, _ = _put(base, _payload("Weak"), {"If-Match": f"W/{etag2}"})
            assert code_w == 412
            code_e, _, _ = _put(base, _payload("Empty"), {"If-Match": ""})
            assert code_e == 412

            # 5. Writer B reloads current etag2 and saves cleanly
            code_b2, body_b2, etag3 = _put(base, _payload("WriterB-Retry"), {"If-Match": etag2})
            assert code_b2 == 200 and body_b2 == {"ok": True}
            assert etag3 is not None and etag3 != etag2
            assert load_workbench_backup(state_path).notes[0]["title"] == "WriterB-Retry"

            # 6. Concurrent two-writer race with identical If-Match: exactly 1 succeeds, 1 gets 412
            barrier = threading.Barrier(2)
            outcomes: list[tuple[str, int, str | None]] = []
            outcomes_lock = threading.Lock()

            def _racer(name: str) -> None:
                barrier.wait()
                c, _b, et = _put(base, _payload(name), {"If-Match": etag3})
                with outcomes_lock:
                    outcomes.append((name, c, et))

            t1 = threading.Thread(target=_racer, args=("Race1",))
            t2 = threading.Thread(target=_racer, args=("Race2",))
            t1.start()
            t2.start()
            t1.join(timeout=10)
            t2.join(timeout=10)

            assert sorted(c for _, c, _ in outcomes) == [200, 412]
            winner = next(name for name, c, _ in outcomes if c == 200)
            winner_etag = next(et for _, c, et in outcomes if c == 200)
            assert load_workbench_backup(state_path).notes[0]["title"] == winner
            assert winner_etag == f'"{hashlib.sha256(state_path.read_bytes()).hexdigest()}"'

            # 7. Legacy client without conditional headers still writes and receives new ETag
            code_leg, body_leg, etag_leg = _put(base, _payload("Legacy"))
            assert code_leg == 200 and body_leg == {"ok": True}
            assert etag_leg == f'"{hashlib.sha256(state_path.read_bytes()).hexdigest()}"'
            assert load_workbench_backup(state_path).notes[0]["title"] == "Legacy"
        finally:
            server.shutdown()
            server.server_close()

