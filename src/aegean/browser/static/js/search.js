/* PyAegean Browser — Catalog navigator, full-text search & syntactic search */

import {
  $,
  $$,
  apiGet,
  apiPost,
  esc,
  renderEngineIndicator,
  state,
} from "./core.js";
import { selectToken } from "./inspector.js";
import { expWorksState, openLibraryExplorer } from "./library.js";
import { clearConstructionHighlight, openTarget } from "./reading.js";

// ── Left Navigator Rendering ─────────────────────────────────────────────

export function renderCatalog(cat) {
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

export function renderCorporaList(filterText) {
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

export async function loadWorksPage() {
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

export async function loadEmbedStatus() {
  try {
    const info = await apiGet("/api/embed/status");
    state.embedStatus = info;
    updateSearchEmbedHint();
  } catch (_) {
    state.embedStatus = null;
  }
}

export function updateSearchEmbedHint() {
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

export async function runSearch(e) {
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

export function switchSearchMode(mode) {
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

export async function runSyntaxSearch(e) {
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
