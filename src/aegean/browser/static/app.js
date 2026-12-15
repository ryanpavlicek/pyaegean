/* PyAegean Local Greek Visual Corpus Browser — Vanilla ES6 Client */
(() => {
  "use strict";

  const $ = (sel) => document.querySelector(sel);
  const $$ = (sel) => Array.from(document.querySelectorAll(sel));

  const state = {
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

  function esc(val) {
    return String(val ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function safeHref(raw) {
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
  function showToast(msg, ms = 3200) {
    const el = $("#toast");
    el.textContent = msg;
    el.classList.remove("hidden");
    el.classList.remove("toast-enter");
    void el.offsetWidth;
    el.classList.add("toast-enter");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.add("hidden"), ms);
  }

  async function apiGet(url, params, fetchOpts) {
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

  async function apiPost(url, body, fetchOpts) {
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

  function currentTheme() {
    return document.documentElement.getAttribute("data-theme") === "dark" ? "dark" : "light";
  }

  function applyTheme(theme) {
    document.documentElement.setAttribute("data-theme", theme);
    try { localStorage.setItem("aegean-browser-theme", theme); } catch (_) {}
    state.diagramCache.clear();
    if (state.showSyntax && state.selectedTokenId !== null && state.doc) {
      const tok = state.tokensById.get(state.selectedTokenId);
      if (tok) renderSyntaxSvg(state.doc.sentences[tok.sentence_index], tok.id);
    }
  }

  function toggleTheme() {
    applyTheme(currentTheme() === "dark" ? "light" : "dark");
  }

  function syncFocusModeButton() {
    const ws = $("#workspace");
    const btn = $("#btn-focus-mode");
    if (!ws || !btn) return;
    const isFocus = ws.classList.contains("sidebar-collapsed") && ws.classList.contains("inspector-collapsed");
    btn.classList.toggle("active", isFocus);
    btn.setAttribute("aria-pressed", String(isFocus));
  }

  function toggleFocusMode() {
    const ws = $("#workspace");
    if (!ws) return;
    const isFocus = ws.classList.contains("sidebar-collapsed") && ws.classList.contains("inspector-collapsed");
    ws.classList.toggle("sidebar-collapsed", !isFocus);
    ws.classList.toggle("inspector-collapsed", !isFocus);
    syncFocusModeButton();
  }

  function applyFontSize() {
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

  function syncReadingClasses() {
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

  function renderTranslationVisibility() {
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

  function renderEngineIndicator(eng) {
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

  // ── Left Navigator Rendering ─────────────────────────────────────────────

  function renderCatalog(cat) {
    state.catalog = cat;
    $("#version-badge").textContent = `v${cat.version}`;
    renderEngineIndicator(cat.engine);

    // Featured list
    const feat = $("#featured-list");
    feat.innerHTML = cat.featured
      .map(
        (f, i) => `
        <button class="nav-item" type="button" data-featured="${i}">
          <div class="nav-item-title">
            <span>${esc(f.label)}</span>
            <span class="tag-badge ok">${esc(f.badge.split("·")[0].trim())}</span>
          </div>
          <div class="nav-item-sub">${esc(f.blurb)}</div>
        </button>`
      )
      .join("");
    feat.querySelectorAll("[data-featured]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const f = cat.featured[Number(btn.dataset.featured)];
        openTarget(f.target, { doc: f.doc_index || 0 });
      });
    });

    // Corpora list
    renderCorporaList("");

    // Bible selectors
    const ntSel = $("#nt-book-select");
    ntSel.innerHTML = cat.nt_books
      .map((b) => `<option value="${esc(b.name)}" ${b.name === "John" ? "selected" : ""}>${esc(b.name)}</option>`)
      .join("");
    const edOpts = cat.nt_editions
      .map((e) => `<option value="${esc(e.id)}" ${e.id === "nestle1904" ? "selected" : ""}>${esc(e.id)} — ${esc(e.name.slice(0, 28))}</option>`)
      .join("");
    $("#nt-edition-select").innerHTML = edOpts;
    $("#edition-switcher").innerHTML = cat.nt_editions
      .map((e) => `<option value="${esc(e.id)}">${esc(e.id)}</option>`)
      .join("");

    const lxxSel = $("#lxx-book-select");
    lxxSel.innerHTML = cat.lxx_books
      .map((b) => `<option value="${esc(b.name)}" ${b.name === "Gen" ? "selected" : ""}>${esc(b.name)} — ${esc(b.title)}</option>`)
      .join("");

    // Collections filter dropdown
    const colSel = $("#works-collection-select");
    colSel.innerHTML =
      `<option value="">All 8 Collections (3,844 works)</option>` +
      cat.collections
        .map((c) => `<option value="${esc(c.id)}">${esc(c.title || c.id)} (${c.works})</option>`)
        .join("");
  }

  function renderCorporaList(filterText) {
    if (!state.catalog) return;
    const q = (filterText || "").trim().toLowerCase();
    const list = state.catalog.corpora.filter(
      (c) => !q || c.id.toLowerCase().includes(q) || c.title.toLowerCase().includes(q) || c.category.toLowerCase().includes(q)
    );
    $("#corpora-count").textContent = `${list.length} corpora`;
    const wrap = $("#corpora-list");
    wrap.innerHTML = list
      .map(
        (c) => `
        <button class="nav-item" type="button" data-corpus="${esc(c.id)}">
          <div class="nav-item-title">
            <span>${esc(c.id)}</span>
            <span class="tag-badge ${c.cached ? "ok" : ""}">${c.bundled ? "bundled" : c.cached ? "cached" : esc(c.size_hint || "fetch")}</span>
          </div>
          <div class="nav-item-sub">${esc(c.blurb || c.title)}</div>
        </button>`
      )
      .join("");
    const COLLECTION_IDS = new Set([
      "chrysostom",
      "church-fathers-early",
      "church-fathers-late",
      "classical-greek",
      "hellenistic-greek",
      "imperial-greek",
      "late-antique-greek",
      "byzantine-lit",
    ]);
    wrap.querySelectorAll("[data-corpus]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const cid = btn.dataset.corpus;
        if (cid === "nt") openTarget("John 1:1-18");
        else if (cid === "lxx") openTarget("Gen 1:1-5");
        else if (COLLECTION_IDS.has(cid)) {
          expWorksState.collection = cid;
          expWorksState.author = "";
          expWorksState.letter = "";
          expWorksState.offset = 0;
          if ($("#exp-works-collection")) $("#exp-works-collection").value = cid;
          openLibraryExplorer("works");
        } else openTarget(cid, { doc: 0 });
      });
    });
  }

  async function loadWorksPage() {
    const col = $("#works-collection-select").value;
    const q = $("#works-search-input").value.trim();
    const params = new URLSearchParams({
      limit: String(state.worksLimit),
      offset: String(state.worksOffset),
    });
    if (col) params.set("collection", col);
    if (q) params.set("q", q);
    $("#works-meta").textContent = "Searching catalog…";
    try {
      const data = await apiGet(`/api/collections?${params}`);
      $("#works-meta").textContent = `${data.total.toLocaleString()} matching works (showing ${data.offset + 1}–${Math.min(data.offset + data.works.length, data.total)})`;
      $("#btn-works-prev").disabled = data.offset <= 0;
      $("#btn-works-next").disabled = data.offset + data.works.length >= data.total;
      const wrap = $("#works-list");
      wrap.innerHTML = data.works
        .map((w) => {
          const authDisp = w.english_author
            ? `${w.english_author} (${w.author})`
            : w.author || "Unknown";
          const titleDisp = w.english_title
            ? `${w.english_title} (${w.title})`
            : w.title || w.work_id;
          return `
          <button class="nav-item" type="button" data-work="${esc(w.work_id)}">
            <div class="nav-item-title">
              <span>${esc(authDisp)}</span>
              <span class="tag-badge">${esc(w.period || w.collection)}</span>
            </div>
            <div class="nav-item-sub">${esc(titleDisp)} · <span class="mono">${esc(w.work_id)}</span> (${Number(w.tokens || 0).toLocaleString()} tok)</div>
          </button>`;
        })
        .join("");
      wrap.querySelectorAll("[data-work]").forEach((btn) => {
        btn.addEventListener("click", () => openTarget(btn.dataset.work, { doc: 0 }));
      });
    } catch (err) {
      $("#works-meta").textContent = err.message;
    }
  }

  async function loadEmbedStatus() {
    try {
      const info = await apiGet("/api/embed/status");
      state.embedStatus = info;
      updateSearchEmbedHint();
    } catch (_) {
      state.embedStatus = null;
    }
  }

  function updateSearchEmbedHint() {
    const modeSel = $("#search-mode-select");
    const qInput = $("#search-query-input");
    const hintEl = $("#search-embed-hint");
    const mode = modeSel ? modeSel.value : "lexical";
    state.retrievalMode = mode;
    if (qInput) {
      qInput.placeholder =
        mode === "lexical"
          ? "Greek word or phrase (e.g. λόγος, φῶς)…"
          : "Greek paraphrase or English concept (e.g. wrath of Achilles)…";
    }
    if (!hintEl) return;
    if (mode === "lexical") {
      hintEl.classList.add("hidden");
      hintEl.textContent = "";
      return;
    }
    const info = state.embedStatus;
    if (info && !info.ready_offline) {
      hintEl.textContent = info.install_hint
        ? `Requires grc-embed-v1: ${info.install_hint}`
        : "Install pyaegean[neural] and grc-embed in Library → Models.";
      hintEl.classList.remove("hidden");
    } else {
      hintEl.classList.add("hidden");
      hintEl.textContent = "";
    }
  }

  async function runSearch(e) {
    if (e) e.preventDefault();
    const q = $("#search-query-input").value.trim();
    const target = $("#search-target-select").value;
    const mode = $("#search-mode-select") ? $("#search-mode-select").value : "lexical";
    if (!q) return;
    $("#search-meta").textContent = mode === "lexical" ? "Searching…" : `Searching (${mode})…`;
    const trBanner = $("#search-translit-banner");
    if (trBanner) trBanner.classList.add("hidden");
    try {
      const offlineFlag = state.offline ? "1" : "0";
      const data = await apiGet(
        `/api/search?q=${encodeURIComponent(q)}&target=${encodeURIComponent(target)}&mode=${encodeURIComponent(mode)}&limit=35&offline=${offlineFlag}`
      );
      if (trBanner) {
        if (data.transliterated_from && data.resolved_query) {
          trBanner.innerHTML = `Searched Greek <strong class="greek-inline">${esc(data.resolved_query)}</strong> <span class="muted-meta">(from “${esc(data.transliterated_from)}”)</span>`;
          trBanner.classList.remove("hidden");
        } else {
          trBanner.classList.add("hidden");
        }
      }
      const modeTag = data.mode && data.mode !== "lexical" ? ` · ${data.mode}` : "";
      $("#search-meta").textContent = `${data.count} hit${data.count === 1 ? "" : "s"} in ${data.target}${modeTag}`;
      const wrap = $("#search-results");
      if (!data.hits.length) {
        wrap.innerHTML = `<div class="muted-meta">No cached matches found. Try fetching the corpus in Library or searching Bible (NT + LXX).</div>`;
        return;
      }
      wrap.innerHTML = data.hits
        .map((h, idx) => {
          const scoreBadge =
            data.mode && data.mode !== "lexical" && h.score !== null && h.score !== undefined
              ? `<span class="tag-badge accent">${Number(h.score).toFixed(3)}</span>`
              : "";
          return `
          <button class="nav-item" type="button" data-hit="${idx}">
            <div class="nav-item-title">
              <span>${esc(h.ref || h.doc_id || h.source)}</span>
              <span>${scoreBadge}<span class="tag-badge indigo">${esc(h.source)}</span></span>
            </div>
            <div class="nav-item-sub greek-inline">${esc((h.snippet || h.text || "").slice(0, 140))}</div>
          </button>`;
        })
        .join("");
      wrap.querySelectorAll("[data-hit]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const hit = data.hits[Number(btn.dataset.hit)];
          const openOpts = {};
          if (hit.doc_index !== null && hit.doc_index !== undefined) {
            openOpts.doc = Number(hit.doc_index);
          }
          openTarget(hit.open_target || target, openOpts);
        });
      });
    } catch (err) {
      $("#search-meta").textContent = err.message;
    }
  }

  function renderHighlightSpans(spans, fallbackText) {
    if (!Array.isArray(spans) || !spans.length) {
      return esc(fallbackText || "");
    }
    return spans
      .map((sp) => {
        const txt = esc(sp.text || "");
        return sp.shared ? `<mark class="par-shared" title="Shared stem: ${esc(sp.stem || "")}">${txt}</mark>` : txt;
      })
      .join("");
  }

  function activePassageForParallels() {
    const sel = window.getSelection ? String(window.getSelection()).trim() : "";
    if (sel.length >= 6) {
      return { text: sel, ref: "" };
    }
    if (state.doc && state.selectedTokenId !== null) {
      const tok = state.tokensById.get(state.selectedTokenId);
      if (tok && state.doc.sentences && state.doc.sentences[tok.sentence_index]) {
        const sent = state.doc.sentences[tok.sentence_index];
        return { text: sent.text || "", ref: sent.ref || "" };
      }
    }
    if (state.doc && state.doc.sentences && state.doc.sentences.length) {
      const sent = state.doc.sentences[0];
      return { text: sent.text || "", ref: sent.ref || "" };
    }
    return { text: "", ref: "" };
  }

  async function runParallels() {
    const meta = $("#parallels-meta");
    const wrap = $("#parallels-results");
    const preview = $("#parallels-query-preview");
    const targetSel = $("#parallels-target-select");
    if (!meta || !wrap) return;

    const { text, ref } = activePassageForParallels();
    if (!text) {
      meta.textContent = "Open a Greek passage or select a sentence first.";
      wrap.innerHTML = "";
      return;
    }
    if (preview) {
      preview.textContent = ref ? `${ref}: ${text}` : text;
      preview.classList.remove("hidden");
    }
    const target = targetSel ? targetSel.value : "bible";
    meta.textContent = `Searching intertextual parallels in ${target}…`;
    try {
      const data = await apiPost("/api/parallels", {
        passage: text,
        target,
        top_k: 10,
        dim: 256,
        min_similarity: 0.25,
        exclude_self: true,
        exclude_refs: ref ? [ref] : [],
        offline: state.offline,
      });
      meta.textContent = `${data.count} parallel${data.count === 1 ? "" : "s"} in ${target} (${data.dim}d)`;
      if (!data.parallels || !data.parallels.length) {
        wrap.innerHTML = `<div class="muted-meta">No parallels above threshold found in ${esc(target)}.</div>`;
        return;
      }
      wrap.innerHTML = data.parallels
        .map((p, idx) => {
          const simPct = (Number(p.similarity || 0) * 100).toFixed(1);
          const ovPct = (Number(p.lexical_overlap || 0) * 100).toFixed(0);
          const kindLabel = Number(p.lexical_overlap || 0) >= 0.35 ? "Verbal" : "Thematic";
          const stems = Array.isArray(p.shared_stems) && p.shared_stems.length
            ? `<div class="parallel-stems"><span>Shared stems:</span>${p.shared_stems.slice(0, 8).map((s) => `<span class="tag-badge">${esc(s)}</span>`).join("")}</div>`
            : "";
          return `
          <div class="parallel-card">
            <div class="parallel-header">
              <button type="button" class="parallel-ref-btn" data-par-idx="${idx}">${esc(p.ref || p.doc_id)}</button>
              <div class="parallel-badges">
                <span class="tag-badge indigo">${esc(p.source)}</span>
                <span class="tag-badge accent">cos ${Number(p.similarity || 0).toFixed(3)} (${simPct}%)</span>
                <span class="tag-badge">${kindLabel} · ${ovPct}% stem overlap</span>
              </div>
            </div>
            <div class="parallel-grid">
              <div class="parallel-col">
                <div class="parallel-col-label">Active Passage</div>
                <div class="parallel-text">${renderHighlightSpans(p.query_highlights, text)}</div>
              </div>
              <div class="parallel-col">
                <div class="parallel-col-label">Parallel (${esc(p.ref || p.source)})</div>
                <div class="parallel-text">${renderHighlightSpans(p.target_highlights, p.text)}</div>
              </div>
            </div>
            ${stems}
          </div>`;
        })
        .join("");
      wrap.querySelectorAll("[data-par-idx]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const p = data.parallels[Number(btn.dataset.parIdx)];
          if (p && p.open_target) openTarget(p.open_target);
        });
      });
    } catch (err) {
      meta.textContent = err.message;
      wrap.innerHTML = "";
    }
  }

  async function loadRestoreStatus() {
    const meta = $("#restore-meta");
    try {
      const info = await apiGet("/api/restore/status");
      state.restoreStatus = info;
      if (meta && !meta.textContent && !info.ready_offline && info.install_hint) {
        meta.textContent = `Requires grc-restore-v1: ${info.install_hint}`;
      }
    } catch (_) {
      state.restoreStatus = null;
    }
  }

  function inferLocalMTRegister(doc) {
    if (!doc) return "classical";
    const meta = doc.meta || {};
    const corpus = String(meta.corpus || doc.corpus || "").toLowerCase();
    const title = String(doc.title || "").toLowerCase();
    if (corpus.includes("nt") || corpus.includes("gnt") || title.includes("gospel")) return "koine_nt";
    if (corpus.includes("lxx") || corpus.includes("septuagint")) return "lxx_koine";
    if (corpus.includes("patristic") || corpus.includes("apostolic") || corpus.includes("chrysostom")) return "patristic";
    if (corpus.includes("papy") || corpus.includes("ddbdp") || corpus.includes("epig")) return "documentary";
    if (title.includes("iliad") || title.includes("odyssey") || title.includes("hesiod") || title.includes("hymn")) return "epic_verse";
    if (title.includes("sophocl") || title.includes("euripid") || title.includes("aeschyl") || title.includes("aristoph") || title.includes("oedipus") || title.includes("antigone") || title.includes("bacchae")) return "drama";
    if (title.includes("plato") || title.includes("aristotle") || title.includes("lysias") || title.includes("demosthen") || title.includes("republic") || title.includes("crito")) return "philosophy_oratory";
    if (title.includes("thucydid") || title.includes("herodot") || title.includes("xenophon") || title.includes("polybi") || title.includes("josephus")) return "history_prose";
    return "classical";
  }

  function fillLocalMTFromDoc() {
    const inp = $("#local-mt-input");
    const regSel = $("#local-mt-register");
    const { text } = activePassageForParallels();
    if (inp && text) inp.value = text;
    if (regSel && state.doc) regSel.value = inferLocalMTRegister(state.doc);
  }

  function openLocalMTDrawer(prefill = false) {
    state.showLocalMT = true;
    syncReadingClasses();
    if (prefill) fillLocalMTFromDoc();
    loadLocalMTStatus();
    const inp = $("#local-mt-input");
    if (inp) inp.focus();
  }

  async function loadLocalMTStatus() {
    const meta = $("#local-mt-meta");
    const urlInp = $("#local-mt-url");
    const modelInp = $("#local-mt-model");
    const btn = $("#btn-run-local-mt");
    const out = $("#local-mt-output");
    try {
      const info = await apiGet("/api/translate/local/status");
      state.localMTStatus = info;
      const canUpdateMeta =
        Boolean(meta) &&
        !(btn && btn.disabled) &&
        !(out && !out.classList.contains("hidden"));
      const srvs = Array.isArray(info.detected_servers) ? info.detected_servers : [];
      if (srvs.length > 0) {
        const chosen =
          srvs.find((s) => (s.models || []).some((m) => /pyaegean|grc/i.test(m))) || srvs[0];
        if (urlInp && !urlInp.value) urlInp.value = chosen.base_url || "";
        const pickModel =
          (chosen.models || []).find((m) => /pyaegean|grc/i.test(m)) || (chosen.models || [])[0] || "";
        if (modelInp && !modelInp.value && pickModel) modelInp.value = pickModel;
        if (canUpdateMeta) {
          meta.textContent = `Detected local server (${chosen.name}): ${chosen.base_url}${pickModel ? ` · model ${pickModel}` : ""}`;
        }
      } else if (info.llama_cpp_installed && Array.isArray(info.cached_models) && info.cached_models.length > 0) {
        if (canUpdateMeta) {
          meta.textContent = `Ready in-process via llama-cpp-python (${info.cached_models[0].filename}).`;
        }
      } else if (canUpdateMeta) {
        meta.innerHTML =
          `No local server detected on loopback (Ollama :11434, LM Studio :1234, llama-server :8080). ` +
          `Setup: <code>aegean ai local-setup --download --quant Q5_K_M</code>`;
      }
    } catch (_) {
      state.localMTStatus = null;
    }
  }

  async function runLocalMT() {
    const inp = $("#local-mt-input");
    const regSel = $("#local-mt-register");
    const grdChk = $("#local-mt-grounded");
    const urlInp = $("#local-mt-url");
    const modelInp = $("#local-mt-model");
    const meta = $("#local-mt-meta");
    const out = $("#local-mt-output");
    const btn = $("#btn-run-local-mt");
    if (!inp || !meta || !out) return;

    const text = (inp.value || "").trim();
    if (!text) {
      meta.textContent = "Enter Ancient Greek text or click 'Use Active Text' first.";
      out.classList.add("hidden");
      return;
    }
    const payload = {
      text,
      register: regSel ? regSel.value : "classical",
      grounded: grdChk ? Boolean(grdChk.checked) : true,
    };
    const rawUrl = urlInp ? urlInp.value.trim() : "";
    const rawModel = modelInp ? modelInp.value.trim() : "";
    if (rawUrl) payload.base_url = rawUrl;
    if (rawModel) payload.model = rawModel;

    if (btn) btn.disabled = true;
    meta.textContent = "Drafting local Ancient Greek translation (exploratory)…";
    try {
      const data = await apiPost("/api/translate/local", payload);
      const gr = data.grounding_runtime || {};
      const lexList = Array.isArray(gr.lexica) && gr.lexica.length ? ` + ${gr.lexica.join("/")}` : "";
      const grLabel =
        gr.mode === "grounded"
          ? `grounded (${gr.backend || "local"}${lexList})`
          : "ungrounded (raw)";
      out.innerHTML = `
        <div class="local-mt-output-meta">
          <span><strong>Exploratory Local Draft</strong> · ${esc(data.provider || "local")}:${esc(data.model || "local")} · ${esc(grLabel)}</span>
          <button type="button" id="btn-dismiss-local-mt-out" class="btn-subtle btn-sm">Dismiss</button>
        </div>
        <p class="local-mt-output-text">${esc(data.text || "")}</p>`;
      out.classList.remove("hidden");
      meta.textContent = "Draft complete. Verify grammar and wording against primary editions and lexica.";
      const dismissBtn = out.querySelector("#btn-dismiss-local-mt-out");
      if (dismissBtn) {
        dismissBtn.addEventListener("click", () => out.classList.add("hidden"));
      }
    } catch (err) {
      meta.textContent = `Local translation unavailable: ${err.message}`;
      out.innerHTML = `
        <div class="local-mt-output-meta"><strong>Quick Setup</strong></div>
        <div class="muted-meta">Start Ollama, LM Studio, or <code>llama-server</code> with a downloaded GGUF, or install <code>pyaegean[local-mt]</code>:</div>
        <code class="local-mt-setup-code">aegean ai local-setup --download --quant Q5_K_M</code>`;
      out.classList.remove("hidden");
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  async function runRestore(e) {
    if (e) e.preventDefault();
    const input = $("#restore-text-input");
    const domSel = $("#restore-domain-select");
    const dipChk = $("#restore-diplomatic-check");
    const meta = $("#restore-meta");
    const wrap = $("#restore-results");
    if (!input || !meta || !wrap) return;

    const text = (input.value || "").trim();
    if (!text) {
      meta.textContent =
        "Enter Leiden-bracketed Greek text with one exact-length lacuna (e.g. ἔδοξεν τῇ βουλῇ [.......] δήμῳ).";
      wrap.innerHTML = "";
      return;
    }
    const domain = domSel ? domSel.value : "unknown";
    const diplomatic = dipChk ? Boolean(dipChk.checked) : false;
    meta.textContent = "Computing exploratory length-constrained restorations…";
    try {
      const data = await apiPost("/api/restore", {
        text,
        domain,
        diplomatic,
        beam_size: 5,
        top_k: 5,
        offline: state.offline,
      });
      const cands = Array.isArray(data.candidates) ? data.candidates : [];
      meta.textContent = `${cands.length} exploratory hypothesis${cands.length === 1 ? "" : "es"} · exact length ${data.lacuna_length} chars · domain=${data.domain} · ${data.model_id}`;
      if (!cands.length) {
        wrap.innerHTML = `<div class="muted-meta">No restoration candidates returned.</div>`;
        return;
      }
      wrap.innerHTML = cands
        .map((c, idx) => {
          const pct = Math.max(0, Math.min(100, Number(c.confidence || 0) * 100));
          const leftPrev = esc((data.left_context || "").slice(-40));
          const rightPrev = esc((data.right_context || "").slice(0, 40));
          const fullLeiden = `${data.left_context || ""}[${c.text || ""}]${data.right_context || ""}`;
          return `
          <div class="restore-card">
            <div class="restore-card-top">
              <div>
                <span class="tag-badge indigo">#${idx + 1}</span>
                <span class="restore-cand-text">${esc(c.text || "")}</span>
              </div>
              <div class="parallel-badges">
                <span class="tag-badge accent">${pct.toFixed(1)}%</span>
                <span class="tag-badge">${Number(c.lacuna_length || 0)} chars</span>
                <span class="restore-exp-badge">EXPLORATORY</span>
                <button type="button" class="btn-subtle btn-sm" data-copy-leiden="${esc(fullLeiden)}">Copy Leiden</button>
              </div>
            </div>
            <div class="restore-bar-track"><div class="restore-bar-fill" style="width:${pct.toFixed(1)}%"></div></div>
            <div class="restore-leiden-preview">${leftPrev}<span class="restore-leiden-fill">[${esc(c.text || "")}]</span>${rightPrev}</div>
          </div>`;
        })
        .join("");
      wrap.querySelectorAll("[data-copy-leiden]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const txt = btn.getAttribute("data-copy-leiden") || "";
          if (navigator.clipboard && navigator.clipboard.writeText) {
            navigator.clipboard.writeText(txt).then(() => {
              btn.textContent = "Copied";
              setTimeout(() => {
                btn.textContent = "Copy Leiden";
              }, 1200);
            }).catch(() => {});
          }
        });
      });
    } catch (err) {
      meta.textContent = err.message;
      wrap.innerHTML = "";
    }
  }

  function switchSearchMode(mode) {
    state.searchMode = mode === "syntax" ? "syntax" : "fts";
    $$("[data-search-mode]").forEach((btn) => {
      const active = btn.dataset.searchMode === state.searchMode;
      btn.classList.toggle("active", active);
      btn.setAttribute("aria-selected", active ? "true" : "false");
    });
    const ftsPane = $("#search-pane-fts");
    const synPane = $("#search-pane-syntax");
    if (ftsPane) ftsPane.classList.toggle("hidden", state.searchMode !== "fts");
    if (synPane) synPane.classList.toggle("hidden", state.searchMode !== "syntax");
  }

  async function runSyntaxSearch(e) {
    if (e) e.preventDefault();
    const q = ($("#syntax-search-input").value || "").trim();
    if (!q) return;
    const targetMode = $("#syntax-search-target").value;
    const meta = $("#syntax-search-meta");
    const wrap = $("#syntax-search-results");
    meta.textContent = "Matching dependency structures…";
    try {
      let data;
      if (targetMode === "active") {
        if (!state.doc || !state.doc.sentences || !state.doc.sentences.length) {
          meta.textContent = "Open a parsed Greek document first.";
          wrap.innerHTML = "";
          return;
        }
        data = await apiPost("/api/search/syntax", {
          q,
          sentences: state.doc.sentences,
          blocks: state.doc.blocks,
          limit: 50,
        });
      } else if (targetMode === "local") {
        const localPath = ($("#syntax-search-path").value || "").trim();
        if (!localPath) {
          meta.textContent = "Enter a local .db or .conllu file path.";
          return;
        }
        const offlineFlag = state.offline ? "1" : "0";
        data = await apiGet(
          `/api/search/syntax?q=${encodeURIComponent(q)}&target=${encodeURIComponent(localPath)}&limit=50&offline=${offlineFlag}`
        );
      } else {
        const offlineFlag = state.offline ? "1" : "0";
        data = await apiGet(
          `/api/search/syntax?q=${encodeURIComponent(q)}&target=${encodeURIComponent(targetMode)}&limit=50&offline=${offlineFlag}`
        );
      }

      meta.textContent = `${data.count} match${data.count === 1 ? "" : "es"} in ${data.target}`;
      if (!data.hits || !data.hits.length) {
        wrap.innerHTML = `<div class="muted-meta">No structural matches found. Ensure the passage has dependency parses (enable Neural Pipeline or open a parsed .db/.conllu).</div>`;
        return;
      }
      wrap.innerHTML = data.hits
        .map(
          (h, idx) => `
          <button class="nav-item" type="button" data-syn-hit="${idx}">
            <div class="nav-item-title">
              <span>${esc(h.sentence_id || h.doc_id || "Match")}</span>
              <span class="tag-badge accent">${esc(h.source || "syntax")}</span>
            </div>
            <div class="nav-item-sub greek-inline">${esc((h.snippet || h.sentence_text || "").slice(0, 150))}</div>
          </button>`
        )
        .join("");

      wrap.querySelectorAll("[data-syn-hit]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const hit = data.hits[Number(btn.dataset.synHit)];
          if (hit.source === "active-document") {
            clearConstructionHighlight();
            const tids = hit.matched_token_ids || [];
            for (const tid of tids) {
              const el = document.querySelector(`.tok[data-tid="${tid}"]`);
              if (el) el.classList.add("is-construction");
            }
            if (tids.length) {
              selectToken(tids[0], { scroll: true });
            } else if (hit.sentence_index != null && state.doc && state.doc.sentences[hit.sentence_index]) {
              const firstId = state.doc.sentences[hit.sentence_index].token_ids[0];
              if (firstId != null) selectToken(firstId, { scroll: true });
            }
          } else if (hit.open_target) {
            const opts = {};
            if (hit.doc_index !== null && hit.doc_index !== undefined) opts.doc = Number(hit.doc_index);
            openTarget(hit.open_target, opts);
          }
        });
      });
    } catch (err) {
      meta.textContent = err.message;
      wrap.innerHTML = "";
    }
  }

  let cachedLibrary = null;
  let libView = "datasets";
  let libStatusFilter = "all";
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
      if (explorerData) {
        explorerData = await apiGet("/api/explorer");
        if (explorerData && explorerData.library) cachedLibrary = explorerData.library;
        renderExplorerAll();
      }
    } catch (_) {
      // Non-fatal background refresh
    }
  }

  function switchLibraryView(view) {
    libView = view === "packs" ? "packs" : "datasets";
    $$(".lib-switch-btn").forEach((b) => {
      const active = b.dataset.libView === libView;
      b.classList.toggle("active", active);
      b.setAttribute("aria-selected", active ? "true" : "false");
    });
    $("#lib-pane-datasets").classList.toggle("hidden", libView !== "datasets");
    $("#lib-pane-packs").classList.toggle("hidden", libView !== "packs");
    renderLibraryAll();
  }

  function renderLibrarySummary() {
    if (!cachedLibrary) return;
    const s = cachedLibrary.summary || {};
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
    $("#lib-tab-datasets").textContent = `Datasets (${(cachedLibrary.items || []).length})`;
    $("#lib-tab-packs").textContent = `Packs (${(cachedLibrary.packs || []).length})`;
  }

  function renderLibraryCategoryChips() {
    if (!cachedLibrary) return;
    const wrap = $("#library-category-chips");
    const cats = cachedLibrary.categories || [];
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

  function syncExplorerCollectionsFromLibrary(libPayload) {
    if (!explorerData || !Array.isArray(explorerData.collections) || !libPayload || !Array.isArray(libPayload.items)) return;
    const statusById = new Map(libPayload.items.map((it) => [it.id, it.status]));
    for (const c of explorerData.collections) {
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
      cachedLibrary = out.library;
      if (explorerData && out.library) {
        explorerData.library = out.library;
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
      cachedLibrary = out.library;
      if (explorerData && out.library) {
        explorerData.library = out.library;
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

  async function loadLibrary() {
    $("#library-summary").textContent = "Checking local cache…";
    try {
      cachedLibrary = await apiGet("/api/library");
      if (explorerData) {
        explorerData.library = cachedLibrary;
        syncExplorerCollectionsFromLibrary(cachedLibrary);
      }
      setPendingRemove(null);
      renderLibraryAll();
    } catch (err) {
      $("#library-summary").textContent = err.message;
    }
  }

  function renderLibraryAll() {
    if (!cachedLibrary) return;
    renderLibrarySummary();
    renderLibraryCategoryChips();
    renderLibraryItems($("#library-filter").value);
    renderLibraryPacks();
    if (explorerOpen && explorerData) renderExplorerAll();
  }

  function renderLibraryPacks() {
    if (!cachedLibrary) return;
    const packs = cachedLibrary.packs || [];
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

  function renderLibraryItems(filterText) {
    if (!cachedLibrary) return;
    const q = (filterText || "").trim().toLowerCase();
    const items = (cachedLibrary.items || []).filter((it) => {
      if (libStatusFilter !== "all" && it.status !== libStatusFilter) return false;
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
          cachedLibrary = await apiGet("/api/library");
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
  let explorerData = null;
  let explorerTab = "traditions";
  let explorerSelectedShelf = null;

  const expWorksState = {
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

  const expPerseusState = {
    query: "",
    source: "",
    letter: "",
    installedOnly: false,
    offset: 0,
    limit: 60,
  };

  const expDsState = {
    query: "",
    shelf: "all",
    category: "all",
    kind: "all",
    status: "all",
    license: "all",
    sort: "default",
  };

  const expCommState = {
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

  function closeAllPopovers() {
    const ep = $("#engine-popover");
    const ex = $("#export-menu");
    const mt = $("#more-tools-menu");
    if (ep) ep.classList.add("hidden");
    if (ex) ex.classList.add("hidden");
    if (mt) mt.classList.add("hidden");
    if ($("#btn-export")) $("#btn-export").setAttribute("aria-expanded", "false");
    if ($("#btn-more-tools")) $("#btn-more-tools").setAttribute("aria-expanded", "false");
  }

  function closeLibraryExplorer() {
    explorerOpen = false;
    const el = $("#library-explorer");
    if (el) el.classList.add("hidden");
    const btn = $("#btn-explore-library");
    if (btn) {
      btn.classList.remove("active");
      btn.setAttribute("aria-expanded", "false");
    }
  }

  async function openLibraryExplorer(tabId = null) {
    if (linearaOpen) closeLinearAStudio();
    explorerOpen = true;
    const el = $("#library-explorer");
    if (el) el.classList.remove("hidden");
    const btn = $("#btn-explore-library");
    if (btn) {
      btn.classList.add("active");
      btn.setAttribute("aria-expanded", "true");
    }
    if (tabId) switchExplorerTab(tabId, { skipFetch: !explorerData });
    if (!explorerData) {
      await loadExplorerOverview();
    } else {
      renderExplorerAll();
      if (explorerTab === "works") loadExplorerWorks();
      if (explorerTab === "perseus") loadExplorerPerseus();
    }
  }

  function toggleLibraryExplorer(tabId = null) {
    if (explorerOpen && (!tabId || tabId === explorerTab)) {
      closeLibraryExplorer();
    } else {
      openLibraryExplorer(tabId);
    }
  }

  // ── Native Linear A Archive Studio ───────────────────────────────────────
  let linearaOpen = false;
  let linearaTab = "manuscripts";
  let linearaOverview = null;
  let linearaSigns = null;
  let linearaFontLoaded = false;
  let linearaSearchTimer = null;
  let linearaDetail = null;
  let linearaSelectedId = "HT13";
  let linearaPlateMode = "both"; // both | facsimile | photograph | off
  let linearaShowGlosses = true;
  let linearaGalleryMode = "facsimile"; // facsimile | photograph | both
  let linearaSignKind = "all"; // all | shared | la_only
  let linearaFetchingAsset = null;
  const linearaState = {
    query: "",
    site: "",
    support: "",
    period: "",
    scribe: "",
    sign: "",
    sort: "id",
    hasImagery: false,
    hasCommentary: false,
    page: 1,
    totalPages: 1,
    total: 0,
    items: [],
  };

  function ensureLinearAFont(available) {
    if (!available || linearaFontLoaded || typeof document === "undefined") return;
    linearaFontLoaded = true;
    const style = document.createElement("style");
    style.id = "lineara-font-face";
    style.textContent = `@font-face { font-family: "Noto Sans Linear A"; src: url("/api/lineara/font/noto-linear-a.woff2") format("woff2"); font-weight: 400; font-style: normal; font-display: swap; }`;
    if (document.head) document.head.appendChild(style);
  }

  function formatLinearAGlyphs(raw) {
    // Upstream uses unassigned U+1076B as an erased/lacuna placeholder;
    // render it as an epigraphic bracketed ellipsis rather than a missing-glyph tofu box.
    return esc(String(raw || "")).replace(
      /\u{1076B}+/gu,
      '<span class="la-lacuna" title="Damaged / lost sign">[…]</span>',
    );
  }

  function openLinearALightbox(src, caption, isPhoto) {
    const lb = $("#la-lightbox");
    const img = $("#la-lightbox-img");
    const cap = $("#la-lightbox-caption");
    const raw = $("#la-lightbox-raw");
    const stage = $("#la-lightbox-stage");
    if (!lb || !img) return;
    img.src = src;
    img.alt = caption || "Linear A plate";
    if (cap) cap.textContent = caption || "";
    if (raw) raw.href = src;
    if (stage) stage.classList.toggle("is-photo", !!isPhoto);
    lb.classList.remove("hidden");
  }

  function closeLinearALightbox() {
    const lb = $("#la-lightbox");
    if (lb) lb.classList.add("hidden");
  }

  function closeLinearAStudio() {
    closeLinearALightbox();
    linearaOpen = false;
    const el = $("#lineara-studio");
    if (el) el.classList.add("hidden");
    const btn = $("#btn-lineara-archive");
    if (btn) {
      btn.classList.remove("active");
      btn.setAttribute("aria-expanded", "false");
    }
  }

  async function openLinearAStudio(initialId = null, tabId = null) {
    closeLibraryExplorer();
    closeAllPopovers();
    linearaOpen = true;
    const el = $("#lineara-studio");
    if (el) el.classList.remove("hidden");
    const btn = $("#btn-lineara-archive");
    if (btn) {
      btn.classList.add("active");
      btn.setAttribute("aria-expanded", "true");
    }
    if (tabId) switchLinearATab(tabId, { skipFetch: true });
    if (initialId) {
      linearaSelectedId = initialId;
      switchLinearATab("manuscripts", { skipFetch: true });
    }
    await loadLinearAOverview();
    if (linearaTab === "signs") {
      await loadLinearASigns();
    } else {
      await loadLinearASearch({ autoSelect: !linearaSelectedId });
    }
    if (linearaSelectedId && linearaTab === "manuscripts") {
      await loadLinearADetail(linearaSelectedId);
    }
  }

  function toggleLinearAStudio() {
    if (linearaOpen) {
      closeLinearAStudio();
    } else {
      openLinearAStudio();
    }
  }

  function switchLinearATab(tabId, opts = {}) {
    linearaTab = tabId || "manuscripts";
    $$(".la-tab").forEach((b) => {
      const active = b.dataset.laTab === linearaTab;
      b.classList.toggle("active", active);
      b.setAttribute("aria-selected", active ? "true" : "false");
    });
    $$(".la-pane").forEach((p) => {
      p.classList.toggle("active", p.id === `la-pane-${linearaTab}`);
    });
    if (!opts.skipFetch && linearaOpen) {
      if (linearaTab === "signs") {
        loadLinearASigns();
      } else {
        linearaState.page = 1;
        loadLinearASearch();
      }
    }
  }

  function _populateSelect(sel, items, placeholder, current) {
    if (!sel) return;
    const opts = [`<option value="">${esc(placeholder)}</option>`];
    for (const it of items || []) {
      const selAttr = it.name === current ? " selected" : "";
      opts.push(`<option value="${esc(it.name)}"${selAttr}>${esc(it.name)} (${it.count})</option>`);
    }
    sel.innerHTML = opts.join("");
  }

  function renderLinearAHeader() {
    if (!linearaOverview) return;
    const ov = linearaOverview;
    const img = ov.imagery || {};
    const comm = ov.commentary || {};
    const bar = $("#la-summary-bar");
    if (bar) {
      const pills = [
        `<span class="exp-stat-pill"><strong>${ov.inscription_count.toLocaleString()}</strong> inscriptions</span>`,
        `<span class="exp-stat-pill"><strong>${ov.sign_count}</strong> signs</span>`,
        `<span class="exp-stat-pill"><strong>${ov.site_count}</strong> sites</span>`,
        img.installed
          ? `<span class="exp-stat-pill"><strong>${img.file_count.toLocaleString()}</strong> plates ready</span>`
          : `<span class="exp-stat-pill">plates not downloaded</span>`,
        comm.installed
          ? `<span class="exp-stat-pill"><strong>${comm.doc_count.toLocaleString()}</strong> Younger commentaries</span>`
          : `<span class="exp-stat-pill">commentary not downloaded</span>`,
      ];
      bar.innerHTML = pills.join("");
    }
    const imgBtn = $("#btn-la-fetch-images");
    if (imgBtn) {
      const busy = linearaFetchingAsset === "lineara-images";
      imgBtn.disabled = busy;
      imgBtn.classList.toggle("la-asset-ready", !!img.installed && !busy);
      imgBtn.textContent = busy
        ? "Downloading Imagery…"
        : img.installed
          ? `Imagery Ready (${img.file_count.toLocaleString()})`
          : `Download Imagery (${img.size_hint || "~118 MB"})`;
    }
    const commBtn = $("#btn-la-fetch-commentary");
    if (commBtn) {
      const busy = linearaFetchingAsset === "lineara-commentary";
      commBtn.disabled = busy;
      commBtn.classList.toggle("la-asset-ready", !!comm.installed && !busy);
      commBtn.textContent = busy
        ? "Downloading Commentary…"
        : comm.installed
          ? `Commentary Ready (${comm.doc_count.toLocaleString()})`
          : `Download Commentary (${comm.size_hint || "~710 KB"})`;
    }
  }

  async function loadLinearAOverview() {
    try {
      const data = await apiGet("/api/lineara/overview");
      linearaOverview = data;
      ensureLinearAFont(data && data.commentary && data.commentary.font_available);
      renderLinearAHeader();
      const facets = data.facets || {};
      _populateSelect($("#la-filter-site"), facets.sites, `All Sites (${(facets.sites || []).length})`, linearaState.site);
      _populateSelect($("#la-filter-support"), facets.supports, `All Supports (${(facets.supports || []).length})`, linearaState.support);
      _populateSelect($("#la-filter-period"), facets.periods, `All Periods (${(facets.periods || []).length})`, linearaState.period);
      _populateSelect($("#la-filter-scribe"), facets.scribes, `All Scribes (${(facets.scribes || []).length})`, linearaState.scribe);
    } catch (err) {
      showToast(`Could not load Linear A overview: ${err.message}`, 4000);
    }
  }

  async function fetchLinearAAsset(datasetId) {
    if (linearaFetchingAsset) return;
    if (state.offline) {
      showToast("Downloads are disabled in --offline mode", 4000);
      return;
    }
    linearaFetchingAsset = datasetId;
    renderLinearAHeader();
    showToast(`Downloading ${datasetId} from linearaworkbench…`, 4500);
    try {
      const out = await apiPost("/api/library/fetch", { dataset: datasetId });
      if (out && out.library) {
        cachedLibrary = out.library;
        if (explorerData) {
          explorerData.library = out.library;
          syncExplorerCollectionsFromLibrary(out.library);
        }
        renderLibraryAll();
      }
      const failed = (out && out.failed) || [];
      if (failed.length) {
        showToast(`${datasetId}: ${failed[0].error || "download failed"}`, 5500);
      } else {
        showToast(`${datasetId} installed and ready.`, 3500);
      }
      await loadLinearAOverview();
      await loadLinearASearch();
      if (linearaSelectedId) await loadLinearADetail(linearaSelectedId);
    } catch (err) {
      showToast(`Download failed for ${datasetId}: ${err.message}`, 5500);
    } finally {
      linearaFetchingAsset = null;
      renderLinearAHeader();
    }
  }

  function renderLinearAActiveChips() {
    const box = $("#la-active-chips");
    if (!box) return;
    const chips = [];
    if (linearaState.query) chips.push({ key: "query", label: `Search: ${linearaState.query}` });
    if (linearaState.site) chips.push({ key: "site", label: `Site: ${linearaState.site}` });
    if (linearaState.support) chips.push({ key: "support", label: `Support: ${linearaState.support}` });
    if (linearaState.period) chips.push({ key: "period", label: `Period: ${linearaState.period}` });
    if (linearaState.scribe) chips.push({ key: "scribe", label: `Scribe: ${linearaState.scribe}` });
    if (linearaState.sign) chips.push({ key: "sign", label: `Sign: ${linearaState.sign}` });
    if (linearaState.hasImagery) chips.push({ key: "hasImagery", label: "Has plates" });
    if (linearaState.hasCommentary) chips.push({ key: "hasCommentary", label: "Has commentary" });
    if (!chips.length) {
      box.classList.add("hidden");
      box.innerHTML = "";
      return;
    }
    box.classList.remove("hidden");
    box.innerHTML = chips
      .map((c) => `<button type="button" class="exp-filter-chip" data-la-clear="${esc(c.key)}">${esc(c.label)} ×</button>`)
      .join("");
  }

  async function loadLinearASearch(opts = {}) {
    renderLinearAActiveChips();
    const scope = linearaTab === "gallery" ? "imagery" : "all";
    const pageSize = linearaTab === "gallery" ? 36 : 50;
    const qs = new URLSearchParams({
      q: linearaState.query,
      site: linearaState.site,
      support: linearaState.support,
      period: linearaState.period,
      scribe: linearaState.scribe,
      sign: linearaState.sign,
      scope,
      has_imagery: linearaState.hasImagery ? "1" : "0",
      has_commentary: linearaState.hasCommentary ? "1" : "0",
      sort: linearaState.sort,
      page: String(linearaState.page),
      page_size: String(pageSize),
    });
    try {
      const data = await apiGet(`/api/lineara/search?${qs}`);
      linearaState.total = data.total || 0;
      linearaState.totalPages = data.total_pages || 1;
      linearaState.items = data.items || [];
      if (linearaTab === "gallery") {
        renderLinearAGallery(data);
      } else {
        renderLinearAList(data);
        if (
          opts.autoSelect !== false &&
          linearaState.items.length > 0 &&
          (!linearaDetail || !linearaState.items.some((x) => x.id === linearaSelectedId))
        ) {
          if (!linearaDetail || linearaState.query) {
            linearaSelectedId = linearaState.items[0].id;
            loadLinearADetail(linearaSelectedId);
          }
        }
      }
    } catch (err) {
      const meta = $("#la-list-meta");
      if (meta) meta.textContent = `Search failed: ${err.message}`;
    }
  }

  function renderLinearAList(data) {
    const meta = $("#la-list-meta");
    const box = $("#la-list-items");
    const prev = $("#btn-la-prev");
    const next = $("#btn-la-next");
    if (meta) {
      meta.textContent = `${(data.total || 0).toLocaleString()} matches · p. ${data.page}/${data.total_pages}`;
    }
    if (prev) prev.disabled = (data.page || 1) <= 1;
    if (next) next.disabled = (data.page || 1) >= (data.total_pages || 1);
    if (!box) return;
    if (!data.items || !data.items.length) {
      box.innerHTML = `<div class="empty-state"><p class="muted-meta">No Linear A inscriptions or commentary match the current filters.</p></div>`;
      return;
    }
    box.innerHTML = data.items
      .map((it) => {
        const active = it.id === linearaSelectedId ? " active" : "";
        const metaParts = [it.site, it.support, it.period].filter(Boolean).join(" · ");
        const badges = [];
        if (it.has_facsimile || it.has_photograph) {
          badges.push(
            `<span class="la-mini-badge${it.facsimile_available || it.photograph_available ? " ready" : ""}">Plate</span>`,
          );
        }
        if (it.has_commentary) {
          badges.push(`<span class="la-mini-badge ready">Comm.</span>`);
        }
        const subline = it.commentary_snippet
          ? `<div class="la-row-snippet">${esc(it.commentary_snippet)}</div>`
          : it.words_preview
            ? `<div class="la-row-snippet mono">${formatLinearAGlyphs(it.words_preview)}</div>`
            : "";
        return `<button type="button" class="la-row${active}" data-la-select="${esc(it.id)}">
          <div class="la-row-head">
            <span class="la-row-id">${esc(it.id)}</span>
            <span class="la-row-badges">${badges.join("")}</span>
          </div>
          ${metaParts ? `<div class="la-row-meta">${esc(metaParts)}</div>` : ""}
          ${it.glyphs_preview ? `<div class="la-row-glyphs">${formatLinearAGlyphs(it.glyphs_preview)}</div>` : ""}
          ${subline}
        </button>`;
      })
      .join("");
  }

  function renderLinearAGallery(data) {
    const meta = $("#la-gallery-meta");
    const grid = $("#la-gallery-grid");
    const banner = $("#la-gallery-banner");
    const prev = $("#btn-la-gal-prev");
    const next = $("#btn-la-gal-next");
    if (meta) {
      meta.textContent = `${(data.total || 0).toLocaleString()} imaged tablets · page ${data.page} of ${data.total_pages}`;
    }
    if (prev) prev.disabled = (data.page || 1) <= 1;
    if (next) next.disabled = (data.page || 1) >= (data.total_pages || 1);
    if (banner) {
      if (!data.imagery_installed) {
        banner.className = "la-install-callout";
        banner.style.marginBottom = "12px";
        banner.innerHTML = `<span>Linear A facsimile &amp; photograph plates (~118 MB, 3,397 files) are hosted on <code>linearaworkbench</code> and not yet cached locally.</span>
          <button type="button" class="btn-primary btn-sm" data-la-download="lineara-images">Download Imagery (~118 MB)</button>`;
      } else {
        banner.className = "hidden";
        banner.innerHTML = "";
      }
    }
    if (!grid) return;
    if (!data.items || !data.items.length) {
      grid.innerHTML = `<div class="empty-state"><p class="muted-meta">No imaged inscriptions match the current filters.</p></div>`;
      return;
    }
    grid.innerHTML = data.items
      .map((it) => {
        const showF = (linearaGalleryMode === "facsimile" || linearaGalleryMode === "both") && it.facsimile_url && it.facsimile_available;
        const showP = (linearaGalleryMode === "photograph" || linearaGalleryMode === "both") && it.photograph_url && it.photograph_available;
        let media = "";
        const mediaCls = linearaGalleryMode === "photograph" ? " is-photo" : linearaGalleryMode === "both" ? " is-both" : "";
        if (showF || showP) {
          media = `<div class="la-gal-media${mediaCls}">
            ${showF ? `<img src="${esc(it.facsimile_url)}" alt="${esc(it.id)} facsimile" loading="lazy" />` : ""}
            ${showP ? `<img src="${esc(it.photograph_url)}" alt="${esc(it.id)} photograph" loading="lazy" />` : ""}
          </div>`;
        } else {
          media = `<div class="la-gal-media is-photo"><span class="muted-meta" style="font-size:0.74rem;text-align:center">${data.imagery_installed ? "No " + esc(linearaGalleryMode) : "Download imagery"}</span></div>`;
        }
        return `<button type="button" class="la-gal-card" data-la-open-detail="${esc(it.id)}">
          ${media}
          <div class="la-row-head">
            <span class="la-row-id">${esc(it.id)}</span>
            <span class="muted-meta" style="font-size:0.72rem">${esc(it.site || "")}</span>
          </div>
          ${it.glyphs_preview ? `<div class="la-row-glyphs">${formatLinearAGlyphs(it.glyphs_preview)}</div>` : ""}
        </button>`;
      })
      .join("");
  }

  async function loadLinearADetail(id) {
    linearaSelectedId = id;
    $$("#la-list-items .la-row").forEach((r) => {
      r.classList.toggle("active", r.dataset.laSelect === id);
    });
    const pane = $("#la-detail-pane");
    if (pane) {
      pane.innerHTML = `<div class="empty-state"><p class="muted-meta">Loading ${esc(id)}…</p></div>`;
    }
    try {
      const d = await apiGet(`/api/lineara/detail?id=${encodeURIComponent(id)}`);
      linearaDetail = d;
      renderLinearADetail(d);
    } catch (err) {
      if (pane) {
        pane.innerHTML = `<div class="empty-state"><p><strong>${esc(err.message)}</strong></p></div>`;
      }
    }
  }

  function renderLinearADetail(d) {
    const pane = $("#la-detail-pane");
    if (!pane || !d) return;

    const metaPills = [
      d.site,
      d.support,
      d.period,
      d.scribe,
      d.findspot,
      d.structure ? `type: ${d.structure}` : "",
      d.token_count ? `${d.token_count} tokens · ${d.line_count} lines` : "",
    ]
      .filter(Boolean)
      .map((x) => `<span class="la-meta-pill">${esc(x)}</span>`)
      .join("");

    const rel = d.related || {};
    const prevBtn = rel.prev_id
      ? `<button type="button" class="btn-subtle btn-sm" data-la-jump="${esc(rel.prev_id)}" title="Previous tablet (${esc(rel.prev_id)})">← ${esc(rel.prev_id)}</button>`
      : "";
    const nextBtn = rel.next_id
      ? `<button type="button" class="btn-subtle btn-sm" data-la-jump="${esc(rel.next_id)}" title="Next tablet (${esc(rel.next_id)})">${esc(rel.next_id)} →</button>`
      : "";

    // Plates section
    const img = d.imagery || { installed: false, facsimiles: [], photographs: [] };
    const hasAnyPlateMeta = (img.facsimiles && img.facsimiles.length) || (img.photographs && img.photographs.length);
    let platesHtml = "";
    if (hasAnyPlateMeta) {
      const modes = [
        { id: "both", label: "Both" },
        { id: "facsimile", label: `Facsimile (${img.facsimiles.length})` },
        { id: "photograph", label: `Photograph (${img.photographs.length})` },
        { id: "off", label: "Hide" },
      ];
      const toggleHtml = `<div class="lib-filter-pills" role="group" aria-label="Plate display">
        ${modes.map((m) => `<button type="button" class="lib-pill${linearaPlateMode === m.id ? " active" : ""}" data-la-plate-mode="${m.id}">${esc(m.label)}</button>`).join("")}
      </div>`;
      let bodyHtml = "";
      if (!img.installed) {
        bodyHtml = `<div class="la-install-callout">
          <span>This tablet has ${img.facsimiles.length} facsimile and ${img.photographs.length} photograph plate(s) available in the <code>linearaworkbench</code> imagery archive (~118 MB).</span>
          <button type="button" class="btn-primary btn-sm" data-la-download="lineara-images">Download Imagery</button>
        </div>`;
      } else if (linearaPlateMode !== "off") {
        const cards = [];
        if (linearaPlateMode === "both" || linearaPlateMode === "facsimile") {
          for (const f of img.facsimiles) {
            if (!f.available) continue;
            cards.push(`<figure class="la-plate-card">
              <button type="button" class="la-plate-btn is-facsimile" data-la-zoom="${esc(f.url)}" data-la-zoom-cap="${esc(d.id + " · Facsimile drawing")}" data-la-zoom-photo="0">
                <img src="${esc(f.url)}" alt="${esc(d.id)} facsimile drawing" loading="lazy" />
              </button>
              <figcaption class="la-plate-caption"><span>Facsimile drawing · ${esc(d.id)}</span><span>Click to enlarge</span></figcaption>
            </figure>`);
          }
        }
        if (linearaPlateMode === "both" || linearaPlateMode === "photograph") {
          for (const p of img.photographs) {
            if (!p.available) continue;
            cards.push(`<figure class="la-plate-card">
              <button type="button" class="la-plate-btn" data-la-zoom="${esc(p.url)}" data-la-zoom-cap="${esc(d.id + " · Photograph")}" data-la-zoom-photo="1">
                <img src="${esc(p.url)}" alt="${esc(d.id)} photograph" loading="lazy" />
              </button>
              <figcaption class="la-plate-caption"><span>Photograph · ${esc(d.id)}</span><span>Click to enlarge</span></figcaption>
            </figure>`);
          }
        }
        bodyHtml = cards.length
          ? `<div class="la-plates-row">${cards.join("")}</div>`
          : `<div class="muted-meta" style="font-size:0.82rem">No ${esc(linearaPlateMode)} plate bundled for ${esc(d.id)}.</div>`;
      }
      platesHtml = `<section class="la-section">
        <div class="la-section-head">
          <span class="la-section-label">Plates (Facsimile &amp; Photograph)</span>
          ${toggleHtml}
        </div>
        ${bodyHtml}
      </section>`;
    }

    // Glyphs & Transliteration section
    let textHtml = "";
    if (d.glyphs || (d.lines && d.lines.length)) {
      const glossToggle = d.has_glosses
        ? `<label class="exp-check-pill"><input type="checkbox" id="la-toggle-glosses"${linearaShowGlosses ? " checked" : ""} /><span>Editorial glosses</span></label>`
        : "";
      const linesHtml = (d.lines || [])
        .map((ln) => {
          const toks = (ln.tokens || [])
            .map((t) => {
              const cls = `la-tok kind-${t.kind || "word"}`;
              const isLacuna = /^\u{1076B}+$/u.test(t.value || "");
              const clickable = t.kind !== "separator" && !isLacuna;
              const glossSpan = linearaShowGlosses && t.gloss && !isLacuna ? `<span class="la-tok-gloss">${esc(t.gloss)}</span>` : "";
              return `<button type="button" class="${cls}"${clickable ? ` data-la-search-tok="${esc(t.value)}" title="Search archive for ${esc(t.value)}"` : " disabled"}><span>${formatLinearAGlyphs(t.value)}</span>${glossSpan}</button>`;
            })
            .join("");
          return `<div class="la-line-row"><span class="la-line-num">${ln.line}</span><div class="la-line-tokens">${toks}</div></div>`;
        })
        .join("");
      textHtml = `<section class="la-section">
        <div class="la-section-head">
          <span class="la-section-label">Glyphs &amp; Transliteration</span>
          ${glossToggle}
        </div>
        ${d.glyphs ? `<div class="la-glyph-plaque">${formatLinearAGlyphs(d.glyphs)}</div>` : ""}
        ${linesHtml ? `<div class="la-lines-list">${linesHtml}</div>` : ""}
      </section>`;
    }

    // PyAegean Accounting & Sign Breakdown section
    let analysisHtml = "";
    const hasAcc = d.accounting && d.accounting.length > 0;
    const hasSigns = d.signs && d.signs.length > 0;
    if (hasAcc || hasSigns) {
      const accHtml = hasAcc
        ? `<div class="la-balance-list">
            ${d.accounting
              .map((b) => {
                const pill = b.balances
                  ? `<span class="la-balance-pill ok">Balances</span>`
                  : `<span class="la-balance-pill diff">Diff ${esc(b.exact_difference || String(b.difference))}</span>`;
                return `<div class="la-balance-row">
                  <strong>${esc(b.marker)}</strong>
                  <span>line ${b.total_line} · stated <strong>${b.stated_total}</strong> vs computed <strong>${b.computed_sum}</strong> (${b.item_count} items)</span>
                  ${pill}
                </div>`;
              })
              .join("")}
          </div>`
        : "";
      const signsHtml = hasSigns
        ? `<div class="la-sign-chips">
            ${d.signs
              .map((s) => {
                const tag = s.shared_with_linear_b ? "AB" : s.linear_a_only ? "LA" : "";
                const sub = [s.phonetic ? `/${s.phonetic}/` : "", tag].filter(Boolean).join(" · ");
                return `<button type="button" class="la-sign-chip" data-la-filter-sign="${esc(s.label)}" title="Filter archive by sign ${esc(s.label)}${s.codepoint ? " (" + s.codepoint + ")" : ""} · ${s.corpus_total} corpus attestations">
                  ${s.glyph ? `<span class="la-sign-glyph">${esc(s.glyph)}</span>` : ""}
                  <span class="mono"><strong>${esc(s.label)}</strong></span>
                  ${sub ? `<span class="muted-meta">${esc(sub)}</span>` : ""}
                  ${s.count > 1 ? `<span class="muted-meta">×${s.count}</span>` : ""}
                </button>`;
              })
              .join("")}
          </div>`
        : "";
      analysisHtml = `<section class="la-section">
        <div class="la-section-head"><span class="la-section-label">PyAegean Analysis (Accounting &amp; Signs)</span></div>
        ${accHtml}
        ${signsHtml}
      </section>`;
    }

    // Younger Commentary section
    const comm = d.commentary || {};
    let commBody = "";
    if (!comm.installed) {
      commBody = `<div class="la-install-callout">
        <span>Download John Younger&rsquo;s 1,694 per-tablet Linear A commentaries, 42 inline vessel drawings, and the Linear A font (~710 KB).</span>
        <button type="button" class="btn-primary btn-sm" data-la-download="lineara-commentary">Download Commentary (~710 KB)</button>
      </div>`;
    } else if (comm.available && comm.html) {
      commBody = `<div class="la-commentary-body">${comm.html}</div>
        <div class="muted-meta" style="font-size:0.76rem;margin-top:6px">
          Pre-2024 KU mirror of John Younger&rsquo;s commentary (via mwenge/lineara.xyz). Check <a href="${esc(comm.academia_url || "")}" target="_blank" rel="noopener noreferrer">academia.edu</a> for updated PDFs.
        </div>`;
    } else {
      commBody = `<div class="muted-meta" style="font-size:0.84rem">No bundled Younger commentary file matched ${esc(d.id)}.</div>`;
    }
    const commHtml = `<section class="la-section">
      <div class="la-section-head">
        <span class="la-section-label">Younger Commentary${comm.filename ? ` · ${esc(comm.filename)}` : ""}</span>
      </div>
      ${commBody}
    </section>`;

    // Related tablets section
    let relatedHtml = "";
    if ((rel.same_scribe && rel.same_scribe.length) || (rel.same_site && rel.same_site.length)) {
      const scribeRow = rel.same_scribe && rel.same_scribe.length
        ? `<div><span class="muted-meta" style="font-size:0.76rem;margin-right:6px">Same scribe (${esc(d.scribe)}):</span>${rel.same_scribe.map((x) => `<button type="button" class="la-ref-chip" style="margin:2px" data-la-jump="${esc(x)}">${esc(x)}</button>`).join("")}</div>`
        : "";
      const siteRow = rel.same_site && rel.same_site.length
        ? `<div><span class="muted-meta" style="font-size:0.76rem;margin-right:6px">Same site (${esc(d.site)}):</span>${rel.same_site.map((x) => `<button type="button" class="la-ref-chip" style="margin:2px" data-la-jump="${esc(x)}">${esc(x)}</button>`).join("")}</div>`
        : "";
      relatedHtml = `<section class="la-section">
        <div class="la-section-head"><span class="la-section-label">Related Inscriptions</span></div>
        ${scribeRow}${siteRow}
      </section>`;
    }

    const links = d.links || {};
    pane.innerHTML = `<div class="la-sheet">
      <header class="la-sheet-head">
        <div>
          <h3 class="la-sheet-title">${esc(d.id)}</h3>
          <div class="la-sheet-meta">${metaPills}</div>
        </div>
        <div class="la-sheet-actions">
          ${prevBtn}${nextBtn}
          ${links.sigla_url ? `<a class="btn-subtle btn-sm" href="${esc(links.sigla_url)}" target="_blank" rel="noopener noreferrer">SigLA ↗</a>` : ""}
          ${links.academia_url ? `<a class="btn-subtle btn-sm" href="${esc(links.academia_url)}" target="_blank" rel="noopener noreferrer">Younger ↗</a>` : ""}
        </div>
      </header>
      ${platesHtml}
      ${textHtml}
      ${analysisHtml}
      ${commHtml}
      ${relatedHtml}
    </div>`;
  }

  async function loadLinearASigns() {
    if (!linearaSigns) {
      try {
        const data = await apiGet("/api/lineara/signs");
        linearaSigns = data.signs || [];
      } catch (err) {
        showToast(`Could not load Linear A sign inventory: ${err.message}`, 4000);
        return;
      }
    }
    renderLinearASigns();
  }

  function renderLinearASigns() {
    const grid = $("#la-signs-grid");
    const meta = $("#la-signs-meta");
    if (!grid || !linearaSigns) return;
    const q = ($("#la-sign-search") ? $("#la-sign-search").value : "").trim().toLowerCase();
    const filtered = linearaSigns.filter((s) => {
      if (linearaSignKind === "shared" && !s.shared_with_linear_b) return false;
      if (linearaSignKind === "la_only" && !s.linear_a_only) return false;
      if (q) {
        const blob = `${s.label} ${s.phonetic || ""} ${s.codepoint || ""} ${s.glyph || ""}`.toLowerCase();
        if (!blob.includes(q)) return false;
      }
      return true;
    });
    if (meta) meta.textContent = `${filtered.length} of ${linearaSigns.length} signs`;
    grid.innerHTML = filtered
      .map((s) => `<button type="button" class="la-sign-card" data-la-filter-sign="${esc(s.label)}" title="Filter inscriptions containing ${esc(s.label)}">
        <span class="la-sign-card-glyph">${esc(s.glyph || s.label)}</span>
        <span class="mono" style="font-size:0.8rem;font-weight:700">${esc(s.label)}</span>
        <span class="muted-meta" style="font-size:0.71rem">${esc(s.phonetic ? `/${s.phonetic}/` : s.codepoint || "")}</span>
        <span class="muted-meta" style="font-size:0.69rem">${s.inscription_count} tablets</span>
      </button>`)
      .join("");
  }

  function filterLinearABySign(signLabel) {
    linearaState.sign = signLabel || "";
    linearaState.page = 1;
    switchLinearATab("manuscripts", { skipFetch: true });
    loadLinearASearch();
  }

  function looksLikeLinearAQuery(raw) {
    const q = (raw || "").trim();
    if (!q) return false;
    if (/^(?:lineara|linear_a|linear-a|linear a|la)(?::|$)/i.test(q)) return true;
    if (q.includes(":")) return false;
    if (/^(?:ogc|tlg|pg\d|pl\d|catena)/i.test(q)) return false;
    return /^[A-Z]{2,4}\s*(?:(?:Wa|Wb|Wc|Wd|We|Wf|Wg|Wy|Za|Zb|Zc|Zd|Ze|Zf|Zg)\s*)?(?:[<(?\[]*\d|\?)/.test(q);
  }

  function switchExplorerTab(tabId, opts = {}) {
    explorerTab = tabId || "traditions";
    $$(".exp-tab").forEach((b) => {
      const active = b.dataset.expTab === explorerTab;
      b.classList.toggle("active", active);
      b.setAttribute("aria-selected", active ? "true" : "false");
    });
    $$(".exp-pane").forEach((p) => {
      p.classList.toggle("active", p.id === `exp-pane-${explorerTab}`);
    });
    if (!opts.skipFetch && explorerData) {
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

  async function loadExplorerOverview() {
    const bar = $("#explorer-summary-bar");
    if (bar) bar.textContent = "Loading library catalog…";
    try {
      explorerData = await apiGet("/api/explorer");
      if (explorerData && explorerData.library) {
        cachedLibrary = explorerData.library;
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
    if (!explorerData) return;
    const colSel = $("#exp-works-collection");
    if (colSel) {
      const cur = expWorksState.collection;
      colSel.innerHTML =
        `<option value="">All 8 Collections (3,844 works)</option>` +
        (explorerData.collections || [])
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
        `<option value="">All Periods (${(explorerData.periods || []).length})</option>` +
        (explorerData.periods || [])
          .map((p) => `<option value="${esc(p.period)}">${esc(p.period)} (${p.works})</option>`)
          .join("");
      perSel.value = cur;
    }

    const shelfSel = $("#exp-ds-shelf");
    if (shelfSel) {
      const cur = expDsState.shelf;
      shelfSel.innerHTML =
        `<option value="all">All Shelves</option>` +
        ((explorerData.library && explorerData.library.shelves) || [])
          .map(
            (s) =>
              `<option value="${esc(s.id)}">${esc(s.label)} (${s.installed_count}/${s.total_count})</option>`
          )
          .join("");
      shelfSel.value = cur;
    }

    const ntEdSel = $("#exp-nt-edition");
    if (ntEdSel && explorerData.bible && explorerData.bible.nt_editions) {
      const cur = ntEdSel.value || state.currentParams.edition || "nestle1904";
      ntEdSel.innerHTML = explorerData.bible.nt_editions
        .map((e) => `<option value="${esc(e.id)}">${esc(e.label || e.id)}</option>`)
        .join("");
      if (explorerData.bible.nt_editions.some((e) => e.id === cur)) ntEdSel.value = cur;
    }

    const commAuth = $("#exp-comm-author");
    if (commAuth && explorerData.commentaries) {
      const cur = expCommState.author;
      commAuth.innerHTML =
        `<option value="">All Fathers &amp; Catenae (${(explorerData.commentaries.authors || []).length})</option>` +
        (explorerData.commentaries.authors || [])
          .map((a) => `<option value="${esc(a.name)}">${esc(a.name)} (${a.count})</option>`)
          .join("");
      commAuth.value = cur;
    }

    const commBook = $("#exp-comm-book");
    if (commBook && explorerData.commentaries) {
      const cur = expCommState.book;
      commBook.innerHTML =
        `<option value="">All Biblical Books (${(explorerData.commentaries.books || []).length})</option>` +
        (explorerData.commentaries.books || [])
          .map((b) => `<option value="${esc(b.book)}">${esc(b.book)} (${b.count})</option>`)
          .join("");
      commBook.value = cur;
    }
  }

  function renderExplorerSummaryBar() {
    if (!explorerData || !explorerData.library) return;
    const s = explorerData.library.summary || {};
    const bar = $("#explorer-summary-bar");
    if (!bar) return;
    bar.innerHTML = `
      <span class="explorer-summary-pill"><strong>${s.downloaded_count ?? 0}</strong> installed</span>
      <span class="explorer-summary-pill"><strong>${s.bundled_count ?? 0}</strong> bundled</span>
      <span class="explorer-summary-pill"><strong>${s.available_count ?? 0}</strong> downloadable</span>
      <span class="explorer-summary-pill"><strong>${esc(s.installed_size || "0 B")}</strong> on disk</span>
      <span class="explorer-summary-pill"><strong>${Number(s.greek_collection_works || 3844).toLocaleString()}</strong> OGC + <strong>${Number((explorerData.perseus_summary && explorerData.perseus_summary.total) || 1778).toLocaleString()}</strong> Perseus/First1K works</span>
    `;
    const dsTab = document.querySelector('[data-exp-tab="datasets"]');
    if (dsTab) dsTab.textContent = `All Datasets (${(explorerData.library.items || []).length})`;
    const packTab = document.querySelector('[data-exp-tab="packs"]');
    if (packTab) packTab.textContent = `Curated Packs (${(explorerData.library.packs || []).length})`;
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

  function renderExplorerTraditions() {
    if (!explorerData || !explorerData.library) return;
    const shelves = explorerData.library.shelves || [];
    const items = explorerData.library.items || [];
    const grid = $("#exp-shelves-grid");
    if (grid) {
      grid.innerHTML = shelves
        .map((s) => {
          const pct = s.total_count > 0 ? Math.round((s.installed_count / s.total_count) * 100) : 0;
          return `
          <button type="button" class="exp-shelf-card ${explorerSelectedShelf === s.id ? "active" : ""}" data-shelf-pick="${esc(s.id)}">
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
          explorerSelectedShelf = explorerSelectedShelf === sid ? null : sid;
          renderExplorerTraditions();
        });
      });
    }

    const detail = $("#exp-shelf-detail");
    const clearBtn = $("#btn-exp-clear-shelf");
    if (detail) {
      const activeShelf = shelves.find((s) => s.id === explorerSelectedShelf);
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
      const cols = explorerData.collections || [];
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

  function renderExplorerAuthorsRail() {
    if (!explorerData || !explorerData.authors) return;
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
    let pool = (q || col || per || ltr) ? (explorerData.authors.all || []) : (explorerData.authors.top || []);

    if (col) pool = pool.filter((a) => (a.collections || []).includes(col));
    if (per) pool = pool.filter((a) => (a.periods || []).includes(per));
    if (ltr) pool = pool.filter((a) => a.letter === ltr);
    if (q) pool = pool.filter((a) => (a.name || "").toLowerCase().includes(q));

    if (q || col || per || ltr) {
      pool = [...pool].sort((a, b) => b.works - a.works || a.name.localeCompare(b.name));
    }

    if (countEl) {
      countEl.textContent = (!q && !col && !per && !ltr)
        ? `Top ${pool.length} of ${explorerData.authors.total.toLocaleString()}`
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

  async function loadExplorerWorks() {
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
    if (!explorerData || !explorerData.bible) return;
    const ntWrap = $("#exp-nt-groups");
    if (ntWrap) {
      ntWrap.innerHTML = (explorerData.bible.nt_groups || [])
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
      lxxWrap.innerHTML = (explorerData.bible.lxx_groups || [])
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

  function renderExplorerCommentaries() {
    if (!explorerData || !explorerData.commentaries) return;
    const grid = $("#exp-comm-grid");
    const meta = $("#exp-comm-meta");
    if (!grid) return;
    const q = (expCommState.query || "").trim().toLowerCase();
    const auth = expCommState.author;
    const book = expCommState.book;
    const rows = (explorerData.commentaries.items || []).filter((c) => {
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
    if (meta) meta.textContent = `${rows.length} of ${explorerData.commentaries.total} commentary series shown`;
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

  async function loadExplorerPerseus() {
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
                <button type="button" class="btn-primary btn-sm" data-exp-open-perseus="${esc(w.id)}">Open Work</button>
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

  function renderExplorerDatasets() {
    if (!explorerData || !explorerData.library) return;
    const kindWrap = $("#exp-ds-kind-pills");
    if (kindWrap) {
      const kinds = explorerData.library.resource_kinds || [];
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
    let items = (explorerData.library.items || []).filter((it) => {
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
    if (meta) meta.textContent = `Showing ${items.length} of ${(explorerData.library.items || []).length} library resources`;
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
    if (!explorerData || !explorerData.library) return;
    const grid = $("#exp-packs-grid");
    if (!grid) return;
    const packs = explorerData.library.packs || [];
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
  let setupStopRequested = false;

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

  async function loadExplorerSetupPlan() {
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
    setupStopRequested = false;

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
        if (setupStopRequested) {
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
            cachedLibrary = res.library;
            if (explorerData) explorerData.library = res.library;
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

      if (!setupStopRequested) {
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
      setupStopRequested = false;
      renderExplorerSetupPanel(null);
      if (stopBtn) stopBtn.disabled = true;
    }
  }

  function renderExplorerAll() {
    if (!explorerData) return;
    renderExplorerSummaryBar();
    renderExplorerTraditions();
    renderExplorerAuthorsRail();
    renderExplorerBible();
    renderExplorerDatasets();
    renderExplorerPacks();
  }

  // ── Document Loading & Reading Canvas Rendering ──────────────────────────

  let openAbort = null;
  let wordAbort = null;

  async function openTarget(target, opts = {}) {
    const rawTarget = typeof target === "string" ? target.trim() : "";
    if (/^(?:lineara|linear_a|linear-a|la)(?::(.*))?$/i.test(rawTarget)) {
      const m = rawTarget.match(/^(?:lineara|linear_a|linear-a|la)(?::(.*))?$/i);
      const subId = m && m[1] ? m[1].trim() : null;
      await openLinearAStudio(subId || null);
      return;
    }
    closeLibraryExplorer();
    closeLinearAStudio();
    closeAllPopovers();
    if ($("#greek-ac-menu")) $("#greek-ac-menu").classList.add("hidden");
    if ($("#sandbox-modal")) $("#sandbox-modal").classList.add("hidden");
    if ($("#shortcuts-modal")) $("#shortcuts-modal").classList.add("hidden");

    if (openAbort) {
      try { openAbort.abort(); } catch (_) {}
    }
    const ctrl = typeof AbortController !== "undefined" ? new AbortController() : null;
    openAbort = ctrl;

    const params = {
      target: target || state.currentParams.target,
      doc: opts.doc ?? 0,
      edition: opts.edition ?? state.currentParams.edition ?? "nestle1904",
      numbering: opts.numbering ?? "lxx",
      offset: opts.offset ?? 0,
      limit: opts.limit ?? 500,
    };
    state.currentParams = params;
    state.customTranslation = null;
    state.lemmaHighlight = null;
    $("#lemma-filter-pill").classList.add("hidden");
    $("#quick-jump-input").value = params.target;
    $("#doc-title").textContent = `Loading ${params.target}…`;
    $("#text-canvas").innerHTML = `<div class="empty-state"><p class="muted-meta">Loading and analyzing Greek text…</p></div>`;

    const qs = new URLSearchParams({
      target: params.target,
      doc: String(params.doc),
      edition: params.edition,
      numbering: params.numbering,
      offset: String(params.offset),
      limit: String(params.limit),
    });
    try {
      const data = await apiGet(`/api/open?${qs}`, null, ctrl ? { signal: ctrl.signal } : undefined);
      if (openAbort !== ctrl) return;
      renderDocument(data);
    } catch (err) {
      if (err && err.name === "AbortError") return;
      if (openAbort !== ctrl) return;
      $("#doc-title").textContent = "Could not load text";
      $("#doc-subtitle").textContent = "";
      $("#text-canvas").innerHTML = `<div class="empty-state"><p><strong>${esc(err.message)}</strong></p><p class="muted-meta">Check that the passage reference is valid or download the corpus from the Library tab.</p></div>`;
      showToast(err.message, 5000);
    }
  }

  async function reloadCurrentDocument() {
    if (state.doc && state.doc.target === "scratchpad" && state.doc.context && state.doc.context.input_unicode) {
      const data = await apiPost("/api/analyze-text", {
        text: state.doc.context.input_unicode,
        translation: state.customTranslation || (state.doc.translation && state.doc.translation.document_text) || "",
        title: state.doc.title,
      });
      renderDocument(data);
      return;
    }
    await openTarget(state.currentParams.target, state.currentParams);
  }

  function renderDocument(doc) {
    state.doc = doc;
    state.tokensById.clear();
    state.orderedTokenIds = [];
    state.selectedTokenId = null;

    $("#doc-title").textContent = doc.title;
    $("#doc-subtitle").textContent = doc.subtitle;
    renderEngineIndicator(doc.engine);

    // Document switcher (for multi-doc corpora)
    const docSel = $("#doc-switcher");
    if (doc.documents && doc.documents.length > 1) {
      docSel.innerHTML = doc.documents
        .map((d) => `<option value="${d.index}" ${d.index === doc.doc_index ? "selected" : ""}>${esc(d.name)} (${d.tokens})</option>`)
        .join("");
      docSel.classList.remove("hidden");
    } else {
      docSel.classList.add("hidden");
    }

    // Edition switcher (for NT)
    const edSel = $("#edition-switcher");
    if (doc.context && doc.context.testament === "nt") {
      edSel.value = doc.context.edition || "nestle1904";
      edSel.classList.remove("hidden");
    } else {
      edSel.classList.add("hidden");
    }

    // Token pagination (for very long works like Chrysostom homilies)
    const pag = doc.pagination || {};
    const pager = $("#token-pager");
    if ((pag.total_tokens || 0) > (pag.limit || 500)) {
      const start = (pag.offset || 0) + 1;
      const end = (pag.offset || 0) + (pag.returned_tokens || 0);
      $("#page-indicator").textContent = `${start}–${end} / ${pag.total_tokens.toLocaleString()} tok`;
      $("#btn-page-prev").disabled = (pag.offset || 0) <= 0;
      $("#btn-page-next").disabled = !pag.has_more;
      pager.classList.remove("hidden");
    } else {
      pager.classList.add("hidden");
    }

    // Sample-excerpt upgrade banner (points bundled 5-word seed samples straight to the full installed works)
    const upgEl = $("#sample-upgrade-banner");
    const upg = doc.context && doc.context.sample_upgrade;
    if (upgEl) {
      if (upg && Array.isArray(upg.actions) && upg.actions.length) {
        upgEl.innerHTML = `
          <span>${esc(upg.note || "Viewing a short bundled sample excerpt.")}</span>
          <div class="sample-upgrade-actions">
            ${upg.actions
              .map(
                (a, idx) =>
                  `<button type="button" class="${idx === 0 ? "btn-primary" : "btn-subtle"} btn-sm" data-sample-upgrade="${esc(a.target)}">${esc(a.label)}</button>`
              )
              .join("")}
          </div>`;
        upgEl.classList.remove("hidden");
        upgEl.querySelectorAll("[data-sample-upgrade]").forEach((btn) => {
          btn.addEventListener("click", () => {
            openTarget(btn.dataset.sampleUpgrade, { doc: 0 });
          });
        });
      } else {
        upgEl.classList.add("hidden");
        upgEl.innerHTML = "";
      }
    }

    // Render blocks & interactive word tokens
    const canvas = $("#text-canvas");
    canvas.innerHTML = "";
    const frag = document.createDocumentFragment();

    for (const blk of doc.blocks || []) {
      const section = document.createElement("section");
      section.className = blk.translation ? "verse-block has-translation" : "verse-block";

      if (blk.ref) {
        const hdr = document.createElement("div");
        hdr.className = "verse-header";
        hdr.innerHTML = `<span class="verse-ref">${esc(blk.ref)}</span>${
          blk.mt_ref ? `<span class="tag-badge indigo">${esc(blk.mt_ref)}</span>` : ""
        }`;
        section.appendChild(hdr);
      }

      const isBiblicalDoc = Boolean(doc.context && doc.context.is_biblical);
      const flow = document.createElement("div");
      flow.className = "token-flow";
      for (const tok of blk.tokens || []) {
        state.tokensById.set(tok.id, tok);
        state.orderedTokenIds.push(tok.id);

        const isPunct = tok.upos === "PUNCT" || /^[.,;·:!?()\[\]«»—–\-"'ʼ’]+$/.test(tok.text || "");
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = isPunct ? "tok tok-punct" : "tok";
        if (tok.uncertainty_flagged) btn.classList.add("is-uncertain");
        if (tok.edited) btn.classList.add("is-edited");
        btn.dataset.tid = String(tok.id);
        btn.dataset.upos = tok.upos || "";
        btn.dataset.lemmaFolded = tok.lemma_folded || "";

        const surf = document.createElement("span");
        surf.className = "tok-surface";
        surf.textContent = tok.text;
        btn.appendChild(surf);

        if (!isPunct) {
          const il = document.createElement("span");
          il.className = "tok-interlinear";
          const strongsMini = isBiblicalDoc && tok.strongs ? ` · ${esc(tok.strongs)}` : "";
          il.innerHTML = `
            <span class="tok-lemma">${esc(tok.lemma || "")}</span>
            <span class="tok-meta-mini">${esc(tok.upos || "")}${strongsMini}</span>
            ${tok.gloss ? `<span class="tok-gloss">${esc(tok.gloss)}</span>` : ""}
          `;
          btn.appendChild(il);
          btn.addEventListener("mouseenter", (ev) => onTokenHover(tok.id, ev));
          btn.addEventListener("mouseleave", () => clearTokenHover());
        }
        btn.addEventListener("click", () => selectToken(tok.id));

        flow.appendChild(btn);
      }
      section.appendChild(flow);

      if (blk.translation) {
        const trP = document.createElement("p");
        trP.className = "verse-translation";
        if (blk.translation_range) {
          trP.innerHTML = `<span class="tag-badge translation-range-tag">${esc(blk.translation_range)}</span> ${esc(blk.translation)}`;
        } else {
          trP.textContent = blk.translation;
        }
        section.appendChild(trP);
      }
      frag.appendChild(section);
    }
    canvas.appendChild(frag);

    state.diagramCache.clear();
    clearConstructionHighlight();
    if (doc.context && doc.context.source_db_path && $("#syntax-search-path")) {
      $("#syntax-search-path").value = doc.context.source_db_path;
    }

    // Provenance footer
    const prov = doc.provenance || {};
    const provParts = [prov.source, prov.license].filter(Boolean);
    const safeProvUrl = safeHref(prov.url);
    $("#provenance-footer").innerHTML = provParts.length
      ? `Source: ${esc(provParts.join(" · "))}${safeProvUrl ? ` · <a href="${esc(safeProvUrl)}" target="_blank" rel="noopener noreferrer">origin</a>` : ""}`
      : "";

    syncReadingClasses();
    renderContextTab(doc);
    renderStatsTab(doc);
    if (state.showScansion) runScansion();

    // Surface any non-fatal backend warnings (e.g., neural inference fallback)
    if (doc.warnings && doc.warnings.length) {
      showToast(doc.warnings[0], 6000);
    }

    // Auto-select the first word so the parallel inspector is immediately alive and useful!
    if (state.orderedTokenIds.length > 0) {
      const firstWord = state.orderedTokenIds.find((tid) => {
        const t = state.tokensById.get(tid);
        return t && t.upos !== "PUNCT" && !/^[.,;·:!?()\[\]«»—–\-"'ʼ’]+$/.test(t.text || "");
      });
      selectToken(firstWord !== undefined ? firstWord : state.orderedTokenIds[0], { scroll: false });
    } else {
      renderSyntaxSvg(null);
    }
  }

  function refreshTokenDom(tok) {
    const btn = document.querySelector(`.tok[data-tid="${tok.id}"]`);
    if (!btn) return;
    btn.dataset.upos = tok.upos || "";
    btn.dataset.lemmaFolded = tok.lemma_folded || "";
    btn.classList.toggle("is-uncertain", Boolean(tok.uncertainty_flagged));
    btn.classList.toggle("is-edited", Boolean(tok.edited));
    const il = btn.querySelector(".tok-interlinear");
    if (il) {
      const isBiblicalDoc = Boolean(state.doc && state.doc.context && state.doc.context.is_biblical);
      const strongsMini = isBiblicalDoc && tok.strongs ? ` · ${esc(tok.strongs)}` : "";
      il.innerHTML = `
        <span class="tok-lemma">${esc(tok.lemma || "")}</span>
        <span class="tok-meta-mini">${esc(tok.upos || "")}${strongsMini}</span>
        ${tok.gloss ? `<span class="tok-gloss">${esc(tok.gloss)}</span>` : ""}
      `;
    }
  }

  function buildSentenceTokensForApi(sent) {
    if (!sent || !sent.tokens) return [];
    return sent.tokens.map((st, idx) => {
      const full = st.id != null ? state.tokensById.get(st.id) : null;
      return {
        id: st.id,
        index: st.index || idx + 1,
        text: (full && full.text) || st.text,
        lemma: (full && full.lemma) || st.lemma || "",
        upos: (full && full.upos) || st.upos || "",
        xpos: (full && full.xpos) || st.xpos || "",
        feats: (full && full.feats) || st.feats || "",
        gloss: (full && full.gloss) || st.gloss || "",
        head: full && full.head_sent != null ? full.head_sent : st.head,
        relation: full && full.relation !== undefined ? full.relation : (st.relation || ""),
        confidence_pos: full ? full.confidence_pos : st.confidence_pos,
        confidence_lemma: full ? full.confidence_lemma : st.confidence_lemma,
        confidence_morph: full ? full.confidence_morph : st.confidence_morph,
        confidence_head: full ? full.confidence_head : st.confidence_head,
        confidence_deprel: full ? full.confidence_deprel : st.confidence_deprel,
        uncertainty_score: full ? full.uncertainty_score : st.uncertainty_score,
      };
    });
  }

  // ── Hover Highlighting, Syntactic Relations & Micro-Tooltip ──────────────

  function getDependentIds(tokId) {
    const deps = [];
    for (const [id, t] of state.tokensById.entries()) {
      if (t.head_global === tokId && id !== tokId) deps.push(id);
    }
    return deps;
  }

  function formatCalibratedSummary(tok) {
    const parts = [];
    for (const [key, lbl] of [
      ["confidence_pos", "POS"],
      ["confidence_lemma", "Lem"],
      ["confidence_morph", "Morph"],
      ["confidence_head", "Head"],
      ["confidence_deprel", "Rel"],
    ]) {
      if (tok[key] != null) parts.push(`${lbl} ${Math.round(Number(tok[key]) * 100)}%`);
    }
    return parts.join(" · ");
  }

  function positionTooltipForElement(el, ev) {
    const tt = $("#word-tooltip");
    if (!tt || tt.classList.contains("hidden")) return;
    const margin = 10;
    const gap = 8;
    const w = tt.offsetWidth || 220;
    const h = tt.offsetHeight || 54;
    if (el && typeof el.getBoundingClientRect === "function") {
      const rect = el.getBoundingClientRect();
      let x = rect.left + (rect.width - w) / 2;
      let y = rect.top - h - gap;
      if (y < 60) y = rect.bottom + gap;
      x = Math.max(margin, Math.min(x, window.innerWidth - w - margin));
      y = Math.max(margin, Math.min(y, window.innerHeight - h - margin));
      tt.style.left = `${Math.round(x)}px`;
      tt.style.top = `${Math.round(y)}px`;
      return;
    }
    if (ev) {
      let x = ev.clientX + 14;
      let y = ev.clientY - h - 12;
      if (y < 60) y = ev.clientY + 16;
      x = Math.max(margin, Math.min(x, window.innerWidth - w - margin));
      tt.style.left = `${Math.round(x)}px`;
      tt.style.top = `${Math.round(y)}px`;
    }
  }

  function onTokenHover(tokId, ev) {
    clearTokenHover();
    const tok = state.tokensById.get(tokId);
    if (!tok) return;
    const el = document.querySelector(`.tok[data-tid="${tokId}"]`);
    if (el) el.classList.add("is-hovered");

    // Highlight syntactic head and dependents
    if (tok.head_global !== null && tok.head_global !== undefined) {
      const hEl = document.querySelector(`.tok[data-tid="${tok.head_global}"]`);
      if (hEl) hEl.classList.add("is-head");
    }
    for (const did of getDependentIds(tokId)) {
      const dEl = document.querySelector(`.tok[data-tid="${did}"]`);
      if (dEl) dEl.classList.add("is-dependent");
    }

    // Do not cover the currently selected token (its full details are already in the Inspector)
    if (tokId === state.selectedTokenId) return;

    // Show crisp hover micro-tooltip anchored cleanly above the hovered token
    const tt = $("#word-tooltip");
    const isBiblicalDoc = Boolean(state.doc && state.doc.context && state.doc.context.is_biblical);
    const relStr = tok.relation ? ` · ${tok.relation}` : "";
    const strStr = isBiblicalDoc && tok.strongs ? ` · ${tok.strongs}` : "";
    const calLine = formatCalibratedSummary(tok);
    tt.innerHTML = `
      <div class="tt-head">${esc(tok.text)} → ${esc(tok.lemma || tok.text)}</div>
      <div class="tt-sub">${esc(tok.upos || "")}${esc(relStr)}${esc(strStr)}${tok.gloss ? ` — “${esc(tok.gloss)}”` : ""}</div>
      ${calLine ? `<div class="tt-sub mono">Cal: ${esc(calLine)}</div>` : ""}
      ${tok.scholar_note ? `<div class="tt-sub">Note: ${esc(tok.scholar_note.slice(0, 72))}</div>` : ""}
    `;
    tt.classList.remove("hidden");
    positionTooltipForElement(el, ev);
  }

  function clearTokenHover() {
    $$(".tok.is-hovered, .tok.is-head, .tok.is-dependent").forEach((el) => {
      el.classList.remove("is-hovered", "is-head", "is-dependent");
    });
    $("#word-tooltip").classList.add("hidden");
  }

  // ── Word Selection & Parallel Inspector (Grammar + Lexicon) ──────────────

  async function selectToken(tokId, opts = { scroll: false }) {
    const tok = state.tokensById.get(tokId);
    if (!tok) return;
    $("#word-tooltip").classList.add("hidden");
    state.selectedTokenId = tokId;

    $$(".tok.is-selected").forEach((el) => el.classList.remove("is-selected"));
    const el = document.querySelector(`.tok[data-tid="${tokId}"]`);
    if (el) {
      el.classList.add("is-selected");
      if (opts.scroll) el.scrollIntoView({ behavior: "smooth", block: "center" });
    }

    // Update SVG dependency / clause diagram for this word's sentence
    const sent = state.doc && state.doc.sentences ? state.doc.sentences[tok.sentence_index] : null;
    renderSyntaxSvg(sent, tokId);

    // Immediate render from token payload while deep /api/word enriches
    renderGrammarTab(tok, null, sent);

    const docCtx = (state.doc && state.doc.context) || {};
    const lexProf = docCtx.lexicon_profile || {};
    const prefLex = Array.isArray(lexProf.recommended) ? lexProf.recommended : [];
    const activeLex = Array.isArray(lexProf.active) ? lexProf.active : [];
    const isBiblical = Boolean(docCtx.is_biblical);

    const tokIdxStr = tok.sentence_token_index != null ? String(tok.sentence_token_index) : "";
    const cacheKey = `${state.editRevision}|${isBiblical ? "1" : "0"}|${prefLex.join(",")}|${activeLex.join(",")}|${tok.text}|${tok.lemma}|${tok.upos}|${tok.feats}|${tok.strongs}|${tokIdxStr}|${sent ? sent.text : ""}`;
    if (state.wordCache.has(cacheKey)) {
      const detail = state.wordCache.get(cacheKey);
      renderGrammarTab(tok, detail, sent);
      renderLexiconTab(tok, detail);
      return;
    }

    $("#insp-pane-lexicon").innerHTML = `<div class="empty-state"><p class="muted-meta">Looking up lexica for <span class="greek-inline">${esc(tok.lemma || tok.text)}</span>…</p></div>`;

    const sentTokensPayload = sent ? buildSentenceTokensForApi(sent) : null;
    const wordReqBody = {
      surface: tok.text,
      lemma: tok.lemma || "",
      upos: tok.upos || "",
      xpos: tok.xpos || "",
      feats: tok.feats || "",
      robinson: tok.robinson || "",
      strongs: tok.strongs || "",
      lemma_source: tok.lemma_source || "",
      sentence: sent ? sent.text : "",
      sentence_tokens: sentTokensPayload,
      token_index: tok.sentence_token_index != null ? tok.sentence_token_index + 1 : null,
      sentence_token_index: tok.sentence_token_index != null ? tok.sentence_token_index : null,
      book: docCtx.book || "",
      include_study: false,
      preferred_lexica: prefLex,
      is_biblical: isBiblical,
    };
    if (wordAbort) {
      try { wordAbort.abort(); } catch (_) {}
    }
    const wCtrl = typeof AbortController !== "undefined" ? new AbortController() : null;
    wordAbort = wCtrl;
    try {
      const detail = await apiPost("/api/word", wordReqBody, wCtrl ? { signal: wCtrl.signal } : undefined);
      if (state.wordCache.size >= 200) {
        const oldest = state.wordCache.keys().next().value;
        if (oldest !== undefined) state.wordCache.delete(oldest);
      }
      state.wordCache.set(cacheKey, detail);
      if (state.selectedTokenId === tokId) {
        renderGrammarTab(tok, detail, sent);
        renderLexiconTab(tok, detail);
      }
    } catch (err) {
      if (err && err.name === "AbortError") return;
      $("#insp-pane-lexicon").innerHTML = `<div class="empty-state"><p class="muted-meta">${esc(err.message)}</p></div>`;
    }
  }

  function renderConfidenceMetersCard(tok) {
    const rows = [
      ["UPOS", tok.confidence_pos],
      ["Lemma", tok.confidence_lemma],
      ["Morph", tok.confidence_morph],
      ["Head", tok.confidence_head],
      ["Deprel", tok.confidence_deprel],
    ].filter(([, v]) => v != null);
    if (!rows.length) return "";
    return `
      <div class="insp-card">
        <div class="section-row" style="margin-bottom:8px">
          <h3 style="margin:0">Calibrated Confidence</h3>
          ${tok.uncertainty_flagged ? `<span class="tag-badge ochre">Review flagged</span>` : `<span class="tag-badge ok">Calibrated</span>`}
        </div>
        <div class="conf-meter-list">
          ${rows
            .map(([label, val]) => {
              const pct = Math.max(0, Math.min(100, Number(val) * 100));
              const cls = pct < 85 ? "low" : pct < 95 ? "medium" : "";
              return `
                <div class="conf-meter-row">
                  <span class="mono">${esc(label)}</span>
                  <div class="conf-meter-track"><div class="conf-meter-fill ${cls}" style="width:${pct.toFixed(1)}%"></div></div>
                  <span class="mono" style="text-align:right">${pct.toFixed(1)}%</span>
                </div>`;
            })
            .join("")}
        </div>
      </div>`;
  }

  function openSaveSqliteModal() {
    const pathInput = $("#sqlite-save-path");
    const revInput = $("#sqlite-save-reviewer");
    if (pathInput && !pathInput.value.trim()) {
      const srcDb = state.doc && state.doc.context && state.doc.context.source_db_path;
      if (srcDb) pathInput.value = srcDb;
    }
    if (revInput) revInput.value = state.reviewerName || "scholar";
    $("#save-sqlite-modal").classList.remove("hidden");
  }

  function renderGrammarTab(tok, detail, sent) {
    const pane = $("#insp-pane-grammar");
    const headTok = tok.head_global !== null && tok.head_global !== undefined ? state.tokensById.get(tok.head_global) : null;
    const depToks = getDependentIds(tok.id).map((id) => state.tokensById.get(id)).filter(Boolean);

    const xposRows = Object.entries(tok.xpos_decoded || {});
    const robRows = Object.entries(tok.robinson_decoded || {});
    const featPairs = (tok.feats || "")
      .split("|")
      .filter((s) => s.includes("="))
      .map((s) => s.split("="));

    const morphItems = [];
    if (xposRows.length) {
      for (const [k, v] of xposRows) morphItems.push([k, v]);
    } else if (robRows.length) {
      for (const [k, v] of robRows) morphItems.push([k, v]);
    }
    if (featPairs.length) {
      for (const [k, v] of featPairs) {
        if (!morphItems.some(([mk]) => mk.toLowerCase() === k.toLowerCase())) morphItems.push([k, v]);
      }
    }

    const confPos = tok.confidence_pos != null ? `POS ${(tok.confidence_pos * 100).toFixed(1)}%` : "";
    const confLem = tok.confidence_lemma != null ? `Lemma ${(tok.confidence_lemma * 100).toFixed(1)}%` : "";
    const isBiblicalDoc = Boolean(state.doc && state.doc.context && state.doc.context.is_biblical);

    pane.innerHTML = `
      <div class="word-hero">
        <div class="word-hero-top">
          <span class="word-hero-surface">${esc(tok.text)}</span>
          <span class="tag-badge accent">${esc(tok.upos || "—")}</span>
        </div>
        <div class="word-hero-lemma">
          Lemma: <strong>${esc(tok.lemma || tok.text)}</strong>
          ${detail && detail.betacode ? `<span class="muted-meta mono"> (${esc(detail.betacode)})</span>` : ""}
        </div>
        ${tok.gloss ? `<div class="word-hero-gloss">“${esc(tok.gloss)}”</div>` : ""}
        <div class="badge-row">
          ${isBiblicalDoc && tok.strongs ? `<span class="tag-badge indigo">${esc(tok.strongs)}</span>` : ""}
          ${tok.relation ? `<span class="tag-badge">${esc(tok.relation)}</span>` : ""}
          ${tok.lemma_source ? `<span class="tag-badge">${esc(tok.lemma_source)}</span>` : ""}
          ${tok.edited ? `<span class="tag-badge ok">edited${tok.reviewer ? ` · ${esc(tok.reviewer)}` : ""}</span>` : ""}
          ${tok.uncertainty_flagged ? `<span class="tag-badge ochre">uncertain</span>` : ""}
          ${confPos ? `<span class="tag-badge ok">${esc(confPos)}</span>` : ""}
          ${confLem ? `<span class="tag-badge ok">${esc(confLem)}</span>` : ""}
        </div>
        ${tok.scholar_note ? `<div class="scholar-note-box"><strong>Scholar Note:</strong> ${esc(tok.scholar_note)}${tok.reviewed_at ? `<div class="muted-meta">${esc(tok.reviewer || "scholar")} · ${esc(tok.reviewed_at)}</div>` : ""}</div>` : ""}
        <div class="word-hero-actions">
          <button type="button" class="btn-subtle btn-sm" id="btn-highlight-lemma">Highlight occurrences</button>
          <button type="button" class="btn-subtle btn-sm" id="btn-jump-lexicon">Dictionary →</button>
        </div>
      </div>

      ${renderConfidenceMetersCard(tok)}

      <div class="insp-card">
        <h3>Grammar &amp; Morphology</h3>
        <div class="kv-grid">
          <div class="kv-key">UPOS</div><div class="kv-val mono">${esc(tok.upos || "—")}</div>
          ${tok.xpos ? `<div class="kv-key">AGDT XPOS</div><div class="kv-val mono">${esc(tok.xpos)}</div>` : ""}
          ${tok.robinson ? `<div class="kv-key">Robinson</div><div class="kv-val mono">${esc(tok.robinson)}</div>` : ""}
          ${tok.feats ? `<div class="kv-key">UD Feats</div><div class="kv-val mono">${esc(tok.feats)}</div>` : ""}
          ${morphItems.map(([k, v]) => `<div class="kv-key">${esc(k)}</div><div class="kv-val">${esc(v)}</div>`).join("")}
        </div>
      </div>

      <div class="insp-card">
        <h3>Syntactic Role</h3>
        ${
          tok.relation || headTok || depToks.length
            ? `
          <div class="kv-grid">
            <div class="kv-key">Relation</div><div class="kv-val mono">${esc(tok.relation || "—")}</div>
            <div class="kv-key">Syntactic Head</div>
            <div class="kv-val">
              ${
                headTok
                  ? `<button type="button" class="link-chip" data-jump-tid="${headTok.id}"><span class="greek-inline">${esc(headTok.text)}</span> (${esc(headTok.upos)})</button>`
                  : tok.head_sent === 0 && tok.relation
                  ? `<span class="tag-badge accent">ROOT</span>`
                  : "—"
              }
            </div>
            <div class="kv-key">Dependents</div>
            <div class="kv-val">
              ${
                depToks.length
                  ? depToks
                      .map((d) => `<button type="button" class="link-chip" data-jump-tid="${d.id}"><span class="greek-inline">${esc(d.text)}</span> <span class="mono">${esc(d.relation)}</span></button>`)
                      .join("")
                  : `<span class="muted-meta">None</span>`
              }
            </div>
          </div>`
            : `<p class="muted-meta" style="margin:0">Enable <strong>Neural Pipeline</strong> in the Engine menu for full UD dependency trees, XPOS, and syntactic arcs.</p>`
        }
      </div>

      ${
        detail
          ? `
      <div class="insp-card">
        <h3>Phonology &amp; Pronunciation</h3>
        <div class="kv-grid">
          <div class="kv-key">Syllables</div><div class="kv-val greek-inline">${esc((detail.syllables || []).join(" · ") || "—")}</div>
          <div class="kv-key">Accent</div><div class="kv-val">${esc(detail.accent && detail.accent.classification ? `${detail.accent.classification} (${detail.accent.accent_type || ""})` : "—")}</div>
          <div class="kv-key">Attic IPA</div><div class="kv-val mono">${esc(detail.ipa && detail.ipa.attic ? `/${detail.ipa.attic}/` : "—")}</div>
          <div class="kv-key">Koine IPA</div><div class="kv-val mono">${esc(detail.ipa && detail.ipa.koine ? `/${detail.ipa.koine}/` : "—")}</div>
        </div>
      </div>

      ${
        detail.morph_candidates && detail.morph_candidates.length
          ? `<div class="insp-card">
              <h3>Rule-Based Morphological Analyses</h3>
              ${detail.morph_candidates
                .slice(0, 6)
                .map((m) => `<div class="edition-diff-box"><strong class="greek-inline">${esc(m.lemma)}</strong> · <span class="mono">${esc(m.pos || "")}</span> ${esc([m.tense, m.mood, m.voice, m.person, m.case, m.number, m.gender].filter(Boolean).join(" "))}</div>`)
                .join("")}
            </div>`
          : ""
      }

      ${
        detail.paradigm_forms && detail.paradigm_forms.length
          ? `<div class="insp-card">
              <h3>Related Paradigm Forms</h3>
              <div class="badge-row">${detail.paradigm_forms.map((f) => `<span class="tag-badge greek-inline">${esc(f)}</span>`).join("")}</div>
            </div>`
          : ""
      }

      ${
        detail.explanation
          ? `<details class="edit-panel">
              <summary>Pipeline Decision Trace</summary>
              <div class="kv-grid" style="margin-top:8px">
                <div class="kv-key">Lemma Route</div><div class="kv-val mono">${esc(detail.explanation.lemma_source || "—")}</div>
                <div class="kv-key">Review Flag</div><div class="kv-val">${detail.explanation.needs_review ? "Needs review" : "Verified / standard"}</div>
                ${detail.explanation.note ? `<div class="kv-key">Note</div><div class="kv-val">${esc(detail.explanation.note)}</div>` : ""}
              </div>
            </details>`
          : ""
      }`
          : ""
      }

      <details class="edit-panel" ${tok.edited ? "open" : ""}>
        <summary>Edit Annotation</summary>
        <form id="inline-edit-form">
          <div class="edit-grid">
            <div class="edit-field">
              <label for="edit-lemma">Lemma</label>
              <input id="edit-lemma" class="greek-input" type="text" value="${esc(tok.lemma || "")}" />
            </div>
            <div class="edit-field">
              <label for="edit-upos">UPOS</label>
              <input id="edit-upos" class="mono" type="text" value="${esc(tok.upos || "")}" />
            </div>
            <div class="edit-field full">
              <label for="edit-feats">Morphology / UD FEATS</label>
              <input id="edit-feats" class="mono" type="text" value="${esc(tok.feats || "")}" placeholder="Case=Nom|Gender=Masc|Number=Sing" />
            </div>
            <div class="edit-field">
              <label for="edit-head">Head Index (0 = root)</label>
              <input id="edit-head" class="mono" type="number" min="0" value="${tok.head_sent != null ? esc(tok.head_sent) : 0}" />
            </div>
            <div class="edit-field">
              <label for="edit-relation">Deprel</label>
              <input id="edit-relation" class="mono" type="text" value="${esc(tok.relation || "")}" placeholder="nsubj, obj, root…" />
            </div>
            <div class="edit-field full">
              <label for="edit-gloss">Gloss</label>
              <input id="edit-gloss" type="text" value="${esc(tok.gloss || "")}" />
            </div>
            <div class="edit-field full">
              <label for="edit-scholar-note">Scholar Note</label>
              <textarea id="edit-scholar-note" rows="2" placeholder="Editorial commentary or justification…">${esc(tok.scholar_note || "")}</textarea>
            </div>
            <div class="edit-field full">
              <label for="edit-reviewer">Reviewer</label>
              <input id="edit-reviewer" type="text" value="${esc(tok.reviewer || state.reviewerName || "scholar")}" />
            </div>
          </div>
          <div class="edit-actions">
            <button type="submit" id="btn-apply-edit" class="btn-primary btn-sm">Apply Edit</button>
            <button type="button" id="btn-save-sqlite" class="btn-subtle btn-sm">Save to SQLite…</button>
            <button type="button" id="btn-export-bundle" class="btn-subtle btn-sm">Export Research Bundle (.zip)</button>
          </div>
        </form>
      </details>
    `;

    pane.querySelectorAll("[data-jump-tid]").forEach((btn) => {
      btn.addEventListener("click", () => selectToken(Number(btn.dataset.jumpTid), { scroll: true }));
    });
    const hlBtn = $("#btn-highlight-lemma");
    if (hlBtn) {
      hlBtn.addEventListener("click", () => highlightLemmaInDoc(tok.lemma_folded, tok.lemma || tok.text));
    }
    const lexBtn = $("#btn-jump-lexicon");
    if (lexBtn) {
      lexBtn.addEventListener("click", () => switchInspectorTab("lexicon"));
    }

    const editForm = $("#inline-edit-form");
    if (editForm) {
      editForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        const reviewer = ($("#edit-reviewer").value || "").trim() || "scholar";
        state.reviewerName = reviewer;
        try { localStorage.setItem("aegean-browser-reviewer", reviewer); } catch (_) {}
        const edits = {
          lemma: ($("#edit-lemma").value || "").trim(),
          upos: ($("#edit-upos").value || "").trim(),
          feats: ($("#edit-feats").value || "").trim(),
          head_sent: Number($("#edit-head").value || 0),
          relation: ($("#edit-relation").value || "").trim(),
          gloss: ($("#edit-gloss").value || "").trim(),
          scholar_note: ($("#edit-scholar-note").value || "").trim(),
        };
        const btn = $("#btn-apply-edit");
        btn.disabled = true;
        btn.textContent = "Applying…";
        try {
          const sentTokens = sent ? buildSentenceTokensForApi(sent) : null;
          const res = await apiPost("/api/annotations/edit", {
            token: tok,
            edits,
            reviewer,
            sentence_tokens: sentTokens,
          });
          Object.assign(tok, res.token);
          if (sent && res.sentence_tokens) {
            sent.tokens = res.sentence_tokens;
            sent.constructions = res.constructions || [];
            sent.has_dependencies = Boolean(res.has_dependencies);
          }
          if (state.doc) {
            state.doc.constructions_count = (state.doc.sentences || []).reduce(
              (acc, s) => acc + ((s.constructions && s.constructions.length) || 0),
              0
            );
          }
          state.editRevision += 1;
          state.diagramCache.clear();
          state.wordCache.clear();
          refreshTokenDom(tok);
          renderStatsTab(state.doc);
          showToast(`Updated ${tok.text} (${(res.edited_fields || []).join(", ") || "note saved"})`);
          await selectToken(tok.id, { scroll: false });
        } catch (err) {
          showToast(`Edit failed: ${err.message}`, 4500);
          btn.disabled = false;
          btn.textContent = "Apply Edit";
        }
      });
    }
    const saveSqlBtn = $("#btn-save-sqlite");
    if (saveSqlBtn) saveSqlBtn.addEventListener("click", openSaveSqliteModal);
    const bundleBtn = $("#btn-export-bundle");
    if (bundleBtn) bundleBtn.addEventListener("click", triggerBundleExport);
  }

  function renderRootTreeHtml(node) {
    if (!node) return "";
    const children = (node.roots || []).map((c) => renderRootTreeHtml(c)).join("");
    return `
      <div class="root-node">
        <button type="button" class="root-btn" data-drill-word="${esc(node.lemma || "")}" data-drill-strongs="${esc(node.strongs || "")}">${esc(node.lemma || node.strongs)}</button>
        <span class="tag-badge indigo">${esc(node.strongs || "")}</span>
        <span>${esc(node.gloss || "")}</span>
        ${children ? `<div class="root-tree">${children}</div>` : ""}
      </div>`;
  }

  function formatCueBadge(cue) {
    const raw = String(cue || "");
    const parts = raw.split(":");
    const kind = parts[0];
    const val = parts.slice(1).join(":");
    if (kind === "voice" || kind === "inherited_voice") {
      if (val === "Mid") return "Med.";
      if (val === "Pass") return "Pass.";
      if (val === "Act") return "Act.";
      return val || raw;
    }
    if (kind === "case") return `c. ${val}.`;
    if (kind === "prep") return `c. ${val}`;
    if (kind === "infinitive") return "c. inf.";
    if (kind === "participle") return "c. part.";
    if (kind === "double_acc") return "double acc.";
    if (kind === "reflexive") return "refl.";
    if (kind === "clause") return val || "clause";
    return raw;
  }

  function renderValencyCard(vc) {
    if (!vc) return "";
    const chips = [];
    if (vc.summary) chips.push(vc.summary);
    else {
      if (vc.voice) chips.push(`${vc.voice}.`);
      for (const c of vc.complement_cases || []) chips.push(`obj[${c}]`);
      for (const pair of vc.prepositions || []) chips.push(`${pair[0]}${pair[1] ? `+${pair[1]}` : ""}`);
      if (vc.has_infinitive_comp) chips.push("+inf.");
      if (vc.has_participle_comp) chips.push("+part.");
      if (vc.is_reflexive) chips.push("refl.");
    }
    if (!chips.length) return "";
    return `
      <div class="insp-card">
        <h3>Parsed Argument Frame</h3>
        <div class="valency-bar">
          ${chips.map((c) => `<span class="valency-chip">${esc(c)}</span>`).join("")}
        </div>
      </div>`;
  }

  function renderHostedDictionariesHtml(detail) {
    const narrowed = detail.narrowed_lexicon_entries || [];
    if (narrowed.length) {
      return narrowed
        .map((entry) => {
          const senses = entry.senses || [];
          const hlCount = (entry.highlighted_indices || []).length;
          return `
            <div class="edition-diff-box">
              <div class="nav-item-title">
                <span class="greek-inline">${esc(entry.headword)}</span>
                <span>
                  ${hlCount > 0 ? `<span class="tag-badge accent">${hlCount} frame match${hlCount === 1 ? "" : "es"}</span> ` : ""}
                  <span class="tag-badge ok">${esc(entry.lexicon)}</span>
                </span>
              </div>
              <div class="sense-list">
                ${senses
                  .map(
                    (s) => `
                    <div class="sense-row ${s.is_highlighted ? "is-highlighted" : ""}">
                      <div class="sense-head-row">
                        ${s.marker ? `<span class="sense-marker">${esc(s.marker)}</span>` : ""}
                        ${(s.matched_cues || [])
                          .map((cue) => `<span class="cue-badge">${esc(formatCueBadge(cue))}</span>`)
                          .join("")}
                      </div>
                      <div>${esc(s.text)}</div>
                    </div>`
                  )
                  .join("")}
              </div>
            </div>`;
        })
        .join("");
    }
    if (detail.lexicon_entries && detail.lexicon_entries.length) {
      return detail.lexicon_entries
        .map(
          (e) => `
          <div class="edition-diff-box">
            <div class="nav-item-title">
              <span class="greek-inline">${esc(e.headword)}</span>
              <span class="tag-badge ok">${esc(e.lexicon)}</span>
            </div>
            <div style="margin-top:4px">${esc(e.body || e.gloss)}</div>
          </div>`
        )
        .join("");
    }
    return `<p class="muted-meta" style="margin:0 0 8px">Activate any PyAegean hosted lexicon below to see full classical, Homeric, or Koine entries inline:</p>`;
  }

  function renderLexiconTab(tok, detail) {
    const pane = $("#insp-pane-lexicon");
    const st = detail.strongs;
    const ws = detail.word_study;
    const activeSet = new Set(detail.active_lexica || []);
    const docCtx = (state.doc && state.doc.context) || {};
    const lexProf = docCtx.lexicon_profile || null;
    const isBiblical = Boolean(detail.is_biblical || docCtx.is_biblical);
    const heroGloss =
      (isBiblical ? (st && st.gloss) : (tok && tok.gloss)) ||
      (st && st.gloss) ||
      (tok && tok.gloss) ||
      "";

    const strongsCardHtml = st
      ? `<div class="insp-card" data-card="strongs">
          <h3>Strong's Greek Lexicon</h3>
          <p style="margin:0 0 8px;font-size:0.84rem;line-height:1.55">${esc(st.definition || st.strongs_def || st.gloss)}</p>
          ${st.derivation ? `<div class="muted-meta"><strong>Derivation:</strong> ${esc(st.derivation)}</div>` : ""}
          ${st.kjv_def ? `<div class="muted-meta" style="margin-top:4px"><strong>KJV Usage:</strong> ${esc(st.kjv_def)}</div>` : ""}
          ${
            st.hebrew && st.hebrew.length
              ? `<div class="badge-row" style="margin-top:6px"><span class="muted-meta">LXX / Hebrew eq.:</span>${st.hebrew.slice(0, 8).map((h) => `<span class="tag-badge">${esc(h)}</span>`).join("")}</div>`
              : ""
          }
          ${
            detail.roots && detail.roots.roots && detail.roots.roots.length
              ? `<div style="margin-top:10px"><div class="section-label">Etymological Root Tree (click to inspect)</div>${renderRootTreeHtml(detail.roots)}</div>`
              : ""
          }
        </div>`
      : isBiblical
        ? `<div class="insp-card" data-card="strongs"><h3>Strong's Lexicon</h3><p class="muted-meta" style="margin:0">No Strong's entry matched this lemma. Activate Thayer, Abbott-Smith, or Extended Strong's below for broader Koine &amp; LXX coverage.</p></div>`
        : "";

    const hostedChips = (detail.available_lexica || [])
      .filter((l) => l.hosted)
      .map((l) =>
        activeSet.has(l.id)
          ? `<button type="button" class="link-chip is-active" data-deactivate-lex="${esc(l.id)}" title="Click to deactivate ${esc(l.id)}">✓ ${esc(l.id)} (${esc(l.scope)})</button>`
          : `<button type="button" class="link-chip" data-activate-lex="${esc(l.id)}" title="Click to activate ${esc(l.id)}">+ ${esc(l.id)} (${esc(l.scope)})</button>`
      )
      .join("");
    const extStrongsChip = `<button type="button" class="link-chip" data-activate-lex="strongs">Extended Strong's (11k)</button>`;

    const hostedDictsCardHtml = `
      <div class="insp-card" data-card="hosted-lexica">
        <div class="section-row" style="margin-bottom:8px">
          <h3 style="margin:0">Hosted Greek Dictionaries</h3>
          ${lexProf && lexProf.label ? `<span class="tag-badge indigo">${esc(lexProf.label)}</span>` : ""}
        </div>
        ${renderHostedDictionariesHtml(detail)}
        <div class="badge-row">
          ${isBiblical ? extStrongsChip + hostedChips : hostedChips + extStrongsChip}
        </div>
      </div>`;

    pane.innerHTML = `
      <div class="word-hero">
        <div class="word-hero-top">
          <span class="word-hero-surface">${esc(detail.lemma || tok.lemma || tok.text)}</span>
          ${st ? `<span class="tag-badge indigo">${esc(st.strongs)}</span>` : ""}
        </div>
        ${st && st.translit ? `<div class="muted-meta">${esc(st.translit)} · ${esc(st.morph || "")} · ${esc(st.source || "")}</div>` : ""}
        ${heroGloss ? `<div class="word-hero-gloss">${esc(heroGloss)}</div>` : ""}
      </div>

      ${renderValencyCard(detail.valency_context)}

      ${isBiblical ? strongsCardHtml + hostedDictsCardHtml : hostedDictsCardHtml + strongsCardHtml}

      ${
        ws && (ws.total_occurrences > 0 || ws.lxx_total > 0)
          ? `<div class="insp-card">
              <h3>Biblical Concordance &amp; Word Study</h3>
              <div class="badge-row" style="margin-bottom:8px">
                <span class="tag-badge indigo">NT: ${ws.total_occurrences} (${esc(ws.scope || "")})</span>
                <span class="tag-badge ok">LXX: ${ws.lxx_total}</span>
              </div>
              ${renderMiniBars(ws.by_book || {})}
              ${
                ws.sample_occurrences && ws.sample_occurrences.length
                  ? `<div style="margin-top:8px">
                      <div class="section-label">Sample Occurrences</div>
                      ${ws.sample_occurrences
                        .slice(0, 4)
                        .map(
                          (o) => `<button type="button" class="nav-item" style="margin-bottom:4px" data-open-ref="nt:${esc(o.book)} ${esc(o.ref.split(".").slice(1).join(":"))}">
                            <div class="nav-item-title"><span>${esc(o.ref)}</span><span class="tag-badge">${esc(o.morph || "")}</span></div>
                            <div class="nav-item-sub greek-inline">${esc((o.text || "").slice(0, 95))}</div>
                          </button>`
                        )
                        .join("")}
                    </div>`
                  : ""
              }
            </div>`
          : `<div class="insp-card">
              <h3>Biblical Concordance &amp; Word Study</h3>
              <p class="muted-meta" style="margin:0 0 8px">Run an offline NT + 56-book Septuagint distribution and verse concordance for <strong class="greek-inline">${esc(detail.lemma || tok.lemma || tok.text)}</strong>${st ? ` (${esc(st.strongs)})` : ""}.</p>
              <button type="button" id="btn-load-word-study" class="btn-subtle btn-sm">Load NT &amp; LXX Concordance</button>
            </div>`
      }

      <div class="insp-card">
        <h3>External Scholarly Lexica</h3>
        <div>
          ${(detail.external_links || [])
            .map((lk) => {
              const href = safeHref(lk && lk.url);
              return href
                ? `<a class="link-chip" href="${esc(href)}" target="_blank" rel="noopener noreferrer">${esc(lk.label)} ↗</a>`
                : "";
            })
            .filter(Boolean)
            .join("")}
        </div>
      </div>
    `;

    // Wire on-demand Biblical Concordance & Word Study loader
    const loadWsBtn = $("#btn-load-word-study");
    if (loadWsBtn) {
      loadWsBtn.addEventListener("click", async () => {
        const q = (st && st.strongs) || detail.lemma || tok.lemma || tok.text;
        loadWsBtn.disabled = true;
        loadWsBtn.textContent = "Scanning NT & LXX…";
        try {
          const full = await apiGet(`/api/word-study?q=${encodeURIComponent(q)}&offline=${state.offline ? "1" : "0"}`);
          detail.word_study = {
            lemma: full.lemma,
            strongs: full.strongs,
            scope: full.scope,
            total_occurrences: full.total_occurrences || 0,
            by_book: full.by_book || {},
            lxx_total: full.lxx_total || 0,
            lxx_by_book: full.lxx_by_book || {},
            sample_occurrences: (full.occurrences || []).slice(0, 6),
            sample_lxx_occurrences: (full.lxx_occurrences || []).slice(0, 6),
          };
          renderLexiconTab(tok, detail);
        } catch (err) {
          showToast(`Word study failed: ${err.message}`, 4000);
          loadWsBtn.disabled = false;
          loadWsBtn.textContent = "Load NT & LXX Concordance";
        }
      });
    }

    // Wire clickable etymology root drilling
    pane.querySelectorAll("[data-drill-word]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const w = btn.dataset.drillWord;
        const sid = btn.dataset.drillStrongs;
        showToast(`Inspecting root ${w || sid}…`);
        try {
          const prefQs = lexProf && Array.isArray(lexProf.recommended) && lexProf.recommended.length
            ? `&preferred_lexica=${encodeURIComponent(lexProf.recommended.join(","))}`
            : "";
          const d = await apiGet(`/api/word?surface=${encodeURIComponent(w || sid)}&strongs=${encodeURIComponent(sid)}&include_study=0&is_biblical=${isBiblical ? "1" : "0"}${prefQs}`);
          renderLexiconTab({ text: w, lemma: d.lemma, strongs: sid }, d);
        } catch (err) {
          showToast(err.message, 4000);
        }
      });
    });

    // Wire hosted dictionary activation buttons
    pane.querySelectorAll("[data-activate-lex]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const lid = btn.dataset.activateLex;
        btn.disabled = true;
        btn.textContent = `Loading ${lid}…`;
        try {
          const res = await apiPost("/api/lexicon/activate", { id: lid });
          renderEngineIndicator(res.engine);
          if (lexProf && res.engine && Array.isArray(res.engine.active_lexica)) {
            lexProf.active = res.engine.active_lexica;
          }
          state.wordCache.clear();
          showToast(`Activated ${lid} dictionary.`);
          if (state.selectedTokenId !== null) await selectToken(state.selectedTokenId);
        } catch (err) {
          showToast(`Lexicon error: ${err.message}`, 5000);
          btn.disabled = false;
          btn.textContent = `+ ${lid}`;
        }
      });
    });

    // Wire hosted dictionary deactivation buttons
    pane.querySelectorAll("[data-deactivate-lex]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const lid = btn.dataset.deactivateLex;
        btn.disabled = true;
        btn.textContent = `Disabling ${lid}…`;
        try {
          const res = await apiPost("/api/lexicon/deactivate", { id: lid });
          renderEngineIndicator(res.engine);
          if (lexProf && res.engine && Array.isArray(res.engine.active_lexica)) {
            lexProf.active = res.engine.active_lexica;
          }
          state.wordCache.clear();
          showToast(`Deactivated ${lid} dictionary.`);
          if (state.selectedTokenId !== null) await selectToken(state.selectedTokenId);
        } catch (err) {
          showToast(`Lexicon error: ${err.message}`, 5000);
          btn.disabled = false;
          btn.textContent = `✓ ${lid}`;
        }
      });
    });

    pane.querySelectorAll("[data-open-ref]").forEach((btn) => {
      btn.addEventListener("click", () => openTarget(btn.dataset.openRef));
    });
  }

  function renderMiniBars(countMap) {
    const entries = Object.entries(countMap || {}).slice(0, 8);
    if (!entries.length) return "";
    const maxVal = Math.max(...entries.map(([, v]) => Number(v) || 1), 1);
    return entries
      .map(
        ([k, v]) => `
        <div class="bar-row">
          <span class="mono">${esc(k)}</span>
          <div class="bar-track"><div class="bar-fill" style="width:${Math.round((Number(v) / maxVal) * 100)}%"></div></div>
          <span class="mono" style="text-align:right">${v}</span>
        </div>`
      )
      .join("");
  }

  // ── Context Tab (Biblical Commentaries / Collations / Witnesses + Discourse) ──

  function discourseCardHtml() {
    return `
      <div class="insp-card">
        <div class="section-row" style="margin-bottom:8px">
          <h3 style="margin:0">Discourse &amp; Pro-Drop Tracking</h3>
          <span class="tag-badge ochre">Exploratory</span>
        </div>
        <p class="muted-meta" style="margin:0 0 8px">Heuristic cross-sentence tracking of omitted finite verb subjects (pro-drop), impersonal verbs, anaphoric pronouns, and entity chains.</p>
        <button type="button" id="btn-run-discourse" class="btn-subtle btn-sm">Analyze Pro-Drop &amp; Anaphora</button>
        <div id="discourse-out" style="margin-top:10px"></div>
      </div>`;
  }

  function findGlobalTokenId(doc, sentIdx, tokIdx1) {
    if (!doc || !doc.sentences || !doc.sentences[sentIdx]) return null;
    const st = doc.sentences[sentIdx].tokens && doc.sentences[sentIdx].tokens[tokIdx1 - 1];
    return st && st.id != null ? st.id : null;
  }

  function wireDiscourseCard(doc) {
    const btn = $("#btn-run-discourse");
    const out = $("#discourse-out");
    if (!btn || !out) return;
    btn.addEventListener("click", async () => {
      btn.disabled = true;
      btn.textContent = "Analyzing discourse…";
      out.innerHTML = `<div class="muted-meta">Tracking pro-drop subjects and anaphora…</div>`;
      try {
        const res = await apiPost("/api/discourse", {
          sentences: (doc.sentences || []).map((s) => ({
            ...s,
            tokens: buildSentenceTokensForApi(s),
          })),
          blocks: doc.blocks || [],
        });
        const proDrops = res.pro_drop_subjects || [];
        const links = res.anaphora_links || [];
        const chains = res.entity_chains || [];

        const jumpChip = (sentIdx, tokIdx1, label) => {
          const gid = findGlobalTokenId(doc, sentIdx, tokIdx1);
          if (gid != null) {
            return `<button type="button" class="link-chip" data-disc-tid="${gid}"><span class="greek-inline">${esc(label)}</span> <span class="mono">S${sentIdx + 1}:${tokIdx1}</span></button>`;
          }
          return `<span class="greek-inline">${esc(label)}</span>`;
        };

        out.innerHTML = `
          <div class="exploratory-note"><strong>Exploratory:</strong> ${esc(res.note || "Heuristic rule-based analysis; verify philologically.")}</div>
          <div class="section-label">Pro-Drop &amp; Impersonal Verbs (${proDrops.length})</div>
          ${
            proDrops.length
              ? proDrops
                  .slice(0, 14)
                  .map((p) => {
                    const ant = p.antecedent
                      ? ` → ${jumpChip(p.antecedent.sentence_index, p.antecedent.token_index, p.antecedent.form)} <span class="tag-badge">${esc(p.confidence_band)}</span>`
                      : ` <span class="tag-badge">${esc(p.status)}</span>`;
                    return `<div class="discourse-row">${jumpChip(p.sentence_index, p.verb_index, p.verb_form)} ${ant}${p.evidence && p.evidence.length ? `<div class="muted-meta">${esc(p.evidence.join("; "))}</div>` : ""}</div>`;
                  })
                  .join("")
              : `<div class="muted-meta" style="margin-bottom:8px">No pro-drop subjects detected on this passage.</div>`
          }
          <div class="section-label" style="margin-top:8px">Anaphoric Pronoun Links (${links.length})</div>
          ${
            links.length
              ? links
                  .slice(0, 14)
                  .map((a) => {
                    const ant = a.antecedent
                      ? ` → ${jumpChip(a.antecedent.sentence_index, a.antecedent.token_index, a.antecedent.form)} <span class="tag-badge">${esc(a.confidence_band)}</span>`
                      : ` <span class="tag-badge">unresolved</span>`;
                    return `<div class="discourse-row">${jumpChip(a.sentence_index, a.pronoun_index, a.pronoun_form)} <span class="tag-badge indigo">${esc(a.kind)}</span>${ant}</div>`;
                  })
                  .join("")
              : `<div class="muted-meta" style="margin-bottom:8px">No anaphoric pronoun links detected.</div>`
          }
          ${
            chains.length
              ? `<div class="section-label" style="margin-top:8px">Entity Chains (${chains.length})</div>
                 ${chains
                   .slice(0, 10)
                   .map(
                     (c) => `<div class="discourse-row"><strong class="greek-inline">${esc(c.canonical_lemma || c.canonical_form)}</strong> · ${(c.mentions || []).length} mention(s), ${(c.pro_drop_verbs || []).length} pro-drop verb(s)</div>`
                   )
                   .join("")}`
              : ""
          }
        `;
        out.querySelectorAll("[data-disc-tid]").forEach((jbtn) => {
          jbtn.addEventListener("click", () => selectToken(Number(jbtn.dataset.discTid), { scroll: true }));
        });
      } catch (err) {
        out.innerHTML = `<div class="muted-meta">${esc(err.message)}</div>`;
      } finally {
        btn.disabled = false;
        btn.textContent = "Analyze Pro-Drop & Anaphora";
      }
    });
  }

  function renderContextTab(doc) {
    const body = $("#context-body");
    const ctx = doc.context || {};

    if (ctx.is_biblical) {
      const book = ctx.book || "John";
      const refStr = ctx.ref || "1.1-5";
      const comms = ctx.related_commentaries || [];

      body.innerHTML = `
        ${
          ctx.testament === "nt"
            ? `<div class="insp-card">
                <h3>Multi-Edition Collation &amp; Early Witnesses</h3>
                <p class="muted-meta" style="margin:0 0 8px">Compare ${esc(book)} ${esc(refStr)} across Nestle 1904, SBLGNT, SRGNT, Byzantine Majority, TR, and 2nd–5th c. uncials &amp; papyri (ℵ, A, B, P45, P66, P75).</p>
                <div class="badge-row">
                  <button type="button" class="btn-subtle btn-sm" id="btn-compare-editions">Compare NT Editions</button>
                  <button type="button" class="btn-subtle btn-sm" id="btn-compare-witnesses">Inspect Manuscripts</button>
                </div>
                <div id="biblical-collation-out" style="margin-top:10px"></div>
              </div>`
            : ""
        }

        ${discourseCardHtml()}

        <div class="insp-card">
          <h3>Linked Patristic Commentaries (${comms.length})</h3>
          ${
            comms.length
              ? comms
                  .slice(0, 20)
                  .map(
                    (c) => `
                    <div class="edition-diff-box">
                      <div class="nav-item-title">
                        <span>${esc(c.author)}</span>
                        <span class="tag-badge ${c.kind === "chrysostom" ? "accent" : "indigo"}">${esc(c.kind)}</span>
                      </div>
                      <div class="nav-item-sub">${esc(c.title)}</div>
                      <div class="badge-row" style="margin-top:6px">
                        <button type="button" class="btn-subtle btn-sm" data-comm-excerpt="${esc(c.work_id)}">Preview Greek Excerpt</button>
                        ${
                          String(c.work_id).startsWith("ogc") || String(c.work_id).startsWith("PG")
                            ? `<button type="button" class="btn-subtle btn-sm" data-open-comm="${esc(c.work_id)}">Open Full Work</button>`
                            : ""
                        }
                      </div>
                      <div id="excerpt-${esc(c.work_id.replace(/[^a-zA-Z0-9_-]/g, "_"))}" class="hidden"></div>
                    </div>`
                  )
                  .join("")
              : `<p class="muted-meta" style="margin:0">No indexed commentaries directly linked to ${esc(book)}.</p>`
          }
        </div>
      `;

      const edBtn = $("#btn-compare-editions");
      if (edBtn) {
        edBtn.addEventListener("click", async () => {
          const out = $("#biblical-collation-out");
          out.innerHTML = `<div class="muted-meta">Collating Greek NT editions…</div>`;
          try {
            const cmp = await apiGet(`/api/bible/editions?book=${encodeURIComponent(book)}&ref=${encodeURIComponent(refStr)}`);
            const verses = cmp.verses || [];
            out.innerHTML =
              `<div class="muted-meta" style="margin-bottom:6px">Editions: <code>${esc((cmp.editions || []).join(", "))}</code> · ${cmp.variant_count || 0} word variant(s)</div>` +
              verses
                .slice(0, 12)
                .map((v) => {
                  const vlist = (v.variants || [])
                    .map((w) => `<div class="mono" style="margin-top:3px">pos ${w.position}: ${Object.entries(w.readings || {}).map(([ek, ev]) => `${esc(ek)}=<span class="greek-inline">${esc(ev)}</span>`).join(" | ")}</div>`)
                    .join("");
                  return `<div class="edition-diff-box"><strong>${esc(v.ref)}</strong> ${v.identical ? `<span class="tag-badge ok">identical</span>` : `<span class="tag-badge accent">${(v.variants || []).length} variant(s)</span>`}${vlist}</div>`;
                })
                .join("");
          } catch (err) {
            out.innerHTML = `<div class="muted-meta">${esc(err.message)}</div>`;
          }
        });
      }

      const witBtn = $("#btn-compare-witnesses");
      if (witBtn) {
        witBtn.addEventListener("click", async () => {
          const out = $("#biblical-collation-out");
          out.innerHTML = `<div class="muted-meta">Loading 2nd–5th c. manuscript witnesses…</div>`;
          try {
            const data = await apiGet(`/api/bible/witnesses?book=${encodeURIComponent(book)}&ref=${encodeURIComponent(refStr)}`);
            out.innerHTML = (data.verses || [])
              .slice(0, 6)
              .map(
                (v) => `
                <div class="edition-diff-box">
                  <strong>${esc(v.ref)}</strong>
                  ${(v.witnesses || [])
                    .slice(0, 6)
                    .map((w) => `<div style="margin-top:4px"><span class="tag-badge indigo">${esc(w.siglum)}</span> <span class="greek-inline">${esc((w.text || "").slice(0, 110))}</span></div>`)
                    .join("")}
                </div>`
              )
              .join("");
          } catch (err) {
            out.innerHTML = `<div class="muted-meta">${esc(err.message)}</div>`;
          }
        });
      }

      body.querySelectorAll("[data-comm-excerpt]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          const wid = btn.dataset.commExcerpt;
          const slot = $(`#excerpt-${wid.replace(/[^a-zA-Z0-9_-]/g, "_")}`);
          slot.classList.remove("hidden");
          slot.innerHTML = `<div class="muted-meta" style="margin-top:6px">Loading Greek commentary excerpt…</div>`;
          const activeTok = state.selectedTokenId !== null ? state.tokensById.get(state.selectedTokenId) : null;
          const qTerm = activeTok && activeTok.lemma ? activeTok.lemma : "";
          try {
            const res = await apiGet(
              `/api/bible/commentary-excerpt?book=${encodeURIComponent(book)}&work_id=${encodeURIComponent(wid)}&q=${encodeURIComponent(qTerm)}&limit=3`
            );
            const exs = res.excerpts || [];
            if (!exs.length) {
              slot.innerHTML = `<div class="muted-meta" style="margin-top:6px">No excerpt matched for this query.</div>`;
              return;
            }
            slot.innerHTML = exs
              .map((ex) => `<div class="commentary-excerpt"><div class="muted-meta">${esc(ex.citation || ex.work_id)}</div>${esc(ex.text || "")}</div>`)
              .join("");
          } catch (err) {
            slot.innerHTML = `<div class="muted-meta" style="margin-top:6px">${esc(err.message)}</div>`;
          }
        });
      });

      body.querySelectorAll("[data-open-comm]").forEach((btn) => {
        btn.addEventListener("click", () => openTarget(btn.dataset.openComm));
      });
    } else {
      // Classical / Patristic / Epigraphic / Literary Context
      const wm = ctx.work_meta;
      const related = ctx.related_works || [];
      body.innerHTML = `
        <div class="insp-card">
          <h3>Document Metadata &amp; Classical Tools</h3>
          <div class="kv-grid">
            <div class="kv-key">Document ID</div><div class="kv-val mono">${esc(doc.doc_id)}</div>
            ${ctx.period ? `<div class="kv-key">Period</div><div class="kv-val">${esc(ctx.period)}</div>` : ""}
            ${ctx.site ? `<div class="kv-key">Findspot</div><div class="kv-val">${esc(ctx.site)}</div>` : ""}
            ${wm && wm.author ? `<div class="kv-key">Author</div><div class="kv-val">${esc(wm.author)}</div>` : ""}
            ${wm && wm.tlg ? `<div class="kv-key">TLG ID</div><div class="kv-val mono">${esc(wm.tlg)}</div>` : ""}
            ${wm && wm.license ? `<div class="kv-key">License</div><div class="kv-val">${esc(wm.license)}</div>` : ""}
            ${wm && wm.source ? `<div class="kv-key">Edition Source</div><div class="kv-val">${esc(wm.source)} (${esc(wm.correction || "")})</div>` : ""}
          </div>
          <div class="badge-row" style="margin-top:10px">
            <button type="button" class="btn-subtle btn-sm" id="btn-ctx-scan">Scan Meter on Page</button>
            <button type="button" class="btn-subtle btn-sm" id="btn-ctx-scholia">Open Homer Scholia</button>
          </div>
        </div>

        ${discourseCardHtml()}

        <div class="insp-card">
          <h3>Related Greek Works (${related.length})</h3>
          ${
            related.length
              ? related
                  .map(
                    (w) => `
                    <button type="button" class="nav-item" style="margin-bottom:5px" data-open-rel="${esc(w.work_id)}">
                      <div class="nav-item-title">
                        <span>${esc(w.author || "")}</span>
                        <span class="tag-badge">${esc(w.period || w.collection)}</span>
                      </div>
                      <div class="nav-item-sub">${esc(w.title)} · <span class="mono">${esc(w.work_id)}</span></div>
                    </button>`
                  )
                  .join("")
              : `<p class="muted-meta" style="margin:0">Explore 3,844 ancient, classical, patristic, and Byzantine Greek works in the <strong>3,844 Works</strong> tab on the left.</p>`
          }
        </div>
      `;

      const scanBtn = $("#btn-ctx-scan");
      if (scanBtn) {
        scanBtn.addEventListener("click", () => {
          state.showScansion = true;
          syncReadingClasses();
          runScansion();
        });
      }
      const schBtn = $("#btn-ctx-scholia");
      if (schBtn) {
        schBtn.addEventListener("click", () => openTarget("homer-scholia"));
      }
      body.querySelectorAll("[data-open-rel]").forEach((btn) => {
        btn.addEventListener("click", () => openTarget(btn.dataset.openRel));
      });
    }

    wireDiscourseCard(doc);
  }

  // ── Document Stats & Clickable Lemma Frequency Table ─────────────────────

  function renderStatsTab(doc) {
    if (!doc) return;
    const st = doc.stats || {};
    const cCount = doc.constructions_count ?? st.constructions_count ?? 0;
    const body = $("#stats-body");
    body.innerHTML = `
      <div class="insp-card">
        <h3>Passage Lexical Profile</h3>
        <div class="kv-grid">
          <div class="kv-key">Tokens</div><div class="kv-val mono">${(st.tokens || 0).toLocaleString()}</div>
          <div class="kv-key">Unique Lemmas</div><div class="kv-val mono">${(st.unique_lemmas || 0).toLocaleString()}</div>
          <div class="kv-key">Hapax Legomena</div><div class="kv-val mono">${(st.hapax_count || 0).toLocaleString()}</div>
          <div class="kv-key">Sentences</div><div class="kv-val mono">${(st.sentences || 0).toLocaleString()}</div>
          <div class="kv-key">Constructions</div><div class="kv-val mono">${Number(cCount).toLocaleString()}</div>
        </div>
      </div>

      <div class="insp-card">
        <h3>Part-of-Speech Distribution</h3>
        ${renderMiniBars(st.pos_counts || {})}
      </div>

      <div class="insp-card">
        <h3>Lemma Frequency (Click to Highlight in Text)</h3>
        <div>
          ${(st.top_lemmas || [])
            .map(
              (item) => `
              <button type="button" class="freq-row" data-hl-folded="${esc(item.folded)}" data-hl-label="${esc(item.lemma)}">
                <span><strong class="greek-inline">${esc(item.lemma)}</strong> <span class="muted-meta">${esc(item.gloss || "")}</span></span>
                <span class="badge-row" style="margin:0"><span class="tag-badge">${esc(item.upos)}</span><span class="tag-badge indigo">${item.count}×</span></span>
              </button>`
            )
            .join("")}
        </div>
      </div>
    `;

    body.querySelectorAll("[data-hl-folded]").forEach((btn) => {
      btn.addEventListener("click", () => {
        highlightLemmaInDoc(btn.dataset.hlFolded, btn.dataset.hlLabel);
      });
    });
  }

  function highlightLemmaInDoc(folded, displayLabel) {
    state.lemmaHighlight = folded;
    $$(".tok.is-same-lemma").forEach((el) => el.classList.remove("is-same-lemma"));
    let firstEl = null;
    let count = 0;
    $$(".tok").forEach((el) => {
      if (el.dataset.lemmaFolded === folded) {
        el.classList.add("is-same-lemma");
        if (!firstEl) firstEl = el;
        count += 1;
      }
    });
    $("#lemma-filter-text").textContent = `${displayLabel} (${count}×)`;
    $("#lemma-filter-pill").classList.remove("hidden");
    if (firstEl) firstEl.scrollIntoView({ behavior: "smooth", block: "center" });
  }

  function clearLemmaHighlight() {
    state.lemmaHighlight = null;
    $$(".tok.is-same-lemma").forEach((el) => el.classList.remove("is-same-lemma"));
    $("#lemma-filter-pill").classList.add("hidden");
  }

  // ── Inline SVG Dependency / Clause Diagram & Construction Chips ──────────

  function clearConstructionHighlight() {
    state.activeConstructionKey = null;
    $$(".tok.is-construction").forEach((el) => el.classList.remove("is-construction"));
    $$(".construction-chip.active").forEach((el) => el.classList.remove("active"));
    const detail = $("#syntax-construction-detail");
    if (detail) {
      detail.classList.add("hidden");
      detail.innerHTML = "";
    }
  }

  function renderConstructionsBar(sent) {
    const bar = $("#syntax-constructions-bar");
    const detail = $("#syntax-construction-detail");
    if (!bar || !detail) return;
    const list = (sent && sent.constructions) || [];
    if (!list.length) {
      bar.classList.add("hidden");
      bar.innerHTML = "";
      detail.classList.add("hidden");
      return;
    }
    bar.innerHTML = list
      .map((c, idx) => {
        const refPart = c.smyth_ref ? ` · ${c.smyth_ref}` : (c.bdf_ref ? ` · ${c.bdf_ref}` : "");
        const key = `${sent.index}:${idx}`;
        return `<button type="button" class="construction-chip ${state.activeConstructionKey === key ? "active" : ""}" data-const-idx="${idx}">${esc(c.label || c.kind)}${esc(refPart)}</button>`;
      })
      .join("");
    bar.classList.remove("hidden");

    bar.querySelectorAll("[data-const-idx]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const idx = Number(btn.dataset.constIdx);
        const key = `${sent.index}:${idx}`;
        if (state.activeConstructionKey === key) {
          clearConstructionHighlight();
          return;
        }
        clearConstructionHighlight();
        state.activeConstructionKey = key;
        btn.classList.add("active");
        const c = list[idx];
        const indices = c.token_indices || [];
        let firstEl = null;
        for (const ti1 of indices) {
          const st = sent.tokens && sent.tokens[ti1 - 1];
          if (st && st.id != null) {
            const el = document.querySelector(`.tok[data-tid="${st.id}"]`);
            if (el) {
              el.classList.add("is-construction");
              if (!firstEl) firstEl = el;
            }
          }
        }
        if (firstEl) firstEl.scrollIntoView({ behavior: "smooth", block: "center" });
        const refs = [c.smyth_ref, c.bdf_ref].filter(Boolean).join(" · ");
        detail.innerHTML = `
          <div><strong>${esc(c.label || c.kind)}</strong>${refs ? ` <span class="tag-badge indigo">${esc(refs)}</span>` : ""}</div>
          ${c.span_text ? `<div class="greek-inline" style="margin-top:3px">${esc(c.span_text)}</div>` : ""}
          ${c.explanation ? `<div style="margin-top:3px">${esc(c.explanation)}</div>` : ""}
        `;
        detail.classList.remove("hidden");
      });
    });
  }

  function renderClientFallbackSvg(sent, activeTokId) {
    const wrap = $("#syntax-svg-wrap");
    const toks = sent.tokens;
    const colW = 84;
    const padX = 28;
    const width = Math.max(420, toks.length * colW + padX * 2);
    const maxSpan = Math.max(
      1,
      ...toks.map((t) => (t.head > 0 ? Math.abs(t.head - t.index) : 1))
    );
    const arcAreaH = Math.min(130, 38 + maxSpan * 14);
    const baselineY = arcAreaH + 14;
    const height = baselineY + 46;
    const xOf = (idx1) => padX + (idx1 - 1) * colW + colW / 2;

    let arcsSvg = "";
    for (const t of toks) {
      const xDep = xOf(t.index);
      const isFocused = t.id === activeTokId || (t.head > 0 && toks[t.head - 1] && toks[t.head - 1].id === activeTokId);
      const stroke = isFocused ? "var(--accent)" : "var(--indigo)";
      const opacity = activeTokId != null && !isFocused ? "0.42" : "0.92";

      if (t.head === 0) {
        arcsSvg += `
          <line x1="${xDep}" y1="12" x2="${xDep}" y2="${baselineY - 6}" stroke="${stroke}" stroke-width="${isFocused ? 2.2 : 1.4}" opacity="${opacity}" />
          <text x="${xDep}" y="10" text-anchor="middle" font-size="10" font-family="var(--font-mono)" fill="${stroke}">${esc(t.relation || "root")}</text>
        `;
      } else if (t.head > 0 && t.head <= toks.length) {
        const xHead = xOf(t.head);
        const span = Math.abs(t.head - t.index);
        const h = Math.min(arcAreaH - 12, 22 + span * 13);
        const midX = (xHead + xDep) / 2;
        const ctrlY = baselineY - h;
        arcsSvg += `
          <path d="M ${xHead} ${baselineY - 4} Q ${midX} ${ctrlY} ${xDep} ${baselineY - 4}" fill="none" stroke="${stroke}" stroke-width="${isFocused ? 2.2 : 1.35}" opacity="${opacity}" />
          <text x="${midX}" y="${ctrlY + h * 0.42}" text-anchor="middle" font-size="10" font-family="var(--font-mono)" fill="${stroke}" opacity="${opacity}">${esc(t.relation)}</text>
        `;
      }
    }

    let wordsSvg = "";
    for (const t of toks) {
      const x = xOf(t.index);
      const isSel = t.id === activeTokId;
      wordsSvg += `
        <g class="svg-tok" data-token-index="${t.index}" data-svg-tid="${t.id}" style="cursor:pointer">
          <text x="${x}" y="${baselineY + 16}" text-anchor="middle" font-size="14" font-family="var(--font-greek)" font-weight="${isSel ? "700" : "400"}" fill="${isSel ? "var(--accent)" : "var(--ink-primary)"}">${esc(t.text.slice(0, 11))}</text>
          <text x="${x}" y="${baselineY + 32}" text-anchor="middle" font-size="10" font-family="var(--font-mono)" fill="var(--ink-muted)">${esc(t.upos)}</text>
        </g>
      `;
    }

    wrap.innerHTML = `<svg width="${width}" height="${height}" viewBox="0 0 ${width} ${height}" role="img" aria-label="Dependency parse tree">${arcsSvg}${wordsSvg}</svg>`;
    wrap.querySelectorAll("[data-svg-tid]").forEach((g) => {
      g.addEventListener("click", () => selectToken(Number(g.dataset.svgTid), { scroll: true }));
    });
  }

  function bindDiagramTokenClicks(wrap, sent) {
    wrap.querySelectorAll("[data-token-index]").forEach((el) => {
      el.addEventListener("click", () => {
        const idx1 = Number(el.getAttribute("data-token-index"));
        const st = sent && sent.tokens && sent.tokens[idx1 - 1];
        if (st && st.id != null) {
          selectToken(Number(st.id), { scroll: true });
        }
      });
    });
  }

  let diagramRequestSeq = 0;

  async function renderSyntaxSvg(sent, activeTokId) {
    const wrap = $("#syntax-svg-wrap");
    renderConstructionsBar(sent);
    if (!sent || !sent.tokens || !sent.tokens.length) {
      wrap.innerHTML = `<div class="muted-meta">Select a word to view its sentence dependency or clause diagram.</div>`;
      return;
    }
    const constCount = (sent.constructions || []).length;
    $("#syntax-sentence-label").textContent = `Sentence ${sent.index + 1}${sent.ref ? ` (${sent.ref})` : ""} — ${sent.tokens.length} tokens${constCount ? ` · ${constCount} construction${constCount === 1 ? "" : "s"}` : ""}`;
    if (!sent.has_dependencies) {
      wrap.innerHTML = `<div class="muted-meta">No dependency arcs on this sentence yet. Enable <strong>Neural Pipeline (grc-joint-v4)</strong> in the Engine menu or open a parsed SQLite corpus for full UD parsing.</div>`;
      return;
    }

    const theme = currentTheme();
    const uncThreshold = state.showUncertainty ? 0.85 : null;
    const cacheKey = `${state.editRevision}|${sent.index}|${theme}|${uncThreshold}`;
    const mySeq = ++diagramRequestSeq;

    const mountSvg = (diag) => {
      const svgMarkup = state.diagramMode === "clause" ? diag.clause_svg : diag.dependency_svg;
      wrap.innerHTML = svgMarkup;
      bindDiagramTokenClicks(wrap, sent);
    };

    if (state.diagramCache.has(cacheKey)) {
      mountSvg(state.diagramCache.get(cacheKey));
      return;
    }

    // Immediate client fallback while server-rendered SVG loads
    renderClientFallbackSvg(sent, activeTokId);

    try {
      const diag = await apiPost("/api/diagram", {
        sentence_tokens: buildSentenceTokensForApi(sent),
        constructions: sent.constructions || [],
        mode: state.diagramMode,
        theme,
        title: sent.ref ? `${state.doc ? state.doc.title : ""} (${sent.ref})`.trim() : null,
        highlight_uncertainty_below: uncThreshold,
      });
      state.diagramCache.set(cacheKey, diag);
      if (mySeq === diagramRequestSeq) {
        if (diag.constructions && (!sent.constructions || !sent.constructions.length)) {
          sent.constructions = diag.constructions;
          renderConstructionsBar(sent);
        }
        mountSvg(diag);
      }
    } catch (_) {
      // Fallback client SVG is already rendered cleanly.
    }
  }

  // ── Metrical Scansion ────────────────────────────────────────────────────

  async function runScansion() {
    if (!state.doc) return;
    const meter = $("#scansion-meter-select").value;
    const lines = (state.doc.blocks || [])
      .map((b) => (b.tokens || []).map((t) => t.text).join(" "))
      .filter(Boolean)
      .slice(0, 20);
    const out = $("#scansion-results");
    out.innerHTML = `<div class="muted-meta">Scanning ${lines.length} line(s) as ${esc(meter)}…</div>`;
    try {
      const data = await apiPost("/api/scan", { lines, meter });
      out.innerHTML = (data.results || [])
        .map(
          (r) => `
          <div class="scansion-line-row">
            <div class="scansion-greek">${esc(r.line)}</div>
            ${
              r.error
                ? `<div class="muted-meta">${esc(r.error)}</div>`
                : `<div class="scansion-pattern">${esc(r.pattern)}${r.caesura ? ` · <span class="muted-meta">caesura: ${esc(r.caesura)}</span>` : ""}</div>
                   <div class="scansion-feet">${(r.feet || []).map((f) => `<span class="foot-chip">${esc(f.syllables.join("·"))} <span class="muted-meta">${esc(f.name)}</span></span>`).join("")}</div>`
            }
          </div>`
        )
        .join("");
    } catch (err) {
      out.innerHTML = `<div class="muted-meta">${esc(err.message)}</div>`;
    }
  }

  // ── Export & Research Bundle Downloads ───────────────────────────────────

  function downloadBlobResponse(res, fallbackName) {
    return res.blob().then((blob) => {
      const disp = res.headers.get("Content-Disposition") || "";
      const match = disp.match(/filename="([^"]+)"/);
      const fname = match ? match[1] : fallbackName;
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = fname;
      a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 1500);
      showToast(`Exported ${fname}`);
    });
  }

  async function triggerBundleExport() {
    if (!state.doc) return;
    try {
      const res = await fetch("/api/annotations/export-bundle", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          title: state.doc.title,
          doc_id: state.doc.doc_id || "passage",
          blocks: state.doc.blocks,
          sentences: state.doc.sentences,
          provenance: state.doc.provenance || {},
          reviewer: state.reviewerName || "scholar",
        }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({ error: `Bundle export failed (${res.status})` }));
        throw new Error(err.error || `Bundle export failed (${res.status})`);
      }
      await downloadBlobResponse(res, "passage.aegean-bundle.zip");
    } catch (err) {
      showToast(err.message, 4500);
    }
  }

  async function triggerExport(fmt) {
    if (!state.doc) return;
    if (fmt === "bundle") {
      await triggerBundleExport();
      return;
    }
    const activeTok = state.selectedTokenId !== null ? state.tokensById.get(state.selectedTokenId) : null;
    const sentIdx = activeTok && activeTok.sentence_index != null ? activeTok.sentence_index : null;
    try {
      const res = await fetch("/api/export", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          format: fmt,
          title: state.doc.title,
          subtitle: state.doc.subtitle || "",
          blocks: state.doc.blocks,
          sentences: state.doc.sentences,
          provenance: state.doc.provenance || {},
          translation: state.customTranslation
            ? { available: true, source: "User translation", document_text: state.customTranslation }
            : state.doc.translation || {},
          sentence_index: sentIdx,
          theme: currentTheme(),
          highlight_uncertainty_below: state.showUncertainty ? 0.85 : null,
        }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({ error: `Export failed (${res.status})` }));
        throw new Error(err.error || `Export failed (${res.status})`);
      }
      await downloadBlobResponse(res, `passage.${fmt}`);
    } catch (err) {
      showToast(err.message, 4000);
    }
  }

  // ── Tabs & Event Wiring ──────────────────────────────────────────────────

  function switchNavTab(tabId) {
    $$(".nav-tab").forEach((b) => {
      const active = b.dataset.nav === tabId;
      b.classList.toggle("active", active);
      b.setAttribute("aria-selected", String(active));
    });
    $$(".nav-pane").forEach((p) => p.classList.toggle("active", p.id === `nav-pane-${tabId}`));
    if (tabId === "works" && !$("#works-list").children.length) loadWorksPage();
    if (tabId === "library" && !cachedLibrary) loadLibrary();
  }

  function switchInspectorTab(tabId) {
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

  function bindEvents() {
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
        libStatusFilter = btn.dataset.libStatus || "all";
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
        if (linearaSearchTimer) clearTimeout(linearaSearchTimer);
        linearaSearchTimer = setTimeout(() => loadLinearASearch(), 180);
      });
      $("#la-search-input").addEventListener("keydown", (e) => {
        if (e.key === "Enter") {
          if (linearaSearchTimer) clearTimeout(linearaSearchTimer);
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
        linearaGalleryMode = btn.dataset.laGalMode || "facsimile";
        $$("[data-la-gal-mode]").forEach((b) => b.classList.toggle("active", b === btn));
        renderLinearAGallery({
          total: linearaState.total,
          page: linearaState.page,
          total_pages: linearaState.totalPages,
          imagery_installed: !!(linearaOverview && linearaOverview.imagery && linearaOverview.imagery.installed),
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
          linearaPlateMode = pm.dataset.laPlateMode || "both";
          renderLinearADetail(linearaDetail);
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
          linearaShowGlosses = !!e.target.checked;
          renderLinearADetail(linearaDetail);
        }
      });
    }
    if ($("#la-sign-search")) {
      $("#la-sign-search").addEventListener("input", () => renderLinearASigns());
    }
    $$("[data-la-sign-kind]").forEach((btn) => {
      btn.addEventListener("click", () => {
        linearaSignKind = btn.dataset.laSignKind || "all";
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
        explorerSelectedShelf = null;
        renderExplorerTraditions();
      });
    }
    if ($("#btn-exp-shelf-all-ds")) {
      $("#btn-exp-shelf-all-ds").addEventListener("click", () => {
        expDsState.shelf = explorerSelectedShelf || "all";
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
      if (state.showScansion) runScansion();
    });
    $("#btn-rescan").addEventListener("click", runScansion);
    $("#scansion-meter-select").addEventListener("change", runScansion);
    if ($("#toggle-parallels")) {
      $("#toggle-parallels").addEventListener("click", () => {
        state.showParallels = !state.showParallels;
        syncReadingClasses();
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
        if (state.showLocalMT) {
          if ($("#local-mt-input") && !$("#local-mt-input").value.trim()) fillLocalMTFromDoc();
          loadLocalMTStatus();
        }
      });
    }
    if ($("#btn-run-local-mt")) {
      $("#btn-run-local-mt").addEventListener("click", runLocalMT);
    }
    if ($("#btn-local-mt-from-doc")) {
      $("#btn-local-mt-from-doc").addEventListener("click", () => {
        fillLocalMTFromDoc();
        const inp = $("#local-mt-input");
        if (inp) inp.focus();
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
        setupStopRequested = true;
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
})();
