/* PyAegean Browser — Tab switching, event wiring, autocomplete & shortcuts */

import {
  $,
  $$,
  apiGet,
  apiPost,
  applyFontSize,
  esc,
  renderTranslationVisibility,
  showToast,
  state,
  syncFocusModeButton,
  syncReadingClasses,
  toggleFocusMode,
  toggleTheme,
  ui,
} from "./core.js";
import {
  activePassageForParallels,
  cancelLocalMT,
  fillLocalMTFromDoc,
  loadLocalMTStatus,
  loadRestoreStatus,
  registerLocalMTOllama,
  runLocalMT,
  runLocalStudyNotes,
  runParallels,
  runRestore,
  setLocalMTQuant,
  setLocalMTSetupVisible,
  startLocalMTDownload,
  syncLocalMTControls,
} from "./drawers.js";
import { clearLemmaHighlight, selectToken } from "./inspector.js";
import {
  closeAllPopovers,
  closeLibraryExplorer,
  expCommState,
  expDsState,
  expPerseusState,
  expWorksState,
  loadExplorerOverview,
  loadExplorerPerseus,
  loadExplorerSetupPlan,
  loadExplorerWorks,
  loadLibrary,
  openLibraryExplorer,
  renderExplorerAuthorsRail,
  renderExplorerCommentaries,
  renderExplorerDatasets,
  renderExplorerTraditions,
  renderLibraryItems,
  switchExplorerTab,
  switchLibraryView,
  toggleLibraryExplorer,
} from "./library.js";
import {
  closeLinearALightbox,
  closeLinearAStudio,
  fetchLinearAAsset,
  filterLinearABySign,
  linearaState,
  loadLinearADetail,
  loadLinearASearch,
  looksLikeLinearAQuery,
  openLinearALightbox,
  openLinearAStudio,
  renderLinearADetail,
  renderLinearAGallery,
  renderLinearASigns,
  switchLinearATab,
  toggleLinearAStudio,
} from "./lineara.js";
import {
  openTarget,
  renderDocument,
  renderSyntaxSvg,
  runScansion,
  triggerExport,
} from "./reading.js";
import {
  loadEmbedStatus,
  loadWorksPage,
  renderCorporaList,
  runSearch,
  runSyntaxSearch,
  switchSearchMode,
  updateSearchEmbedHint,
} from "./search.js";

// ── Tabs & Event Wiring ──────────────────────────────────────────────────

export function switchNavTab(tabId) {
  $$(".nav-tab").forEach((b) => {
    const active = b.dataset.nav === tabId;
    b.classList.toggle("active", active);
    b.setAttribute("aria-selected", String(active));
  });
  $$(".nav-pane").forEach((p) => p.classList.toggle("active", p.id === `nav-pane-${tabId}`));
  if (tabId === "works" && !$("#works-list").children.length) loadWorksPage();
  if (tabId === "library" && !ui.cachedLibrary) loadLibrary();
}

export function switchInspectorTab(tabId) {
  $$(".insp-tab").forEach((b) => {
    const active = b.dataset.insp === tabId;
    b.classList.toggle("active", active);
    b.setAttribute("aria-selected", String(active));
  });
  $$(".insp-pane").forEach((p) => p.classList.toggle("active", p.id === `insp-pane-${tabId}`));
}

function setDiagramMode(mode) {
  state.diagramMode = mode === "clause" ? "clause" : "arcs";
  $$("[data-diagram-mode]").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.diagramMode === state.diagramMode);
  });
  if (state.selectedTokenId !== null && state.doc) {
    const tok = state.tokensById.get(state.selectedTokenId);
    if (tok) renderSyntaxSvg(state.doc.sentences[tok.sentence_index], tok.id);
  }
}

export function bindEvents() {
  // Sidebar & Inspector tabs
  $$(".nav-tab").forEach((b) => b.addEventListener("click", () => switchNavTab(b.dataset.nav)));
  $$(".insp-tab").forEach((b) => b.addEventListener("click", () => switchInspectorTab(b.dataset.insp)));

  // Collapse & Focus toggles
  $("#btn-toggle-sidebar").addEventListener("click", () => {
    $("#workspace").classList.toggle("sidebar-collapsed");
    syncFocusModeButton();
  });
  $("#btn-toggle-inspector").addEventListener("click", () => {
    $("#workspace").classList.toggle("inspector-collapsed");
    syncFocusModeButton();
  });
  if ($("#btn-focus-mode")) $("#btn-focus-mode").addEventListener("click", toggleFocusMode);
  $("#btn-theme").addEventListener("click", toggleTheme);
  if ($("#btn-shortcuts")) {
    $("#btn-shortcuts").addEventListener("click", () => $("#shortcuts-modal").classList.remove("hidden"));
  }
  if ($("#btn-close-shortcuts")) {
    $("#btn-close-shortcuts").addEventListener("click", () => $("#shortcuts-modal").classList.add("hidden"));
  }
  if ($("#shortcuts-modal")) {
    $("#shortcuts-modal").addEventListener("click", (e) => {
      if (e.target === $("#shortcuts-modal")) $("#shortcuts-modal").classList.add("hidden");
    });
  }
  if ($("#reading-sheet")) {
    $("#reading-sheet").addEventListener("scroll", () => $("#word-tooltip").classList.add("hidden"), { passive: true });
  }

  // Quick jump bar (Greek passages/works OR Linear A tablet IDs)
  $("#quick-jump-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const val = $("#quick-jump-input").value.trim();
    if (!val) return;
    if (looksLikeLinearAQuery(val)) {
      try {
        const res = await apiGet(`/api/lineara/resolve?q=${encodeURIComponent(val)}`);
        if (res && res.id) {
          await openLinearAStudio(res.id);
          return;
        }
      } catch (_) {}
    }
    openTarget(val, { doc: 0 });
  });

  // Corpora filter
  $("#corpora-filter").addEventListener("input", (e) => renderCorporaList(e.target.value));

  // Bible pane
  $("#btn-open-nt").addEventListener("click", () => {
    const bk = $("#nt-book-select").value;
    const ref = $("#nt-ref-input").value.trim();
    const ed = $("#nt-edition-select").value;
    openTarget(`nt:${bk}${ref ? " " + ref : ""}`, { edition: ed });
  });
  $("#btn-open-lxx").addEventListener("click", () => {
    const bk = $("#lxx-book-select").value;
    const ref = $("#lxx-ref-input").value.trim();
    const num = $("#lxx-num-select").value;
    openTarget(`lxx:${bk}${ref ? " " + ref : ""}`, { numbering: num });
  });

  const updatePsalm = async () => {
    const n = Number($("#psalm-num-input").value || 23);
    const dir = $("#psalm-dir-select").value;
    try {
      const res = await apiGet(`/api/bible/psalm?number=${n}&direction=${dir}`);
      const label = dir === "mt_to_lxx" ? `MT Psalm ${n} → LXX Psalm ${res.mapped.join(", ")}` : `LXX Psalm ${n} → MT Psalm ${res.mapped.join(", ")}`;
      $("#psalm-result").textContent = label;
    } catch (err) {
      $("#psalm-result").textContent = err.message;
    }
  };
  $("#psalm-num-input").addEventListener("input", updatePsalm);
  $("#psalm-dir-select").addEventListener("change", updatePsalm);

  // 3,844 works catalog
  let worksTimer = null;
  $("#works-collection-select").addEventListener("change", () => {
    state.worksOffset = 0;
    loadWorksPage();
  });
  $("#works-search-input").addEventListener("input", () => {
    clearTimeout(worksTimer);
    worksTimer = setTimeout(() => {
      state.worksOffset = 0;
      loadWorksPage();
    }, 180);
  });
  $("#btn-works-prev").addEventListener("click", () => {
    state.worksOffset = Math.max(0, state.worksOffset - state.worksLimit);
    loadWorksPage();
  });
  $("#btn-works-next").addEventListener("click", () => {
    state.worksOffset += state.worksLimit;
    loadWorksPage();
  });

  // Search (Text FTS5, Semantic/Hybrid & Structural Syntax) & Library
  $("#search-form").addEventListener("submit", runSearch);
  if ($("#search-mode-select")) {
    $("#search-mode-select").addEventListener("change", () => {
      if (!state.embedStatus) loadEmbedStatus();
      updateSearchEmbedHint();
    });
  }
  $$("[data-search-mode]").forEach((btn) => {
    btn.addEventListener("click", () => switchSearchMode(btn.dataset.searchMode));
  });
  if ($("#syntax-search-form")) {
    $("#syntax-search-form").addEventListener("submit", runSyntaxSearch);
  }
  if ($("#syntax-search-target")) {
    $("#syntax-search-target").addEventListener("change", (e) => {
      const isLocal = e.target.value === "local";
      $("#syntax-search-path").classList.toggle("hidden", !isLocal);
      if (isLocal && !$("#syntax-search-path").value.trim() && state.doc && state.doc.context && state.doc.context.source_db_path) {
        $("#syntax-search-path").value = state.doc.context.source_db_path;
      }
    });
  }
  $$("[data-syntax-preset]").forEach((btn) => {
    btn.addEventListener("click", () => {
      $("#syntax-search-input").value = btn.dataset.syntaxPreset || "";
      runSyntaxSearch();
    });
  });

  $("#btn-refresh-library").addEventListener("click", loadLibrary);
  $("#library-filter").addEventListener("input", (e) => renderLibraryItems(e.target.value));
  $$("[data-lib-view]").forEach((btn) => {
    btn.addEventListener("click", () => switchLibraryView(btn.dataset.libView));
  });
  $$("[data-lib-status]").forEach((btn) => {
    btn.addEventListener("click", () => {
      ui.libStatusFilter = btn.dataset.libStatus || "all";
      $$("[data-lib-status]").forEach((p) => p.classList.toggle("active", p === btn));
      renderLibraryItems($("#library-filter").value);
    });
  });

  // Collapsible Full-Width Library Explorer
  if ($("#btn-explore-library")) {
    $("#btn-explore-library").addEventListener("click", () => toggleLibraryExplorer());
  }

  // Native Linear A Archive Studio
  if ($("#btn-lineara-archive")) {
    $("#btn-lineara-archive").addEventListener("click", () => toggleLinearAStudio());
  }
  if ($("#btn-la-close")) {
    $("#btn-la-close").addEventListener("click", closeLinearAStudio);
  }
  if ($("#btn-la-fetch-images")) {
    $("#btn-la-fetch-images").addEventListener("click", () => fetchLinearAAsset("lineara-images"));
  }
  if ($("#btn-la-fetch-commentary")) {
    $("#btn-la-fetch-commentary").addEventListener("click", () => fetchLinearAAsset("lineara-commentary"));
  }
  $$(".la-tab").forEach((btn) => {
    btn.addEventListener("click", () => switchLinearATab(btn.dataset.laTab));
  });
  if ($("#la-search-input")) {
    $("#la-search-input").addEventListener("input", (e) => {
      linearaState.query = e.target.value;
      linearaState.page = 1;
      if (ui.linearaSearchTimer) clearTimeout(ui.linearaSearchTimer);
      ui.linearaSearchTimer = setTimeout(() => loadLinearASearch(), 180);
    });
    $("#la-search-input").addEventListener("keydown", (e) => {
      if (e.key === "Enter") {
        if (ui.linearaSearchTimer) clearTimeout(ui.linearaSearchTimer);
        linearaState.query = e.target.value;
        linearaState.page = 1;
        loadLinearASearch();
      }
    });
  }
  for (const [selId, key] of [
    ["#la-filter-site", "site"],
    ["#la-filter-support", "support"],
    ["#la-filter-period", "period"],
    ["#la-filter-scribe", "scribe"],
    ["#la-filter-sort", "sort"],
  ]) {
    const el = $(selId);
    if (el) {
      el.addEventListener("change", () => {
        linearaState[key] = el.value;
        linearaState.page = 1;
        loadLinearASearch();
      });
    }
  }
  if ($("#la-filter-has-img")) {
    $("#la-filter-has-img").addEventListener("change", (e) => {
      linearaState.hasImagery = !!e.target.checked;
      linearaState.page = 1;
      loadLinearASearch();
    });
  }
  if ($("#la-filter-has-comm")) {
    $("#la-filter-has-comm").addEventListener("change", (e) => {
      linearaState.hasCommentary = !!e.target.checked;
      linearaState.page = 1;
      loadLinearASearch();
    });
  }
  if ($("#btn-la-reset")) {
    $("#btn-la-reset").addEventListener("click", () => {
      linearaState.query = "";
      linearaState.site = "";
      linearaState.support = "";
      linearaState.period = "";
      linearaState.scribe = "";
      linearaState.sign = "";
      linearaState.sort = "id";
      linearaState.hasImagery = false;
      linearaState.hasCommentary = false;
      linearaState.page = 1;
      if ($("#la-search-input")) $("#la-search-input").value = "";
      if ($("#la-filter-site")) $("#la-filter-site").value = "";
      if ($("#la-filter-support")) $("#la-filter-support").value = "";
      if ($("#la-filter-period")) $("#la-filter-period").value = "";
      if ($("#la-filter-scribe")) $("#la-filter-scribe").value = "";
      if ($("#la-filter-sort")) $("#la-filter-sort").value = "id";
      if ($("#la-filter-has-img")) $("#la-filter-has-img").checked = false;
      if ($("#la-filter-has-comm")) $("#la-filter-has-comm").checked = false;
      loadLinearASearch();
    });
  }
  if ($("#la-active-chips")) {
    $("#la-active-chips").addEventListener("click", (e) => {
      const btn = e.target.closest("[data-la-clear]");
      if (!btn) return;
      const key = btn.dataset.laClear;
      if (key === "hasImagery" || key === "hasCommentary") {
        linearaState[key] = false;
        const chk = $(key === "hasImagery" ? "#la-filter-has-img" : "#la-filter-has-comm");
        if (chk) chk.checked = false;
      } else {
        linearaState[key] = "";
        const map = { query: "#la-search-input", site: "#la-filter-site", support: "#la-filter-support", period: "#la-filter-period", scribe: "#la-filter-scribe" };
        if (map[key] && $(map[key])) $(map[key]).value = "";
      }
      linearaState.page = 1;
      loadLinearASearch();
    });
  }
  if ($("#btn-la-prev")) {
    $("#btn-la-prev").addEventListener("click", () => {
      if (linearaState.page > 1) {
        linearaState.page -= 1;
        loadLinearASearch();
      }
    });
  }
  if ($("#btn-la-next")) {
    $("#btn-la-next").addEventListener("click", () => {
      if (linearaState.page < linearaState.totalPages) {
        linearaState.page += 1;
        loadLinearASearch();
      }
    });
  }
  if ($("#btn-la-gal-prev")) {
    $("#btn-la-gal-prev").addEventListener("click", () => {
      if (linearaState.page > 1) {
        linearaState.page -= 1;
        loadLinearASearch();
      }
    });
  }
  if ($("#btn-la-gal-next")) {
    $("#btn-la-gal-next").addEventListener("click", () => {
      if (linearaState.page < linearaState.totalPages) {
        linearaState.page += 1;
        loadLinearASearch();
      }
    });
  }
  $$("[data-la-gal-mode]").forEach((btn) => {
    btn.addEventListener("click", () => {
      ui.linearaGalleryMode = btn.dataset.laGalMode || "facsimile";
      $$("[data-la-gal-mode]").forEach((b) => b.classList.toggle("active", b === btn));
      renderLinearAGallery({
        total: linearaState.total,
        page: linearaState.page,
        total_pages: linearaState.totalPages,
        imagery_installed: !!(ui.linearaOverview && ui.linearaOverview.imagery && ui.linearaOverview.imagery.installed),
        items: linearaState.items,
      });
    });
  });
  if ($("#la-list-items")) {
    $("#la-list-items").addEventListener("click", (e) => {
      const row = e.target.closest("[data-la-select]");
      if (row) loadLinearADetail(row.dataset.laSelect);
    });
  }
  if ($("#la-gallery-grid")) {
    $("#la-gallery-grid").addEventListener("click", (e) => {
      const card = e.target.closest("[data-la-open-detail]");
      if (card) {
        const targetId = card.dataset.laOpenDetail;
        switchLinearATab("manuscripts", { skipFetch: true });
        loadLinearASearch();
        loadLinearADetail(targetId);
      }
    });
  }
  if ($("#la-gallery-banner")) {
    $("#la-gallery-banner").addEventListener("click", (e) => {
      const dl = e.target.closest("[data-la-download]");
      if (dl) fetchLinearAAsset(dl.dataset.laDownload);
    });
  }
  if ($("#la-detail-pane")) {
    $("#la-detail-pane").addEventListener("click", (e) => {
      const dl = e.target.closest("[data-la-download]");
      if (dl) {
        fetchLinearAAsset(dl.dataset.laDownload);
        return;
      }
      const pm = e.target.closest("[data-la-plate-mode]");
      if (pm) {
        ui.linearaPlateMode = pm.dataset.laPlateMode || "both";
        renderLinearADetail(ui.linearaDetail);
        return;
      }
      const zoom = e.target.closest("[data-la-zoom]");
      if (zoom) {
        openLinearALightbox(zoom.dataset.laZoom, zoom.dataset.laZoomCap, zoom.dataset.laZoomPhoto === "1");
        return;
      }
      const jump = e.target.closest("[data-la-jump], [data-la-id]");
      if (jump) {
        const tid = jump.dataset.laJump || jump.dataset.laId;
        if (tid) loadLinearADetail(tid);
        return;
      }
      const signBtn = e.target.closest("[data-la-filter-sign]");
      if (signBtn) {
        filterLinearABySign(signBtn.dataset.laFilterSign);
        return;
      }
      const tokBtn = e.target.closest("[data-la-search-tok]");
      if (tokBtn && !tokBtn.disabled) {
        linearaState.query = tokBtn.dataset.laSearchTok || "";
        linearaState.page = 1;
        if ($("#la-search-input")) $("#la-search-input").value = linearaState.query;
        loadLinearASearch();
      }
    });
    $("#la-detail-pane").addEventListener("change", (e) => {
      if (e.target && e.target.id === "la-toggle-glosses") {
        ui.linearaShowGlosses = !!e.target.checked;
        renderLinearADetail(ui.linearaDetail);
      }
    });
  }
  if ($("#la-sign-search")) {
    $("#la-sign-search").addEventListener("input", () => renderLinearASigns());
  }
  $$("[data-la-sign-kind]").forEach((btn) => {
    btn.addEventListener("click", () => {
      ui.linearaSignKind = btn.dataset.laSignKind || "all";
      $$("[data-la-sign-kind]").forEach((b) => b.classList.toggle("active", b === btn));
      renderLinearASigns();
    });
  });
  if ($("#la-signs-grid")) {
    $("#la-signs-grid").addEventListener("click", (e) => {
      const card = e.target.closest("[data-la-filter-sign]");
      if (card) filterLinearABySign(card.dataset.laFilterSign);
    });
  }
  if ($("#btn-la-lightbox-close")) {
    $("#btn-la-lightbox-close").addEventListener("click", closeLinearALightbox);
  }
  if ($("#la-lightbox")) {
    $("#la-lightbox").addEventListener("click", (e) => {
      if (e.target === $("#la-lightbox")) closeLinearALightbox();
    });
  }
  if ($("#btn-expand-library")) {
    $("#btn-expand-library").addEventListener("click", () => openLibraryExplorer("traditions"));
  }
  if ($("#btn-expand-works")) {
    $("#btn-expand-works").addEventListener("click", () => openLibraryExplorer("works"));
  }
  if ($("#btn-explorer-close")) {
    $("#btn-explorer-close").addEventListener("click", closeLibraryExplorer);
  }
  if ($("#btn-explorer-refresh")) {
    $("#btn-explorer-refresh").addEventListener("click", () => loadExplorerOverview());
  }
  $$(".exp-tab").forEach((btn) => {
    btn.addEventListener("click", () => switchExplorerTab(btn.dataset.expTab));
  });
  if ($("#btn-exp-clear-shelf")) {
    $("#btn-exp-clear-shelf").addEventListener("click", () => {
      ui.explorerSelectedShelf = null;
      renderExplorerTraditions();
    });
  }
  if ($("#btn-exp-shelf-all-ds")) {
    $("#btn-exp-shelf-all-ds").addEventListener("click", () => {
      expDsState.shelf = ui.explorerSelectedShelf || "all";
      if ($("#exp-ds-shelf")) $("#exp-ds-shelf").value = expDsState.shelf;
      switchExplorerTab("datasets");
    });
  }

  // Explorer: Authors & 3,844 Works filters
  let expWorksTimer = null;
  if ($("#exp-works-search")) {
    $("#exp-works-search").addEventListener("input", (e) => {
      expWorksState.query = e.target.value.trim();
      expWorksState.offset = 0;
      clearTimeout(expWorksTimer);
      expWorksTimer = setTimeout(loadExplorerWorks, 160);
    });
  }
  if ($("#exp-works-collection")) {
    $("#exp-works-collection").addEventListener("change", (e) => {
      expWorksState.collection = e.target.value;
      expWorksState.author = "";
      expWorksState.offset = 0;
      renderExplorerAuthorsRail();
      loadExplorerWorks();
    });
  }
  if ($("#exp-works-period")) {
    $("#exp-works-period").addEventListener("change", (e) => {
      expWorksState.period = e.target.value;
      expWorksState.author = "";
      expWorksState.offset = 0;
      renderExplorerAuthorsRail();
      loadExplorerWorks();
    });
  }
  if ($("#exp-works-sort")) {
    $("#exp-works-sort").addEventListener("change", (e) => {
      expWorksState.sort = e.target.value;
      expWorksState.offset = 0;
      loadExplorerWorks();
    });
  }
  if ($("#exp-works-installed")) {
    $("#exp-works-installed").addEventListener("change", (e) => {
      expWorksState.installedOnly = Boolean(e.target.checked);
      expWorksState.offset = 0;
      loadExplorerWorks();
    });
  }
  if ($("#exp-author-filter")) {
    $("#exp-author-filter").addEventListener("input", (e) => {
      expWorksState.authorSearch = e.target.value;
      renderExplorerAuthorsRail();
    });
  }
  if ($("#btn-exp-works-reset")) {
    $("#btn-exp-works-reset").addEventListener("click", () => {
      expWorksState.collection = "";
      expWorksState.period = "";
      expWorksState.author = "";
      expWorksState.letter = "";
      expWorksState.query = "";
      expWorksState.installedOnly = false;
      expWorksState.sort = "tokens_desc";
      expWorksState.offset = 0;
      expWorksState.authorSearch = "";
      if ($("#exp-works-search")) $("#exp-works-search").value = "";
      if ($("#exp-works-collection")) $("#exp-works-collection").value = "";
      if ($("#exp-works-period")) $("#exp-works-period").value = "";
      if ($("#exp-works-sort")) $("#exp-works-sort").value = "tokens_desc";
      if ($("#exp-works-installed")) $("#exp-works-installed").checked = false;
      if ($("#exp-author-filter")) $("#exp-author-filter").value = "";
      renderExplorerAuthorsRail();
      loadExplorerWorks();
    });
  }
  if ($("#btn-exp-works-prev")) {
    $("#btn-exp-works-prev").addEventListener("click", () => {
      expWorksState.offset = Math.max(0, expWorksState.offset - expWorksState.limit);
      loadExplorerWorks();
    });
  }
  if ($("#btn-exp-works-next")) {
    $("#btn-exp-works-next").addEventListener("click", () => {
      expWorksState.offset += expWorksState.limit;
      loadExplorerWorks();
    });
  }

  // Explorer: Commentaries filters
  if ($("#exp-comm-search")) {
    $("#exp-comm-search").addEventListener("input", (e) => {
      expCommState.query = e.target.value;
      renderExplorerCommentaries();
    });
  }
  if ($("#exp-comm-author")) {
    $("#exp-comm-author").addEventListener("change", (e) => {
      expCommState.author = e.target.value;
      renderExplorerCommentaries();
    });
  }
  if ($("#exp-comm-book")) {
    $("#exp-comm-book").addEventListener("change", (e) => {
      expCommState.book = e.target.value;
      renderExplorerCommentaries();
    });
  }

  // Explorer: Perseus & First1KGreek filters
  let expPerseusTimer = null;
  if ($("#exp-perseus-search")) {
    $("#exp-perseus-search").addEventListener("input", (e) => {
      expPerseusState.query = e.target.value.trim();
      expPerseusState.offset = 0;
      clearTimeout(expPerseusTimer);
      expPerseusTimer = setTimeout(loadExplorerPerseus, 160);
    });
  }
  $$("[data-p-source]").forEach((btn) => {
    btn.addEventListener("click", () => {
      expPerseusState.source = btn.dataset.pSource || "";
      expPerseusState.offset = 0;
      $$("[data-p-source]").forEach((p) => p.classList.toggle("active", p === btn));
      loadExplorerPerseus();
    });
  });
  if ($("#exp-perseus-installed")) {
    $("#exp-perseus-installed").addEventListener("change", (e) => {
      expPerseusState.installedOnly = Boolean(e.target.checked);
      expPerseusState.offset = 0;
      loadExplorerPerseus();
    });
  }
  if ($("#btn-exp-perseus-prev")) {
    $("#btn-exp-perseus-prev").addEventListener("click", () => {
      expPerseusState.offset = Math.max(0, expPerseusState.offset - expPerseusState.limit);
      loadExplorerPerseus();
    });
  }
  if ($("#btn-exp-perseus-next")) {
    $("#btn-exp-perseus-next").addEventListener("click", () => {
      expPerseusState.offset += expPerseusState.limit;
      loadExplorerPerseus();
    });
  }

  // Explorer: All Datasets filters
  if ($("#exp-ds-search")) {
    $("#exp-ds-search").addEventListener("input", (e) => {
      expDsState.query = e.target.value;
      renderExplorerDatasets();
    });
  }
  if ($("#exp-ds-shelf")) {
    $("#exp-ds-shelf").addEventListener("change", (e) => {
      expDsState.shelf = e.target.value || "all";
      renderExplorerDatasets();
    });
  }
  if ($("#exp-ds-license")) {
    $("#exp-ds-license").addEventListener("change", (e) => {
      expDsState.license = e.target.value || "all";
      renderExplorerDatasets();
    });
  }
  if ($("#exp-ds-sort")) {
    $("#exp-ds-sort").addEventListener("change", (e) => {
      expDsState.sort = e.target.value || "default";
      renderExplorerDatasets();
    });
  }
  $$("[data-exp-status]").forEach((btn) => {
    btn.addEventListener("click", () => {
      expDsState.status = btn.dataset.expStatus || "all";
      $$("[data-exp-status]").forEach((p) => p.classList.toggle("active", p === btn));
      renderExplorerDatasets();
    });
  });

  // Document toolbar controls
  $("#doc-switcher").addEventListener("change", (e) => {
    openTarget(state.currentParams.target, { ...state.currentParams, doc: Number(e.target.value), offset: 0 });
  });
  $("#edition-switcher").addEventListener("change", (e) => {
    openTarget(state.currentParams.target, { ...state.currentParams, edition: e.target.value, offset: 0 });
  });
  $("#btn-page-prev").addEventListener("click", () => {
    const nextOff = Math.max(0, (state.currentParams.offset || 0) - (state.currentParams.limit || 500));
    openTarget(state.currentParams.target, { ...state.currentParams, offset: nextOff });
  });
  $("#btn-page-next").addEventListener("click", () => {
    const nextOff = (state.currentParams.offset || 0) + (state.currentParams.limit || 500);
    openTarget(state.currentParams.target, { ...state.currentParams, offset: nextOff });
  });

  // Reading toggles
  $("#toggle-interlinear").addEventListener("click", () => {
    state.showInterlinear = !state.showInterlinear;
    syncReadingClasses();
  });
  $("#toggle-translation").addEventListener("click", () => {
    state.showTranslation = !state.showTranslation;
    syncReadingClasses();
  });
  if ($("#toggle-side-by-side")) {
    $("#toggle-side-by-side").addEventListener("click", () => {
      state.showSideBySide = !state.showSideBySide;
      if (state.showSideBySide && !state.showTranslation) state.showTranslation = true;
      try { localStorage.setItem("aegean-browser-side-by-side", state.showSideBySide ? "1" : "0"); } catch (_) {}
      syncReadingClasses();
    });
  }
  $("#toggle-pos-colors").addEventListener("click", () => {
    state.showPosColors = !state.showPosColors;
    syncReadingClasses();
  });
  if ($("#toggle-uncertainty")) {
    $("#toggle-uncertainty").addEventListener("click", () => {
      state.showUncertainty = !state.showUncertainty;
      syncReadingClasses();
      const cal = state.doc && state.doc.calibration_summary;
      if (state.showUncertainty && cal && !cal.calibrated) {
        showToast(cal.note || "Calibrated confidence is not active yet.", 5000);
      }
      if (state.showSyntax && state.selectedTokenId !== null && state.doc) {
        const tok = state.tokensById.get(state.selectedTokenId);
        if (tok) renderSyntaxSvg(state.doc.sentences[tok.sentence_index], tok.id);
      }
    });
  }
  $("#toggle-syntax").addEventListener("click", () => {
    state.showSyntax = !state.showSyntax;
    syncReadingClasses();
    if (state.showSyntax && state.selectedTokenId !== null) {
      const tok = state.tokensById.get(state.selectedTokenId);
      if (tok && state.doc) renderSyntaxSvg(state.doc.sentences[tok.sentence_index], tok.id);
    }
  });
  $$("[data-diagram-mode]").forEach((btn) => {
    btn.addEventListener("click", () => setDiagramMode(btn.dataset.diagramMode));
  });
  if ($("#btn-syntax-dl-svg")) {
    $("#btn-syntax-dl-svg").addEventListener("click", () => {
      triggerExport(state.diagramMode === "clause" ? "clause_svg" : "svg");
    });
  }
  if ($("#btn-syntax-dl-html")) {
    $("#btn-syntax-dl-html").addEventListener("click", () => triggerExport("html"));
  }

  $("#toggle-scansion").addEventListener("click", () => {
    state.showScansion = !state.showScansion;
    syncReadingClasses();
    closeAllPopovers();
    if (state.showScansion) runScansion();
  });
  $("#btn-rescan").addEventListener("click", runScansion);
  $("#scansion-meter-select").addEventListener("change", runScansion);
  if ($("#toggle-parallels")) {
    $("#toggle-parallels").addEventListener("click", () => {
      state.showParallels = !state.showParallels;
      syncReadingClasses();
      closeAllPopovers();
      if (state.showParallels) runParallels();
    });
  }
  if ($("#btn-run-parallels")) {
    $("#btn-run-parallels").addEventListener("click", runParallels);
  }
  if ($("#toggle-restore")) {
    $("#toggle-restore").addEventListener("click", () => {
      state.showRestore = !state.showRestore;
      syncReadingClasses();
      closeAllPopovers();
      if (state.showRestore) loadRestoreStatus();
    });
  }
  if ($("#btn-run-restore")) {
    $("#btn-run-restore").addEventListener("click", runRestore);
  }
  if ($("#restore-form")) {
    $("#restore-form").addEventListener("submit", runRestore);
  }
  if ($("#btn-restore-from-doc")) {
    $("#btn-restore-from-doc").addEventListener("click", () => {
      const inp = $("#restore-text-input");
      const { text } = activePassageForParallels();
      if (inp && text) {
        inp.value = text;
        inp.focus();
      }
    });
  }
  if ($("#toggle-local-mt")) {
    $("#toggle-local-mt").addEventListener("click", () => {
      state.showLocalMT = !state.showLocalMT;
      syncReadingClasses();
      closeAllPopovers();
      if (state.showLocalMT) {
        syncLocalMTControls();
        if ($("#local-mt-input") && !$("#local-mt-input").value.trim()) fillLocalMTFromDoc();
        loadLocalMTStatus();
      }
    });
  }
  if ($("#btn-run-local-mt")) {
    $("#btn-run-local-mt").addEventListener("click", runLocalMT);
  }
  if ($("#btn-cancel-local-mt")) {
    $("#btn-cancel-local-mt").addEventListener("click", cancelLocalMT);
  }
  if ($("#btn-local-mt-from-doc")) {
    $("#btn-local-mt-from-doc").addEventListener("click", () => {
      fillLocalMTFromDoc();
      const inp = $("#local-mt-input");
      if (inp) inp.focus();
    });
  }
  if ($("#btn-local-mt-setup-toggle")) {
    $("#btn-local-mt-setup-toggle").addEventListener("click", () => {
      setLocalMTSetupVisible(!state.localMTSetupOpen, true);
    });
  }
  if ($("#btn-local-mt-study-notes")) {
    $("#btn-local-mt-study-notes").addEventListener("click", runLocalStudyNotes);
  }
  if ($("#btn-local-mt-download")) {
    $("#btn-local-mt-download").addEventListener("click", startLocalMTDownload);
  }
  if ($("#btn-local-mt-register-ollama")) {
    $("#btn-local-mt-register-ollama").addEventListener("click", registerLocalMTOllama);
  }
  if ($("#btn-local-mt-recheck")) {
    $("#btn-local-mt-recheck").addEventListener("click", loadLocalMTStatus);
  }
  if ($("#local-mt-mode-group")) {
    $("#local-mt-mode-group")
      .querySelectorAll("[data-notes]")
      .forEach((btn) => {
        btn.addEventListener("click", () => {
          state.localMTIncludeNotes = btn.getAttribute("data-notes") === "1";
          syncLocalMTControls();
        });
      });
  }
  if ($("#local-mt-style-group")) {
    $("#local-mt-style-group")
      .querySelectorAll("[data-style]")
      .forEach((btn) => {
        btn.addEventListener("click", () => {
          state.localMTStyle = btn.getAttribute("data-style") || "modern";
          syncLocalMTControls();
        });
      });
  }
  if ($("#local-mt-setup-card")) {
    $("#local-mt-setup-card")
      .querySelectorAll(".local-mt-tier-card[data-quant]")
      .forEach((card) => {
        card.addEventListener("click", () => {
          setLocalMTQuant(card.getAttribute("data-quant") || "Q5_K_M");
        });
      });
  }
  if ($("#local-mt-tm")) {
    $("#local-mt-tm").addEventListener("change", () => {
      state.localMTTmUserToggled = true;
    });
  }
  if ($("#local-mt-input")) {
    $("#local-mt-input").addEventListener("keydown", (e) => {
      if ((e.metaKey || e.ctrlKey) && e.key === "Enter") {
        e.preventDefault();
        runLocalMT();
      }
    });
  }
  $("#btn-clear-lemma-filter").addEventListener("click", clearLemmaHighlight);

  $("#btn-font-dec").addEventListener("click", () => {
    state.greekFontRem = Math.max(1.05, state.greekFontRem - 0.12);
    applyFontSize();
  });
  $("#btn-font-inc").addEventListener("click", () => {
    state.greekFontRem = Math.min(2.1, state.greekFontRem + 0.12);
    applyFontSize();
  });

  // Engine, Export & More Tools popovers
  $("#btn-engine").addEventListener("click", (e) => {
    e.stopPropagation();
    const willOpen = $("#engine-popover").classList.contains("hidden");
    closeAllPopovers();
    if (willOpen) $("#engine-popover").classList.remove("hidden");
  });
  $("#btn-close-engine").addEventListener("click", () => $("#engine-popover").classList.add("hidden"));

  $("#btn-export").addEventListener("click", (e) => {
    e.stopPropagation();
    const willOpen = $("#export-menu").classList.contains("hidden");
    closeAllPopovers();
    if (willOpen) {
      $("#export-menu").classList.remove("hidden");
      $("#btn-export").setAttribute("aria-expanded", "true");
    }
  });
  $$("[data-export]").forEach((btn) => {
    btn.addEventListener("click", () => {
      $("#export-menu").classList.add("hidden");
      $("#btn-export").setAttribute("aria-expanded", "false");
      triggerExport(btn.dataset.export);
    });
  });

  if ($("#btn-more-tools") && $("#more-tools-menu")) {
    $("#btn-more-tools").addEventListener("click", (e) => {
      e.stopPropagation();
      const willOpen = $("#more-tools-menu").classList.contains("hidden");
      closeAllPopovers();
      if (willOpen) {
        $("#more-tools-menu").classList.remove("hidden");
        $("#btn-more-tools").setAttribute("aria-expanded", "true");
      }
    });
    $("#more-tools-menu").addEventListener("click", (e) => e.stopPropagation());
  }
  if ($("#engine-popover")) {
    $("#engine-popover").addEventListener("click", (e) => e.stopPropagation());
  }
  document.addEventListener("click", () => closeAllPopovers());

  // Scratchpad Modal
  $("#btn-sandbox").addEventListener("click", () => $("#sandbox-modal").classList.remove("hidden"));
  $("#btn-close-sandbox").addEventListener("click", () => $("#sandbox-modal").classList.add("hidden"));
  $("#btn-sandbox-sample").addEventListener("click", () => {
    $("#sandbox-text").value = "μῆνιν ἄειδε θεὰ Πηληϊάδεω Ἀχιλῆος\nοὐλομένην, ἣ μυρίʼ Ἀχαιοῖς ἄλγεʼ ἔθηκε.";
    $("#sandbox-betacode").checked = false;
    $("#sandbox-translation").value = "Sing, goddess, the wrath of Achilles, son of Peleus—the destructive wrath that laid countless woes upon the Achaeans.";
  });
  $("#sandbox-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const data = await apiPost("/api/analyze-text", {
        text: $("#sandbox-text").value,
        betacode: $("#sandbox-betacode").checked,
        translation: $("#sandbox-translation").value,
        title: "Custom Greek Passage",
      });
      $("#sandbox-modal").classList.add("hidden");
      renderDocument(data);
      showToast("Analyzed custom passage");
    } catch (err) {
      showToast(err.message, 4500);
    }
  });

  // Custom Translation Modal
  $("#btn-custom-trans").addEventListener("click", () => {
    closeAllPopovers();
    $("#custom-trans-input").value = state.customTranslation || "";
    $("#trans-modal").classList.remove("hidden");
  });
  $("#btn-close-trans").addEventListener("click", () => $("#trans-modal").classList.add("hidden"));
  $("#btn-clear-custom-trans").addEventListener("click", () => {
    state.customTranslation = null;
    $("#trans-modal").classList.add("hidden");
    renderTranslationVisibility();
  });
  $("#trans-form").addEventListener("submit", (e) => {
    e.preventDefault();
    state.customTranslation = $("#custom-trans-input").value.trim() || null;
    state.showTranslation = true;
    $("#trans-modal").classList.add("hidden");
    syncReadingClasses();
  });

  // Save-to-SQLite Modal
  const closeSqliteModal = () => $("#save-sqlite-modal").classList.add("hidden");
  if ($("#btn-close-sqlite")) $("#btn-close-sqlite").addEventListener("click", closeSqliteModal);
  if ($("#btn-cancel-sqlite")) $("#btn-cancel-sqlite").addEventListener("click", closeSqliteModal);
  if ($("#save-sqlite-form")) {
    $("#save-sqlite-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      if (!state.doc) return;
      const dbPath = ($("#sqlite-save-path").value || "").trim();
      const reviewer = ($("#sqlite-save-reviewer").value || "").trim() || "scholar";
      state.reviewerName = reviewer;
      try { localStorage.setItem("aegean-browser-reviewer", reviewer); } catch (_) {}
      const btn = $("#btn-confirm-sqlite");
      btn.disabled = true;
      btn.textContent = "Saving…";
      try {
        const res = await apiPost("/api/annotations/save-sqlite", {
          db_path: dbPath,
          doc_id: state.doc.doc_id || "passage",
          title: state.doc.title || "passage",
          blocks: state.doc.blocks,
          sentences: state.doc.sentences,
          reviewer,
          provenance: state.doc.provenance || {},
        });
        closeSqliteModal();
        showToast(`Saved ${res.updated_tokens} token(s) to ${res.path}`, 4500);
      } catch (err) {
        showToast(`SQLite save failed: ${err.message}`, 5000);
      } finally {
        btn.disabled = false;
        btn.textContent = "Save to SQLite";
      }
    });
  }

  if ($("#exp-setup-exclude-nc")) {
    $("#exp-setup-exclude-nc").addEventListener("change", () => {
      loadExplorerSetupPlan();
    });
  }
  if ($("#btn-exp-setup-stop")) {
    $("#btn-exp-setup-stop").addEventListener("click", () => {
      ui.setupStopRequested = true;
      $("#btn-exp-setup-stop").disabled = true;
      if ($("#exp-setup-status-text")) {
        $("#exp-setup-status-text").textContent = "Stopping after current item finishes…";
      }
    });
  }

  // ── Real-Time Predictive Autocomplete (Greek Transliteration + Search/Filter Bars) ──
  const acCache = new Map();
  const acPopover = document.createElement("div");
  acPopover.id = "greek-ac-popover";
  acPopover.className = "greek-ac-popover hidden";
  acPopover.setAttribute("role", "listbox");
  document.body.appendChild(acPopover);

  const SYNTAX_PATTERNS_AC = [
    { value: "@genitive_absolute", label: "@genitive_absolute", sub: "Genitive participle + genitive subject", tag: "pattern" },
    { value: "@articular_infinitive", label: "@articular_infinitive", sub: "Neuter article + infinitive clause", tag: "pattern" },
    { value: "@accusative_infinitive", label: "@accusative_infinitive", sub: "Indirect statement (AcI)", tag: "pattern" },
    { value: "@periphrastic", label: "@periphrastic", sub: "εἰμί + participle periphrasis", tag: "pattern" },
    { value: "@conditional_protasis", label: "@conditional_protasis", sub: "εἰ / ἐάν conditional clause", tag: "pattern" },
    { value: "@purpose_clause", label: "@purpose_clause", sub: "ἵνα / ὅπως / ὡς final clause", tag: "pattern" },
    { value: "@indirect_statement_hoti", label: "@indirect_statement_hoti", sub: "ὅτι / ὡς declarative clause", tag: "pattern" },
    { value: "@dative_instrumental", label: "@dative_instrumental", sub: "Dative of means / instrument", tag: "pattern" },
    { value: "@verb_with_preposition", label: "@verb_with_preposition", sub: "Verb governing oblique preposition", tag: "pattern" },
  ];

  let acTarget = null;
  let acSpan = null;
  let acItems = [];
  let acActiveIdx = -1;
  let acTimer = null;
  let acReqId = 0;
  let acApplyFn = null;

  function hideGreekAc() {
    acPopover.classList.add("hidden");
    acItems = [];
    acActiveIdx = -1;
    acSpan = null;
    acApplyFn = null;
  }

  function extractTokenAtCursor(el, mode) {
    const val = el.value || "";
    const pos = typeof el.selectionStart === "number" ? el.selectionStart : val.length;
    if (mode === "syntax") {
      const before = val.slice(0, pos);
      // Trigger on @named_pattern prefixes
      const mp = before.match(/(?:^|\s)(@[A-Za-z_]*)$/);
      if (mp) {
        const token = mp[1];
        return { token, start: pos - token.length, end: pos, kind: "pattern" };
      }
      // Trigger inside lemma=<token> or form=<token> values
      const m = before.match(/(?:^|[\s\[|&])(?:lemma|form)=([A-Za-z'’*\/\\=()|+\u0370-\u03FF\u1F00-\u1FFF-]*)$/);
      if (!m) return null;
      const raw = m[1];
      const pipeIdx = raw.lastIndexOf("|");
      const token = pipeIdx >= 0 ? raw.slice(pipeIdx + 1) : raw;
      const start = pos - token.length;
      return { token, start, end: pos, kind: "greek" };
    }
    // Skip when cursor is inside Leiden brackets [...]
    const leftText = val.slice(0, pos);
    const lastOpen = leftText.lastIndexOf("[");
    const lastClose = leftText.lastIndexOf("]");
    if (lastOpen > lastClose) return null;

    let start = pos;
    while (start > 0 && /[A-Za-z'’*\/\\=()|+\u0370-\u03FF\u1F00-\u1FFF\u0113\u014D\u00EA\u00F4]/.test(val[start - 1])) {
      start -= 1;
    }
    let end = pos;
    while (end < val.length && /[A-Za-z'’*\/\\=()|+\u0370-\u03FF\u1F00-\u1FFF\u0113\u014D\u00EA\u00F4]/.test(val[end])) {
      end += 1;
    }
    const token = val.slice(start, end);
    return { token, start, end, kind: "greek" };
  }

  function shouldSuggestToken(token, mode) {
    if (!token || token.length > 36) return false;
    if (mode === "syntax" && token.startsWith("@")) return true;
    if (token.length < 2) return false;
    // Ignore catalog/reference tokens like tlg0012, PG073, G3056, @genitive_absolute
    if (/^(?:tlg|stoa|ogc|pg|g)\d/i.test(token) || /\d/.test(token)) return false;
    if (token.startsWith("@")) return false;
    // Must contain at least one Latin or Greek letter
    return /[A-Za-z\u0370-\u03FF\u1F00-\u1FFF]/.test(token);
  }

  function positionGreekAc(el) {
    const rect = el.getBoundingClientRect();
    const vw = window.innerWidth || 1200;
    const vh = window.innerHeight || 800;
    const width = Math.min(420, Math.max(260, rect.width));
    let left = rect.left;
    if (left + width > vw - 12) left = Math.max(12, vw - width - 12);
    const spaceBelow = vh - rect.bottom;
    const top = spaceBelow > 220 ? rect.bottom + 4 : Math.max(12, rect.top - 260);
    acPopover.style.left = `${Math.round(left)}px`;
    acPopover.style.top = `${Math.round(top)}px`;
    acPopover.style.width = `${Math.round(width)}px`;
  }

  function applyAcSuggestion(idx) {
    if (!acTarget || idx < 0 || idx >= acItems.length) return;
    const picked = acItems[idx];
    if (typeof acApplyFn === "function") {
      const fn = acApplyFn;
      const targetEl = acTarget;
      hideGreekAc();
      fn(picked, targetEl);
      return;
    }
    if (!acSpan) return;
    const val = acTarget.value || "";
    const before = val.slice(0, acSpan.start);
    const after = val.slice(acSpan.end);
    const insertText = picked.insert != null ? picked.insert : picked.greek || picked.value || "";
    const nextVal = before + insertText + after;
    const nextPos = before.length + insertText.length;
    acTarget.value = nextVal;
    try {
      acTarget.setSelectionRange(nextPos, nextPos);
    } catch (_) {}
    acTarget.focus();
    hideGreekAc();
  }

  function renderAcPopover(el, { headerTitle, headerBadge, footerText, items, isGreek, onApply }) {
    if (!items.length) {
      hideGreekAc();
      return;
    }
    acItems = items;
    acActiveIdx = -1;
    acApplyFn = onApply || null;
    acPopover.innerHTML = `
      <div class="greek-ac-head">
        <span>${esc(headerTitle)}</span>
        <span class="mono">${esc(headerBadge)}</span>
      </div>
      <ul class="greek-ac-list">
        ${items
          .map(
            (it, i) => `
          <li class="greek-ac-item" data-ac-idx="${i}" role="option">
            <span class="${isGreek ? "greek-ac-word" : "greek-ac-label"}">${esc(it.label || it.greek || it.value || "")}</span>
            <span class="greek-ac-gloss">${esc(it.sub || it.gloss || "")}</span>
            <span class="greek-ac-tag">${esc(it.tag || "")}</span>
          </li>`
          )
          .join("")}
      </ul>
      <div class="greek-ac-foot">${esc(footerText || "Tab inserts top · ↑↓ + Enter chooses · Enter alone keeps raw text")}</div>`;
    acPopover.querySelectorAll("[data-ac-idx]").forEach((row) => {
      row.addEventListener("mousedown", (ev) => {
        ev.preventDefault();
        applyAcSuggestion(Number(row.dataset.acIdx));
      });
    });
    positionGreekAc(el);
    acPopover.classList.remove("hidden");
  }

  function renderGreekAc(el, token, payload) {
    const suggs = Array.isArray(payload.suggestions) ? payload.suggestions : [];
    const conv = (payload.converted || "").trim();
    const items = suggs.map((s) => ({
      greek: s.greek,
      label: s.greek,
      insert: s.greek,
      gloss: s.gloss || "",
      tag: s.exact ? "exact" : s.source || "lemma",
    }));
    if (conv && conv !== token && !items.some((it) => it.greek === conv)) {
      items.push({
        greek: conv,
        label: conv,
        insert: conv,
        gloss: "phonetic transliteration",
        tag: "phonetic",
      });
    }
    renderAcPopover(el, {
      headerTitle: "Greek predictive transliteration",
      headerBadge: token,
      items,
      isGreek: true,
    });
  }

  function updateAcHighlight() {
    acPopover.querySelectorAll("[data-ac-idx]").forEach((row) => {
      const idx = Number(row.dataset.acIdx);
      row.classList.toggle("active", idx === acActiveIdx);
      if (idx === acActiveIdx) row.scrollIntoView({ block: "nearest" });
    });
  }

  function bindAcKeys(el) {
    el.addEventListener("keydown", (ev) => {
      if (acPopover.classList.contains("hidden") || acTarget !== el || !acItems.length) return;
      if (ev.key === "ArrowDown") {
        ev.preventDefault();
        acActiveIdx = (acActiveIdx + 1) % acItems.length;
        updateAcHighlight();
      } else if (ev.key === "ArrowUp") {
        ev.preventDefault();
        acActiveIdx = acActiveIdx <= 0 ? acItems.length - 1 : acActiveIdx - 1;
        updateAcHighlight();
      } else if (ev.key === "Tab") {
        ev.preventDefault();
        applyAcSuggestion(acActiveIdx >= 0 ? acActiveIdx : 0);
      } else if (ev.key === "Enter" && acActiveIdx >= 0) {
        ev.preventDefault();
        applyAcSuggestion(acActiveIdx);
      } else if (ev.key === "Enter") {
        hideGreekAc();
      } else if (ev.key === "Escape") {
        ev.preventDefault();
        hideGreekAc();
      }
    });

    el.addEventListener("blur", () => {
      setTimeout(() => {
        if (acTarget === el) hideGreekAc();
      }, 120);
    });
  }

  window.addEventListener("resize", hideGreekAc);
  if ($(".explorer-body")) {
    $(".explorer-body").addEventListener("scroll", hideGreekAc, { passive: true });
  }

  function attachGreekAutocomplete(el, opts = {}) {
    if (!el) return;
    const mode = opts.mode || "word";
    el.addEventListener("input", () => {
      if (opts.isDisabled && opts.isDisabled()) {
        hideGreekAc();
        return;
      }
      const span = extractTokenAtCursor(el, mode);
      if (!span || !shouldSuggestToken(span.token, mode)) {
        hideGreekAc();
        return;
      }
      acTarget = el;
      acSpan = span;
      const tok = span.token;
      if (span.kind === "pattern") {
        const low = tok.toLowerCase();
        const matched = SYNTAX_PATTERNS_AC.filter((p) => p.value.toLowerCase().startsWith(low));
        renderAcPopover(el, {
          headerTitle: "Named syntactic patterns",
          headerBadge: tok,
          items: matched.map((p) => ({ ...p, insert: p.value })),
          isGreek: false,
        });
        return;
      }
      const cacheKey = `grc:${tok}`;
      if (acCache.has(cacheKey)) {
        renderGreekAc(el, tok, acCache.get(cacheKey));
        return;
      }
      if (acTimer) clearTimeout(acTimer);
      const myReq = ++acReqId;
      acTimer = setTimeout(async () => {
        try {
          const data = await apiGet("/api/transliterate-suggest", { q: tok, limit: 8 });
          if (acCache.size > 250) acCache.clear();
          acCache.set(cacheKey, data);
          if (myReq !== acReqId || document.activeElement !== el) return;
          renderGreekAc(el, tok, data);
        } catch (_) {
          hideGreekAc();
        }
      }, 65);
    });
    bindAcKeys(el);
  }

  function attachCatalogAutocomplete(el, opts = {}) {
    if (!el) return;
    const scope = opts.scope || "jump";
    const minLen = opts.minLen || 2;
    const title = opts.title || "Predictive suggestions";
    const footer = opts.footer || "Tab inserts top · ↑↓ + Enter chooses · Click to select";

    function showItems(q, data) {
      const rows = Array.isArray(data && data.suggestions) ? data.suggestions : [];
      renderAcPopover(el, {
        headerTitle: title,
        headerBadge: q,
        footerText: footer,
        items: rows.map((r) => ({
          ...r,
          insert: r.value || r.label || "",
        })),
        isGreek: false,
        onApply: (picked, targetEl) => {
          if (typeof opts.onPick === "function") {
            opts.onPick(picked, targetEl);
            return;
          }
          targetEl.value = picked.value || picked.label || "";
          targetEl.focus();
        },
      });
    }

    el.addEventListener("input", () => {
      const q = (el.value || "").trim();
      if (q.length < minLen) {
        if (acTarget === el) hideGreekAc();
        return;
      }
      acTarget = el;
      acSpan = { token: q, start: 0, end: el.value.length };
      const cacheKey = `cat:${scope}:${q.toLowerCase()}`;
      if (acCache.has(cacheKey)) {
        showItems(q, acCache.get(cacheKey));
        return;
      }
      if (acTimer) clearTimeout(acTimer);
      const myReq = ++acReqId;
      acTimer = setTimeout(async () => {
        try {
          const data = await apiGet("/api/catalog-suggest", { q, scope, limit: 8 });
          if (acCache.size > 250) acCache.clear();
          acCache.set(cacheKey, data);
          if (myReq !== acReqId || document.activeElement !== el) return;
          showItems(q, data);
        } catch (_) {
          if (acTarget === el) hideGreekAc();
        }
      }, 70);
    });
    bindAcKeys(el);
  }

  // Greek text & lemma inputs -> real-time Latin/Beta Code -> Greek predictive transliteration
  attachGreekAutocomplete($("#search-query-input"), { mode: "word" });
  attachGreekAutocomplete($("#syntax-search-input"), { mode: "syntax" });
  attachGreekAutocomplete($("#restore-text-input"), { mode: "word" });
  attachGreekAutocomplete($("#sandbox-text"), {
    mode: "word",
    isDisabled: () => Boolean($("#sandbox-betacode") && $("#sandbox-betacode").checked),
  });

  // Quick Jump, search & filter bars -> real-time predictive catalog completions
  attachCatalogAutocomplete($("#quick-jump-input"), {
    scope: "jump",
    title: "Quick Jump — Bible, Corpora & Works",
    footer: "Tab / Enter / Click opens selected text",
    onPick: (picked, inputEl) => {
      const target = picked.open_target || picked.value || "";
      inputEl.value = picked.value || target;
      if (target) openTarget(target, { doc: 0 });
    },
  });
  attachCatalogAutocomplete($("#works-search-input"), {
    scope: "works",
    title: "Open Greek Library Works",
    onPick: (picked, inputEl) => {
      if (picked.open_target) {
        inputEl.value = picked.value || picked.label || "";
        openTarget(picked.open_target, { doc: 0 });
      } else {
        inputEl.value = picked.value || "";
        state.worksOffset = 0;
        loadWorksPage();
      }
    },
  });
  attachCatalogAutocomplete($("#exp-works-search"), {
    scope: "works",
    title: "Open Greek Library Works (3,844)",
    onPick: (picked, inputEl) => {
      const val = picked.value || "";
      inputEl.value = val;
      expWorksState.query = val;
      expWorksState.offset = 0;
      loadExplorerWorks();
    },
  });
  attachCatalogAutocomplete($("#exp-author-filter"), {
    scope: "authors",
    title: "Ancient & Patristic Authors (1,414)",
    onPick: (picked, inputEl) => {
      const val = picked.value || "";
      inputEl.value = val;
      expWorksState.letter = "";
      expWorksState.authorSearch = val;
      expWorksState.author = val;
      expWorksState.offset = 0;
      renderExplorerAuthorsRail();
      loadExplorerWorks();
    },
  });
  attachCatalogAutocomplete($("#exp-perseus-search"), {
    scope: "perseus",
    title: "Perseus & First1KGreek Works (1,778)",
    onPick: (picked, inputEl) => {
      const val = picked.value || "";
      inputEl.value = val;
      expPerseusState.query = val;
      expPerseusState.offset = 0;
      loadExplorerPerseus();
    },
  });
  attachCatalogAutocomplete($("#exp-comm-search"), {
    scope: "commentaries",
    title: "Greek Patristic Commentaries (112)",
    onPick: (picked, inputEl) => {
      const val = picked.value || "";
      inputEl.value = val;
      expCommState.query = val;
      renderExplorerCommentaries();
    },
  });
  attachCatalogAutocomplete($("#exp-ds-search"), {
    scope: "datasets",
    title: "Datasets, Corpora, Lexica & Models",
    onPick: (picked, inputEl) => {
      const val = picked.value || "";
      inputEl.value = val;
      expDsState.query = val;
      renderExplorerDatasets();
    },
  });
  attachCatalogAutocomplete($("#corpora-filter"), {
    scope: "corpora",
    title: "Greek Corpora",
    onPick: (picked, inputEl) => {
      const val = picked.value || "";
      inputEl.value = val;
      renderCorporaList(val);
    },
  });
  attachCatalogAutocomplete($("#library-filter"), {
    scope: "datasets",
    title: "Library Datasets, Lexica & Models",
    onPick: (picked, inputEl) => {
      const val = picked.value || "";
      inputEl.value = val;
      renderLibraryItems(val);
    },
  });

  // Keyboard shortcuts (non-intrusive when typing in inputs/textareas)
  document.addEventListener("keydown", (e) => {
    const tag = (document.activeElement && document.activeElement.tagName) || "";
    if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") {
      if (e.key === "Escape") {
        hideGreekAc();
        document.activeElement.blur();
      }
      return;
    }
    if (e.key === "Escape") {
      const lb = $("#la-lightbox");
      if (lb && !lb.classList.contains("hidden")) {
        closeLinearALightbox();
        return;
      }
      closeLibraryExplorer();
      closeLinearAStudio();
      closeAllPopovers();
      $("#sandbox-modal").classList.add("hidden");
      $("#trans-modal").classList.add("hidden");
      if ($("#save-sqlite-modal")) $("#save-sqlite-modal").classList.add("hidden");
      if ($("#shortcuts-modal")) $("#shortcuts-modal").classList.add("hidden");
    } else if (e.key === "l") {
      toggleLibraryExplorer();
    } else if (e.key === "a") {
      toggleLinearAStudio();
    } else if (e.key === "i") {
      state.showInterlinear = !state.showInterlinear;
      syncReadingClasses();
    } else if (e.key === "t") {
      state.showTranslation = !state.showTranslation;
      syncReadingClasses();
    } else if (e.key === "c") {
      state.showSideBySide = !state.showSideBySide;
      if (state.showSideBySide && !state.showTranslation) state.showTranslation = true;
      try { localStorage.setItem("aegean-browser-side-by-side", state.showSideBySide ? "1" : "0"); } catch (_) {}
      syncReadingClasses();
    } else if (e.key === "f") {
      toggleFocusMode();
    } else if (e.key === "[") {
      $("#workspace").classList.toggle("sidebar-collapsed");
      syncFocusModeButton();
    } else if (e.key === "]") {
      $("#workspace").classList.toggle("inspector-collapsed");
      syncFocusModeButton();
    } else if (e.key === "?") {
      if ($("#shortcuts-modal")) $("#shortcuts-modal").classList.toggle("hidden");
    } else if (e.key === "u") {
      state.showUncertainty = !state.showUncertainty;
      syncReadingClasses();
    } else if (e.key === "d") {
      toggleTheme();
    } else if (e.key === "/") {
      e.preventDefault();
      $("#quick-jump-input").focus();
    } else if (e.key === "ArrowRight" && state.orderedTokenIds.length) {
      e.preventDefault();
      const pos = state.orderedTokenIds.indexOf(state.selectedTokenId);
      const next = state.orderedTokenIds[Math.min(state.orderedTokenIds.length - 1, pos + 1)];
      selectToken(next, { scroll: true });
    } else if (e.key === "ArrowLeft" && state.orderedTokenIds.length) {
      e.preventDefault();
      const pos = state.orderedTokenIds.indexOf(state.selectedTokenId);
      const prev = state.orderedTokenIds[Math.max(0, pos - 1)];
      selectToken(prev, { scroll: true });
    }
  });
}
