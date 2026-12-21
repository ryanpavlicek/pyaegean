/* PyAegean Browser — Sidebar library manager & full-width Library Explorer */

import {
  $,
  $$,
  apiGet,
  apiPost,
  esc,
  renderEngineIndicator,
  showToast,
  state,
  syncFocusModeButton,
  syncReadingClasses,
  ui,
} from "./core.js";
import { loadRestoreStatus } from "./drawers.js";
import { switchInspectorTab, switchNavTab } from "./events.js";
import { closeLinearAStudio, openLinearAStudio } from "./lineara.js";
import { openTarget } from "./reading.js";
import { renderCatalog, switchSearchMode } from "./search.js";

let libCategoryFilter = "all";
let pendingRemoveKey = null;
let pendingRemoveTimer = null;

function setPendingRemove(key) {
  pendingRemoveKey = key;
  if (pendingRemoveTimer) clearTimeout(pendingRemoveTimer);
  if (key) {
    pendingRemoveTimer = setTimeout(() => {
      pendingRemoveKey = null;
      renderLibraryAll();
    }, 4500);
  }
}

async function refreshPostLibraryMutation() {
  try {
    const [cat, eng] = await Promise.all([apiGet("/api/catalog"), apiGet("/api/engine")]);
    renderCatalog(cat);
    renderEngineIndicator(eng);
    if (ui.explorerData) {
      ui.explorerData = await apiGet("/api/explorer");
      if (ui.explorerData && ui.explorerData.library) ui.cachedLibrary = ui.explorerData.library;
      renderExplorerAll();
    }
  } catch (_) {
    // Non-fatal background refresh
  }
}

export function switchLibraryView(view) {
  ui.libView = view === "packs" ? "packs" : "datasets";
  $$(".lib-switch-btn").forEach((b) => {
    const active = b.dataset.libView === ui.libView;
    b.classList.toggle("active", active);
    b.setAttribute("aria-selected", active ? "true" : "false");
  });
  $("#lib-pane-datasets").classList.toggle("hidden", ui.libView !== "datasets");
  $("#lib-pane-packs").classList.toggle("hidden", ui.libView !== "packs");
  renderLibraryAll();
}

function renderLibrarySummary() {
  if (!ui.cachedLibrary) return;
  const s = ui.cachedLibrary.summary || {};
  const downloaded = s.downloaded_count ?? 0;
  const bundled = s.bundled_count ?? 0;
  const available = s.available_count ?? 0;
  const diskSize = s.installed_size || "0 B";
  $("#library-summary").innerHTML = `
    <div class="lib-metrics-row">
      <span><strong>${downloaded}</strong> installed</span>
      <span><strong>${bundled}</strong> bundled</span>
      <span><strong>${available}</strong> available</span>
      <span><strong>${esc(diskSize)}</strong> on disk</span>
    </div>
  `;
  $("#library-store-path").textContent = s.store_path || "";
  $("#lib-tab-datasets").textContent = `Datasets (${(ui.cachedLibrary.items || []).length})`;
  $("#lib-tab-packs").textContent = `Packs (${(ui.cachedLibrary.packs || []).length})`;
}

function renderLibraryCategoryChips() {
  if (!ui.cachedLibrary) return;
  const wrap = $("#library-category-chips");
  const cats = ui.cachedLibrary.categories || [];
  wrap.innerHTML = cats
    .map(
      (c) =>
        `<button type="button" class="lib-pill ${libCategoryFilter === c.id ? "active" : ""}" data-lib-cat="${esc(c.id)}">${esc(c.label)} (${c.count})</button>`
    )
    .join("");
  wrap.querySelectorAll("[data-lib-cat]").forEach((btn) => {
    btn.addEventListener("click", () => {
      libCategoryFilter = btn.dataset.libCat || "all";
      renderLibraryCategoryChips();
      renderLibraryItems($("#library-filter").value);
    });
  });
}

export function syncExplorerCollectionsFromLibrary(libPayload) {
  if (!ui.explorerData || !Array.isArray(ui.explorerData.collections) || !libPayload || !Array.isArray(libPayload.items)) return;
  const statusById = new Map(libPayload.items.map((it) => [it.id, it.status]));
  for (const c of ui.explorerData.collections) {
    const st = statusById.get(c.asset_name);
    if (st) c.installed = st === "installed" || st === "bundled";
  }
}

async function runLibraryInstall(target, btn, idleLabel) {
  if (state.offline) {
    showToast("Downloads are disabled in --offline mode", 4000);
    return;
  }
  btn.disabled = true;
  btn.textContent = "Installing…";
  try {
    const out = await apiPost("/api/library/fetch", { dataset: target });
    ui.cachedLibrary = out.library;
    if (ui.explorerData && out.library) {
      ui.explorerData.library = out.library;
      syncExplorerCollectionsFromLibrary(out.library);
    }
    setPendingRemove(null);
    renderLibraryAll();
    const failed = out.failed || [];
    if (failed.length) {
      showToast(`${target}: ${failed[0].error || "install failed"}`, 5000);
    } else {
      showToast(`Installed ${target}`);
    }
    await refreshPostLibraryMutation();
  } catch (err) {
    showToast(`Install failed: ${err.message}`, 5000);
    btn.disabled = false;
    btn.textContent = idleLabel;
  }
}

async function runLibraryRemove(target, btn) {
  btn.disabled = true;
  btn.textContent = "Removing…";
  try {
    const out = await apiPost("/api/library/remove", { dataset: target });
    ui.cachedLibrary = out.library;
    if (ui.explorerData && out.library) {
      ui.explorerData.library = out.library;
      syncExplorerCollectionsFromLibrary(out.library);
    }
    setPendingRemove(null);
    renderLibraryAll();
    if (out.removed_count > 0) {
      showToast(`Removed ${target} (freed ${out.reclaimed_size})`);
    } else {
      showToast(`Nothing removed for ${target}`);
    }
    await refreshPostLibraryMutation();
  } catch (err) {
    showToast(`Remove failed: ${err.message}`, 5000);
    setPendingRemove(null);
    renderLibraryAll();
  }
}

export async function loadLibrary() {
  $("#library-summary").textContent = "Checking local cache…";
  try {
    ui.cachedLibrary = await apiGet("/api/library");
    if (ui.explorerData) {
      ui.explorerData.library = ui.cachedLibrary;
      syncExplorerCollectionsFromLibrary(ui.cachedLibrary);
    }
    setPendingRemove(null);
    renderLibraryAll();
  } catch (err) {
    $("#library-summary").textContent = err.message;
  }
}

export function renderLibraryAll() {
  if (!ui.cachedLibrary) return;
  renderLibrarySummary();
  renderLibraryCategoryChips();
  renderLibraryItems($("#library-filter").value);
  renderLibraryPacks();
  if (explorerOpen && ui.explorerData) renderExplorerAll();
}

function renderLibraryPacks() {
  if (!ui.cachedLibrary) return;
  const packs = ui.cachedLibrary.packs || [];
  const wrap = $("#library-packs-list");
  wrap.innerHTML = packs
    .map((p) => {
      const key = `pack:${p.id}`;
      const confirming = pendingRemoveKey === key;
      const badgeText = p.complete ? `${p.installed_count}/${p.total_count} installed` : `${p.installed_count}/${p.total_count}`;
      const installLabel =
        p.installed_count > 0 && p.missing_ids.length > 0
          ? `Install Missing (${p.missing_ids.length})`
          : `Install Pack (${p.size_hint})`;
      const installedSet = new Set(p.installed_ids || []);
      return `
      <div class="nav-item">
        <div class="nav-item-title">
          <span>${esc(p.title)}</span>
          <span class="tag-badge ${p.complete ? "ok" : ""}">${esc(badgeText)}</span>
        </div>
        <div class="nav-item-sub">${esc(p.description || "")}</div>
        <div class="lib-item-meta">
          <span class="mono">${esc(p.id)}</span>
          <span>· ${esc(p.size_hint || "")}</span>
          ${p.installed_bytes > 0 ? `<span>· ${esc(p.installed_size)} cached</span>` : ""}
        </div>
        <div class="pack-members">
          ${(p.items || [])
            .map(
              (mid) =>
                `<span class="pack-member-chip ${installedSet.has(mid) ? "ok" : ""}">${esc(mid)}</span>`
            )
            .join("")}
        </div>
        <div class="lib-actions">
          ${
            p.missing_ids && p.missing_ids.length
              ? `<button type="button" class="btn-primary btn-sm" data-pack-install="${esc(p.id)}"${state.offline ? ' disabled title="Disabled in --offline mode"' : ""}>${esc(installLabel)}</button>`
              : ""
          }
          ${
            p.installed_ids && p.installed_ids.length
              ? `<button type="button" class="${confirming ? "btn-danger-confirm" : "btn-danger-subtle"}" data-pack-remove="${esc(p.id)}">${confirming ? "Confirm remove?" : "Remove Pack"}</button>`
              : ""
          }
        </div>
      </div>`;
    })
    .join("");

  wrap.querySelectorAll("[data-pack-install]").forEach((btn) => {
    const pid = btn.dataset.packInstall;
    const label = btn.textContent;
    btn.addEventListener("click", () => runLibraryInstall(pid, btn, label));
  });
  wrap.querySelectorAll("[data-pack-remove]").forEach((btn) => {
    const pid = btn.dataset.packRemove;
    const key = `pack:${pid}`;
    btn.addEventListener("click", () => {
      if (pendingRemoveKey !== key) {
        setPendingRemove(key);
        renderLibraryPacks();
        return;
      }
      runLibraryRemove(pid, btn);
    });
  });
}

export function renderLibraryItems(filterText) {
  if (!ui.cachedLibrary) return;
  const q = (filterText || "").trim().toLowerCase();
  const items = (ui.cachedLibrary.items || []).filter((it) => {
    if (ui.libStatusFilter !== "all" && it.status !== ui.libStatusFilter) return false;
    if (libCategoryFilter !== "all" && it.category !== libCategoryFilter) return false;
    if (!q) return true;
    return (
      (it.id || "").toLowerCase().includes(q) ||
      (it.title || "").toLowerCase().includes(q) ||
      (it.category || "").toLowerCase().includes(q) ||
      (it.resource_kind_label || "").toLowerCase().includes(q) ||
      (it.description || "").toLowerCase().includes(q) ||
      (it.license || "").toLowerCase().includes(q)
    );
  });
  const wrap = $("#library-list");
  if (!items.length) {
    wrap.innerHTML = `<div class="muted-meta" style="padding:8px 2px">No datasets match the current filter.</div>`;
    return;
  }
  wrap.innerHTML = items
    .slice(0, 120)
    .map((it) => {
      const isOk = it.status === "installed" || it.status === "bundled";
      const isByo = it.status === "available" && it.can_download === false;
      const key = `ds:${it.id}`;
      const confirming = pendingRemoveKey === key;
      const actions = [];
      if (it.status === "available" && it.can_download !== false) {
        actions.push(
          `<button type="button" class="btn-primary btn-sm" data-fetch-ds="${esc(it.id)}"${state.offline ? ' disabled title="Disabled in --offline mode"' : ""}>Download</button>`
        );
      } else if (isByo) {
        const envHint = it.byo_env_var ? `Set ${it.byo_env_var}` : "Bring-your-own URL";
        actions.push(
          `<span class="muted-meta" title="${esc(it.description || "")}">${esc(envHint)}</span>`
        );
      }
      if (it.can_open && it.open_spec) {
        actions.push(
          `<button type="button" class="btn-subtle btn-sm" data-open-ds="${esc(it.open_spec)}">Open</button>`
        );
      } else if (it.action_kind === "open_reader_feature" && it.action_target) {
        actions.push(
          `<button type="button" class="btn-subtle btn-sm" data-exp-open-feature="${esc(it.action_target)}" data-feature-meta="${esc(JSON.stringify(it.action_meta || {}))}">${esc(it.action_label || "Open in Reader")}</button>`
        );
      } else if (it.action_kind === "syntax_search" && it.action_target) {
        actions.push(
          `<button type="button" class="btn-subtle btn-sm" data-exp-syntax-target="${esc(it.action_target)}">Search Syntax</button>`
        );
      } else if (it.action_kind === "open_lineara_archive") {
        actions.push(
          `<button type="button" class="btn-subtle btn-sm" data-exp-open-lineara="${esc(it.action_target || "manuscripts")}">${esc(it.action_label || "Open Linear A Archive")}</button>`
        );
      } else if (it.action_kind === "open_engine" || it.action_kind === "open_semantic" || it.action_kind === "open_restore") {
        actions.push(
          `<button type="button" class="btn-subtle btn-sm" data-exp-open-tool="${esc(it.action_kind)}">${esc(it.action_label || "Open Tool")}</button>`
        );
      }
      if (it.lexicon_id && isOk) {
        if (it.lexicon_active) {
          actions.push(`<span class="tag-badge ok">active lexicon</span>`);
        } else {
          actions.push(
            `<button type="button" class="btn-subtle btn-sm" data-activate-lex="${esc(it.lexicon_id)}">Activate</button>`
          );
        }
      }
      if (it.can_remove) {
        actions.push(
          `<button type="button" class="${confirming ? "btn-danger-confirm" : "btn-danger-subtle"}" data-remove-ds="${esc(it.id)}">${confirming ? "Confirm remove?" : "Remove"}</button>`
        );
      }
      const statusLabel = isByo ? "bring-your-own" : it.status;
      return `
      <div class="nav-item">
        <div class="nav-item-title">
          <span>${esc(it.id)}</span>
          <span class="tag-badge ${isOk ? "ok" : ""}">${esc(statusLabel)}</span>
        </div>
        <div class="nav-item-sub">${esc(it.title)}</div>
        <div class="lib-item-meta">
          <span>${esc(it.resource_kind_label || it.category)}</span>
          ${it.size_display ? `<span>· ${esc(it.size_display)}</span>` : ""}
        </div>
        ${it.non_reader_note ? `<div class="exp-role-note">${esc(it.non_reader_note)}</div>` : ""}
        ${actions.length ? `<div class="lib-actions">${actions.join("")}</div>` : ""}
      </div>`;
    })
    .join("");

  wrap.querySelectorAll("[data-fetch-ds]").forEach((btn) => {
    const ds = btn.dataset.fetchDs;
    btn.addEventListener("click", () => runLibraryInstall(ds, btn, "Download"));
  });
  wrap.querySelectorAll("[data-open-ds]").forEach((btn) => {
    const spec = btn.dataset.openDs;
    btn.addEventListener("click", () => {
      if (spec === "nt") openTarget("John 1:1-18");
      else if (spec === "lxx") openTarget("Gen 1:1-5");
      else openTarget(spec, { doc: 0 });
    });
  });
  bindContextualResourceActions(wrap);
  wrap.querySelectorAll("[data-activate-lex]").forEach((btn) => {
    const lid = btn.dataset.activateLex;
    btn.addEventListener("click", async () => {
      btn.disabled = true;
      btn.textContent = "Activating…";
      try {
        await apiPost("/api/lexicon/activate", { id: lid });
        ui.cachedLibrary = await apiGet("/api/library");
        renderLibraryAll();
        showToast(`Activated ${lid} dictionary`);
      } catch (err) {
        showToast(`Activation failed: ${err.message}`, 4000);
        btn.disabled = false;
        btn.textContent = "Activate";
      }
    });
  });
  wrap.querySelectorAll("[data-remove-ds]").forEach((btn) => {
    const ds = btn.dataset.removeDs;
    const key = `ds:${ds}`;
    btn.addEventListener("click", () => {
      if (pendingRemoveKey !== key) {
        setPendingRemove(key);
        renderLibraryItems($("#library-filter").value);
        return;
      }
      runLibraryRemove(ds, btn);
    });
  });
}

// ── Collapsible Full-Width Library Explorer ──────────────────────────────

let explorerOpen = false;
let explorerTab = "traditions";

export const expWorksState = {
  collection: "",
  period: "",
  author: "",
  letter: "",
  query: "",
  installedOnly: false,
  sort: "tokens_desc",
  offset: 0,
  limit: 60,
  authorSearch: "",
};

export const expPerseusState = {
  query: "",
  source: "",
  letter: "",
  installedOnly: false,
  offset: 0,
  limit: 60,
};

export const expDsState = {
  query: "",
  shelf: "all",
  category: "all",
  kind: "all",
  status: "all",
  license: "all",
  sort: "default",
};

export const expCommState = {
  query: "",
  author: "",
  book: "",
};

const ALPHA_LETTERS = [
  "",
  "A", "B", "C", "D", "E", "F", "G", "H", "I", "J", "K", "L", "M",
  "N", "O", "P", "Q", "R", "S", "T", "U", "V", "W", "X", "Y", "Z", "#",
];

function openAndCollapse(target, opts = {}) {
  closeLibraryExplorer();
  openTarget(target, opts);
}

export function closeAllPopovers() {
  const ep = $("#engine-popover");
  const ex = $("#export-menu");
  const mt = $("#more-tools-menu");
  if (ep) ep.classList.add("hidden");
  if (ex) ex.classList.add("hidden");
  if (mt) mt.classList.add("hidden");
  if ($("#btn-export")) $("#btn-export").setAttribute("aria-expanded", "false");
  if ($("#btn-more-tools")) $("#btn-more-tools").setAttribute("aria-expanded", "false");
}

export function closeLibraryExplorer() {
  explorerOpen = false;
  const el = $("#library-explorer");
  if (el) el.classList.add("hidden");
  const btn = $("#btn-explore-library");
  if (btn) {
    btn.classList.remove("active");
    btn.setAttribute("aria-expanded", "false");
  }
}

export async function openLibraryExplorer(tabId = null) {
  if (ui.linearaOpen) closeLinearAStudio();
  explorerOpen = true;
  const el = $("#library-explorer");
  if (el) el.classList.remove("hidden");
  const btn = $("#btn-explore-library");
  if (btn) {
    btn.classList.add("active");
    btn.setAttribute("aria-expanded", "true");
  }
  if (tabId) switchExplorerTab(tabId, { skipFetch: !ui.explorerData });
  if (!ui.explorerData) {
    await loadExplorerOverview();
  } else {
    renderExplorerAll();
    if (explorerTab === "works") loadExplorerWorks();
    if (explorerTab === "perseus") loadExplorerPerseus();
  }
}

export function toggleLibraryExplorer(tabId = null) {
  if (explorerOpen && (!tabId || tabId === explorerTab)) {
    closeLibraryExplorer();
  } else {
    openLibraryExplorer(tabId);
  }
}

export function switchExplorerTab(tabId, opts = {}) {
  explorerTab = tabId || "traditions";
  $$(".exp-tab").forEach((b) => {
    const active = b.dataset.expTab === explorerTab;
    b.classList.toggle("active", active);
    b.setAttribute("aria-selected", active ? "true" : "false");
  });
  $$(".exp-pane").forEach((p) => {
    p.classList.toggle("active", p.id === `exp-pane-${explorerTab}`);
  });
  if (!opts.skipFetch && ui.explorerData) {
    if (explorerTab === "works") {
      renderExplorerAuthorsRail();
      loadExplorerWorks();
    } else if (explorerTab === "perseus") {
      loadExplorerPerseus();
    } else if (explorerTab === "datasets") {
      renderExplorerDatasets();
    } else if (explorerTab === "packs") {
      renderExplorerPacks();
    } else if (explorerTab === "bible") {
      renderExplorerBible();
    } else {
      renderExplorerTraditions();
    }
  }
}

export async function loadExplorerOverview() {
  const bar = $("#explorer-summary-bar");
  if (bar) bar.textContent = "Loading library catalog…";
  try {
    ui.explorerData = await apiGet("/api/explorer");
    if (ui.explorerData && ui.explorerData.library) {
      ui.cachedLibrary = ui.explorerData.library;
    }
    populateExplorerFilterSelects();
    renderExplorerAll();
    if (explorerTab === "works") loadExplorerWorks();
    if (explorerTab === "perseus") loadExplorerPerseus();
  } catch (err) {
    if (bar) bar.textContent = `Could not load explorer: ${err.message}`;
  }
}

function populateExplorerFilterSelects() {
  if (!ui.explorerData) return;
  const colSel = $("#exp-works-collection");
  if (colSel) {
    const cur = expWorksState.collection;
    colSel.innerHTML =
      `<option value="">All 8 Collections (3,844 works)</option>` +
      (ui.explorerData.collections || [])
        .map(
          (c) =>
            `<option value="${esc(c.id)}">${esc(c.title)} (${Number(c.works || 0).toLocaleString()} works${c.installed ? " · installed" : ""})</option>`
        )
        .join("");
    colSel.value = cur;
  }

  const perSel = $("#exp-works-period");
  if (perSel) {
    const cur = expWorksState.period;
    perSel.innerHTML =
      `<option value="">All Periods (${(ui.explorerData.periods || []).length})</option>` +
      (ui.explorerData.periods || [])
        .map((p) => `<option value="${esc(p.period)}">${esc(p.period)} (${p.works})</option>`)
        .join("");
    perSel.value = cur;
  }

  const shelfSel = $("#exp-ds-shelf");
  if (shelfSel) {
    const cur = expDsState.shelf;
    shelfSel.innerHTML =
      `<option value="all">All Shelves</option>` +
      ((ui.explorerData.library && ui.explorerData.library.shelves) || [])
        .map(
          (s) =>
            `<option value="${esc(s.id)}">${esc(s.label)} (${s.installed_count}/${s.total_count})</option>`
        )
        .join("");
    shelfSel.value = cur;
  }

  const ntEdSel = $("#exp-nt-edition");
  if (ntEdSel && ui.explorerData.bible && ui.explorerData.bible.nt_editions) {
    const cur = ntEdSel.value || state.currentParams.edition || "nestle1904";
    ntEdSel.innerHTML = ui.explorerData.bible.nt_editions
      .map((e) => `<option value="${esc(e.id)}">${esc(e.label || e.id)}</option>`)
      .join("");
    if (ui.explorerData.bible.nt_editions.some((e) => e.id === cur)) ntEdSel.value = cur;
  }

  const commAuth = $("#exp-comm-author");
  if (commAuth && ui.explorerData.commentaries) {
    const cur = expCommState.author;
    commAuth.innerHTML =
      `<option value="">All Fathers &amp; Catenae (${(ui.explorerData.commentaries.authors || []).length})</option>` +
      (ui.explorerData.commentaries.authors || [])
        .map((a) => `<option value="${esc(a.name)}">${esc(a.name)} (${a.count})</option>`)
        .join("");
    commAuth.value = cur;
  }

  const commBook = $("#exp-comm-book");
  if (commBook && ui.explorerData.commentaries) {
    const cur = expCommState.book;
    commBook.innerHTML =
      `<option value="">All Biblical Books (${(ui.explorerData.commentaries.books || []).length})</option>` +
      (ui.explorerData.commentaries.books || [])
        .map((b) => `<option value="${esc(b.book)}">${esc(b.book)} (${b.count})</option>`)
        .join("");
    commBook.value = cur;
  }
}

function renderExplorerSummaryBar() {
  if (!ui.explorerData || !ui.explorerData.library) return;
  const s = ui.explorerData.library.summary || {};
  const bar = $("#explorer-summary-bar");
  if (!bar) return;
  bar.innerHTML = `
    <span class="explorer-summary-pill"><strong>${s.downloaded_count ?? 0}</strong> installed</span>
    <span class="explorer-summary-pill"><strong>${s.bundled_count ?? 0}</strong> bundled</span>
    <span class="explorer-summary-pill"><strong>${s.available_count ?? 0}</strong> downloadable</span>
    <span class="explorer-summary-pill"><strong>${esc(s.installed_size || "0 B")}</strong> on disk</span>
    <span class="explorer-summary-pill"><strong>${Number(s.greek_collection_works || 3844).toLocaleString()}</strong> OGC + <strong>${Number((ui.explorerData.perseus_summary && ui.explorerData.perseus_summary.total) || 1778).toLocaleString()}</strong> Perseus/First1K works</span>
  `;
  const dsTab = document.querySelector('[data-exp-tab="datasets"]');
  if (dsTab) dsTab.textContent = `All Datasets (${(ui.explorerData.library.items || []).length})`;
  const packTab = document.querySelector('[data-exp-tab="packs"]');
  if (packTab) packTab.textContent = `Curated Packs (${(ui.explorerData.library.packs || []).length})`;
}

function bindContextualResourceActions(container) {
  if (!container) return;
  container.querySelectorAll("[data-exp-open-feature]").forEach((btn) => {
    const target = btn.dataset.expOpenFeature;
    let meta = {};
    try {
      meta = JSON.parse(btn.dataset.featureMeta || "{}");
    } catch (_) {}
    btn.addEventListener("click", async () => {
      if (meta.show_translation) {
        state.showTranslation = true;
        syncReadingClasses();
      }
      closeLibraryExplorer();
      await openTarget(target, { doc: 0 });
      if (meta.inspector_tab) {
        const ws = $("#workspace");
        if (ws) ws.classList.remove("inspector-collapsed");
        syncFocusModeButton();
        switchInspectorTab(meta.inspector_tab);
      }
    });
  });
  container.querySelectorAll("[data-exp-syntax-target]").forEach((btn) => {
    const synTarget = btn.dataset.expSyntaxTarget;
    btn.addEventListener("click", () => {
      closeLibraryExplorer();
      const ws = $("#workspace");
      if (ws) ws.classList.remove("sidebar-collapsed");
      syncFocusModeButton();
      switchNavTab("search");
      switchSearchMode("syntax");
      const sel = $("#syntax-search-target");
      if (sel) sel.value = synTarget;
      const inp = $("#syntax-search-input");
      if (inp) inp.focus();
      showToast(`Syntax Search ready on ${synTarget}`);
    });
  });
  container.querySelectorAll("[data-exp-open-tool]").forEach((btn) => {
    const kind = btn.dataset.expOpenTool;
    btn.addEventListener("click", () => {
      closeLibraryExplorer();
      if (kind === "open_engine") {
        const pop = $("#engine-popover");
        if (pop) pop.classList.remove("hidden");
      } else if (kind === "open_semantic") {
        const ws = $("#workspace");
        if (ws) ws.classList.remove("sidebar-collapsed");
        syncFocusModeButton();
        switchNavTab("search");
        switchSearchMode("fts");
        const modeSel = $("#search-mode-select");
        if (modeSel) {
          modeSel.value = "semantic";
          modeSel.dispatchEvent(new Event("change"));
        }
        const inp = $("#search-query-input");
        if (inp) inp.focus();
      } else if (kind === "open_restore") {
        state.showRestore = true;
        syncReadingClasses();
        loadRestoreStatus();
        const inp = $("#restore-text-input");
        if (inp) inp.focus();
      }
    });
  });
  container.querySelectorAll("[data-exp-open-lineara]").forEach((btn) => {
    const tab = btn.dataset.expOpenLineara || "manuscripts";
    btn.addEventListener("click", () => {
      openLinearAStudio(null, tab);
    });
  });
  container.querySelectorAll("[data-exp-browse-col]").forEach((btn) => {
    const colId = btn.dataset.expBrowseCol;
    btn.addEventListener("click", () => {
      expWorksState.collection = colId || "";
      expWorksState.author = "";
      expWorksState.letter = "";
      expWorksState.offset = 0;
      if ($("#exp-works-collection")) $("#exp-works-collection").value = expWorksState.collection;
      switchExplorerTab("works");
    });
  });
}

function renderExplorerDatasetCard(it) {
  const isOk = it.status === "installed" || it.status === "bundled";
  const isByo = it.status === "available" && it.can_download === false;
  const key = `ds:${it.id}`;
  const confirming = pendingRemoveKey === key;
  const actions = [];

  if (it.can_open && it.open_spec) {
    actions.push(
      `<button type="button" class="btn-primary btn-sm" data-exp-open-ds="${esc(it.open_spec)}">Open in Reader</button>`
    );
    if (it.collection_id) {
      actions.push(
        `<button type="button" class="btn-subtle btn-sm" data-exp-browse-col="${esc(it.collection_id)}">Browse Works</button>`
      );
    }
  } else if (it.action_kind === "open_reader_feature" && it.action_target) {
    actions.push(
      `<button type="button" class="btn-primary btn-sm" data-exp-open-feature="${esc(it.action_target)}" data-feature-meta="${esc(JSON.stringify(it.action_meta || {}))}">${esc(it.action_label || "Open in Reader")}</button>`
    );
  } else if (it.action_kind === "syntax_search" && it.action_target) {
    actions.push(
      `<button type="button" class="btn-primary btn-sm" data-exp-syntax-target="${esc(it.action_target)}">${esc(it.action_label || "Search Syntax")}</button>`
    );
    if (it.secondary_open_target) {
      actions.push(
        `<button type="button" class="btn-subtle btn-sm" data-exp-open-ds="${esc(it.secondary_open_target)}">${esc(it.secondary_open_label || "Open in Reader")}</button>`
      );
    }
  } else if (it.action_kind === "open_lineara_archive") {
    actions.push(
      `<button type="button" class="btn-primary btn-sm" data-exp-open-lineara="${esc(it.action_target || "manuscripts")}">${esc(it.action_label || "Open Linear A Archive")}</button>`
    );
  } else if (it.action_kind === "open_engine" || it.action_kind === "open_semantic" || it.action_kind === "open_restore") {
    actions.push(
      `<button type="button" class="btn-primary btn-sm" data-exp-open-tool="${esc(it.action_kind)}">${esc(it.action_label || "Open Tool")}</button>`
    );
  }

  if (it.status === "available" && it.can_download !== false) {
    actions.push(
      `<button type="button" class="btn-primary btn-sm" data-exp-fetch-ds="${esc(it.id)}"${state.offline ? ' disabled title="Disabled in --offline mode"' : ""}>Download${it.size_display ? ` (${esc(it.size_display)})` : ""}</button>`
    );
  } else if (isByo) {
    const envHint = it.byo_env_var ? `Set ${it.byo_env_var}` : "Bring-your-own URL";
    actions.push(`<span class="muted-meta mono">${esc(envHint)}</span>`);
  }

  if (it.lexicon_id && isOk) {
    if (it.lexicon_active) {
      actions.push(`<span class="tag-badge ok">Active Lexicon</span>`);
      actions.push(
        `<button type="button" class="btn-subtle btn-sm" data-exp-deactivate-lex="${esc(it.lexicon_id)}">Disable</button>`
      );
    } else {
      actions.push(
        `<button type="button" class="btn-primary btn-sm" data-exp-activate-lex="${esc(it.lexicon_id)}">Activate Lexicon</button>`
      );
    }
  }
  if (it.can_remove) {
    actions.push(
      `<button type="button" class="${confirming ? "btn-danger-confirm" : "btn-danger-subtle"}" data-exp-remove-ds="${esc(it.id)}">${confirming ? "Confirm remove?" : "Remove"}</button>`
    );
  }

  const statusLabel = isByo ? "bring-your-own" : it.status;
  const kindClass = it.resource_kind ? `kind-${it.resource_kind}` : "";
  const descText = it.clean_description || it.description || "";
  const roleNote = it.non_reader_note
    ? `<div class="exp-role-note">${esc(it.non_reader_note)}</div>`
    : (!isOk && it.usage_hint ? `<div class="exp-usage-hint">${esc(it.usage_hint)}</div>` : "");
  return `
    <div class="exp-ds-card ${kindClass}">
      <div>
        <div class="exp-ds-card-badges">
          ${it.resource_kind_label ? `<span class="kind-pill ${kindClass}">${esc(it.resource_kind_label)}</span>` : ""}
          <span class="tag-badge ${isOk ? "ok" : ""}">${esc(statusLabel)}</span>
        </div>
        <div class="exp-ds-card-title">${esc(it.title || it.id)}</div>
        <div class="exp-ds-card-desc">${esc(descText)}</div>
        ${roleNote}
      </div>
      <div class="exp-ds-card-foot">
        <div class="lib-item-meta">
          <span class="mono">${esc(it.id)}</span>
          ${it.size_display ? `<span>· ${esc(it.size_display)}</span>` : ""}
          ${(it.license_display || it.license) ? `<span>· ${esc(it.license_display || it.license)}</span>` : ""}
        </div>
        ${actions.length ? `<div class="lib-actions">${actions.join("")}</div>` : ""}
      </div>
    </div>`;
}

function bindExplorerDatasetActions(container) {
  if (!container) return;
  container.querySelectorAll("[data-exp-open-ds]").forEach((btn) => {
    const spec = btn.dataset.expOpenDs;
    btn.addEventListener("click", () => {
      if (spec === "nt") openAndCollapse("John 1:1-18");
      else if (spec === "lxx") openAndCollapse("Gen 1:1-5");
      else openAndCollapse(spec, { doc: 0 });
    });
  });
  bindContextualResourceActions(container);
  container.querySelectorAll("[data-exp-fetch-ds]").forEach((btn) => {
    const ds = btn.dataset.expFetchDs;
    const idle = btn.textContent;
    btn.addEventListener("click", () => runLibraryInstall(ds, btn, idle));
  });
  container.querySelectorAll("[data-exp-activate-lex]").forEach((btn) => {
    const lid = btn.dataset.expActivateLex;
    btn.addEventListener("click", async () => {
      btn.disabled = true;
      btn.textContent = "Activating…";
      try {
        await apiPost("/api/lexicon/activate", { id: lid });
        await loadExplorerOverview();
        renderLibraryAll();
        showToast(`Activated ${lid} dictionary`);
      } catch (err) {
        showToast(`Activation failed: ${err.message}`, 4000);
        btn.disabled = false;
        btn.textContent = "Activate Lexicon";
      }
    });
  });
  container.querySelectorAll("[data-exp-deactivate-lex]").forEach((btn) => {
    const lid = btn.dataset.expDeactivateLex;
    btn.addEventListener("click", async () => {
      btn.disabled = true;
      btn.textContent = "Disabling…";
      try {
        await apiPost("/api/lexicon/deactivate", { id: lid });
        await loadExplorerOverview();
        renderLibraryAll();
        showToast(`Disabled ${lid} dictionary`);
      } catch (err) {
        showToast(`Disable failed: ${err.message}`, 4000);
        btn.disabled = false;
        btn.textContent = "Disable";
      }
    });
  });
  container.querySelectorAll("[data-exp-remove-ds]").forEach((btn) => {
    const ds = btn.dataset.expRemoveDs;
    const key = `ds:${ds}`;
    btn.addEventListener("click", () => {
      if (pendingRemoveKey !== key) {
        setPendingRemove(key);
        renderExplorerAll();
        return;
      }
      runLibraryRemove(ds, btn);
    });
  });
}

export function renderExplorerTraditions() {
  if (!ui.explorerData || !ui.explorerData.library) return;
  const shelves = ui.explorerData.library.shelves || [];
  const items = ui.explorerData.library.items || [];
  const grid = $("#exp-shelves-grid");
  if (grid) {
    grid.innerHTML = shelves
      .map((s) => {
        const pct = s.total_count > 0 ? Math.round((s.installed_count / s.total_count) * 100) : 0;
        return `
        <button type="button" class="exp-shelf-card ${ui.explorerSelectedShelf === s.id ? "active" : ""}" data-shelf-pick="${esc(s.id)}">
          <div class="exp-shelf-top">
            <span class="exp-shelf-title">${esc(s.label)}</span>
            <span class="tag-badge ${s.installed_count > 0 ? "ok" : ""}">${s.installed_count}/${s.total_count} ready</span>
          </div>
          <div class="exp-shelf-span">${esc(s.span)}</div>
          <div class="exp-shelf-desc">${esc(s.description)}</div>
          <div class="exp-shelf-progress"><span style="width:${pct}%"></span></div>
        </button>`;
      })
      .join("");
    grid.querySelectorAll("[data-shelf-pick]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const sid = btn.dataset.shelfPick;
        ui.explorerSelectedShelf = ui.explorerSelectedShelf === sid ? null : sid;
        renderExplorerTraditions();
      });
    });
  }

  const detail = $("#exp-shelf-detail");
  const clearBtn = $("#btn-exp-clear-shelf");
  if (detail) {
    const activeShelf = shelves.find((s) => s.id === ui.explorerSelectedShelf);
    if (activeShelf) {
      detail.classList.remove("hidden");
      if (clearBtn) clearBtn.classList.remove("hidden");
      $("#exp-shelf-detail-title").textContent = `${activeShelf.label} (${activeShelf.installed_count}/${activeShelf.total_count} ready)`;
      $("#exp-shelf-detail-desc").textContent = activeShelf.description;
      const shelfItems = items.filter((it) => it.shelf === activeShelf.id);
      const listWrap = $("#exp-shelf-detail-items");
      listWrap.innerHTML = shelfItems.map(renderExplorerDatasetCard).join("");
      bindExplorerDatasetActions(listWrap);
    } else {
      detail.classList.add("hidden");
      if (clearBtn) clearBtn.classList.add("hidden");
    }
  }

  const colGrid = $("#exp-collections-grid");
  if (colGrid) {
    const cols = ui.explorerData.collections || [];
    colGrid.innerHTML = cols
      .map((c) => {
        const tokensM = (Number(c.tokens || 0) / 1e6).toFixed(2);
        const key = `ds:${c.asset_name}`;
        const confirming = pendingRemoveKey === key;
        return `
          <div class="exp-collection-card">
            <div class="exp-collection-head">
              <div>
                <div class="exp-collection-title">${esc(c.title)}</div>
                <div class="exp-shelf-span">${esc(c.period || "")} · <span class="mono">${esc(c.id)}</span></div>
              </div>
              <span class="tag-badge ${c.installed ? "ok" : ""}">${c.installed ? "installed" : "available"}</span>
            </div>
            <div class="exp-collection-stats">
              <span><strong>${Number(c.works || 0).toLocaleString()}</strong> works</span>
              <span>· <strong>${Number(c.authors || 0).toLocaleString()}</strong> authors</span>
              <span>· <strong>${tokensM}M</strong> tokens</span>
              ${c.size_display ? `<span>· ${esc(c.size_display)}</span>` : ""}
            </div>
            <div class="exp-author-chips">
              ${(c.top_authors || [])
                .slice(0, 6)
                .map(
                  (a) =>
                    `<button type="button" class="exp-author-chip" data-jump-col="${esc(c.id)}" data-jump-author="${esc(a.name)}" title="Browse ${a.works} works by ${esc(a.name)}"><span class="exp-author-chip-name">${esc(a.name)}</span><span class="exp-author-chip-cnt">${a.works}</span></button>`
                )
                .join("")}
            </div>
            <div class="lib-actions">
              ${
                c.installed
                  ? `<button type="button" class="btn-primary btn-sm" data-open-col="${esc(c.id)}">Open in Reader</button>
                     <button type="button" class="btn-subtle btn-sm" data-browse-col="${esc(c.id)}">Browse ${Number(c.works || 0).toLocaleString()} Works</button>
                     <button type="button" class="${confirming ? "btn-danger-confirm" : "btn-danger-subtle"}" data-exp-remove-ds="${esc(c.asset_name)}">${confirming ? "Confirm remove?" : "Remove"}</button>`
                  : `<button type="button" class="btn-primary btn-sm" data-exp-fetch-ds="${esc(c.asset_name)}"${state.offline ? ' disabled title="Disabled in --offline mode"' : ""}>Download (${esc(c.size_display || "collection")})</button>
                     <button type="button" class="btn-subtle btn-sm" data-browse-col="${esc(c.id)}">Browse ${Number(c.works || 0).toLocaleString()} Works</button>`
              }
            </div>
          </div>`;
      })
      .join("");

    colGrid.querySelectorAll("[data-browse-col]").forEach((btn) => {
      btn.addEventListener("click", () => {
        expWorksState.collection = btn.dataset.browseCol || "";
        expWorksState.author = "";
        expWorksState.letter = "";
        expWorksState.offset = 0;
        if ($("#exp-works-collection")) $("#exp-works-collection").value = expWorksState.collection;
        switchExplorerTab("works");
      });
    });
    colGrid.querySelectorAll("[data-jump-author]").forEach((btn) => {
      btn.addEventListener("click", () => {
        expWorksState.collection = btn.dataset.jumpCol || "";
        expWorksState.author = btn.dataset.jumpAuthor || "";
        expWorksState.letter = "";
        expWorksState.offset = 0;
        if ($("#exp-works-collection")) $("#exp-works-collection").value = expWorksState.collection;
        switchExplorerTab("works");
      });
    });
    colGrid.querySelectorAll("[data-open-col]").forEach((btn) => {
      btn.addEventListener("click", () => openAndCollapse(btn.dataset.openCol, { doc: 0 }));
    });
    bindExplorerDatasetActions(colGrid);
  }
}

function renderAlphaBar(containerId, activeLetter, onSelect) {
  const bar = $(containerId);
  if (!bar) return;
  bar.innerHTML = ALPHA_LETTERS.map(
    (ltr) =>
      `<button type="button" class="exp-alpha-btn ${activeLetter === ltr ? "active" : ""}" data-alpha="${esc(ltr)}">${ltr || "All"}</button>`
  ).join("");
  bar.querySelectorAll("[data-alpha]").forEach((btn) => {
    btn.addEventListener("click", () => onSelect(btn.dataset.alpha || ""));
  });
}

export function renderExplorerAuthorsRail() {
  if (!ui.explorerData || !ui.explorerData.authors) return;
  renderAlphaBar("#exp-works-alpha", expWorksState.letter, (ltr) => {
    expWorksState.letter = ltr;
    expWorksState.author = "";
    expWorksState.offset = 0;
    renderExplorerAuthorsRail();
    loadExplorerWorks();
  });

  const listWrap = $("#exp-authors-list");
  const countEl = $("#exp-authors-count");
  if (!listWrap) return;

  const q = (expWorksState.authorSearch || "").trim().toLowerCase();
  const col = expWorksState.collection;
  const per = expWorksState.period;
  const ltr = expWorksState.letter;
  let pool = (q || col || per || ltr) ? (ui.explorerData.authors.all || []) : (ui.explorerData.authors.top || []);

  if (col) pool = pool.filter((a) => (a.collections || []).includes(col));
  if (per) pool = pool.filter((a) => (a.periods || []).includes(per));
  if (ltr) pool = pool.filter((a) => a.letter === ltr);
  if (q) pool = pool.filter((a) => (a.name || "").toLowerCase().includes(q));

  if (q || col || per || ltr) {
    pool = [...pool].sort((a, b) => b.works - a.works || a.name.localeCompare(b.name));
  }

  if (countEl) {
    countEl.textContent = (!q && !col && !per && !ltr)
      ? `Top ${pool.length} of ${ui.explorerData.authors.total.toLocaleString()}`
      : `${pool.length.toLocaleString()} shown`;
  }

  const rowsHtml = [
    `<button type="button" class="exp-author-row ${!expWorksState.author ? "active" : ""}" data-pick-author=""><span>All Authors</span><span class="muted-meta">—</span></button>`,
    ...pool.slice(0, 200).map(
      (a) =>
        `<button type="button" class="exp-author-row ${expWorksState.author === a.name ? "active" : ""}" data-pick-author="${esc(a.name)}"><span>${esc(a.name)}</span><span class="muted-meta">${a.works}</span></button>`
    ),
  ];
  listWrap.innerHTML = rowsHtml.join("");
  listWrap.querySelectorAll("[data-pick-author]").forEach((btn) => {
    btn.addEventListener("click", () => {
      expWorksState.author = btn.dataset.pickAuthor || "";
      expWorksState.offset = 0;
      renderExplorerAuthorsRail();
      loadExplorerWorks();
    });
  });
}

function renderExplorerWorksChips() {
  const wrap = $("#exp-works-active-chips");
  if (!wrap) return;
  const chips = [];
  if (expWorksState.collection) chips.push({ key: "collection", label: `Collection: ${expWorksState.collection}` });
  if (expWorksState.period) chips.push({ key: "period", label: `Period: ${expWorksState.period}` });
  if (expWorksState.author) chips.push({ key: "author", label: `Author: ${expWorksState.author}` });
  if (expWorksState.letter) chips.push({ key: "letter", label: `Starts with: ${expWorksState.letter}` });
  if (expWorksState.installedOnly) chips.push({ key: "installedOnly", label: "Downloaded only" });
  if (!chips.length) {
    wrap.classList.add("hidden");
    wrap.innerHTML = "";
    return;
  }
  wrap.classList.remove("hidden");
  wrap.innerHTML = chips
    .map(
      (c) =>
        `<span class="exp-active-chip">${esc(c.label)} <button type="button" data-clear-chip="${esc(c.key)}" aria-label="Remove filter">✕</button></span>`
    )
    .join("");
  wrap.querySelectorAll("[data-clear-chip]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const k = btn.dataset.clearChip;
      if (k === "collection") {
        expWorksState.collection = "";
        if ($("#exp-works-collection")) $("#exp-works-collection").value = "";
      } else if (k === "period") {
        expWorksState.period = "";
        if ($("#exp-works-period")) $("#exp-works-period").value = "";
      } else if (k === "author") {
        expWorksState.author = "";
      } else if (k === "letter") {
        expWorksState.letter = "";
      } else if (k === "installedOnly") {
        expWorksState.installedOnly = false;
        if ($("#exp-works-installed")) $("#exp-works-installed").checked = false;
      }
      expWorksState.offset = 0;
      renderExplorerAuthorsRail();
      loadExplorerWorks();
    });
  });
}

export async function loadExplorerWorks() {
  renderExplorerWorksChips();
  const meta = $("#exp-works-meta");
  const grid = $("#exp-works-grid");
  if (!grid) return;
  const params = new URLSearchParams({
    limit: String(expWorksState.limit),
    offset: String(expWorksState.offset),
    sort: expWorksState.sort || "tokens_desc",
  });
  if (expWorksState.collection) params.set("collection", expWorksState.collection);
  if (expWorksState.period) params.set("period", expWorksState.period);
  if (expWorksState.author) params.set("author", expWorksState.author);
  if (expWorksState.letter) params.set("letter", expWorksState.letter);
  if (expWorksState.query) params.set("q", expWorksState.query);
  if (expWorksState.installedOnly) params.set("installed_only", "1");

  if (meta) meta.textContent = "Loading works…";
  try {
    const data = await apiGet(`/api/collections?${params}`);
    const shownEnd = Math.min(data.offset + data.works.length, data.total);
    if (meta) {
      meta.textContent = data.total
        ? `${data.total.toLocaleString()} matching works (showing ${data.offset + 1}–${shownEnd})`
        : "No works match the current filters.";
    }
    if ($("#btn-exp-works-prev")) $("#btn-exp-works-prev").disabled = data.offset <= 0;
    if ($("#btn-exp-works-next")) $("#btn-exp-works-next").disabled = data.offset + data.works.length >= data.total;
    if (!data.works.length) {
      grid.innerHTML = `<div class="muted-meta">Try clearing a filter or unchecking "Downloaded only".</div>`;
      return;
    }
    grid.innerHTML = data.works
      .map((w) => {
        const authDisp = w.english_author
          ? `${w.english_author} (${w.author})`
          : w.author || "Unknown";
        const titleDisp = w.english_title
          ? `${w.english_title} (${w.title})`
          : w.title || w.work_id;
        return `
        <div class="exp-work-card">
          <div>
            <div class="exp-ds-card-top">
              <span class="exp-work-author">${esc(authDisp)}</span>
              <span class="tag-badge ${w.installed ? "ok" : ""}">${w.installed ? "ready" : esc(w.period || w.collection)}</span>
            </div>
            <div class="exp-work-title">${esc(titleDisp)}</div>
            ${w.greek_title && w.greek_title !== w.title ? `<div class="muted-meta">${esc(w.greek_title)}</div>` : ""}
          </div>
          <div>
            <div class="lib-item-meta">
              <span class="mono">${esc(w.work_id)}</span>
              ${w.tlg ? `<span class="mono">· ${esc(w.tlg)}</span>` : ""}
              <span>· ${Number(w.tokens || 0).toLocaleString()} tok</span>
              <span>· ${esc(w.collection)}</span>
            </div>
            <div class="lib-actions">
              <button type="button" class="btn-primary btn-sm" data-exp-open-work="${esc(w.work_id)}">${w.installed ? "Open Work" : "Open (fetches collection)"}</button>
              ${
                !w.installed && w.asset_name
                  ? `<button type="button" class="btn-subtle btn-sm" data-exp-fetch-ds="${esc(w.asset_name)}"${state.offline ? ' disabled title="Disabled in --offline mode"' : ""}>Download Collection</button>`
                  : ""
              }
            </div>
          </div>
        </div>`;
      })
      .join("");
    grid.querySelectorAll("[data-exp-open-work]").forEach((btn) => {
      btn.addEventListener("click", () => openAndCollapse(btn.dataset.expOpenWork, { doc: 0 }));
    });
    bindExplorerDatasetActions(grid);
  } catch (err) {
    if (meta) meta.textContent = err.message;
  }
}

function renderExplorerBible() {
  if (!ui.explorerData || !ui.explorerData.bible) return;
  const ntWrap = $("#exp-nt-groups");
  if (ntWrap) {
    ntWrap.innerHTML = (ui.explorerData.bible.nt_groups || [])
      .map(
        (g) => `
        <div>
          <div class="exp-canon-label">${esc(g.group)} (${g.books.length})</div>
          <div class="exp-book-chips">
            ${g.books
              .map(
                (b) =>
                  `<button type="button" class="exp-book-btn" data-exp-open-nt="${esc(b.open_target)}">${esc(b.label)}</button>`
              )
              .join("")}
          </div>
        </div>`
      )
      .join("");
    ntWrap.querySelectorAll("[data-exp-open-nt]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const ed = ($("#exp-nt-edition") && $("#exp-nt-edition").value) || "nestle1904";
        openAndCollapse(btn.dataset.expOpenNt, { edition: ed });
      });
    });
  }

  const lxxWrap = $("#exp-lxx-groups");
  if (lxxWrap) {
    lxxWrap.innerHTML = (ui.explorerData.bible.lxx_groups || [])
      .map(
        (g) => `
        <div>
          <div class="exp-canon-label">${esc(g.group)} (${g.books.length})</div>
          <div class="exp-book-chips">
            ${g.books
              .map(
                (b) =>
                  `<button type="button" class="exp-book-btn" data-exp-open-lxx="${esc(b.open_target)}" title="${esc(b.work_id)}">${esc(b.title)}</button>`
              )
              .join("")}
          </div>
        </div>`
      )
      .join("");
    lxxWrap.querySelectorAll("[data-exp-open-lxx]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const num = ($("#exp-lxx-numbering") && $("#exp-lxx-numbering").value) || "lxx";
        openAndCollapse(btn.dataset.expOpenLxx, { numbering: num });
      });
    });
  }

  renderExplorerCommentaries();
}

export function renderExplorerCommentaries() {
  if (!ui.explorerData || !ui.explorerData.commentaries) return;
  const grid = $("#exp-comm-grid");
  const meta = $("#exp-comm-meta");
  if (!grid) return;
  const q = (expCommState.query || "").trim().toLowerCase();
  const auth = expCommState.author;
  const book = expCommState.book;
  const rows = (ui.explorerData.commentaries.items || []).filter((c) => {
    if (auth && c.author !== auth) return false;
    if (book && c.book !== book) return false;
    if (!q) return true;
    return (
      (c.title || "").toLowerCase().includes(q) ||
      (c.author || "").toLowerCase().includes(q) ||
      (c.book || "").toLowerCase().includes(q) ||
      (c.work_id || "").toLowerCase().includes(q)
    );
  });
  if (meta) meta.textContent = `${rows.length} of ${ui.explorerData.commentaries.total} commentary series shown`;
  if (!rows.length) {
    grid.innerHTML = `<div class="muted-meta">No commentaries match the current filters.</div>`;
    return;
  }
  grid.innerHTML = rows
    .map(
      (c) => `
      <div class="exp-ds-card">
        <div>
          <div class="exp-ds-card-top">
            <div class="exp-ds-card-title">${esc(c.author || "Patristic")} · ${esc(c.book || "")}</div>
            <span class="tag-badge ${c.cached ? "ok" : ""}">${c.cached ? "cached" : esc(c.kind || "commentary")}</span>
          </div>
          <div class="exp-work-title">${esc(c.title || c.work_id)}</div>
        </div>
        <div>
          <div class="lib-item-meta">
            <span class="mono">${esc(c.work_id)}</span>
            ${c.source ? `<span>· ${esc(c.source)}</span>` : ""}
          </div>
          <div class="lib-actions">
            <button type="button" class="btn-primary btn-sm" data-exp-open-comm="${esc(c.work_id)}">Open Commentary</button>
          </div>
        </div>
      </div>`
    )
    .join("");
  grid.querySelectorAll("[data-exp-open-comm]").forEach((btn) => {
    btn.addEventListener("click", () => openAndCollapse(btn.dataset.expOpenComm, { doc: 0 }));
  });
}

export async function loadExplorerPerseus() {
  renderAlphaBar("#exp-perseus-alpha", expPerseusState.letter, (ltr) => {
    expPerseusState.letter = ltr;
    expPerseusState.offset = 0;
    loadExplorerPerseus();
  });
  const meta = $("#exp-perseus-meta");
  const grid = $("#exp-perseus-grid");
  if (!grid) return;
  const params = new URLSearchParams({
    limit: String(expPerseusState.limit),
    offset: String(expPerseusState.offset),
  });
  if (expPerseusState.query) params.set("q", expPerseusState.query);
  if (expPerseusState.source) params.set("source", expPerseusState.source);
  if (expPerseusState.letter) params.set("letter", expPerseusState.letter);
  if (expPerseusState.installedOnly) params.set("installed_only", "1");

  if (meta) meta.textContent = "Loading Perseus & First1KGreek works…";
  try {
    const data = await apiGet(`/api/perseus-catalog?${params}`);
    const shownEnd = Math.min(data.offset + data.works.length, data.total);
    if (meta) {
      meta.textContent = data.total
        ? `${data.total.toLocaleString()} matching works (showing ${data.offset + 1}–${shownEnd})`
        : "No Perseus/First1KGreek works match.";
    }
    if ($("#btn-exp-perseus-prev")) $("#btn-exp-perseus-prev").disabled = data.offset <= 0;
    if ($("#btn-exp-perseus-next")) $("#btn-exp-perseus-next").disabled = data.offset + data.works.length >= data.total;
    if (!data.works.length) {
      grid.innerHTML = `<div class="muted-meta">Try clearing the filter or unchecking "Fetched locally".</div>`;
      return;
    }
    grid.innerHTML = data.works
      .map(
        (w) => `
        <div class="exp-work-card">
          <div>
            <div class="exp-ds-card-top">
              <span class="exp-work-author">${esc(w.author || "Unknown")}</span>
              <span class="tag-badge ${w.installed ? "ok" : ""}">${
                w.installed_via
                  ? `ready (${esc(w.installed_via)})`
                  : w.installed
                    ? "cached"
                    : esc(w.source || "")
              }</span>
            </div>
            <div class="exp-work-title">${esc(w.title || w.id)}</div>
            ${w.greek_title && w.greek_title !== w.title ? `<div class="muted-meta">${esc(w.greek_title)}</div>` : ""}
          </div>
          <div>
            <div class="lib-item-meta">
              <span class="mono">${esc(w.id)}</span>
              ${w.ogc_work_id ? `<span class="mono">· ${esc(w.ogc_work_id)}</span>` : ""}
              <span>· ${esc(w.source || "")}</span>
            </div>
            <div class="lib-actions">
              <button type="button" class="btn-primary btn-sm" data-exp-open-perseus="${esc(w.open_target || w.id)}">Open Work</button>
            </div>
          </div>
        </div>`
      )
      .join("");
    grid.querySelectorAll("[data-exp-open-perseus]").forEach((btn) => {
      btn.addEventListener("click", () => openAndCollapse(btn.dataset.expOpenPerseus, { doc: 0 }));
    });
  } catch (err) {
    if (meta) meta.textContent = err.message;
  }
}

export function renderExplorerDatasets() {
  if (!ui.explorerData || !ui.explorerData.library) return;
  const kindWrap = $("#exp-ds-kind-pills");
  if (kindWrap) {
    const kinds = ui.explorerData.library.resource_kinds || [];
    kindWrap.innerHTML = kinds
      .map(
        (k) =>
          `<button type="button" class="lib-pill ${expDsState.kind === k.id ? "active" : ""}" data-exp-kind="${esc(k.id)}">${esc(k.label)} (${k.count})</button>`
      )
      .join("");
    kindWrap.querySelectorAll("[data-exp-kind]").forEach((btn) => {
      btn.addEventListener("click", () => {
        expDsState.kind = btn.dataset.expKind || "all";
        renderExplorerDatasets();
      });
    });
  }

  const q = (expDsState.query || "").trim().toLowerCase();
  let items = (ui.explorerData.library.items || []).filter((it) => {
    if (expDsState.shelf !== "all" && it.shelf !== expDsState.shelf) return false;
    if (expDsState.kind !== "all" && it.resource_kind !== expDsState.kind) return false;
    if (expDsState.category !== "all" && it.category !== expDsState.category) return false;
    if (expDsState.license !== "all" && it.license_tier !== expDsState.license) return false;
    if (expDsState.status === "byo") {
      if (!(it.status === "available" && it.can_download === false)) return false;
    } else if (expDsState.status === "available") {
      if (!(it.status === "available" && it.can_download !== false)) return false;
    } else if (expDsState.status !== "all" && it.status !== expDsState.status) {
      return false;
    }
    if (!q) return true;
    return (
      (it.id || "").toLowerCase().includes(q) ||
      (it.title || "").toLowerCase().includes(q) ||
      (it.description || "").toLowerCase().includes(q) ||
      (it.resource_kind_label || "").toLowerCase().includes(q) ||
      (it.shelf_label || "").toLowerCase().includes(q) ||
      (it.license || "").toLowerCase().includes(q)
    );
  });

  if (expDsState.sort === "title") {
    items = [...items].sort((a, b) => String(a.title || a.id).localeCompare(String(b.title || b.id)));
  } else if (expDsState.sort === "status") {
    const rank = { bundled: 0, installed: 1, available: 2 };
    items = [...items].sort((a, b) => (rank[a.status] ?? 9) - (rank[b.status] ?? 9) || String(a.id).localeCompare(String(b.id)));
  } else if (expDsState.sort === "size_desc") {
    items = [...items].sort((a, b) => Number(b.bytes || 0) - Number(a.bytes || 0));
  }

  const meta = $("#exp-ds-meta");
  if (meta) meta.textContent = `Showing ${items.length} of ${(ui.explorerData.library.items || []).length} library resources`;
  const grid = $("#exp-ds-grid");
  if (!grid) return;
  if (!items.length) {
    grid.innerHTML = `<div class="muted-meta">No resources match the current filters.</div>`;
    return;
  }
  grid.innerHTML = items.map(renderExplorerDatasetCard).join("");
  bindExplorerDatasetActions(grid);
}

function renderExplorerPacks() {
  if (!ui.explorerData || !ui.explorerData.library) return;
  const grid = $("#exp-packs-grid");
  if (!grid) return;
  const packs = ui.explorerData.library.packs || [];
  grid.innerHTML = packs
    .map((p) => {
      const key = `pack:${p.id}`;
      const confirming = pendingRemoveKey === key;
      const pct = p.total_count > 0 ? Math.round((p.installed_count / p.total_count) * 100) : 0;
      const installLabel =
        p.installed_count > 0 && p.missing_ids.length > 0
          ? `Install Missing (${p.missing_ids.length})`
          : `Install Pack (${p.size_hint})`;
      const installedSet = new Set(p.installed_ids || []);
      return `
        <div class="exp-pack-card">
          <div class="exp-ds-card-top">
            <div>
              <div class="exp-collection-title">${esc(p.title)}</div>
              <div class="exp-ds-card-desc">${esc(p.description || "")}</div>
            </div>
            <span class="tag-badge ${p.complete ? "ok" : ""}">${p.installed_count}/${p.total_count}</span>
          </div>
          <div class="exp-progress-track"><div class="exp-progress-fill" style="width:${pct}%"></div></div>
          <div class="lib-item-meta">
            <span class="mono">${esc(p.id)}</span>
            <span>· ${esc(p.size_hint || "")}</span>
            ${p.installed_bytes > 0 ? `<span>· ${esc(p.installed_size)} cached</span>` : ""}
          </div>
          <div class="pack-members">
            ${(p.items || [])
              .map((mid) => `<span class="pack-member-chip ${installedSet.has(mid) ? "ok" : ""}">${esc(mid)}</span>`)
              .join("")}
          </div>
          <div class="lib-actions">
            ${
              p.missing_ids && p.missing_ids.length
                ? `<button type="button" class="btn-primary btn-sm" data-exp-pack-install="${esc(p.id)}"${state.offline ? ' disabled title="Disabled in --offline mode"' : ""}>${esc(installLabel)}</button>`
                : `<span class="tag-badge ok">Complete</span>`
            }
            ${
              p.installed_ids && p.installed_ids.length
                ? `<button type="button" class="${confirming ? "btn-danger-confirm" : "btn-danger-subtle"}" data-exp-pack-remove="${esc(p.id)}">${confirming ? "Confirm remove?" : "Remove Pack"}</button>`
                : ""
            }
          </div>
        </div>`;
    })
    .join("");

  grid.querySelectorAll("[data-exp-pack-install]").forEach((btn) => {
    const pid = btn.dataset.expPackInstall;
    const label = btn.textContent;
    btn.addEventListener("click", () => runLibraryInstall(pid, btn, label));
  });
  grid.querySelectorAll("[data-exp-pack-remove]").forEach((btn) => {
    const pid = btn.dataset.expPackRemove;
    const key = `pack:${pid}`;
    btn.addEventListener("click", () => {
      if (pendingRemoveKey !== key) {
        setPendingRemove(key);
        renderExplorerPacks();
        return;
      }
      runLibraryRemove(pid, btn);
    });
  });
  loadExplorerSetupPlan();
}

let setupPlanData = null;
let setupRunning = false;

const SETUP_PROFILE_META = {
  core: {
    title: "Core Workbench",
    est: "~817 MB",
    desc: "All 8 Greek lexica, Aegean scripts, Biblical NT+LXX, core neural models (tagger/parser, embeddings, lacuna restorer), and pre-parsed syntax DBs.",
  },
  scholar: {
    title: "Scholar Complete",
    est: "~1.3 GB",
    desc: "Everything in Core plus all 2,792+ Classical/Hellenistic/Imperial/Byzantine/Patristic works, 7 epigraphy corpora, and DDbDP documentary papyri.",
  },
  all: {
    title: "Install Everything",
    est: "~1.6 GB",
    desc: "Every hosted downloadable dataset in PyAegean (all 8 predetermined stages; automatically skips bring-your-own slots).",
    featured: true,
  },
};

export async function loadExplorerSetupPlan() {
  const excludeNc = Boolean($("#exp-setup-exclude-nc") && $("#exp-setup-exclude-nc").checked);
  try {
    setupPlanData = await apiGet("/api/setup/plan", {
      profile: "all",
      exclude_nc: excludeNc ? "1" : "0",
    });
    renderExplorerSetupPanel();
  } catch (err) {
    const box = $("#exp-setup-profiles");
    if (box) box.innerHTML = `<div class="muted-meta">Could not load setup plan: ${esc(err.message)}</div>`;
  }
}

function renderExplorerSetupPanel(activeStageId = null) {
  const profBox = $("#exp-setup-profiles");
  const stageBox = $("#exp-setup-stages");
  if (!profBox || !stageBox || !setupPlanData) return;

  const profiles = setupPlanData.profiles || [];
  profBox.innerHTML = profiles
    .map((p) => {
      const meta = SETUP_PROFILE_META[p.id] || { title: p.id, est: "", desc: "" };
      const complete = p.missing_count === 0;
      const btnLabel = complete
        ? "Complete"
        : p.installed_count > 0
          ? `Download Remaining (${p.missing_count})`
          : `${meta.title} (${meta.est})`;
      return `
        <div class="exp-setup-profile-card ${meta.featured ? "featured" : ""}">
          <div class="exp-setup-profile-title">
            <span>${esc(meta.title)}</span>
            <span class="tag-badge ${complete ? "ok" : ""}">${p.installed_count}/${p.total_items}</span>
          </div>
          <div class="exp-setup-profile-desc">${esc(meta.desc)}</div>
          <div class="lib-actions">
            ${
              complete
                ? `<span class="tag-badge ok">All ${p.total_items} installed</span>`
                : `<button type="button" class="${meta.featured ? "btn-primary" : "btn-subtle"} btn-sm" data-exp-setup-run="${esc(p.id)}"${state.offline || setupRunning ? " disabled" : ""}>${esc(btnLabel)}</button>`
            }
          </div>
        </div>`;
    })
    .join("");

  profBox.querySelectorAll("[data-exp-setup-run]").forEach((btn) => {
    const prof = btn.dataset.expSetupRun;
    btn.addEventListener("click", () => runStagedSetup(prof));
  });

  const stages = setupPlanData.stages || [];
  stageBox.innerHTML = stages
    .map((st, idx) => {
      const done = (st.missing_ids || []).length === 0;
      const running = activeStageId === st.id;
      const cls = running ? "running" : done ? "done" : "";
      return `<span class="exp-stage-chip ${cls}" title="${esc(st.description || "")}">${idx + 1}/${stages.length} ${esc(st.title)} · ${(st.installed_ids || []).length}/${(st.items || []).length}</span>`;
    })
    .join("");
}

async function runStagedSetup(profile) {
  if (setupRunning || state.offline) return;
  const excludeNc = Boolean($("#exp-setup-exclude-nc") && $("#exp-setup-exclude-nc").checked);
  setupRunning = true;
  ui.setupStopRequested = false;

  const progWrap = $("#exp-setup-progress");
  const statusEl = $("#exp-setup-status-text");
  const fillEl = $("#exp-setup-progress-fill");
  const stopBtn = $("#btn-exp-setup-stop");
  if (progWrap) progWrap.classList.remove("hidden");
  if (stopBtn) stopBtn.disabled = false;

  try {
    const plan = await apiGet("/api/setup/plan", {
      profile,
      exclude_nc: excludeNc ? "1" : "0",
    });
    const queue = [];
    (plan.stages || []).forEach((st, idx) => {
      (st.missing_ids || []).forEach((id) => {
        queue.push({ id, stageId: st.id, stageTitle: st.title, stageNum: idx + 1, stageTotal: (plan.stages || []).length });
      });
    });

    if (queue.length === 0) {
      showToast(`Profile "${profile}" is already completely installed.`);
      return;
    }

    let doneCount = 0;
    let failCount = 0;
    for (const step of queue) {
      if (ui.setupStopRequested) {
        if (statusEl) statusEl.textContent = `Stopped after ${doneCount}/${queue.length} items (progress is saved and resumable).`;
        showToast(`Setup paused after ${doneCount} items — click again any time to resume.`, 4000);
        break;
      }
      renderExplorerSetupPanel(step.stageId);
      if (statusEl) {
        statusEl.textContent = `Stage ${step.stageNum}/${step.stageTotal} (${step.stageTitle}) · Downloading ${step.id} (${doneCount + 1}/${queue.length})…`;
      }
      try {
        const res = await apiPost("/api/library/fetch", { dataset: step.id });
        if (res && res.library) {
          ui.cachedLibrary = res.library;
          if (ui.explorerData) ui.explorerData.library = res.library;
        }
        if (res && res.failed && res.failed.length) {
          failCount += res.failed.length;
        }
      } catch (_err) {
        failCount += 1;
      }
      doneCount += 1;
      if (fillEl) fillEl.style.width = `${Math.round((doneCount / queue.length) * 100)}%`;
    }

    if (!ui.setupStopRequested) {
      const msg =
        failCount > 0
          ? `Staged setup finished (${doneCount - failCount} installed, ${failCount} failed).`
          : `Staged setup complete (${doneCount} assets installed for "${profile}").`;
      if (statusEl) statusEl.textContent = msg;
      showToast(msg, 4500);
    }
    await loadExplorerOverview();
    renderLibraryAll();
    await loadExplorerSetupPlan();
  } catch (err) {
    showToast(`Staged setup error: ${err.message}`, 4500);
  } finally {
    setupRunning = false;
    ui.setupStopRequested = false;
    renderExplorerSetupPanel(null);
    if (stopBtn) stopBtn.disabled = true;
  }
}

function renderExplorerAll() {
  if (!ui.explorerData) return;
  renderExplorerSummaryBar();
  renderExplorerTraditions();
  renderExplorerAuthorsRail();
  renderExplorerBible();
  renderExplorerDatasets();
  renderExplorerPacks();
}
