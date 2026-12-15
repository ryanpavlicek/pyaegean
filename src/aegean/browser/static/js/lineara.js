/* PyAegean Browser — Native Linear A Archive Studio */

import {
  $,
  $$,
  apiGet,
  apiPost,
  esc,
  showToast,
  state,
  ui,
} from "./core.js";
import { closeAllPopovers, closeLibraryExplorer, renderLibraryAll, syncExplorerCollectionsFromLibrary } from "./library.js";

// ── Native Linear A Archive Studio ───────────────────────────────────────
let linearaTab = "manuscripts";
let linearaSigns = null;
let linearaFontLoaded = false;
let linearaSelectedId = "HT13";
let linearaFetchingAsset = null;
export const linearaState = {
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

export function openLinearALightbox(src, caption, isPhoto) {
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

export function closeLinearALightbox() {
  const lb = $("#la-lightbox");
  if (lb) lb.classList.add("hidden");
}

export function closeLinearAStudio() {
  closeLinearALightbox();
  ui.linearaOpen = false;
  const el = $("#lineara-studio");
  if (el) el.classList.add("hidden");
  const btn = $("#btn-lineara-archive");
  if (btn) {
    btn.classList.remove("active");
    btn.setAttribute("aria-expanded", "false");
  }
}

export async function openLinearAStudio(initialId = null, tabId = null) {
  closeLibraryExplorer();
  closeAllPopovers();
  ui.linearaOpen = true;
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

export function toggleLinearAStudio() {
  if (ui.linearaOpen) {
    closeLinearAStudio();
  } else {
    openLinearAStudio();
  }
}

export function switchLinearATab(tabId, opts = {}) {
  linearaTab = tabId || "manuscripts";
  $$(".la-tab").forEach((b) => {
    const active = b.dataset.laTab === linearaTab;
    b.classList.toggle("active", active);
    b.setAttribute("aria-selected", active ? "true" : "false");
  });
  $$(".la-pane").forEach((p) => {
    p.classList.toggle("active", p.id === `la-pane-${linearaTab}`);
  });
  if (!opts.skipFetch && ui.linearaOpen) {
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
  if (!ui.linearaOverview) return;
  const ov = ui.linearaOverview;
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
    ui.linearaOverview = data;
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

export async function fetchLinearAAsset(datasetId) {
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
      ui.cachedLibrary = out.library;
      if (ui.explorerData) {
        ui.explorerData.library = out.library;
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

export async function loadLinearASearch(opts = {}) {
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
        (!ui.linearaDetail || !linearaState.items.some((x) => x.id === linearaSelectedId))
      ) {
        if (!ui.linearaDetail || linearaState.query) {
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

export function renderLinearAGallery(data) {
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
      const showF = (ui.linearaGalleryMode === "facsimile" || ui.linearaGalleryMode === "both") && it.facsimile_url && it.facsimile_available;
      const showP = (ui.linearaGalleryMode === "photograph" || ui.linearaGalleryMode === "both") && it.photograph_url && it.photograph_available;
      let media = "";
      const mediaCls = ui.linearaGalleryMode === "photograph" ? " is-photo" : ui.linearaGalleryMode === "both" ? " is-both" : "";
      if (showF || showP) {
        media = `<div class="la-gal-media${mediaCls}">
          ${showF ? `<img src="${esc(it.facsimile_url)}" alt="${esc(it.id)} facsimile" loading="lazy" />` : ""}
          ${showP ? `<img src="${esc(it.photograph_url)}" alt="${esc(it.id)} photograph" loading="lazy" />` : ""}
        </div>`;
      } else {
        media = `<div class="la-gal-media is-photo"><span class="muted-meta" style="font-size:0.74rem;text-align:center">${data.imagery_installed ? "No " + esc(ui.linearaGalleryMode) : "Download imagery"}</span></div>`;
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

export async function loadLinearADetail(id) {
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
    ui.linearaDetail = d;
    renderLinearADetail(d);
  } catch (err) {
    if (pane) {
      pane.innerHTML = `<div class="empty-state"><p><strong>${esc(err.message)}</strong></p></div>`;
    }
  }
}

export function renderLinearADetail(d) {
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
      ${modes.map((m) => `<button type="button" class="lib-pill${ui.linearaPlateMode === m.id ? " active" : ""}" data-la-plate-mode="${m.id}">${esc(m.label)}</button>`).join("")}
    </div>`;
    let bodyHtml = "";
    if (!img.installed) {
      bodyHtml = `<div class="la-install-callout">
        <span>This tablet has ${img.facsimiles.length} facsimile and ${img.photographs.length} photograph plate(s) available in the <code>linearaworkbench</code> imagery archive (~118 MB).</span>
        <button type="button" class="btn-primary btn-sm" data-la-download="lineara-images">Download Imagery</button>
      </div>`;
    } else if (ui.linearaPlateMode !== "off") {
      const cards = [];
      if (ui.linearaPlateMode === "both" || ui.linearaPlateMode === "facsimile") {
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
      if (ui.linearaPlateMode === "both" || ui.linearaPlateMode === "photograph") {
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
        : `<div class="muted-meta" style="font-size:0.82rem">No ${esc(ui.linearaPlateMode)} plate bundled for ${esc(d.id)}.</div>`;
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
      ? `<label class="exp-check-pill"><input type="checkbox" id="la-toggle-glosses"${ui.linearaShowGlosses ? " checked" : ""} /><span>Editorial glosses</span></label>`
      : "";
    const linesHtml = (d.lines || [])
      .map((ln) => {
        const toks = (ln.tokens || [])
          .map((t) => {
            const cls = `la-tok kind-${t.kind || "word"}`;
            const isLacuna = /^\u{1076B}+$/u.test(t.value || "");
            const clickable = t.kind !== "separator" && !isLacuna;
            const glossSpan = ui.linearaShowGlosses && t.gloss && !isLacuna ? `<span class="la-tok-gloss">${esc(t.gloss)}</span>` : "";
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

export function renderLinearASigns() {
  const grid = $("#la-signs-grid");
  const meta = $("#la-signs-meta");
  if (!grid || !linearaSigns) return;
  const q = ($("#la-sign-search") ? $("#la-sign-search").value : "").trim().toLowerCase();
  const filtered = linearaSigns.filter((s) => {
    if (ui.linearaSignKind === "shared" && !s.shared_with_linear_b) return false;
    if (ui.linearaSignKind === "la_only" && !s.linear_a_only) return false;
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

export function filterLinearABySign(signLabel) {
  linearaState.sign = signLabel || "";
  linearaState.page = 1;
  switchLinearATab("manuscripts", { skipFetch: true });
  loadLinearASearch();
}

export function looksLikeLinearAQuery(raw) {
  const q = (raw || "").trim();
  if (!q) return false;
  if (/^(?:lineara|linear_a|linear-a|linear a|la)(?::|$)/i.test(q)) return true;
  if (q.includes(":")) return false;
  if (/^(?:ogc|tlg|pg\d|pl\d|catena)/i.test(q)) return false;
  return /^[A-Z]{2,4}\s*(?:(?:Wa|Wb|Wc|Wd|We|Wf|Wg|Wy|Za|Zb|Zc|Zd|Ze|Zf|Zg)\s*)?(?:[<(?\[]*\d|\?)/.test(q);
}
