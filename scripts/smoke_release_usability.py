#!/usr/bin/env python3
"""Pre-release usability, browser HTTP/JS, notebook, and live-asset latency/memory smoke gate.

Run before cutting a release to verify real end-user workflows beyond unit tests:
  1. Live local `aegean browse` HTTP routes + executable Node.js `app.js` contract check.
  2. Offline execution of every code cell across all Jupyter notebooks in `notebooks/`.
  3. CLI latency & accuracy spot-checks (`--version`, `sign`, and cached `classical-greek` info).
  4. Live neural browser reader latency, zero-leakage ONNX call isolation, and RSS bounds
     across 3 consecutive 500-token *Iliad* pages (when `grc-joint` + `classical-greek`
     are cached, or mandatory under `--require-cached`).

Usage:
    python scripts/smoke_release_usability.py
    python scripts/smoke_release_usability.py --require-cached
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]


def _rss_mb() -> float:
    try:
        for line in Path("/proc/self/status").read_text(encoding="utf-8").splitlines():
            if line.startswith("VmRSS:"):
                return int(line.split()[1]) / 1024.0
    except OSError:
        pass
    import resource

    ru = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return ru / (1024.0 * 1024.0) if sys.platform == "darwin" else ru / 1024.0


def _http_json(url: str, *, body: dict[str, Any] | None = None) -> tuple[int, Any]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            parsed = json.loads(raw)
        except Exception:
            parsed = raw
        return exc.code, parsed


def check_live_browser_routes() -> None:
    """Exercise key live HTTP routes against an ephemeral offline browser server."""
    from aegean.browser import _service as svc
    from aegean.browser._server import create_server

    with tempfile.TemporaryDirectory(prefix="aegean_smoke_cache_") as tmp:
        old_cache = os.environ.get("PYAEGEAN_CACHE")
        os.environ["PYAEGEAN_CACHE"] = tmp
        svc._CORPUS_CACHE.clear()
        svc._clear_page_cache()
        server = create_server(host="127.0.0.1", port=0, offline=True, open_browser=False)
        port = server.port
        base = f"http://127.0.0.1:{port}"
        try:
            status, cfg = _http_json(f"{base}/api/config")
            assert status == 200 and cfg["offline"] is True, (status, cfg)

            status, cat = _http_json(f"{base}/api/catalog")
            assert status == 200 and len(cat["featured"]) >= 4, (status, cat)

            status, doc = _http_json(f"{base}/api/open?target=John+1:1-5&limit=100")
            assert status == 200 and doc["pagination"]["total_tokens"] > 0 and len(doc["blocks"]) == 5, (
                status,
                doc,
            )

            status, tr = _http_json(f"{base}/api/transliterate-suggest?q=logos&limit=5")
            assert status == 200 and any(s["greek"] == "λόγος" for s in tr["suggestions"]), tr

            status, cs = _http_json(f"{base}/api/catalog-suggest?scope=jump&q=john&limit=5")
            assert status == 200 and len(cs["suggestions"]) > 0, cs

            status, ws = _http_json(f"{base}/api/word-study?q=logos")
            assert status == 200 and ws["lemma"] == "λόγος" and ws["total_occurrences"] > 0, ws

            status, bad_psalm = _http_json(f"{base}/api/bible/psalm?num=23&direction=bogus")
            assert status == 400 and "error" in bad_psalm, (status, bad_psalm)

            status, uncached_syn = _http_json(
                f"{base}/api/search/syntax?q=upos=VERB&target=nt-syntax"
            )
            assert status == 503 and "error" in uncached_syn, (status, uncached_syn)

            status, works = _http_json(f"{base}/api/collections?q=iliad")
            assert status == 200 and works["total"] >= 1, works

            status, exp = _http_json(f"{base}/api/explorer")
            assert status == 200 and exp.get("collections") and exp.get("authors"), exp

            status, plan = _http_json(f"{base}/api/setup/plan?profile=core")
            assert status == 200 and plan["profile"] == "core", plan

            print("OK  live-browser-routes (11 endpoints verified)")
        finally:
            server.stop()
            if old_cache is None:
                os.environ.pop("PYAEGEAN_CACHE", None)
            else:
                os.environ["PYAEGEAN_CACHE"] = old_cache


def check_js_contract() -> None:
    """Run executable Node.js frontend contract tests."""
    if shutil.which("node") is None:
        raise RuntimeError("node binary is required for browser JS contract check")
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "tests/test_browser_js_contract.py"],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"browser JS contract failed:\n{proc.stdout}\n{proc.stderr}")
    print("OK  browser-js-contract (real app.js executed against live server)")


def check_notebooks_offline() -> None:
    """Execute every code cell of every notebook in `notebooks/` offline in an empty cache."""
    notebooks = sorted((REPO_ROOT / "notebooks").glob("*.ipynb"))
    assert notebooks, "no notebooks found under notebooks/"
    total_cells = 0

    for nb_path in notebooks:
        nb = json.loads(nb_path.read_text(encoding="utf-8"))
        ns: dict[str, Any] = {"__name__": "__main__"}
        orig_cwd = os.getcwd()
        orig_cache = os.environ.get("PYAEGEAN_CACHE")
        with (
            tempfile.TemporaryDirectory(prefix="nb_work_") as workdir,
            tempfile.TemporaryDirectory(prefix="nb_cache_") as cachedir,
        ):
            os.chdir(workdir)
            os.environ["PYAEGEAN_CACHE"] = cachedir
            try:
                for idx, cell in enumerate(nb.get("cells", [])):
                    if cell.get("cell_type") != "code":
                        continue
                    total_cells += 1
                    lines = []
                    for line in "".join(cell.get("source", [])).splitlines():
                        if line.lstrip().startswith("%"):
                            indent = line[: len(line) - len(line.lstrip())]
                            lines.append(f"{indent}pass")
                        else:
                            lines.append(line)
                    src = "\n".join(lines)
                    buf = io.StringIO()
                    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
                        exec(compile(src, f"{nb_path.name}#cell_{idx}", "exec"), ns)
            finally:
                os.chdir(orig_cwd)
                if orig_cache is None:
                    os.environ.pop("PYAEGEAN_CACHE", None)
                else:
                    os.environ["PYAEGEAN_CACHE"] = orig_cache

    print(f"OK  notebooks-offline ({len(notebooks)} notebooks, {total_cells}/{total_cells} cells passed)")


def check_cli_latency(require_cached: bool) -> None:
    """Check CLI cold-start and large-corpus metadata fast paths."""
    from aegean.data import _REMOTE, cache_dir, is_downloaded

    aegean_bin = shutil.which("aegean") or str(Path(sys.executable).parent / "aegean")
    t0 = time.perf_counter()
    p_ver = subprocess.run([aegean_bin, "--version"], capture_output=True, text=True)
    dt_ver = time.perf_counter() - t0
    assert p_ver.returncode == 0 and dt_ver < 4.0, (p_ver.returncode, dt_ver, p_ver.stderr)

    t0 = time.perf_counter()
    p_sign = subprocess.run([aegean_bin, "sign", "lineara", "KU"], capture_output=True, text=True)
    dt_sign = time.perf_counter() - t0
    assert p_sign.returncode == 0 and dt_sign < 4.0, (p_sign.returncode, dt_sign, p_sign.stderr)

    has_classical = is_downloaded(_REMOTE["classical-greek-corpus"], cache_dir())
    if has_classical:
        t0 = time.perf_counter()
        p_info = subprocess.run(
            [aegean_bin, "info", "classical-greek", "--json"], capture_output=True, text=True
        )
        dt_info = time.perf_counter() - t0
        assert p_info.returncode == 0, p_info.stderr
        info = json.loads(p_info.stdout)
        assert info["documents"] == 684 and info["tokens"] > 5_000_000, info
        assert dt_info < 4.0, f"aegean info classical-greek took {dt_info:.2f}s (budget <4.0s)"
        print(
            f"OK  cli-latency (--version {dt_ver*1000:.0f}ms, sign {dt_sign*1000:.0f}ms, "
            f"info classical-greek {dt_info*1000:.0f}ms)"
        )
    elif require_cached:
        raise RuntimeError("classical-greek-corpus not cached (--require-cached set)")
    else:
        print(
            f"OK  cli-latency (--version {dt_ver*1000:.0f}ms, sign {dt_sign*1000:.0f}ms; "
            "classical-greek not cached, skipped)"
        )


def check_live_neural_browser(require_cached: bool) -> None:
    """Measure real neural browser reader latency, ONNX isolation, and RSS bounds on Homer."""
    from aegean.browser import _service as svc
    from aegean.data import _REMOTE, cache_dir, is_downloaded
    from aegean.greek import joint

    root = cache_dir()
    has_assets = is_downloaded(_REMOTE["grc-joint"], root) and is_downloaded(
        _REMOTE["classical-greek-corpus"], root
    )
    if not has_assets:
        if require_cached:
            raise RuntimeError("grc-joint and classical-greek-corpus must be cached (--require-cached)")
        print("SKIP live-neural-browser (grc-joint or classical-greek-corpus not cached)")
        return

    svc._CORPUS_CACHE.clear()
    svc._clear_page_cache()
    try:
        # 1. Enable neural + verify idempotent re-apply has zero reload spike
        svc.configure_engine_payload({"neural": True}, offline=True)
        t0 = time.perf_counter()
        rss_before = _rss_mb()
        svc.configure_engine_payload({"neural": True}, offline=True)
        dt_reapply = (time.perf_counter() - t0) * 1000.0
        rss_after = _rss_mb()
        assert dt_reapply < 100.0, f"engine re-apply took {dt_reapply:.1f}ms (expected <100ms)"
        assert rss_after - rss_before < 20.0, f"engine re-apply grew RSS by {rss_after - rss_before:.1f} MB"

        # 2. Instrument ONNX calls during short gloss & word clicks
        model = joint.active()
        assert model is not None
        onnx_calls = 0
        orig_run = model._sess.run

        def _counting_run(*args: Any, **kwargs: Any) -> Any:
            nonlocal onnx_calls
            onnx_calls += 1
            return orig_run(*args, **kwargs)

        model._sess.run = _counting_run  # type: ignore[method-assign]

        # 3. Open 3 consecutive 500-token Iliad pages
        page_times: list[float] = []
        page_rss: list[float] = []
        first_doc: dict[str, Any] = {}
        for off in (0, 500, 1000):
            t0 = time.perf_counter()
            doc = svc.document_payload("ogc001826", offset=off, max_tokens=500, offline=True)
            dt = time.perf_counter() - t0
            page_times.append(dt)
            page_rss.append(_rss_mb())
            if off == 0:
                first_doc = doc
            assert len(doc["blocks"]) > 0

        # 4. Cached page revisit must be fast and run 0 ONNX passes
        calls_before_revisit = onnx_calls
        t0 = time.perf_counter()
        svc.document_payload("ogc001826", offset=0, max_tokens=500, offline=True)
        dt_revisit = (time.perf_counter() - t0) * 1000.0
        assert onnx_calls == calls_before_revisit, "cached revisit invoked ONNX!"
        assert dt_revisit < 500.0, f"cached revisit took {dt_revisit:.1f}ms"

        # 5. Word clicks and short gloss must invoke ZERO ONNX passes
        calls_before_click = onnx_calls
        tok = first_doc["blocks"][0]["tokens"][0]
        t0 = time.perf_counter()
        for _ in range(3):
            svc.analyze_word_payload(
                tok["text"],
                lemma=tok.get("lemma"),
                lemma_source=tok.get("lemma_source"),
                sentence_text="μῆνιν ἄειδε θεά",
                include_study=False,
            )
            svc._short_gloss("ἀνύπαρκτοςλέξις", "ἀνύπαρκτοςλέξις", None)
        dt_clicks = (time.perf_counter() - t0) * 1000.0
        assert onnx_calls == calls_before_click, (
            f"word click / short gloss invoked {onnx_calls - calls_before_click} ONNX pass(es)!"
        )
        assert dt_clicks < 200.0, f"3 word clicks took {dt_clicks:.1f}ms"

        # 6. Warm page latency & RSS drift bounds (page 1 -> page 3)
        warm_max = max(page_times[1:])
        rss_drift = page_rss[-1] - page_rss[0]
        assert warm_max < 30.0, f"warm 500-token Iliad page took {warm_max:.1f}s (budget <30s)"
        assert rss_drift < 80.0, (
            f"RSS drifted +{rss_drift:.1f} MB across 3 Iliad pages ({page_rss[0]:.1f} -> {page_rss[-1]:.1f} MB)"
        )
        print(
            f"OK  live-neural-browser (pages={[round(t, 2) for t in page_times]}s, "
            f"rss={[round(r, 1) for r in page_rss]} MB, drift={rss_drift:+.1f} MB, "
            f"revisit={dt_revisit:.1f}ms, clicks={dt_clicks:.1f}ms, gloss/click ONNX=0)"
        )
    finally:
        joint.disable_neural_pipeline()
        svc._CORPUS_CACHE.clear()
        svc._clear_page_cache()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--require-cached",
        action="store_true",
        help="Fail instead of skipping if grc-joint or classical-greek-corpus are not cached.",
    )
    ap.add_argument(
        "--skip-notebooks",
        action="store_true",
        help="Skip offline notebook execution.",
    )
    args = ap.parse_args()

    check_live_browser_routes()
    check_js_contract()
    check_cli_latency(args.require_cached)
    if not args.skip_notebooks:
        check_notebooks_offline()
    check_live_neural_browser(args.require_cached)
    print("ALL RELEASE USABILITY SMOKE GATES PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
