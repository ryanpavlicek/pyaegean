/* PyAegean Local Greek Visual Corpus Browser — Native ES Module Entrypoint */

import {
  $,
  apiGet,
  apiPost,
  applyFontSize,
  applyTheme,
  esc,
  renderTranslationVisibility,
  safeHref,
  state,
  syncReadingClasses,
} from "./js/core.js";
import {
  loadLocalMTStatus,
  openLocalMTDrawer,
  runLocalMT,
  runLocalStudyNotes,
  setLocalMTQuant,
  setLocalMTSetupVisible,
  syncLocalMTControls,
} from "./js/drawers.js";
import { bindEvents } from "./js/events.js";
import { renderLexiconTab, selectToken } from "./js/inspector.js";
import { closeLibraryExplorer, openLibraryExplorer } from "./js/library.js";
import { closeLinearAStudio, fetchLinearAAsset, looksLikeLinearAQuery, openLinearAStudio } from "./js/lineara.js";
import { openTarget } from "./js/reading.js";
import { renderCatalog } from "./js/search.js";

// ── Boot Sequence ────────────────────────────────────────────────────────

async function init() {
  try {
    const savedTheme = localStorage.getItem("aegean-browser-theme");
    if (savedTheme === "dark" || savedTheme === "light") applyTheme(savedTheme);
    const savedReviewer = localStorage.getItem("aegean-browser-reviewer");
    if (savedReviewer && savedReviewer.trim()) state.reviewerName = savedReviewer.trim();
    const savedSbs = localStorage.getItem("aegean-browser-side-by-side");
    if (savedSbs === "1") state.showSideBySide = true;
  } catch (_) {}
  applyFontSize();
  bindEvents();
  syncReadingClasses();

  try {
    const [cfg, cat] = await Promise.all([apiGet("/api/config"), apiGet("/api/catalog")]);
    state.offline = Boolean(cfg.offline);
    renderCatalog(cat);
    await openTarget(cfg.initial_target || "John 1:1-18", {
      doc: cfg.initial_doc_index || 0,
      edition: cfg.initial_edition || "nestle1904",
    });
  } catch (err) {
    $("#doc-title").textContent = "Startup Error";
    $("#text-canvas").innerHTML = `<div class="empty-state"><p>${esc(err.message)}</p></div>`;
  }
}

if (typeof globalThis !== "undefined" && typeof globalThis.__PYAEGEAN_TEST_HOOK__ === "function") {
  globalThis.__PYAEGEAN_TEST_HOOK__({
    state,
    apiGet,
    apiPost,
    openTarget,
    openLibraryExplorer,
    closeLibraryExplorer,
    openLinearAStudio,
    closeLinearAStudio,
    openLocalMTDrawer,
    loadLocalMTStatus,
    runLocalMT,
    runLocalStudyNotes,
    setLocalMTQuant,
    setLocalMTSetupVisible,
    syncLocalMTControls,
    fetchLinearAAsset,
    looksLikeLinearAQuery,
    selectToken,
    syncReadingClasses,
    renderTranslationVisibility,
    renderLexiconTab,
    esc,
    safeHref,
  });
}

document.addEventListener("DOMContentLoaded", init);
