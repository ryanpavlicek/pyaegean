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
    showPosColors: false,
    showUncertainty: false,
    showSyntax: false,
    showScansion: false,
    showParallels: false,
    showRestore: false,
    diagramMode: "arcs",
    searchMode: "fts",
    retrievalMode: "lexical",
    embedStatus: null,
    restoreStatus: null,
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
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.add("hidden"), ms);
  }

  async function apiGet(url) {
    const res = await fetch(url, { headers: { Accept: "application/json" } });
    const data = await res.json().catch(() => ({ error: `HTTP ${res.status}` }));
    if (!res.ok) throw new Error(data.error || `Request failed (${res.status})`);
    return data;
  }

  async function apiPost(url, body) {
    const res = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "application/json" },
      body: JSON.stringify(body),
    });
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
    sheet.classList.toggle("pos-colors-on", state.showPosColors);
    sheet.classList.toggle("uncertainty-on", state.showUncertainty);
    $("#toggle-interlinear").classList.toggle("active", state.showInterlinear);
    $("#toggle-translation").classList.toggle("active", state.showTranslation);
    $("#toggle-pos-colors").classList.toggle("active", state.showPosColors);
    const uncBtn = $("#toggle-uncertainty");
    if (uncBtn) uncBtn.classList.toggle("active", state.showUncertainty);
    $("#toggle-syntax").classList.toggle("active", state.showSyntax);
    $("#toggle-scansion").classList.toggle("active", state.showScansion);
    const parBtn = $("#toggle-parallels");
    if (parBtn) parBtn.classList.toggle("active", state.showParallels);
    const resBtn = $("#toggle-restore");
    if (resBtn) resBtn.classList.toggle("active", state.showRestore);
    $("#pos-legend").classList.toggle("hidden", !state.showPosColors);
    $("#syntax-drawer").classList.toggle("hidden", !state.showSyntax);
    $("#scansion-drawer").classList.toggle("hidden", !state.showScansion);
    const parDrawer = $("#parallels-drawer");
    if (parDrawer) parDrawer.classList.toggle("hidden", !state.showParallels);
    const resDrawer = $("#restore-drawer");
    if (resDrawer) resDrawer.classList.toggle("hidden", !state.showRestore);
    renderCalibrationBanner();
    renderTranslationVisibility();
  }

  function renderTranslationVisibility() {
    const banner = $("#translation-banner");
    const doc = state.doc;
    if (!doc) return;
    const custom = state.customTranslation;
    const tr = doc.translation || {};
    const hasVerseTrans = doc.blocks.some((b) => b.translation);
    $$(".verse-translation").forEach((el) => {
      el.classList.toggle("hidden", !state.showTranslation);
    });

    if (!state.showTranslation) {
      banner.classList.add("hidden");
      return;
    }

    if (custom) {
      banner.innerHTML = `<div class="translation-banner-label">Custom Parallel Translation</div><p class="translation-banner-text">${esc(custom).replace(/\n/g, "<br/>")}</p>`;
      banner.classList.remove("hidden");
    } else if (tr.available && tr.document_text && !hasVerseTrans) {
      banner.innerHTML = `<div class="translation-banner-label">Parallel Translation · ${esc(tr.source)} (${esc(tr.license)})</div><p class="translation-banner-text">${esc(tr.document_text).replace(/\n/g, "<br/>")}</p>`;
      banner.classList.remove("hidden");
    } else {
      banner.classList.add("hidden");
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
    $("#corpora-count").textContent = `${list.length} Greek corpora`;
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
    wrap.querySelectorAll("[data-corpus]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const cid = btn.dataset.corpus;
        if (cid === "nt") openTarget("John 1:1-18");
        else if (cid === "lxx") openTarget("Gen 1:1-5");
        else openTarget(cid, { doc: 0 });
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
        .map(
          (w) => `
          <button class="nav-item" type="button" data-work="${esc(w.work_id)}">
            <div class="nav-item-title">
              <span>${esc(w.author || "Unknown")}</span>
              <span class="tag-badge">${esc(w.period || w.collection)}</span>
            </div>
            <div class="nav-item-sub">${esc(w.title)} · <span class="mono">${esc(w.work_id)}</span> (${Number(w.tokens || 0).toLocaleString()} tok)</div>
          </button>`
        )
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
    try {
      const offlineFlag = state.offline ? "1" : "0";
      const data = await apiGet(
        `/api/search?q=${encodeURIComponent(q)}&target=${encodeURIComponent(target)}&mode=${encodeURIComponent(mode)}&limit=35&offline=${offlineFlag}`
      );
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
            <span>${esc(it.category)}</span>
            ${it.size_display ? `<span>· ${esc(it.size_display)}</span>` : ""}
            ${it.license ? `<span>· ${esc(it.license)}</span>` : ""}
          </div>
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
      btn.addEventListener("click", () => openTarget(spec));
    });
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

  // ── Document Loading & Reading Canvas Rendering ──────────────────────────

  async function openTarget(target, opts = {}) {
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
      const data = await apiGet(`/api/open?${qs}`);
      renderDocument(data);
    } catch (err) {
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

    // Render blocks & interactive word tokens
    const canvas = $("#text-canvas");
    canvas.innerHTML = "";
    const frag = document.createDocumentFragment();

    for (const blk of doc.blocks || []) {
      const section = document.createElement("section");
      section.className = "verse-block";

      if (blk.ref) {
        const hdr = document.createElement("div");
        hdr.className = "verse-header";
        hdr.innerHTML = `<span class="verse-ref">${esc(blk.ref)}</span>${
          blk.mt_ref ? `<span class="tag-badge indigo">${esc(blk.mt_ref)}</span>` : ""
        }`;
        section.appendChild(hdr);
      }

      const flow = document.createElement("div");
      flow.className = "token-flow";
      for (const tok of blk.tokens || []) {
        state.tokensById.set(tok.id, tok);
        state.orderedTokenIds.push(tok.id);

        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "tok";
        if (tok.uncertainty_flagged) btn.classList.add("is-uncertain");
        if (tok.edited) btn.classList.add("is-edited");
        btn.dataset.tid = String(tok.id);
        btn.dataset.upos = tok.upos || "";
        btn.dataset.lemmaFolded = tok.lemma_folded || "";

        const surf = document.createElement("span");
        surf.className = "tok-surface";
        surf.textContent = tok.text;
        btn.appendChild(surf);

        const il = document.createElement("span");
        il.className = "tok-interlinear";
        il.innerHTML = `
          <span class="tok-lemma">${esc(tok.lemma || "")}</span>
          <span class="tok-meta-mini">${esc(tok.upos || "")}${tok.strongs ? ` · ${esc(tok.strongs)}` : ""}</span>
          ${tok.gloss ? `<span class="tok-gloss">${esc(tok.gloss)}</span>` : ""}
        `;
        btn.appendChild(il);

        btn.addEventListener("mouseenter", (ev) => onTokenHover(tok.id, ev));
        btn.addEventListener("mousemove", (ev) => moveTooltip(ev));
        btn.addEventListener("mouseleave", () => clearTokenHover());
        btn.addEventListener("click", () => selectToken(tok.id));

        flow.appendChild(btn);
      }
      section.appendChild(flow);

      if (blk.translation) {
        const trP = document.createElement("p");
        trP.className = "verse-translation";
        trP.textContent = blk.translation;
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
      selectToken(state.orderedTokenIds[0], { scroll: false });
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
      il.innerHTML = `
        <span class="tok-lemma">${esc(tok.lemma || "")}</span>
        <span class="tok-meta-mini">${esc(tok.upos || "")}${tok.strongs ? ` · ${esc(tok.strongs)}` : ""}</span>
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

    // Show crisp hover micro-tooltip
    const tt = $("#word-tooltip");
    const relStr = tok.relation ? ` · ${tok.relation}` : "";
    const strStr = tok.strongs ? ` · ${tok.strongs}` : "";
    const calLine = formatCalibratedSummary(tok);
    tt.innerHTML = `
      <div class="tt-head">${esc(tok.text)} → ${esc(tok.lemma || tok.text)}</div>
      <div class="tt-sub">${esc(tok.upos || "")}${esc(relStr)}${esc(strStr)}${tok.gloss ? ` — “${esc(tok.gloss)}”` : ""}</div>
      ${calLine ? `<div class="tt-sub mono">Cal: ${esc(calLine)}</div>` : ""}
      ${tok.scholar_note ? `<div class="tt-sub">Note: ${esc(tok.scholar_note.slice(0, 72))}</div>` : ""}
    `;
    tt.classList.remove("hidden");
    moveTooltip(ev);
  }

  function moveTooltip(ev) {
    const tt = $("#word-tooltip");
    if (tt.classList.contains("hidden")) return;
    const pad = 14;
    const w = tt.offsetWidth || 220;
    const h = tt.offsetHeight || 54;
    let x = ev.clientX + pad;
    let y = ev.clientY + pad;
    if (x + w > window.innerWidth - 10) x = ev.clientX - w - pad;
    if (y + h > window.innerHeight - 10) y = ev.clientY - h - pad;
    tt.style.left = `${Math.max(8, x)}px`;
    tt.style.top = `${Math.max(8, y)}px`;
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

    const tokIdxStr = tok.sentence_token_index != null ? String(tok.sentence_token_index) : "";
    const cacheKey = `${state.editRevision}|${tok.text}|${tok.lemma}|${tok.upos}|${tok.feats}|${tok.strongs}|${tokIdxStr}|${sent ? sent.text : ""}`;
    if (state.wordCache.has(cacheKey)) {
      const detail = state.wordCache.get(cacheKey);
      renderGrammarTab(tok, detail, sent);
      renderLexiconTab(tok, detail);
      return;
    }

    $("#insp-pane-lexicon").innerHTML = `<div class="empty-state"><p class="muted-meta">Looking up lexica &amp; Strong's for <span class="greek-inline">${esc(tok.lemma || tok.text)}</span>…</p></div>`;

    const sentTokensPayload = sent ? buildSentenceTokensForApi(sent) : null;
    const wordReqBody = {
      surface: tok.text,
      lemma: tok.lemma || "",
      upos: tok.upos || "",
      xpos: tok.xpos || "",
      feats: tok.feats || "",
      robinson: tok.robinson || "",
      strongs: tok.strongs || "",
      sentence: sent ? sent.text : "",
      sentence_tokens: sentTokensPayload,
      token_index: tok.sentence_token_index != null ? tok.sentence_token_index + 1 : null,
      sentence_token_index: tok.sentence_token_index != null ? tok.sentence_token_index : null,
      book: (state.doc && state.doc.context && state.doc.context.book) || "",
      include_study: false,
    };
    try {
      const detail = await apiPost("/api/word", wordReqBody);
      state.wordCache.set(cacheKey, detail);
      if (state.selectedTokenId === tokId) {
        renderGrammarTab(tok, detail, sent);
        renderLexiconTab(tok, detail);
      }
    } catch (err) {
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
          ${tok.strongs ? `<span class="tag-badge indigo">${esc(tok.strongs)}</span>` : ""}
          ${tok.relation ? `<span class="tag-badge">${esc(tok.relation)}</span>` : ""}
          ${tok.lemma_source ? `<span class="tag-badge">${esc(tok.lemma_source)}</span>` : ""}
          ${tok.edited ? `<span class="tag-badge ok">edited${tok.reviewer ? ` · ${esc(tok.reviewer)}` : ""}</span>` : ""}
          ${tok.uncertainty_flagged ? `<span class="tag-badge ochre">uncertain</span>` : ""}
          ${confPos ? `<span class="tag-badge ok">${esc(confPos)}</span>` : ""}
          ${confLem ? `<span class="tag-badge ok">${esc(confLem)}</span>` : ""}
        </div>
        ${tok.scholar_note ? `<div class="scholar-note-box"><strong>Scholar Note:</strong> ${esc(tok.scholar_note)}${tok.reviewed_at ? `<div class="muted-meta">${esc(tok.reviewer || "scholar")} · ${esc(tok.reviewed_at)}</div>` : ""}</div>` : ""}
        <div style="margin-top:8px">
          <button type="button" class="btn-subtle btn-sm" id="btn-highlight-lemma">Highlight all occurrences</button>
          <button type="button" class="btn-subtle btn-sm" id="btn-jump-lexicon">Open Dictionary →</button>
        </div>
      </div>

      ${renderConfidenceMetersCard(tok)}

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

      <div class="insp-card">
        <h3>Grammatical Tagging &amp; Morphology</h3>
        <div class="kv-grid">
          <div class="kv-key">UPOS</div><div class="kv-val mono">${esc(tok.upos || "—")}</div>
          ${tok.xpos ? `<div class="kv-key">AGDT XPOS</div><div class="kv-val mono">${esc(tok.xpos)}</div>` : ""}
          ${tok.robinson ? `<div class="kv-key">Robinson</div><div class="kv-val mono">${esc(tok.robinson)}</div>` : ""}
          ${tok.feats ? `<div class="kv-key">UD Feats</div><div class="kv-val mono">${esc(tok.feats)}</div>` : ""}
          ${morphItems.map(([k, v]) => `<div class="kv-key">${esc(k)}</div><div class="kv-val">${esc(v)}</div>`).join("")}
        </div>
      </div>

      <div class="insp-card">
        <h3>Syntactic Parsing</h3>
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
        <h3>Phonology, Syllables &amp; Accentuation</h3>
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
          ? `<div class="insp-card">
              <h3>Pipeline Decision Trace</h3>
              <div class="kv-grid">
                <div class="kv-key">Lemma Route</div><div class="kv-val mono">${esc(detail.explanation.lemma_source || "—")}</div>
                <div class="kv-key">Review Flag</div><div class="kv-val">${detail.explanation.needs_review ? "Needs review" : "Verified / standard"}</div>
                ${detail.explanation.note ? `<div class="kv-key">Note</div><div class="kv-val">${esc(detail.explanation.note)}</div>` : ""}
              </div>
            </div>`
          : ""
      }`
          : ""
      }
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

    pane.innerHTML = `
      <div class="word-hero">
        <div class="word-hero-top">
          <span class="word-hero-surface">${esc(detail.lemma || tok.lemma || tok.text)}</span>
          ${st ? `<span class="tag-badge indigo">${esc(st.strongs)}</span>` : ""}
        </div>
        ${st && st.translit ? `<div class="muted-meta">${esc(st.translit)} · ${esc(st.morph || "")} · ${esc(st.source || "")}</div>` : ""}
        ${st && st.gloss ? `<div class="word-hero-gloss">${esc(st.gloss)}</div>` : ""}
      </div>

      ${renderValencyCard(detail.valency_context)}

      ${
        st
          ? `<div class="insp-card">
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
          : `<div class="insp-card"><h3>Strong's Lexicon</h3><p class="muted-meta" style="margin:0">No Strong's entry matched this lemma. Activate LSJ or Extended Strong's below for broader classical &amp; patristic coverage.</p></div>`
      }

      <div class="insp-card">
        <h3>Hosted Greek Dictionaries</h3>
        ${renderHostedDictionariesHtml(detail)}
        <div class="badge-row">
          <button type="button" class="link-chip" data-activate-lex="strongs">Extended Strong's (11k)</button>
          ${(detail.available_lexica || [])
            .filter((l) => l.hosted)
            .map(
              (l) => `<button type="button" class="link-chip" data-activate-lex="${esc(l.id)}">${activeSet.has(l.id) ? "✓ " : "+ "}${esc(l.id)} (${esc(l.scope)})</button>`
            )
            .join("")}
        </div>
      </div>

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
          const d = await apiGet(`/api/word?surface=${encodeURIComponent(w || sid)}&strongs=${encodeURIComponent(sid)}&include_study=0`);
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
          state.wordCache.clear();
          showToast(`Activated ${lid} dictionary!`);
          if (state.selectedTokenId !== null) await selectToken(state.selectedTokenId);
        } catch (err) {
          showToast(`Lexicon error: ${err.message}`, 5000);
          btn.disabled = false;
          btn.textContent = `+ ${lid}`;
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

    // Collapse toggles
    $("#btn-toggle-sidebar").addEventListener("click", () => $("#workspace").classList.toggle("sidebar-collapsed"));
    $("#btn-toggle-inspector").addEventListener("click", () => $("#workspace").classList.toggle("inspector-collapsed"));
    $("#btn-theme").addEventListener("click", toggleTheme);

    // Quick jump bar
    $("#quick-jump-form").addEventListener("submit", (e) => {
      e.preventDefault();
      const val = $("#quick-jump-input").value.trim();
      if (val) openTarget(val, { doc: 0 });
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
    $("#btn-clear-lemma-filter").addEventListener("click", clearLemmaHighlight);

    $("#btn-font-dec").addEventListener("click", () => {
      state.greekFontRem = Math.max(1.05, state.greekFontRem - 0.12);
      applyFontSize();
    });
    $("#btn-font-inc").addEventListener("click", () => {
      state.greekFontRem = Math.min(2.1, state.greekFontRem + 0.12);
      applyFontSize();
    });

    // Engine & Export popovers
    $("#btn-engine").addEventListener("click", () => $("#engine-popover").classList.toggle("hidden"));
    $("#btn-close-engine").addEventListener("click", () => $("#engine-popover").classList.add("hidden"));

    $("#btn-export").addEventListener("click", () => $("#export-menu").classList.toggle("hidden"));
    $$("[data-export]").forEach((btn) => {
      btn.addEventListener("click", () => {
        $("#export-menu").classList.add("hidden");
        triggerExport(btn.dataset.export);
      });
    });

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

    // Keyboard shortcuts (non-intrusive when typing in inputs/textareas)
    document.addEventListener("keydown", (e) => {
      const tag = (document.activeElement && document.activeElement.tagName) || "";
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") {
        if (e.key === "Escape") document.activeElement.blur();
        return;
      }
      if (e.key === "Escape") {
        $("#engine-popover").classList.add("hidden");
        $("#export-menu").classList.add("hidden");
        $("#sandbox-modal").classList.add("hidden");
        $("#trans-modal").classList.add("hidden");
        if ($("#save-sqlite-modal")) $("#save-sqlite-modal").classList.add("hidden");
      } else if (e.key === "i") {
        state.showInterlinear = !state.showInterlinear;
        syncReadingClasses();
      } else if (e.key === "t") {
        state.showTranslation = !state.showTranslation;
        syncReadingClasses();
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

  document.addEventListener("DOMContentLoaded", init);
})();
