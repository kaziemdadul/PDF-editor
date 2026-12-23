(() => {
  const state = {
    docId: null,
    docInfo: null,
    pageNum: 0,
    zoom: 1.25,
    pageData: null,       // { width, height, spans, fonts, doc_fonts }
    selectedSpan: null,
    moveMode: false,
    addMode: false,
    addTargetPos: null,   // { x, y } in PDF pts when placing new text
    moveSelectedId: null,
    anchor: "left",
    busy: false,
    allowUnload: false,
    editLog: [],          // [{ oldText, newText, font }]
    redoLog: [],
    standardFonts: ["Helvetica", "Times New Roman", "Courier"],
    bengaliFonts: ["Noto Sans Bengali", "Noto Serif Bengali"],
    systemFamilies: [],
    fontsLoaded: false,
    inspectorCollapsed: false,
    compareMode: false,
    compareView: "after",
    boxWidth: null,
    autoFitNext: false,
    lastPreflight: null,
    preflightTimer: null,
    copiedFormat: null,   // { text, fontChoice, fontName, fontKey, sourcePageNum, size, colorHex, bold, italic, underline, strike }
    editorFormat: {
      fontChoice: "__original__",
      size: 12,
      colorHex: "#18181b",
      bold: false,
      italic: false,
      underline: false,
      strike: false,
    },
    segments: [],         // [{ text, fontChoice, size, colorHex, bold, italic, underline, strike }]
    lastInlineSelection: null, // { start, end }
  };

  // DOM refs
  const $ = (id) => document.getElementById(id);
  const fileInput = $("fileInput");
  const dropScreen = $("dropScreen");
  const dropCard = $("dropCard");
  const dropOverlay = $("dropOverlay");
  const editorShell = $("editorShell");
  const docControls = $("docControls");
  const fileNamePill = $("fileNamePill");
  const pageIndicator = $("pageIndicator");
  const zoomIndicator = $("zoomIndicator");
  const btnPrevPage = $("btnPrevPage");
  const btnNextPage = $("btnNextPage");
  const btnZoomIn = $("btnZoomIn");
  const btnZoomOut = $("btnZoomOut");
  const btnZoomFit = $("btnZoomFit");
  const btnUndo = $("btnUndo");
  const btnRedo = $("btnRedo");
  const chkShowBoxes = $("chkShowBoxes");
  const chkShowBoxesWrap = $("chkShowBoxesWrap");
  const btnMoveMode = $("btnMoveMode");
  const btnAddMode = $("btnAddMode");
  const btnMoreMenu = $("btnMoreMenu");
  const moreMenuPopover = $("moreMenuPopover");
  const btnBeforeAfter = $("btnBeforeAfter");
  const btnFindReplace = $("btnFindReplace");
  const btnRunAudit = $("btnRunAudit");
  const btnToggleInspector = $("btnToggleInspector");
  const btnCollapseInspector = $("btnCollapseInspector");
  const btnReopenInspector = $("btnReopenInspector");
  const btnDeleteSession = $("btnDeleteSession");
  const btnDownload = $("btnDownload");
  const btnMobileMenu = $("btnMobileMenu");
  const btnCloseMobileMenu = $("btnCloseMobileMenu");
  const mobileDrawer = $("mobileDrawer");
  const mobileDrawerBackdrop = $("mobileDrawerBackdrop");
  const drawerFileSlot = $("drawerFileSlot");
  const drawerPageSlot = $("drawerPageSlot");
  const drawerToolsSlot = $("drawerToolsSlot");
  const drawerExportSlot = $("drawerExportSlot");

  const compareBar = $("compareBar");
  const btnViewBefore = $("btnViewBefore");
  const btnViewAfter = $("btnViewAfter");
  const btnCloseCompare = $("btnCloseCompare");

  const mobPrevPage = $("mobPrevPage");
  const mobNextPage = $("mobNextPage");
  const mobAddText = $("mobAddText");
  const mobMoveMode = $("mobMoveMode");
  const mobDownload = $("mobDownload");

  const fileCluster = docControls.querySelector('[data-cluster="file"]');
  const pageCluster = docControls.querySelector('[data-cluster="pages"]');
  const historyCluster = docControls.querySelector('[data-cluster="history"]');
  const desktopToolbarNodes = Array.from(docControls.children);
  const moreMenuNodes = Array.from(moreMenuPopover.children);
  const mobileMediaQuery = window.matchMedia("(max-width: 820px)");

  const canvasScroll = $("canvasScroll");
  const pageStage = $("pageStage");
  const pageImage = $("pageImage");
  const spanLayer = $("spanLayer");
  const snapLayer = $("snapLayer");
  const overlapLayer = $("overlapLayer");
  const addCursorMarker = $("addCursorMarker");

  const inlinePopover = $("inlinePopover");
  const inlineDragHandle = $("inlineDragHandle");
  const inlineLockDot = $("inlineLockDot");
  const inlineFontLabel = $("inlineFontLabel");
  const inlineStateBadge = $("inlineStateBadge");
  const inlineInput = $("inlineInput");
  const inlinePreflightBox = $("inlinePreflightBox");
  const inlinePreflightMsg = $("inlinePreflightMsg");
  const inlinePreflightActions = $("inlinePreflightActions");
  const inlineSubsetStatus = $("inlineSubsetStatus");
  const btnInlineApply = $("btnInlineApply");
  const btnInlineCancel = $("btnInlineCancel");
  const btnInlineCopy = $("btnInlineCopy");
  const btnInlineDelete = $("btnInlineDelete");
  const inlineFontSelect = $("inlineFontSelect");
  const inlineSizeInput = $("inlineSizeInput");
  const inlineColorInput = $("inlineColorInput");
  const btnInlineBold = $("btnInlineBold");
  const btnInlineItalic = $("btnInlineItalic");
  const btnInlineUnderline = $("btnInlineUnderline");
  const btnInlineStrike = $("btnInlineStrike");

  const inspBoxWidth = $("inspBoxWidth");
  const inspAvailWidth = $("inspAvailWidth");
  const btnInspWrapBox = $("btnInspWrapBox");
  const btnInspAutoFit = $("btnInspAutoFit");
  const inspLayoutNote = $("inspLayoutNote");

  const findReplaceModal = $("findReplaceModal");
  const btnCloseFindReplace = $("btnCloseFindReplace");
  const frQuery = $("frQuery");
  const frReplace = $("frReplace");
  const btnFrScopePage = $("btnFrScopePage");
  const btnFrScopeAll = $("btnFrScopeAll");
  const chkFrCase = $("chkFrCase");
  const frResults = $("frResults");
  const btnFrPreview = $("btnFrPreview");
  const btnFrApply = $("btnFrApply");

  const auditModal = $("auditModal");
  const btnCloseAudit = $("btnCloseAudit");
  const auditSummaryBody = $("auditSummaryBody");
  const btnAuditCancel = $("btnAuditCancel");
  const btnAuditDownload = $("btnAuditDownload");

  const infoModal = $("infoModal");
  const infoModalTitle = $("infoModalTitle");
  const infoModalBody = $("infoModalBody");
  const btnCloseInfoModal = $("btnCloseInfoModal");

  const docSummaryPanel = $("docSummaryPanel");
  const spanPanel = $("spanPanel");
  const metaPages = $("metaPages");
  const metaEdits = $("metaEdits");
  const docFontList = $("docFontList");
  const recentEditsWrap = $("recentEditsWrap");
  const recentEditsList = $("recentEditsList");
  const moveModeBanner = $("moveModeBanner");
  const addModeBanner = $("addModeBanner");
  const copiedFormatBanner = $("copiedFormatBanner");
  const copiedFormatMeta = $("copiedFormatMeta");
  const copiedFormatText = $("copiedFormatText");
  const editTipBox = $("editTipBox");

  const inspFontName = $("inspFontName");
  const inspFontSize = $("inspFontSize");
  const inspColorSwatch = $("inspColorSwatch");
  const inspColorHex = $("inspColorHex");
  const inspSubsetPill = $("inspSubsetPill");
  const inspTextarea = $("inspTextarea");
  const inspSubsetLive = $("inspSubsetLive");
  const inspOriginalText = $("inspOriginalText");
  const inspFontSelect = $("inspFontSelect");
  const inspSizeInput = $("inspSizeInput");
  const inspColorInput = $("inspColorInput");
  const btnInspBold = $("btnInspBold");
  const btnInspItalic = $("btnInspItalic");
  const btnInspUnderline = $("btnInspUnderline");
  const btnInspStrike = $("btnInspStrike");
  const btnAnchorLeft = $("btnAnchorLeft");
  const btnAnchorRight = $("btnAnchorRight");
  const btnInspApply = $("btnInspApply");
  const btnInspCopy = $("btnInspCopy");
  const btnInspDelete = $("btnInspDelete");
  const btnDeselect = $("btnDeselect");

  const toastEl = $("toast");
  const confirmModal = $("confirmModal");
  const confirmTitle = $("confirmTitle");
  const confirmMessage = $("confirmMessage");
  const confirmDocName = $("confirmDocName");
  const confirmDocEdits = $("confirmDocEdits");
  const btnConfirmCancel = $("btnConfirmCancel");
  const btnConfirmProceed = $("btnConfirmProceed");
  let confirmCallback = null;
  let toastTimer = null;
  let dragDepth = 0;

  function closeConfirmModal() {
    confirmModal.hidden = true;
    confirmCallback = null;
  }

  function openConfirmModal({ title, message, confirmLabel, onConfirm }) {
    confirmTitle.textContent = title || "Leave current PDF?";
    confirmMessage.textContent =
      message || "You have an open PDF document. Unsaved edits will be lost.";
    btnConfirmProceed.textContent = confirmLabel || "Continue";
    const info = state.docInfo;
    confirmDocName.textContent = info ? info.filename : "Open PDF";
    const edits = info ? Number(info.edit_count || 0) : 0;
    confirmDocEdits.textContent = `${edits} edit${edits === 1 ? "" : "s"}`;
    confirmCallback = onConfirm;
    confirmModal.hidden = false;
    btnConfirmCancel.focus();
  }

  btnConfirmCancel.addEventListener("click", closeConfirmModal);
  btnConfirmProceed.addEventListener("click", () => {
    const cb = confirmCallback;
    closeConfirmModal();
    if (cb) cb();
  });
  confirmModal.addEventListener("click", (e) => {
    if (e.target === confirmModal) closeConfirmModal();
  });

  function openPdfWithConfirm(file) {
    if (!file) return;
    if (!state.docId) {
      openPdfFile(file);
      return;
    }
    openConfirmModal({
      title: "Open a new PDF?",
      message: `Opening "${file.name}" will replace your current PDF session. Download your edited PDF first if you want to keep changes.`,
      confirmLabel: "Open New PDF",
      onConfirm: () => openPdfFile(file),
    });
  }

  function showToast(msg, kind = "info", duration = 3500) {
    toastEl.textContent = msg;
    toastEl.className = `toast ${kind}`;
    toastEl.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => {
      toastEl.hidden = true;
    }, duration);
  }

  function setStatusMessage(targetEl, className, text) {
    targetEl.textContent = "";
    if (!text) return;
    const span = document.createElement("span");
    span.className = className;
    span.textContent = text;
    targetEl.appendChild(span);
  }

  function autoResizeInlineInput() {
    inlineInput.style.height = "auto";
    const nextH = Math.min(240, Math.max(64, inlineInput.scrollHeight + 2));
    inlineInput.style.height = `${nextH}px`;
  }

  function buildPageImageUrl(forceOriginal = false) {
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    const dpi = Math.max(96, Math.min(288, Math.round(72 * state.zoom * dpr)));
    const endpoint = forceOriginal ? "original-image" : "image";
    return `/api/doc/${state.docId}/page/${state.pageNum}/${endpoint}?dpi=${dpi}&_t=${Date.now()}`;
  }

  async function apiJson(url, opts = {}) {
    const res = await fetch(url, opts);
    const ct = res.headers.get("content-type") || "";
    if (!ct.includes("application/json")) {
      const text = await res.text();
      throw new Error(`Server returned HTTP ${res.status} (${text.slice(0, 120)})`);
    }
    const data = await res.json();
    if (!res.ok) {
      throw new Error(data.error || `HTTP ${res.status}`);
    }
    return data;
  }

  async function openPdfFile(file) {
    if (!file) return;
    const form = new FormData();
    form.append("file", file);
    try {
      showToast("Opening PDF and reading embedded fonts...", "info", 5000);
      const info = await apiJson("/api/upload", { method: "POST", body: form });
      loadSession(info);
      showToast(`Loaded "${info.filename}" (${info.page_count} page${info.page_count > 1 ? "s" : ""})`, "ok");
    } catch (err) {
      showToast(err.message, "error", 5000);
    }
  }

  async function loadSamplePdf() {
    try {
      const info = await apiJson("/api/sample", { method: "POST" });
      loadSession(info);
      showToast("Sample invoice PDF loaded. Select any outlined text to edit.", "ok");
    } catch (err) {
      showToast(err.message, "error", 5000);
    }
  }

  function loadSession(info) {
    state.docId = info.doc_id;
    state.docInfo = info;
    state.pageNum = 0;
    state.selectedSpan = null;
    state.editLog = [];
    state.redoLog = [];
    state.compareMode = false;
    state.compareView = "after";
    compareBar.hidden = true;
    btnBeforeAfter.setAttribute("aria-pressed", "false");
    setMoveMode(false);
    setAddMode(false);
    ensureSystemFontsLoaded();

    dropScreen.hidden = true;
    editorShell.hidden = false;
    docControls.hidden = false;

    updateToolbar();
    fitWidth();
    renderCurrentPage();
  }

  function updateToolbar() {
    if (!state.docInfo) return;
    const info = state.docInfo;
    fileNamePill.textContent = info.filename;
    fileNamePill.title = info.filename;
    pageIndicator.textContent = `${state.pageNum + 1} / ${info.page_count}`;
    btnPrevPage.disabled = state.pageNum <= 0;
    btnNextPage.disabled = state.pageNum >= info.page_count - 1;
    zoomIndicator.textContent = `${Math.round(state.zoom * 100)}%`;
    btnUndo.disabled = !info.can_undo;
    btnRedo.disabled = !info.can_redo;

    metaPages.textContent = String(info.page_count);
    metaEdits.textContent = String(info.edit_count || 0);

    docFontList.textContent = "";
    (info.fonts || []).forEach((fname) => {
      const li = document.createElement("li");
      li.textContent = fname;
      docFontList.appendChild(li);
    });

    recentEditsList.textContent = "";
    const recent = state.editLog.slice(-6).reverse();
    recentEditsWrap.hidden = recent.length === 0;
    recent.forEach((item) => {
      const li = document.createElement("li");
      const title = document.createElement("strong");
      title.textContent = item.newText === "" ? "(Deleted text)" : item.newText;
      const sub = document.createElement("span");
      sub.textContent = `Was: ${item.oldText} · ${item.font}`;
      li.appendChild(title);
      li.appendChild(sub);
      recentEditsList.appendChild(li);
    });
  }

  function fitWidth() {
    if (!state.docInfo) return;
    const pageMeta = state.docInfo.pages[state.pageNum];
    if (!pageMeta) return;
    const padding = window.innerWidth <= 820 ? 28 : 64;
    const avail = Math.max(260, canvasScroll.clientWidth - padding);
    const z = Math.min(2.2, Math.max(0.45, avail / pageMeta.width));
    state.zoom = Math.round(z * 20) / 20;
    zoomIndicator.textContent = `${Math.round(state.zoom * 100)}%`;
  }

  async function renderCurrentPage() {
    if (!state.docId) return;
    deselectSpan();

    const pageMeta = state.docInfo.pages[state.pageNum];
    const cssW = Math.round(pageMeta.width * state.zoom);
    const cssH = Math.round(pageMeta.height * state.zoom);
    pageStage.style.width = `${cssW}px`;
    pageStage.style.height = `${cssH}px`;
    const showOrig = state.compareMode && state.compareView === "before";
    pageImage.src = buildPageImageUrl(showOrig);
    spanLayer.style.display = showOrig ? "none" : "";

    try {
      const data = await apiJson(`/api/doc/${state.docId}/page/${state.pageNum}/spans`);
      state.pageData = data;
      renderSpanOverlay();
    } catch (err) {
      showToast(err.message, "error");
    }
    updateToolbar();
  }

  function renderSpanOverlay() {
    spanLayer.textContent = "";
    spanLayer.classList.toggle("show-boxes", chkShowBoxes.checked);
    if (!state.pageData) return;

    const z = state.zoom;
    for (const sp of state.pageData.spans) {
      const [x0, y0, x1, y1] = sp.bbox;
      const box = document.createElement("div");
      box.className = "span-box";
      box.setAttribute("role", "button");
      box.setAttribute("tabindex", "0");
      box.setAttribute("aria-label", `Edit "${sp.text}" (${sp.font}, ${sp.size}pt)`);
      if (state.selectedSpan && state.selectedSpan.id === sp.id) {
        box.classList.add("selected");
      }
      box.style.left = `${x0 * z}px`;
      box.style.top = `${y0 * z}px`;
      box.style.width = `${Math.max(8, (x1 - x0) * z)}px`;
      box.style.height = `${Math.max(10, (y1 - y0) * z)}px`;
      box.dataset.spanId = sp.id;
      box.title = state.moveMode
        ? `${sp.font} · ${sp.size}pt — Drag to move`
        : `${sp.font} · ${sp.size}pt — Click to edit`;

      if (state.moveMode && state.moveSelectedId === sp.id) {
        box.classList.add("selected");
      }

      attachSpanMoveHandlers(box, sp);

      box.addEventListener("click", (e) => {
        if (state.addMode) {
          // Let click bubble up to pageStage Add Text handler
          return;
        }
        e.stopPropagation();
        if (state.moveMode) {
          selectSpanForMove(sp.id);
          return;
        }
        selectSpan(sp);
      });
      box.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          e.stopPropagation();
          if (state.addMode) return;
          if (state.moveMode) {
            selectSpanForMove(sp.id);
          } else {
            selectSpan(sp);
          }
        }
      });
      spanLayer.appendChild(box);
    }
  }

  async function ensureSystemFontsLoaded() {
    if (state.fontsLoaded) return;
    try {
      const data = await apiJson("/api/fonts");
      state.standardFonts = data.standard_fonts || state.standardFonts;
      state.bengaliFonts = data.bengali_fonts || state.bengaliFonts;
      state.systemFamilies = data.system_families || [];
      state.fontsLoaded = true;
    } catch (_err) {
      // Non-fatal: fallback to standard fonts
    }
  }

  function populateFontSelects(originalLabel = null) {
    const targets = [inlineFontSelect, inspFontSelect];
    const docFonts = (state.pageData && state.pageData.doc_fonts) || [];
    const bnList = state.bengaliFonts || [];

    for (const sel of targets) {
      sel.textContent = "";

      if (originalLabel) {
        const grpOrig = document.createElement("optgroup");
        grpOrig.label = "PDF Original (Locked)";
        const optOrig = document.createElement("option");
        optOrig.value = "__original__";
        optOrig.textContent = `Original: ${originalLabel}`;
        grpOrig.appendChild(optOrig);
        sel.appendChild(grpOrig);
      }

      if (bnList.length > 0) {
        const grpBn = document.createElement("optgroup");
        grpBn.label = "Bengali OpenType Fonts";
        for (const bf of bnList) {
          const opt = document.createElement("option");
          opt.value = `sys:${bf}`;
          opt.textContent = bf;
          grpBn.appendChild(opt);
        }
        sel.appendChild(grpBn);
      }

      if (docFonts.length > 0) {
        const grpDoc = document.createElement("optgroup");
        grpDoc.label = "Document Fonts";
        for (const df of docFonts) {
          const opt = document.createElement("option");
          opt.value = `doc:${df.font_key}`;
          opt.textContent = df.name;
          grpDoc.appendChild(opt);
        }
        sel.appendChild(grpDoc);
      }

      const grpStd = document.createElement("optgroup");
      grpStd.label = "Standard PDF Fonts";
      for (const sf of state.standardFonts) {
        const opt = document.createElement("option");
        opt.value = `std:${sf}`;
        opt.textContent = sf;
        grpStd.appendChild(opt);
      }
      sel.appendChild(grpStd);

      if (state.systemFamilies.length > 0) {
        const grpSys = document.createElement("optgroup");
        grpSys.label = "System Fonts";
        for (const fam of state.systemFamilies) {
          if (bnList.includes(fam)) continue;
          const opt = document.createElement("option");
          opt.value = `sys:${fam}`;
          opt.textContent = fam;
          grpSys.appendChild(opt);
        }
        sel.appendChild(grpSys);
      }
    }
  }

  function getFontLabelForChoice(choice) {
    for (const opt of inlineFontSelect.options) {
      if (opt.value === choice) {
        return opt.textContent.replace(/^Original:\s*/i, "");
      }
    }
    return "Font";
  }

  function getSelectedFontDisplayName() {
    return getFontLabelForChoice(state.editorFormat.fontChoice);
  }

  function cloneFmt(f) {
    return {
      fontChoice: f.fontChoice || "__original__",
      size: Number(f.size) || 12,
      colorHex: (f.colorHex || "#18181b").toLowerCase(),
      bold: Boolean(f.bold),
      italic: Boolean(f.italic),
      underline: Boolean(f.underline),
      strike: Boolean(f.strike),
    };
  }

  function sameFmt(a, b) {
    return (
      a.fontChoice === b.fontChoice &&
      Math.abs(a.size - b.size) < 0.05 &&
      a.colorHex.toLowerCase() === b.colorHex.toLowerCase() &&
      Boolean(a.bold) === Boolean(b.bold) &&
      Boolean(a.italic) === Boolean(b.italic) &&
      Boolean(a.underline) === Boolean(b.underline) &&
      Boolean(a.strike) === Boolean(b.strike)
    );
  }

  function normalizeSegments(segs) {
    const out = [];
    for (const s of segs) {
      if (!s || !s.text) continue;
      const fmt = cloneFmt(s);
      if (out.length > 0 && sameFmt(out[out.length - 1], fmt)) {
        out[out.length - 1].text += s.text;
      } else {
        out.push({ ...fmt, text: s.text });
      }
    }
    return out;
  }

  function getRichPlainText() {
    return state.segments.map((s) => s.text).join("");
  }

  function getCssFontForChoice(fontChoice) {
    const label = getFontLabelForChoice(fontChoice);
    if (/courier|consola|mono/i.test(label)) {
      return "var(--mono)";
    }
    if (/times|georgia|cambria|garamond|serif/i.test(label)) {
      return `"${label.split(/[-,]/)[0].trim()}", Georgia, serif`;
    }
    if (fontChoice && fontChoice !== "__original__") {
      return `"${label.split(/[-,]/)[0].trim()}", var(--sans)`;
    }
    return "inherit";
  }

  function getSelectionOffsets(root) {
    const sel = window.getSelection();
    if (!sel || sel.rangeCount === 0) return null;
    const range = sel.getRangeAt(0);
    if (!root.contains(range.startContainer) || !root.contains(range.endContainer)) {
      return null;
    }

    const measureOffset = (targetNode, targetOffset) => {
      let count = 0;
      let done = false;
      const walk = (node) => {
        if (done) return;
        if (node === targetNode) {
          if (node.nodeType === Node.TEXT_NODE) {
            count += targetOffset;
          } else {
            const kids = node.childNodes;
            for (let i = 0; i < targetOffset && i < kids.length; i += 1) {
              count += getNodeTextLength(kids[i]);
            }
          }
          done = true;
          return;
        }
        if (node.nodeType === Node.TEXT_NODE) {
          count += node.nodeValue.length;
        } else if (node.nodeName === "BR") {
          count += 1;
        } else {
          for (const child of node.childNodes) {
            walk(child);
            if (done) return;
          }
        }
      };
      walk(root);
      return count;
    };

    const a = measureOffset(range.startContainer, range.startOffset);
    const b = measureOffset(range.endContainer, range.endOffset);
    return { start: Math.min(a, b), end: Math.max(a, b) };
  }

  function getNodeTextLength(node) {
    if (node.nodeType === Node.TEXT_NODE) return node.nodeValue.length;
    if (node.nodeName === "BR") return 1;
    let total = 0;
    for (const child of node.childNodes) {
      total += getNodeTextLength(child);
    }
    return total;
  }

  function setSelectionOffsets(root, start, end) {
    const sel = window.getSelection();
    if (!sel) return;
    const range = document.createRange();
    let pos = 0;
    let startSet = false;
    let endSet = false;

    const walk = (node) => {
      if (endSet) return;
      if (node.nodeType === Node.TEXT_NODE) {
        const len = node.nodeValue.length;
        if (!startSet && pos + len >= start) {
          range.setStart(node, Math.max(0, start - pos));
          startSet = true;
        }
        if (startSet && pos + len >= end) {
          range.setEnd(node, Math.max(0, end - pos));
          endSet = true;
          return;
        }
        pos += len;
      } else {
        for (const child of node.childNodes) {
          walk(child);
          if (endSet) return;
        }
      }
    };
    walk(root);

    if (!startSet) {
      range.selectNodeContents(root);
      range.collapse(false);
    } else if (!endSet) {
      range.setEnd(root, root.childNodes.length);
    }
    sel.removeAllRanges();
    sel.addRange(range);
  }

  function readSegmentsFromDom() {
    const out = [];
    const base = cloneFmt(state.editorFormat);

    const walk = (node, fmt) => {
      if (node.nodeType === Node.TEXT_NODE) {
        if (node.nodeValue) {
          out.push({ ...fmt, text: node.nodeValue });
        }
        return;
      }
      if (node.nodeName === "BR") {
        out.push({ ...fmt, text: "\n" });
        return;
      }

      let nextFmt = { ...fmt };
      if (node.nodeType === Node.ELEMENT_NODE) {
        const ds = node.dataset;
        if (ds && ds.fontChoice !== undefined) {
          nextFmt = {
            fontChoice: ds.fontChoice,
            size: Number(ds.size) || base.size,
            colorHex: ds.colorHex || base.colorHex,
            bold: ds.bold === "1",
            italic: ds.italic === "1",
            underline: ds.underline === "1",
            strike: ds.strike === "1",
          };
        } else {
          const tag = node.tagName;
          if (tag === "B" || tag === "STRONG") nextFmt.bold = true;
          if (tag === "I" || tag === "EM") nextFmt.italic = true;
          if (tag === "U") nextFmt.underline = true;
          if (tag === "S" || tag === "STRIKE" || tag === "DEL") nextFmt.strike = true;
        }
      }

      const isBlock =
        node !== inlineInput &&
        node.nodeType === Node.ELEMENT_NODE &&
        (node.tagName === "DIV" || node.tagName === "P");
      if (isBlock && out.length > 0 && !out[out.length - 1].text.endsWith("\n")) {
        out.push({ ...nextFmt, text: "\n" });
      }
      for (const child of node.childNodes) {
        walk(child, nextFmt);
      }
    };

    walk(inlineInput, base);
    return normalizeSegments(out);
  }

  function renderRichSegments(restoreSel = null) {
    inlineInput.textContent = "";
    const baseSize = Number(state.selectedSpan?.size) || Number(state.editorFormat.size) || 12;

    for (const seg of state.segments) {
      const span = document.createElement("span");
      span.className = "rt-seg";
      span.dataset.fontChoice = seg.fontChoice;
      span.dataset.size = String(seg.size);
      span.dataset.colorHex = seg.colorHex;
      span.dataset.bold = seg.bold ? "1" : "0";
      span.dataset.italic = seg.italic ? "1" : "0";
      span.dataset.underline = seg.underline ? "1" : "0";
      span.dataset.strike = seg.strike ? "1" : "0";

      span.style.fontWeight = seg.bold ? "700" : "400";
      span.style.fontStyle = seg.italic ? "italic" : "normal";
      span.style.textDecoration =
        [seg.underline ? "underline" : "", seg.strike ? "line-through" : ""]
          .filter(Boolean)
          .join(" ") || "none";
      span.style.color = seg.colorHex;
      span.style.fontFamily = getCssFontForChoice(seg.fontChoice);
      if (Math.abs(seg.size - baseSize) >= 0.5) {
        const previewPx = Math.max(11, Math.min(24, Math.round(15 * (seg.size / baseSize))));
        span.style.fontSize = `${previewPx}px`;
      }

      span.textContent = seg.text;
      inlineInput.appendChild(span);
    }

    if (restoreSel) {
      setSelectionOffsets(inlineInput, restoreSel.start, restoreSel.end);
      state.lastInlineSelection = { ...restoreSel };
    }
    autoResizeInlineInput();
  }

  function updateToolbarFromSelection() {
    if (inlinePopover.hidden) return;
    const sel = getSelectionOffsets(inlineInput) || state.lastInlineSelection;
    if (!sel || state.segments.length === 0) {
      syncFormatUI();
      return;
    }

    const totalLen = getRichPlainText().length;
    const probePos = sel.start < sel.end ? sel.start : Math.max(0, Math.min(totalLen - 1, sel.start - 1));
    let pos = 0;
    for (const seg of state.segments) {
      const end = pos + seg.text.length;
      if (probePos >= pos && probePos < end) {
        state.editorFormat = cloneFmt(seg);
        break;
      }
      pos = end;
    }
    syncFormatUI();
  }

  function applyFormatChange(patchFn) {
    const activeSel = getSelectionOffsets(inlineInput) || state.lastInlineSelection;
    const plain = getRichPlainText();

    // Case 1: Specific text range is selected inside the box -> style ONLY that range
    if (activeSel && activeSel.start < activeSel.end && plain.length > 0) {
      const selStart = activeSel.start;
      const selEnd = Math.min(plain.length, activeSel.end);
      const nextSegs = [];
      let pos = 0;

      for (const seg of state.segments) {
        const segStart = pos;
        const segEnd = pos + seg.text.length;
        pos = segEnd;

        if (segEnd <= selStart || segStart >= selEnd) {
          nextSegs.push(seg);
          continue;
        }
        if (segStart < selStart) {
          nextSegs.push({ ...cloneFmt(seg), text: seg.text.slice(0, selStart - segStart) });
        }
        const ovStart = Math.max(segStart, selStart) - segStart;
        const ovEnd = Math.min(segEnd, selEnd) - segStart;
        const patched = patchFn(cloneFmt(seg));
        nextSegs.push({ ...patched, text: seg.text.slice(ovStart, ovEnd) });
        if (segEnd > selEnd) {
          nextSegs.push({ ...cloneFmt(seg), text: seg.text.slice(selEnd - segStart) });
        }
      }

      state.segments = normalizeSegments(nextSegs);
      state.editorFormat = patchFn(cloneFmt(state.editorFormat));
      renderRichSegments({ start: selStart, end: selEnd });
      inlineInput.focus();
      setSelectionOffsets(inlineInput, selStart, selEnd);
      updateToolbarFromSelection();
      return;
    }

    // Case 2: No text highlighted — if uniform (1 segment), apply to whole text; if mixed, update active typing style
    state.editorFormat = patchFn(cloneFmt(state.editorFormat));
    if (state.segments.length <= 1) {
      state.segments = state.segments.map((seg) => ({
        ...patchFn(cloneFmt(seg)),
        text: seg.text,
      }));
      renderRichSegments(activeSel);
    }
    syncFormatUI();
  }

  function syncFormatUI() {
    const fmt = state.editorFormat;
    inlineFontSelect.value = fmt.fontChoice;
    inspFontSelect.value = fmt.fontChoice;
    inlineSizeInput.value = String(fmt.size);
    inspSizeInput.value = String(fmt.size);
    inlineColorInput.value = fmt.colorHex;
    inspColorInput.value = fmt.colorHex;

    const pairs = [
      [btnInlineBold, btnInspBold, fmt.bold],
      [btnInlineItalic, btnInspItalic, fmt.italic],
      [btnInlineUnderline, btnInspUnderline, fmt.underline],
      [btnInlineStrike, btnInspStrike, fmt.strike],
    ];
    for (const [b1, b2, active] of pairs) {
      b1.classList.toggle("active", active);
      b2.classList.toggle("active", active);
      b1.setAttribute("aria-pressed", String(active));
      b2.setAttribute("aria-pressed", String(active));
    }

    const decor =
      [fmt.underline ? "underline" : "", fmt.strike ? "line-through" : ""]
        .filter(Boolean)
        .join(" ") || "none";
    inspTextarea.style.fontWeight = fmt.bold ? "700" : "400";
    inspTextarea.style.fontStyle = fmt.italic ? "italic" : "normal";
    inspTextarea.style.textDecoration = decor;
    inspTextarea.style.color = fmt.colorHex;
    inspTextarea.style.fontFamily = getCssFontForChoice(fmt.fontChoice);

    checkLiveSubset(getRichPlainText());
  }

  function updateCopiedBanner() {
    const cf = state.copiedFormat;
    if (!cf) {
      copiedFormatBanner.hidden = true;
      return;
    }
    copiedFormatBanner.hidden = false;
    copiedFormatMeta.textContent = `${cf.fontName} · ${cf.size}pt`;
    copiedFormatText.textContent = cf.text;
  }

  function setMoveMode(enabled) {
    state.moveMode = Boolean(enabled);
    if (state.moveMode && state.addMode) {
      setAddMode(false);
    }
    state.moveSelectedId = null;
    btnMoveMode.classList.toggle("is-active", state.moveMode);
    btnMoveMode.setAttribute("aria-pressed", String(state.moveMode));
    if (mobMoveMode) mobMoveMode.classList.toggle("is-active", state.moveMode);
    document.body.classList.toggle("move-mode", state.moveMode);
    moveModeBanner.hidden = !state.moveMode;
    editTipBox.hidden = state.moveMode || state.addMode;

    if (state.moveMode) {
      deselectSpan();
      showToast("Move Mode ON — drag any text box to reposition", "info", 2400);
    } else {
      clearSnapGuides();
    }
    renderSpanOverlay();
  }

  function setAddMode(enabled) {
    state.addMode = Boolean(enabled);
    if (state.addMode && state.moveMode) {
      setMoveMode(false);
    }
    btnAddMode.classList.toggle("is-active", state.addMode);
    btnAddMode.setAttribute("aria-pressed", String(state.addMode));
    if (mobAddText) mobAddText.classList.toggle("is-active", state.addMode);
    document.body.classList.toggle("add-mode", state.addMode);
    addModeBanner.hidden = !state.addMode;
    editTipBox.hidden = state.moveMode || state.addMode;

    if (state.addMode) {
      deselectSpan();
      ensureSystemFontsLoaded();
      showToast("Add Text Mode ON — click anywhere on the page", "info", 2400);
    } else {
      state.addTargetPos = null;
      addCursorMarker.hidden = true;
      if (!state.selectedSpan) {
        inlinePopover.hidden = true;
      }
    }
  }

  function selectSpanForMove(spanId) {
    state.moveSelectedId = spanId;
    for (const el of spanLayer.querySelectorAll(".span-box")) {
      el.classList.toggle("selected", el.dataset.spanId === spanId);
    }
  }

  function clearSnapGuides() {
    snapLayer.textContent = "";
    for (const el of spanLayer.querySelectorAll(".span-box.snap-target")) {
      el.classList.remove("snap-target");
    }
  }

  function computeSmartSnap(dragSpan, rawDx, rawDy, disableSnap) {
    const pageW = state.pageData.width;
    const pageH = state.pageData.height;
    const [bx0, by0, bx1, by1] = dragSpan.bbox;
    const bw = bx1 - bx0;
    const bh = by1 - by0;

    // Clamp raw delta inside page boundaries
    let dx = Math.max(-bx0, Math.min(pageW - bx1, rawDx));
    let dy = Math.max(-by0, Math.min(pageH - by1, rawDy));

    if (disableSnap) {
      return { dx, dy, xMatches: [], yMatches: [], xGuide: null, yGuide: null };
    }

    const threshold = 5 / state.zoom;
    const others = (state.pageData.spans || []).filter((o) => o.id !== dragSpan.id);

    // Dragged candidate positions in PDF pts
    const candLeft = bx0 + dx;
    const candCenterX = candLeft + bw / 2;
    const candRight = candLeft + bw;

    const candTop = by0 + dy;
    const candMidY = candTop + bh / 2;
    const candBottom = candTop + bh;
    const candBaseY = dragSpan.origin[1] + dy;

    // Find best X snap
    let bestXDist = threshold;
    let bestXDelta = 0;
    let bestXVal = null;
    let bestXLabel = "";

    const testX = (targetX, anchorX, label) => {
      const diff = targetX - anchorX;
      const dist = Math.abs(diff);
      if (dist < bestXDist) {
        bestXDist = dist;
        bestXDelta = diff;
        bestXVal = targetX;
        bestXLabel = label;
      }
    };

    testX(pageW / 2, candCenterX, "Page Center");
    for (const o of others) {
      const [ox0, , ox1] = o.bbox;
      const ocx = (ox0 + ox1) / 2;
      testX(ox0, candLeft, "Left");
      testX(ocx, candCenterX, "Center");
      testX(ox1, candRight, "Right");
    }

    if (bestXVal !== null) {
      dx += bestXDelta;
    }

    // Find best Y snap (baseline first preference on exact tie)
    let bestYDist = threshold;
    let bestYDelta = 0;
    let bestYVal = null;
    let bestYLabel = "";

    const testY = (targetY, anchorY, label) => {
      const diff = targetY - anchorY;
      const dist = Math.abs(diff);
      if (dist < bestYDist) {
        bestYDist = dist;
        bestYDelta = diff;
        bestYVal = targetY;
        bestYLabel = label;
      }
    };

    testY(pageH / 2, candMidY, "Page Mid");
    for (const o of others) {
      const [, oy0, , oy1] = o.bbox;
      const omy = (oy0 + oy1) / 2;
      testY(o.origin[1], candBaseY, "Baseline");
      testY(oy0, candTop, "Top");
      testY(omy, candMidY, "Middle");
      testY(oy1, candBottom, "Bottom");
    }

    if (bestYVal !== null) {
      dy += bestYDelta;
    }

    // Collect all spans sharing the snapped lines so we can highlight & draw smart guides
    const eps = 0.6;
    const xMatches = [];
    if (bestXVal !== null) {
      for (const o of others) {
        const [ox0, , ox1] = o.bbox;
        const ocx = (ox0 + ox1) / 2;
        if (Math.abs(ox0 - bestXVal) < eps || Math.abs(ocx - bestXVal) < eps || Math.abs(ox1 - bestXVal) < eps) {
          xMatches.push(o);
        }
      }
    }

    const yMatches = [];
    if (bestYVal !== null) {
      for (const o of others) {
        const [, oy0, , oy1] = o.bbox;
        const omy = (oy0 + oy1) / 2;
        if (
          Math.abs(o.origin[1] - bestYVal) < eps ||
          Math.abs(oy0 - bestYVal) < eps ||
          Math.abs(omy - bestYVal) < eps ||
          Math.abs(oy1 - bestYVal) < eps
        ) {
          yMatches.push(o);
        }
      }
    }

    return {
      dx,
      dy,
      xGuide: bestXVal !== null ? { val: bestXVal, label: bestXLabel } : null,
      yGuide: bestYVal !== null ? { val: bestYVal, label: bestYLabel } : null,
      xMatches,
      yMatches,
    };
  }

  function renderSmartGuides(dragSpan, snapResult) {
    clearSnapGuides();
    const z = state.zoom;
    const [bx0, by0, bx1, by1] = dragSpan.bbox;
    const gx0 = (bx0 + snapResult.dx) * z;
    const gy0 = (by0 + snapResult.dy) * z;
    const gx1 = (bx1 + snapResult.dx) * z;
    const gy1 = (by1 + snapResult.dy) * z;

    if (snapResult.xGuide) {
      let minY = gy0;
      let maxY = gy1;
      if (snapResult.xMatches.length === 0) {
        minY = 0;
        maxY = state.pageData.height * z;
      } else {
        for (const m of snapResult.xMatches) {
          minY = Math.min(minY, m.bbox[1] * z);
          maxY = Math.max(maxY, m.bbox[3] * z);
          const el = spanLayer.querySelector(`.span-box[data-span-id="${m.id}"]`);
          if (el) el.classList.add("snap-target");
        }
      }
      const line = document.createElement("div");
      line.className = "snap-line-v";
      line.style.left = `${Math.round(snapResult.xGuide.val * z)}px`;
      line.style.top = `${Math.max(0, Math.round(minY - 8))}px`;
      line.style.height = `${Math.max(12, Math.round(maxY - minY + 16))}px`;
      snapLayer.appendChild(line);

      const badge = document.createElement("div");
      badge.className = "snap-badge";
      badge.textContent = snapResult.xGuide.label;
      badge.style.left = `${Math.round(snapResult.xGuide.val * z + 5)}px`;
      badge.style.top = `${Math.max(4, Math.round(gy0 - 18))}px`;
      snapLayer.appendChild(badge);
    }

    if (snapResult.yGuide) {
      let minX = gx0;
      let maxX = gx1;
      if (snapResult.yMatches.length === 0) {
        minX = 0;
        maxX = state.pageData.width * z;
      } else {
        for (const m of snapResult.yMatches) {
          minX = Math.min(minX, m.bbox[0] * z);
          maxX = Math.max(maxX, m.bbox[2] * z);
          const el = spanLayer.querySelector(`.span-box[data-span-id="${m.id}"]`);
          if (el) el.classList.add("snap-target");
        }
      }
      const line = document.createElement("div");
      line.className = "snap-line-h";
      line.style.top = `${Math.round(snapResult.yGuide.val * z)}px`;
      line.style.left = `${Math.max(0, Math.round(minX - 8))}px`;
      line.style.width = `${Math.max(12, Math.round(maxX - minX + 16))}px`;
      snapLayer.appendChild(line);

      const badge = document.createElement("div");
      badge.className = "snap-badge";
      badge.textContent = snapResult.yGuide.label;
      badge.style.left = `${Math.max(4, Math.round(gx1 + 6))}px`;
      badge.style.top = `${Math.max(4, Math.round(snapResult.yGuide.val * z - 16))}px`;
      snapLayer.appendChild(badge);
    }
  }

  function attachSpanMoveHandlers(box, sp) {
    let pointerId = null;
    let startClientX = 0;
    let startClientY = 0;
    let dragging = false;
    let ghostEl = null;
    let lastDx = 0;
    let lastDy = 0;

    box.addEventListener("pointerdown", (e) => {
      if (!state.moveMode || state.busy || e.button !== 0) return;
      pointerId = e.pointerId;
      startClientX = e.clientX;
      startClientY = e.clientY;
      dragging = false;
      lastDx = 0;
      lastDy = 0;
      box.setPointerCapture(e.pointerId);
      e.preventDefault();
      e.stopPropagation();
    });

    box.addEventListener("pointermove", (e) => {
      if (e.pointerId !== pointerId || !state.moveMode) return;
      const moveDist = Math.hypot(e.clientX - startClientX, e.clientY - startClientY);
      if (!dragging && moveDist < 3) return;

      if (!dragging) {
        dragging = true;
        selectSpanForMove(sp.id);
        box.classList.add("is-dragging-origin");

        ghostEl = document.createElement("div");
        ghostEl.className = "drag-ghost";
        const z = state.zoom;
        const [bx0, by0, bx1, by1] = sp.bbox;
        ghostEl.style.width = `${Math.max(8, (bx1 - bx0) * z)}px`;
        ghostEl.style.height = `${Math.max(10, (by1 - by0) * z)}px`;

        const textSpan = document.createElement("span");
        textSpan.className = "drag-ghost-text";
        textSpan.textContent = sp.text;
        textSpan.style.fontSize = `${Math.max(9, Math.round(sp.size * z * 0.92))}px`;
        textSpan.style.color = sp.color_hex;
        ghostEl.appendChild(textSpan);
      }

      const rawDx = (e.clientX - startClientX) / state.zoom;
      const rawDy = (e.clientY - startClientY) / state.zoom;
      const snap = computeSmartSnap(sp, rawDx, rawDy, e.shiftKey);
      lastDx = snap.dx;
      lastDy = snap.dy;

      renderSmartGuides(sp, snap);

      const z = state.zoom;
      ghostEl.style.left = `${Math.round((sp.bbox[0] + lastDx) * z)}px`;
      ghostEl.style.top = `${Math.round((sp.bbox[1] + lastDy) * z)}px`;
      snapLayer.appendChild(ghostEl);
    });

    const finishDrag = async (e) => {
      if (e.pointerId !== pointerId) return;
      pointerId = null;
      box.classList.remove("is-dragging-origin");
      clearSnapGuides();

      if (!dragging) {
        selectSpanForMove(sp.id);
        return;
      }
      dragging = false;

      if (Math.hypot(lastDx, lastDy) >= 0.4) {
        await commitSpanMove(sp, lastDx, lastDy);
      }
    };

    box.addEventListener("pointerup", finishDrag);
    box.addEventListener("pointercancel", finishDrag);
  }

  async function commitSpanMove(sp, deltaX, deltaY) {
    if (!state.docId || state.busy) return;
    setBusy(true);
    try {
      const res = await apiJson(
        `/api/doc/${state.docId}/page/${state.pageNum}/move`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            span_id: sp.id,
            delta_x: deltaX,
            delta_y: deltaY,
          }),
        }
      );

      state.pageData = res.page_data;
      state.docInfo.can_undo = res.can_undo;
      state.docInfo.can_redo = res.can_redo;
      state.docInfo.edit_count = res.edit_count;
      const targetOx = sp.origin[0] + deltaX;
      const targetOy = sp.origin[1] + deltaY;
      const movedMatch = (state.pageData?.spans || []).find(
        (s) =>
          s.text === sp.text &&
          Math.abs(s.origin[0] - targetOx) < 2 &&
          Math.abs(s.origin[1] - targetOy) < 2
      );
      state.moveSelectedId = movedMatch ? movedMatch.id : null;
      if (res.changed) {
        state.editLog.push({
          oldText: `Moved "${sp.text}"`,
          newText: sp.text,
          font: res.font_report?.primary_font || sp.font,
        });
        state.redoLog = [];
      }

      pageImage.src = buildPageImageUrl();
      renderSpanOverlay();
      updateToolbar();

      const rep = res.font_report;
      showToast(
        rep.exact_font_preserved
          ? `Moved in exact PDF font: ${rep.primary_font}`
          : `Moved text (${rep.primary_font})`,
        "ok",
        2400
      );
    } catch (err) {
      showToast(`Move failed: ${err.message}`, "error", 4500);
    } finally {
      setBusy(false);
    }
  }

  function selectSpan(sp) {
    state.addTargetPos = null;
    state.boxWidth = null;
    state.autoFitNext = false;
    state.lastPreflight = null;
    clearOverlapVisuals();
    inspBoxWidth.value = "";
    inspAvailWidth.textContent = "Safe: — pt";
    inspLayoutNote.textContent = "";
    addCursorMarker.hidden = true;
    state.selectedSpan = sp;
    state.anchor = "left";
    updateAnchorButtons();

    for (const el of spanLayer.querySelectorAll(".span-box")) {
      el.classList.toggle("selected", el.dataset.spanId === sp.id);
    }

    const fontMeta = (state.pageData && state.pageData.fonts[sp.font_key]) || null;
    const origLabel = (fontMeta && fontMeta.name) || sp.font || "Unknown Font";

    docSummaryPanel.hidden = true;
    spanPanel.hidden = false;
    inspFontName.textContent = origLabel;
    inspFontSize.textContent = `${sp.size} pt`;
    inspColorSwatch.style.background = sp.color_hex;
    inspColorHex.textContent = sp.color_hex;
    inspOriginalText.textContent = sp.text;

    if (fontMeta) {
      if (fontMeta.is_standard14) {
        inspSubsetPill.textContent = "Standard PDF Font";
      } else if (fontMeta.is_subset) {
        inspSubsetPill.textContent = fontMeta.embedded_resolved ? "Embedded Subset" : "Subset";
      } else {
        inspSubsetPill.textContent = "Full Embedded Font";
      }
    } else {
      inspSubsetPill.textContent = "Embedded";
    }

    // Populate Font dropdowns with PDF original font FIRST so font never changes accidentally
    populateFontSelects(origLabel);
    const baseFmt = {
      fontChoice: "__original__",
      size: Number(sp.size) || 12,
      colorHex: sp.color_hex || "#18181b",
      bold: Boolean(sp.is_bold),
      italic: Boolean(sp.is_italic),
      underline: Boolean(sp.underline),
      strike: Boolean(sp.strike),
    };
    state.editorFormat = cloneFmt(baseFmt);
    state.segments = [{ ...baseFmt, text: sp.text }];
    state.lastInlineSelection = null;

    inspTextarea.value = sp.text;
    inlineLockDot.hidden = false;
    inlineFontLabel.textContent = `${origLabel} · ${sp.size}pt`;
    btnInlineApply.textContent = "Apply";
    btnInlineCopy.title = "Copy / Duplicate text with same format";
    btnInlineDelete.title = "Delete selected text";
    btnInlineCopy.hidden = false;
    btnInlineDelete.hidden = false;

    const z = state.zoom;
    const [x0, y0, x1, y1] = sp.bbox;
    const stageW = pageStage.clientWidth;
    const stageH = pageStage.clientHeight;
    const spanPxW = (x1 - x0) * z;
    const popW = Math.min(Math.max(480, spanPxW + 48), Math.max(300, stageW - 16), 820);
    inlinePopover.style.width = `${Math.round(popW)}px`;

    const popLeft = Math.max(8, Math.min(stageW - popW - 8, x0 * z));
    let popTop = y1 * z + 8;
    if (popTop + 215 > stageH) {
      popTop = Math.max(8, y0 * z - 215);
    }
    inlinePopover.style.left = `${Math.round(popLeft)}px`;
    inlinePopover.style.top = `${Math.round(popTop)}px`;
    inlinePopover.hidden = false;

    renderRichSegments();
    syncFormatUI();
    inlineInput.focus();
    setSelectionOffsets(inlineInput, sp.text.length, sp.text.length);
    state.lastInlineSelection = { start: sp.text.length, end: sp.text.length };

    if (!state.fontsLoaded) {
      ensureSystemFontsLoaded().then(() => {
        if (state.selectedSpan && state.selectedSpan.id === sp.id) {
          const curVal = state.editorFormat.fontChoice;
          populateFontSelects(origLabel);
          state.editorFormat.fontChoice = curVal;
          inlineFontSelect.value = curVal;
          inspFontSelect.value = curVal;
        }
      });
    }
  }

  function openAddTextAt(pdfX, pdfY, prefill = null) {
    state.selectedSpan = null;
    state.boxWidth = null;
    state.autoFitNext = false;
    state.lastPreflight = null;
    clearOverlapVisuals();
    state.addTargetPos = { x: pdfX, y: pdfY };
    spanPanel.hidden = true;
    docSummaryPanel.hidden = false;

    const z = state.zoom;
    addCursorMarker.style.left = `${Math.round(pdfX * z)}px`;
    addCursorMarker.style.top = `${Math.round(pdfY * z)}px`;
    addCursorMarker.hidden = false;

    const docFonts = (state.pageData && state.pageData.doc_fonts) || [];
    const defaultFontChoice = docFonts.length > 0
      ? `doc:${docFonts[0].font_key}`
      : "std:Helvetica";

    populateFontSelects(null);
    if (prefill) {
      let choice = prefill.fontChoice || defaultFontChoice;
      if (choice === "__original__" && prefill.fontKey) {
        choice = `doc:${prefill.fontKey}`;
      }
      const hasOption = Array.from(inlineFontSelect.options).some((o) => o.value === choice);
      state.editorFormat = {
        fontChoice: hasOption ? choice : defaultFontChoice,
        size: Number(prefill.size) || 12,
        colorHex: prefill.colorHex || "#18181b",
        bold: Boolean(prefill.bold),
        italic: Boolean(prefill.italic),
        underline: Boolean(prefill.underline),
        strike: Boolean(prefill.strike),
      };
      if (prefill.segments && prefill.segments.length > 0) {
        state.segments = normalizeSegments(prefill.segments);
      } else {
        state.segments = prefill.text ? [{ ...cloneFmt(state.editorFormat), text: prefill.text }] : [];
      }
    } else {
      state.editorFormat = {
        fontChoice: defaultFontChoice,
        size: 12,
        colorHex: "#18181b",
        bold: false,
        italic: false,
        underline: false,
        strike: false,
      };
      state.segments = [];
    }
    state.lastInlineSelection = null;

    inlineLockDot.hidden = true;
    inlineFontLabel.textContent = "Add New Text";
    btnInlineApply.textContent = "Add Text";
    btnInlineCopy.title = "Copy text & format";
    btnInlineDelete.title = "Close new text box";
    btnInlineCopy.hidden = false;
    btnInlineDelete.hidden = false;

    const stageW = pageStage.clientWidth;
    const stageH = pageStage.clientHeight;
    const popW = Math.min(480, Math.max(300, stageW - 16));
    inlinePopover.style.width = `${Math.round(popW)}px`;

    const popLeft = Math.max(8, Math.min(stageW - popW - 8, pdfX * z));
    let popTop = pdfY * z + 12;
    if (popTop + 215 > stageH) {
      popTop = Math.max(8, pdfY * z - 215);
    }
    inlinePopover.style.left = `${Math.round(popLeft)}px`;
    inlinePopover.style.top = `${Math.round(popTop)}px`;
    inlinePopover.hidden = false;

    renderRichSegments();
    syncFormatUI();
    inlineInput.focus();
  }

  function clearOverlapVisuals() {
    overlapLayer.textContent = "";
    for (const el of spanLayer.querySelectorAll(".span-box.overlap-target")) {
      el.classList.remove("overlap-target");
    }
  }

  function setFontStateBadge(status) {
    inlineStateBadge.className = "font-state-badge";
    if (status === "unsupported") {
      inlineStateBadge.classList.add("state-unsupported");
      inlineStateBadge.textContent = "Unsupported Characters";
    } else if (status === "fallback") {
      inlineStateBadge.classList.add("state-fallback");
      inlineStateBadge.textContent = "Fallback Font Used";
    } else {
      inlineStateBadge.classList.add("state-exact");
      inlineStateBadge.textContent = "Exact Original Font";
    }
  }

  function containsBengali(str) {
    return /[\u0980-\u09FF]/.test(str || "");
  }

  function applyBengaliFontChoice(fontFamily) {
    const choice = `sys:${fontFamily}`;
    const hasOpt = Array.from(inlineFontSelect.options).some((o) => o.value === choice);
    if (!hasOpt) {
      showToast(`${fontFamily} is not available on this server.`, "error");
      return;
    }
    state.segments = state.segments.map((s) => ({
      ...cloneFmt(s),
      fontChoice: choice,
      text: s.text,
    }));
    state.editorFormat.fontChoice = choice;
    renderRichSegments(state.lastInlineSelection);
    syncFormatUI();
    showToast(`Switched to ${fontFamily} (HarfBuzz Bengali shaping)`, "ok", 2400);
  }

  function renderPreflightFeedback(pf) {
    state.lastPreflight = pf;
    clearOverlapVisuals();
    inlinePreflightActions.textContent = "";
    inlinePreflightBox.hidden = true;
    inlinePreflightBox.classList.remove("is-danger");

    if (!pf) return;
    const fr = pf.font_report || {};
    const lr = pf.layout_report || {};
    const msgs = [];
    let isDanger = false;

    // 1. Font State (3 states: exact / fallback / unsupported)
    const status = fr.font_status || (fr.exact_font_preserved ? "exact" : "fallback");
    setFontStateBadge(status);

    if (status === "unsupported") {
      isDanger = true;
      const bad = (fr.unsupported_chars || []).map((c) => `'${c}'`).join(", ");
      const msg = `Unsupported character(s) ${bad} cannot be rendered cleanly.`;
      msgs.push(msg);
      setStatusMessage(inspSubsetLive, "status-warn", msg);
      setStatusMessage(inlineSubsetStatus, "status-warn", msg);
    } else if (status === "fallback") {
      const fbName = fr.fallback_font || fr.matched_system_font || fr.primary_font || "Fallback font";
      const missingCount = (fr.missing_from_subset || []).length;
      if (fr.bengali_used && state.editorFormat.fontChoice === "__original__") {
        msgs.push(`Original font "${fr.primary_font}" lacks Bengali glyphs — will use "${fbName}" with HarfBuzz shaping.`);
      } else if (missingCount > 0) {
        msgs.push(`Fallback font "${fbName}" will be used for ${missingCount} missing character(s).`);
      }
      const statusText = `Fallback Font Used: ${fbName}`;
      setStatusMessage(inspSubsetLive, "status-info", statusText);
      setStatusMessage(inlineSubsetStatus, "status-info", statusText);
    } else {
      const okMsg = `Exact Original Font (${fr.primary_font || "PDF"}).`;
      setStatusMessage(inspSubsetLive, "status-ok", okMsg);
      setStatusMessage(inlineSubsetStatus, "status-ok", okMsg);
    }

    // Quick Bengali font buttons when Bengali text is detected
    const plain = getRichPlainText();
    if (containsBengali(plain)) {
      for (const bnFam of ["Noto Sans Bengali", "Noto Serif Bengali"]) {
        if (state.bengaliFonts.includes(bnFam) && state.editorFormat.fontChoice !== `sys:${bnFam}`) {
          const b = document.createElement("button");
          b.type = "button";
          b.className = "btn btn-ghost btn-xs";
          b.textContent = `Use ${bnFam}`;
          b.addEventListener("click", () => applyBengaliFontChoice(bnFam));
          inlinePreflightActions.appendChild(b);
        }
      }
    }

    // 2. Layout / Overlap / Overflow Analysis
    if (lr && typeof lr.available_width === "number") {
      inspAvailWidth.textContent = `Safe: ${Math.round(lr.available_width)} pt`;
    }

    if (lr && lr.has_collision) {
      isDanger = true;
      const z = state.zoom;
      const [px0, py0, px1, py1] = lr.projected_bbox || [0, 0, 0, 0];
      if (px1 > px0 && py1 > py0) {
        const ghost = document.createElement("div");
        ghost.className = "overlap-ghost";
        ghost.style.left = `${Math.round(px0 * z)}px`;
        ghost.style.top = `${Math.round(py0 * z)}px`;
        ghost.style.width = `${Math.round((px1 - px0) * z)}px`;
        ghost.style.height = `${Math.round((py1 - py0) * z)}px`;
        const tag = document.createElement("span");
        tag.className = "overlap-tag";
        tag.textContent = lr.overflows_page ? "Exceeds Page" : "Overlaps Neighbor";
        ghost.appendChild(tag);
        overlapLayer.appendChild(ghost);
      }

      const colNames = [];
      for (const ov of [...(lr.overlaps_spans || []), ...(lr.vertical_overlaps || [])]) {
        colNames.push(`"${ov.text}"`);
        const el = spanLayer.querySelector(`.span-box[data-span-id="${ov.id}"]`);
        if (el) el.classList.add("overlap-target");
      }

      const reasons = [];
      if (colNames.length > 0) reasons.push(`overlaps ${colNames.slice(0, 2).join(", ")}`);
      if (lr.overflows_container) reasons.push("crosses table/box border");
      if (lr.overflows_page) reasons.push("exceeds page edge");

      const warnText = `Layout warning: Text ${reasons.join(" and ")} (${Math.round(lr.measured_width)}pt vs ${Math.round(lr.available_width)}pt safe).`;
      msgs.push(warnText);
      inspLayoutNote.textContent = warnText;

      if (lr.suggested_fit_size && lr.suggested_fit_size < (lr.applied_size || 12)) {
        const btnFit = document.createElement("button");
        btnFit.type = "button";
        btnFit.className = "btn btn-primary btn-xs";
        btnFit.textContent = `Auto Fit (${lr.suggested_fit_size} pt)`;
        btnFit.addEventListener("click", () => {
          state.boxWidth = null;
          inspBoxWidth.value = "";
          applyFormatChange((f) => ({ ...f, size: lr.suggested_fit_size }));
          showToast(`Preview size adjusted to ${lr.suggested_fit_size} pt`, "ok", 2400);
        });
        inlinePreflightActions.appendChild(btnFit);
      }

      if (lr.recommended_box_width && lr.recommended_box_width >= 40 && !state.boxWidth) {
        const btnWrap = document.createElement("button");
        btnWrap.type = "button";
        btnWrap.className = "btn btn-ghost btn-xs";
        btnWrap.textContent = `Wrap to Box (${Math.round(lr.recommended_box_width)} pt)`;
        btnWrap.addEventListener("click", () => {
          state.boxWidth = Math.round(lr.recommended_box_width);
          inspBoxWidth.value = String(state.boxWidth);
          schedulePreflight(true);
          showToast(`Wrapped to ${state.boxWidth} pt box width`, "info", 2400);
        });
        inlinePreflightActions.appendChild(btnWrap);
      }
    } else if (lr && lr.wrapped) {
      inspLayoutNote.textContent = `Wrapped into ${lr.line_count} line(s) within ${state.boxWidth} pt box.`;
    } else {
      inspLayoutNote.textContent = "";
    }

    if (msgs.length > 0 || inlinePreflightActions.childElementCount > 0) {
      inlinePreflightMsg.textContent = msgs.join(" ");
      inlinePreflightBox.classList.toggle("is-danger", isDanger);
      inlinePreflightBox.hidden = false;
    }
  }

  function schedulePreflight(immediate = false) {
    clearTimeout(state.preflightTimer);
    if (!state.docId || (!state.selectedSpan && !state.addTargetPos)) return;
    const run = async () => {
      const plain = getRichPlainText();
      if (!plain) {
        clearOverlapVisuals();
        inlinePreflightBox.hidden = true;
        return;
      }
      try {
        const fmt = state.segments.length === 1 ? state.segments[0] : state.editorFormat;
        const body = {
          span_id: state.selectedSpan ? state.selectedSpan.id : null,
          new_text: plain,
          anchor: state.anchor,
          font_choice: fmt.fontChoice,
          size: fmt.size,
          color_hex: fmt.colorHex,
          bold: fmt.bold,
          italic: fmt.italic,
          underline: fmt.underline,
          strike: fmt.strike,
          segments: buildApiSegments(),
          box_width: state.boxWidth,
          x: state.addTargetPos ? state.addTargetPos.x : null,
          y: state.addTargetPos ? state.addTargetPos.y + (Number(fmt.size) || 12) * 0.35 : null,
          source_page_num: state.editorFormat.sourcePageNum ?? null,
          source_font_key: state.editorFormat.fontKey ?? null,
        };
        const pf = await apiJson(`/api/doc/${state.docId}/page/${state.pageNum}/preflight`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        });
        if (state.selectedSpan || state.addTargetPos) {
          renderPreflightFeedback(pf);
        }
      } catch (_err) {
        // Non-fatal
      }
    };
    if (immediate) run();
    else state.preflightTimer = setTimeout(run, 180);
  }

  function deselectSpan() {
    clearTimeout(state.preflightTimer);
    state.selectedSpan = null;
    state.addTargetPos = null;
    state.boxWidth = null;
    state.lastPreflight = null;
    clearOverlapVisuals();
    inlinePreflightBox.hidden = true;
    addCursorMarker.hidden = true;
    inlinePopover.hidden = true;
    spanPanel.hidden = true;
    docSummaryPanel.hidden = false;
    for (const el of spanLayer.querySelectorAll(".span-box.selected")) {
      el.classList.remove("selected");
    }
  }

  function checkLiveSubset(text) {
    if (state.addTargetPos) {
      const bn = containsBengali(text);
      setFontStateBadge(bn && !/noto.*bengali|nirmala|solaiman|rupali/i.test(getSelectedFontDisplayName()) ? "fallback" : "exact");
      const msg = `Placing new text at (${Math.round(state.addTargetPos.x)}, ${Math.round(state.addTargetPos.y)} pt)`;
      setStatusMessage(inlineSubsetStatus, "status-info", msg);
      schedulePreflight();
      return;
    }

    const sp = state.selectedSpan;
    if (!sp || !state.pageData) return;

    const isMixed = state.segments.length > 1;
    const fmt = state.segments.length === 1 ? state.segments[0] : state.editorFormat;
    const fontMeta = state.pageData.fonts[sp.font_key];

    // Always inspect missing characters in original font (even for Standard 14 like Times-Roman!)
    const missing = [];
    if (fontMeta && (fontMeta.available_codepoints || []).length > 0) {
      const avail = new Set(fontMeta.available_codepoints);
      for (const ch of text) {
        if (ch === "\n" || ch === "\r" || ch === "\t") continue;
        const cp = ch.codePointAt(0);
        if (cp === 32) {
          if (!avail.has(32) && !avail.has(160)) missing.push(ch);
        } else if (!avail.has(cp)) {
          if (!missing.includes(ch)) missing.push(ch);
        }
      }
    }

    if (fmt.fontChoice !== "__original__" || isMixed) {
      setFontStateBadge("fallback");
      const msg = isMixed
        ? "Partial formatting active — styled per selection."
        : `Using selected font "${getSelectedFontDisplayName()}".`;
      setStatusMessage(inspSubsetLive, "status-info", msg);
      setStatusMessage(inlineSubsetStatus, "status-info", msg);
    } else if (!fontMeta || !fontMeta.embedded_resolved || (fontMeta.available_codepoints || []).length === 0) {
      setFontStateBadge("fallback");
      const msg = fontMeta?.system_match
        ? `Matched to installed "${fontMeta.system_match}".`
        : "Embedded font has restricted encoding; fallback checked before Apply.";
      setStatusMessage(inspSubsetLive, "status-info", msg);
      setStatusMessage(inlineSubsetStatus, "status-info", msg);
    } else if (missing.length === 0) {
      setFontStateBadge("exact");
      const msg = fontMeta.is_standard14
        ? `Exact Original Font (${fontMeta.name}).`
        : "100% Exact Original PDF Font — no font change.";
      setStatusMessage(inspSubsetLive, "status-ok", msg);
      setStatusMessage(inlineSubsetStatus, "status-ok", msg);
    } else {
      setFontStateBadge("fallback");
      const charsList = missing.slice(0, 5).map((c) => `'${c}'`).join(", ") + (missing.length > 5 ? "…" : "");
      const msg = containsBengali(text)
        ? `Bengali characters (${charsList}) missing in ${fontMeta.name} — fallback shaping will be used.`
        : `Character(s) ${charsList} missing in ${fontMeta.name} — fallback font will be used.`;
      setStatusMessage(inspSubsetLive, "status-warn", msg);
      setStatusMessage(inlineSubsetStatus, "status-warn", msg);
    }

    schedulePreflight();
  }

  function updateAnchorButtons() {
    const isLeft = state.anchor === "left";
    btnAnchorLeft.classList.toggle("active", isLeft);
    btnAnchorRight.classList.toggle("active", !isLeft);
    btnAnchorLeft.setAttribute("aria-pressed", String(isLeft));
    btnAnchorRight.setAttribute("aria-pressed", String(!isLeft));
  }

  function setBusy(busy) {
    state.busy = busy;
    btnInlineApply.disabled = busy;
    btnInlineCopy.disabled = busy;
    btnInlineDelete.disabled = busy;
    btnInspApply.disabled = busy;
    btnInspCopy.disabled = busy;
    btnInspDelete.disabled = busy;
  }

  function buildApiSegments(segments = state.segments) {
    return segments
      .filter((s) => s.text && s.text.length > 0)
      .map((s) => ({
        text: s.text,
        font_choice: s.fontChoice,
        size: s.size,
        color_hex: s.colorHex,
        bold: s.bold,
        italic: s.italic,
        underline: s.underline,
        strike: s.strike,
      }));
  }

  function rememberCopiedFormat(text, fontName, fontKey = null, segments = null) {
    const fmt = state.editorFormat;
    state.copiedFormat = {
      text,
      fontChoice: fmt.fontChoice,
      fontName,
      fontKey,
      sourcePageNum: state.pageNum,
      size: fmt.size,
      colorHex: fmt.colorHex,
      bold: fmt.bold,
      italic: fmt.italic,
      underline: fmt.underline,
      strike: fmt.strike,
      segments: segments ? segments.map((s) => ({ ...cloneFmt(s), text: s.text })) : null,
    };
    updateCopiedBanner();
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).catch(() => {});
    }
  }

  async function duplicateSelectedSpan() {
    if (!state.selectedSpan || !state.docId || state.busy) return;
    const sp = state.selectedSpan;
    const fmt = state.editorFormat;
    const currentText = getRichPlainText();
    const dupText = currentText || sp.text;
    const apiSegs = currentText ? buildApiSegments() : null;
    const fontLabel = getSelectedFontDisplayName().replace(/^Original:\s*/i, "");

    rememberCopiedFormat(dupText, fontLabel, sp.font_key, state.segments);
    setBusy(true);
    try {
      const res = await apiJson(
        `/api/doc/${state.docId}/page/${state.pageNum}/duplicate`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            span_id: sp.id,
            override_text: dupText,
            font_choice: fmt.fontChoice,
            size: fmt.size,
            color_hex: fmt.colorHex,
            bold: fmt.bold,
            italic: fmt.italic,
            underline: fmt.underline,
            strike: fmt.strike,
            segments: apiSegs,
          }),
        }
      );

      state.pageData = res.page_data;
      state.docInfo.can_undo = res.can_undo;
      state.docInfo.can_redo = res.can_redo;
      state.docInfo.edit_count = res.edit_count;
      state.editLog.push({
        oldText: `Copied "${sp.text}"`,
        newText: res.new_text,
        font: res.font_report?.primary_font || sp.font,
      });
      state.redoLog = [];

      pageImage.src = buildPageImageUrl();
      renderSpanOverlay();
      updateToolbar();

      // Select the newly duplicated span so user can edit or move it right away
      const [nox, noy] = res.new_origin || [0, 0];
      const dupMatch = (state.pageData?.spans || []).find(
        (s) =>
          s.text === res.new_text &&
          Math.abs(s.origin[0] - nox) < 3 &&
          Math.abs(s.origin[1] - noy) < 3
      );
      if (dupMatch) {
        selectSpan(dupMatch);
      } else {
        deselectSpan();
      }
      showToast(`Copied with exact format (${res.font_report?.primary_font || fontLabel})`, "ok");
    } catch (err) {
      showToast(`Copy failed: ${err.message}`, "error", 5000);
    } finally {
      setBusy(false);
    }
  }

  async function commitAddText(textValue, overridePos = null, overrideFormat = null) {
    if (!state.docId || state.busy) return;
    const text = (textValue || "").trimEnd();
    if (!text.trim()) {
      showToast("Please type some text to add.", "error", 2500);
      return;
    }
    const pos = overridePos || state.addTargetPos;
    if (!pos) return;
    const fmt = overrideFormat || state.editorFormat;
    const baselineY = pos.y + (Number(fmt.size) || 12) * 0.35;
    const apiSegs = !overrideFormat && state.segments.length > 0 ? buildApiSegments() : null;

    setBusy(true);
    try {
      const res = await apiJson(
        `/api/doc/${state.docId}/page/${state.pageNum}/add`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            text,
            x: pos.x,
            y: baselineY,
            font_choice: fmt.fontChoice,
            size: fmt.size,
            color_hex: fmt.colorHex,
            bold: fmt.bold,
            italic: fmt.italic,
            underline: fmt.underline,
            strike: fmt.strike,
            source_page_num: fmt.sourcePageNum ?? null,
            source_font_key: fmt.fontKey ?? null,
            segments: apiSegs,
            box_width: state.boxWidth,
            auto_fit: state.autoFitNext,
          }),
        }
      );

      state.pageData = res.page_data;
      state.docInfo.can_undo = res.can_undo;
      state.docInfo.can_redo = res.can_redo;
      state.docInfo.edit_count = res.edit_count;
      state.editLog.push({
        oldText: "(Added text)",
        newText: text,
        font: res.font_report?.fallback_font || res.font_report?.primary_font || "Text",
      });
      state.redoLog = [];

      setAddMode(false);
      deselectSpan();
      pageImage.src = buildPageImageUrl();
      renderSpanOverlay();
      updateToolbar();

      const rep = res.font_report || {};
      const msg = rep.font_status === "fallback"
        ? `Added text using fallback "${rep.fallback_font || rep.primary_font}"`
        : `Added text (${rep.primary_font || "PDF"})`;
      showToast(msg, "ok");
    } catch (err) {
      showToast(`Add text failed: ${err.message}`, "error", 5000);
    } finally {
      state.autoFitNext = false;
      setBusy(false);
    }
  }

  async function applyCurrentEdit(newTextOverride = null, skipGuard = false) {
    if (state.addTargetPos) {
      const txt = newTextOverride !== null ? newTextOverride : getRichPlainText();
      await commitAddText(txt);
      return;
    }

    if (!state.selectedSpan || !state.docId || state.busy) return;
    const sp = state.selectedSpan;
    const isDelete = newTextOverride === "";
    const newText = isDelete ? "" : newTextOverride !== null ? newTextOverride : getRichPlainText();
    const activeSegs = isDelete ? [] : state.segments;
    const isMixed = activeSegs.length > 1;
    const fmt = activeSegs.length === 1 ? activeSegs[0] : state.editorFormat;

    const styleChanged =
      !isDelete &&
      (isMixed ||
        fmt.fontChoice !== "__original__" ||
        Math.abs(fmt.size - Number(sp.size)) >= 0.05 ||
        fmt.colorHex.toLowerCase() !== (sp.color_hex || "").toLowerCase() ||
        fmt.bold !== Boolean(sp.is_bold) ||
        fmt.italic !== Boolean(sp.is_italic) ||
        fmt.underline !== Boolean(sp.underline) ||
        fmt.strike !== Boolean(sp.strike) ||
        Boolean(state.boxWidth) ||
        state.autoFitNext);

    if (newText === sp.text && !styleChanged) {
      deselectSpan();
      return;
    }

    // Pre-Apply Safety Guard: warn before silent unsupported glyphs or neighbor/table collisions
    if (!isDelete && !skipGuard && !state.autoFitNext) {
      try {
        const pf = await apiJson(`/api/doc/${state.docId}/page/${state.pageNum}/preflight`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            span_id: sp.id,
            new_text: newText,
            anchor: state.anchor,
            font_choice: fmt.fontChoice,
            size: fmt.size,
            color_hex: fmt.colorHex,
            bold: fmt.bold,
            italic: fmt.italic,
            underline: fmt.underline,
            strike: fmt.strike,
            segments: buildApiSegments(activeSegs),
            box_width: state.boxWidth,
          }),
        });
        renderPreflightFeedback(pf);
        const fr = pf.font_report || {};
        const lr = pf.layout_report || {};

        if (fr.font_status === "unsupported") {
          openConfirmModal({
            title: "Unsupported Characters Detected",
            message: `Character(s) ${(fr.unsupported_chars || []).join(", ")} are missing from both the PDF font and available fallback fonts, so they may not render correctly.`,
            confirmLabel: "Apply Anyway",
            onConfirm: () => applyCurrentEdit(newText, true),
          });
          return;
        }

        if (lr.has_collision) {
          const ovNames = (lr.overlaps_spans || []).map((o) => `"${o.text}"`).join(", ");
          const fitHint = lr.suggested_fit_size
            ? ` Suggested Auto Fit size: ${lr.suggested_fit_size} pt.`
            : "";
          openConfirmModal({
            title: "Text Overlaps Neighbor or Boundary",
            message: `This text (${Math.round(lr.measured_width)} pt) exceeds the safe space (${Math.round(lr.available_width)} pt)${ovNames ? ` and overlaps ${ovNames}` : ""}.${fitHint} Use Auto Fit / Wrap Box in the editor, or apply anyway?`,
            confirmLabel: lr.suggested_fit_size ? `Auto Fit (${lr.suggested_fit_size} pt)` : "Apply Anyway",
            onConfirm: () => {
              if (lr.suggested_fit_size) {
                state.autoFitNext = true;
              }
              applyCurrentEdit(newText, true);
            },
          });
          return;
        }
      } catch (_err) {
        // Proceed if preflight check itself failed transiently
      }
    }

    const prevText = sp.text;
    const prevFont = sp.font;
    setBusy(true);
    try {
      const res = await apiJson(
        `/api/doc/${state.docId}/page/${state.pageNum}/edit`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            span_id: sp.id,
            new_text: newText,
            anchor: state.anchor,
            font_choice: fmt.fontChoice,
            size: fmt.size,
            color_hex: fmt.colorHex,
            bold: fmt.bold,
            italic: fmt.italic,
            underline: fmt.underline,
            strike: fmt.strike,
            segments: isDelete ? null : buildApiSegments(activeSegs),
            box_width: state.boxWidth,
            auto_fit: state.autoFitNext,
          }),
        }
      );

      state.pageData = res.page_data;
      state.docInfo.can_undo = res.can_undo;
      state.docInfo.can_redo = res.can_redo;
      state.docInfo.edit_count = res.edit_count;
      if (res.changed) {
        state.editLog.push({
          oldText: prevText,
          newText,
          font: res.font_report?.fallback_font || res.font_report?.primary_font || prevFont,
        });
        state.redoLog = [];
      }

      deselectSpan();
      pageImage.src = buildPageImageUrl();
      renderSpanOverlay();
      updateToolbar();

      const rep = res.font_report || {};
      const lr = res.layout_report || {};
      if (newText === "") {
        showToast("Text deleted.", "ok");
      } else if (lr.applied_size && lr.applied_size < Number(sp.size) && state.autoFitNext) {
        showToast(`Auto-fitted to ${lr.applied_size} pt cleanly`, "ok", 3200);
      } else if (rep.exact_font_preserved) {
        showToast(`Updated in Exact Original Font: ${rep.primary_font}`, "ok");
      } else if (rep.font_status === "fallback") {
        const fbLabel = rep.fallback_font || rep.matched_system_font || rep.primary_font;
        showToast(`Fallback Font Used: ${fbLabel}`, "info", 4200);
      } else {
        showToast(`Updated in ${rep.primary_font}`, "ok");
      }
    } catch (err) {
      showToast(`Edit failed: ${err.message}`, "error", 5000);
    } finally {
      state.autoFitNext = false;
      setBusy(false);
    }
  }

  async function doUndo() {
    if (!state.docId || !state.docInfo?.can_undo || state.busy) return;
    try {
      const res = await apiJson(`/api/doc/${state.docId}/undo`, { method: "POST" });
      if (res.ok) {
        state.docInfo = res.doc_info;
        if (state.editLog.length > 0) {
          state.redoLog.push(state.editLog.pop());
        }
        await renderCurrentPage();
        showToast("Undid last edit", "info", 2000);
      }
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  async function doRedo() {
    if (!state.docId || !state.docInfo?.can_redo || state.busy) return;
    try {
      const res = await apiJson(`/api/doc/${state.docId}/redo`, { method: "POST" });
      if (res.ok) {
        state.docInfo = res.doc_info;
        if (state.redoLog.length > 0) {
          state.editLog.push(state.redoLog.pop());
        }
        await renderCurrentPage();
        showToast("Redid edit", "info", 2000);
      }
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  // Event Listeners
  $("btnPickFile").addEventListener("click", () => fileInput.click());
  $("btnOpenNew").addEventListener("click", () => fileInput.click());
  $("btnLoadSample").addEventListener("click", loadSamplePdf);

  fileInput.addEventListener("change", (e) => {
    const file = e.target.files[0];
    if (file) openPdfWithConfirm(file);
    fileInput.value = "";
  });

  // Global drag and drop (landing card + overlay when document is open)
  window.addEventListener("dragenter", (e) => {
    e.preventDefault();
    dragDepth += 1;
    if (dropScreen.hidden) {
      dropOverlay.hidden = false;
    } else {
      dropCard.classList.add("dragover");
    }
  });
  window.addEventListener("dragover", (e) => {
    e.preventDefault();
  });
  window.addEventListener("dragleave", () => {
    dragDepth = Math.max(0, dragDepth - 1);
    if (dragDepth === 0) {
      dropCard.classList.remove("dragover");
      dropOverlay.hidden = true;
    }
  });
  window.addEventListener("drop", (e) => {
    e.preventDefault();
    dragDepth = 0;
    dropCard.classList.remove("dragover");
    dropOverlay.hidden = true;
    const file = e.dataTransfer?.files?.[0];
    if (file && file.name.toLowerCase().endsWith(".pdf")) {
      openPdfWithConfirm(file);
    } else if (file) {
      showToast("Please drop a .pdf file.", "error");
    }
  });

  btnPrevPage.addEventListener("click", () => {
    if (state.pageNum > 0) {
      state.pageNum -= 1;
      renderCurrentPage();
    }
  });
  btnNextPage.addEventListener("click", () => {
    if (state.docInfo && state.pageNum < state.docInfo.page_count - 1) {
      state.pageNum += 1;
      renderCurrentPage();
    }
  });

  btnZoomIn.addEventListener("click", () => {
    state.zoom = Math.min(2.5, Math.round((state.zoom + 0.15) * 100) / 100);
    renderCurrentPage();
  });
  btnZoomOut.addEventListener("click", () => {
    state.zoom = Math.max(0.45, Math.round((state.zoom - 0.15) * 100) / 100);
    renderCurrentPage();
  });
  btnZoomFit.addEventListener("click", () => {
    fitWidth();
    renderCurrentPage();
  });

  chkShowBoxes.addEventListener("change", () => {
    spanLayer.classList.toggle("show-boxes", chkShowBoxes.checked);
  });

  btnMoveMode.addEventListener("click", () => {
    setMoveMode(!state.moveMode);
  });

  btnAddMode.addEventListener("click", () => {
    setAddMode(!state.addMode);
  });

  btnUndo.addEventListener("click", doUndo);
  btnRedo.addEventListener("click", doRedo);

  function triggerActualDownload() {
    if (!state.docId) return;
    const link = document.createElement("a");
    link.href = `/api/doc/${state.docId}/download`;
    link.download = "";
    document.body.appendChild(link);
    link.click();
    link.remove();
  }

  async function runPreDownloadAudit(downloadIfClean = false) {
    if (!state.docId) return;
    try {
      const aud = await apiJson(`/api/doc/${state.docId}/audit`);
      if (downloadIfClean && aud.clean) {
        triggerActualDownload();
        return;
      }

      auditSummaryBody.textContent = "";
      if (aud.clean) {
        const okDiv = document.createElement("div");
        okDiv.className = "audit-item";
        okDiv.innerHTML = "<strong>All clear!</strong><span>No unsupported characters, fallback fonts, overlaps, or out-of-bounds text found.</span>";
        auditSummaryBody.appendChild(okDiv);
      } else {
        const head = document.createElement("p");
        head.textContent = `Found ${aud.total_issues} item(s): ${aud.unsupported_count} unsupported, ${aud.fallback_count} fallback font(s), ${aud.overlap_count} overlap(s), ${aud.overflow_count} overflow(s).`;
        auditSummaryBody.appendChild(head);
        for (const iss of aud.issues || []) {
          const item = document.createElement("div");
          item.className = "audit-item";
          const title = document.createElement("strong");
          title.textContent = `Page ${iss.page_num + 1} · ${iss.kind.toUpperCase()} — ${iss.text.slice(0, 60)}`;
          const det = document.createElement("span");
          det.textContent = iss.detail;
          item.appendChild(title);
          item.appendChild(det);
          auditSummaryBody.appendChild(item);
        }
      }
      auditModal.hidden = false;
    } catch (err) {
      if (downloadIfClean) triggerActualDownload();
      else showToast(`Audit failed: ${err.message}`, "error");
    }
  }

  function closeMoreMenu() {
    moreMenuPopover.hidden = true;
    btnMoreMenu.setAttribute("aria-expanded", "false");
  }

  btnMoreMenu.addEventListener("click", (e) => {
    e.stopPropagation();
    const opening = moreMenuPopover.hidden;
    moreMenuPopover.hidden = !opening;
    btnMoreMenu.setAttribute("aria-expanded", String(opening));
  });
  document.addEventListener("click", (e) => {
    if (!moreMenuPopover.hidden && !moreMenuPopover.contains(e.target) && e.target !== btnMoreMenu) {
      closeMoreMenu();
    }
  });

  function toggleInspectorCollapsed(forceState = null) {
    state.inspectorCollapsed = forceState !== null ? Boolean(forceState) : !state.inspectorCollapsed;
    editorShell.classList.toggle("inspector-collapsed", state.inspectorCollapsed);
    btnReopenInspector.hidden = !state.inspectorCollapsed;
    btnToggleInspector.textContent = state.inspectorCollapsed ? "Show Inspector" : "Hide Inspector";
  }

  btnToggleInspector.addEventListener("click", () => {
    closeMoreMenu();
    toggleInspectorCollapsed();
  });
  btnCollapseInspector.addEventListener("click", () => toggleInspectorCollapsed(true));
  btnReopenInspector.addEventListener("click", () => toggleInspectorCollapsed(false));

  function setCompareMode(enabled) {
    state.compareMode = Boolean(enabled);
    compareBar.hidden = !state.compareMode;
    btnBeforeAfter.setAttribute("aria-pressed", String(state.compareMode));
    if (!state.compareMode) {
      state.compareView = "after";
    }
    btnViewBefore.classList.toggle("active", state.compareView === "before");
    btnViewAfter.classList.toggle("active", state.compareView === "after");
    renderCurrentPage();
  }

  btnBeforeAfter.addEventListener("click", () => {
    closeMoreMenu();
    setCompareMode(!state.compareMode);
  });
  btnViewBefore.addEventListener("click", () => {
    state.compareView = "before";
    btnViewBefore.classList.add("active");
    btnViewAfter.classList.remove("active");
    renderCurrentPage();
  });
  btnViewAfter.addEventListener("click", () => {
    state.compareView = "after";
    btnViewAfter.classList.add("active");
    btnViewBefore.classList.remove("active");
    renderCurrentPage();
  });
  btnCloseCompare.addEventListener("click", () => setCompareMode(false));

  // Find & Replace
  let frScope = "current";
  btnFindReplace.addEventListener("click", () => {
    closeMoreMenu();
    findReplaceModal.hidden = false;
    frQuery.focus();
  });
  btnCloseFindReplace.addEventListener("click", () => {
    findReplaceModal.hidden = true;
  });
  btnFrScopePage.addEventListener("click", () => {
    frScope = "current";
    btnFrScopePage.classList.add("active");
    btnFrScopeAll.classList.remove("active");
  });
  btnFrScopeAll.addEventListener("click", () => {
    frScope = "all";
    btnFrScopeAll.classList.add("active");
    btnFrScopePage.classList.remove("active");
  });

  async function runFindReplace(applyChanges) {
    if (!state.docId) return;
    const query = frQuery.value;
    if (!query) {
      frResults.textContent = "Enter text to search for.";
      return;
    }
    try {
      const res = await apiJson(`/api/doc/${state.docId}/find-replace`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          query,
          replace_text: frReplace.value,
          scope: frScope,
          page_num: state.pageNum,
          match_case: chkFrCase.checked,
          apply: applyChanges,
        }),
      });
      if (applyChanges) {
        if (res.replaced_count > 0) {
          state.docInfo = res.doc_info;
          state.pageData = res.page_data;
          state.editLog.push({
            oldText: `Replaced "${query}" (${res.replaced_count}×)`,
            newText: frReplace.value,
            font: "PDF Font",
          });
          pageImage.src = buildPageImageUrl();
          renderSpanOverlay();
          updateToolbar();
          showToast(`Replaced ${res.replaced_count} occurrence(s)`, "ok");
          findReplaceModal.hidden = true;
        } else {
          frResults.textContent = "No matching text found to replace.";
        }
        return;
      }
      frResults.textContent = "";
      if (!res.matches || res.matches.length === 0) {
        frResults.textContent = "No matches found.";
      } else {
        const summary = document.createElement("p");
        summary.textContent = `Found ${res.matches.length} match(es):`;
        frResults.appendChild(summary);
        for (const m of res.matches.slice(0, 20)) {
          const item = document.createElement("div");
          item.className = "audit-item";
          const s1 = document.createElement("strong");
          s1.textContent = `Page ${m.page_num + 1} (${m.font}): ${m.text}`;
          const s2 = document.createElement("span");
          s2.textContent = `→ ${m.preview_text}`;
          item.appendChild(s1);
          item.appendChild(s2);
          frResults.appendChild(item);
        }
      }
    } catch (err) {
      frResults.textContent = err.message;
    }
  }

  btnFrPreview.addEventListener("click", () => runFindReplace(false));
  btnFrApply.addEventListener("click", () => runFindReplace(true));

  // Pre-Download Audit & Download
  btnRunAudit.addEventListener("click", () => {
    closeMoreMenu();
    runPreDownloadAudit(false);
  });
  btnCloseAudit.addEventListener("click", () => (auditModal.hidden = true));
  btnAuditCancel.addEventListener("click", () => (auditModal.hidden = true));
  btnAuditDownload.addEventListener("click", () => {
    auditModal.hidden = true;
    triggerActualDownload();
  });

  btnDownload.addEventListener("click", () => {
    if (!state.docId) return;
    setMobileDrawerOpen(false);
    runPreDownloadAudit(true);
  });

  // Delete server session immediately
  btnDeleteSession.addEventListener("click", () => {
    closeMoreMenu();
    if (!state.docId) return;
    openConfirmModal({
      title: "Delete PDF from server?",
      message: "This will immediately delete the uploaded PDF and temporary session files from the server and return to the start screen.",
      confirmLabel: "Close & Delete",
      onConfirm: async () => {
        try {
          await apiJson(`/api/doc/${state.docId}/delete`, { method: "POST" });
        } catch (_err) {
          // Ignore network errors during purge
        }
        state.docId = null;
        state.docInfo = null;
        state.selectedSpan = null;
        editorShell.hidden = true;
        docControls.hidden = true;
        dropScreen.hidden = false;
        showToast("Session closed and server files deleted.", "ok");
      },
    });
  });

  // Inspector Box Width, Wrap Box & Auto Fit controls
  inspBoxWidth.addEventListener("input", () => {
    const v = parseFloat(inspBoxWidth.value);
    state.boxWidth = !Number.isNaN(v) && v >= 20 ? v : null;
    schedulePreflight();
  });
  btnInspWrapBox.addEventListener("click", () => {
    const rec = state.lastPreflight?.layout_report?.recommended_box_width || 240;
    state.boxWidth = Math.max(40, Math.round(rec));
    inspBoxWidth.value = String(state.boxWidth);
    schedulePreflight(true);
    showToast(`Wrapping text to ${state.boxWidth} pt box`, "info", 2200);
  });
  btnInspAutoFit.addEventListener("click", () => {
    const sug = state.lastPreflight?.layout_report?.suggested_fit_size;
    if (sug) {
      state.boxWidth = null;
      inspBoxWidth.value = "";
      applyFormatChange((f) => ({ ...f, size: sug }));
      showToast(`Adjusted font size to ${sug} pt to fit safely`, "ok", 2200);
    } else {
      showToast("Current text already fits within safe bounds.", "ok", 2000);
    }
  });

  // Homepage Privacy / Terms / FAQ / Contact Support Info Modal
  const INFO_DOCS = {
    privacy: {
      title: "Privacy Policy",
      html: `<p><strong>How files are handled:</strong> Uploaded PDFs (up to 100 MB) are stored temporarily in server session storage (<code>fontlock_pdf_sessions</code>) solely to support page rendering, text extraction, and Undo/Redo.</p>
             <h4>Retention & Deletion</h4>
             <ul><li>Temporary session directories are automatically deleted after <strong>12 hours</strong>.</li><li>You can immediately erase your files anytime via <strong>More &rarr; Close &amp; Delete Server File</strong>.</li></ul>`,
    },
    terms: {
      title: "Terms of Use",
      html: `<p>FontLock PDF is a direct PDF text editing tool. You are responsible for ensuring you have the legal right to modify any PDF you upload.</p>
             <p>Always review your edited document with <strong>Before / After Compare</strong> and <strong>Pre-Download Check</strong> before distributing final files.</p>`,
    },
    faq: {
      title: "Frequently Asked Questions",
      html: `<h4>Why did a fallback font activate when typing Bengali?</h4>
             <p>Standard Latin PDF fonts (like Times-Roman or Georgia) do not contain Bengali glyphs. FontLock automatically detects missing glyphs and uses bundled <strong>Noto Sans Bengali</strong> or <strong>Noto Serif Bengali</strong> with HarfBuzz OpenType shaping.</p>
             <h4>Can I edit scanned PDFs or password-protected PDFs?</h4>
             <p>No — image-only scanned PDFs without embedded text and password-encrypted PDFs are not currently supported.</p>`,
    },
    contact: {
      title: "Contact Support",
      html: `<p>Need help or want to report a font/layout issue?</p>
             <p>Visit the project repository at <strong>github.com/kaziemdadul/PDF-editor</strong> or reach out via your site administrator.</p>`,
    },
  };
  for (const btn of document.querySelectorAll("[data-info-doc]")) {
    btn.addEventListener("click", () => {
      const doc = INFO_DOCS[btn.dataset.infoDoc];
      if (!doc) return;
      infoModalTitle.textContent = doc.title;
      infoModalBody.innerHTML = doc.html;
      infoModal.hidden = false;
    });
  }
  btnCloseInfoModal.addEventListener("click", () => (infoModal.hidden = true));

  // Mobile Bottom Bar handlers
  mobPrevPage.addEventListener("click", () => btnPrevPage.click());
  mobNextPage.addEventListener("click", () => btnNextPage.click());
  mobAddText.addEventListener("click", () => setAddMode(!state.addMode));
  mobMoveMode.addEventListener("click", () => setMoveMode(!state.moveMode));
  mobDownload.addEventListener("click", () => btnDownload.click());

  // Mobile Touch UX: Double-tap to edit, two-finger pinch-to-zoom, and virtual keyboard scroll-into-view
  (() => {
    let pinchStartDist = 0;
    let pinchStartZoom = 1;
    let swipeStartX = 0;
    let swipeStartY = 0;

    canvasScroll.addEventListener("touchstart", (e) => {
      if (e.touches.length === 2) {
        const dx = e.touches[0].clientX - e.touches[1].clientX;
        const dy = e.touches[0].clientY - e.touches[1].clientY;
        pinchStartDist = Math.hypot(dx, dy);
        pinchStartZoom = state.zoom;
      } else if (e.touches.length === 1) {
        swipeStartX = e.touches[0].clientX;
        swipeStartY = e.touches[0].clientY;
      }
    }, { passive: true });

    canvasScroll.addEventListener("touchmove", (e) => {
      if (e.touches.length === 2 && pinchStartDist > 10) {
        const dx = e.touches[0].clientX - e.touches[1].clientX;
        const dy = e.touches[0].clientY - e.touches[1].clientY;
        const dist = Math.hypot(dx, dy);
        const nextZoom = Math.min(2.5, Math.max(0.45, Math.round((pinchStartZoom * (dist / pinchStartDist)) * 20) / 20));
        if (Math.abs(nextZoom - state.zoom) >= 0.05) {
          state.zoom = nextZoom;
          zoomIndicator.textContent = `${Math.round(state.zoom * 100)}%`;
        }
      }
    }, { passive: true });

    canvasScroll.addEventListener("touchend", (e) => {
      if (pinchStartDist > 0 && e.touches.length < 2) {
        pinchStartDist = 0;
        if (state.docId) renderCurrentPage();
        return;
      }
      if (!state.moveMode && !state.addMode && state.docId && e.changedTouches.length === 1 && !state.selectedSpan) {
        const dx = e.changedTouches[0].clientX - swipeStartX;
        const dy = e.changedTouches[0].clientY - swipeStartY;
        if (Math.abs(dx) > 90 && Math.abs(dy) < 40 && canvasScroll.scrollWidth <= canvasScroll.clientWidth + 8) {
          if (dx < 0 && state.docInfo && state.pageNum < state.docInfo.page_count - 1) {
            state.pageNum += 1;
            renderCurrentPage();
          } else if (dx > 0 && state.pageNum > 0) {
            state.pageNum -= 1;
            renderCurrentPage();
          }
        }
      }
    }, { passive: true });

    if (window.visualViewport) {
      window.visualViewport.addEventListener("resize", () => {
        if (!inlinePopover.hidden && state.selectedSpan) {
          const el = spanLayer.querySelector(`.span-box[data-span-id="${state.selectedSpan.id}"]`);
          if (el) el.scrollIntoView({ block: "center", behavior: "smooth" });
        }
      });
    }
  })();

  function setMobileDrawerOpen(open) {
    const isOpen = Boolean(open) && mobileMediaQuery.matches;
    mobileDrawer.hidden = !isOpen;
    mobileDrawerBackdrop.hidden = !isOpen;
    btnMobileMenu.setAttribute("aria-expanded", String(isOpen));
    if (isOpen) {
      btnCloseMobileMenu.focus();
    }
  }

  function syncMobileToolbarSlots() {
    if (mobileMediaQuery.matches) {
      if (fileCluster) drawerFileSlot.appendChild(fileCluster);
      if (pageCluster) drawerPageSlot.appendChild(pageCluster);
      if (historyCluster) drawerToolsSlot.appendChild(historyCluster);
      if (btnAddMode) drawerToolsSlot.appendChild(btnAddMode);
      if (btnOpenNew) drawerFileSlot.appendChild(btnOpenNew);
      if (btnBeforeAfter) drawerToolsSlot.appendChild(btnBeforeAfter);
      if (btnFindReplace) drawerToolsSlot.appendChild(btnFindReplace);
      if (btnRunAudit) drawerToolsSlot.appendChild(btnRunAudit);
      if (chkShowBoxesWrap) drawerToolsSlot.appendChild(chkShowBoxesWrap);
      if (btnDeleteSession) drawerExportSlot.appendChild(btnDeleteSession);
      if (btnDownload) drawerExportSlot.appendChild(btnDownload);
    } else {
      setMobileDrawerOpen(false);
      desktopToolbarNodes.forEach((node) => docControls.appendChild(node));
      if (moreMenuPopover) {
        moreMenuNodes.forEach((node) => moreMenuPopover.appendChild(node));
      }
    }
  }

  btnMobileMenu.addEventListener("click", () => {
    setMobileDrawerOpen(mobileDrawer.hidden);
  });
  btnCloseMobileMenu.addEventListener("click", () => setMobileDrawerOpen(false));
  mobileDrawerBackdrop.addEventListener("click", () => setMobileDrawerOpen(false));
  $("btnOpenNew").addEventListener("click", () => setMobileDrawerOpen(false));

  if (mobileMediaQuery.addEventListener) {
    mobileMediaQuery.addEventListener("change", syncMobileToolbarSlots);
  } else if (mobileMediaQuery.addListener) {
    mobileMediaQuery.addListener(syncMobileToolbarSlots);
  }
  syncMobileToolbarSlots();

  // Sync rich-text inlineInput & inspector textarea
  inlineInput.addEventListener("input", () => {
    state.segments = readSegmentsFromDom();
    const plain = getRichPlainText();
    inspTextarea.value = plain;
    const curSel = getSelectionOffsets(inlineInput);
    if (curSel) state.lastInlineSelection = curSel;
    autoResizeInlineInput();
    checkLiveSubset(plain);
  });

  inlineInput.addEventListener("paste", (e) => {
    e.preventDefault();
    const plain = (e.clipboardData || window.clipboardData).getData("text/plain") || "";
    document.execCommand("insertText", false, plain);
  });

  const trackInlineSelection = () => {
    const sel = getSelectionOffsets(inlineInput);
    if (sel) {
      state.lastInlineSelection = sel;
      updateToolbarFromSelection();
    }
  };
  inlineInput.addEventListener("mouseup", trackInlineSelection);
  inlineInput.addEventListener("keyup", trackInlineSelection);
  document.addEventListener("selectionchange", () => {
    if (document.activeElement === inlineInput) {
      const sel = getSelectionOffsets(inlineInput);
      if (sel) {
        state.lastInlineSelection = sel;
        updateToolbarFromSelection();
      }
    }
  });

  inspTextarea.addEventListener("input", () => {
    const txt = inspTextarea.value;
    state.segments = txt ? [{ ...cloneFmt(state.editorFormat), text: txt }] : [];
    renderRichSegments();
    checkLiveSubset(txt);
  });

  inlineInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      applyCurrentEdit(getRichPlainText());
    } else if (e.key === "Enter" && e.shiftKey) {
      e.preventDefault();
      document.execCommand("insertText", false, "\n");
    } else if (e.key === "Escape") {
      e.preventDefault();
      deselectSpan();
    } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "b") {
      e.preventDefault();
      applyFormatChange((f) => ({ ...f, bold: !f.bold }));
    } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "i") {
      e.preventDefault();
      applyFormatChange((f) => ({ ...f, italic: !f.italic }));
    } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "u") {
      e.preventDefault();
      applyFormatChange((f) => ({ ...f, underline: !f.underline }));
    }
  });

  // Pointer-based dragging for inline popover, clamped within pageStage
  (() => {
    let activePointerId = null;
    let startX = 0;
    let startY = 0;
    let origLeft = 0;
    let origTop = 0;

    inlineDragHandle.addEventListener("pointerdown", (e) => {
      activePointerId = e.pointerId;
      startX = e.clientX;
      startY = e.clientY;
      origLeft = parseFloat(inlinePopover.style.left) || 0;
      origTop = parseFloat(inlinePopover.style.top) || 0;
      inlineDragHandle.setPointerCapture(e.pointerId);
      e.preventDefault();
    });

    inlineDragHandle.addEventListener("pointermove", (e) => {
      if (e.pointerId !== activePointerId) return;
      const maxLeft = Math.max(8, pageStage.clientWidth - inlinePopover.offsetWidth - 8);
      const maxTop = Math.max(8, pageStage.clientHeight - inlinePopover.offsetHeight - 8);
      const nextLeft = Math.max(8, Math.min(maxLeft, origLeft + (e.clientX - startX)));
      const nextTop = Math.max(8, Math.min(maxTop, origTop + (e.clientY - startY)));
      inlinePopover.style.left = `${Math.round(nextLeft)}px`;
      inlinePopover.style.top = `${Math.round(nextTop)}px`;
    });

    const stopDrag = (e) => {
      if (e.pointerId === activePointerId) {
        activePointerId = null;
      }
    };
    inlineDragHandle.addEventListener("pointerup", stopDrag);
    inlineDragHandle.addEventListener("pointercancel", stopDrag);
  })();

  inspTextarea.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      applyCurrentEdit(null);
    } else if (e.key === "Escape") {
      e.preventDefault();
      deselectSpan();
    }
  });

  // Sync font, size, color, and B/I/U/S formatting between Inline Popover & Inspector (supports partial text selection)
  for (const sel of [inlineFontSelect, inspFontSelect]) {
    sel.addEventListener("change", () => {
      const val = sel.value;
      applyFormatChange((f) => ({ ...f, fontChoice: val }));
    });
  }
  for (const inp of [inlineSizeInput, inspSizeInput]) {
    inp.addEventListener("input", () => {
      const val = parseFloat(inp.value);
      if (!Number.isNaN(val) && val >= 4 && val <= 144) {
        applyFormatChange((f) => ({ ...f, size: val }));
      }
    });
  }
  for (const clr of [inlineColorInput, inspColorInput]) {
    clr.addEventListener("input", () => {
      const val = clr.value;
      applyFormatChange((f) => ({ ...f, colorHex: val }));
    });
  }

  const toggleStyle = (key) => {
    const nextVal = !state.editorFormat[key];
    applyFormatChange((f) => ({ ...f, [key]: nextVal }));
  };
  for (const btn of [
    btnInlineBold,
    btnInspBold,
    btnInlineItalic,
    btnInspItalic,
    btnInlineUnderline,
    btnInspUnderline,
    btnInlineStrike,
    btnInspStrike,
  ]) {
    // Keep text selection alive inside contenteditable when clicking style buttons
    btn.addEventListener("mousedown", (e) => e.preventDefault());
  }
  btnInlineBold.addEventListener("click", () => toggleStyle("bold"));
  btnInspBold.addEventListener("click", () => toggleStyle("bold"));
  btnInlineItalic.addEventListener("click", () => toggleStyle("italic"));
  btnInspItalic.addEventListener("click", () => toggleStyle("italic"));
  btnInlineUnderline.addEventListener("click", () => toggleStyle("underline"));
  btnInspUnderline.addEventListener("click", () => toggleStyle("underline"));
  btnInlineStrike.addEventListener("click", () => toggleStyle("strike"));
  btnInspStrike.addEventListener("click", () => toggleStyle("strike"));

  // Prevent header drag when clicking Copy or Delete icon buttons
  btnInlineCopy.addEventListener("pointerdown", (e) => e.stopPropagation());
  btnInlineDelete.addEventListener("pointerdown", (e) => e.stopPropagation());

  btnInlineCopy.addEventListener("click", (e) => {
    e.stopPropagation();
    if (state.selectedSpan) {
      duplicateSelectedSpan();
    } else if (state.addTargetPos) {
      const txt = getRichPlainText();
      if (txt) {
        rememberCopiedFormat(txt, getSelectedFontDisplayName(), null, state.segments);
        showToast("Copied text & format", "ok", 2200);
      }
    }
  });

  btnInlineDelete.addEventListener("click", (e) => {
    e.stopPropagation();
    if (state.selectedSpan) {
      applyCurrentEdit("");
    } else {
      deselectSpan();
    }
  });

  btnInlineApply.addEventListener("click", () => applyCurrentEdit(getRichPlainText()));
  btnInlineCancel.addEventListener("click", deselectSpan);
  btnInspApply.addEventListener("click", () => applyCurrentEdit(getRichPlainText()));
  btnInspCopy.addEventListener("click", duplicateSelectedSpan);
  btnInspDelete.addEventListener("click", () => applyCurrentEdit(""));
  btnDeselect.addEventListener("click", deselectSpan);

  btnAnchorLeft.addEventListener("click", () => {
    state.anchor = "left";
    updateAnchorButtons();
  });
  btnAnchorRight.addEventListener("click", () => {
    state.anchor = "right";
    updateAnchorButtons();
  });

  pageStage.addEventListener("click", (e) => {
    if (state.addMode && state.docId) {
      const rect = pageStage.getBoundingClientRect();
      const pdfX = Math.max(6, (e.clientX - rect.left) / state.zoom);
      const pdfY = Math.max(8, (e.clientY - rect.top) / state.zoom);
      openAddTextAt(pdfX, pdfY);
      return;
    }

    if (e.target === pageImage || e.target === spanLayer) {
      deselectSpan();
      if (state.moveMode) {
        state.moveSelectedId = null;
        for (const el of spanLayer.querySelectorAll(".span-box.selected")) {
          el.classList.remove("selected");
        }
      }
    }
  });
  inlinePopover.addEventListener("click", (e) => e.stopPropagation());

  // Global keyboard shortcuts
  window.addEventListener("keydown", (e) => {
    if (!confirmModal.hidden) {
      if (e.key === "Escape") {
        e.preventDefault();
        closeConfirmModal();
      }
      return;
    }

    // Intercept F5 and Ctrl/Cmd+R when a PDF is open to show custom-designed confirmation modal
    const isReloadShortcut =
      e.key === "F5" || ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "r");
    if (isReloadShortcut && state.docId) {
      e.preventDefault();
      openConfirmModal({
        title: "Refresh page?",
        message:
          "You have a PDF open right now. Refreshing will clear your current editing session unless you download it first.",
        confirmLabel: "Refresh Page",
        onConfirm: () => {
          state.allowUnload = true;
          window.location.reload();
        },
      });
      return;
    }

    const active = document.activeElement;
    const isTyping =
      active &&
      (active.tagName === "INPUT" || active.tagName === "TEXTAREA" || active.tagName === "SELECT");
    if (isTyping) return;

    if (e.key.toLowerCase() === "m" && state.docId && !e.ctrlKey && !e.metaKey) {
      e.preventDefault();
      setMoveMode(!state.moveMode);
      return;
    }

    if (e.key.toLowerCase() === "t" && state.docId && !e.ctrlKey && !e.metaKey) {
      e.preventDefault();
      setAddMode(!state.addMode);
      return;
    }

    if (e.key === "Escape" && !mobileDrawer.hidden) {
      e.preventDefault();
      setMobileDrawerOpen(false);
      return;
    }

    if (e.key === "Escape" && state.moveMode) {
      e.preventDefault();
      setMoveMode(false);
      return;
    }

    if (e.key === "Escape" && state.addMode) {
      e.preventDefault();
      setAddMode(false);
      return;
    }

    if (
      (e.ctrlKey || e.metaKey) &&
      e.key.toLowerCase() === "v" &&
      state.docId &&
      state.copiedFormat &&
      state.pageData
    ) {
      e.preventDefault();
      const targetPos = state.addTargetPos || {
        x: 60,
        y: Math.min(state.pageData.height - 40, 80),
      };
      openAddTextAt(targetPos.x, targetPos.y, state.copiedFormat);
      showToast("Ready to paste copied text with exact format", "info", 2200);
      return;
    }

    // Arrow-key nudging or Delete for selected text box in Move Mode
    if (state.moveMode && state.moveSelectedId && state.pageData) {
      const targetSp = state.pageData.spans.find((s) => s.id === state.moveSelectedId);
      if (targetSp && (e.key === "Delete" || e.key === "Backspace")) {
        e.preventDefault();
        state.selectedSpan = targetSp;
        applyCurrentEdit("");
        return;
      }
      if (targetSp && ["ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight"].includes(e.key)) {
        e.preventDefault();
        const step = e.shiftKey ? 5 : 1;
        const dx = e.key === "ArrowLeft" ? -step : e.key === "ArrowRight" ? step : 0;
        const dy = e.key === "ArrowUp" ? -step : e.key === "ArrowDown" ? step : 0;
        commitSpanMove(targetSp, dx, dy);
        return;
      }
    }

    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z") {
      e.preventDefault();
      if (e.shiftKey) doRedo();
      else doUndo();
    } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "y") {
      e.preventDefault();
      doRedo();
    } else if (e.key === "ArrowLeft" && state.docId && state.pageNum > 0) {
      e.preventDefault();
      state.pageNum -= 1;
      renderCurrentPage();
    } else if (
      e.key === "ArrowRight" &&
      state.docId &&
      state.docInfo &&
      state.pageNum < state.docInfo.page_count - 1
    ) {
      e.preventDefault();
      state.pageNum += 1;
      renderCurrentPage();
    }
  });

  // Fallback native warning for browser toolbar Reload button or closing the tab
  window.addEventListener("beforeunload", (e) => {
    if (!state.docId || state.allowUnload) return;
    e.preventDefault();
    e.returnValue = "";
    return "";
  });
})();
