/* PyAegean Browser — Parallel inspector (grammar, lexicon, context, stats) */

import {
  $,
  $$,
  apiGet,
  apiPost,
  esc,
  renderEngineIndicator,
  safeHref,
  showToast,
  state,
  syncReadingClasses,
  ui,
} from "./core.js";
import { switchInspectorTab } from "./events.js";
import {
  buildSentenceTokensForApi,
  getDependentIds,
  openTarget,
  refreshTokenDom,
  renderSyntaxSvg,
  runScansion,
  triggerBundleExport,
} from "./reading.js";

// ── Word Selection & Parallel Inspector (Grammar + Lexicon) ──────────────

export async function selectToken(tokId, opts = { scroll: false }) {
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
  if (ui.wordAbort) {
    try { ui.wordAbort.abort(); } catch (_) {}
  }
  const wCtrl = typeof AbortController !== "undefined" ? new AbortController() : null;
  ui.wordAbort = wCtrl;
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

export function renderLexiconTab(tok, detail) {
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

export function renderContextTab(doc) {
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

export function renderStatsTab(doc) {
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

export function clearLemmaHighlight() {
  state.lemmaHighlight = null;
  $$(".tok.is-same-lemma").forEach((el) => el.classList.remove("is-same-lemma"));
  $("#lemma-filter-pill").classList.add("hidden");
}
