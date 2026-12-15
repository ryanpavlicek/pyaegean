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
    if (meta) meta.textContent = "Loaded highlighted selection from reading sheet.";
    return;
  }
  const { text } = activePassageForParallels();
  if (inp && text) inp.value = text;
  if (regSel && state.doc) regSel.value = inferLocalMTRegister(state.doc);
}

export function openLocalMTDrawer(prefill = false) {
  state.showLocalMT = true;
  syncReadingClasses();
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

function downloadLocalMTDraftMarkdown(draftInfo) {
  if (!draftInfo || !draftInfo.text) return;
  const lines = [
    "# Exploratory Ancient Greek Local Translation Draft",
    "",
    `- **Status:** Exploratory local draft (verify against primary editions and lexica)`,
    `- **Model:** ${draftInfo.provider || "local"}:${draftInfo.model || "local"}`,
    `- **Register:** ${draftInfo.register || "classical"}`,
    `- **Grounding:** ${draftInfo.groundingLabel || "local"}`,
    "",
    "## Ancient Greek Source",
    "",
    draftInfo.sourceText || "",
    "",
    "## Exploratory English Draft",
    "",
    draftInfo.text || "",
    "",
  ];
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
      const content = textEl ? textEl.textContent || "" : draftInfo.text || "";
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
  const lexList =
    Array.isArray(runtime.lexica) && runtime.lexica.length
      ? ` + ${runtime.lexica.join("/")}`
      : "";
  const tmHits = Array.isArray(runtime.translation_memory)
    ? runtime.translation_memory.length
    : 0;
  const tmNote = tmHits > 0 ? ` + ${tmHits} TM parallel${tmHits === 1 ? "" : "s"}` : "";
  return runtime.mode === "grounded"
    ? `grounded (${runtime.backend || "local"}${lexList}${tmNote})`
    : `ungrounded (raw${tmNote})`;
}

function renderLocalMTOutputShell(out, headerText, initialText, draftInfo) {
  out.innerHTML = `
    <div class="local-mt-output-meta">
      <span id="local-mt-output-header">${headerText}</span>
      <div class="local-mt-output-actions">
        <button type="button" id="btn-copy-local-mt-out" class="btn-subtle btn-sm">Copy</button>
        <button type="button" id="btn-export-local-mt-out" class="btn-subtle btn-sm">Export .md</button>
        <button type="button" id="btn-dismiss-local-mt-out" class="btn-subtle btn-sm">Dismiss</button>
      </div>
    </div>
    <p class="local-mt-output-text">${esc(initialText || "")}</p>`;
  const textEl = out.querySelector(".local-mt-output-text");
  if (textEl) textEl.textContent = initialText || "";
  out.classList.remove("hidden");
  wireLocalMTOutputActions(out, draftInfo);
  return textEl;
}

export async function loadLocalMTStatus() {
  const meta = $("#local-mt-meta");
  const urlInp = $("#local-mt-url");
  const modelInp = $("#local-mt-model");
  const tmLbl = $("#local-mt-tm-label");
  const btn = $("#btn-run-local-mt");
  const out = $("#local-mt-output");
  try {
    const info = await apiGet("/api/translate/local/status");
    state.localMTStatus = info;
    if (tmLbl) {
      tmLbl.title = info.translation_memory_ready
        ? "Offline grc-embed-v1 semantic index ready: attaches up to 2 cached parallel Greek/English examples."
        : "Requires cached grc-embed-v1 and a built semantic index (graceful no-op when uncached).";
    }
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
        const tmBadge = info.translation_memory_ready ? " · TM ready" : "";
        meta.textContent = `Detected local server (${chosen.name}): ${chosen.base_url}${pickModel ? ` · model ${pickModel}` : ""}${tmBadge}`;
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
    meta.textContent = "Enter Ancient Greek text or click 'Use Selected / Active' first.";
    out.classList.add("hidden");
    return;
  }
  const payload = {
    text,
    register: regSel ? regSel.value : "classical",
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
  meta.textContent = "Streaming local Ancient Greek translation (exploratory)…";

  const draftInfo = {
    sourceText: text,
    register: payload.register,
    provider: "local",
    model: rawModel || "local",
    groundingLabel: payload.grounded ? "grounded" : "ungrounded",
    text: "",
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
      // Fallback for non-streaming environments
      const data = await apiPost("/api/translate/local", payload);
      const grLabel = formatLocalMTGroundingLabel(data.grounding_runtime);
      draftInfo.provider = data.provider || "local";
      draftInfo.model = data.model || "local";
      draftInfo.groundingLabel = grLabel;
      draftInfo.text = data.text || "";
      renderLocalMTOutputShell(
        out,
        `<strong>Exploratory Local Draft</strong> · ${esc(draftInfo.provider)}:${esc(draftInfo.model)} · ${esc(grLabel)}`,
        draftInfo.text,
        draftInfo
      );
      meta.textContent = "Draft complete. Verify grammar and wording against primary editions and lexica.";
      return;
    }

    let textEl = renderLocalMTOutputShell(
      out,
      `<strong>Exploratory Local Draft</strong> · streaming…`,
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
              hdr.innerHTML = `<strong>Exploratory Local Draft</strong> · ${esc(draftInfo.provider)}:${esc(draftInfo.model)} · streaming…`;
            }
          } else if (ev.event === "chunk_start") {
            const cur = Number(ev.chunk || 1);
            const tot = Number(ev.total || totalChunks);
            meta.textContent =
              tot > 1
                ? `Drafting chunk ${cur} of ${tot} (exploratory)…`
                : "Streaming local Ancient Greek translation (exploratory)…";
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
            const chunkCount = Number((res.data && res.data.chunks) || totalChunks);
            const chunkNote = chunkCount > 1 ? ` · ${chunkCount} chunks` : "";
            const hdr = out.querySelector("#local-mt-output-header");
            if (hdr) {
              hdr.innerHTML = `<strong>Exploratory Local Draft</strong> · ${esc(draftInfo.provider)}:${esc(draftInfo.model)} · ${esc(grLabel)}${chunkNote}`;
            }
            if (textEl) textEl.textContent = draftInfo.text;
          } else if (ev.event === "error") {
            streamError = new Error(ev.error || "Local translation stream error");
          }
        }
      }
    }
    if (streamError) throw streamError;
    state.lastLocalMTDraft = draftInfo;
    meta.textContent = "Draft complete. Verify grammar and wording against primary editions and lexica.";
  } catch (err) {
    if (err && err.name === "AbortError") {
      meta.textContent = draftInfo.text
        ? "Draft cancelled (partial streamed text preserved below)."
        : "Draft cancelled.";
      return;
    }
    meta.textContent = `Local translation unavailable: ${err.message}`;
    out.innerHTML = `
      <div class="local-mt-output-meta"><strong>Quick Setup</strong></div>
      <div class="muted-meta">Start Ollama, LM Studio, or <code>llama-server</code> with a downloaded GGUF, or install <code>pyaegean[local-mt]</code>:</div>
      <code class="local-mt-setup-code">aegean ai local-setup --download --quant Q5_K_M</code>`;
    out.classList.remove("hidden");
  } finally {
    state.localMTAbortController = null;
    if (btn) btn.disabled = false;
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
