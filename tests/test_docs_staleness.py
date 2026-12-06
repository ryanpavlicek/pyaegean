"""Regression guards for public documentation facts and front-door clarity."""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

import aegean
from aegean import data, geo
from aegean.mcp_server import TOOLS


ROOT = Path(__file__).resolve().parents[1]


def _read(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


def _project_version() -> str:
    match = re.search(r'^version = "([^"]+)"$', _read("pyproject.toml"), re.MULTILINE)
    assert match is not None
    return match.group(1)


def _roadmap_items(path: str) -> list[str]:
    text = _read(path)
    section = re.search(r"(?ms)^## Roadmap\n(.*?)(?=^## |\Z)", text)
    assert section is not None
    items = re.findall(r"(?ms)^- (.*?)(?=^- |\Z)", section.group(1))
    return [" ".join(item.split()) for item in items]


def test_package_version_matches_project_version() -> None:
    assert aegean.__version__ == _project_version()


def test_home_is_an_evergreen_front_door() -> None:
    home = _read("wiki/Home.md")
    version = _project_version()

    assert "### New in v" not in home
    assert "## Choose where to start" in home
    assert f"Latest PyPI release: v{version}" in home
    assert "This wiki documents the current release" in home


def test_public_roadmap_copies_do_not_drift() -> None:
    readme_items = _roadmap_items("README.md")

    assert readme_items
    assert _roadmap_items("wiki/Home.md") == readme_items


def test_geography_counts_follow_the_live_gazetteer() -> None:
    coordinates = geo.site_coordinates()
    total = len(coordinates)
    aligned = sum(site.pleiades is not None for site in coordinates.values())
    regions = Counter(site.region for site in coordinates.values())
    geography = _read("wiki/Geography.md")
    candidates = _read("docs/pleiades-candidates.md")

    assert f"len(coords)                       # {total}" in geography
    assert f"**{aligned} of the {total}**" in geography
    assert f"**{aligned} of {total}**" in candidates
    assert f"nine values. The breakdown of the {total}" in geography
    for region, count in regions.items():
        assert f"| `{region}` | {count} |" in geography


def test_registry_and_mcp_counts_are_not_stale() -> None:
    dataset_count = len(data._REMOTE)
    cli_corpora = _read("wiki/CLI-Corpora.md")
    cli_ai = _read("wiki/CLI-AI.md")
    cheatsheet = _read("wiki/CLI-Cheatsheet.md")
    recipes = _read("wiki/Recipes.md")

    assert f"shows all {dataset_count})" in cli_ai
    assert f"currently {dataset_count} entries" in cli_corpora
    assert f"currently {dataset_count} entries" in cheatsheet
    assert f"# {len(TOOLS)} tools:" in recipes


def test_current_release_features_are_not_described_as_previews() -> None:
    readme = _read("README.md")
    home = _read("wiki/Home.md")
    greek_nlp = _read("wiki/Greek-NLP.md")
    version = _project_version()

    assert f"Latest PyPI release: v{version}" in readme
    assert f"Available in v{version}" in greek_nlp
    for stale_phrase in (
        "main-branch preview",
        "main branch preview",
        f"not in PyPI v{version}",
    ):
        assert stale_phrase not in "\n".join((readme, home, greek_nlp))
    assert "for **180 bundled documents** total" in readme
    assert "(**180 documents** total)" in home


def test_front_door_prose_avoids_competitive_hype() -> None:
    """Allow factual, registry-backed benchmark claims while blocking unverifiable
    priority boasts or phrasing that disparages other projects."""
    paths = [
        "README.md",
        "docs/index.md",
        "wiki/Home.md",
        "wiki/Greek-NLP.md",
        "wiki/Benchmarks.md",
        "wiki/FAQ.md",
    ]
    prose = "\n".join(_read(path).lower() for path in paths)

    assert "first honest" not in prose
    assert "first anywhere" not in prose


def test_mkdocs_excludes_local_planning_documents_generically() -> None:
    config = _read("mkdocs.yml")

    assert "*ROADMAP*.md" in config
    assert "*PLAN*.md" in config


def test_pages_methodology_is_substantive_and_self_contained() -> None:
    methodology = _read("docs/methodology.md")

    assert len(methodology.splitlines()) >= 150
    for heading in (
        "## Source data and editorial evidence",
        "## Greek analysis methods",
        "### Evaluation protocol",
        "## Aegean-script analysis",
        "## Grounded translation and generative AI",
        "## Claims, review, and reproduction",
    ):
        assert heading in methodology
    assert "documented in the workbench `docs/METHODOLOGY.md`" not in methodology


def test_public_docs_and_docstrings_avoid_prose_em_dashes_and_filler() -> None:
    """Keep public markdown prose and API docstrings free of em-dash habits and filler."""
    import ast

    em_dash = re.compile(r" — |—(?=[A-Za-z])")
    filler = re.compile(
        r"\b(?:comprehensive|seamless\w*|leverage\w*|delve\w*|tapestry|holistic|"
        r"cutting[- ]edge|streamline\w*|empower\w*|unlock\w*|foster\w*|pivotal|"
        r"crucial\w*|meticulous\w*|first[- ]class|production[- ]grade|battle[- ]tested|"
        r"effortless\w*|turnkey|flagship|zero[- ]friction|purpose[- ]built)\b",
        re.I,
    )

    def _is_private_doc(path: Path) -> bool:
        rel = path.relative_to(ROOT).as_posix()
        name = path.name
        return "inquiries/" in rel or "ROADMAP" in name or "PLAN" in name

    def _strip_fences_and_inline_code(text: str) -> str:
        # Blank fenced code blocks while preserving line numbers.
        out: list[str] = []
        in_code = False
        for line in text.splitlines():
            if line.strip().startswith("```"):
                in_code = not in_code
                out.append("")
                continue
            out.append("" if in_code else line)
        joined = "\n".join(out)
        # Blank double- and single-backtick code spans (including spans wrapped across lines), preserving newlines.
        return re.sub(
            r"``[^`]+``|`[^`]+`",
            lambda m: "\n" * m.group(0).count("\n"),
            joined,
        )

    md_files = (
        [ROOT / "README.md", ROOT / "CONTRIBUTING.md"]
        + sorted((ROOT / "wiki").rglob("*.md"))
        + sorted(p for p in (ROOT / "docs").rglob("*.md") if not _is_private_doc(p))
        + sorted((ROOT / "review").rglob("*.md"))
    )
    md_violations: list[str] = []
    for path in md_files:
        cleaned = _strip_fences_and_inline_code(path.read_text(encoding="utf-8"))
        for lineno, line in enumerate(cleaned.splitlines(), 1):
            if not line.lstrip().startswith(("|", "#")) and "⏑" not in line:
                if em_dash.search(line):
                    md_violations.append(f"{path.relative_to(ROOT)}:{lineno} em-dash")
            match = filler.search(line)
            if match:
                md_violations.append(f"{path.relative_to(ROOT)}:{lineno} {match.group(0)!r}")
    assert not md_violations, f"prose style violations in markdown: {md_violations[:10]}"

    ds_violations: list[str] = []
    for path in sorted((ROOT / "src" / "aegean").rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            ds = ast.get_docstring(node, clean=True)
            if not ds:
                continue
            owner = getattr(node, "name", "<module>")
            for line in ds.splitlines():
                if "⏑" in line:
                    continue
                outside_code = re.sub(r"``[^`]+``|`[^`]+`", "", line)
                if "—" in outside_code and not re.search(r'"[^"]*—[^"]*"', outside_code):
                    ds_violations.append(f"{path.relative_to(ROOT)}:{owner} em-dash")
                match = filler.search(outside_code)
                if match:
                    ds_violations.append(f"{path.relative_to(ROOT)}:{owner} {match.group(0)!r}")
    assert not ds_violations, f"prose style violations in docstrings: {ds_violations[:10]}"

