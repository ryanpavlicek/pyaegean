/* PyAegean Browser — Document loader, reading canvas, SVG syntax diagrams & exports */

import {
  $,
  $$,
  apiGet,
  apiPost,
  currentTheme,
  esc,
  renderEngineIndicator,
  safeHref,
  showToast,
  state,
  syncReadingClasses,
} from "./core.js";
import { renderContextTab, renderStatsTab, selectToken } from "./inspector.js";
import { closeAllPopovers, closeLibraryExplorer } from "./library.js";
import { closeLinearAStudio, openLinearAStudio } from "./lineara.js";

// ── Document Loading & Reading Canvas Rendering ──────────────────────────

let openAbort = null;

export async function openTarget(target, opts = {}) {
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

export async function reloadCurrentDocument() {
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

export function renderDocument(doc) {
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

export function refreshTokenDom(tok) {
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

export function buildSentenceTokensForApi(sent) {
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

export function getDependentIds(tokId) {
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

// ── Inline SVG Dependency / Clause Diagram & Construction Chips ──────────

export function clearConstructionHighlight() {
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

export async function renderSyntaxSvg(sent, activeTokId) {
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

export async function runScansion() {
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

export async function triggerBundleExport() {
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

export async function triggerExport(fmt) {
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
