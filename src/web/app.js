(() => {
  "use strict";

  const state = {
    stats: null,
    tags: [],
    documents: [],
    activeTag: null,
    navMode: "tags", // "tags" | "tree"
    searchQuery: "",
    searchLang: "all",
    searchHits: [],
    currentDoc: null,
    currentPageIndex: 0,
    currentPageData: null,
    selectedBlockId: null,
    hoveredBlockId: null,
    viewMode: "single", // "single" | "side"
    overlayMode: "zh", // "zh" | "box" | "orig"
    zoom: "fit", // "fit" | number (e.g. 1.0, 1.25)
    inspectorTab: "block", // "block" | "full" | "meta"
    fullTextLang: "zh", // "zh" | "en" | "both"
  };

  const els = {
    statsPill: document.getElementById("statsPill"),
    searchInput: document.getElementById("searchInput"),
    searchMeta: document.getElementById("searchMeta"),
    navTagsBtn: document.getElementById("navTagsBtn"),
    navTreeBtn: document.getElementById("navTreeBtn"),
    tagCloud: document.getElementById("tagCloud"),
    sidebarList: document.getElementById("sidebarList"),
    prevPageBtn: document.getElementById("prevPageBtn"),
    nextPageBtn: document.getElementById("nextPageBtn"),
    pageSelect: document.getElementById("pageSelect"),
    docHeaderMeta: document.getElementById("docHeaderMeta"),
    viewModeBtn: document.getElementById("viewModeBtn"),
    overlayModeBtn: document.getElementById("overlayModeBtn"),
    zoomFitBtn: document.getElementById("zoomFitBtn"),
    zoomOutBtn: document.getElementById("zoomOutBtn"),
    zoomInBtn: document.getElementById("zoomInBtn"),
    zoomLabel: document.getElementById("zoomLabel"),
    toggleInspectorBtn: document.getElementById("toggleInspectorBtn"),
    stage: document.getElementById("stage"),
    inspector: document.getElementById("inspector"),
    inspBody: document.getElementById("inspBody"),
    toast: document.getElementById("toast"),
  };

  let toastTimer = null;
  function showToast(msg) {
    els.toast.textContent = msg;
    els.toast.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => {
      els.toast.hidden = true;
    }, 2600);
  }

  function esc(s) {
    return String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  }

  function highlightText(text, query) {
    const safe = esc(text || "");
    const q = (query || "").trim();
    if (!q) return safe;
    const escapedQ = q.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    try {
      return safe.replace(new RegExp(escapedQ, "gi"), (m) => `<mark>${m}</mark>`);
    } catch {
      return safe;
    }
  }

  function sanitizeTableHtml(rawHtml) {
    const allowedTags = new Set(["TABLE", "THEAD", "TBODY", "TFOOT", "TR", "TH", "TD", "BR"]);
    const doc = new DOMParser().parseFromString(rawHtml || "", "text/html");
    const table = doc.body.querySelector("table");
    if (!table) return esc(rawHtml || "");

    function cleanNode(node) {
      if (node.nodeType === Node.TEXT_NODE) {
        return document.createTextNode(node.textContent || "");
      }
      if (node.nodeType !== Node.ELEMENT_NODE) {
        return document.createTextNode("");
      }
      const tag = node.tagName.toUpperCase();
      if (!allowedTags.has(tag)) {
        const frag = document.createDocumentFragment();
        for (const child of node.childNodes) frag.appendChild(cleanNode(child));
        return frag;
      }
      const el = document.createElement(tag.toLowerCase());
      if (tag === "TD" || tag === "TH") {
        for (const attr of ["colspan", "rowspan"]) {
          const v = node.getAttribute(attr);
          if (v && /^\d+$/.test(v)) el.setAttribute(attr, v);
        }
      }
      for (const child of node.childNodes) el.appendChild(cleanNode(child));
      return el;
    }

    const wrapper = document.createElement("div");
    wrapper.appendChild(cleanNode(table));
    return wrapper.innerHTML;
  }

  function stripHtml(text) {
    if (!text || !text.includes("<")) return text || "";
    const doc = new DOMParser().parseFromString(text, "text/html");
    return (doc.body.textContent || "").trim();
  }

  async function api(url, opts = {}) {
    const res = await fetch(url, {
      headers: { "Content-Type": "application/json", ...(opts.headers || {}) },
      ...opts,
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
    return data;
  }

  function autoFontSize(textLen, boxH, boxW, scaleFactor = 1) {
    const area = Math.max(120, boxH * boxW);
    const density = Math.sqrt(area / Math.max(8, textLen));
    const base = Math.max(8.5, Math.min(14.5, density * 0.25));
    return (base * scaleFactor).toFixed(1) + "px";
  }

  async function loadInitial() {
    const [stats, tagsRes, docsRes] = await Promise.all([
      api("/api/stats"),
      api("/api/tags"),
      api("/api/documents"),
    ]);
    state.stats = stats;
    state.tags = tagsRes.tags || [];
    state.documents = docsRes.documents || [];
    renderStats();
    renderTagCloud();
    renderSidebarList();
    if (state.documents.length > 0) {
      await openDocument(state.documents[0].id, 0, null);
    } else {
      els.stage.innerHTML = '<div class="muted" style="padding:24px;">資料庫中尚無文件。</div>';
    }
  }

  async function refreshTagsAndDocs() {
    const [stats, tagsRes, docsRes] = await Promise.all([
      api("/api/stats"),
      api("/api/tags"),
      api("/api/documents"),
    ]);
    state.stats = stats;
    state.tags = tagsRes.tags || [];
    state.documents = docsRes.documents || [];
    if (state.activeTag && !state.tags.some((t) => t.name === state.activeTag)) {
      state.activeTag = null;
    }
    renderStats();
    renderTagCloud();
    renderSidebarList();
  }

  function renderStats() {
    if (!state.stats) return;
    els.statsPill.textContent = `${state.stats.documents} 份 · ${state.stats.pages} 頁`;
  }

  function renderTagCloud() {
    els.tagCloud.innerHTML = "";
    if (state.navMode !== "tags") {
      els.tagCloud.style.display = "none";
      return;
    }
    els.tagCloud.style.display = "flex";

    const all = document.createElement("span");
    all.className = "tag-chip" + (!state.activeTag ? " active" : "");
    all.textContent = `全部 (${state.documents.length})`;
    all.onclick = () => {
      state.activeTag = null;
      renderTagCloud();
      renderSidebarList();
      if (state.searchQuery.trim()) runSearch();
    };
    els.tagCloud.appendChild(all);

    for (const t of state.tags) {
      const el = document.createElement("span");
      el.className = "tag-chip" + (state.activeTag === t.name ? " active" : "");
      el.textContent = `${t.name} (${t.doc_count})`;
      el.title = `${t.name}（${t.doc_count} 份文件）`;
      el.onclick = () => {
        state.activeTag = state.activeTag === t.name ? null : t.name;
        renderTagCloud();
        renderSidebarList();
        if (state.searchQuery.trim()) runSearch();
      };
      els.tagCloud.appendChild(el);
    }
  }

  function renderSidebarList() {
    els.sidebarList.innerHTML = "";

    if (state.searchQuery.trim().length > 0) {
      if (state.searchHits.length === 0) {
        els.sidebarList.innerHTML = `<div class="muted" style="padding:12px;">找不到符合「${esc(state.searchQuery)}」的區塊。</div>`;
        return;
      }
      for (const h of state.searchHits) {
        const div = document.createElement("div");
        div.className = "search-hit";
        const zhSnippet = (h.text_zh || "").slice(0, 110);
        const enSnippet = (h.text_en || "").slice(0, 90);
        div.innerHTML = `
          <div class="search-hit-head">D${String(h.document_id).padStart(4, "0")} ${esc(h.doc_title)} · 第 ${h.page_index} 頁</div>
          ${zhSnippet ? `<div class="search-hit-body">${highlightText(zhSnippet, state.searchQuery)}</div>` : ""}
          ${enSnippet ? `<div class="search-hit-en">${highlightText(enSnippet, state.searchQuery)}</div>` : ""}
        `;
        div.onclick = async () => {
          await openDocument(h.document_id, h.page_index - 1, h.block_id);
          state.inspectorTab = "block";
          syncInspectorTabs();
          renderInspector();
        };
        els.sidebarList.appendChild(div);
      }
      return;
    }

    const filtered = state.documents.filter((d) => {
      if (!state.activeTag) return true;
      return d.tags.some((t) => t.name === state.activeTag);
    });

    if (filtered.length === 0) {
      els.sidebarList.innerHTML = '<div class="muted" style="padding:12px;">此分類尚無文件。</div>';
      return;
    }

    if (state.navMode === "tree") {
      const groups = new Map();
      for (const d of filtered) {
        const parts = d.source_rel_path.split("/");
        const folderKey = parts.length > 1 ? parts.slice(0, -1).join(" / ") : d.collection;
        if (!groups.has(folderKey)) groups.set(folderKey, []);
        groups.get(folderKey).push(d);
      }
      for (const [folder, docs] of groups.entries()) {
        const box = document.createElement("div");
        box.className = "tree-folder";
        const head = document.createElement("div");
        head.className = "tree-folder-head";
        head.textContent = `${folder} (${docs.length})`;
        box.appendChild(head);
        for (const d of docs) box.appendChild(buildDocItem(d));
        els.sidebarList.appendChild(box);
      }
      return;
    }

    for (const d of filtered) {
      els.sidebarList.appendChild(buildDocItem(d));
    }
  }

  function buildDocItem(d) {
    const div = document.createElement("div");
    const isActive = state.currentDoc && state.currentDoc.id === d.id;
    div.className = "doc-item" + (isActive ? " active" : "");
    const tagPreview = d.tags.slice(0, 2).map((t) => t.name).join(" · ");
    div.innerHTML = `
      <div class="doc-item-title">${esc(d.doc_code)} ${esc(d.title)}</div>
      <div class="doc-item-meta">${d.page_count} 頁${tagPreview ? " · " + esc(tagPreview) : ""}</div>
    `;
    div.onclick = () => openDocument(d.id, 0, null);
    return div;
  }

  async function openDocument(docId, pageIdx = 0, selectBlockId = null) {
    if (!state.currentDoc || state.currentDoc.id !== docId) {
      state.currentDoc = await api(`/api/documents/${docId}`);
    }
    const maxIdx = Math.max(0, state.currentDoc.pages.length - 1);
    state.currentPageIndex = Math.max(0, Math.min(pageIdx, maxIdx));
    state.selectedBlockId = selectBlockId;
    renderSidebarList();
    renderToolbarDocInfo();
    await loadCurrentPage();
  }

  function renderToolbarDocInfo() {
    if (!state.currentDoc) return;
    els.pageSelect.innerHTML = "";
    state.currentDoc.pages.forEach((p, idx) => {
      const opt = document.createElement("option");
      const fname = p.media_rel_path.split("/").pop();
      opt.value = String(idx);
      opt.textContent = `第 ${p.page_index}/${state.currentDoc.pages.length} 頁 (${fname})`;
      if (idx === state.currentPageIndex) opt.selected = true;
      els.pageSelect.appendChild(opt);
    });
    els.docHeaderMeta.textContent = `${state.currentDoc.doc_code} · ${state.currentDoc.title}`;
    els.docHeaderMeta.title = state.currentDoc.source_rel_path;
  }

  async function loadCurrentPage() {
    if (!state.currentDoc || !state.currentDoc.pages.length) return;
    const pMeta = state.currentDoc.pages[state.currentPageIndex];
    els.pageSelect.value = String(state.currentPageIndex);
    state.currentPageData = await api(`/api/pages/${pMeta.id}`);
    renderStage();
    renderInspector();
    if (state.selectedBlockId) {
      requestAnimationFrame(() => {
        const el = els.stage.querySelector(`.blk[data-block-id="${state.selectedBlockId}"]`);
        if (el) el.scrollIntoView({ behavior: "smooth", block: "center", inline: "center" });
      });
    }
  }

  function updateHoverHighlight(blockId) {
    state.hoveredBlockId = blockId;
    els.stage.querySelectorAll(".blk").forEach((el) => {
      el.classList.toggle("hovered", blockId !== null && Number(el.dataset.blockId) === blockId);
    });
  }

  function buildPane(page, paneKind) {
    // paneKind: "single" | "orig" | "zh"
    const pane = document.createElement("div");
    pane.className = "pane";

    const head = document.createElement("div");
    head.className = "pane-head";
    if (paneKind === "orig") {
      head.innerHTML = `<span class="badge en">原始英文頁面</span><span>點選區塊可與右側譯文聯動</span>`;
    } else if (paneKind === "zh") {
      head.innerHTML = `<span class="badge zh">繁體中文動態疊層</span><span>點擊區塊檢視原文與修訂</span>`;
    } else {
      const modeBadge =
        state.overlayMode === "zh"
          ? '<span class="badge zh">中文動態疊層</span>'
          : state.overlayMode === "box"
          ? '<span class="badge en">透明框線</span>'
          : '<span class="badge en">原始英文原圖</span>';
      head.innerHTML = `${modeBadge}<span>點擊空白處或按空白鍵切換原圖／中文</span>`;
    }
    pane.appendChild(head);

    const scroller = document.createElement("div");
    scroller.className = "page-scroll";

    const wrap = document.createElement("div");
    wrap.className = "page-wrap" + (state.zoom === "fit" ? " fit-height" : "");

    const img = document.createElement("img");
    img.src = page.image_url;
    img.alt = page.file_name;
    if (typeof state.zoom === "number") {
      const baseWidth = state.viewMode === "side" ? 560 : 860;
      img.style.width = `${Math.round(baseWidth * state.zoom)}px`;
    }
    wrap.appendChild(img);

    const showBoxes =
      paneKind === "orig" ||
      paneKind === "zh" ||
      state.overlayMode !== "orig";

    if (showBoxes) {
      const ov = document.createElement("div");
      ov.className = "overlay";
      const fillZh = paneKind === "zh" || (paneKind === "single" && state.overlayMode === "zh");
      const ghostOnly = paneKind === "orig";
      const scaleFactor = typeof state.zoom === "number" ? Math.max(0.85, Math.min(1.4, state.zoom)) : 1;

      for (const b of page.blocks) {
        const [y1, x1, y2, x2] = b.bbox;
        const box = document.createElement("div");
        box.dataset.blockId = String(b.id);
        const effZh = b.effective_zh || "";
        const isImg = b.block_type === "image" || !effZh;

        let cls = "blk";
        if (ghostOnly) {
          cls += " ghost";
        } else if (fillZh && !isImg) {
          cls += " filled";
        }
        if (isImg) cls += " t-img";
        if (b.block_type === "seal" || b.block_type === "stamp") cls += " t-seal";
        if (b.block_type === "doc_title" || b.block_type === "paragraph_title" || b.block_type === "heading") {
          cls += " t-title";
        }
        if (b.is_html) cls += " t-table";
        if (b.is_edited && fillZh) cls += " edited-mark";
        if (b.id === state.selectedBlockId) cls += " selected";

        box.className = cls;
        box.style.top = `${y1 / 10}%`;
        box.style.left = `${x1 / 10}%`;
        box.style.height = `${Math.max(1.0, (y2 - y1) / 10)}%`;
        box.style.width = `${Math.max(1.0, (x2 - x1) / 10)}%`;

        if (fillZh && !isImg) {
          if (b.is_html && effZh.toLowerCase().includes("<table")) {
            box.innerHTML = sanitizeTableHtml(effZh);
          } else {
            box.style.fontSize = autoFontSize(effZh.length, y2 - y1, x2 - x1, scaleFactor);
            box.textContent = effZh;
          }
        }

        const preview = stripHtml(effZh || b.text_en).slice(0, 60);
        box.title = `#${b.reading_order} [${b.block_type}] ${preview}`;

        box.addEventListener("mouseenter", () => updateHoverHighlight(b.id));
        box.addEventListener("mouseleave", () => updateHoverHighlight(null));
        box.addEventListener("click", (e) => {
          e.stopPropagation();
          state.selectedBlockId = b.id;
          state.inspectorTab = "block";
          syncInspectorTabs();
          renderStage();
          renderInspector();
        });
        ov.appendChild(box);
      }
      wrap.appendChild(ov);
    }

    wrap.addEventListener("click", () => {
      if (state.viewMode === "single") {
        state.overlayMode = state.overlayMode === "zh" ? "orig" : "zh";
        renderStage();
      }
    });

    scroller.appendChild(wrap);
    pane.appendChild(scroller);
    return pane;
  }

  function renderStage() {
    const page = state.currentPageData;
    if (!page) return;
    els.stage.innerHTML = "";
    els.stage.className = "stage " + (state.viewMode === "side" ? "mode-side" : "mode-single");

    if (state.viewMode === "side") {
      els.stage.appendChild(buildPane(page, "orig"));
      els.stage.appendChild(buildPane(page, "zh"));
    } else {
      els.stage.appendChild(buildPane(page, "single"));
    }

    els.viewModeBtn.textContent = state.viewMode === "side" ? "視圖：左右對照" : "視圖：單頁切換";
    els.overlayModeBtn.textContent =
      state.overlayMode === "zh"
        ? "疊層：中文覆蓋"
        : state.overlayMode === "box"
        ? "疊層：透明框線"
        : "疊層：英文原圖";
    els.overlayModeBtn.disabled = state.viewMode === "side";
    els.zoomLabel.textContent = state.zoom === "fit" ? "適高" : `${Math.round(state.zoom * 100)}%`;
  }

  function renderContentBox(text, isHtml, isEn) {
    if (isHtml && (text || "").toLowerCase().includes("<table")) {
      return `<div class="tbl-preview">${sanitizeTableHtml(text)}</div>`;
    }
    return `<div class="txtbox${isEn ? " en" : ""}">${esc(text || "（無內容）")}</div>`;
  }

  function syncInspectorTabs() {
    document.querySelectorAll(".insp-tab").forEach((el) => {
      el.classList.toggle("active", el.dataset.tab === state.inspectorTab);
    });
  }

  function renderInspector() {
    const page = state.currentPageData;
    const doc = state.currentDoc;
    if (!page || !doc) return;

    if (state.inspectorTab === "full") {
      const blocks = page.blocks.filter((b) => b.block_type !== "image");
      let fullText = "";
      if (state.fullTextLang === "zh") {
        fullText = blocks.map((b) => stripHtml(b.effective_zh)).filter(Boolean).join("\n\n");
      } else if (state.fullTextLang === "en") {
        fullText = blocks.map((b) => stripHtml(b.text_en)).filter(Boolean).join("\n\n");
      } else {
        fullText = blocks
          .map((b) => `[#${b.reading_order} ${b.block_type}]\nZH: ${stripHtml(b.effective_zh)}\nEN: ${stripHtml(b.text_en)}`)
          .join("\n\n");
      }
      els.inspBody.innerHTML = `
        <div class="card">
          <div class="card-head">
            <span>整頁純文（第 ${page.page_index} 頁）</span>
            <button id="copyFullBtn" class="small" type="button">複製全文</button>
          </div>
          <div class="row-actions" style="margin-top:0;margin-bottom:8px;">
            <button class="small ${state.fullTextLang === "zh" ? "primary" : ""}" data-flang="zh" type="button">純繁中</button>
            <button class="small ${state.fullTextLang === "en" ? "primary" : ""}" data-flang="en" type="button">純英文</button>
            <button class="small ${state.fullTextLang === "both" ? "primary" : ""}" data-flang="both" type="button">中英並陳</button>
          </div>
          <div class="txtbox" style="max-height:calc(100vh - 220px);">${esc(fullText || "（本頁無文字）")}</div>
        </div>
      `;
      els.inspBody.querySelectorAll("[data-flang]").forEach((btn) => {
        btn.onclick = () => {
          state.fullTextLang = btn.dataset.flang;
          renderInspector();
        };
      });
      document.getElementById("copyFullBtn").onclick = async () => {
        await navigator.clipboard.writeText(fullText);
        showToast("已複製整頁文字");
      };
      return;
    }

    if (state.inspectorTab === "meta") {
      const activeTags = doc.tags.filter((t) => !t.removed);
      const removedTags = doc.tags.filter((t) => t.removed);
      els.inspBody.innerHTML = `
        <div class="card">
          <div class="card-head"><span>文件資訊</span><span class="pill">${esc(doc.doc_code)}</span></div>
          <div><b>${esc(doc.title)}</b></div>
          <div class="muted" style="margin-top:4px;">頁數：${doc.page_count} 頁 · 資料集：${esc(doc.collection)}</div>
          <div style="margin-top:6px;"><span class="muted">原路徑：</span><span class="code-path">${esc(doc.source_rel_path)}</span></div>
          <div style="margin-top:4px;"><span class="muted">衍生檔：</span><span class="code-path">${esc(doc.zh_md)}</span></div>
        </div>

        <div class="card">
          <div class="card-head"><span>文件標籤（不影響 OCR／譯文）</span></div>
          <div id="activeTagsBox">
            ${
              activeTags.length
                ? activeTags
                    .map(
                      (t) => `
                  <div class="tag-row">
                    <div class="tag-row-left">
                      <span class="pill src-${esc(t.source)}">${esc(t.source)}</span>
                      <span>${esc(t.name)}</span>
                    </div>
                    <button class="small danger" data-rm-tag="${esc(t.name)}" type="button">移除</button>
                  </div>`
                    )
                    .join("")
                : '<div class="muted">目前無啟用標籤</div>'
            }
          </div>
          <form id="addTagForm" class="inline-form">
            <input id="newTagInput" type="text" placeholder="輸入新標籤名稱…" list="allTagsDatalist" required />
            <datalist id="allTagsDatalist">
              ${state.tags.map((t) => `<option value="${esc(t.name)}"></option>`).join("")}
            </datalist>
            <button class="primary" type="submit">新增</button>
          </form>
          ${
            removedTags.length
              ? `<div style="margin-top:10px;">
                   <div class="muted" style="font-size:11px;margin-bottom:4px;">已人工移除（重掃不會還原，點選可復原）：</div>
                   ${removedTags
                     .map(
                       (t) =>
                         `<button class="small" style="margin:2px;" data-restore-tag="${esc(t.name)}" type="button">＋ 復原：${esc(t.name)}</button>`
                     )
                     .join("")}
                 </div>`
              : ""
          }
        </div>

        <div class="card">
          <div class="card-head"><span>全域標籤調整與 docs_md 同步</span></div>
          <form id="renameTagForm" class="inline-form" style="flex-direction:column;">
            <input id="renameOldInput" type="text" placeholder="原標籤名稱…" list="allTagsDatalist" required />
            <input id="renameNewInput" type="text" placeholder="新名稱（若已存在則自動合併）…" required />
            <button type="submit">改名／合併標籤</button>
          </form>
          <div class="row-actions">
            <button id="exportMdBtn" class="small" type="button">立即重建 docs_md/</button>
          </div>
        </div>
      `;

      document.getElementById("addTagForm").onsubmit = async (e) => {
        e.preventDefault();
        const inp = document.getElementById("newTagInput");
        const name = inp.value.trim();
        if (!name) return;
        try {
          await api(`/api/documents/${doc.id}/tags`, {
            method: "POST",
            body: JSON.stringify({ name }),
          });
          state.currentDoc = await api(`/api/documents/${doc.id}`);
          await refreshTagsAndDocs();
          renderInspector();
          showToast(`已新增標籤「${name}」並同步 docs_md`);
        } catch (err) {
          showToast(`失敗：${err.message}`);
        }
      };

      els.inspBody.querySelectorAll("[data-rm-tag]").forEach((btn) => {
        btn.onclick = async () => {
          const name = btn.dataset.rmTag;
          try {
            await api(`/api/documents/${doc.id}/tags?name=${encodeURIComponent(name)}`, {
              method: "DELETE",
            });
            state.currentDoc = await api(`/api/documents/${doc.id}`);
            await refreshTagsAndDocs();
            renderInspector();
            showToast(`已移除標籤「${name}」（已標記防重掃還原）`);
          } catch (err) {
            showToast(`失敗：${err.message}`);
          }
        };
      });

      els.inspBody.querySelectorAll("[data-restore-tag]").forEach((btn) => {
        btn.onclick = async () => {
          const name = btn.dataset.restoreTag;
          try {
            await api(`/api/documents/${doc.id}/tags`, {
              method: "POST",
              body: JSON.stringify({ name }),
            });
            state.currentDoc = await api(`/api/documents/${doc.id}`);
            await refreshTagsAndDocs();
            renderInspector();
            showToast(`已復原標籤「${name}」`);
          } catch (err) {
            showToast(`失敗：${err.message}`);
          }
        };
      });

      document.getElementById("renameTagForm").onsubmit = async (e) => {
        e.preventDefault();
        const oldName = document.getElementById("renameOldInput").value.trim();
        const newName = document.getElementById("renameNewInput").value.trim();
        if (!oldName || !newName) return;
        try {
          await api("/api/tags/rename", {
            method: "POST",
            body: JSON.stringify({ old_name: oldName, new_name: newName }),
          });
          state.currentDoc = await api(`/api/documents/${doc.id}`);
          await refreshTagsAndDocs();
          renderInspector();
          showToast(`已完成標籤改名／合併：${oldName} → ${newName}`);
        } catch (err) {
          showToast(`失敗：${err.message}`);
        }
      };

      document.getElementById("exportMdBtn").onclick = async () => {
        try {
          const res = await api("/api/export-md", { method: "POST", body: "{}" });
          showToast(`已重建 docs_md（${res.result.written_documents} 份文件）`);
        } catch (err) {
          showToast(`失敗：${err.message}`);
        }
      };
      return;
    }

    // Tab: block
    const b =
      page.blocks.find((x) => x.id === state.selectedBlockId) ||
      page.blocks.find((x) => x.block_type !== "image" && (x.effective_zh || x.text_en));

    if (!b) {
      els.inspBody.innerHTML = '<div class="card muted">本頁無可顯示的文字區塊。</div>';
      return;
    }

    els.inspBody.innerHTML = `
      <div style="margin-bottom:8px;">
        <span class="pill">#${b.reading_order}</span>
        <span class="pill">${esc(b.block_type)}</span>
        <span class="pill">bbox [${b.bbox.join(",")}]</span>
        ${b.is_edited ? '<span class="badge edited">人工修訂</span>' : ""}
      </div>

      <div class="card">
        <div class="card-head">
          <span>繁體中文譯文</span>
          <button id="copyZhBtn" class="small" type="button">複製</button>
        </div>
        ${renderContentBox(b.effective_zh, b.is_html, false)}
      </div>

      <div class="card">
        <div class="card-head">
          <span>人工校對修訂（獨立存於 text_zh_edited）</span>
        </div>
        <textarea id="zhEditor" class="editor" placeholder="直接修改此區塊繁中譯文…">${esc(b.effective_zh || "")}</textarea>
        <div class="row-actions">
          <button id="saveEditBtn" class="primary" type="button">儲存修訂</button>
          ${b.is_edited ? '<button id="revertEditBtn" class="danger" type="button">還原 AI 原譯</button>' : ""}
        </div>
      </div>

      <div class="card">
        <div class="card-head">
          <span>英文 OCR 原文</span>
          <button id="copyEnBtn" class="small" type="button">複製</button>
        </div>
        ${renderContentBox(b.text_en, b.is_html, true)}
      </div>
    `;

    document.getElementById("copyZhBtn").onclick = async () => {
      await navigator.clipboard.writeText(stripHtml(b.effective_zh));
      showToast("已複製繁中譯文");
    };
    document.getElementById("copyEnBtn").onclick = async () => {
      await navigator.clipboard.writeText(stripHtml(b.text_en));
      showToast("已複製英文原文");
    };
    document.getElementById("saveEditBtn").onclick = async () => {
      const val = document.getElementById("zhEditor").value;
      try {
        const res = await api(`/api/blocks/${b.id}`, {
          method: "PATCH",
          body: JSON.stringify({ text_zh_edited: val }),
        });
        b.text_zh_edited = res.text_zh_edited;
        b.effective_zh = res.effective_zh;
        b.is_edited = res.is_edited;
        renderStage();
        renderInspector();
        showToast("已儲存人工修訂並更新 FTS5 與 docs_md");
      } catch (err) {
        showToast(`儲存失敗：${err.message}`);
      }
    };
    const revertBtn = document.getElementById("revertEditBtn");
    if (revertBtn) {
      revertBtn.onclick = async () => {
        try {
          const res = await api(`/api/blocks/${b.id}`, {
            method: "PATCH",
            body: JSON.stringify({ text_zh_edited: null }),
          });
          b.text_zh_edited = null;
          b.effective_zh = res.effective_zh;
          b.is_edited = false;
          renderStage();
          renderInspector();
          showToast("已還原為 AI 原始譯文");
        } catch (err) {
          showToast(`還原失敗：${err.message}`);
        }
      };
    }
  }

  let searchTimer = null;
  async function runSearch() {
    const q = state.searchQuery.trim();
    if (!q) {
      state.searchHits = [];
      els.searchMeta.textContent = "";
      renderSidebarList();
      return;
    }
    const params = new URLSearchParams({ q, lang: state.searchLang, limit: "80" });
    if (state.activeTag) params.set("tag", state.activeTag);
    try {
      const res = await api(`/api/search?${params.toString()}`);
      state.searchHits = res.hits || [];
      els.searchMeta.textContent = `${res.count} 筆`;
      renderSidebarList();
    } catch (err) {
      els.searchMeta.textContent = "查詢失敗";
      showToast(err.message);
    }
  }

  async function goPageDelta(delta) {
    if (!state.currentDoc) return;
    const nextIdx = state.currentPageIndex + delta;
    if (nextIdx >= 0 && nextIdx < state.currentDoc.pages.length) {
      state.currentPageIndex = nextIdx;
      state.selectedBlockId = null;
      await loadCurrentPage();
      return;
    }
    // 跨文件翻頁
    const curDocPos = state.documents.findIndex((d) => d.id === state.currentDoc.id);
    if (delta > 0 && curDocPos >= 0 && curDocPos + 1 < state.documents.length) {
      await openDocument(state.documents[curDocPos + 1].id, 0, null);
    } else if (delta < 0 && curDocPos > 0) {
      const prevDoc = state.documents[curDocPos - 1];
      await openDocument(prevDoc.id, Math.max(0, prevDoc.page_count - 1), null);
    }
  }

  // Event bindings
  els.searchInput.addEventListener("input", (e) => {
    state.searchQuery = e.target.value;
    clearTimeout(searchTimer);
    searchTimer = setTimeout(runSearch, 200);
  });

  document.querySelectorAll('input[name="searchLang"]').forEach((radio) => {
    radio.addEventListener("change", (e) => {
      state.searchLang = e.target.value;
      if (state.searchQuery.trim()) runSearch();
    });
  });

  els.navTagsBtn.onclick = () => {
    state.navMode = "tags";
    els.navTagsBtn.classList.add("active");
    els.navTreeBtn.classList.remove("active");
    renderTagCloud();
    renderSidebarList();
  };

  els.navTreeBtn.onclick = () => {
    state.navMode = "tree";
    els.navTreeBtn.classList.add("active");
    els.navTagsBtn.classList.remove("active");
    renderTagCloud();
    renderSidebarList();
  };

  els.prevPageBtn.onclick = () => goPageDelta(-1);
  els.nextPageBtn.onclick = () => goPageDelta(1);
  els.pageSelect.onchange = async (e) => {
    state.currentPageIndex = Number(e.target.value);
    state.selectedBlockId = null;
    await loadCurrentPage();
  };

  els.viewModeBtn.onclick = () => {
    state.viewMode = state.viewMode === "single" ? "side" : "single";
    renderStage();
  };

  els.overlayModeBtn.onclick = () => {
    state.overlayMode = state.overlayMode === "zh" ? "box" : state.overlayMode === "box" ? "orig" : "zh";
    renderStage();
  };

  els.zoomFitBtn.onclick = () => {
    state.zoom = "fit";
    renderStage();
  };
  els.zoomOutBtn.onclick = () => {
    const cur = typeof state.zoom === "number" ? state.zoom : 1.0;
    state.zoom = Math.max(0.5, Number((cur - 0.15).toFixed(2)));
    renderStage();
  };
  els.zoomInBtn.onclick = () => {
    const cur = typeof state.zoom === "number" ? state.zoom : 1.0;
    state.zoom = Math.min(2.5, Number((cur + 0.15).toFixed(2)));
    renderStage();
  };

  els.toggleInspectorBtn.onclick = () => {
    els.inspector.classList.toggle("collapsed");
  };

  document.querySelectorAll(".insp-tab").forEach((el) => {
    el.onclick = () => {
      state.inspectorTab = el.dataset.tab;
      syncInspectorTabs();
      renderInspector();
    };
  });

  window.addEventListener("keydown", (e) => {
    const tag = document.activeElement?.tagName;
    if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
    if (e.key === "ArrowLeft") {
      e.preventDefault();
      goPageDelta(-1);
    } else if (e.key === "ArrowRight") {
      e.preventDefault();
      goPageDelta(1);
    } else if (e.key === " ") {
      e.preventDefault();
      if (state.viewMode === "single") {
        state.overlayMode = state.overlayMode === "zh" ? "orig" : "zh";
        renderStage();
      }
    } else if (e.key === "v" || e.key === "V") {
      e.preventDefault();
      state.viewMode = state.viewMode === "single" ? "side" : "single";
      renderStage();
    }
  });

  loadInitial().catch((err) => {
    els.stage.innerHTML = `<div class="muted" style="padding:24px;">載入失敗：${esc(err.message)}</div>`;
  });
})();
