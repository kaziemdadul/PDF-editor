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
    systemFamilies: [],
    fontsLoaded: false,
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
  const btnDownload = $("btnDownload");
  const btnMobileMenu = $("btnMobileMenu");
  const btnCloseMobileMenu = $("btnCloseMobileMenu");
  const mobileDrawer = $("mobileDrawer");
  const mobileDrawerBackdrop = $("mobileDrawerBackdrop");
  const drawerFileSlot = $("drawerFileSlot");
  const drawerPageSlot = $("drawerPageSlot");
  const drawerToolsSlot = $("drawerToolsSlot");
  const drawerExportSlot = $("drawerExportSlot");

  const fileCluster = docControls.querySelector('[data-cluster="file"]');
  const pageCluster = docControls.querySelector('[data-cluster="pages"]');
  const historyCluster = docControls.querySelector('[data-cluster="history"]');
  const desktopToolbarNodes = Array.from(docControls.children);
  const mobileMediaQuery = window.matchMedia("(max-width: 820px)");

  const canvasScroll = $("canvasScroll");
  const pageStage = $("pageStage");
  const pageImage = $("pageImage");
  const spanLayer = $("spanLayer");
  const snapLayer = $("snapLayer");
  const addCursorMarker = $("addCursorMarker");

  const inlinePopover = $("inlinePopover");
  const inlineDragHandle = $("inlineDragHandle");
  const inlineLockDot = $("inlineLockDot");
  const inlineFontLabel = $("inlineFontLabel");
  const inlineInput = $("inlineInput");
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

  function buildPageImageUrl() {
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    const dpi = Math.max(96, Math.min(288, Math.round(72 * state.zoom * dpr)));
    return `/api/doc/${state.docId}/page/${state.pageNum}/image?dpi=${dpi}&_t=${Date.now()}`;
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
    pageImage.src = buildPageImageUrl();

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
      state.systemFamilies = data.system_families || [];
      state.fontsLoaded = true;
    } catch (_err) {
      // Non-fatal: fallback to standard fonts
    }
  }

  function populateFontSelects(originalLabel = null) {
    const targets = [inlineFontSelect, inspFontSelect];
    const docFonts = (state.pageData && state.pageData.doc_fonts) || [];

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
          const opt = document.createElement("option");
          opt.value = `sys:${fam}`;
          opt.textContent = fam;
          grpSys.appendChild(opt);
        }
        sel.appendChild(grpSys);
      }
    }
  }

  function getSelectedFontDisplayName() {
    const opt = inlineFontSelect.options[inlineFontSelect.selectedIndex];
    return opt ? opt.textContent : "Font";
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

    // Live style preview inside the text edit box
    const decor = [fmt.underline ? "underline" : "", fmt.strike ? "line-through" : ""]
      .filter(Boolean)
      .join(" ") || "none";
    const fontLabel = getSelectedFontDisplayName().replace(/^Original:\s*/i, "");
    let previewFamily = "inherit";
    if (/courier|consola|mono/i.test(fontLabel)) {
      previewFamily = "var(--mono)";
    } else if (/times|georgia|cambria|garamond|serif/i.test(fontLabel)) {
      previewFamily = `"${fontLabel.split(/[-,]/)[0].trim()}", Georgia, serif`;
    } else if (fmt.fontChoice !== "__original__") {
      previewFamily = `"${fontLabel.split(/[-,]/)[0].trim()}", var(--sans)`;
    }

    for (const ta of [inlineInput, inspTextarea]) {
      ta.style.fontWeight = fmt.bold ? "700" : "400";
      ta.style.fontStyle = fmt.italic ? "italic" : "normal";
      ta.style.textDecoration = decor;
      ta.style.color = fmt.colorHex;
      ta.style.fontFamily = previewFamily;
    }

    checkLiveSubset(inlineInput.value);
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
    state.editorFormat = {
      fontChoice: "__original__",
      size: Number(sp.size) || 12,
      colorHex: sp.color_hex || "#18181b",
      bold: Boolean(sp.is_bold),
      italic: Boolean(sp.is_italic),
      underline: Boolean(sp.underline),
      strike: Boolean(sp.strike),
    };

    inspTextarea.value = sp.text;
    inlineInput.value = sp.text;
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

    syncFormatUI();
    autoResizeInlineInput();
    inlineInput.focus();
    inlineInput.select();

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
      inlineInput.value = prefill.text || "";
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
      inlineInput.value = "";
    }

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

    syncFormatUI();
    autoResizeInlineInput();
    inlineInput.focus();
  }

  function deselectSpan() {
    state.selectedSpan = null;
    state.addTargetPos = null;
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
      const msg = `Placing new text at (${Math.round(state.addTargetPos.x)}, ${Math.round(state.addTargetPos.y)} pt)`;
      setStatusMessage(inlineSubsetStatus, "status-info", msg);
      return;
    }

    const sp = state.selectedSpan;
    if (!sp || !state.pageData) return;

    const fmt = state.editorFormat;
    const styleModified =
      fmt.fontChoice !== "__original__" ||
      fmt.bold !== Boolean(sp.is_bold) ||
      fmt.italic !== Boolean(sp.is_italic) ||
      fmt.underline !== Boolean(sp.underline) ||
      fmt.strike !== Boolean(sp.strike) ||
      Math.abs(fmt.size - Number(sp.size)) >= 0.05 ||
      fmt.colorHex.toLowerCase() !== (sp.color_hex || "").toLowerCase();

    if (styleModified) {
      const msg =
        fmt.fontChoice === "__original__"
          ? "Original font preserved with updated style/size/color."
          : `Font updated to "${getSelectedFontDisplayName()}".`;
      setStatusMessage(inspSubsetLive, "status-info", msg);
      setStatusMessage(inlineSubsetStatus, "status-info", msg);
      return;
    }

    const fontMeta = state.pageData.fonts[sp.font_key];
    if (!fontMeta) {
      setStatusMessage(inspSubsetLive, "", "");
      setStatusMessage(inlineSubsetStatus, "", "");
      return;
    }

    if (fontMeta.is_standard14) {
      const msg = `Exact PDF font locked (${fontMeta.name}).`;
      setStatusMessage(inspSubsetLive, "status-ok", msg);
      setStatusMessage(inlineSubsetStatus, "status-ok", msg);
      return;
    }

    const avail = new Set(fontMeta.available_codepoints || []);
    if (!fontMeta.embedded_resolved || avail.size === 0) {
      const cls = fontMeta.system_match ? "status-info" : "status-warn";
      const msg = fontMeta.system_match
        ? `Matched to installed "${fontMeta.system_match}".`
        : "Embedded font has restricted encoding; closest match will be used if needed.";
      setStatusMessage(inspSubsetLive, cls, msg);
      setStatusMessage(inlineSubsetStatus, cls, msg);
      return;
    }

    const missing = [];
    for (const ch of text) {
      const cp = ch.codePointAt(0);
      if (cp === 32) {
        if (!avail.has(32) && !avail.has(160)) missing.push(ch);
      } else if (!avail.has(cp)) {
        if (!missing.includes(ch)) missing.push(ch);
      }
    }

    if (missing.length === 0) {
      const msg = "100% exact embedded PDF font — no font change.";
      setStatusMessage(inspSubsetLive, "status-ok", msg);
      setStatusMessage(inlineSubsetStatus, "status-ok", msg);
    } else {
      const charsList = missing.map((c) => `'${c}'`).join(", ");
      const cls = fontMeta.system_match ? "status-info" : "status-warn";
      const msg = fontMeta.system_match
        ? `New char(s) ${charsList} not in subset — using installed "${fontMeta.system_match}" for those chars only.`
        : `New char(s) ${charsList} not in subset — closest style fallback used for those chars only.`;
      setStatusMessage(inspSubsetLive, cls, msg);
      setStatusMessage(inlineSubsetStatus, cls, msg);
    }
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

  function rememberCopiedFormat(text, fontName, fontKey = null) {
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
    const dupText = inlineInput.value || sp.text;
    const fontLabel = getSelectedFontDisplayName().replace(/^Original:\s*/i, "");

    rememberCopiedFormat(dupText, fontLabel, sp.font_key);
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
        font: res.font_report?.primary_font || "Text",
      });
      state.redoLog = [];

      setAddMode(false);
      deselectSpan();
      pageImage.src = buildPageImageUrl();
      renderSpanOverlay();
      updateToolbar();

      showToast(`Added text (${res.font_report?.primary_font || "PDF"})`, "ok");
    } catch (err) {
      showToast(`Add text failed: ${err.message}`, "error", 5000);
    } finally {
      setBusy(false);
    }
  }

  async function applyCurrentEdit(newTextOverride = null) {
    if (state.addTargetPos) {
      const txt = newTextOverride !== null ? newTextOverride : inlineInput.value;
      await commitAddText(txt);
      return;
    }

    if (!state.selectedSpan || !state.docId || state.busy) return;
    const sp = state.selectedSpan;
    const fmt = state.editorFormat;
    const newText = newTextOverride !== null ? newTextOverride : inspTextarea.value;
    const isDelete = newText === "";

    const styleChanged =
      !isDelete &&
      (fmt.fontChoice !== "__original__" ||
        Math.abs(fmt.size - Number(sp.size)) >= 0.05 ||
        fmt.colorHex.toLowerCase() !== (sp.color_hex || "").toLowerCase() ||
        fmt.bold !== Boolean(sp.is_bold) ||
        fmt.italic !== Boolean(sp.is_italic) ||
        fmt.underline !== Boolean(sp.underline) ||
        fmt.strike !== Boolean(sp.strike));

    if (newText === sp.text && !styleChanged) {
      deselectSpan();
      return;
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
          font: res.font_report?.primary_font || prevFont,
        });
        state.redoLog = [];
      }

      deselectSpan();
      pageImage.src = buildPageImageUrl();
      renderSpanOverlay();
      updateToolbar();

      const rep = res.font_report;
      if (newText === "") {
        showToast("Text deleted.", "ok");
      } else if (rep.exact_font_preserved) {
        showToast(`Updated in exact PDF font: ${rep.primary_font}`, "ok");
      } else if (fmt.fontChoice !== "__original__") {
        showToast(`Updated in ${rep.primary_font}`, "ok");
      } else if (rep.matched_system_font) {
        showToast(
          `Updated in ${rep.primary_font} + "${rep.matched_system_font}" for new char(s)`,
          "info",
          4500
        );
      } else {
        showToast(
          `Updated in ${rep.primary_font} (fallback used for missing subset char(s))`,
          "info",
          4500
        );
      }
    } catch (err) {
      showToast(`Edit failed: ${err.message}`, "error", 5000);
    } finally {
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

  btnDownload.addEventListener("click", () => {
    if (!state.docId) return;
    setMobileDrawerOpen(false);
    const link = document.createElement("a");
    link.href = `/api/doc/${state.docId}/download`;
    link.download = "";
    document.body.appendChild(link);
    link.click();
    link.remove();
  });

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
      if (chkShowBoxesWrap) drawerToolsSlot.appendChild(chkShowBoxesWrap);
      if (btnDownload) drawerExportSlot.appendChild(btnDownload);
    } else {
      setMobileDrawerOpen(false);
      desktopToolbarNodes.forEach((node) => docControls.appendChild(node));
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

  // Sync inline input & inspector textarea
  inlineInput.addEventListener("input", () => {
    inspTextarea.value = inlineInput.value;
    autoResizeInlineInput();
    checkLiveSubset(inlineInput.value);
  });
  inspTextarea.addEventListener("input", () => {
    inlineInput.value = inspTextarea.value;
    autoResizeInlineInput();
    checkLiveSubset(inspTextarea.value);
  });

  inlineInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      applyCurrentEdit(inlineInput.value);
    } else if (e.key === "Escape") {
      e.preventDefault();
      deselectSpan();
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
      applyCurrentEdit(inspTextarea.value);
    } else if (e.key === "Escape") {
      e.preventDefault();
      deselectSpan();
    }
  });

  // Sync font, size, color, and B/I/U/S formatting between Inline Popover & Inspector
  for (const sel of [inlineFontSelect, inspFontSelect]) {
    sel.addEventListener("change", () => {
      state.editorFormat.fontChoice = sel.value;
      syncFormatUI();
    });
  }
  for (const inp of [inlineSizeInput, inspSizeInput]) {
    inp.addEventListener("input", () => {
      const val = parseFloat(inp.value);
      if (!Number.isNaN(val) && val >= 4 && val <= 144) {
        state.editorFormat.size = val;
        syncFormatUI();
      }
    });
  }
  for (const clr of [inlineColorInput, inspColorInput]) {
    clr.addEventListener("input", () => {
      state.editorFormat.colorHex = clr.value;
      syncFormatUI();
    });
  }

  const toggleStyle = (key) => {
    state.editorFormat[key] = !state.editorFormat[key];
    syncFormatUI();
  };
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
      const txt = inlineInput.value;
      if (txt) {
        rememberCopiedFormat(txt, getSelectedFontDisplayName());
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

  btnInlineApply.addEventListener("click", () => applyCurrentEdit(inlineInput.value));
  btnInlineCancel.addEventListener("click", deselectSpan);
  btnInspApply.addEventListener("click", () => applyCurrentEdit(inspTextarea.value));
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
