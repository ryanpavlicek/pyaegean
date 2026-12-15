"""Executable Node.js contract tests for the browser frontend (`app.js` + `index.html`).

Executes the actual `src/aegean/browser/static/app.js` client code in Node.js against a
live local `aegean browse` HTTP server on an ephemeral loopback port so real JS bugs
(query serialization, fetch payloads, AbortController cancellation, autocomplete wiring,
and word-cache bounds) cannot slip past syntax-only `node --check`.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

from typing import Any

import pytest

from aegean.browser import _service as svc
from aegean.browser._server import create_server
from aegean.greek import koine as greek_koine
from aegean.greek import lexicon as greek_lsj
from aegean.greek import lexicons as greek_lexicons


@pytest.fixture(autouse=True)
def _isolate_browser_js_lexicon_state() -> Any:
    saved_active = dict(greek_lexicons._ACTIVE)
    saved_lsj = greek_lsj._ACTIVE
    saved_dodson = greek_koine._ACTIVE
    saved_overrides = dict(svc._MANUAL_LEXICON_OVERRIDES)
    try:
        yield
    finally:
        greek_lexicons._ACTIVE.clear()
        greek_lexicons._ACTIVE.update(saved_active)
        greek_lsj._ACTIVE = saved_lsj
        greek_koine._ACTIVE = saved_dodson
        svc._MANUAL_LEXICON_OVERRIDES.clear()
        svc._MANUAL_LEXICON_OVERRIDES.update(saved_overrides)

_REPO_ROOT = Path(__file__).resolve().parents[1]
_STATIC_DIR = _REPO_ROOT / "src" / "aegean" / "browser" / "static"
_APP_JS = _STATIC_DIR / "app.js"
_INDEX_HTML = _STATIC_DIR / "index.html"

# Every user-facing search / filter input in index.html must be wired to live autocomplete.
_EXPECTED_GREEK_AUTOCOMPLETE_IDS: tuple[str, ...] = (
    "search-query-input",
    "syntax-search-input",
    "restore-text-input",
    "sandbox-text",
)
_EXPECTED_CATALOG_AUTOCOMPLETE_IDS: tuple[str, ...] = (
    "quick-jump-input",
    "works-search-input",
    "exp-works-search",
    "exp-author-filter",
    "exp-perseus-search",
    "exp-comm-search",
    "exp-ds-search",
    "corpora-filter",
    "library-filter",
)


def test_index_html_and_app_js_autocomplete_wiring_parity() -> None:
    """All 13 browser search/filter inputs exist in index.html and are bound in the JS modules."""
    html = _INDEX_HTML.read_text(encoding="utf-8")
    js = "\n".join(
        p.read_text(encoding="utf-8")
        for p in sorted([_APP_JS, *(_STATIC_DIR / "js").glob("*.js")])
    )

    html_ids = set(re.findall(r'\bid="([^"]+)"', html))
    for elem_id in _EXPECTED_GREEK_AUTOCOMPLETE_IDS:
        assert elem_id in html_ids, f"missing input #{elem_id} in index.html"
        assert f'attachGreekAutocomplete($("#{elem_id}")' in js, (
            f"input #{elem_id} is not wired to attachGreekAutocomplete in browser JS modules"
        )
    for elem_id in _EXPECTED_CATALOG_AUTOCOMPLETE_IDS:
        assert elem_id in html_ids, f"missing input #{elem_id} in index.html"
        assert f'attachCatalogAutocomplete($("#{elem_id}")' in js, (
            f"input #{elem_id} is not wired to attachCatalogAutocomplete in browser JS modules"
        )


@pytest.mark.skipif(shutil.which("node") is None, reason="node binary not available")
def test_app_js_executes_against_live_browser_server(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Execute the real ES module graph (app.js + js/*.js) in Node.js against a live HTTP server."""
    monkeypatch.setenv("PYAEGEAN_CACHE", str(tmp_path))
    svc._CORPUS_CACHE.clear()
    svc._clear_page_cache()

    server = create_server(host="127.0.0.1", port=0, offline=True, open_browser=False)
    port = server.port

    node_script = r"""
const { pathToFileURL } = require("url");

const baseUrl = process.argv[1];
const appJsPath = process.argv[2];

function makeClassList() {
  const s = new Set();
  return {
    add: (...xs) => xs.forEach((x) => s.add(x)),
    remove: (...xs) => xs.forEach((x) => s.delete(x)),
    toggle: (x, force) => (force === undefined ? (s.has(x) ? s.delete(x) : s.add(x)) : (force ? s.add(x) : s.delete(x))),
    contains: (x) => s.has(x),
  };
}

function makeElem(id) {
  const listeners = new Map();
  const el = {
    id: id || "",
    value: "",
    textContent: "",
    innerHTML: "",
    checked: false,
    disabled: false,
    hidden: false,
    open: false,
    dataset: {},
    style: {},
    classList: makeClassList(),
    children: [],
    options: [],
    selectedIndex: 0,
    scrollTop: 0,
    setAttribute: () => {},
    getAttribute: () => null,
    removeAttribute: () => {},
    appendChild: (c) => { el.children.push(c); return c; },
    replaceChildren: (...cs) => { el.children = [...cs]; },
    insertAdjacentHTML: () => {},
    remove: () => {},
    focus: () => {},
    blur: () => {},
    scrollIntoView: () => {},
    closest: () => null,
    querySelector: (sel) => getBySel(sel),
    querySelectorAll: () => [],
    addEventListener: (ev, fn) => {
      if (!listeners.has(ev)) listeners.set(ev, []);
      listeners.get(ev).push(fn);
    },
    getBoundingClientRect: () => ({ left: 0, top: 0, bottom: 20, width: 200, height: 20 }),
    selectionStart: 0,
    selectionEnd: 0,
    setSelectionRange: () => {},
  };
  return el;
}

const domCache = new Map();
function getBySel(sel) {
  if (!domCache.has(sel)) domCache.set(sel, makeElem(sel));
  return domCache.get(sel);
}

const requestedUrls = [];
const postedBodies = [];
const origFetch = globalThis.fetch;

async function testFetch(url, opts) {
  const full = String(url).startsWith("http") ? String(url) : baseUrl + String(url);
  requestedUrls.push(full);
  if (opts && opts.body) {
    try { postedBodies.push({ url: String(url), body: JSON.parse(opts.body) }); } catch (_) {}
  }
  return origFetch(full, opts);
}

let exported = null;
globalThis.requestAnimationFrame = (fn) => fn();
globalThis.fetch = testFetch;
globalThis.localStorage = { getItem: () => null, setItem: () => {}, removeItem: () => {} };
Object.defineProperty(globalThis, "navigator", {
  value: { clipboard: { writeText: async () => {} } },
  configurable: true,
});
globalThis.window = {
  innerWidth: 1440,
  innerHeight: 900,
  scrollX: 0,
  scrollY: 0,
  addEventListener: () => {},
  location: { origin: baseUrl, href: baseUrl + "/" },
};
globalThis.document = {
  documentElement: makeElem("html"),
  body: makeElem("body"),
  querySelector: (sel) => getBySel(sel),
  querySelectorAll: () => [],
  createElement: (tag) => makeElem(tag),
  createDocumentFragment: () => makeElem("fragment"),
  addEventListener: () => {},
};
globalThis.self = globalThis;
globalThis.__PYAEGEAN_TEST_HOOK__ = (api) => { exported = api; };

(async () => {
  await import(pathToFileURL(appJsPath).href);
  if (!exported) throw new Error("app.js test hook did not register");

  // 1. apiGet MUST serialize query params object into URL query string!
  const catSug = await exported.apiGet("/api/catalog-suggest", { scope: "jump", q: "john", limit: "5" });
  const catUrl = requestedUrls[requestedUrls.length - 1];
  if (!catUrl.includes("scope=jump") || !catUrl.includes("q=john")) {
    throw new Error("apiGet failed to serialize params object: " + catUrl);
  }
  if (!Array.isArray(catSug.suggestions) || catSug.suggestions.length === 0) {
    throw new Error("catalog-suggest returned empty suggestions for 'john'");
  }

  // 2. apiGet on transliterate-suggest with params object returns Greek λόγος
  const trSug = await exported.apiGet("/api/transliterate-suggest", { q: "logos", limit: "5" });
  if (!Array.isArray(trSug.suggestions) || !trSug.suggestions.some((s) => s.greek === "λόγος")) {
    throw new Error("transliterate-suggest did not return λόγος: " + JSON.stringify(trSug));
  }

  // 3. openTarget loads a real passage from live server and populates state.tokensById
  await exported.openTarget("John 1:1-5", { doc: 0, edition: "nestle1904", offset: 0, limit: 100 });
  if (!exported.state.doc || exported.state.orderedTokenIds.length === 0) {
    throw new Error(
      "openTarget failed to populate tokens from live server; canvas=" +
      getBySel("#text-canvas").innerHTML +
      " urls=" + JSON.stringify(requestedUrls)
    );
  }

  // 4. selectToken posts lemma_source, preferred_lexica, and is_biblical to /api/word and caches detail
  const firstId = exported.state.orderedTokenIds[0];
  await exported.selectToken(firstId, { scroll: false });
  const wordPost = postedBodies.find((p) => p.url === "/api/word");
  if (!wordPost || !("lemma_source" in wordPost.body)) {
    throw new Error("selectToken did not forward lemma_source to /api/word");
  }
  if (!Array.isArray(wordPost.body.preferred_lexica) || typeof wordPost.body.is_biblical !== "boolean") {
    throw new Error("selectToken did not forward preferred_lexica/is_biblical to /api/word: " + JSON.stringify(wordPost.body));
  }
  if (exported.state.wordCache.size < 1) {
    throw new Error("selectToken did not populate state.wordCache");
  }

  // 5. safeHref blocks javascript: XSS URLs and allows https://
  if (exported.safeHref("javascript:alert(1)") !== "") {
    throw new Error("safeHref failed to block javascript: URL");
  }
  if (!exported.safeHref("https://logeion.uchicago.edu/logos")) {
    throw new Error("safeHref rejected valid https URL");
  }

  // 6. Rapid superseded openTarget does not throw unhandled AbortError
  const p1 = exported.openTarget("John 1:1-5", { doc: 0, edition: "nestle1904", offset: 0, limit: 50 });
  const p2 = exported.openTarget("John 1:1-3", { doc: 0, edition: "nestle1904", offset: 0, limit: 50 });
  await Promise.all([p1, p2]);

  // 7. Honest Translation banner: unavailable passage NEVER silently hides #translation-banner
  const banner = getBySel("#translation-banner");
  exported.state.customTranslation = null;
  exported.state.offline = false;
  exported.state.showTranslation = true;
  exported.state.doc = {
    blocks: [{ ref: "1.1", translation: "" }],
    translation: {
      available: false,
      reason: "Classical Greek parallel translations are not installed.",
      downloadable_asset: "classical-translations",
      downloadable_label: "Classical Greek English Translations (584 works)",
    },
    context: {
      is_biblical: false,
      lexicon_profile: { label: "Homeric & Epic Greek", recommended: ["autenrieth", "cunliffe"], active: ["autenrieth"] },
    },
  };
  exported.renderTranslationVisibility();
  if (banner.classList.contains("hidden")) {
    throw new Error("renderTranslationVisibility silently hid #translation-banner on missing translation");
  }
  if (!banner.innerHTML.includes("btn-download-trans") || !banner.innerHTML.includes("btn-banner-custom-trans")) {
    throw new Error("missing download/custom buttons in unavailable translation banner: " + banner.innerHTML);
  }

  // 8. Inline translation available shows compact attribution banner
  exported.state.doc.blocks = [{ ref: "1.1", translation: "Sing, goddess, the wrath." }];
  exported.state.doc.translation = {
    available: true,
    source: "Augustus Taber Murray (Perseus Digital Library)",
    license: "CC BY-SA 4.0",
    document_text: "Sing, goddess, the wrath.",
  };
  exported.renderTranslationVisibility();
  if (banner.classList.contains("hidden") || !banner.innerHTML.includes("Augustus Taber Murray")) {
    throw new Error("inline translation attribution banner missing: " + banner.innerHTML);
  }

  // 9. Context-aware renderLexiconTab: non-Biblical hides empty Strong's card, puts Hosted Greek Dictionaries first,
  //    shows lexicon profile badge, and wires data-deactivate-lex on active lexica
  const lexPane = getBySel("#insp-pane-lexicon");
  exported.renderLexiconTab(
    { text: "μῆνιν", lemma: "μῆνις", gloss: "wrath, enduring anger" },
    {
      lemma: "μῆνις",
      strongs: null,
      is_biblical: false,
      active_lexica: ["autenrieth"],
      available_lexica: [
        { id: "autenrieth", name: "Autenrieth", scope: "Homeric", hosted: true },
        { id: "lsj", name: "LSJ", scope: "Classical", hosted: true },
      ],
      lexicon_entries: [{ headword: "μῆνις", lexicon: "autenrieth", body: "wrath" }],
      external_links: [],
    }
  );
  if (lexPane.innerHTML.includes("No Strong's entry matched")) {
    throw new Error("empty Strong's box should be hidden on non-Biblical works");
  }
  if (!lexPane.innerHTML.includes("Homeric &amp; Epic Greek")) {
    throw new Error("lexicon profile badge missing from Hosted Greek Dictionaries card");
  }
  if (!lexPane.innerHTML.includes('data-deactivate-lex="autenrieth"')) {
    throw new Error("active lexicon chip missing data-deactivate-lex attribute");
  }
  if (!lexPane.innerHTML.includes("wrath, enduring anger")) {
    throw new Error("word hero gloss missing on non-Biblical token");
  }

  // 10. Biblical work keeps Strong's card BEFORE Hosted Greek Dictionaries
  exported.state.doc.context.is_biblical = true;
  exported.renderLexiconTab(
    { text: "λόγος", lemma: "λόγος", gloss: "word" },
    {
      lemma: "λόγος",
      strongs: { strongs: "G3056", gloss: "word", definition: "a word, speech" },
      is_biblical: true,
      active_lexica: ["thayer"],
      available_lexica: [{ id: "thayer", name: "Thayer", scope: "NT", hosted: true }],
      lexicon_entries: [],
      external_links: [],
    }
  );
  const idxStrongs = lexPane.innerHTML.indexOf('data-card="strongs"');
  const idxHosted = lexPane.innerHTML.indexOf('data-card="hosted-lexica"');
  if (!(idxStrongs > 0 && idxHosted > idxStrongs)) {
    throw new Error("Biblical renderLexiconTab should place Strong's before Hosted Greek Dictionaries");
  }

  // 11. Side-by-Side two-column translation layout toggle
  const sheet = getBySel("#reading-sheet");
  exported.state.showTranslation = true;
  exported.state.showSideBySide = true;
  exported.syncReadingClasses();
  if (!sheet.classList.contains("side-by-side-on")) {
    throw new Error("syncReadingClasses failed to add side-by-side-on");
  }
  exported.state.showTranslation = false;
  exported.syncReadingClasses();
  if (sheet.classList.contains("side-by-side-on")) {
    throw new Error("syncReadingClasses should remove side-by-side-on when showTranslation is false");
  }

  // 12. Tools popover active-count badge reflects active overlays/tools accurately
  const toolsBadge = getBySel("#more-tools-badge");
  exported.state.showPosColors = true;
  exported.state.showUncertainty = true;
  exported.state.showParallels = false;
  exported.state.showRestore = false;
  exported.syncReadingClasses();
  if (toolsBadge.textContent !== "2" || toolsBadge.classList.contains("hidden")) {
    throw new Error("more-tools-badge did not reflect 2 active tools: " + toolsBadge.textContent);
  }
  exported.state.showPosColors = false;
  exported.state.showUncertainty = false;
  exported.syncReadingClasses();
  if (!toolsBadge.classList.contains("hidden")) {
    throw new Error("more-tools-badge should hide when 0 tools are active");
  }

  // 13. Regression: opening a Greek work from Quick Jump while Library Explorer is open MUST close the explorer
  const explorerEl = getBySel("#library-explorer");
  explorerEl.classList.remove("hidden");
  await exported.openTarget("John 1:1-3", { doc: 0, edition: "nestle1904", offset: 0, limit: 50 });
  if (!explorerEl.classList.contains("hidden")) {
    throw new Error("openTarget failed to hide #library-explorer when opening a work");
  }

  // 14. Opening a lineara:* target routes to Linear A Studio and hides #library-explorer
  const laStudioEl = getBySel("#lineara-studio");
  explorerEl.classList.remove("hidden");
  laStudioEl.classList.add("hidden");
  await exported.openTarget("lineara:HT31");
  if (laStudioEl.classList.contains("hidden")) {
    throw new Error("openTarget('lineara:HT31') failed to open #lineara-studio");
  }
  if (!explorerEl.classList.contains("hidden")) {
    throw new Error("openTarget('lineara:HT31') failed to close #library-explorer");
  }
  exported.closeLinearAStudio();
  if (!laStudioEl.classList.contains("hidden")) {
    throw new Error("closeLinearAStudio failed to hide #lineara-studio");
  }

  // 15. looksLikeLinearAQuery routes tablet IDs cleanly without hijacking Greek/Bible queries
  for (const pos of ["HT31", "HT 31", "APZa<3>", "lineara:HT13", "lineara"]) {
    if (!exported.looksLikeLinearAQuery(pos)) {
      throw new Error("looksLikeLinearAQuery rejected valid Linear A query: " + pos);
    }
  }
  for (const neg of ["ogc003692", "John 1:1-18", "tlg0012.tlg001", "Gen 1:1", "Ph 1:1"]) {
    if (exported.looksLikeLinearAQuery(neg)) {
      throw new Error("looksLikeLinearAQuery hijacked Greek/Bible query: " + neg);
    }
  }

  // 16. fetchLinearAAsset handles offline mode cleanly and never throws ReferenceError on online fetch
  exported.state.offline = true;
  await exported.fetchLinearAAsset("lineara-commentary");
  exported.state.offline = false;
  const prevSandboxFetch = globalThis.fetch;
  globalThis.fetch = async (url, init) => {
    if (String(url).includes("/api/library/fetch")) {
      return {
        ok: true,
        status: 200,
        json: async () => ({ failed: [], library: { items: [], summary: { installed_count: 1, bundled_count: 5, available_count: 0, installed_bytes: 0 } } }),
      };
    }
    return prevSandboxFetch(url, init);
  };
  try {
    await exported.fetchLinearAAsset("lineara-commentary");
    const toastText = getBySel("#toast") ? getBySel("#toast").textContent : "";
    if (String(toastText).includes("ReferenceError") || String(toastText).includes("Download failed")) {
      throw new Error("fetchLinearAAsset failed unexpectedly: " + toastText);
    }
  } finally {
    globalThis.fetch = prevSandboxFetch;
    exported.state.offline = true;
  }

  // 17. Local Greek Translator drawer: guided Setup Card, tier switch, live offline Study Notes, and style+notes draft
  exported.openLocalMTDrawer(true);
  if (!exported.state.showLocalMT) {
    throw new Error("openLocalMTDrawer did not enable state.showLocalMT");
  }
  await exported.loadLocalMTStatus();
  if (!exported.state.localMTStatus || !Array.isArray(exported.state.localMTStatus.models) || exported.state.localMTStatus.models.length !== 4) {
    throw new Error("loadLocalMTStatus did not populate 4 GGUF model specs");
  }
  // When no local server is running, Setup Guide auto-opens and tier toggle updates button + CLI command
  if (!exported.state.localMTSetupOpen) {
    throw new Error("loadLocalMTStatus should auto-open Setup Guide when no local server is running");
  }
  exported.setLocalMTQuant("Q4_K_M");
  if (!String(getBySel("#btn-local-mt-download").textContent).includes("6.9 GB")) {
    throw new Error("setLocalMTQuant('Q4_K_M') did not update download button size label");
  }
  if (!String(getBySel("#local-mt-cli-cmd").textContent).includes("--quant Q4_K_M")) {
    throw new Error("setLocalMTQuant('Q4_K_M') did not update terminal command hint");
  }

  // Live zero-mock Study Notes hit against the real Python /api/translate/local/study-notes route
  getBySel("#local-mt-input").value = "ἐν ἀρχῇ ἦν ὁ λόγος.";
  await exported.runLocalStudyNotes();
  const snOut = getBySel("#local-mt-output");
  if (!snOut || !String(snOut.innerHTML).includes("Plain-English Study Notes") || !String(snOut.innerHTML).includes("Key Words")) {
    throw new Error("runLocalStudyNotes did not render live plain-English Study Notes: " + (snOut ? snOut.innerHTML : "missing"));
  }

  // Output + Style toggles send style & include_notes cleanly
  exported.state.localMTIncludeNotes = true;
  exported.state.localMTStyle = "traditional";
  exported.syncLocalMTControls();
  if (getBySel("#btn-run-local-mt").textContent !== "Translate + Notes") {
    throw new Error("syncLocalMTControls did not update Translate button label for Study Notes mode");
  }

  let capturedLocalMTBody = null;
  const prevFetch2 = globalThis.fetch;
  globalThis.fetch = async (url, init) => {
    if (String(url).includes("/api/translate/local") && init && init.method === "POST") {
      capturedLocalMTBody = JSON.parse(String(init.body || "{}"));
      return {
        ok: true,
        status: 200,
        json: async () => ({
          text: "In the beginning was the Word.",
          exploratory: true,
          provider: "local",
          model: "pyaegean-grc-12b",
          data: {
            style: "traditional",
            study_notes: {
              grammar_highlights: [],
              key_words: [{ form: "λόγος", lemma: "λόγος", gloss: "word, account", grammar: "subject (nominative), singular" }],
              markdown: "Study Notes:\n- `λόγος` (λόγος, 'word, account'): subject (nominative), singular.",
            },
          },
          grounding_runtime: { mode: "grounded", backend: "baseline", lexica: ["dodson"] },
        }),
      };
    }
    return prevFetch2(url, init);
  };
  try {
    getBySel("#local-mt-input").value = "ἐν ἀρχῇ ἦν ὁ λόγος.";
    await exported.runLocalMT();
    const outEl = getBySel("#local-mt-output");
    if (!capturedLocalMTBody || capturedLocalMTBody.style !== "traditional" || capturedLocalMTBody.include_notes !== true) {
      throw new Error("runLocalMT did not send style/include_notes payload: " + JSON.stringify(capturedLocalMTBody));
    }
    if (
      !outEl ||
      !String(outEl.innerHTML).includes("Exploratory Local Draft") ||
      !String(outEl.innerHTML).includes("In the beginning was the Word.") ||
      !String(outEl.innerHTML).includes("Key Words")
    ) {
      throw new Error("runLocalMT did not render exploratory draft + study notes: " + (outEl ? outEl.innerHTML : "missing"));
    }
  } finally {
    globalThis.fetch = prevFetch2;
  }

  console.log(JSON.stringify({
    ok: true,
    catalog_suggestions: catSug.suggestions.length,
    translit_top: trSug.suggestions[0].greek,
    tokens_loaded: exported.state.orderedTokenIds.length,
    word_cache_size: exported.state.wordCache.size,
  }));
})().catch((err) => {
  console.error(err && err.stack ? err.stack : String(err));
  process.exit(1);
});
"""

    try:
        proc = subprocess.run(
            ["node", "-e", node_script, f"http://127.0.0.1:{port}", str(_APP_JS)],
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert proc.returncode == 0, f"Node app.js contract failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
        payload = json.loads(proc.stdout.strip().splitlines()[-1])
        assert payload["ok"] is True
        assert payload["translit_top"] == "λόγος"
        assert payload["tokens_loaded"] > 0
        assert payload["word_cache_size"] >= 1
    finally:
        server.stop()
