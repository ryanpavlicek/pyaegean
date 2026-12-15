/* PyAegean Browser — Parallels, lacuna restoration & local AI draft SSE drawer */

import {
  $,
  apiGet,
  apiPost,
  esc,
  state,
  syncReadingClasses,
} from "./core.js";
import { openTarget } from "./reading.js";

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

export function activePassageForParallels() {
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

export async function runParallels() {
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

export async function loadRestoreStatus() {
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
  const ctx = doc.context || {};
  const testament = String(ctx.testament || "").toLowerCase();
  if (testament === "nt") return "koine_nt";
  if (testament === "lxx" || testament === "ot") return "lxx_koine";
  const meta = doc.meta || {};
  const haystack = [
    meta.corpus,
    doc.corpus,
    doc.target,
    doc.doc_id,
    doc.subtitle,
    doc.title,
  ]
    .filter(Boolean)
    .join(" ")
    .toLowerCase();
  if (haystack.includes("new testament") || /\b(?:gnt|nestle1904|sblgnt|srgnt|byz)\b/.test(haystack) || haystack.includes("gospel")) return "koine_nt";
  if (haystack.includes("septuagint") || /\blxx\b/.test(haystack) || haystack.includes("swete")) return "lxx_koine";
  if (haystack.includes("patristic") || haystack.includes("apostolic") || haystack.includes("chrysostom") || haystack.includes("patrologia") || haystack.includes("eusebius") || haystack.includes("origen") || haystack.includes("cyril")) return "patristic";
  if (haystack.includes("papy") || haystack.includes("ddbdp") || haystack.includes("epig") || haystack.includes("isicily") || haystack.includes("inscription")) return "documentary";
  if (haystack.includes("hippocrat") || haystack.includes("galen") || haystack.includes("euclid") || haystack.includes("aretae") || haystack.includes("prognost") || haystack.includes("aphorism")) return "technical";
  if (haystack.includes("iliad") || haystack.includes("odyssey") || haystack.includes("hesiod") || haystack.includes("homer") || haystack.includes("hymn")) return "epic_verse";
  if (haystack.includes("sophocl") || haystack.includes("euripid") || haystack.includes("aeschyl") || haystack.includes("aristoph") || haystack.includes("oedipus") || haystack.includes("antigone") || haystack.includes("bacchae") || haystack.includes("medea")) return "drama";
  if (haystack.includes("plato") || haystack.includes("aristotle") || haystack.includes("lysias") || haystack.includes("demosthen") || haystack.includes("republic") || haystack.includes("crito") || haystack.includes("philo") || haystack.includes("sextus")) return "philosophy_oratory";
  if (haystack.includes("thucydid") || haystack.includes("herodot") || haystack.includes("xenophon") || haystack.includes("polybi") || haystack.includes("josephus")) return "history_prose";
  return "classical";
}

function selectedReadingSheetText() {
  if (typeof window === "undefined" || typeof window.getSelection !== "function") return "";
  const sel = window.getSelection();
  if (!sel || sel.isCollapsed) return "";
  const txt = String(sel.toString() || "").trim();
  if (!txt) return "";
  const sheet = $("#reading-sheet");
  if (sheet && sel.anchorNode && !sheet.contains(sel.anchorNode)) return "";
  return txt;
}

export function fillLocalMTFromDoc() {
  const inp = $("#local-mt-input");
  const regSel = $("#local-mt-register");
  const meta = $("#local-mt-meta");
  const selected = selectedReadingSheetText();
  if (selected) {
    if (inp) inp.value = selected;
    if (regSel && state.doc) regSel.value = inferLocalMTRegister(state.doc);
    if (meta) meta.textContent = "Loaded highlighted passage from the reading sheet.";
    return;
  }
  const { text } = activePassageForParallels();
  if (inp && text) inp.value = text;
  if (regSel && state.doc) regSel.value = inferLocalMTRegister(state.doc);
}

export function setLocalMTSetupVisible(open, userInitiated = false) {
  state.localMTSetupOpen = Boolean(open);
  if (userInitiated) state.localMTSetupUserToggled = true;
  const card = $("#local-mt-setup-card");
  const btn = $("#btn-local-mt-setup-toggle");
  if (card) card.classList.toggle("hidden", !state.localMTSetupOpen);
  if (btn) {
    btn.setAttribute("aria-expanded", state.localMTSetupOpen ? "true" : "false");
    btn.textContent = state.localMTSetupOpen ? "Hide Setup Guide" : "Setup Guide";
  }
}

export function syncLocalMTControls() {
  const modeWrap = $("#local-mt-mode-group");
  if (modeWrap && typeof modeWrap.querySelectorAll === "function") {
    modeWrap.querySelectorAll("[data-notes]").forEach((btn) => {
      const want = btn.getAttribute("data-notes") === "1";
      const active = want === Boolean(state.localMTIncludeNotes);
      btn.classList.toggle("active", active);
      btn.setAttribute("aria-checked", active ? "true" : "false");
    });
  }
  const styleWrap = $("#local-mt-style-group");
  if (styleWrap && typeof styleWrap.querySelectorAll === "function") {
    styleWrap.querySelectorAll("[data-style]").forEach((btn) => {
      const val = btn.getAttribute("data-style") || "modern";
      const active = val === (state.localMTStyle || "modern");
      btn.classList.toggle("active", active);
      btn.setAttribute("aria-checked", active ? "true" : "false");
    });
  }
  const runBtn = $("#btn-run-local-mt");
  if (runBtn && !runBtn.disabled) {
    runBtn.textContent = state.localMTIncludeNotes ? "Translate + Notes" : "Translate";
  }
  syncLocalMTTierUI();
}

export function setLocalMTQuant(quant) {
  state.localMTQuant = quant === "Q4_K_M" ? "Q4_K_M" : "Q5_K_M";
  syncLocalMTTierUI();
}

function syncLocalMTTierUI() {
  const quant = state.localMTQuant || "Q5_K_M";
  const sizeLabel = quant === "Q4_K_M" ? "6.9 GB" : "8.0 GB";
  const setupCard = $("#local-mt-setup-card");
  if (setupCard && typeof setupCard.querySelectorAll === "function") {
    setupCard.querySelectorAll(".local-mt-tier-card").forEach((card) => {
      const active = card.getAttribute("data-quant") === quant;
      card.classList.toggle("active", active);
      card.setAttribute("aria-checked", active ? "true" : "false");
    });
  }
  const cliCmd = $("#local-mt-cli-cmd");
  if (cliCmd) {
    cliCmd.textContent = `aegean ai local-setup --download --ollama --quant ${quant}`;
  }
  const info = state.localMTStatus || {};
  const models = Array.isArray(info.models) ? info.models : [];
  const spec = models.find((m) => m.quant === quant) || null;
  const cached = Boolean(spec && spec.cached);
  const dl = info.download || {};
  const busy = dl.status === "downloading" || dl.status === "registering";
  const dlBtn = $("#btn-local-mt-download");
  const regBtn = $("#btn-local-mt-register-ollama");
  if (dlBtn) {
    dlBtn.disabled = busy;
    if (busy) {
      dlBtn.textContent = dl.status === "registering" ? "Setting Up in Ollama…" : "Downloading…";
    } else if (cached) {
      dlBtn.textContent = `Downloaded (${sizeLabel}) ✓`;
    } else {
      dlBtn.textContent = `Download Translator (${sizeLabel})`;
    }
  }
  if (regBtn) {
    const showReg = cached && Boolean(info.ollama_cli_found) && !busy;
    regBtn.classList.toggle("hidden", !showReg);
  }
}

export function openLocalMTDrawer(prefill = false) {
  state.showLocalMT = true;
  syncReadingClasses();
  syncLocalMTControls();
  if (prefill) fillLocalMTFromDoc();
  loadLocalMTStatus();
  const inp = $("#local-mt-input");
  if (inp) inp.focus();
}

export function cancelLocalMT() {
  if (state.localMTAbortController) {
    try {
      state.localMTAbortController.abort();
    } catch (_) {}
    state.localMTAbortController = null;
  }
}

function stopDownloadPolling() {
  if (state.localMTDlPollTimer) {
    try {
      clearInterval(state.localMTDlPollTimer);
    } catch (_) {}
    state.localMTDlPollTimer = null;
  }
}

function renderDownloadProgress(dl) {
  const txt = $("#local-mt-dl-status-text");
  const barWrap = $("#local-mt-dl-bar-wrap");
  const barFill = $("#local-mt-dl-bar-fill");
  if (!dl || !dl.status || dl.status === "idle") {
    if (barWrap) barWrap.classList.add("hidden");
    return;
  }
  const pct = Math.max(0, Math.min(100, Number(dl.percent || 0)));
  const doneGb = (Number(dl.bytes_done || 0) / 1073741824).toFixed(2);
  const totGb = (Number(dl.bytes_total || 0) / 1073741824).toFixed(2);
  if (dl.status === "downloading") {
    if (barWrap) barWrap.classList.remove("hidden");
    if (barFill) barFill.style.width = `${pct.toFixed(1)}%`;
    if (txt) txt.textContent = `Downloading ${doneGb} / ${totGb} GB (${pct.toFixed(0)}%)…`;
  } else if (dl.status === "registering") {
    if (barWrap) barWrap.classList.remove("hidden");
    if (barFill) barFill.style.width = "100%";
    if (txt) txt.textContent = "Download complete · setting up in Ollama…";
  } else if (dl.status === "done") {
    if (barWrap) barWrap.classList.add("hidden");
    if (txt) {
      if (dl.ollama_registered) {
        txt.textContent = `Downloaded and registered in Ollama as '${dl.ollama_model_name || "pyaegean-grc-12b"}'.`;
      } else if (dl.ollama_error) {
        txt.textContent = `Downloaded (${dl.quant}). Ollama note: ${dl.ollama_error}`;
      } else {
        txt.textContent = `Downloaded (${dl.quant}) and verified.`;
      }
    }
  } else if (dl.status === "error") {
    if (barWrap) barWrap.classList.add("hidden");
    if (txt) txt.textContent = `Download paused: ${dl.error || "please try again"}`;
  }
}

function startDownloadPolling() {
  stopDownloadPolling();
  if (typeof setInterval !== "function") return;
  state.localMTDlPollTimer = setInterval(async () => {
    try {
      const dl = await apiGet("/api/translate/local/download-status");
      if (state.localMTStatus) state.localMTStatus.download = dl;
      renderDownloadProgress(dl);
      syncLocalMTTierUI();
      if (dl.status === "done" || dl.status === "error" || dl.status === "idle") {
        stopDownloadPolling();
        if (dl.status === "done") {
          loadLocalMTStatus();
        }
      }
    } catch (_) {
      stopDownloadPolling();
    }
  }, 1500);
}

export async function startLocalMTDownload() {
  const quant = state.localMTQuant || "Q5_K_M";
  const info = state.localMTStatus || {};
  const txt = $("#local-mt-dl-status-text");
  if (txt) txt.textContent = "Starting verified download…";
  try {
    const dl = await apiPost("/api/translate/local/download", {
      quant,
      auto_ollama: Boolean(info.ollama_cli_found),
    });
    if (state.localMTStatus) state.localMTStatus.download = dl;
    renderDownloadProgress(dl);
    syncLocalMTTierUI();
    startDownloadPolling();
  } catch (err) {
    if (txt) txt.textContent = err.message || "Could not start download.";
  }
}

export async function registerLocalMTOllama() {
  const quant = state.localMTQuant || "Q5_K_M";
  const txt = $("#local-mt-dl-status-text");
  const btn = $("#btn-local-mt-register-ollama");
  if (btn) btn.disabled = true;
  if (txt) txt.textContent = "Setting up model inside Ollama…";
  try {
    const res = await apiPost("/api/translate/local/ollama-register", { quant });
    if (txt) {
      txt.textContent = `Ready in Ollama as '${res.model_name || "pyaegean-grc-12b"}'! Checking connection…`;
    }
    await loadLocalMTStatus();
  } catch (err) {
    if (txt) txt.textContent = err.message || "Could not register in Ollama.";
  } finally {
    if (btn) btn.disabled = false;
  }
}

function renderStudyNotesHTML(sn) {
  if (!sn || typeof sn !== "object") return "";
  const grammar = Array.isArray(sn.grammar_highlights) ? sn.grammar_highlights : [];
  const words = Array.isArray(sn.key_words) ? sn.key_words : [];
  if (!grammar.length && !words.length) {
    return `<div class="local-mt-study-notes"><div class="muted-meta">No additional grammar or vocabulary notes found for this short selection.</div></div>`;
  }
  const parts = ['<div class="local-mt-study-notes">'];
  if (grammar.length) {
    parts.push('<div class="local-mt-notes-heading">Grammar Highlights</div>');
    parts.push('<ul class="local-mt-notes-list">');
    for (const g of grammar) {
      const refBadge = g.reference ? `<span class="local-mt-note-ref">${esc(g.reference)}</span>` : "";
      const spanChip = g.span ? ` <span class="local-mt-note-greek">${esc(g.span)}</span>` : "";
      parts.push(
        `<li class="local-mt-note-item"><strong>${esc(g.label || "")}</strong>${spanChip}: ${esc(g.explanation || "")}${refBadge}</li>`
      );
    }
    parts.push("</ul>");
  }
  if (words.length) {
    parts.push('<div class="local-mt-notes-heading">Key Words &amp; Forms</div>');
    parts.push('<ul class="local-mt-notes-list">');
    for (const w of words) {
      const lemmaPart = w.lemma ? ` (${esc(w.lemma)}, ‘${esc(w.gloss || "")}’)` : w.gloss ? ` (‘${esc(w.gloss)}’)` : "";
      parts.push(
        `<li class="local-mt-note-item"><span class="local-mt-note-greek">${esc(w.form || "")}</span>${lemmaPart}: ${esc(w.grammar || "")}.</li>`
      );
    }
    parts.push("</ul>");
  }
  parts.push("</div>");
  return parts.join("");
}

function downloadLocalMTDraftMarkdown(draftInfo) {
  if (!draftInfo || (!draftInfo.text && !(draftInfo.studyNotes && draftInfo.studyNotes.markdown))) return;
  const lines = [
    "# Exploratory Ancient Greek Local Translation Draft",
    "",
    "- **Status:** Exploratory on-device draft (compare with primary editions and lexica)",
    `- **Model:** ${draftInfo.provider || "local"}:${draftInfo.model || "local"}`,
    `- **Greek Type:** ${draftInfo.register || "classical"}`,
    `- **Style:** ${draftInfo.style || "modern"}`,
    "",
    "## Ancient Greek Source",
    "",
    draftInfo.sourceText || "",
    "",
  ];
  if (draftInfo.text) {
    lines.push("## Exploratory English Draft", "", draftInfo.text, "");
  }
  if (draftInfo.studyNotes && draftInfo.studyNotes.markdown) {
    lines.push("## Plain-English Study Notes", "", draftInfo.studyNotes.markdown, "");
  }
  const blob = new Blob([lines.join("\n")], { type: "text/markdown;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = "pyaegean-local-draft.md";
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function wireLocalMTOutputActions(out, draftInfo) {
  const copyBtn = out.querySelector("#btn-copy-local-mt-out");
  if (copyBtn) {
    copyBtn.addEventListener("click", async () => {
      const textEl = out.querySelector(".local-mt-output-text");
      const mainText = textEl ? textEl.textContent || "" : draftInfo.text || "";
      const notesMd = draftInfo.studyNotes && draftInfo.studyNotes.markdown ? draftInfo.studyNotes.markdown : "";
      const content = [mainText.trim(), notesMd.trim()].filter(Boolean).join("\n\n");
      if (!content) return;
      try {
        if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
          await navigator.clipboard.writeText(content);
        }
        copyBtn.textContent = "Copied";
        setTimeout(() => {
          copyBtn.textContent = "Copy";
        }, 1500);
      } catch (_) {
        copyBtn.textContent = "Copy failed";
      }
    });
  }
  const expBtn = out.querySelector("#btn-export-local-mt-out");
  if (expBtn) {
    expBtn.addEventListener("click", () => {
      const textEl = out.querySelector(".local-mt-output-text");
      const curText = textEl ? textEl.textContent || "" : draftInfo.text || "";
      downloadLocalMTDraftMarkdown({ ...draftInfo, text: curText });
    });
  }
  const dismissBtn = out.querySelector("#btn-dismiss-local-mt-out");
  if (dismissBtn) {
    dismissBtn.addEventListener("click", () => out.classList.add("hidden"));
  }
}

function formatLocalMTGroundingLabel(gr) {
  const runtime = gr || {};
  const parts = [];
  if (runtime.mode === "grounded") {
    parts.push("grammar & dictionary assisted");
  }
  const tmHits = Array.isArray(runtime.translation_memory) ? runtime.translation_memory.length : 0;
  if (tmHits > 0) {
    parts.push(`${tmHits} reference translation${tmHits === 1 ? "" : "s"}`);
  }
  return parts.length ? parts.join(" · ") : "direct draft";
}

function renderLocalMTOutputShell(out, headerText, initialText, draftInfo, studyNotes = null) {
  const notesHtml = studyNotes ? renderStudyNotesHTML(studyNotes) : "";
  const textBlock = initialText !== null ? `<p class="local-mt-output-text">${esc(initialText || "")}</p>` : "";
  out.innerHTML = `
    <div class="local-mt-output-meta">
      <span id="local-mt-output-header">${headerText}</span>
      <div class="local-mt-output-actions">
        <button type="button" id="btn-copy-local-mt-out" class="btn-subtle btn-sm">Copy</button>
        <button type="button" id="btn-export-local-mt-out" class="btn-subtle btn-sm">Save .md</button>
        <button type="button" id="btn-dismiss-local-mt-out" class="btn-subtle btn-sm">Close</button>
      </div>
    </div>
    ${textBlock}
    <div id="local-mt-notes-slot">${notesHtml}</div>`;
  const textEl = out.querySelector(".local-mt-output-text");
  if (textEl && initialText !== null) textEl.textContent = initialText || "";
  out.classList.remove("hidden");
  wireLocalMTOutputActions(out, draftInfo);
  return textEl;
}

export async function loadLocalMTStatus() {
  const meta = $("#local-mt-meta");
  const pill = $("#local-mt-status-pill");
  const runnerStatus = $("#local-mt-runner-status");
  const urlInp = $("#local-mt-url");
  const modelInp = $("#local-mt-model");
  const tmChk = $("#local-mt-tm");
  const tmLbl = $("#local-mt-tm-label");
  const btn = $("#btn-run-local-mt");
  const out = $("#local-mt-output");
  try {
    const info = await apiGet("/api/translate/local/status");
    state.localMTStatus = info;

    if (tmLbl) {
      tmLbl.title = info.translation_memory_ready
        ? "Ready offline: automatically attaches up to 2 similar downloaded passages to keep wording consistent."
        : "Optional: download the Semantic Search model and parallel translations in Library to enable.";
    }
    if (tmChk && !state.localMTTmUserToggled && info.translation_memory_ready) {
      tmChk.checked = true;
    }

    const canUpdateMeta =
      Boolean(meta) &&
      !(btn && btn.disabled) &&
      !(out && !out.classList.contains("hidden"));
    const srvs = Array.isArray(info.detected_servers) ? info.detected_servers : [];
    const hasInProcess = Boolean(
      info.llama_cpp_installed && Array.isArray(info.cached_models) && info.cached_models.length > 0
    );

    if (srvs.length > 0) {
      const chosen =
        srvs.find((s) => (s.models || []).some((m) => /pyaegean|grc/i.test(m))) || srvs[0];
      if (urlInp && !urlInp.value) urlInp.value = chosen.base_url || "";
      const pickModel =
        (chosen.models || []).find((m) => /pyaegean|grc/i.test(m)) || (chosen.models || [])[0] || "";
      if (modelInp && !modelInp.value && pickModel) modelInp.value = pickModel;
      if (pill) {
        pill.textContent = "Ready offline";
        pill.className = "local-mt-status-pill is-ready";
      }
      if (runnerStatus) {
        runnerStatus.textContent = `✓ Connected to ${chosen.name}${pickModel ? ` (${pickModel})` : ""}`;
      }
      if (!state.localMTSetupUserToggled) setLocalMTSetupVisible(false);
      if (canUpdateMeta) {
        meta.textContent = `Ready privately on your computer via ${chosen.name}${pickModel ? ` (${pickModel})` : ""}.`;
      }
    } else if (hasInProcess) {
      if (pill) {
        pill.textContent = "Ready offline";
        pill.className = "local-mt-status-pill is-ready";
      }
      if (runnerStatus) {
        runnerStatus.textContent = "✓ Ready directly inside PyAegean";
      }
      if (!state.localMTSetupUserToggled) setLocalMTSetupVisible(false);
      if (canUpdateMeta) {
        meta.textContent = "Ready privately on your computer (offline translator loaded).";
      }
    } else {
      if (pill) {
        pill.textContent = "Setup needed for AI · Study Notes ready";
        pill.className = "local-mt-status-pill is-setup";
      }
      if (runnerStatus) {
        runnerStatus.textContent = info.ollama_cli_found
          ? "✓ Ollama is installed — open Ollama and complete Step 2 below."
          : "";
      }
      if (!state.localMTSetupUserToggled) setLocalMTSetupVisible(true);
      if (canUpdateMeta) {
        meta.textContent =
          "Follow the 3-step Setup Guide above to enable offline AI translation, or click Study Notes for instant grammar & word notes right now.";
      }
    }

    if (info.download) {
      renderDownloadProgress(info.download);
      if (info.download.status === "downloading" || info.download.status === "registering") {
        startDownloadPolling();
      }
    }
    syncLocalMTTierUI();
  } catch (_) {
    state.localMTStatus = null;
    if (pill) {
      pill.textContent = "Study Notes ready";
      pill.className = "local-mt-status-pill";
    }
  }
}

export async function runLocalStudyNotes() {
  const inp = $("#local-mt-input");
  const regSel = $("#local-mt-register");
  const meta = $("#local-mt-meta");
  const out = $("#local-mt-output");
  if (!inp || !meta || !out) return;

  const text = (inp.value || "").trim();
  if (!text) {
    meta.textContent = "Paste Ancient Greek above or click 'Use Highlighted Text' first.";
    out.classList.add("hidden");
    return;
  }
  const register = regSel ? regSel.value : "classical";
  meta.textContent = "Building plain-English Study Notes…";
  try {
    const notes = await apiPost("/api/translate/local/study-notes", { text, register });
    const draftInfo = {
      sourceText: text,
      register,
      style: state.localMTStyle || "modern",
      provider: "offline-parser",
      model: notes.backend || "grc-joint-v4",
      text: "",
      studyNotes: notes,
    };
    renderLocalMTOutputShell(
      out,
      `<strong>Plain-English Study Notes</strong> · offline grammar &amp; dictionary analysis`,
      null,
      draftInfo,
      notes
    );
    state.lastLocalMTDraft = draftInfo;
    meta.textContent = "Study Notes ready (computed instantly offline — no AI download needed).";
  } catch (err) {
    meta.textContent = `Could not build Study Notes: ${err.message}`;
  }
}

export async function runLocalMT() {
  const inp = $("#local-mt-input");
  const regSel = $("#local-mt-register");
  const grdChk = $("#local-mt-grounded");
  const tmChk = $("#local-mt-tm");
  const urlInp = $("#local-mt-url");
  const modelInp = $("#local-mt-model");
  const meta = $("#local-mt-meta");
  const out = $("#local-mt-output");
  const btn = $("#btn-run-local-mt");
  const cancelBtn = $("#btn-cancel-local-mt");
  if (!inp || !meta || !out) return;

  const text = (inp.value || "").trim();
  if (!text) {
    meta.textContent = "Paste Ancient Greek above or click 'Use Highlighted Text' first.";
    out.classList.add("hidden");
    return;
  }
  const payload = {
    text,
    register: regSel ? regSel.value : "classical",
    style: state.localMTStyle || "modern",
    include_notes: Boolean(state.localMTIncludeNotes),
    grounded: grdChk ? Boolean(grdChk.checked) : true,
    translation_memory: tmChk ? Boolean(tmChk.checked) : false,
  };
  const rawUrl = urlInp ? urlInp.value.trim() : "";
  const rawModel = modelInp ? modelInp.value.trim() : "";
  if (rawUrl) payload.base_url = rawUrl;
  if (rawModel) payload.model = rawModel;

  cancelLocalMT();
  const controller = typeof AbortController === "function" ? new AbortController() : null;
  state.localMTAbortController = controller;
  if (btn) btn.disabled = true;
  if (cancelBtn) cancelBtn.classList.remove("hidden");
  meta.textContent = payload.include_notes
    ? "Translating passage and preparing plain-English Study Notes…"
    : "Translating passage privately on your computer…";

  const styleLabel = payload.style === "traditional" ? "Traditional / Literary" : "Clear Modern";
  const draftInfo = {
    sourceText: text,
    register: payload.register,
    style: payload.style,
    provider: "local",
    model: rawModel || "local",
    groundingLabel: payload.grounded ? "grammar & dictionary assisted" : "direct draft",
    text: "",
    studyNotes: null,
  };

  try {
    const resp = await fetch("/api/translate/local/stream", {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "text/event-stream" },
      body: JSON.stringify(payload),
      signal: controller ? controller.signal : undefined,
    });
    if (!resp.ok) {
      let msg = `HTTP ${resp.status}`;
      try {
        const errJson = await resp.json();
        if (errJson && errJson.error) msg = errJson.error;
      } catch (_) {}
      throw new Error(msg);
    }

    if (!resp.body || typeof resp.body.getReader !== "function") {
      const data = await apiPost("/api/translate/local", payload);
      const grLabel = formatLocalMTGroundingLabel(data.grounding_runtime);
      draftInfo.provider = data.provider || "local";
      draftInfo.model = data.model || "local";
      draftInfo.groundingLabel = grLabel;
      draftInfo.text = data.text || "";
      draftInfo.studyNotes = (data.data && data.data.study_notes) || null;
      renderLocalMTOutputShell(
        out,
        `<strong>Exploratory Local Draft</strong> · ${esc(styleLabel)} · ${esc(grLabel)}`,
        draftInfo.text,
        draftInfo,
        draftInfo.studyNotes
      );
      state.lastLocalMTDraft = draftInfo;
      meta.textContent = "Translation complete. Compare alongside dictionaries and scholarly editions.";
      return;
    }

    let textEl = renderLocalMTOutputShell(
      out,
      `<strong>Exploratory Local Draft</strong> · ${esc(styleLabel)} · streaming…`,
      "",
      draftInfo
    );
    const reader = resp.body.getReader();
    const decoder = new TextDecoder("utf-8");
    let sseBuf = "";
    let totalChunks = 1;
    let streamError = null;

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      sseBuf += decoder.decode(value, { stream: true });
      let sepIdx;
      while ((sepIdx = sseBuf.indexOf("\n\n")) !== -1) {
        const block = sseBuf.slice(0, sepIdx);
        sseBuf = sseBuf.slice(sepIdx + 2);
        for (const rawLine of block.split("\n")) {
          const line = rawLine.trim();
          if (!line.startsWith("data:")) continue;
          const rawJson = line.slice(5).trim();
          if (!rawJson) continue;
          let ev;
          try {
            ev = JSON.parse(rawJson);
          } catch (_) {
            continue;
          }
          if (ev.event === "start") {
            totalChunks = Number(ev.chunks || 1);
            draftInfo.provider = ev.provider || "local";
            draftInfo.model = ev.model || "local";
            const hdr = out.querySelector("#local-mt-output-header");
            if (hdr) {
              hdr.innerHTML = `<strong>Exploratory Local Draft</strong> · ${esc(styleLabel)} · streaming…`;
            }
          } else if (ev.event === "chunk_start") {
            const cur = Number(ev.chunk || 1);
            const tot = Number(ev.total || totalChunks);
            meta.textContent =
              tot > 1
                ? `Translating section ${cur} of ${tot}…`
                : "Translating passage privately on your computer…";
          } else if (ev.event === "delta") {
            const piece = String(ev.text || "");
            if (piece) {
              draftInfo.text += piece;
              if (textEl) textEl.textContent = draftInfo.text;
            }
          } else if (ev.event === "done" && ev.result) {
            const res = ev.result;
            const grLabel = formatLocalMTGroundingLabel(res.grounding_runtime);
            draftInfo.provider = res.provider || draftInfo.provider;
            draftInfo.model = res.model || draftInfo.model;
            draftInfo.groundingLabel = grLabel;
            draftInfo.text = res.text || draftInfo.text;
            draftInfo.studyNotes = (res.data && res.data.study_notes) || null;
            const chunkCount = Number((res.data && res.data.chunks) || totalChunks);
            const chunkNote = chunkCount > 1 ? ` · ${chunkCount} sections` : "";
            const hdr = out.querySelector("#local-mt-output-header");
            if (hdr) {
              hdr.innerHTML = `<strong>Exploratory Local Draft</strong> · ${esc(styleLabel)} · ${esc(grLabel)}${chunkNote}`;
            }
            if (textEl) textEl.textContent = draftInfo.text;
            const slot = out.querySelector("#local-mt-notes-slot");
            if (slot && draftInfo.studyNotes) {
              slot.innerHTML = renderStudyNotesHTML(draftInfo.studyNotes);
            }
          } else if (ev.event === "error") {
            streamError = new Error(ev.error || "Local translation stream error");
          }
        }
      }
    }
    if (streamError) throw streamError;
    state.lastLocalMTDraft = draftInfo;
    meta.textContent = "Translation complete. Compare alongside dictionaries and scholarly editions.";
  } catch (err) {
    if (err && err.name === "AbortError") {
      meta.textContent = draftInfo.text
        ? "Translation stopped (partial text preserved below)."
        : "Translation cancelled.";
      return;
    }
    setLocalMTSetupVisible(true);
    meta.textContent = `Local AI translator isn't running yet (${err.message}). Follow the 3-step Setup Guide above, or click Study Notes for instant offline grammar help.`;
    out.classList.add("hidden");
  } finally {
    state.localMTAbortController = null;
    if (btn) {
      btn.disabled = false;
      btn.textContent = state.localMTIncludeNotes ? "Translate + Notes" : "Translate";
    }
    if (cancelBtn) cancelBtn.classList.add("hidden");
  }
}

export async function runRestore(e) {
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
