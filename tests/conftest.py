"""Shared pytest configuration.

The Textual TUI Pilot tests (``test_tui_*.py``) drive a live Textual app and are timing-sensitive:
each waits up to ~30 s for the screen to settle. Run several of them at once (as ``pytest-xdist``
would, spreading tests across worker processes) and they contend for the CPU, so a settle can miss
its deadline and spuriously time out. This hook pins every TUI test to a single ``xdist`` group, so
under ``pytest -n N --dist loadgroup`` they all run serially on one worker while the rest of the
suite parallelizes — fast *and* reliable. It is a no-op without ``-n`` (a plain serial run).
"""

from __future__ import annotations

import importlib.util
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import pytest


@contextmanager
def _lexicon_state_guard() -> Iterator[None]:
    """Snapshot and restore process-global lexicon state without eagerly importing modules."""
    lexicons_mod = sys.modules.get("aegean.greek.lexicons")
    lexicon_mod = sys.modules.get("aegean.greek.lexicon")
    koine_mod = sys.modules.get("aegean.greek.koine")
    browser_svc = sys.modules.get("aegean.browser._service")

    saved_active = dict(lexicons_mod._ACTIVE) if lexicons_mod is not None else {}
    saved_lsj = lexicon_mod._ACTIVE if lexicon_mod is not None else None
    saved_dodson = koine_mod._ACTIVE if koine_mod is not None else None
    saved_overrides = (
        dict(browser_svc._MANUAL_LEXICON_OVERRIDES) if browser_svc is not None else {}
    )
    try:
        yield
    finally:
        lexicons_after = sys.modules.get("aegean.greek.lexicons")
        if lexicons_after is not None:
            lexicons_after._ACTIVE.clear()
            lexicons_after._ACTIVE.update(saved_active)
        lexicon_after = sys.modules.get("aegean.greek.lexicon")
        if lexicon_after is not None:
            lexicon_after._ACTIVE = saved_lsj
        koine_after = sys.modules.get("aegean.greek.koine")
        if koine_after is not None:
            koine_after._ACTIVE = saved_dodson
        browser_after = sys.modules.get("aegean.browser._service")
        if browser_after is not None:
            browser_after._MANUAL_LEXICON_OVERRIDES.clear()
            browser_after._MANUAL_LEXICON_OVERRIDES.update(saved_overrides)


@pytest.fixture(scope="module", autouse=True)
def _isolate_module_lexicon_state() -> Iterator[None]:
    with _lexicon_state_guard():
        yield


@pytest.fixture(autouse=True)
def _isolate_global_lexicon_state() -> Iterator[None]:
    with _lexicon_state_guard():
        yield


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--require-neural-integration",
        action="store_true",
        help="fail neural integration runs on any skip or zero passing tests",
    )


class _RequiredNeuralIntegration:
    def __init__(self) -> None:
        self.skipped: list[str] = []
        self.passed = 0

    def pytest_collectreport(self, report: pytest.CollectReport) -> None:
        if report.skipped:
            self.skipped.append(report.nodeid)

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        if report.skipped:
            self.skipped.append(report.nodeid)
        if report.when == "call" and report.passed:
            self.passed += 1

    def pytest_sessionfinish(self, session: pytest.Session) -> None:
        if self.skipped or not session.testscollected or not self.passed:
            if session.exitstatus == pytest.ExitCode.OK:
                session.exitstatus = pytest.ExitCode.TESTS_FAILED
            reporter = session.config.pluginmanager.get_plugin("terminalreporter")
            if reporter is not None:
                reporter.write_sep(
                    "=",
                    "required neural integration failed: "
                    f"{len(self.skipped)} skips, {session.testscollected} collected, "
                    f"{self.passed} passed",
                    red=True,
                )


def pytest_configure(config: pytest.Config) -> None:
    if config.getoption("--require-neural-integration"):
        if getattr(config.option, "numprocesses", None):
            raise pytest.UsageError("required neural integration must run sequentially")
        config.pluginmanager.register(_RequiredNeuralIntegration())


def _neural_unavailable(message: str, *, required: bool) -> None:
    if required:
        pytest.fail(message)
    pytest.skip(message)


@contextmanager
def _cached_neural_backend(*, required: bool = False) -> Iterator[Any]:
    """Activate cached neural support without fetching; restore the prior facade."""
    for dependency in ("numpy", "onnxruntime", "tokenizers"):
        if importlib.util.find_spec(dependency) is None:
            _neural_unavailable(f"{dependency} not installed (the [neural] extra)", required=required)

    from aegean import data, greek
    from aegean.greek import joint, runtime

    selected = joint._resolve_neural_variant("default")
    assert selected.dataset is not None
    spec = data._REMOTE.get(selected.dataset)
    assert spec is not None, "default neural model is not registered"
    root = data.cache_dir()
    if not data.is_downloaded(spec, root):
        remnants = [
            root / (selected.dataset + suffix)
            for suffix in (".part", ".part.info", ".extract", ".old", ".sha256")
            if (root / (selected.dataset + suffix)).exists()
        ]
        assert not remnants, f"incomplete neural cache entry: {remnants}"
        _neural_unavailable(
            "neural model not cached; run scripts/check_neural_integration.py --provision",
            required=required,
        )

    def no_download(*_args: Any, **_kwargs: Any) -> None:
        pytest.fail("cached-only neural check attempted a download")

    previous_pipeline = runtime.default_pipeline()
    previous_active = joint._ACTIVE
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("PYAEGEAN_ORT_PROVIDERS", "CPUExecutionProvider")
        patch.setattr(data, "_download", no_download)
        try:
            greek.use_neural_pipeline(variant="default")
            model = joint.active()
            assert model is not None, "neural activation did not install a backend"
            yield model
        finally:
            runtime._set_default_pipeline(previous_pipeline)
            joint._ACTIVE = previous_active


@pytest.fixture(scope="module")
def cached_neural_model() -> Iterator[Any]:
    """Optional real-model checks skip absence, while corrupt cached models fail."""
    with _cached_neural_backend() as model:
        yield model


def _uses_tui_pilot(item: pytest.Item) -> bool:
    """True if ``item`` drives a live Textual Pilot app (must share the serial 'tui' xdist group)."""
    import types

    path_text = str(item.fspath)
    if path_text.endswith("test_tui_data.py"):
        return False  # pure-Python adapter unit tests, no Textual Pilot
    if "test_tui_" in path_text or "test_fix_r44_tui" in path_text:
        return True
    fixturenames = getattr(item, "fixturenames", ())
    if any("tui_session" in name for name in fixturenames):
        return True
    fn = getattr(item, "obj", None)
    code = getattr(fn, "__code__", None)
    if code is None:
        return False
    stack = [code]
    while stack:
        co = stack.pop()
        if "run_test" in co.co_names:
            return True
        for const in co.co_consts:
            if isinstance(const, types.CodeType):
                stack.append(const)
    return False


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    for item in items:
        if _uses_tui_pilot(item):
            item.add_marker(pytest.mark.xdist_group("tui"))
