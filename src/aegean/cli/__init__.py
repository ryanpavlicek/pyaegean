"""The `aegean` command-line interface: the whole toolkit without writing Python.

Installed by the ``[cli]`` extra (``pip install "pyaegean[cli]"``; typer + rich).
The command tree mirrors the public API:

- corpus commands at the top level: ``info``, ``load``, ``show``, ``search``,
  ``find``, ``query``, ``stats``, ``dispersion``, ``keyness``, ``balance``, ``cite``,
  ``export``, ``combine``, ``import``, ``geo``, ``sign``, ``bridge``, ``plot``,
  plus ``cache`` (the opt-in analysis cache), ``doctor`` (the offline
  environment check), ``quickstart`` (the guided first five minutes),
  ``setup`` (one-stop staged downloader for hosted corpora, lexica, models,
  and syntax databases), ``tui`` (the interactive terminal UI, the ``[tui]``
  extra), ``browse`` (serve the local Greek visual corpus browser),
  ``workbench`` (serve the Linear A Workbench locally), and ``repl`` (the
  interactive shell);
- ``aegean library …``: unified corpus, Biblical bundle, Greek literary work,
  commentary, lexicon, model, and pack manager (``status``, ``packs``, ``list``,
  ``search``, ``info``, ``install``, ``remove``; ``install --all`` runs staged
  setup);
- ``aegean greek …``: the full Greek NLP pipeline (transliterate, normalize → … → parse,
  plus ``pipeline`` and the ``eval`` reproductions), with ``--neural`` /
  ``--treebank`` / … flags standing in for the ``use_*()`` activations;
- ``aegean bible …``: Biblical & Koine Greek specialist tools (``read``,
  ``compare``, ``witnesses``, ``strongs``, ``word-study``, ``search``,
  ``commentary``, ``books``, ``psalm``, ``status``, ``install``);
- ``aegean analyze …``: distance, alignment, cross-script comparison,
  association statistics, morphological clusters, structure census;
- ``aegean bundle …``: portable, SHA-256-verified, license-clean research
  bundles (``create``, ``inspect``, ``verify``, ``extract``, ``hydrate``);
- ``aegean data …``: the fetch-to-store data layer (``fetch``, ``list``,
  ``store``, ``versions``, ``remove``);
- ``aegean db …``: SQLite persistence and background annotation jobs
  (``build``, ``add``, ``index``, ``search``, ``annotate``, ``job-status``);
- ``aegean review …``: the human-in-the-loop round-trip (``export`` a
  reviewable table, ``merge`` multi-reviewer copies, ``apply`` corrections back);
- ``aegean ai …``: the generative layer (exploratory-labeled, key-gated).

Conventions: ``--json`` on every data-producing command for machine-readable
output; a TEXT argument of ``-`` reads stdin; errors are one line on stderr
with exit code 1. This module is imported only by the console script:
``import aegean`` never pulls typer/rich, so the zero-dependency core stays
clean.
"""

from __future__ import annotations

import sys
from typing import Any

__all__ = ["main"]


def main() -> None:
    """Console-script entry point (the ``aegean`` command)."""
    try:
        import typer  # noqa: F401
        import rich  # noqa: F401
    except ModuleNotFoundError:
        print(
            "aegean: the CLI needs the [cli] extra — pip install 'pyaegean[cli]'",
            file=sys.stderr,
        )
        raise SystemExit(1) from None
    try:
        # windows_expand_args globs every argv token against the working directory,
        # so a quoted sign pattern (KU-*) or --glob "*.txt" would mean whatever files
        # happen to sit next to the user. Arguments reach the commands as typed.
        _build_app()(windows_expand_args=False)
    except BrokenPipeError:
        _exit_on_broken_pipe()
    except OSError as exc:
        # Windows surfaces a closed downstream pipe (e.g. ``... | head``) as
        # OSError EINVAL/EPIPE rather than BrokenPipeError; exit quietly like a normal
        # SIGPIPE instead of dumping a traceback for a reader that simply stopped reading.
        import errno

        if exc.errno in (errno.EPIPE, errno.EINVAL):
            _exit_on_broken_pipe()
        raise


def _exit_on_broken_pipe() -> None:
    """Silence the downstream-closed-pipe error and exit, without a flush-time traceback."""
    import os

    try:
        devnull = os.open(os.devnull, os.O_WRONLY)
        os.dup2(devnull, sys.stdout.fileno())
    except OSError:
        pass
    raise SystemExit(0) from None


def _is_interactive_tty() -> bool:
    """Whether stdin and stdout are attached to an interactive terminal."""
    try:
        return bool(sys.stdin.isatty() and sys.stdout.isatty())
    except Exception:
        return False


def _build_app() -> Any:
    import typer

    import aegean

    from . import _browse, _corpus, _doctor, _quickstart, _repl, _search, _tui, _viz, _workbench
    from ._ai import ai_app
    from ._analyze import analyze_app
    from ._bible import bible_app
    from ._bundle import bundle_app
    from ._data import data_app
    from ._db import db_app
    from ._greek import greek_app
    from ._library import library_app, register_setup
    from ._review import review_app

    app = typer.Typer(
        pretty_exceptions_show_locals=False,
        help=(
            "pyaegean from the shell: corpora, library manager, Greek NLP, Biblical/Koine Greek, "
            "analysis, data, research bundles, and the AI layer. Run bare `aegean` in a terminal "
            "for the interactive shell; every data-producing command takes --json."
        ),
        epilog=(
            "Start with: aegean (or aegean repl) · aegean setup --dry-run · aegean quickstart · "
            "aegean info lineara · aegean library · aegean find λόγος nt — docs: https://github.com/ryanpavlicek/pyaegean/wiki"
        ),
        context_settings={"help_option_names": ["-h", "--help"]},
    )

    def _version(value: bool) -> None:
        if value:
            print(f"pyaegean {aegean.__version__}")
            raise typer.Exit()

    def _root(
        ctx: Any,
        version: bool = typer.Option(
            False, "--version", callback=_version, is_eager=True, help="Print the version and exit."
        ),
    ) -> None:
        """pyaegean: Ancient Greek + Aegean scripts, from the command line."""
        if ctx.invoked_subcommand is None:
            if _is_interactive_tty():
                _repl.run_repl(ctx)
            else:
                typer.echo(ctx.get_help())
                raise typer.Exit(0)

    _root.__annotations__["ctx"] = typer.Context
    app.callback(invoke_without_command=True)(_root)

    _browse.register(app)
    _corpus.register(app)
    _search.register(app)
    _doctor.register(app)
    _quickstart.register(app)
    register_setup(app)
    _repl.register(app)
    _tui.register(app)
    _viz.register(app)
    _workbench.register(app)
    app.add_typer(library_app, name="library")
    app.add_typer(greek_app, name="greek")
    app.add_typer(bible_app, name="bible")
    app.add_typer(analyze_app, name="analyze")
    app.add_typer(bundle_app, name="bundle")
    app.add_typer(data_app, name="data")
    app.add_typer(db_app, name="db")
    app.add_typer(ai_app, name="ai")
    app.add_typer(review_app, name="review")
    return app
