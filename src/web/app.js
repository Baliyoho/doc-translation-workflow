(() => {
  "use strict";

  const state = {
    stats: null,
    tags: [],
    folderTags: [],
    naraTags: [],
    documents: [],
    activeTag: null, // { id: number, name: string, kind: "nara" } | "__unclassified__" | null
    collapsedNaraIds: new Set(), // NARA 分類樹收合中的節點 ID
    navMode: "tags", // "tags" | "tree"
    expandedTreePaths: new Set(), // 目錄樹展開中的資料夾路徑
    treeInitialized: false,
    searchQuery: "",
    searchLang: "all",
    searchHits: [],
    currentDoc: null,
    currentPageIndex: 0,
    currentPageData: null,
    selectedBlockId: null,
    hoveredBlockId: null,
    viewMode: "single", // "single" | "side"
    overlayMode: "zh", // "zh" | "orig"
    zoom: "fit", // "fit" | number (e.g. 1.0, 1.25)
    fontScale: 1.0, // 使用者微調覆蓋中文字級倍率
    naraTagEditMode: false, // NARA分類平常唯讀，點「⋯」才進入編輯
    naraStatusLegendOpen: false, // 點擊狀態圓點展開四種查證狀態說明
    folderTagEditMode: false, // 資料夾標籤平常唯讀，點「⋯」才進入編輯
    readOnly: false, // 由後端 /api/stats read_only 決定
  };

  const els = {
    sidebar: document.getElementById("sidebar"),
    sidebarResizer: document.getElementById("sidebarResizer"),
    tagCloudResizer: document.getElementById("tagCloudResizer"),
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
    viewSingleBtn: document.getElementById("viewSingleBtn"),
    viewSideBtn: document.getElementById("viewSideBtn"),
    overlayModeBtn: document.getElementById("overlayModeBtn"),
    fontDownBtn: document.getElementById("fontDownBtn"),
    fontUpBtn: document.getElementById("fontUpBtn"),
    fontScaleLabel: document.getElementById("fontScaleLabel"),
    zoomFitBtn: document.getElementById("zoomFitBtn"),
    zoomOutBtn: document.getElementById("zoomOutBtn"),
    zoomInBtn: document.getElementById("zoomInBtn"),
    zoomLabel: document.getElementById("zoomLabel"),
    toggleInspectorBtn: document.getElementById("toggleInspectorBtn"),
    stage: document.getElementById("stage"),
    inspector: document.getElementById("inspector"),
    inspHeader: document.getElementById("inspHeader"),
    inspBody: document.getElementById("inspBody"),
    inspFooter: document.getElementById("inspFooter"),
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

  function effectiveCharLen(str) {
    let units = 0;
    for (const ch of str) {
      units += /[\u3000-\u9fff\uf900-\ufaff\uff00-\uffef]/.test(ch) ? 1.0 : 0.56;
    }
    return Math.max(1, units);
  }

  function fitBoxFontSize(box, text, isTable, imgW, imgH, bbox) {
    const [y1, x1, y2, x2] = bbox;
    const pxW = Math.max(18, ((x2 - x1) / 1000) * imgW - 8);
    const pxH = Math.max(14, ((y2 - y1) / 1000) * imgH - 3);
    const userMult = state.fontScale;

    if (isTable) {
      const baseTbl = Math.max(10.5, Math.min(16, imgW * 0.017)) * userMult;
      let sz = baseTbl;
      box.style.fontSize = sz.toFixed(1) + "px";
      for (let i = 0; i < 6 && box.scrollHeight > box.clientHeight + 3 && sz > 9; i++) {
        sz = Math.max(9, sz * 0.92);
        box.style.fontSize = sz.toFixed(1) + "px";
      }
      return;
    }

    const lines = String(text || "").split("\n").filter((l) => l.trim().length > 0);
    const lineCount = Math.max(1, lines.length);
    const totalUnits = lines.reduce((acc, l) => acc + effectiveCharLen(l), 0);
    const maxLineUnits = Math.max(...lines.map((l) => effectiveCharLen(l)), 1);

    // 依實際像素框面積與顯式行數估算貼近英文原稿的起始字級
    const areaSz = Math.sqrt((pxW * pxH) / (totalUnits * 1.24)) * 1.08;
    const heightCap = (pxH / (lineCount * 1.18)) * 0.98;
    const singleLineCap = lineCount <= 2 ? (pxW / maxLineUnits) * 1.08 : Infinity;
    const pageNormCap = Math.max(18, Math.min(34, imgW * 0.038));

    let sz = Math.min(areaSz, heightCap, singleLineCap, pageNormCap) * userMult;
    const minSz = Math.max(10, Math.min(13, imgW * 0.014)) * Math.min(1.15, userMult);
    const maxSz = Math.max(20, imgW * 0.042) * userMult;
    sz = Math.max(minSz, Math.min(maxSz, sz));

    box.style.fontSize = sz.toFixed(1) + "px";

    // 若使用者未主動放大超過 100%，用真實 DOM 測量微調確保段落不溢出且盡量填滿框體
    if (userMult <= 1.05) {
      let guard = 0;
      while (box.scrollHeight > box.clientHeight + 2 && sz > 10 && guard < 12) {
        sz *= 0.93;
        box.style.fontSize = sz.toFixed(1) + "px";
        guard++;
      }
    }
  }

  function refitOverlayFonts(wrap) {
    const img = wrap.querySelector("img");
    if (!img) return;
    const imgW = img.clientWidth;
    const imgH = img.clientHeight;
    if (!imgW || !imgH) return;
    const boxes = [...wrap.querySelectorAll(".blk.filled")];
    for (const box of boxes) {
      const bbox = JSON.parse(box.dataset.bbox || "[0,0,0,0]");
      placeBox(box, bbox);
      const isTable = box.classList.contains("t-table");
      fitBoxFontSize(box, box.dataset.rawZh || box.textContent || "", isTable, imgW, imgH, bbox);
    }
    growClippedBoxes(boxes, imgW, imgH);
  }

  function placeBox(box, [y1, x1, y2, x2]) {
    box.style.top = `${y1 / 10}%`;
    box.style.left = `${x1 / 10}%`;
    box.style.height = `${Math.max(1.0, (y2 - y1) / 10)}%`;
    box.style.width = `${Math.max(1.0, (x2 - x1) / 10)}%`;
  }

  const isClipped = (box) => box.scrollHeight > box.clientHeight + 1;

  // 原稿行高常低於中文可讀字級所需高度：放不下的框先借用周圍空白（右、下、上），
  // 再把字縮到 MIN_GROW_FONT，最後才允許蓋到鄰框（滑過時該框會移到最上層）。
  const MIN_GROW_FONT = 8;
  function growClippedBoxes(boxes, imgW, imgH) {
    const GAP = 1;
    const rects = new Map(
      boxes.map((b) => [b, { x: b.offsetLeft, y: b.offsetTop, w: b.offsetWidth, h: b.offsetHeight }])
    );
    const orig = new Map([...rects].map(([b, r]) => [b, { ...r }]));
    const todo = boxes.filter(isClipped).sort((a, b) => rects.get(a).y - rects.get(b).y);

    for (const box of todo) {
      const r = rects.get(box);
      const others = boxes.filter((b) => b !== box).map((b) => rects.get(b));
      const apply = () => {
        box.style.left = `${(r.x / imgW) * 100}%`;
        box.style.top = `${(r.y / imgH) * 100}%`;
        box.style.width = `${(r.w / imgW) * 100}%`;
        box.style.height = `${(r.h / imgH) * 100}%`;
      };
      const needH = () => Math.ceil(box.scrollHeight + box.offsetHeight - box.clientHeight) + 1;

      // 往右：只有窄到需要折行的框才加寬，最多到同一橫帶的下一個框
      const growRight = () => {
        let limit = Math.max(r.x + r.w, imgW * 0.98);
        for (const o of others) {
          if (o.x >= r.x + r.w - 2 && o.y < r.y + r.h && o.y + o.h > r.y) limit = Math.min(limit, o.x - GAP);
        }
        if (limit <= r.x + r.w) return;
        box.style.whiteSpace = "pre";
        const natural = box.scrollWidth + box.offsetWidth - box.clientWidth + 1;
        box.style.whiteSpace = "";
        if (natural > r.w) {
          r.w = Math.min(natural, limit - r.x);
          apply();
        }
      };

      // 往下、再往上：只用沒有其他框的空白
      const growVertical = () => {
        const need = needH();
        if (need <= r.h) return;
        let floor = imgH;
        let ceil = 0;
        for (const o of others) {
          if (o.x >= r.x + r.w || o.x + o.w <= r.x) continue;
          if (o.y >= r.y + r.h / 2) floor = Math.min(floor, o.y - GAP);
          else if (o.y + o.h <= r.y + r.h / 2) ceil = Math.max(ceil, o.y + o.h + GAP);
        }
        const bottom = Math.max(r.y + r.h, Math.min(floor, r.y + need));
        const top = Math.min(r.y, Math.max(ceil, bottom - need));
        r.y = top;
        r.h = bottom - top;
        apply();
      };

      const isTable = box.classList.contains("t-table");
      if (!isTable) growRight();
      growVertical();
      let sz = parseFloat(box.style.fontSize);
      while (isClipped(box) && state.fontScale <= 1.05 && sz > MIN_GROW_FONT) {
        sz = Math.max(MIN_GROW_FONT, sz - 0.5);
        box.style.fontSize = sz.toFixed(1) + "px";
        growVertical();
      }
      if (isClipped(box)) {
        r.h = Math.min(imgH, needH());
        r.y = Math.max(0, Math.min(r.y, imgH - r.h));
        apply();
      }
    }
    if (todo.length) nudgeOverlaps(boxes, rects, orig, imgH);
  }

  // 長高後壓到下一框時，讓下一框收掉多餘留白或小幅下移；原稿本來就相疊的（印章、表內標籤）不動
  function nudgeOverlaps(boxes, rects, orig, imgH) {
    const MAX_DRIFT = 12;
    const overlapY = (a, b) =>
      Math.min(a.x + a.w, b.x + b.w) - Math.max(a.x, b.x) > 4
        ? Math.min(a.y + a.h, b.y + b.h) - Math.max(a.y, b.y)
        : 0;
    const sorted = [...boxes].sort((a, b) => orig.get(a).y - orig.get(b).y);
    sorted.forEach((box, i) => {
      const r = rects.get(box);
      const o = orig.get(box);
      let push = 0;
      for (const prev of sorted.slice(0, i)) {
        const p = rects.get(prev);
        if (overlapY(orig.get(prev), o) > 4 || p.y > r.y) continue;
        if (overlapY(p, r) > 1) push = Math.max(push, p.y + p.h - r.y);
      }
      if (!push) return;
      const top = r.y + push;
      if (top - o.y > MAX_DRIFT) return;
      box.style.height = "0px";
      const need = box.scrollHeight + box.offsetHeight - box.clientHeight + 1;
      const h = Math.min(r.h, Math.max(need, r.h - push));
      if (top + h <= imgH) {
        r.y = top;
        r.h = h;
        box.style.top = `${(r.y / imgH) * 100}%`;
      }
      box.style.height = `${(r.h / imgH) * 100}%`;
    });
  }

  let activeResizeObservers = [];
  function clearResizeObservers() {
    for (const ro of activeResizeObservers) ro.disconnect();
    activeResizeObservers = [];
  }

  async function loadInitial() {
    const [stats, tagsRes, docsRes] = await Promise.all([
      api("/api/stats"),
      api("/api/tags"),
      api("/api/documents"),
    ]);
    state.stats = stats;
    state.readOnly = Boolean(stats.read_only);
    document.body.classList.toggle("read-only", state.readOnly);
    state.tags = tagsRes.tags || [];
    state.folderTags = tagsRes.folder || state.tags.filter((t) => t.kind === "folder");
    state.naraTags = tagsRes.nara || state.tags.filter((t) => t.kind === "nara");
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
    state.readOnly = Boolean(stats.read_only);
    document.body.classList.toggle("read-only", state.readOnly);
    state.tags = tagsRes.tags || [];
    state.folderTags = tagsRes.folder || state.tags.filter((t) => t.kind === "folder");
    state.naraTags = tagsRes.nara || state.tags.filter((t) => t.kind === "nara");
    state.documents = docsRes.documents || [];
    if (
      state.activeTag &&
      state.activeTag !== "__unclassified__" &&
      !state.tags.some((t) => t.id === state.activeTag.id)
    ) {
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

  function orderFolderTagsHierarchically(items) {
    // 依父子樹前序走訪排序（同層自然排序），確保 L2 緊接在所屬 L1 底下、L3 緊接在所屬 L2 底下
    const byId = new Map(items.map((t) => [t.id, t]));
    const childrenMap = new Map();
    const roots = [];
    for (const t of items) {
      const pid = t.parent_id && byId.has(t.parent_id) ? t.parent_id : null;
      if (pid === null) {
        roots.push(t);
      } else {
        if (!childrenMap.has(pid)) childrenMap.set(pid, []);
        childrenMap.get(pid).push(t);
      }
    }
    const out = [];
    const visit = (nodes, depth) => {
      nodes.sort((a, b) => naturalCmp(a.name, b.name));
      for (const n of nodes) {
        out.push({ tag: n, depth });
        const ch = childrenMap.get(n.id);
        if (ch && ch.length) visit(ch, depth + 1);
      }
    };
    visit(roots, 0);
    return out;
  }

  function getNaraLevelMeta(level) {
    if (level === 1) return { badge: "RG", cls: "nara-lvl-1", title: "全宗 (Record Group)" };
    if (level === 2) return { badge: "系列", cls: "nara-lvl-2", title: "系列 (Series)" };
    if (level === 3) return { badge: "箱號", cls: "nara-lvl-3", title: "箱號 (Box)" };
    return { badge: "案卷", cls: "nara-lvl-4", title: "案卷 (File Unit)" };
  }

  function splitNaraTagName(name, level) {
    const raw = String(name || "").trim();
    if (level === 1 || level === 2) {
      const m = raw.match(/^([^｜|]+)[｜|](.+)$/);
      if (m) {
        return { code: m[1].trim(), title: m[2].trim() };
      }
    }
    return { code: raw, title: "" };
  }

  function renderTagCloud() {
    els.tagCloud.innerHTML = "";
    if (state.navMode !== "tags") {
      els.tagCloud.style.display = "none";
      if (els.tagCloudResizer) els.tagCloudResizer.style.display = "none";
      return;
    }
    els.tagCloud.style.display = "flex";
    if (els.tagCloudResizer) els.tagCloudResizer.style.display = "block";

    const unclassifiedCount = state.documents.filter(
      (d) => !(d.tags || []).some((t) => t.kind === "nara")
    ).length;

    const topRow = document.createElement("div");
    topRow.className = "tag-chip-row";

    const all = document.createElement("span");
    all.className = "tag-chip" + (!state.activeTag ? " active" : "");
    all.textContent = `全部 (${state.documents.length})`;
    all.onclick = () => {
      state.activeTag = null;
      renderTagCloud();
      renderSidebarList();
      if (state.searchQuery.trim()) runSearch();
    };
    topRow.appendChild(all);

    if (unclassifiedCount > 0) {
      const unc = document.createElement("span");
      unc.className = "tag-chip" + (state.activeTag === "__unclassified__" ? " active" : "");
      unc.textContent = `未分類 (${unclassifiedCount})`;
      unc.title = "尚未推斷出 NARA 歸檔座標的文件";
      unc.onclick = () => {
        state.activeTag = state.activeTag === "__unclassified__" ? null : "__unclassified__";
        renderTagCloud();
        renderSidebarList();
        if (state.searchQuery.trim()) runSearch();
      };
      topRow.appendChild(unc);
    }
    els.tagCloud.appendChild(topRow);

    if (!state.naraTags.length) {
      const empty = document.createElement("div");
      empty.className = "muted";
      empty.style.fontSize = "11px";
      empty.style.padding = "2px 2px 4px";
      empty.textContent = "尚未建立 NARA 分類";
      els.tagCloud.appendChild(empty);
      return;
    }

    const parentHasChildren = new Set();
    for (const t of state.naraTags) {
      if (t.parent_id) parentHasChildren.add(t.parent_id);
    }

    const list = document.createElement("div");
    list.className = "folder-tag-list nara-tree-list";

    for (const { tag: t, depth } of orderFolderTagsHierarchically(state.naraTags)) {
      const hiddenByAncestor = (t.ancestor_ids || []).some((aid) => state.collapsedNaraIds.has(aid));
      if (hiddenByAncestor) continue;

      const hasCh = parentHasChildren.has(t.id);
      const isCollapsed = state.collapsedNaraIds.has(t.id);
      const isAct = state.activeTag && state.activeTag !== "__unclassified__" && state.activeTag.id === t.id;
      const lvlNum = t.level || depth + 1;
      const lvlMeta = getNaraLevelMeta(lvlNum);
      const { code: naraCode, title: naraTitle } = splitNaraTagName(t.name, lvlNum);
      const hasSub = Boolean(naraTitle);

      const row = document.createElement("div");
      row.className = "folder-tag-item nara-tag-item" + (hasSub ? " has-sub" : "") + (isAct ? " active" : "");
      row.style.paddingLeft = `${4 + depth * 12}px`;
      row.title = `${lvlMeta.title}：${t.path || t.name}（${t.doc_count} 份文件）`;

      const toggle = document.createElement("span");
      toggle.className = "nara-caret" + (hasCh ? (isCollapsed ? "" : " open") : " leaf");
      toggle.innerHTML = hasCh ? ICON_CHEVRON : '<span class="folder-tag-branch">└</span>';
      if (hasCh) {
        toggle.title = isCollapsed ? "展開子層" : "收合子層";
        toggle.onclick = (e) => {
          e.stopPropagation();
          if (state.collapsedNaraIds.has(t.id)) state.collapsedNaraIds.delete(t.id);
          else state.collapsedNaraIds.add(t.id);
          renderTagCloud();
        };
      }

      const badge = document.createElement("span");
      badge.className = `lvl-badge ${lvlMeta.cls}`;
      badge.textContent = lvlMeta.badge;

      const nameEl = document.createElement("span");
      nameEl.className = hasSub ? "folder-tag-name nara-tag-code" : "folder-tag-name";
      nameEl.textContent = naraCode;

      const cntEl = document.createElement("span");
      cntEl.className = "folder-tag-cnt";
      cntEl.textContent = String(t.doc_count);

      if (hasSub) {
        const mainLine = document.createElement("div");
        mainLine.className = "nara-tag-main";
        mainLine.appendChild(toggle);
        mainLine.appendChild(badge);
        mainLine.appendChild(nameEl);
        mainLine.appendChild(cntEl);

        const subLine = document.createElement("div");
        subLine.className = "nara-tag-sub";
        subLine.textContent = naraTitle;

        row.appendChild(mainLine);
        row.appendChild(subLine);
      } else {
        row.appendChild(toggle);
        row.appendChild(badge);
        row.appendChild(nameEl);
        row.appendChild(cntEl);
      }

      row.onclick = () => {
        state.activeTag = isAct ? null : { id: t.id, name: t.name, kind: "nara" };
        renderTagCloud();
        renderSidebarList();
        if (state.searchQuery.trim()) runSearch();
      };
      list.appendChild(row);
    }

    els.tagCloud.appendChild(list);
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
          <div class="search-hit-head">${esc(h.doc_title)} · 第 ${h.page_index} 頁</div>
          ${zhSnippet ? `<div class="search-hit-body">${highlightText(zhSnippet, state.searchQuery)}</div>` : ""}
          ${enSnippet ? `<div class="search-hit-en">${highlightText(enSnippet, state.searchQuery)}</div>` : ""}
        `;
        div.onclick = async () => {
          await openDocument(h.document_id, h.page_index - 1, h.block_id);
        };
        els.sidebarList.appendChild(div);
      }
      return;
    }

    const filtered = state.documents.filter((d) => {
      if (!state.activeTag) return true;
      if (state.activeTag === "__unclassified__") {
        return !(d.tags || []).some((t) => t.kind === "nara");
      }
      return d.tags.some((t) => t.id === state.activeTag.id);
    });

    if (filtered.length === 0) {
      els.sidebarList.innerHTML = '<div class="muted" style="padding:12px;">此分類尚無文件。</div>';
      return;
    }

    if (state.navMode === "tree") {
      renderDirectoryTree(filtered);
      return;
    }

    for (const d of filtered) {
      els.sidebarList.appendChild(buildDocItem(d));
    }
  }

  const ICON_CHEVRON =
    '<svg width="10" height="10" viewBox="0 0 10 10" fill="none"><path d="M3.2 2L6.8 5L3.2 8" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/></svg>';
  const ICON_FOLDER =
    '<svg width="15" height="15" viewBox="0 0 16 16" fill="none"><path d="M1.5 4.2C1.5 3.26 2.26 2.5 3.2 2.5H6.1L7.4 4H12.8C13.74 4 14.5 4.76 14.5 5.7V11.8C14.5 12.74 13.74 13.5 12.8 13.5H3.2C2.26 13.5 1.5 12.74 1.5 11.8V4.2Z" fill="#56b4f9"/></svg>';
  const ICON_DOC =
    '<svg width="14" height="14" viewBox="0 0 16 16" fill="none"><path d="M3.5 1.8C3.5 1.36 3.86 1 4.3 1H9.6L12.5 3.9V14.2C12.5 14.64 12.14 15 11.7 15H4.3C3.86 15 3.5 14.64 3.5 14.2V1.8Z" fill="#e2e8f0"/><path d="M9.5 1V4H12.5" fill="#94a3b8"/><path d="M5.5 7H10.5M5.5 9.5H10.5M5.5 12H8.5" stroke="#64748b" stroke-width="1.1" stroke-linecap="round"/></svg>';

  function naturalCmp(a, b) {
    return a.localeCompare(b, "zh-Hant", { numeric: true, sensitivity: "base" });
  }

  function getDocFolderBranches(doc) {
    // 直接依該文件啟用的資料夾標籤之 parent_id 父子鏈決定目錄樹路徑（取葉節點完整路徑）
    const fTags = (doc.tags || []).filter((t) => t.kind === "folder" && !t.removed);
    if (!fTags.length) return [[]];

    const ancestorSet = new Set();
    for (const t of fTags) {
      for (const ancId of t.ancestor_ids || []) ancestorSet.add(ancId);
      if (t.parent_id) ancestorSet.add(t.parent_id);
    }
    const leaves = fTags.filter((t) => !ancestorSet.has(t.id));
    const targets = leaves.length ? leaves : fTags;
    return targets.map((t) => (t.path_parts && t.path_parts.length ? t.path_parts : [t.name]));
  }

  function getDocLeafLabel(doc) {
    if (doc.group_key) {
      return doc.group_key === "__unprefixed__" ? "未分組" : doc.group_key;
    }
    const parts = (doc.source_rel_path || "").split("/").filter(Boolean);
    return parts[parts.length - 1] || doc.title;
  }

  function buildFolderTree(docs) {
    const root = { name: "", path: "", folders: new Map(), docs: [] };
    const allFolderPaths = [];

    for (const d of docs) {
      const leafLabel = getDocLeafLabel(d);
      const branches = getDocFolderBranches(d);

      for (const folderParts of branches) {
        let node = root;
        let acc = "";
        for (const seg of folderParts) {
          acc = acc ? `${acc}/${seg}` : seg;
          if (!node.folders.has(seg)) {
            node.folders.set(seg, { name: seg, path: acc, folders: new Map(), docs: [] });
            allFolderPaths.push(acc);
          }
          node = node.folders.get(seg);
        }
        node.docs.push({ doc: d, label: leafLabel });
      }
    }

    return { root, allFolderPaths };
  }

  function expandAncestorsForDoc(doc) {
    if (!doc) return;
    for (const folderParts of getDocFolderBranches(doc)) {
      let acc = "";
      for (const seg of folderParts) {
        acc = acc ? `${acc}/${seg}` : seg;
        state.expandedTreePaths.add(acc);
      }
    }
  }

  function renderDirectoryTree(docs) {
    const { root, allFolderPaths } = buildFolderTree(docs);

    if (!state.treeInitialized) {
      // 預設展開最上層資料夾與目前開啟文件的所有上層路徑
      for (const child of root.folders.values()) {
        state.expandedTreePaths.add(child.path);
      }
      expandAncestorsForDoc(state.currentDoc);
      state.treeInitialized = true;
    }

    const bar = document.createElement("div");
    bar.className = "tree-toolbar";
    const expAllBtn = document.createElement("button");
    expAllBtn.type = "button";
    expAllBtn.textContent = "全部展開";
    expAllBtn.onclick = () => {
      for (const p of allFolderPaths) state.expandedTreePaths.add(p);
      renderSidebarList();
    };
    const colAllBtn = document.createElement("button");
    colAllBtn.type = "button";
    colAllBtn.textContent = "全部收合";
    colAllBtn.onclick = () => {
      state.expandedTreePaths.clear();
      renderSidebarList();
    };
    bar.appendChild(expAllBtn);
    bar.appendChild(colAllBtn);
    els.sidebarList.appendChild(bar);

    const frag = document.createDocumentFragment();

    function appendNode(node, depth) {
      const sortedFolders = Array.from(node.folders.values()).sort((a, b) => naturalCmp(a.name, b.name));
      for (const folder of sortedFolders) {
        const isOpen = state.expandedTreePaths.has(folder.path);
        const row = document.createElement("div");
        row.className = "tree-row";
        row.style.paddingLeft = `${6 + depth * 14}px`;
        row.title = folder.path;
        row.innerHTML = `
          <span class="tree-chev${isOpen ? " open" : ""}">${ICON_CHEVRON}</span>
          <span class="tree-icon">${ICON_FOLDER}</span>
          <span class="tree-label">${esc(folder.name)}</span>
        `;
        row.onclick = () => {
          if (state.expandedTreePaths.has(folder.path)) {
            state.expandedTreePaths.delete(folder.path);
          } else {
            state.expandedTreePaths.add(folder.path);
          }
          renderSidebarList();
        };
        frag.appendChild(row);
        if (isOpen) {
          appendNode(folder, depth + 1);
        }
      }

      const sortedDocs = [...node.docs].sort((a, b) => naturalCmp(a.label, b.label));
      for (const entry of sortedDocs) {
        const d = entry.doc;
        const isActive = state.currentDoc && state.currentDoc.id === d.id;
        const row = document.createElement("div");
        row.className = "tree-row" + (isActive ? " active" : "");
        row.style.paddingLeft = `${6 + depth * 14}px`;
        row.title = `${d.title}（${d.page_count} 頁）`;
        row.innerHTML = `
          <span class="tree-chev empty">${ICON_CHEVRON}</span>
          <span class="tree-icon">${ICON_DOC}</span>
          <span class="tree-label">${esc(entry.label)}</span>
          <span class="tree-meta">${d.page_count}頁</span>
        `;
        row.onclick = () => openDocument(d.id, 0, null);
        frag.appendChild(row);
      }
    }

    appendNode(root, 0);
    els.sidebarList.appendChild(frag);
  }

  function buildDocItem(d) {
    const div = document.createElement("div");
    const isActive = state.currentDoc && state.currentDoc.id === d.id;
    div.className = "doc-item" + (isActive ? " active" : "");
    const tagPreview = d.tags.slice(0, 2).map((t) => t.name).join(" · ");
    div.innerHTML = `
      <div class="doc-item-title">${esc(d.title)}</div>
      <div class="doc-item-meta">${d.page_count} 頁${tagPreview ? " · " + esc(tagPreview) : ""}</div>
    `;
    div.onclick = () => openDocument(d.id, 0, null);
    return div;
  }

  async function openDocument(docId, pageIdx = 0, selectBlockId = null) {
    if (!state.currentDoc || state.currentDoc.id !== docId) {
      state.currentDoc = await api(`/api/documents/${docId}`);
      state.naraTagEditMode = false;
      state.naraStatusLegendOpen = false;
      state.folderTagEditMode = false;
      expandAncestorsForDoc(state.currentDoc);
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
      opt.value = String(idx);
      opt.textContent = `第 ${p.page_index}/${state.currentDoc.pages.length} 頁`;
      if (idx === state.currentPageIndex) opt.selected = true;
      els.pageSelect.appendChild(opt);
    });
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
      head.innerHTML = `<span class="badge zh">繁體中文動態疊層</span><span>可直接選取複製譯文</span>`;
    } else {
      const modeBadge =
        state.overlayMode === "zh"
          ? '<span class="badge zh">中文層疊</span>'
          : '<span class="badge en">原圖</span>';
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

      for (const b of page.blocks) {
        const box = document.createElement("div");
        box.dataset.blockId = String(b.id);
        box.dataset.bbox = JSON.stringify(b.bbox);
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
        placeBox(box, b.bbox);

        if (fillZh && !isImg) {
          box.dataset.rawZh = effZh;
          if (b.is_html && effZh.toLowerCase().includes("<table")) {
            box.innerHTML = sanitizeTableHtml(effZh);
          } else {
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
          renderStage();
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

    const scheduleFit = () => requestAnimationFrame(() => refitOverlayFonts(wrap));
    img.addEventListener("load", scheduleFit);
    if (img.complete && img.naturalWidth > 0) scheduleFit();
    if (typeof ResizeObserver !== "undefined") {
      const ro = new ResizeObserver(() => refitOverlayFonts(wrap));
      ro.observe(img);
      activeResizeObservers.push(ro);
    }

    return pane;
  }

  function renderStage() {
    const page = state.currentPageData;
    if (!page) return;
    clearResizeObservers();
    els.stage.innerHTML = "";
    els.stage.className = "stage " + (state.viewMode === "side" ? "mode-side" : "mode-single");

    if (state.viewMode === "side") {
      els.stage.appendChild(buildPane(page, "orig"));
      els.stage.appendChild(buildPane(page, "zh"));
    } else {
      els.stage.appendChild(buildPane(page, "single"));
    }

    const isSide = state.viewMode === "side";
    if (els.viewSingleBtn) {
      els.viewSingleBtn.classList.toggle("active", !isSide);
      els.viewSingleBtn.setAttribute("aria-pressed", !isSide ? "true" : "false");
    }
    if (els.viewSideBtn) {
      els.viewSideBtn.classList.toggle("active", isSide);
      els.viewSideBtn.setAttribute("aria-pressed", isSide ? "true" : "false");
    }
    els.overlayModeBtn.textContent =
      state.overlayMode === "zh" ? "中文層疊" : "原圖";
    els.overlayModeBtn.disabled = state.viewMode === "side";
    els.zoomLabel.textContent = state.zoom === "fit" ? "適高" : `${Math.round(state.zoom * 100)}%`;
    els.fontScaleLabel.textContent = `字${Math.round(state.fontScale * 100)}%`;
  }

  function renderInspector() {
    const doc = state.currentDoc;
    if (!doc) return;

    const folderName = (doc.source_rel_path || "").split("/").filter(Boolean).pop() || doc.title;
    els.inspHeader.textContent = folderName;
    els.inspHeader.title = doc.source_rel_path || doc.title;
    els.inspFooter.textContent = `SN ${doc.doc_code}`;

    const page = state.currentPageData;
    const imgLocation = (page && page.media_rel_path) ? page.media_rel_path : doc.source_rel_path;

    const activeFolderRaw = doc.tags.filter((t) => t.kind === "folder" && !t.removed);
    const activeFolderOrdered = orderFolderTagsHierarchically(activeFolderRaw);
    const removedFolder = doc.tags
      .filter((t) => t.kind === "folder" && t.removed)
      .sort((a, b) => (a.level || 1) - (b.level || 1) || naturalCmp(a.name, b.name));

    const allFoldersOrdered = orderFolderTagsHierarchically(state.folderTags);
    const deepestActiveFolder = activeFolderRaw.reduce(
      (best, t) => (!best || (t.level || 1) > (best.level || 1) ? t : best),
      null
    );

    const buildParentOptions = (selectedPid, excludeTagId = null) => {
      const opts = [`<option value=""${!selectedPid ? " selected" : ""}>頂層（L1）</option>`];
      for (const { tag: ft } of allFoldersOrdered) {
        if (excludeTagId !== null && (ft.id === excludeTagId || (ft.ancestor_ids || []).includes(excludeTagId))) {
          continue;
        }
        const label = `L${ft.level} ${ft.path || ft.name}`;
        opts.push(
          `<option value="${ft.id}"${selectedPid === ft.id ? " selected" : ""}>${esc(label)}</option>`
        );
      }
      return opts.join("");
    };

    const editingNara = !state.readOnly && state.naraTagEditMode;
    const editingFolder = !state.readOnly && state.folderTagEditMode;
    let nara = doc.nara || null;
    if (!nara && doc.metadata_json) {
      try {
        const parsedMeta = JSON.parse(doc.metadata_json);
        if (parsedMeta && typeof parsedMeta.nara === "object" && parsedMeta.nara) {
          nara = parsedMeta.nara;
        }
      } catch (_) {}
    }
    nara = nara || {};

    const statusItems = [
      {
        key: "verified",
        label: "官網已核實",
        cls: "is-verified",
        desc: "已與 NARA Catalog 核對，重跑歸類不覆蓋",
      },
      {
        key: "manual",
        label: "人工編修",
        cls: "is-manual",
        desc: "已手動修改並受保護，重跑歸類不覆蓋",
      },
      {
        key: "inferred",
        label: "路徑推斷",
        cls: "is-inferred",
        desc: "由資料夾路徑自動推測，尚未上官網核實",
      },
      {
        key: "",
        label: "未分類",
        cls: "is-empty",
        desc: "尚未設定 NARA 著錄資料",
      },
    ];
    const currentStatusKey = statusItems.some((s) => s.key === (nara.verification_status || ""))
      ? (nara.verification_status || "")
      : "";
    const statusMeta = statusItems.find((s) => s.key === currentStatusKey) || statusItems[statusItems.length - 1];
    const statusTip = `查證狀態：${statusMeta.label}（點擊展開四種狀態說明）`;
    const legendOpen = state.naraStatusLegendOpen;
    const statusLegendHtml = statusItems
      .map((s) => {
        const isCurrent = s.key === currentStatusKey;
        return `<div class="nara-status-legend-row${isCurrent ? " is-current" : ""}">
          <span class="nara-status-dot ${s.cls}" aria-hidden="true"></span>
          <div class="nara-status-legend-text">
            <span class="nara-status-legend-name">${esc(s.label)}${isCurrent ? '<span class="nara-status-current-tag">目前</span>' : ""}</span>
            <span class="nara-status-legend-desc">${esc(s.desc)}</span>
          </div>
        </div>`;
      })
      .join("");

    const fmtNaidLink = (naid) =>
      naid
        ? `<a class="nara-naid-link" href="https://catalog.archives.gov/id/${encodeURIComponent(naid)}" target="_blank" rel="noopener noreferrer" title="於 NARA Catalog 開啟 NAID ${esc(naid)}">${esc(naid)} ↗</a>`
        : "";

    const fmtCatalogCell = (naid, text) => {
      if (!naid && !text) return '<span class="muted">—</span>';
      return `${fmtNaidLink(naid)}${text ? `<span>${esc(text)}</span>` : ""}`;
    };

    const fmtCodedCatalogRow = (label, labelCls, naid, code, fullName) => {
      const c = String(code || "").trim();
      const f = String(fullName || "").trim();
      const hasDistinctFull = Boolean(c && f && !f.toUpperCase().startsWith(c.toUpperCase()));
      let primaryHtml = '<span class="muted">—</span>';
      let fullRowHtml = "";
      if (hasDistinctFull) {
        primaryHtml = `<div class="nara-val-primary"><span class="nara-val-code">${esc(c)}</span>${fmtNaidLink(naid)}</div>`;
        fullRowHtml = `<div class="nara-val-sub is-fullrow">${esc(f)}</div>`;
      } else if (c && !f) {
        primaryHtml = `<div class="nara-val-primary"><span class="nara-val-code">${esc(c)}</span>${fmtNaidLink(naid)}</div>`;
      } else if (naid && f) {
        primaryHtml = `<div class="nara-val-primary">${fmtNaidLink(naid)}</div>`;
        fullRowHtml = `<div class="nara-val-sub is-fullrow">${esc(f)}</div>`;
      } else if (f) {
        primaryHtml = "";
        fullRowHtml = `<div class="nara-val-sub is-fullrow">${esc(f)}</div>`;
      } else if (naid) {
        primaryHtml = fmtCatalogCell(naid, "");
      }
      return `<div class="nara-grid-row${fullRowHtml ? " has-fullrow" : ""}">
        <span class="nara-grid-label${labelCls ? ` ${labelCls}` : ""}">${esc(label)}</span>
        <div class="nara-grid-val">${primaryHtml}</div>
        ${fullRowHtml}
      </div>`;
    };

    const fmtPlainCell = (val) => (val ? `<span>${esc(val)}</span>` : '<span class="muted">—</span>');

    const entryDisplayText = nara.entry && nara.former_entry
      ? `${nara.entry}（舊 ${nara.former_entry}）`
      : nara.entry || (nara.former_entry ? `舊 ${nara.former_entry}` : "");
    const boxDisplayText = nara.box
      ? (/^box\b/i.test(nara.box) ? nara.box : `Box ${nara.box}`)
      : "";
    const docOrigParts = [
      nara.doc_date,
      nara.agency_file_no ? `檔號 ${nara.agency_file_no}` : "",
      nara.declass_authority,
      nara.doc_note,
    ].filter(Boolean);
    const docOrigDisplay = docOrigParts.join("｜");

    els.inspBody.innerHTML = `
      <div class="card">
        <div class="muted">頁數：${doc.page_count} 頁</div>
        <div style="margin-top:6px;"><span class="muted">圖檔位置：</span><span class="code-path">${esc(imgLocation)}</span></div>
        <div style="margin-top:6px;"><span class="muted">中文文字檔：</span><span class="code-path">${esc(doc.zh_md)}</span></div>
        <div style="margin-top:6px;"><span class="muted">英文文字檔：</span><span class="code-path">${esc(doc.en_md)}</span></div>
      </div>

      <div class="card">
        <div class="card-head">
          <div class="nara-head-left">
            <span>NARA 館藏編號</span>
            <button id="toggleNaraStatusLegendBtn" class="nara-status-dot-btn${legendOpen ? " is-open" : ""}" type="button"
              aria-expanded="${legendOpen ? "true" : "false"}" aria-controls="naraStatusLegend"
              title="${esc(statusTip)}" aria-label="${esc(statusTip)}">
              <span class="nara-status-dot ${statusMeta.cls}" aria-hidden="true"></span>
            </button>
          </div>
          <button id="toggleNaraEditBtn" class="icon-dots-btn${editingNara ? " active" : ""}" type="button"
            aria-label="${editingNara ? "取消編輯 NARA 館藏編號" : "編輯 NARA 館藏編號"}">${editingNara ? "取消" : "⋯"}</button>
        </div>
        <div id="naraStatusLegend" class="nara-status-legend"${legendOpen ? "" : " hidden"}>
          ${statusLegendHtml}
        </div>
        ${
          editingNara
            ? `<form id="editNaraForm" class="nara-edit-form">
                 <div class="nara-edit-section">
                   <div class="nara-edit-row">
                     <label for="naraStatusInput">查證狀態</label>
                     <select id="naraStatusInput" class="nara-edit-select">
                       <option value="inferred"${nara.verification_status === "inferred" ? " selected" : ""}>路徑推斷</option>
                       <option value="manual"${!nara.verification_status || nara.verification_status === "manual" ? " selected" : ""}>人工編修</option>
                       <option value="verified"${nara.verification_status === "verified" ? " selected" : ""}>官網已核實</option>
                     </select>
                   </div>
                   <div class="nara-edit-row">
                     <label for="naraRgInput">全宗/收藏集</label>
                     <div class="nara-edit-pair">
                       <input id="naraRgInput" class="nara-edit-input" type="text" value="${esc(nara.rg || "")}" placeholder="RG 59" list="naraRgHints" />
                       <input id="naraRgNameInput" class="nara-edit-input" type="text" value="${esc(nara.rg_name || "")}" placeholder="全宗/收藏集名稱" />
                     </div>
                     <datalist id="naraRgHints">
                       <option value="RG 59"></option>
                       <option value="RG 84"></option>
                       <option value="RG 469"></option>
                       <option value="RG 476"></option>
                       <option value="RG 489"></option>
                     </datalist>
                   </div>
                   <div class="nara-edit-row">
                     <label for="naraRgNaidInput">RG NAID</label>
                     <input id="naraRgNaidInput" class="nara-edit-input" type="text" value="${esc(nara.record_group_naid || "")}" placeholder="選填：純數字或 catalog 連結" />
                   </div>
                 </div>

                 <div class="nara-edit-section">
                   <div class="nara-group-title is-catalog">官方目錄（Catalog）</div>
                   <div class="nara-edit-row">
                     <label for="naraSeriesNaidInput">Series</label>
                     <div class="nara-edit-pair">
                       <input id="naraSeriesNaidInput" class="nara-edit-input" type="text" value="${esc(nara.series_naid || "")}" placeholder="Series NAID" />
                       <input id="naraSeriesCodeInput" class="nara-edit-input" type="text" value="${esc(nara.series_code || "")}" placeholder="代碼 (如 CTSF)" />
                     </div>
                   </div>
                   <div class="nara-edit-row">
                     <label for="naraSeriesNameInput">系列題名</label>
                     <input id="naraSeriesNameInput" class="nara-edit-input" type="text" value="${esc(nara.series_name || "")}" placeholder="系列正式名稱" />
                   </div>
                   <div class="nara-edit-row">
                     <label for="naraFuNaidInput">File Unit</label>
                     <div class="nara-edit-pair">
                       <input id="naraFuNaidInput" class="nara-edit-input" type="text" value="${esc(nara.file_unit_naid || "")}" placeholder="案卷 NAID" />
                       <input id="naraFuTitleInput" class="nara-edit-input" type="text" value="${esc(nara.file_unit_title || "")}" placeholder="案卷題名（未建目留空）" />
                     </div>
                   </div>
                   <div class="nara-edit-row">
                     <label for="naraItemNaidInput">Item</label>
                     <div class="nara-edit-pair">
                       <input id="naraItemNaidInput" class="nara-edit-input" type="text" value="${esc(nara.item_naid || "")}" placeholder="單件 NAID" />
                       <input id="naraItemTitleInput" class="nara-edit-input" type="text" value="${esc(nara.item_title || "")}" placeholder="單件題名（未建目留空）" />
                     </div>
                   </div>
                 </div>

                 <div class="nara-edit-section">
                   <div class="nara-group-title is-hms">實體調卷（HMS／原件）</div>
                   <div class="nara-edit-row">
                     <label for="naraEntryInput">Entry</label>
                     <div class="nara-edit-pair">
                       <input id="naraEntryInput" class="nara-edit-input" type="text" value="${esc(nara.entry || "")}" placeholder="現行 (UD 409)" />
                       <input id="naraFormerEntryInput" class="nara-edit-input" type="text" value="${esc(nara.former_entry || "")}" placeholder="舊號 (如 UD 3257A)" />
                     </div>
                   </div>
                   <div class="nara-edit-row">
                     <label for="naraBoxInput">Box</label>
                     <input id="naraBoxInput" class="nara-edit-input" type="text" value="${esc(nara.box || "")}" placeholder="箱號（例：231 或 15 [Old Box 5]）" />
                   </div>
                   <div class="nara-edit-row">
                     <label for="naraFolderInput">Folder</label>
                     <input id="naraFolderInput" class="nara-edit-input" type="text" value="${esc(nara.folder_title || "")}" placeholder="實體資料夾原題／夾號" />
                   </div>
                   <div class="nara-edit-row">
                     <label for="naraFileNoInput">原檔號</label>
                     <div class="nara-edit-pair">
                       <input id="naraDocDateInput" class="nara-edit-input" type="text" value="${esc(nara.doc_date || "")}" placeholder="日期" />
                       <input id="naraFileNoInput" class="nara-edit-input" type="text" value="${esc(nara.agency_file_no || "")}" placeholder="原機關檔號" />
                     </div>
                   </div>
                   <div class="nara-edit-row">
                     <label for="naraNndInput">解密／備註</label>
                     <div class="nara-edit-pair">
                       <input id="naraNndInput" class="nara-edit-input" type="text" value="${esc(nara.declass_authority || "")}" placeholder="NND 917807" />
                       <input id="naraDocNoteInput" class="nara-edit-input" type="text" value="${esc(nara.doc_note || "")}" placeholder="收發人／備註" />
                     </div>
                   </div>
                 </div>

                 <div class="nara-edit-actions">
                   <span class="nara-edit-hint">儲存同步左欄 NARA 樹</span>
                   <button class="primary small" type="submit">儲存</button>
                 </div>
               </form>`
            : `<div id="docNaraGrid" class="nara-grid-stack">
                 <div class="nara-group">
                   ${fmtCodedCatalogRow("全宗/收藏集", "is-rg", nara.record_group_naid, nara.rg, nara.rg_name)}
                 </div>

                 <div class="nara-group">
                   <div class="nara-group-title is-catalog">官方目錄（Catalog）</div>
                   ${fmtCodedCatalogRow("Series", "", nara.series_naid, nara.series_code, nara.series_name)}
                   <div class="nara-grid-row">
                     <span class="nara-grid-label">File Unit</span>
                     <div class="nara-grid-val">${fmtCatalogCell(nara.file_unit_naid, nara.file_unit_title)}</div>
                   </div>
                   <div class="nara-grid-row">
                     <span class="nara-grid-label">Item</span>
                     <div class="nara-grid-val">${fmtCatalogCell(nara.item_naid, nara.item_title)}</div>
                   </div>
                 </div>

                 <div class="nara-group">
                   <div class="nara-group-title is-hms">實體調卷（HMS／原件）</div>
                   <div class="nara-grid-row">
                     <span class="nara-grid-label">Entry</span>
                     <div class="nara-grid-val">${fmtPlainCell(entryDisplayText)}</div>
                   </div>
                   <div class="nara-grid-row">
                     <span class="nara-grid-label">Box</span>
                     <div class="nara-grid-val">${fmtPlainCell(boxDisplayText)}</div>
                   </div>
                   <div class="nara-grid-row">
                     <span class="nara-grid-label">Folder</span>
                     <div class="nara-grid-val">${fmtPlainCell(nara.folder_title)}</div>
                   </div>
                   <div class="nara-grid-row">
                     <span class="nara-grid-label">公文原件</span>
                     <div class="nara-grid-val">${fmtPlainCell(docOrigDisplay)}</div>
                   </div>
                 </div>
               </div>`
        }
      </div>

      <div class="card">
        <div class="card-head">
          <span>資料夾標籤</span>
          <button id="toggleFolderEditBtn" class="icon-dots-btn${editingFolder ? " active" : ""}" type="button" title="${editingFolder ? "結束編輯" : "編輯資料夾標籤與上層關係"}">${editingFolder ? "完成" : "⋯"}</button>
        </div>
        <div>
          ${
            activeFolderOrdered.length
              ? activeFolderOrdered
                  .map(
                    ({ tag: t, depth }) => `
                <div class="tag-row${editingFolder ? " stacked" : ""}" style="${!editingFolder && depth > 0 ? `margin-left:${depth * 10}px;` : ""}" title="${esc(t.path || t.name)}">
                  <div class="tag-row-top">
                    <div class="tag-row-left">
                      ${!editingFolder && depth > 0 ? '<span class="folder-tag-branch">└</span>' : ""}
                      <span class="lvl-badge">L${Number(t.level) || 1}</span>
                      <span>${esc(t.name)}</span>
                    </div>
                    ${
                      editingFolder
                        ? `<div class="tag-row-actions">
                             <button class="small danger" data-rm-tag-id="${t.id}" data-rm-tag="${esc(t.name)}" data-rm-kind="folder" type="button">移除</button>
                           </div>`
                        : ""
                    }
                  </div>
                  ${
                    editingFolder
                      ? `<div class="parent-select-row">
                           <span>上層：</span>
                           <select class="parent-select" data-parent-tag-id="${t.id}" data-parent-tag-name="${esc(t.name)}">
                             ${buildParentOptions(t.parent_id, t.id)}
                           </select>
                         </div>`
                      : ""
                  }
                </div>`
                  )
                  .join("")
              : '<div class="muted">無資料夾標籤</div>'
          }
        </div>
        ${
          editingFolder
            ? `<form id="addFolderForm" style="margin-top:9px;border-top:1px solid var(--border);padding-top:8px;">
                 <div class="parent-select-row" style="margin-top:0;margin-bottom:6px;">
                   <span>上層：</span>
                   <select id="newFolderParent" class="parent-select">
                     ${buildParentOptions(deepestActiveFolder ? deepestActiveFolder.id : null)}
                   </select>
                 </div>
                 <div class="inline-form" style="margin-top:0;">
                   <input id="newFolderInput" type="text" placeholder="新增資料夾標籤…" list="folderTagsDatalist" required />
                   <datalist id="folderTagsDatalist">
                     ${allFoldersOrdered.map(({ tag: t }) => `<option value="${esc(t.name)}"></option>`).join("")}
                   </datalist>
                   <button class="primary" type="submit">新增</button>
                 </div>
               </form>`
            : ""
        }
        ${
          editingFolder && removedFolder.length
            ? `<div style="margin-top:8px;">
                 <div class="muted" style="font-size:11px;margin-bottom:4px;">已移除的資料夾標籤（重掃不會還原，點選可復原）：</div>
                 ${removedFolder
                   .map(
                     (t) =>
                       `<button class="small" style="margin:2px;" data-restore-tag-id="${t.id}" data-restore-tag="${esc(t.name)}" data-restore-kind="folder" type="button">＋ 復原：${esc(t.path || t.name)}</button>`
                   )
                   .join("")}
               </div>`
            : ""
        }
        ${
          editingFolder
            ? `<details class="collapse-box">
                 <summary>全域改名／合併資料夾標籤（同步更新目錄樹）</summary>
                 <form id="renameFolderTagForm" class="inline-form" style="flex-direction:column;margin-top:8px;">
                   <select id="renameFolderOldSelect" class="parent-select" required>
                     ${allFoldersOrdered
                       .map(({ tag: t }) => `<option value="${t.id}">${esc(`L${t.level} ${t.path || t.name}`)}</option>`)
                       .join("")}
                   </select>
                   <input id="renameFolderNewInput" type="text" placeholder="新名稱（同層已存在則合併）…" required />
                   <button type="submit">套用改名／合併</button>
                 </form>
               </details>`
            : ""
        }
      </div>
    `;

    const toggleLegendBtn = document.getElementById("toggleNaraStatusLegendBtn");
    const statusLegendEl = document.getElementById("naraStatusLegend");
    if (toggleLegendBtn && statusLegendEl) {
      toggleLegendBtn.onclick = () => {
        state.naraStatusLegendOpen = !state.naraStatusLegendOpen;
        statusLegendEl.hidden = !state.naraStatusLegendOpen;
        toggleLegendBtn.classList.toggle("is-open", state.naraStatusLegendOpen);
        toggleLegendBtn.setAttribute("aria-expanded", state.naraStatusLegendOpen ? "true" : "false");
      };
    }

    document.getElementById("toggleNaraEditBtn").onclick = () => {
      if (state.readOnly) return;
      state.naraTagEditMode = !state.naraTagEditMode;
      renderInspector();
    };

    document.getElementById("toggleFolderEditBtn").onclick = () => {
      if (state.readOnly) return;
      state.folderTagEditMode = !state.folderTagEditMode;
      renderInspector();
    };

    const editNaraForm = document.getElementById("editNaraForm");
    if (editNaraForm) {
      editNaraForm.onsubmit = async (e) => {
        e.preventDefault();
        const payload = {
          verification_status: document.getElementById("naraStatusInput").value,
          rg: document.getElementById("naraRgInput").value,
          rg_name: document.getElementById("naraRgNameInput").value,
          record_group_naid: document.getElementById("naraRgNaidInput").value,
          series_naid: document.getElementById("naraSeriesNaidInput").value,
          series_code: document.getElementById("naraSeriesCodeInput").value,
          series_name: document.getElementById("naraSeriesNameInput").value,
          file_unit_naid: document.getElementById("naraFuNaidInput").value,
          file_unit_title: document.getElementById("naraFuTitleInput").value,
          item_naid: document.getElementById("naraItemNaidInput").value,
          item_title: document.getElementById("naraItemTitleInput").value,
          entry: document.getElementById("naraEntryInput").value,
          former_entry: document.getElementById("naraFormerEntryInput").value,
          box: document.getElementById("naraBoxInput").value,
          folder_title: document.getElementById("naraFolderInput").value,
          doc_date: document.getElementById("naraDocDateInput").value,
          agency_file_no: document.getElementById("naraFileNoInput").value,
          declass_authority: document.getElementById("naraNndInput").value,
          doc_note: document.getElementById("naraDocNoteInput").value,
        };
        try {
          await api(`/api/documents/${doc.id}/nara`, {
            method: "PATCH",
            body: JSON.stringify(payload),
          });
          state.naraTagEditMode = false;
          state.currentDoc = await api(`/api/documents/${doc.id}`);
          await refreshTagsAndDocs();
          renderInspector();
          showToast("已更新 NARA 著錄並同步左欄分類樹");
        } catch (err) {
          showToast(`失敗：${err.message}`);
        }
      };
    }

    const addFolderForm = document.getElementById("addFolderForm");
    if (addFolderForm) {
      addFolderForm.onsubmit = async (e) => {
        e.preventDefault();
        const inp = document.getElementById("newFolderInput");
        const parSel = document.getElementById("newFolderParent");
        const name = inp.value.trim();
        const parentId = parSel.value ? Number(parSel.value) : null;
        if (!name) return;
        try {
          const res = await api(`/api/documents/${doc.id}/tags`, {
            method: "POST",
            body: JSON.stringify({ name, kind: "folder", parent_id: parentId }),
          });
          state.currentDoc = await api(`/api/documents/${doc.id}`);
          expandAncestorsForDoc(state.currentDoc);
          await refreshTagsAndDocs();
          renderInspector();
          showToast(`已新增資料夾標籤「L${res.tag.level} ${name}」並更新目錄樹`);
        } catch (err) {
          showToast(`失敗：${err.message}`);
        }
      };
    }

    els.inspBody.querySelectorAll("[data-parent-tag-id]").forEach((sel) => {
      sel.onchange = async () => {
        const tagId = Number(sel.dataset.parentTagId);
        const tagName = sel.dataset.parentTagName;
        const newParentId = sel.value ? Number(sel.value) : null;
        try {
          const res = await api(`/api/tags/${tagId}`, {
            method: "PATCH",
            body: JSON.stringify({ parent_id: newParentId }),
          });
          state.currentDoc = await api(`/api/documents/${doc.id}`);
          expandAncestorsForDoc(state.currentDoc);
          await refreshTagsAndDocs();
          renderInspector();
          showToast(`已將「${tagName}」移至 L${res.tag.level} 並更新目錄樹`);
        } catch (err) {
          showToast(`失敗：${err.message}`);
          renderInspector();
        }
      };
    });

    els.inspBody.querySelectorAll("[data-rm-tag]").forEach((btn) => {
      btn.onclick = async () => {
        const name = btn.dataset.rmTag;
        const kind = btn.dataset.rmKind;
        const tagId = btn.dataset.rmTagId;
        const qs = tagId
          ? `tag_id=${encodeURIComponent(tagId)}`
          : `name=${encodeURIComponent(name)}&kind=${encodeURIComponent(kind)}`;
        try {
          await api(`/api/documents/${doc.id}/tags?${qs}`, { method: "DELETE" });
          state.currentDoc = await api(`/api/documents/${doc.id}`);
          expandAncestorsForDoc(state.currentDoc);
          await refreshTagsAndDocs();
          renderInspector();
          showToast(kind === "folder" ? `已移除資料夾標籤「${name}」並更新目錄樹` : `已移除NARA分類「${name}」`);
        } catch (err) {
          showToast(`失敗：${err.message}`);
        }
      };
    });

    els.inspBody.querySelectorAll("[data-restore-tag]").forEach((btn) => {
      btn.onclick = async () => {
        const name = btn.dataset.restoreTag;
        const kind = btn.dataset.restoreKind;
        const tagId = btn.dataset.restoreTagId ? Number(btn.dataset.restoreTagId) : undefined;
        try {
          await api(`/api/documents/${doc.id}/tags`, {
            method: "POST",
            body: JSON.stringify({ name, kind, ...(tagId ? { tag_id: tagId } : {}) }),
          });
          state.currentDoc = await api(`/api/documents/${doc.id}`);
          expandAncestorsForDoc(state.currentDoc);
          await refreshTagsAndDocs();
          renderInspector();
          showToast(`已復原標籤「${name}」`);
        } catch (err) {
          showToast(`失敗：${err.message}`);
        }
      };
    });

    const renameFolderTagForm = document.getElementById("renameFolderTagForm");
    if (renameFolderTagForm) {
      renameFolderTagForm.onsubmit = async (e) => {
        e.preventDefault();
        const tagId = Number(document.getElementById("renameFolderOldSelect").value);
        const newName = document.getElementById("renameFolderNewInput").value.trim();
        if (!tagId || !newName) return;
        try {
          await api("/api/tags/rename", {
            method: "POST",
            body: JSON.stringify({ tag_id: tagId, new_name: newName, kind: "folder" }),
          });
          state.currentDoc = await api(`/api/documents/${doc.id}`);
          expandAncestorsForDoc(state.currentDoc);
          await refreshTagsAndDocs();
          renderInspector();
          showToast(`已更新資料夾標籤與目錄樹 → ${newName}`);
        } catch (err) {
          showToast(`失敗：${err.message}`);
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
    if (state.activeTag && state.activeTag !== "__unclassified__") {
      params.set("tag_id", String(state.activeTag.id));
    }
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

  if (els.viewSingleBtn) {
    els.viewSingleBtn.onclick = () => {
      if (state.viewMode !== "single") {
        state.viewMode = "single";
        renderStage();
      }
    };
  }

  if (els.viewSideBtn) {
    els.viewSideBtn.onclick = () => {
      if (state.viewMode !== "side") {
        state.viewMode = "side";
        renderStage();
      }
    };
  }

  els.overlayModeBtn.onclick = () => {
    state.overlayMode = state.overlayMode === "zh" ? "orig" : "zh";
    renderStage();
  };

  els.fontDownBtn.onclick = () => {
    state.fontScale = Math.max(0.7, Number((state.fontScale - 0.1).toFixed(2)));
    els.fontScaleLabel.textContent = `字${Math.round(state.fontScale * 100)}%`;
    els.stage.querySelectorAll(".page-wrap").forEach((w) => refitOverlayFonts(w));
  };
  els.fontUpBtn.onclick = () => {
    state.fontScale = Math.min(1.6, Number((state.fontScale + 0.1).toFixed(2)));
    els.fontScaleLabel.textContent = `字${Math.round(state.fontScale * 100)}%`;
    els.stage.querySelectorAll(".page-wrap").forEach((w) => refitOverlayFonts(w));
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
    els.toggleInspectorBtn.classList.toggle("active", !els.inspector.classList.contains("collapsed"));
  };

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

  function initSidebarResizers() {
    const LS_WIDTH = "dtw_sidebar_width";
    const LS_HEIGHT = "dtw_tagcloud_height";
    const DEFAULT_WIDTH = 300;
    const DEFAULT_HEIGHT = 240;

    const clampWidth = (w) => {
      const maxW = Math.max(320, Math.floor(window.innerWidth * 0.65));
      return Math.max(220, Math.min(maxW, Math.round(w)));
    };
    const clampHeight = (h) => {
      const sbH = els.sidebar ? els.sidebar.clientHeight : window.innerHeight;
      const headH = els.sidebar?.querySelector(".sidebar-head")?.offsetHeight || 130;
      const maxH = Math.max(140, sbH - headH - 96);
      return Math.max(72, Math.min(maxH, Math.round(h)));
    };

    const applyWidth = (w) => {
      if (!els.sidebar) return;
      els.sidebar.style.width = `${clampWidth(w)}px`;
    };
    const applyHeight = (h) => {
      if (!els.tagCloud) return;
      els.tagCloud.style.height = `${clampHeight(h)}px`;
    };

    try {
      const savedW = Number(localStorage.getItem(LS_WIDTH));
      if (Number.isFinite(savedW) && savedW >= 220) applyWidth(savedW);
      const savedH = Number(localStorage.getItem(LS_HEIGHT));
      if (Number.isFinite(savedH) && savedH >= 72) applyHeight(savedH);
    } catch {
      // 略過無權限環境的 localStorage 錯誤
    }

    if (els.sidebarResizer && els.sidebar) {
      els.sidebarResizer.addEventListener("pointerdown", (e) => {
        if (e.button !== 0) return;
        e.preventDefault();
        const startX = e.clientX;
        const startW = els.sidebar.getBoundingClientRect().width;
        els.sidebarResizer.classList.add("dragging");
        document.body.classList.add("resizing-x");

        const onMove = (ev) => {
          applyWidth(startW + (ev.clientX - startX));
        };
        const onUp = () => {
          els.sidebarResizer.classList.remove("dragging");
          document.body.classList.remove("resizing-x");
          window.removeEventListener("pointermove", onMove);
          window.removeEventListener("pointerup", onUp);
          try {
            localStorage.setItem(LS_WIDTH, String(Math.round(els.sidebar.getBoundingClientRect().width)));
          } catch {}
        };
        window.addEventListener("pointermove", onMove);
        window.addEventListener("pointerup", onUp);
      });

      els.sidebarResizer.addEventListener("dblclick", () => {
        applyWidth(DEFAULT_WIDTH);
        try {
          localStorage.removeItem(LS_WIDTH);
        } catch {}
      });
    }

    if (els.tagCloudResizer && els.tagCloud) {
      els.tagCloudResizer.addEventListener("pointerdown", (e) => {
        if (e.button !== 0) return;
        e.preventDefault();
        const startY = e.clientY;
        const startH = els.tagCloud.getBoundingClientRect().height;
        els.tagCloudResizer.classList.add("dragging");
        document.body.classList.add("resizing-y");

        const onMove = (ev) => {
          applyHeight(startH + (ev.clientY - startY));
        };
        const onUp = () => {
          els.tagCloudResizer.classList.remove("dragging");
          document.body.classList.remove("resizing-y");
          window.removeEventListener("pointermove", onMove);
          window.removeEventListener("pointerup", onUp);
          try {
            localStorage.setItem(LS_HEIGHT, String(Math.round(els.tagCloud.getBoundingClientRect().height)));
          } catch {}
        };
        window.addEventListener("pointermove", onMove);
        window.addEventListener("pointerup", onUp);
      });

      els.tagCloudResizer.addEventListener("dblclick", () => {
        applyHeight(DEFAULT_HEIGHT);
        try {
          localStorage.removeItem(LS_HEIGHT);
        } catch {}
      });
    }

    window.addEventListener("resize", () => {
      if (els.sidebar && els.sidebar.style.width) {
        applyWidth(parseFloat(els.sidebar.style.width));
      }
      if (els.tagCloud && els.tagCloud.style.height) {
        applyHeight(parseFloat(els.tagCloud.style.height));
      }
    });
  }

  initSidebarResizers();

  loadInitial().catch((err) => {
    els.stage.innerHTML = `<div class="muted" style="padding:24px;">載入失敗：${esc(err.message)}</div>`;
  });
})();
