/* PyAegean Browser — Core state, DOM helpers, API client, theme & engine controls */

import { openLocalMTDrawer } from "./drawers.js";
import { reloadCurrentDocument, renderSyntaxSvg } from "./reading.js";

export const $ = (sel) => document.querySelector(sel);
export const $$ = (sel) => Array.from(document.querySelectorAll(sel));

export const ui = {
  cachedLibrary: null,
  libView: "datasets",
  libStatusFilter: "all",
  explorerData: null,
  explorerSelectedShelf: null,
  linearaOpen: false,
  linearaOverview: null,
  linearaSearchTimer: null,
  linearaDetail: null,
  linearaPlateMode: "both",
  linearaShowGlosses: true,
  linearaGalleryMode: "facsimile",
  linearaSignKind: "all",
  setupStopRequested: false,
  wordAbort: null,
};

export const state = {
  offline: false,
  catalog: null,
  doc: null,
  tokensById: new Map(),
  orderedTokenIds: [],
  selectedTokenId: null,
  wordCache: new Map(),
  diagramCache: new Map(),
  editRevision: 0,
  lemmaHighlight: null,
  activeConstructionKey: null,
  customTranslation: null,
  showInterlinear: true,
  showTranslation: true,
  showSideBySide: false,
  showPosColors: false,
  showUncertainty: false,
  showSyntax: false,
  showScansion: false,
  showParallels: false,
  showRestore: false,
  showLocalMT: false,
  diagramMode: "arcs",
  searchMode: "fts",
  retrievalMode: "lexical",
  embedStatus: null,
  restoreStatus: null,
  localMTStatus: null,
  localMTStyle: "modern",
  localMTIncludeNotes: false,
  localMTQuant: "Q5_K_M",
  localMTSetupOpen: false,
  localMTSetupUserToggled: false,
  localMTTmUserToggled: false,
  localMTDlPollTimer: null,
  reviewerName: "scholar",
  greekFontRem: 1.38,
  worksOffset: 0,
  worksLimit: 40,
  currentParams: {
    target: "John 1:1-18",
    doc: 0,
    edition: "nestle1904",
    numbering: "lxx",
    offset: 0,
    limit: 500,
  },
};

export function esc(val) {
  return String(val ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

export function safeHref(raw) {
  if (typeof raw !== "string") return "";
  const trimmed = raw.trim();
  if (!trimmed || /[\u0000-\u001F\u007F]/.test(trimmed)) return "";
  if (!/^https?:\/\//i.test(trimmed)) return "";
  try {
    const parsed = new URL(trimmed);
    if (parsed.protocol !== "http:" && parsed.protocol !== "https:") return "";
    if (!parsed.hostname) return "";
    return trimmed;
  } catch (_) {
    return "";
  }
}

let toastTimer = null;
export function showToast(msg, ms = 3200) {
  const el = $("#toast");
  el.textContent = msg;
  el.classList.remove("hidden");
  el.classList.remove("toast-enter");
  void el.offsetWidth;
  el.classList.add("toast-enter");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.add("hidden"), ms);
}

export async function apiGet(url, params, fetchOpts) {
  let fullUrl = url;
  if (params && typeof params === "object") {
    const qs = new URLSearchParams();
    for (const [k, v] of Object.entries(params)) {
      if (v !== undefined && v !== null && v !== "") qs.set(k, String(v));
    }
    const qstr = qs.toString();
    if (qstr) fullUrl += (fullUrl.includes("?") ? "&" : "?") + qstr;
  }
  const opts = { headers: { Accept: "application/json" } };
  if (fetchOpts && fetchOpts.signal) opts.signal = fetchOpts.signal;
  const res = await fetch(fullUrl, opts);
  const data = await res.json().catch(() => ({ error: `HTTP ${res.status}` }));
  if (!res.ok) throw new Error(data.error || `Request failed (${res.status})`);
  return data;
}

export async function apiPost(url, body, fetchOpts) {
  const opts = {
    method: "POST",
    headers: { "Content-Type": "application/json", Accept: "application/json" },
    body: JSON.stringify(body),
  };
  if (fetchOpts && fetchOpts.signal) opts.signal = fetchOpts.signal;
  const res = await fetch(url, opts);
  const data = await res.json().catch(() => ({ error: `HTTP ${res.status}` }));
  if (!res.ok) throw new Error(data.error || `Request failed (${res.status})`);
  return data;
}

// ── Theme & Layout Controls ──────────────────────────────────────────────

export function currentTheme() {
  return document.documentElement.getAttribute("data-theme") === "dark" ? "dark" : "light";
}

export function applyTheme(theme) {
  document.documentElement.setAttribute("data-theme", theme);
  try { localStorage.setItem("aegean-browser-theme", theme); } catch (_) {}
  state.diagramCache.clear();
  if (state.showSyntax && state.selectedTokenId !== null && state.doc) {
    const tok = state.tokensById.get(state.selectedTokenId);
    if (tok) renderSyntaxSvg(state.doc.sentences[tok.sentence_index], tok.id);
  }
}

export function toggleTheme() {
  applyTheme(currentTheme() === "dark" ? "light" : "dark");
}

export function syncFocusModeButton() {
  const ws = $("#workspace");
  const btn = $("#btn-focus-mode");
  if (!ws || !btn) return;
  const isFocus = ws.classList.contains("sidebar-collapsed") && ws.classList.contains("inspector-collapsed");
  btn.classList.toggle("active", isFocus);
  btn.setAttribute("aria-pressed", String(isFocus));
}

export function toggleFocusMode() {
  const ws = $("#workspace");
  if (!ws) return;
  const isFocus = ws.classList.contains("sidebar-collapsed") && ws.classList.contains("inspector-collapsed");
  ws.classList.toggle("sidebar-collapsed", !isFocus);
  ws.classList.toggle("inspector-collapsed", !isFocus);
  syncFocusModeButton();
}

export function applyFontSize() {
  document.documentElement.style.setProperty("--greek-size", `${state.greekFontRem.toFixed(2)}rem`);
}

function renderCalibrationBanner() {
  const banner = $("#calibration-banner");
  if (!banner) return;
  const cal = state.doc && state.doc.calibration_summary;
  if (!state.showUncertainty || !cal) {
    banner.classList.add("hidden");
    return;
  }
  banner.textContent = cal.note || (cal.calibrated
    ? `${cal.flagged_count || 0} calibrated token(s) flagged for review.`
    : "No calibrated confidence scores present; enable Schema-2 Calibration with the neural pipeline.");
  banner.classList.remove("hidden");
}

export function syncReadingClasses() {
  const sheet = $("#reading-sheet");
  sheet.classList.toggle("interlinear-on", state.showInterlinear);
  sheet.classList.toggle("side-by-side-on", Boolean(state.showSideBySide && state.showTranslation));
  sheet.classList.toggle("pos-colors-on", state.showPosColors);
  sheet.classList.toggle("uncertainty-on", state.showUncertainty);
  $("#toggle-interlinear").classList.toggle("active", state.showInterlinear);
  $("#toggle-translation").classList.toggle("active", state.showTranslation);
  const sbsBtn = $("#toggle-side-by-side");
  if (sbsBtn) sbsBtn.classList.toggle("active", Boolean(state.showSideBySide && state.showTranslation));

  const posBtn = $("#toggle-pos-colors");
  if (posBtn) {
    posBtn.classList.toggle("active", state.showPosColors);
    posBtn.setAttribute("aria-checked", String(Boolean(state.showPosColors)));
  }
  const uncBtn = $("#toggle-uncertainty");
  if (uncBtn) {
    uncBtn.classList.toggle("active", state.showUncertainty);
    uncBtn.setAttribute("aria-checked", String(Boolean(state.showUncertainty)));
  }
  $("#toggle-syntax").classList.toggle("active", state.showSyntax);
  $("#toggle-scansion").classList.toggle("active", state.showScansion);
  const parBtn = $("#toggle-parallels");
  if (parBtn) {
    parBtn.classList.toggle("active", state.showParallels);
    parBtn.setAttribute("aria-checked", String(Boolean(state.showParallels)));
  }
  const resBtn = $("#toggle-restore");
  if (resBtn) {
    resBtn.classList.toggle("active", state.showRestore);
    resBtn.setAttribute("aria-checked", String(Boolean(state.showRestore)));
  }
  const localMtBtn = $("#toggle-local-mt");
  if (localMtBtn) {
    localMtBtn.classList.toggle("active", state.showLocalMT);
    localMtBtn.setAttribute("aria-checked", String(Boolean(state.showLocalMT)));
  }

  const moreCount =
    (state.showPosColors ? 1 : 0) +
    (state.showUncertainty ? 1 : 0) +
    (state.showParallels ? 1 : 0) +
    (state.showRestore ? 1 : 0) +
    (state.showLocalMT ? 1 : 0);
  const moreBtn = $("#btn-more-tools");
  const moreBadge = $("#more-tools-badge");
  if (moreBtn) moreBtn.classList.toggle("active", moreCount > 0);
  if (moreBadge) {
    moreBadge.textContent = String(moreCount);
    moreBadge.classList.toggle("hidden", moreCount === 0);
  }

  $("#pos-legend").classList.toggle("hidden", !state.showPosColors);
  $("#syntax-drawer").classList.toggle("hidden", !state.showSyntax);
  $("#scansion-drawer").classList.toggle("hidden", !state.showScansion);
  const parDrawer = $("#parallels-drawer");
  if (parDrawer) parDrawer.classList.toggle("hidden", !state.showParallels);
  const resDrawer = $("#restore-drawer");
  if (resDrawer) resDrawer.classList.toggle("hidden", !state.showRestore);
  const localMtDrawer = $("#local-mt-drawer");
  if (localMtDrawer) localMtDrawer.classList.toggle("hidden", !state.showLocalMT);
  renderCalibrationBanner();
  renderTranslationVisibility();
}

export function renderTranslationVisibility() {
  const banner = $("#translation-banner");
  const doc = state.doc;
  if (!doc) return;
  const custom = state.customTranslation;
  const tr = doc.translation || {};
  const hasVerseTrans = Array.isArray(doc.blocks) && doc.blocks.some((b) => b.translation);
  $$(".verse-translation").forEach((el) => {
    el.classList.toggle("hidden", !state.showTranslation);
  });

  if (!state.showTranslation) {
    banner.classList.add("hidden");
    banner.classList.remove("is-compact", "is-unavailable");
    return;
  }

  if (custom) {
    banner.classList.remove("is-compact", "is-unavailable");
    banner.innerHTML = `<div class="translation-banner-label">Custom Parallel Translation</div><p class="translation-banner-text">${esc(custom).replace(/\n/g, "<br/>")}</p>`;
    banner.classList.remove("hidden");
  } else if (tr.available && hasVerseTrans) {
    banner.classList.add("is-compact");
    banner.classList.remove("is-unavailable");
    const meta = [tr.source, tr.license ? `(${tr.license})` : ""].filter(Boolean).join(" ");
    banner.innerHTML = `<div class="translation-banner-compact-row"><span class="translation-banner-label">Translation · ${esc(meta || "Cached English edition")}</span><button type="button" id="btn-banner-local-mt" class="btn-subtle btn-sm" title="Draft a local AI translation alongside the scholarly edition (exploratory)">Local AI Draft</button></div>`;
    banner.classList.remove("hidden");
    const lmBtn = banner.querySelector("#btn-banner-local-mt");
    if (lmBtn) lmBtn.addEventListener("click", () => openLocalMTDrawer(true));
  } else if (tr.available && tr.document_text) {
    banner.classList.remove("is-compact", "is-unavailable");
    banner.innerHTML = `<div class="translation-banner-compact-row"><span class="translation-banner-label">Parallel Translation · ${esc(tr.source)} (${esc(tr.license)})</span><button type="button" id="btn-banner-local-mt" class="btn-subtle btn-sm" title="Draft a local AI translation alongside the scholarly edition (exploratory)">Local AI Draft</button></div><p class="translation-banner-text">${esc(tr.document_text).replace(/\n/g, "<br/>")}</p>`;
    banner.classList.remove("hidden");
    const lmBtn = banner.querySelector("#btn-banner-local-mt");
    if (lmBtn) lmBtn.addEventListener("click", () => openLocalMTDrawer(true));
  } else {
    banner.classList.remove("is-compact");
    banner.classList.add("is-unavailable");
    const reason = tr.reason || "No parallel English translation is currently loaded for this passage.";
    const asset = tr.downloadable_asset || "";
    const dlLabel = tr.downloadable_label || asset;
    const dlBtnHtml = asset
      ? (state.offline
          ? `<button type="button" class="btn-subtle btn-sm" disabled title="Downloads are disabled in --offline mode">Offline: run aegean library install ${esc(asset)}</button>`
          : `<button type="button" id="btn-download-trans" class="btn-primary btn-sm" data-download-trans="${esc(asset)}">Download ${esc(dlLabel)}</button>`)
      : "";
    banner.innerHTML = `
      <div class="translation-banner-label">Parallel Translation Unavailable</div>
      <p class="translation-banner-text">${esc(reason)}</p>
      <div class="translation-banner-actions">
        ${dlBtnHtml}
        <button type="button" id="btn-banner-local-mt" class="btn-subtle btn-sm">Local AI Draft (Exploratory)</button>
        <button type="button" id="btn-banner-custom-trans" class="btn-subtle btn-sm">+ Custom Translation</button>
      </div>`;
    banner.classList.remove("hidden");
    const dlBtn = banner.querySelector("#btn-download-trans");
    if (dlBtn) {
      dlBtn.addEventListener("click", async () => {
        dlBtn.disabled = true;
        dlBtn.textContent = `Downloading ${dlLabel}…`;
        try {
          await apiPost("/api/library/fetch", { dataset: asset });
          showToast(`Installed ${dlLabel} parallel translations.`);
          await reloadCurrentDocument();
        } catch (err) {
          showToast(`Translation download failed: ${err.message}`, 5000);
          dlBtn.disabled = false;
          dlBtn.textContent = `Download ${dlLabel}`;
        }
      });
    }
    const lmBtn = banner.querySelector("#btn-banner-local-mt");
    if (lmBtn) lmBtn.addEventListener("click", () => openLocalMTDrawer(true));
    const customBtn = banner.querySelector("#btn-banner-custom-trans");
    if (customBtn) {
      customBtn.addEventListener("click", () => {
        $("#custom-trans-input").value = state.customTranslation || "";
        $("#trans-modal").classList.remove("hidden");
      });
    }
  }
}

// ── Engine Status & Live Configuration ───────────────────────────────────

export function renderEngineIndicator(eng) {
  if (!eng) return;
  const dot = $("#engine-dot");
  const lbl = $("#engine-label");
  if (eng.neural_active) {
    dot.classList.add("neural");
    const provs = (eng.backend_info && eng.backend_info.active_providers) || [];
    const dev = provs.includes("CUDAExecutionProvider") ? "CUDA" : "CPU";
    const rr = eng.oov_reranker !== "off" ? ` + ${eng.oov_reranker}` : "";
    lbl.textContent = `Neural (${dev}${rr})`;
  } else if (eng.treebank_active) {
    dot.classList.remove("neural");
    lbl.textContent = "Treebank (AGDT)";
  } else {
    dot.classList.remove("neural");
    lbl.textContent = "Offline Baseline";
  }
  renderEnginePopover(eng);
}

function renderEnginePopover(eng) {
  const body = $("#engine-body");
  const provs = (eng.backend_info && (eng.backend_info.active_providers || eng.backend_info.available_providers)) || [];
  body.innerHTML = `
    <div class="toggle-row">
      <div>
        <strong>Neural Pipeline (grc-joint-v4)</strong>
        <div class="muted-meta">${eng.neural_installed ? "Full UPOS, XPOS, UFeats, lemma & UD trees" : "Install pyaegean[neural] to enable"}</div>
      </div>
      <input id="eng-neural" type="checkbox" ${eng.neural_active ? "checked" : ""} ${eng.neural_installed ? "" : "disabled"} />
    </div>
    <div class="toggle-row">
      <div>
        <strong>OOV Lemma Reranker</strong>
        <div class="muted-meta">Domain-robust OOV lemma recovery</div>
      </div>
      <select id="eng-reranker" class="toolbar-select" ${eng.neural_installed ? "" : "disabled"}>
        <option value="off" ${eng.oov_reranker === "off" ? "selected" : ""}>Off</option>
        <option value="unique" ${eng.oov_reranker === "unique" ? "selected" : ""}>Deterministic</option>
        <option value="weighted" ${eng.oov_reranker === "weighted" ? "selected" : ""}>Weighted (bundled)</option>
      </select>
    </div>
    <div class="toggle-row">
      <div>
        <strong>Schema-2 Calibrated Confidence</strong>
        <div class="muted-meta">Expose calibrated probabilities per token</div>
      </div>
      <input id="eng-cal" type="checkbox" ${eng.calibration_active ? "checked" : ""} />
    </div>
    <div class="toggle-row">
      <div>
        <strong>Documentary Reconciliation</strong>
        <div class="muted-meta">PapyGreek coordinator & OOV levers</div>
      </div>
      <input id="eng-doc" type="checkbox" ${eng.documentary_reconciliation ? "checked" : ""} ${eng.neural_installed ? "" : "disabled"} />
    </div>
    <div class="toggle-row">
      <div>
        <strong>AGDT Treebank Lexicon</strong>
        <div class="muted-meta">Gold classical forms for offline mode</div>
      </div>
      <input id="eng-tb" type="checkbox" ${eng.treebank_active ? "checked" : ""} />
    </div>
    <div class="muted-meta">Providers: <code>${esc(provs.join(", ") || "offline pure-Python")}</code></div>
    <div class="muted-meta">Active lexica: <code>${esc((eng.active_lexica || []).join(", ") || "Dodson / Strong's")}</code></div>
    <button id="btn-apply-engine" type="button" class="btn-primary">Apply &amp; Re-analyze Text</button>
  `;

  $("#btn-apply-engine").addEventListener("click", async () => {
    const btn = $("#btn-apply-engine");
    btn.disabled = true;
    btn.textContent = "Updating engine…";
    try {
      const payload = {
        neural: $("#eng-neural").checked,
        oov_reranker: $("#eng-reranker").value,
        calibration: $("#eng-cal").checked,
        documentary_reconciliation: $("#eng-doc").checked,
        treebank: $("#eng-tb").checked,
      };
      const updated = await apiPost("/api/engine", payload);
      renderEngineIndicator(updated);
      state.wordCache.clear();
      $("#engine-popover").classList.add("hidden");
      showToast("NLP engine updated — re-analyzing passage…");
      await reloadCurrentDocument();
    } catch (err) {
      showToast(`Engine error: ${err.message}`, 5000);
    } finally {
      btn.disabled = false;
      btn.textContent = "Apply & Re-analyze Text";
    }
  });
}
