/* Grooved Studio — photo-first swing analysis UI */

const POSITIONS = ["P1", "P2", "P3", "P4", "P5", "P6", "P7", "P8", "P9"];
const VIEW_LABEL = { DTL: "Down the line", FO: "Face-on" };

const state = {
  swings: [],
  tourComps: [],
  sessions: [],
  referenceByView: { DTL: null, FO: null },
  summary: {},
  libraryVersion: 0,

  module: "analyze", // library | analyze | compare | report
  media: "freeze", // freeze | video
  collection: "all", // all | dtl | fo | unsorted | <sessionId>

  selectedSwingId: null,
  selectedPos: "P7",
  compareSwingId: null,
  openMetricId: null,

  showMarkup: true,
  autoCrop: true,
  showGrid: false,
  focusMode: false, // "The focus is the focus" — when true, solos only the layer(s) for active metric or top fault
  layers: {
    paths: true,    // Backswing & downswing club/hand arcs
    plane: true,    // Shaft/shoulder plane corridor (DTL) or Lead/Trail posts (FO)
    spine: true,    // Spine angle, knee flex, arc width, wrist lag, shaft lean
    tushHead: true, // Tush line & head stability box
    club: true,     // Current shaft line, grip/tip markers & ball ring
  },
  layerMenuOpen: false,
  drawTool: "none",
  drawColor: "#f2f2f2",
  drawingsByKey: {},
  activeDraft: null,
  angleClicks: [],

  trackCache: {},
  reportCache: {},
  importJob: null, // { sessionId, total, uploaded }
  maintenance: { running: false, done: 0, total: 0 },
  pollTimer: null,
};

const $ = (id) => document.getElementById(id);
const els = {
  workspace: $("workspace"),
  leftPanel: $("leftPanel"),
  rightPanel: $("rightPanel"),
  collectionList: $("collectionList"),
  sessionList: $("sessionList"),
  stage: $("stage"),
  gridView: $("gridView"),
  viewer: $("viewer"),
  viewerToolbar: $("viewerToolbar"),
  segMedia: $("segMedia"),
  canvasViewport: $("canvasViewport"),
  primaryWrap: $("primaryWrap"),
  primaryStage: $("primaryStage"),
  primaryChip: $("primaryChip"),
  compareWrap: $("compareWrap"),
  compareStage: $("compareStage"),
  compareChip: $("compareChip"),
  freezeImg: $("freezeImg"),
  compareImg: $("compareImg"),
  swingVideo: $("swingVideo"),
  liveSvg: $("liveSvg"),
  compareSvg: $("compareSvg"),
  drawCanvas: $("drawCanvas"),
  videoControls: $("videoControls"),
  btnPlayPause: $("btnPlayPause"),
  btnStepBack: $("btnStepBack"),
  btnStepFwd: $("btnStepFwd"),
  videoSlider: $("videoSlider"),
  timeReadout: $("timeReadout"),
  speedSelect: $("speedSelect"),
  btnToggleCrop: $("btnToggleCrop"),
  btnToggleGrid: $("btnToggleGrid"),
  btnToggleMarkup: $("btnToggleMarkup"),
  btnLayerMenu: $("btnLayerMenu"),
  layerPopover: $("layerPopover"),
  layerMenuWrap: $("layerMenuWrap"),
  btnUndoDraw: $("btnUndoDraw"),
  btnClearDraw: $("btnClearDraw"),
  btnExportFrame: $("btnExportFrame"),
  reportView: $("reportView"),
  emptyState: $("emptyState"),
  bottomBar: $("bottomBar"),
  pStrip: $("pStrip"),
  filmstrip: $("filmstrip"),
  dropOverlay: $("dropOverlay"),
  toast: $("toast"),
  tooltip: $("tooltip"),
  fileInput: $("fileInput"),
};

// ============================================================ Helpers

const icon = (name, cls = "") => `<svg class="icon ${cls}"><use href="#i-${name}" /></svg>`;
const esc = (v) =>
  String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

function fmtVal(v, unit) {
  if (v === null || v === undefined || Number.isNaN(v)) return "–";
  if (unit === ":1" || unit === "×") return `${Number(v).toFixed(2)}${unit}`;
  return `${Number(v).toFixed(1)}${unit}`;
}
function windowText(lo, hi, unit) {
  if (unit === ":1" || unit === "×") return `${lo.toFixed(2)}–${hi.toFixed(2)}${unit}`;
  return `${lo}–${hi}${unit}`;
}
function statusOf(score) {
  return score >= 88 ? "tour" : score >= 75 ? "solid" : "work";
}
function fmtDate(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  return d.toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });
}
function rawThumb(s) {
  return s?.positions?.P7?.rawUrl || s?.positions?.P4?.rawUrl || s?.thumbnailUrl || "";
}
function aspectOf(s) {
  return s && s.width && s.height ? `${s.width} / ${s.height}` : "9 / 16";
}
function currentSwing() {
  return state.swings.find((s) => s.id === state.selectedSwingId) || null;
}
function sessionById(id) {
  return state.sessions.find((s) => s.id === id) || null;
}
function viewMode() {
  return state.module === "compare" ? "compare" : state.media;
}
function drawingKey() {
  return `${state.selectedSwingId}:${viewMode() === "video" ? "video" : state.selectedPos}`;
}

function inAnySession(swingId) {
  return state.sessions.some((x) => (x.swingIds || []).includes(swingId));
}

function visibleSwings() {
  const c = state.collection;
  const byNewest = [...state.swings].sort((a, b) => (b.createdAt || "").localeCompare(a.createdAt || ""));
  if (c === "all") return byNewest;
  if (c === "dtl") return byNewest.filter((s) => s.cameraView === "DTL");
  if (c === "fo") return byNewest.filter((s) => s.cameraView === "FO");
  if (c === "unsorted") return byNewest.filter((s) => !inAnySession(s.id));
  const sess = sessionById(c);
  if (!sess) return byNewest;
  const byId = Object.fromEntries(state.swings.map((s) => [s.id, s]));
  return (sess.swingIds || []).map((id) => byId[id]).filter(Boolean);
}

// ============================================================ Tooltip & toast

function showTip(html, x, y) {
  els.tooltip.innerHTML = html;
  els.tooltip.classList.remove("hidden");
  const r = els.tooltip.getBoundingClientRect();
  let left = x + 14;
  let top = y - r.height - 10;
  if (left + r.width > window.innerWidth - 8) left = x - r.width - 14;
  if (top < 8) top = y + 16;
  els.tooltip.style.left = `${left}px`;
  els.tooltip.style.top = `${top}px`;
}
function hideTip() {
  els.tooltip.classList.add("hidden");
}
document.addEventListener("mouseover", (e) => {
  const t = e.target.closest("[data-tip]");
  if (!t) return;
  showTip(t.getAttribute("data-tip"), e.clientX, e.clientY);
});
document.addEventListener("mousemove", (e) => {
  const t = e.target.closest("[data-tip]");
  if (t) showTip(t.getAttribute("data-tip"), e.clientX, e.clientY);
});
document.addEventListener("mouseout", (e) => {
  if (e.target.closest("[data-tip]")) hideTip();
});

let toastTimer = null;
function toast(html, { spinner = false, sticky = false, action = null } = {}) {
  clearTimeout(toastTimer);
  els.toast.innerHTML = `${spinner ? `<span class="spinner"></span>` : ""}<span>${html}</span>${
    action ? `<button class="btn" id="toastAction">${esc(action.label)}</button>` : ""
  }`;
  els.toast.classList.remove("hidden");
  if (action) $("toastAction").onclick = () => {
    hideToast();
    action.run();
  };
  if (!sticky) toastTimer = setTimeout(hideToast, action ? 9000 : 3200);
}
function hideToast() {
  els.toast.classList.add("hidden");
}

// ============================================================ Data

async function fetchLibrary() {
  const [swingsRes, compsRes] = await Promise.all([fetch("/api/swings"), fetch("/api/tour-comps")]);
  const data = await swingsRes.json();
  state.tourComps = (await compsRes.json()).comps || [];
  // Deep links: ?module=report&collection=<sessionId>&swing=<id>&media=video
  const q = new URLSearchParams(location.search);
  if (q.get("collection")) state.collection = q.get("collection");
  if (["library", "analyze", "compare", "report"].includes(q.get("module"))) state.module = q.get("module");
  if (["freeze", "video"].includes(q.get("media"))) state.media = q.get("media");
  applyServerPayload(data, q.get("swing"));
}

function applyServerPayload(data, preferSwingId = null) {
  if (data.error) {
    toast(`Something went wrong: ${esc(data.error)}`);
    return;
  }
  const wasMaint = state.maintenance?.running;
  state.swings = data.swings || [];
  state.referenceByView = data.referenceByView || { DTL: null, FO: null };
  state.summary = data.summary || {};
  state.sessions = data.sessions || [];
  state.maintenance = data.maintenance || { running: false, done: 0, total: 0 };
  state.libraryVersion += 1;

  if (state.collection !== "all" && !["dtl", "fo", "unsorted"].includes(state.collection) && !sessionById(state.collection)) {
    state.collection = "all";
  }
  const visible = visibleSwings();
  if (preferSwingId && state.swings.some((s) => s.id === preferSwingId)) {
    state.selectedSwingId = preferSwingId;
  } else if (!visible.some((s) => s.id === state.selectedSwingId)) {
    state.selectedSwingId = visible[0]?.id || state.swings[0]?.id || null;
  }

  const job = state.importJob;
  const jobSess = job ? sessionById(job.sessionId) : null;
  if (jobSess && jobSess.status === "complete") {
    state.importJob = null;
    const failed = jobSess.failedCount ? ` (${jobSess.failedCount} couldn't be analyzed)` : "";
    toast(`${esc(jobSess.name)} is ready — ${jobSess.shotCount} swings analyzed${failed}.`, {
      action: { label: "View report", run: () => openReport(jobSess.id) },
    });
  } else if (state.maintenance.running) {
    toast(`Updating library (${state.maintenance.done}/${state.maintenance.total})…`, { spinner: true, sticky: true });
  } else if (wasMaint && !state.maintenance.running) {
    toast("Library updated");
    fetch("/api/tour-comps")
      .then((r) => r.json())
      .then((d) => {
        state.tourComps = d.comps || [];
        renderAll();
      })
      .catch(() => {});
  }
  ensurePolling();
  renderAll();
}

function ensurePolling() {
  const busy = state.sessions.some((s) => s.status !== "complete") || state.importJob || Boolean(state.maintenance?.running);
  if (busy && !state.pollTimer) {
    state.pollTimer = setInterval(async () => {
      try {
        const res = await fetch("/api/swings");
        applyServerPayload(await res.json());
      } catch (e) {
        /* server restarting */
      }
    }, 2500);
  } else if (!busy && state.pollTimer) {
    clearInterval(state.pollTimer);
    state.pollTimer = null;
  }
}

// ============================================================ Render orchestration

function renderAll() {
  renderChrome();
  renderCollections();
  renderStage();
  renderBottom();
  renderInspector();
}

function setModule(mod) {
  if (mod === "report" && !sessionById(state.collection)) {
    const latest = state.sessions[0];
    if (latest) state.collection = latest.id;
  }
  state.module = mod;
  if (mod !== "analyze") els.swingVideo.pause();
  renderAll();
}

function openReport(sessionId) {
  state.collection = sessionId;
  setModule("report");
}

function renderChrome() {
  document.querySelectorAll("#moduleNav .module").forEach((b) => b.classList.toggle("active", b.dataset.module === state.module));
}

// ============================================================ Left panel: collections & sessions

function renderCollections() {
  const counts = {
    all: state.swings.length,
    dtl: state.swings.filter((s) => s.cameraView === "DTL").length,
    fo: state.swings.filter((s) => s.cameraView === "FO").length,
    unsorted: state.swings.filter((s) => !inAnySession(s.id)).length,
  };
  const items = [
    ["all", "All swings"],
    ["dtl", "Down the line"],
    ["fo", "Face-on"],
  ];
  if (counts.unsorted && state.sessions.length) items.push(["unsorted", "Not in a session"]);
  els.collectionList.innerHTML = items
    .map(
      ([key, label]) => `
      <div class="collection compact ${state.collection === key ? "active" : ""}" data-collection="${key}">
        <span class="name">${label}</span><span class="meta">${counts[key]}</span>
      </div>`
    )
    .join("");

  if (!state.sessions.length) {
    els.sessionList.innerHTML = `<div class="empty-note">Import two or more clips to create a session.</div>`;
  } else {
    els.sessionList.innerHTML = state.sessions
      .map((sess) => {
        const busy = sess.status !== "complete";
        const total = Math.max(sess.expected || 0, sess.uploaded || 0, 1);
        let meta;
        if (sess.status === "uploading") meta = `Uploading ${sess.uploaded}/${total}`;
        else if (busy) meta = `Analyzing ${sess.processed}/${Math.max(sess.uploaded, 1)}`;
        else meta = `${fmtDate(sess.createdAt)} · ${sess.shotCount} swings${sess.failedCount ? ` · ${sess.failedCount} failed` : ""}`;
        const pct = busy ? Math.round((100 * (sess.status === "uploading" ? sess.uploaded : sess.processed)) / total) : 0;
        return `
          <div class="collection ${state.collection === sess.id ? "active" : ""}" data-collection="${sess.id}">
            <div class="cover" style="background-image:url('${sess.coverThumbnailUrl ? esc(coverRaw(sess)) : ""}')"></div>
            <div style="min-width:0">
              <div class="name">${esc(sess.name)}</div>
              <div class="meta">${meta}</div>
              ${busy ? `<div class="progress"><div style="width:${pct}%"></div></div>` : ""}
            </div>
            <span class="score">${sess.score !== null && sess.score !== undefined ? Math.round(sess.score) : ""}</span>
          </div>`;
      })
      .join("");
  }

  document.querySelectorAll("[data-collection]").forEach((el) => {
    el.onclick = () => {
      state.collection = el.dataset.collection;
      const vis = visibleSwings();
      if (!vis.some((s) => s.id === state.selectedSwingId)) state.selectedSwingId = vis[0]?.id || null;
      if (state.module === "report" && !sessionById(state.collection)) state.module = "library";
      renderAll();
    };
    el.ondblclick = () => {
      if (sessionById(el.dataset.collection)) openReport(el.dataset.collection);
    };
  });
}

function coverRaw(sess) {
  const best = sess.swingIds?.map((id) => state.swings.find((s) => s.id === id)).filter(Boolean);
  if (best && best.length) {
    const top = best.reduce((a, b) => (b.overallScore > a.overallScore ? b : a));
    return rawThumb(top);
  }
  return sess.coverThumbnailUrl || "";
}

// ============================================================ Stage

function renderStage() {
  const s = currentSwing();
  const mod = state.module;
  const noSwings = !state.swings.length && !state.sessions.length;

  els.gridView.classList.toggle("hidden", mod !== "library" || noSwings);
  els.viewer.classList.toggle("hidden", !(mod === "analyze" || mod === "compare") || !s);
  els.reportView.classList.toggle("hidden", mod !== "report");
  els.emptyState.classList.add("hidden");

  if (noSwings && mod !== "report") {
    showEmpty("Bring in your swings", "Drop OnForm slow-motion clips anywhere, or import them. Two or more clips become a practice session with its own coaching report.", true);
    return;
  }

  if (mod === "library") return renderGrid();
  if (mod === "report") return renderReportView();
  if (!s) {
    showEmpty("Nothing selected", "Pick a swing from the filmstrip below.", false);
    return;
  }
  renderViewer(s);
}

function showEmpty(title, text, withImport) {
  els.emptyState.innerHTML = `<div>
      ${icon("import", "xl")}
      <h3>${esc(title)}</h3>
      <p>${esc(text)}</p>
      ${withImport ? `<button class="btn primary" id="emptyImport">${icon("import")}Import swings</button>` : ""}
    </div>`;
  els.emptyState.classList.remove("hidden");
  $("emptyImport")?.addEventListener("click", () => els.fileInput.click());
}

// ---------------- Library grid

function renderGrid() {
  const groups = [];
  const c = state.collection;
  if (sessionById(c)) {
    groups.push({ session: sessionById(c), swings: visibleSwings() });
  } else if (c === "all") {
    for (const sess of state.sessions) {
      const byId = Object.fromEntries(state.swings.map((s) => [s.id, s]));
      groups.push({ session: sess, swings: (sess.swingIds || []).map((id) => byId[id]).filter(Boolean) });
    }
    const loose = state.swings.filter((s) => !inAnySession(s.id));
    if (loose.length) groups.push({ session: null, title: state.sessions.length ? "Not in a session" : "All swings", swings: loose });
  } else {
    groups.push({ session: null, title: { dtl: "Down the line", fo: "Face-on", unsorted: "Not in a session" }[c], swings: visibleSwings() });
  }

  els.gridView.innerHTML = groups
    .map((g) => {
      const sess = g.session;
      const pending = sess && sess.status !== "complete" ? Math.max(0, (sess.uploaded || sess.expected || 0) - (sess.shotCount || 0) - (sess.failedCount || 0)) : 0;
      const head = sess
        ? `<div class="grid-group-head">
             <h2>${esc(sess.name)}</h2>
             <span class="meta">${fmtDate(sess.createdAt)} · ${sess.shotCount} swings${
            sess.score !== null && sess.score !== undefined ? ` · session score ${Math.round(sess.score)}` : ""
          }</span>
             ${sess.shotCount ? `<span class="link" data-open-report="${sess.id}">Session report ${icon("chevron", "sm")}</span>` : ""}
           </div>`
        : `<div class="grid-group-head"><h2>${esc(g.title)}</h2><span class="meta">${g.swings.length} swings</span></div>`;
      const cells = g.swings
        .map(
          (s) => `
          <div class="cell ${s.id === state.selectedSwingId ? "active" : ""}" data-swing="${s.id}" title="Double-click to analyze">
            <div class="thumb" style="background-image:url('${esc(rawThumb(s))}');aspect-ratio:${aspectOf(s)}">
              <span class="grade">${Math.round(s.overallScore)}</span>
            </div>
            <div class="caption"><span class="t">${esc(s.title)}</span><span>${s.cameraView}</span></div>
          </div>`
        )
        .join("");
      const placeholders = Array.from({ length: pending })
        .map(
          () => `<div class="cell"><div class="thumb" style="display:grid;place-items:center;color:var(--text-3)"><span class="spinner" style="width:14px;height:14px;border-radius:50%;border:2px solid #333;border-top-color:#888;animation:spin .8s linear infinite"></span></div><div class="caption"><span>Analyzing…</span></div></div>`
        )
        .join("");
      return `<section class="grid-group">${head}<div class="grid">${cells}${placeholders}</div></section>`;
    })
    .join("");

  els.gridView.querySelectorAll("[data-swing]").forEach((cell) => {
    cell.onclick = () => {
      state.selectedSwingId = cell.dataset.swing;
      els.gridView.querySelectorAll(".cell").forEach((c) => c.classList.toggle("active", c === cell));
      renderInspector();
    };
    cell.ondblclick = () => {
      state.selectedSwingId = cell.dataset.swing;
      setModule("analyze");
    };
  });
  els.gridView.querySelectorAll("[data-open-report]").forEach((el) => (el.onclick = () => openReport(el.dataset.openReport)));
}

// ---------------- Smart crop & AI overlay layers

const LAYER_DEFS = [
  { id: "paths", label: "Swing arcs (back & down)", color: "#5aa7f0", dtl: "Backswing & downswing arcs", fo: "Backswing & downswing arcs" },
  { id: "plane", label: "Swing plane & posts", color: "#f2d16b", dtl: "Shaft & shoulder plane wedge", fo: "Lead & trail stability posts" },
  { id: "spine", label: "Spine & angle protractors", color: "#3fbf6a", dtl: "Spine tilt & knee flex angles", fo: "Arc width, wrist lag & shaft lean" },
  { id: "tushHead", label: "Tush line & head box", color: "#f5f5f5", dtl: "Tush line & head stability box", fo: "Head stability box" },
  { id: "club", label: "Club shaft & ball markers", color: "#f08c50", dtl: "Shaft vector, grip, tip & ball", fo: "Shaft vector, grip, tip & ball" },
];

const METRIC_LAYERS = {
  spine_address: ["spine"],
  knee_flex: ["spine"],
  tush_line: ["tushHead", "spine"],
  posture_retention: ["spine"],
  plane_transition: ["paths", "plane"],
  delivery_plane: ["paths", "plane", "club"],
  head_box: ["tushHead"],
  finish_balance: ["spine"],
  tempo: ["paths"],
  secondary_tilt: ["spine"],
  stance_width: ["plane"],
  hip_sway: ["plane"],
  lead_arm_top: ["spine", "paths"],
  wrist_lag: ["spine", "club"],
  weight_shift: ["plane"],
  shaft_lean: ["spine", "club"],
  head_stability_fo: ["tushHead"],
};

function activeLayersForSwing(s) {
  if (!state.showMarkup) return { paths: false, plane: false, spine: false, tushHead: false, club: false, focusLabel: null };
  if (!state.focusMode || !s) return { ...state.layers, focusLabel: null };
  let focusMetric = (s.metrics || []).find((m) => m.id === state.openMetricId);
  if (!focusMetric && s.metrics?.length) {
    focusMetric = [...s.metrics].sort((a, b) => a.score - b.score)[0];
  }
  const keep = new Set(METRIC_LAYERS[focusMetric?.id] || ["paths", "plane"]);
  return {
    paths: keep.has("paths"),
    plane: keep.has("plane"),
    spine: keep.has("spine"),
    tushHead: keep.has("tushHead"),
    club: keep.has("club"),
    focusLabel: focusMetric ? focusMetric.label : "Priority focus",
  };
}

function computeSmartCrop(s) {
  const w = s?.width || 1080;
  const h = s?.height || 1920;
  if (!state.autoCrop || !s?.positions?.P1?.landmarks) {
    return { cx: 0, cy: 0, cw: w, ch: h, cropped: false, ar: `${w} / ${h}` };
  }
  const p1 = s.positions.P1.landmarks;
  const head = p1.head || [w * 0.5, h * 0.32];
  const ankle = p1.ankleMid || [w * 0.5, h * 0.82];
  const hip = p1.hipMid || [w * 0.5, h * 0.58];
  const bodyH = Math.max(h * 0.14, ankle[1] - head[1]);
  if (bodyH / h >= 0.50 && w / h >= 0.68 && w / h <= 1.05) {
    return { cx: 0, cy: 0, cw: w, ch: h, cropped: false, ar: `${w} / ${h}` };
  }
  const targetAr = 0.80; // 4:5 studio portrait
  let ch = Math.min(h, bodyH * 1.88);
  let cw = Math.min(w, ch * targetAr);
  ch = Math.min(h, cw / targetAr);
  cw = ch * targetAr;
  const cy = Math.max(0, Math.min(h - ch, head[1] - 0.32 * ch));
  const ref = s.referenceLines || {};
  const ballX = (ref.ball || p1.grip || hip)[0];
  const midX = s.cameraView === "DTL" ? 0.5 * (hip[0] + ballX) : 0.5 * (hip[0] + head[0]);
  const cx = Math.max(0, Math.min(w - cw, midX - 0.5 * cw));
  return { cx, cy, cw, ch, cropped: true, ar: `${Math.round(cw)} / ${Math.round(ch)}` };
}

function applyCropStage(stageEl, wrapEl, s) {
  if (!stageEl || !wrapEl || !s) return;
  const w = s.width || 1080;
  const h = s.height || 1920;
  const crop = computeSmartCrop(s);
  wrapEl.style.setProperty("--ar", crop.ar);
  stageEl.style.width = `${(w / crop.cw) * 100}%`;
  stageEl.style.height = `${(h / crop.ch) * 100}%`;
  stageEl.style.left = `${(-crop.cx / crop.cw) * 100}%`;
  stageEl.style.top = `${(-crop.cy / crop.ch) * 100}%`;
}

function renderLayerPopover(s) {
  if (!els.layerPopover) return;
  const L = activeLayersForSwing(s);
  const focusSub = state.focusMode && L.focusLabel ? L.focusLabel : "The focus is the focus";
  const rows = LAYER_DEFS.map((d) => {
    const isOn = state.focusMode ? L[d.id] : Boolean(state.layers[d.id] && state.showMarkup);
    const sub = s?.cameraView === "FO" ? d.fo : d.dtl;
    return `<div class="layer-row ${isOn ? "on" : ""}" data-layer-toggle="${d.id}">
      <span class="sw" style="background:${d.color}"></span>
      <div style="min-width:0">
        <div>${esc(d.label)}</div>
        <div style="font-size:10px;color:var(--text-3)">${esc(sub)}</div>
      </div>
      <span class="chk">✓</span>
    </div>`;
  }).join("");

  els.layerPopover.innerHTML = `
    <div class="layer-pop-head">
      <span>AI Telestrator Paths</span>
      <button id="btnAllLayers">All on</button>
    </div>
    <div class="layer-row focus-row ${state.focusMode && state.showMarkup ? "on" : ""}" id="btnFocusRow">
      <span class="sw" style="background:var(--accent)"></span>
      <div style="min-width:0">
        <div>★ Focus only</div>
        <div style="font-size:10px;color:var(--text-3)">${esc(focusSub)}</div>
      </div>
      <span class="chk">✓</span>
    </div>
    ${rows}`;

  $("btnAllLayers")?.addEventListener("click", (e) => {
    e.stopPropagation();
    state.showMarkup = true;
    state.focusMode = false;
    for (const d of LAYER_DEFS) state.layers[d.id] = true;
    renderStage();
    renderInspector();
  });
  $("btnFocusRow")?.addEventListener("click", (e) => {
    e.stopPropagation();
    state.focusMode = !state.focusMode;
    if (state.focusMode) state.showMarkup = true;
    renderStage();
    renderInspector();
  });
  els.layerPopover.querySelectorAll("[data-layer-toggle]").forEach((row) => {
    row.addEventListener("click", (e) => {
      e.stopPropagation();
      const id = row.dataset.layerToggle;
      state.layers[id] = !state.layers[id];
      state.focusMode = false;
      state.showMarkup = true;
      renderStage();
      renderInspector();
    });
  });
}

// ---------------- Viewer (Analyze & Compare)

function renderViewer(s) {
  const mode = viewMode();
  const posInfo = s.positions[state.selectedPos] || s.positions.P7;
  const L = activeLayersForSwing(s);

  els.segMedia.classList.toggle("hidden", state.module === "compare");
  els.segMedia.querySelectorAll("button").forEach((b) => b.classList.toggle("active", b.dataset.value === state.media));
  els.btnToggleCrop?.classList.toggle("on", state.autoCrop);
  els.btnToggleGrid?.classList.toggle("on", state.showGrid);
  els.btnToggleMarkup.classList.toggle("on", state.showMarkup);
  els.btnToggleMarkup.classList.toggle("active", false);
  renderLayerPopover(s);

  applyCropStage(els.primaryStage, els.primaryWrap, s);

  if (mode === "freeze" || mode === "compare") {
    els.swingVideo.pause();
    els.swingVideo.classList.add("hidden");
    els.videoControls.classList.add("hidden");
    els.freezeImg.classList.remove("hidden");
    const src = posInfo.rawUrl || posInfo.annotatedUrl;
    if (els.freezeImg.getAttribute("src") !== src) els.freezeImg.src = src;
    renderSwingOverlaySvg(els.liveSvg, s, state.selectedPos, false, posInfo.timestamp);
    ensureTrackLoaded(s);
  } else {
    els.freezeImg.classList.add("hidden");
    els.swingVideo.classList.remove("hidden");
    els.videoControls.classList.remove("hidden");
    if (els.swingVideo.dataset.swingId !== s.id) {
      els.swingVideo.dataset.swingId = s.id;
      els.swingVideo.src = s.videoUrl;
      els.swingVideo.playbackRate = parseFloat(els.speedSelect.value);
      els.swingVideo.onloadedmetadata = () => {
        els.swingVideo.currentTime = posInfo.timestamp;
        updateVideoScrubberUI();
        renderLiveVideoSvg();
      };
    } else {
      renderLiveVideoSvg();
    }
    ensureTrackLoaded(s);
  }

  if (mode === "compare") {
    const comp = resolveCompareTarget(s);
    els.compareWrap.classList.remove("hidden");
    els.canvasViewport.classList.add("split");
    applyCropStage(els.compareStage, els.compareWrap, comp);
    const cPos = comp.positions[state.selectedPos] || comp.positions.P7;
    const cSrc = cPos.rawUrl || cPos.annotatedUrl;
    if (els.compareImg.getAttribute("src") !== cSrc) els.compareImg.src = cSrc;
    renderSwingOverlaySvg(els.compareSvg, comp, state.selectedPos, false, cPos.timestamp);
    ensureTrackLoaded(comp);

    const sameComps = (state.tourComps || []).filter((c) => c.cameraView === s.cameraView);
    const otherComps = (state.tourComps || []).filter((c) => c.cameraView !== s.cameraView);
    const peers = state.swings.filter((x) => x.id !== s.id);
    const allTargets = [...sameComps, ...otherComps, ...peers];

    els.primaryChip.classList.remove("hidden");
    els.primaryChip.innerHTML = `
      <div class="chip-select-wrap" title="Switch your swing">
        <select class="chip-select" id="primarySwingSelect" style="padding-right:14px">
          ${state.swings
            .map(
              (sw) =>
                `<option value="${sw.id}" ${sw.id === s.id ? "selected" : ""}>You · ${esc(sw.title)} (${sw.cameraView} · ${Math.round(sw.overallScore)})</option>`
            )
            .join("")}
        </select>
      </div>
      ${state.focusMode && L.focusLabel ? `<span class="chip">★ Focus · ${esc(L.focusLabel)}</span>` : ""}`;

    els.compareChip.innerHTML = `
      <div class="chip-select-wrap" title="Choose Tour Pro or swing to compare against">
        ${comp.isTourComp ? icon("target", "sm") : icon("star", "sm")}
        <select class="chip-select" id="compareTargetSelect">
          ${
            sameComps.length
              ? `<optgroup label="Tour Pros (${s.cameraView})">${sameComps
                  .map((c) => `<option value="${c.id}" ${c.id === comp.id ? "selected" : ""}>${esc(c.player)} · ${esc(c.club)} (${c.cameraView})</option>`)
                  .join("")}</optgroup>`
              : ""
          }
          ${
            peers.length
              ? `<optgroup label="Your Swings">${peers
                  .map(
                    (p) =>
                      `<option value="${p.id}" ${p.id === comp.id ? "selected" : ""}>${esc(p.title)} (${p.cameraView} · ${Math.round(p.overallScore)}${
                        state.referenceByView[p.cameraView] === p.id ? " ★" : ""
                      })</option>`
                  )
                  .join("")}</optgroup>`
              : ""
          }
          ${
            otherComps.length
              ? `<optgroup label="Tour Pros (Other View)">${otherComps
                  .map((c) => `<option value="${c.id}" ${c.id === comp.id ? "selected" : ""}>${esc(c.player)} · ${esc(c.club)} (${c.cameraView})</option>`)
                  .join("")}</optgroup>`
              : ""
          }
        </select>
        <button class="chip-nav" id="btnPrevComp" title="Previous compare golfer">‹</button>
        <button class="chip-nav" id="btnNextComp" title="Next compare golfer">›</button>
      </div>`;

    $("primarySwingSelect")?.addEventListener("change", (e) => {
      state.selectedSwingId = e.target.value;
      renderAll();
    });
    $("compareTargetSelect")?.addEventListener("change", (e) => {
      state.compareSwingId = e.target.value;
      renderStage();
      renderInspector();
    });
    const cycleComp = (dir) => {
      if (!allTargets.length) return;
      const idx = Math.max(0, allTargets.findIndex((x) => x.id === comp.id));
      const next = allTargets[(idx + dir + allTargets.length) % allTargets.length];
      state.compareSwingId = next.id;
      renderStage();
      renderInspector();
    };
    $("btnPrevComp")?.addEventListener("click", () => cycleComp(-1));
    $("btnNextComp")?.addEventListener("click", () => cycleComp(1));
  } else {
    els.compareWrap.classList.add("hidden");
    els.canvasViewport.classList.remove("split");
    if (state.focusMode && L.focusLabel) {
      els.primaryChip.classList.remove("hidden");
      els.primaryChip.innerHTML = `<span class="chip">★ Focus · ${esc(L.focusLabel)}</span>`;
    } else {
      els.primaryChip.classList.add("hidden");
      els.primaryChip.innerHTML = "";
    }
  }

  requestAnimationFrame(() => {
    layoutFrames();
    redrawManualCanvas();
  });
}

function resolveCompareTarget(s) {
  const comps = state.tourComps || [];
  const peers = state.swings.filter((x) => x.id !== s.id);
  const all = [...comps, ...peers];
  if (!state.compareSwingId || state.compareSwingId === s.id || !all.some((x) => x.id === state.compareSwingId)) {
    const refId = state.referenceByView[s.cameraView];
    const pick =
      peers.find((x) => x.id === refId) ||
      comps.find((c) => c.cameraView === s.cameraView) ||
      peers.find((x) => x.cameraView === s.cameraView) ||
      comps[0] ||
      peers[0] ||
      s;
    state.compareSwingId = pick.id;
  }
  return findCompareTarget(state.compareSwingId) || s;
}

function findCompareTarget(id) {
  return state.tourComps.find((c) => c.id === id) || state.swings.find((s) => s.id === id) || null;
}

/** Sizes each media frame to exactly fit its video's aspect ratio inside the viewport. */
function layoutFrames() {
  const vp = els.canvasViewport;
  if (vp.offsetParent === null) return;
  const cs = getComputedStyle(vp);
  const availW = vp.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
  const availH = vp.clientHeight - parseFloat(cs.paddingTop) - parseFloat(cs.paddingBottom);
  const frames = [els.primaryWrap, els.compareWrap].filter((f) => !f.classList.contains("hidden"));
  const gap = 16;
  const slotW = (availW - gap * (frames.length - 1)) / frames.length;
  frames.forEach((f) => {
    const [aw, ah] = (f.style.getPropertyValue("--ar") || "9 / 16").split("/").map((x) => parseFloat(x));
    const ar = aw / ah || 9 / 16;
    let h = availH;
    let w = h * ar;
    if (w > slotW) {
      w = slotW;
      h = w / ar;
    }
    f.style.width = `${Math.floor(w)}px`;
    f.style.height = `${Math.floor(h)}px`;
    f.style.maxWidth = "none";
    f.style.maxHeight = "none";
  });
}
window.addEventListener("resize", () =>
  requestAnimationFrame(() => {
    layoutFrames();
    redrawManualCanvas();
    if (state.module === "report") drawReportCharts();
  })
);

async function ensureTrackLoaded(swing) {
  if (!swing || !swing.trackUrl || state.trackCache[swing.id]) return;
  try {
    const res = await fetch(swing.trackUrl);
    state.trackCache[swing.id] = await res.json();
    const cur = currentSwing();
    if (cur && state.selectedSwingId === swing.id && (state.module === "analyze" || state.module === "compare")) {
      if (viewMode() === "video") {
        renderLiveVideoSvg();
      } else {
        const posInfo = cur.positions?.[state.selectedPos] || cur.positions?.P7;
        renderSwingOverlaySvg(els.liveSvg, cur, state.selectedPos, false, posInfo?.timestamp || 0);
      }
    }
    if (state.module === "compare" && state.compareSwingId === swing.id) {
      const cPos = swing.positions?.[state.selectedPos] || swing.positions?.P7;
      renderSwingOverlaySvg(els.compareSvg, swing, state.selectedPos, false, cPos?.timestamp || 0);
    }
  } catch (e) {
    console.warn("Track load failed", e);
  }
}

const C_BACK = "#5aa7f0";
const C_DOWN = "#f08c50";
const C_PLANE = "#f2d16b";
const C_GOOD = "#3fbf6a";
const C_WARN = "#f2b544";
const C_BAD = "#e5534b";
const C_WHITE = "#f5f5f5";

function statusColor(status) {
  return status === "tour" ? C_GOOD : status === "solid" ? C_WARN : C_BAD;
}

function catmullRomPts(pts, subdivisions = 4) {
  if (!pts || pts.length < 3) return pts || [];
  const out = [];
  const ext = [pts[0], ...pts, pts[pts.length - 1]];
  for (let i = 1; i < ext.length - 2; i++) {
    const p0 = ext[i - 1], p1 = ext[i], p2 = ext[i + 1], p3 = ext[i + 2];
    for (let s = 0; s < subdivisions; s++) {
      const t = s / subdivisions;
      const t2 = t * t;
      const t3 = t2 * t;
      const x = 0.5 * ((2 * p1[0]) + (-p0[0] + p2[0]) * t + (2 * p0[0] - 5 * p1[0] + 4 * p2[0] - p3[0]) * t2 + (-p0[0] + 3 * p1[0] - 3 * p2[0] + p3[0]) * t3);
      const y = 0.5 * ((2 * p1[1]) + (-p0[1] + p2[1]) * t + (2 * p0[1] - 5 * p1[1] + 4 * p2[1] - p3[1]) * t2 + (-p0[1] + 3 * p1[1] - 3 * p2[1] + p3[1]) * t3);
      out.push([x, y]);
    }
  }
  out.push(pts[pts.length - 1]);
  return out;
}

function svgLine(x1, y1, x2, y2, stroke, width, opts = {}) {
  const { dash = "", opacity = 1, shadow = true, layer = "" } = opts;
  const dashAttr = dash ? ` stroke-dasharray="${dash}"` : "";
  const opAttr = opacity < 1 ? ` stroke-opacity="${opacity}"` : "";
  const layerAttr = layer ? ` data-layer="${layer}"` : "";
  let out = "";
  if (shadow) {
    out += `<line x1="${x1.toFixed(1)}" y1="${y1.toFixed(1)}" x2="${x2.toFixed(1)}" y2="${y2.toFixed(1)}" stroke="rgba(0,0,0,0.34)" stroke-width="${(width * 2.1).toFixed(2)}" stroke-linecap="round"${dashAttr}${layerAttr} />`;
  }
  out += `<line x1="${x1.toFixed(1)}" y1="${y1.toFixed(1)}" x2="${x2.toFixed(1)}" y2="${y2.toFixed(1)}" stroke="${stroke}" stroke-width="${width.toFixed(2)}" stroke-linecap="round"${dashAttr}${opAttr}${layerAttr} />`;
  return out;
}

function svgPoly(pts, stroke, width, u, opts = {}) {
  if (!pts || pts.length < 2) return "";
  const { arrow = false, shadow = true, opacity = 1, layer = "" } = opts;
  const smooth = catmullRomPts(pts, 4);
  const ptStr = smooth.map((p) => `${p[0].toFixed(1)},${p[1].toFixed(1)}`).join(" ");
  const opAttr = opacity < 1 ? ` stroke-opacity="${opacity}"` : "";
  const layerAttr = layer ? ` data-layer="${layer}"` : "";
  let out = "";
  if (shadow) {
    out += `<polyline points="${ptStr}" fill="none" stroke="rgba(0,0,0,0.34)" stroke-width="${(width * 2.0).toFixed(2)}" stroke-linecap="round" stroke-linejoin="round"${layerAttr} />`;
  }
  out += `<polyline points="${ptStr}" fill="none" stroke="${stroke}" stroke-width="${width.toFixed(2)}" stroke-linecap="round" stroke-linejoin="round"${opAttr}${layerAttr} />`;
  if (arrow && smooth.length >= 8) {
    const i = Math.floor(smooth.length * 0.62);
    const pPrev = smooth[Math.max(0, i - 2)];
    const pCur = smooth[i];
    const ang = Math.atan2(pCur[1] - pPrev[1], pCur[0] - pPrev[0]);
    const wing = 6.0 * u;
    const lx = pCur[0] - wing * Math.cos(ang - 0.5);
    const ly = pCur[1] - wing * Math.sin(ang - 0.5);
    const rx = pCur[0] - wing * Math.cos(ang + 0.5);
    const ry = pCur[1] - wing * Math.sin(ang + 0.5);
    out += `<polygon points="${pCur[0].toFixed(1)},${pCur[1].toFixed(1)} ${lx.toFixed(1)},${ly.toFixed(1)} ${rx.toFixed(1)},${ry.toFixed(1)}" fill="${stroke}"${layerAttr} />`;
  }
  return out;
}

function svgPill(x, y, text, accent, u, align = "left", layer = "") {
  const fs = 20 * u;
  const h = fs * 1.75;
  const pad = h * 0.42;
  const dotR = h * 0.16;
  const tw = String(text).length * fs * 0.55;
  const w = pad + dotR * 2 + pad * 0.65 + tw + pad;
  const x0 = align === "center" ? x - w * 0.5 : align === "right" ? x - w : x;
  const y0 = align === "center" ? y - h * 0.5 : y;
  const cy = y0 + h * 0.5;
  const layerAttr = layer ? ` data-layer="${layer}"` : "";
  return `<g${layerAttr}>
    <rect x="${x0.toFixed(1)}" y="${y0.toFixed(1)}" width="${w.toFixed(1)}" height="${h.toFixed(1)}" rx="${(h * 0.5).toFixed(1)}" fill="rgba(12,12,12,0.74)" />
    <circle cx="${(x0 + pad + dotR).toFixed(1)}" cy="${cy.toFixed(1)}" r="${dotR.toFixed(1)}" fill="${accent}" />
    <text x="${(x0 + pad + dotR * 2 + pad * 0.65).toFixed(1)}" y="${(cy + fs * 0.34).toFixed(1)}" font-family="-apple-system, BlinkMacSystemFont, sans-serif" font-size="${fs.toFixed(1)}" font-weight="600" fill="rgba(245,245,245,0.96)">${esc(text)}</text>
  </g>`;
}

function svgAngle(vertex, rayA, rayB, radius, color, label, u, layer = "") {
  const vx = vertex[0], vy = vertex[1];
  const angA = Math.atan2(rayA[1] - vy, rayA[0] - vx);
  const angB = Math.atan2(rayB[1] - vy, rayB[0] - vx);
  let diff = ((angB - angA + Math.PI) % (2 * Math.PI) + 2 * Math.PI) % (2 * Math.PI) - Math.PI;
  const start = diff >= 0 ? angA : angA + diff;
  const end = diff >= 0 ? angA + diff : angA;
  const sx = vx + radius * Math.cos(start), sy = vy + radius * Math.sin(start);
  const ex = vx + radius * Math.cos(end), ey = vy + radius * Math.sin(end);
  const mid = 0.5 * (start + end);
  const off = radius + 30 * u;
  const layerAttr = layer ? ` data-layer="${layer}"` : "";
  let out = "";
  if (Math.abs(diff) > 0.03) {
    out += `<path d="M ${vx.toFixed(1)} ${vy.toFixed(1)} L ${sx.toFixed(1)} ${sy.toFixed(1)} A ${radius.toFixed(1)} ${radius.toFixed(1)} 0 0 1 ${ex.toFixed(1)} ${ey.toFixed(1)} Z" fill="${color}" fill-opacity="0.16"${layerAttr} />`;
    out += `<path d="M ${sx.toFixed(1)} ${sy.toFixed(1)} A ${radius.toFixed(1)} ${radius.toFixed(1)} 0 0 1 ${ex.toFixed(1)} ${ey.toFixed(1)}" fill="none" stroke="${color}" stroke-width="${(2.6 * u).toFixed(2)}" stroke-linecap="round"${layerAttr} />`;
  }
  out += svgPill(vx + off * Math.cos(mid), vy + off * Math.sin(mid), label, color, u, "center", layer);
  return out;
}

function svgDot(pt, r, fill, u, layer = "") {
  const layerAttr = layer ? ` data-layer="${layer}"` : "";
  return `<circle cx="${pt[0].toFixed(1)}" cy="${pt[1].toFixed(1)}" r="${r.toFixed(1)}" fill="${fill}" stroke="rgba(14,14,14,0.85)" stroke-width="${(1.3 * u).toFixed(2)}"${layerAttr} />`;
}

function deriveVideoLandmarks(trackFrame, fallbackLm, handed) {
  const lm = { ...(fallbackLm || {}) };
  if (!trackFrame) return lm;
  if (trackFrame.grip) lm.grip = trackFrame.grip;
  if (trackFrame.tip) lm.clubTip = trackFrame.tip;
  const j = trackFrame.joints || {};
  const mid = (a, b) => (a && b ? [0.5 * (a[0] + b[0]), 0.5 * (a[1] + b[1])] : a || b || null);
  const shMid = mid(j.leftShoulder, j.rightShoulder);
  if (shMid) lm.upperSpine = j.neck ? mid(j.neck, shMid) : shMid;
  const hipMid = mid(j.leftHip, j.rightHip);
  if (hipMid) lm.hipMid = hipMid;
  const kneeMid = mid(j.leftKnee, j.rightKnee);
  if (kneeMid) lm.kneeMid = kneeMid;
  const ankleMid = mid(j.leftAnkle, j.rightAnkle);
  if (ankleMid) lm.ankleMid = ankleMid;
  const leadElbow = handed === "LH" ? j.rightElbow : j.leftElbow;
  if (leadElbow) lm.leadElbow = leadElbow;
  return lm;
}

function renderSwingOverlaySvg(svgEl, s, posCode, isVideo, currentTime) {
  if (!svgEl || !s) return;
  if (!state.showMarkup && !state.showGrid) {
    svgEl.innerHTML = "";
    return;
  }
  const w = s.width || 1080;
  const h = s.height || 1920;
  svgEl.setAttribute("viewBox", `0 0 ${w} ${h}`);

  const crop = computeSmartCrop(s);
  const u = Math.max(0.55, Math.min(crop.cw, crop.ch) / 960);
  const dash = `${(11 * u).toFixed(1)} ${(7 * u).toFixed(1)}`;
  const ref = s.referenceLines || {};
  const positions = s.positions || {};
  const track = state.trackCache[s.id] || [];
  const metricsById = Object.fromEntries((s.metrics || []).map((m) => [m.id, m]));
  const parts = [];

  // 1. Alignment Grid & Golfer-Anchored Studio Guides
  if (state.showGrid) {
    const gx0 = crop.cx, gy0 = crop.cy, gx1 = crop.cx + crop.cw, gy1 = crop.cy + crop.ch;
    for (const frac of [1 / 3, 2 / 3]) {
      const vx = gx0 + crop.cw * frac;
      const hy = gy0 + crop.ch * frac;
      parts.push(`<line x1="${vx.toFixed(1)}" y1="${gy0.toFixed(1)}" x2="${vx.toFixed(1)}" y2="${gy1.toFixed(1)}" stroke="rgba(255,255,255,0.10)" stroke-width="${(1 * u).toFixed(2)}" />`);
      parts.push(`<line x1="${gx0.toFixed(1)}" y1="${hy.toFixed(1)}" x2="${gx1.toFixed(1)}" y2="${hy.toFixed(1)}" stroke="rgba(255,255,255,0.10)" stroke-width="${(1 * u).toFixed(2)}" />`);
    }
    const p1Lm = positions.P1?.landmarks;
    if (p1Lm) {
      const gDash = `${(8 * u).toFixed(1)} ${(6 * u).toFixed(1)}`;
      if (p1Lm.head) {
        parts.push(`<line x1="${gx0.toFixed(1)}" y1="${p1Lm.head[1].toFixed(1)}" x2="${gx1.toFixed(1)}" y2="${p1Lm.head[1].toFixed(1)}" stroke="rgba(90,167,240,0.42)" stroke-dasharray="${gDash}" stroke-width="${(1.5 * u).toFixed(2)}" />`);
      }
      if (p1Lm.ankleMid) {
        parts.push(`<line x1="${gx0.toFixed(1)}" y1="${p1Lm.ankleMid[1].toFixed(1)}" x2="${gx1.toFixed(1)}" y2="${p1Lm.ankleMid[1].toFixed(1)}" stroke="rgba(63,191,106,0.45)" stroke-dasharray="${gDash}" stroke-width="${(1.5 * u).toFixed(2)}" />`);
      }
      if (p1Lm.hipMid) {
        parts.push(`<line x1="${p1Lm.hipMid[0].toFixed(1)}" y1="${gy0.toFixed(1)}" x2="${p1Lm.hipMid[0].toFixed(1)}" y2="${gy1.toFixed(1)}" stroke="rgba(245,245,245,0.28)" stroke-dasharray="${gDash}" stroke-width="${(1.4 * u).toFixed(2)}" />`);
      }
    }
  }

  // 2. AI Telestrator Layers
  const L = activeLayersForSwing(s);
  if (state.showMarkup) {
    const p1Idx = positions.P1?.frameIndex ?? 0;
    const p4Idx = positions.P4?.frameIndex ?? 0;
    const p7Idx = positions.P7?.frameIndex ?? 0;
    const p8Idx = positions.P8?.frameIndex ?? 0;

    let curIdx = 0;
    let curPosCode = posCode || "P7";
    let pInfo = positions[curPosCode] || positions.P7 || {};
    let lm = pInfo.landmarks || {};

    if (isVideo) {
      for (let i = 0; i < track.length; i++) {
        if (track[i].t <= (currentTime || 0) + 0.005) curIdx = i;
      }
      let bestDist = Infinity;
      for (const code of POSITIONS) {
        const pi = positions[code];
        if (!pi) continue;
        const d = Math.abs((pi.frameIndex ?? 0) - curIdx);
        if (d < bestDist) {
          bestDist = d;
          curPosCode = code;
          pInfo = pi;
        }
      }
      lm = deriveVideoLandmarks(track[curIdx], pInfo.landmarks, s.handedness);
    } else {
      curIdx = pInfo.frameIndex ?? 0;
      lm = pInfo.landmarks || {};
    }

    // Layer: plane
    if (L.plane) {
      if (s.cameraView === "DTL" && ref.ball && ref.shaftPlaneTop && ref.shoulderPlaneTop) {
        const [bx, by] = ref.ball;
        const [stx, sty] = ref.shaftPlaneTop;
        const [shx, shy] = ref.shoulderPlaneTop;
        parts.push(`<polygon points="${bx},${by} ${stx},${sty} ${shx},${shy}" fill="rgba(255,255,255,0.06)" data-layer="plane" />`);
        parts.push(svgLine(bx, by, stx, sty, C_PLANE, 2.6 * u, { dash, layer: "plane" }));
        parts.push(svgLine(bx, by, shx, shy, C_BACK, 2.6 * u, { dash, layer: "plane" }));
        if (ref.shaftPlaneDeg !== undefined) {
          parts.push(svgPill(bx + 16 * u, by - 58 * u, `Plane ${ref.shaftPlaneDeg}°`, C_PLANE, u, "left", "plane"));
        }
      } else if (s.cameraView === "FO" && ref.leadPostX !== undefined && ref.trailPostX !== undefined) {
        const yTop = ref.postYTop ?? h * 0.28;
        const yBot = ref.postYBot ?? h * 0.85;
        parts.push(svgLine(ref.leadPostX, yTop, ref.leadPostX, yBot, C_GOOD, 2.6 * u, { dash, layer: "plane" }));
        parts.push(svgLine(ref.trailPostX, yTop, ref.trailPostX, yBot, C_PLANE, 2.6 * u, { dash, layer: "plane" }));
        parts.push(svgPill(ref.leadPostX, yBot + 24 * u, "Lead post", C_GOOD, u, "center", "plane"));
        parts.push(svgPill(ref.trailPostX, yBot + 24 * u, "Trail post", C_PLANE, u, "center", "plane"));
        if (ref.ballLineX !== undefined) {
          parts.push(svgLine(ref.ballLineX, yBot - 120 * u, ref.ballLineX, yBot + 6 * u, "rgba(245,245,245,0.55)", 1.8 * u, { dash: `${(7 * u).toFixed(1)} ${(6 * u).toFixed(1)}`, shadow: false, layer: "plane" }));
        }
      }
    }

    // Layer: tushHead
    if (L.tushHead) {
      if (ref.headBox) {
        const [hx, hy, hw, hh] = ref.headBox;
        parts.push(`<rect x="${hx.toFixed(1)}" y="${hy.toFixed(1)}" width="${hw.toFixed(1)}" height="${hh.toFixed(1)}" rx="${(8 * u).toFixed(1)}" fill="none" stroke="rgba(0,0,0,0.32)" stroke-width="${(4.0 * u).toFixed(2)}" data-layer="tushHead" />`);
        parts.push(`<rect x="${hx.toFixed(1)}" y="${hy.toFixed(1)}" width="${hw.toFixed(1)}" height="${hh.toFixed(1)}" rx="${(8 * u).toFixed(1)}" fill="none" stroke="rgba(245,245,245,0.72)" stroke-width="${(2.0 * u).toFixed(2)}" data-layer="tushHead" />`);
      }
      if (s.cameraView === "DTL" && ref.tushLineX !== undefined) {
        const tushStatus = metricsById.tush_line?.status || "tour";
        const tushCol = ["P5", "P6", "P7", "P8"].includes(curPosCode) ? statusColor(tushStatus) : C_WHITE;
        parts.push(svgLine(ref.tushLineX, ref.tushLineYTop, ref.tushLineX, ref.tushLineYBot, tushCol, 2.6 * u, { dash, opacity: 0.85, layer: "tushHead" }));
        parts.push(svgPill(ref.tushLineX - 8 * u, ref.tushLineYTop - 42 * u, "Tush line", tushCol, u, "right", "tushHead"));
      }
    }

    // Layer: spine
    if (L.spine && lm.hipMid && lm.upperSpine) {
      const [curHip, curUp] = [lm.hipMid, lm.upperSpine];
      if (s.cameraView === "DTL") {
        if (curPosCode !== "P1" && ref.p1Spine) {
          const [p1Hip, p1Up] = ref.p1Spine;
          parts.push(svgLine(p1Hip[0], p1Hip[1], p1Up[0], p1Up[1], "rgba(245,245,245,0.45)", 2.2 * u, { dash: `${(8 * u).toFixed(1)} ${(6 * u).toFixed(1)}`, shadow: false, layer: "spine" }));
        }
        const spineCol = statusColor(pInfo.status || "solid");
        parts.push(svgLine(curHip[0], curHip[1], curUp[0], curUp[1], C_WHITE, 3.2 * u, { layer: "spine" }));
        const vertRef = [curHip[0], curHip[1] - 100 * u];
        parts.push(svgLine(curHip[0], curHip[1], vertRef[0], vertRef[1], "rgba(245,245,245,0.48)", 1.8 * u, { dash: `${(7 * u).toFixed(1)} ${(6 * u).toFixed(1)}`, shadow: false, layer: "spine" }));
        const spineDeg = (Math.atan2(Math.abs(curUp[0] - curHip[0]), Math.max(1e-3, curHip[1] - curUp[1])) * 180 / Math.PI).toFixed(1);
        parts.push(svgAngle(curHip, vertRef, curUp, 50 * u, spineCol, `Spine ${spineDeg}°`, u, "spine"));

        if ((curPosCode === "P1" || (state.focusMode && state.openMetricId === "knee_flex")) && lm.kneeMid && lm.ankleMid) {
          parts.push(svgLine(lm.hipMid[0], lm.hipMid[1], lm.kneeMid[0], lm.kneeMid[1], C_WHITE, 2.8 * u, { opacity: 0.88, layer: "spine" }));
          parts.push(svgLine(lm.kneeMid[0], lm.kneeMid[1], lm.ankleMid[0], lm.ankleMid[1], C_WHITE, 2.8 * u, { opacity: 0.88, layer: "spine" }));
          const kf = metricsById.knee_flex?.value ?? 24.0;
          parts.push(svgPill(lm.kneeMid[0] - 18 * u, lm.kneeMid[1] - 16 * u, `Knee flex ${kf}°`, C_WHITE, u, "right", "spine"));
        }
      } else {
        parts.push(svgLine(curHip[0], curHip[1], curUp[0], curUp[1], C_WHITE, 3.2 * u, { layer: "spine" }));
        if ((curPosCode === "P3" || curPosCode === "P4" || (state.focusMode && state.openMetricId === "lead_arm_top")) && lm.grip) {
          parts.push(svgLine(curUp[0], curUp[1], lm.grip[0], lm.grip[1], C_BACK, 2.8 * u, { layer: "spine" }));
          const wPct = metricsById.lead_arm_top?.value ?? 72.0;
          parts.push(svgPill(0.5 * (curUp[0] + lm.grip[0]), 0.5 * (curUp[1] + lm.grip[1]) - 32 * u, `Arc width ${wPct}%`, C_BACK, u, "center", "spine"));
        } else if ((curPosCode === "P5" || curPosCode === "P6" || (state.focusMode && state.openMetricId === "wrist_lag")) && lm.leadElbow && lm.grip && lm.clubTip) {
          parts.push(svgLine(lm.leadElbow[0], lm.leadElbow[1], lm.grip[0], lm.grip[1], C_BACK, 2.8 * u, { layer: "spine" }));
          const lagDeg = metricsById.wrist_lag?.value ?? 88.0;
          parts.push(svgAngle(lm.grip, lm.leadElbow, lm.clubTip, 42 * u, C_PLANE, `Lag ${lagDeg}°`, u, "spine"));
        } else if ((curPosCode === "P7" || (state.focusMode && state.openMetricId === "shaft_lean")) && lm.clubTip && lm.grip) {
          const leanM = metricsById.shaft_lean || {};
          const leanCol = statusColor(leanM.status || "solid");
          const leanVal = Number(leanM.value ?? 4.0);
          const leanStr = `${leanVal >= 0 ? "+" : ""}${leanVal.toFixed(1)}°`;
          parts.push(svgLine(lm.clubTip[0], lm.clubTip[1], lm.clubTip[0], lm.clubTip[1] - 130 * u, "rgba(245,245,245,0.65)", 1.8 * u, { dash: `${(7 * u).toFixed(1)} ${(6 * u).toFixed(1)}`, shadow: false, layer: "spine" }));
          parts.push(svgPill(lm.grip[0] + 24 * u, lm.grip[1] - 44 * u, `Shaft lean ${leanStr}`, leanCol, u, "left", "spine"));
        }
      }
    }

    // Layer: paths
    if (L.paths) {
      let backHand = null, backClub = null, downHand = null, downClub = null;
      if (track.length) {
        if (curIdx > p1Idx) {
          const end = Math.min(curIdx, p4Idx, track.length - 1);
          const slice = track.slice(p1Idx, end + 1);
          backHand = slice.map((f) => f.grip).filter(Boolean);
          backClub = slice.map((f) => f.tip).filter(Boolean);
        }
        if (curIdx > p4Idx) {
          const end = Math.min(curIdx, track.length - 1, p8Idx + 1);
          const slice = track.slice(p4Idx, end + 1);
          downHand = slice.map((f) => f.grip).filter(Boolean);
          downClub = slice.map((f) => f.tip).filter(Boolean);
        }
      } else if (s.arcs) {
        if (curIdx > p1Idx && s.arcs.backswingClub?.length) {
          const frac = Math.min(1, (curIdx - p1Idx) / Math.max(1, p4Idx - p1Idx));
          const nH = Math.max(2, Math.round(s.arcs.backswingHand.length * frac));
          const nC = Math.max(2, Math.round(s.arcs.backswingClub.length * frac));
          backHand = s.arcs.backswingHand.slice(0, nH);
          backClub = s.arcs.backswingClub.slice(0, nC);
        }
        if (curIdx > p4Idx && s.arcs.downswingClub?.length) {
          const frac = Math.min(1, (curIdx - p4Idx) / Math.max(1, p8Idx + 1 - p4Idx));
          const nH = Math.max(2, Math.round(s.arcs.downswingHand.length * frac));
          const nC = Math.max(2, Math.round(s.arcs.downswingClub.length * frac));
          downHand = s.arcs.downswingHand.slice(0, nH);
          downClub = s.arcs.downswingClub.slice(0, nC);
        }
      } else {
        const seq = POSITIONS.map((c) => positions[c]).filter(Boolean);
        if (curIdx > p1Idx) {
          const bPts = seq.filter((pi) => pi.frameIndex >= p1Idx && pi.frameIndex <= Math.min(curIdx, p4Idx));
          backHand = bPts.map((pi) => pi.landmarks?.grip).filter(Boolean);
          backClub = bPts.map((pi) => pi.landmarks?.clubTip).filter(Boolean);
        }
        if (curIdx > p4Idx) {
          const dPts = seq.filter((pi) => pi.frameIndex >= p4Idx && pi.frameIndex <= Math.min(curIdx, p8Idx));
          downHand = dPts.map((pi) => pi.landmarks?.grip).filter(Boolean);
          downClub = dPts.map((pi) => pi.landmarks?.clubTip).filter(Boolean);
        }
      }

      if (backHand?.length >= 2) parts.push(svgPoly(backHand, "rgba(245,245,245,0.45)", 1.8 * u, u, { shadow: false, layer: "paths" }));
      if (backClub?.length >= 2) parts.push(svgPoly(backClub, C_BACK, 3.5 * u, u, { arrow: true, layer: "paths" }));
      if (downHand?.length >= 2) parts.push(svgPoly(downHand, "rgba(245,245,245,0.45)", 1.8 * u, u, { shadow: false, layer: "paths" }));
      if (downClub?.length >= 2) parts.push(svgPoly(downClub, C_DOWN, 3.7 * u, u, { arrow: true, layer: "paths" }));
    }

    // Layer: club
    if (L.club) {
      if (lm.grip && lm.clubTip) {
        parts.push(svgLine(lm.grip[0], lm.grip[1], lm.clubTip[0], lm.clubTip[1], C_WHITE, 3.0 * u, { layer: "club" }));
        parts.push(svgDot(lm.grip, 3.6 * u, C_WHITE, u, "club"));
        parts.push(svgDot(lm.clubTip, 4.4 * u, C_DOWN, u, "club"));
      }
      if (lm.hipMid) {
        parts.push(svgDot(lm.hipMid, 3.2 * u, C_WHITE, u, "club"));
      }
      if (curIdx <= p7Idx && ref.ball) {
        parts.push(`<circle cx="${ref.ball[0].toFixed(1)}" cy="${ref.ball[1].toFixed(1)}" r="${(8 * u).toFixed(1)}" fill="none" stroke="rgba(245,245,245,0.82)" stroke-width="${(2.0 * u).toFixed(2)}" data-layer="club" />`);
      }
    }
  }

  svgEl.innerHTML = parts.join("");
}

function renderLiveVideoSvg() {
  const s = currentSwing();
  if (!s || viewMode() !== "video") {
    els.liveSvg.innerHTML = "";
    return;
  }
  renderSwingOverlaySvg(els.liveSvg, s, state.selectedPos, true, els.swingVideo.currentTime || 0);
}

// ============================================================ Bottom: P-strip & filmstrip

function renderBottom() {
  const showViewer = state.module === "analyze" || state.module === "compare";
  els.bottomBar.classList.toggle("hidden", !showViewer || !state.swings.length);
  if (!showViewer) return;
  const s = currentSwing();

  els.pStrip.innerHTML = s
    ? POSITIONS.map((code) => {
        const p = s.positions[code];
        return `<button class="p-btn ${code === state.selectedPos ? "active" : ""}" data-pos="${code}" data-tip="${esc(
          `<strong>${code} · ${p.name}</strong><br><span class='muted'>${p.callout}</span><br>${p.grade} · ${Math.round(p.score)}`
        )}">
          <span class="dot ${p.status}"></span><span class="code">${code}</span><span class="nm">${esc(p.name)}</span>
        </button>`;
      }).join("")
    : "";
  els.pStrip.querySelectorAll(".p-btn").forEach((b) => (b.onclick = () => selectPosition(b.dataset.pos)));

  const vis = visibleSwings();
  els.filmstrip.innerHTML = vis
    .map((sw) => {
      const isRef = state.referenceByView[sw.cameraView] === sw.id;
      return `<div class="film ${sw.id === state.selectedSwingId ? "active" : ""}" data-swing="${sw.id}"
          style="background-image:url('${esc(rawThumb(sw))}');--ar:${aspectOf(sw)}"
          data-tip="${esc(`<strong>${esc(sw.title)}</strong><br><span class='muted'>${sw.cameraView} · tempo ${sw.tempo.ratio}:1</span><br>Score ${Math.round(sw.overallScore)} (${sw.overallGrade})`)}">
          ${isRef ? `<svg class="ref-star"><use href="#i-star" /></svg>` : ""}
          <span class="film-tag">${Math.round(sw.overallScore)}</span>
        </div>`;
    })
    .join("");
  els.filmstrip.querySelectorAll(".film").forEach((f) => {
    f.onclick = () => {
      state.selectedSwingId = f.dataset.swing;
      hideTip();
      renderAll();
    };
  });
  els.filmstrip.querySelector(".film.active")?.scrollIntoView({ block: "nearest", inline: "nearest" });
}

function selectPosition(code) {
  state.selectedPos = code;
  const s = currentSwing();
  if (s && viewMode() === "video") {
    els.swingVideo.pause();
    setPlayIcon(false);
    els.swingVideo.currentTime = s.positions[code].timestamp;
    updateVideoScrubberUI();
    renderLiveVideoSvg();
  }
  renderStage();
  renderBottom();
}

// ============================================================ Right panel

function renderInspector() {
  if (state.module === "report") return renderSessionPanel();
  const s = currentSwing();
  if (!s) {
    els.rightPanel.innerHTML = `<div class="insp-head"><div class="insp-meta">No swing selected.</div></div>`;
    return;
  }
  const isRef = state.referenceByView[s.cameraView] === s.id;
  const sess = s.sessionId ? sessionById(s.sessionId) : null;
  const metaBits = [VIEW_LABEL[s.cameraView] || s.cameraView, s.handedness === "LH" ? "Left-handed" : "Right-handed", `${s.fps} fps`];
  if (sess) metaBits.push(esc(sess.name));

  const cats = [
    ["setup", "Setup"],
    ["backswing", "Backswing"],
    ["transition", "Transition"],
    ["impactFinish", "Impact & finish"],
    ["tempo", `Tempo ${s.tempo.ratio}:1`],
  ]
    .map(([k, lbl]) => {
      const v = Math.round(s.categories[k] || 0);
      return `<div class="cat-row"><span class="lbl">${lbl}</span><span class="val">${v}</span><div class="meter"><div style="width:${v}%"></div></div></div>`;
    })
    .join("");

  const compareHtml = state.module === "compare" ? compareSection(s) : "";

  const refHtml = s.referenceComparison
    ? `<details class="insp-section" open>
        <summary>${icon("chevron")}Against your reference<span class="aside">${Math.round(s.referenceComparison.similarityScore)}% match</span></summary>
        <div class="insp-body">
          ${s.referenceComparison.deltas
            .slice(0, 5)
            .map(
              (d) => `<div class="delta-row"><span>${esc(d.label)}</span><span class="v">${d.current}${d.unit} vs ${d.reference}${d.unit}</span></div>`
            )
            .join("")}
        </div>
      </details>`
    : "";

  const measHtml = (s.metrics || [])
    .map((m) => {
      const sd = m.tourSd || Math.max(0.5, (m.idealMax - m.idealMin) / 3.29);
      const mean = m.tourMean ?? (m.idealMin + m.idealMax) / 2;
      const zRaw = (m.value - mean) / sd;
      const pos = (z) => Math.max(2, Math.min(98, 50 + (z / 4) * 50));
      const wl = pos(-1.645);
      const wr = pos(1.645);
      const out = m.inTourWindow === false || (m.inTourWindow === undefined && (m.value < m.idealMin || m.value > m.idealMax));
      return `<div class="meas ${state.openMetricId === m.id ? "open" : ""}" data-metric="${m.id}" data-pos="${m.position}">
          <div class="meas-top"><span class="dot ${m.status}"></span><span class="lbl">${esc(m.label)}</span><span class="pos">${m.position}</span><span class="val">${fmtVal(m.value, m.unit)}</span></div>
          <div class="track" data-tip="${esc(`${esc(m.label)}: <strong>${fmtVal(m.value, m.unit)}</strong><br><span class='muted'>Tour window ${esc(m.tourRange)}${m.z !== undefined ? ` · z ${m.z >= 0 ? "+" : ""}${m.z}` : ""}</span>`)}">
            <div class="rail"></div>
            <div class="window" style="left:${wl}%;width:${wr - wl}%"></div>
            <div class="mean" style="left:50%"></div>
            <div class="tick ${out ? "out" : ""}" style="left:${pos(zRaw)}%"></div>
          </div>
          <div class="meas-foot"><span>Tour ${esc(m.tourRange)}</span><span>${Math.round(m.score)}</span></div>
          <div class="meas-insight">${esc(m.insight)}</div>
        </div>`;
    })
    .join("");

  const coachHtml = (s.faults || [])
    .map(
      (f) => `<div class="coach">
        <div class="coach-title"><span class="dot ${f.severity === "positive" ? "good" : f.severity === "primary" ? "critical" : "warning"}"></span><span>${esc(f.title)}</span></div>
        <p>${esc(f.diagnosis)}</p>
        <p class="drill">${esc(f.drill)}</p>
        <div class="jumps">${(f.positions || []).map((p) => `<button class="chip-btn" data-pos="${p}">${p}</button>`).join("")}</div>
      </div>`
    )
    .join("");

  const L = activeLayersForSwing(s);
  const legendItems = LAYER_DEFS.map((d) => {
    const isOn = L[d.id];
    const desc = s.cameraView === "FO" ? d.fo : d.dtl;
    return `<div class="legend-item clickable ${isOn ? "on" : "off"}" data-toggle-layer="${d.id}">
      <span class="key" style="background:${d.color}"></span>
      <span>${esc(desc)}</span>
      <span class="state-pill">${isOn ? "On" : "Off"}</span>
    </div>`;
  }).join("");

  els.rightPanel.innerHTML = `
    ${compareHtml}
    <div class="insp-head">
      <div class="insp-title-row"><div class="insp-title">${esc(s.title)}</div></div>
      <div class="insp-meta">${metaBits.join(" · ")}</div>
      <div class="score-block">
        <div class="hero-num">${Math.round(s.overallScore)}</div>
        <div class="hero-side"><div class="hero-grade">${s.overallGrade}</div><div class="hero-caption">vs Tour standard</div></div>
      </div>
      <div class="cat-rows">${cats}</div>
      <div class="insp-actions">
        <button class="icon-btn ${isRef ? "on" : ""}" id="btnPinRef" title="${isRef ? "Unpin reference swing" : `Set as ${s.cameraView} reference swing`}">${icon("star")}</button>
        <button class="icon-btn" id="btnSwitchView" title="Re-analyze as ${s.cameraView === "DTL" ? "face-on" : "down the line"}">${icon("swap")}</button>
        <button class="icon-btn" id="btnRenameSwing" title="Rename">${icon("pencil")}</button>
        <button class="icon-btn danger" id="btnDeleteSwing" title="Delete swing">${icon("trash")}</button>
      </div>
    </div>
    ${refHtml}
    <details class="insp-section" open>
      <summary>${icon("chevron")}Measurements<span class="aside">${(s.metrics || []).filter((m) => m.inTourWindow).length}/${(s.metrics || []).length} in Tour window</span></summary>
      <div class="insp-body">${measHtml}</div>
    </details>
    <details class="insp-section" open>
      <summary>${icon("chevron")}Coaching<span class="aside">${(s.faults || []).length}</span></summary>
      <div class="insp-body">${coachHtml}</div>
    </details>
    <details class="insp-section" open>
      <summary>${icon("chevron")}Overlay key</summary>
      <div class="insp-body legend">
        <div class="legend-item clickable ${state.focusMode && state.showMarkup ? "on" : "off"}" id="btnInspFocus" style="border-bottom:1px solid var(--hairline);padding-bottom:7px;margin-bottom:2px">
          <span class="key" style="background:var(--accent)"></span>
          <span>★ Focus mode${state.focusMode && L.focusLabel ? ` · ${esc(L.focusLabel)}` : ""}</span>
          <span class="state-pill">${state.focusMode && state.showMarkup ? "On" : "Off"}</span>
        </div>
        ${legendItems}
      </div>
    </details>
  `;

  $("btnInspFocus")?.addEventListener("click", () => {
    state.focusMode = !state.focusMode;
    if (state.focusMode) state.showMarkup = true;
    renderStage();
    renderInspector();
  });
  els.rightPanel.querySelectorAll("[data-toggle-layer]").forEach((el) => {
    el.addEventListener("click", () => {
      const id = el.dataset.toggleLayer;
      state.layers[id] = !state.layers[id];
      state.focusMode = false;
      state.showMarkup = true;
      renderStage();
      renderInspector();
    });
  });

  els.rightPanel.querySelectorAll(".meas").forEach((el) => {
    el.onclick = () => {
      state.openMetricId = state.openMetricId === el.dataset.metric ? null : el.dataset.metric;
      if (state.module !== "library") selectPosition(el.dataset.pos);
      renderInspector();
    };
  });
  els.rightPanel.querySelectorAll(".chip-btn[data-pos]").forEach((b) => (b.onclick = () => selectPosition(b.dataset.pos)));
  els.rightPanel.querySelectorAll("[data-compare]").forEach((b) => {
    b.onclick = () => {
      state.compareSwingId = b.dataset.compare;
      renderStage();
      renderInspector();
    };
  });
  $("compareMine")?.addEventListener("change", (e) => {
    if (!e.target.value) return;
    state.compareSwingId = e.target.value;
    renderStage();
    renderInspector();
  });

  $("btnPinRef").onclick = async () => {
    const res = await fetch("/api/swings/set-reference", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ view: s.cameraView, swingId: isRef ? null : s.id }),
    });
    applyServerPayload(await res.json(), s.id);
    toast(isRef ? "Reference swing cleared" : `${esc(s.title)} is now your ${s.cameraView} reference`);
  };
  $("btnSwitchView").onclick = async () => {
    const next = s.cameraView === "DTL" ? "FO" : "DTL";
    toast(`Re-analyzing as ${VIEW_LABEL[next].toLowerCase()}…`, { spinner: true, sticky: true });
    try {
      const res = await fetch(`/api/swings/${s.id}/reanalyze`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ view: next }),
      });
      applyServerPayload(await res.json(), s.id);
      toast("Re-analysis complete");
    } catch (e) {
      toast("Re-analysis failed");
    }
  };
  $("btnRenameSwing").onclick = async () => {
    const next = prompt("Rename swing", s.title);
    if (!next || next.trim() === s.title) return;
    const res = await fetch(`/api/swings/${s.id}/reanalyze`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ title: next.trim() }),
    });
    applyServerPayload(await res.json(), s.id);
  };
  $("btnDeleteSwing").onclick = async () => {
    if (!confirm(`Delete "${s.title}"? This removes the clip and its analysis.`)) return;
    const res = await fetch(`/api/swings/${s.id}`, { method: "DELETE" });
    applyServerPayload(await res.json());
  };
}

function compareSection(s) {
  const target = resolveCompareTarget(s);
  const comps = [...(state.tourComps || [])].sort((a, b) => (b.cameraView === s.cameraView) - (a.cameraView === s.cameraView));
  const peers = state.swings.filter((x) => x.id !== s.id);
  const live = computeLiveComparison(s, target);
  let matchHtml = "";
  if (live && live.viewMismatch) {
    matchHtml = `<p class="note">This comparison is ${VIEW_LABEL[live.compView].toLowerCase()} — pick a ${VIEW_LABEL[s.cameraView].toLowerCase()} swing for measurement-by-measurement differences.</p>`;
  } else if (live) {
    matchHtml = `<div class="match-line"><span class="big">${Math.round(live.similarityScore)}%</span><span class="note">match · ${live.deltas.length} measurements</span></div>
      ${
        live.tempoCurrent && live.tempoComp
          ? `<div class="delta-row"><span>Tempo</span><span class="v">${live.tempoCurrent}:1 vs ${live.tempoComp}:1</span></div>`
          : ""
      }
      ${live.deltas
        .slice(0, 6)
        .map(
          (d) =>
            `<div class="delta-row"><span>${esc(d.label)}</span><span class="v">${d.current}${d.unit} vs ${d.reference}${d.unit}</span></div>`
        )
        .join("")}
      ${target.isTourComp ? `<p class="note" style="margin-top:8px">Tour clips are often broadcast footage; readings that are physically implausible are left out.</p>` : ""}`;
  }
  return `<details class="insp-section" open>
      <summary>${icon("chevron")}Compare with</summary>
      <div class="insp-body">
        ${
          comps.length
            ? `<div class="comp-list">${comps
                .map(
                  (c) => `<div class="comp-row ${c.id === target.id ? "active" : ""}" data-compare="${c.id}">
                    ${icon("target", "sm")}<span class="nm">${esc(c.player)}</span>
                    <span class="tag ${c.cameraView === s.cameraView ? "match" : ""}">${esc(c.club)} · ${c.cameraView}</span></div>`
                )
                .join("")}</div>`
            : ""
        }
        <select class="select" id="compareMine" style="width:100%;margin-bottom:12px">
          <option value="">Your swings…</option>
          ${peers
            .map(
              (p) =>
                `<option value="${p.id}" ${p.id === target.id ? "selected" : ""}>${esc(p.title)} · ${p.cameraView} · ${Math.round(p.overallScore)}${
                  state.referenceByView[p.cameraView] === p.id ? " ★" : ""
                }</option>`
            )
            .join("")}
        </select>
        ${matchHtml}
      </div>
    </details>`;
}

function computeLiveComparison(swing, comp) {
  if (!swing || !comp || swing.id === comp.id) return null;
  if (swing.cameraView !== comp.cameraView) return { viewMismatch: true, compView: comp.cameraView, deltas: [] };
  const compById = Object.fromEntries((comp.metrics || []).map((m) => [m.id, m]));
  const deltas = [];
  let sumSim = 0;
  for (const m of swing.metrics || []) {
    const cm = compById[m.id];
    if (!cm || m.plausible === false || cm.plausible === false) continue;
    const diff = Number((m.value - cm.value).toFixed(1));
    const sd = m.tourSd || Math.max(0.5, (m.idealMax - m.idealMin) / 3.29);
    const z = Math.abs(diff) / sd;
    const sim = 100 * Math.exp(-(z * z) / 8);
    sumSim += sim;
    deltas.push({ label: m.label, unit: m.unit, current: m.value, reference: cm.value, delta: diff, absNorm: z });
  }
  deltas.sort((a, b) => b.absNorm - a.absNorm);
  const tempoM = (comp.metrics || []).find((m) => m.id === "tempo");
  return {
    viewMismatch: false,
    similarityScore: deltas.length ? sumSim / deltas.length : 0,
    tempoCurrent: swing.tempo?.ratio,
    tempoComp: tempoM && tempoM.plausible !== false ? comp.tempo?.ratio : null,
    deltas,
  };
}

// ============================================================ Session report

async function renderReportView() {
  const sess = sessionById(state.collection);
  if (!sess) {
    els.reportView.innerHTML = "";
    showEmpty("No session yet", "Import two or more clips from a practice session to get a coaching report with strengths, focus areas and a practice plan.", true);
    return;
  }
  const key = `${sess.id}:${state.libraryVersion}`;
  let rep = state.reportCache[sess.id];
  if (!rep || rep.key !== key) {
    if (!rep) els.reportView.innerHTML = `<div class="report"><p class="r-sub">Building report…</p></div>`;
    try {
      const data = await (await fetch(`/api/sessions/${sess.id}/report`)).json();
      rep = state.reportCache[sess.id] = { key, data };
    } catch (e) {
      els.reportView.innerHTML = `<div class="report"><p class="r-sub">Could not build the report.</p></div>`;
      return;
    }
  }
  if (state.module !== "report" || state.collection !== sess.id) return;
  els.reportView.innerHTML = reportHtml(rep.data, sess);
  wireReport(rep.data);
  drawReportCharts();
}

function reportHtml(r, sess) {
  const o = r.overview;
  const refIndex = Object.fromEntries((r.references || []).map((ref, i) => [ref.id, i + 1]));
  const cite = (ids) =>
    (ids || [])
      .filter((id) => refIndex[id])
      .map((id) => `<a class="cite" data-ref="${id}" href="#ref-${id}">${refIndex[id]}</a>`)
      .join("");
  const busy = sess.status !== "complete";
  const views = Object.entries(r.viewCounts || {})
    .filter(([, n]) => n)
    .map(([v, n]) => `${n} ${v === "DTL" ? "down the line" : "face-on"}`)
    .join(" · ");

  const shots = `<table class="shot-table">
      <thead><tr><th></th><th>Shot</th><th>View</th><th>Score</th><th>Tempo</th><th>Furthest from Tour</th></tr></thead>
      <tbody>${(r.shots || [])
        .map((sh) => {
          const sw = state.swings.find((x) => x.id === sh.swingId);
          return `<tr class="${sh.excluded ? "excluded" : ""}" data-swing="${sh.swingId}">
            <td><div class="th" style="background-image:url('${esc(sw ? rawThumb(sw) : sh.thumbnailUrl)}')"></div></td>
            <td>${sh.shot}</td>
            <td class="muted">${sh.view}</td>
            <td>${sh.excluded ? "–" : `${Math.round(sh.score)} <span class="muted">${sh.grade}</span>`}</td>
            <td>${sh.tempo}:1</td>
            <td class="muted">${sh.excluded ? esc(sh.excludeReason) : sh.biggestMiss ? `${esc(sh.biggestMiss.name)} (z ${sh.biggestMiss.z > 0 ? "+" : ""}${sh.biggestMiss.z})` : "All inside the Tour window"}</td>
          </tr>`;
        })
        .join("")}</tbody></table>`;

  if (!r.includedCount) {
    const excludedNote = !busy && (r.shots || []).length
      ? `<p class="h2-sub">All ${r.shots.length} swings were left out due to tracking or timing checks. Click any swing below to inspect or re-analyze it.</p>
         <h2>Swing by swing <span class="count">${r.shotCount}</span></h2>${shots}`
      : "";
    return `<div class="report"><h1>${esc(r.name)}</h1><p class="r-sub">${fmtDate(r.createdAt)}${r.shotCount ? ` · ${r.shotCount} swings` : ""}</p>
      <p class="headline">${busy ? "Swings are still being analyzed — the report fills in as they finish." : esc(o.headline)}</p>${excludedNote}</div>`;
  }

  const trend = o.trend || {};
  const trendNote =
    trend.label === "improved"
      ? `Up ${trend.delta} late vs early`
      : trend.label === "faded"
      ? `Down ${Math.abs(trend.delta)} late vs early`
      : trend.label === "steady"
      ? "Steady through the session"
      : "Needs 6+ swings";
  const tiles = `
    <div class="tiles">
      <div class="tile"><div class="t-lbl">Consistency</div><div class="t-val">${o.consistency !== null ? Math.round(o.consistency) : "–"}</div><div class="t-note">swing-to-swing spread vs Tour</div></div>
      <div class="tile"><div class="t-lbl">In the Tour window</div><div class="t-val">${Math.round((o.tourWindowRate || 0) * 100)}%</div><div class="t-note">of all measurements</div></div>
      <div class="tile"><div class="t-lbl">Tempo</div><div class="t-val">${o.tempo ? `${o.tempo.mean}:1` : "–"}</div><div class="t-note">${o.tempo ? `± ${o.tempo.sd} · Tour 3:1` : ""}</div></div>
      <div class="tile"><div class="t-lbl">Trend</div><div class="t-val">${trend.label === "n/a" ? "–" : trend.label[0].toUpperCase() + trend.label.slice(1)}</div><div class="t-note">${trendNote}</div></div>
    </div>`;

  const best = (o.bestShots || [])
    .map((b) => {
      const sw = state.swings.find((x) => x.id === b.swingId);
      return `<div class="best-shot" data-swing="${b.swingId}">
        <div class="img" style="background-image:url('${esc(sw ? rawThumb(sw) : b.thumbnailUrl)}')"></div>
        <div class="cap"><span>Shot ${b.shot} · ${b.view}</span><strong>${Math.round(b.score)} ${b.grade}</strong></div>
      </div>`;
    })
    .join("");

  const strengths = (r.strengths || [])
    .map(
      (st) => `<div class="card">
        <div class="card-kicker"><span class="good">${icon("check")}</span>${esc(st.name)} · ${st.view === "DTL" ? "down the line" : "face-on"}</div>
        <h3>${esc(st.headline)}</h3>
        <p class="stat-line">${esc(st.detail)}</p>
        ${st.why ? `<p>${esc(st.why)}${cite(st.refs)}</p>` : ""}
      </div>`
    )
    .join("");

  const priorities = (r.priorities || [])
    .map(
      (p) => `<div class="card priority">
        <div class="rank">${p.rank}</div>
        <div>
          <div class="card-kicker"><span class="warn">${icon("flag")}</span>${esc(p.name)} · ${p.view === "DTL" ? "down the line" : "face-on"} · ${
        p.kind === "systematic" ? "consistent pattern" : p.kind === "inconsistent" ? "not repeating yet" : "tendency"
      }</div>
          <h3>${esc(p.fault)}</h3>
          <p class="stat-line">${esc(p.diagnosis)}</p>
          <div class="grid2">
            <div><div class="blk-lbl">Why it matters</div><div class="blk" style="color:var(--text-2)">${esc(p.why)}${cite(p.refs)}</div></div>
            <div><div class="blk-lbl">Drill</div><div class="blk">${esc(p.drill)}</div></div>
            <div><div class="blk-lbl">Swing thought</div><div class="blk cue">${esc(p.cue)}${cite(["wulf_external_focus"])}</div></div>
            <div><div class="blk-lbl">Target next session</div><div class="blk">${esc(p.target)}</div></div>
          </div>
        </div>
      </div>`
    )
    .join("");

  const watch = (r.watchList || []).length
    ? `<h2>Also worth watching</h2><div class="watch">${r.watchList
        .map((w) => `<div class="watch-row"><strong>${esc(w.fault)}</strong><span>${esc(w.note)}</span></div>`)
        .join("")}</div>`
    : "";

  const variance = (r.views || [])
    .map(
      (vb) => `<div class="viz-block">
        <div class="viz-head"><span class="t">${vb.view === "DTL" ? "Down the line" : "Face-on"}</span><span class="s">${vb.count} swings</span></div>
        <div class="viz-key">
          <span><i class="k-band"></i>Tour window (middle 90% of Tour players)</span>
          <span><i class="k-dot"></i>Swing</span>
          <span><i class="k-out"></i>Outside window</span>
          <span><i class="k-mean"></i>Session average (± 95% CI with 4+ swings)</span>
          <span><i class="k-ex"></i>Left out (tracking or outlier)</span>
        </div>
        <div class="variance-host" data-view="${vb.view}"></div>
      </div>`
    )
    .join("");

  const plan = (r.practicePlan || [])
    .map(
      (st) => `<div class="plan-step"><div class="balls"><strong>${st.balls}</strong>balls</div>
        <div><div class="ttl">${esc(st.title)}</div><div class="dsc">${esc(st.detail)}${cite(st.refs)}</div></div></div>`
    )
    .join("");

  const basis = r.method?.normBasis || {};
  const basisText = Object.entries(basis)
    .map(([k, n]) => `${n} ${k}`)
    .join(" · ");

  return `<div class="report" id="reportDoc">
    <h1>${esc(r.name)}</h1>
    <div class="r-sub">${fmtDate(r.createdAt)} · ${r.shotCount} swings${views ? ` · ${views}` : ""}${
    r.shotCount !== r.includedCount ? ` · ${r.shotCount - r.includedCount} left out` : ""
  }${busy ? " · still analyzing" : ""}</div>
    <p class="headline">${esc(o.headline)}</p>
    <div class="report-actions no-export">
      <button class="btn" id="btnExportReport">${icon("download")}Export report</button>
      <button class="btn ghost" id="btnRenameSession">${icon("pencil")}Rename</button>
    </div>

    <div class="r-hero">
      <div class="r-score"><div class="num">${Math.round(o.score)}<span class="grade">${o.grade}</span></div><div class="lbl">Session score</div></div>
      ${tiles}
    </div>

    ${best ? `<div class="best-shots">${best}</div>` : ""}
    ${(r.highlights || []).length ? `<ul class="highlights">${r.highlights.map((h) => `<li>${icon("check")}<span>${esc(h)}</span></li>`).join("")}</ul>` : ""}

    <h2>What's working</h2>
    <p class="h2-sub">Start here — these are the positions to keep.${cite(["good_trial_feedback"])}</p>
    <div class="cards two">${strengths}</div>

    ${
      priorities
        ? `<h2>Focus for next session</h2><p class="h2-sub">One or two changes at a time, ranked by how much each costs your ball-striking.</p><div class="cards">${priorities}</div>`
        : ""
    }
    ${watch}

    <h2>Variance from the Tour standard</h2>
    <p class="h2-sub">Every measurement from every swing, placed against the Tour norm. The shaded band is the Tour window; the further a dot sits from the center line, the further that swing was from a typical Tour player.</p>
    ${variance}

    ${(o.trend?.series || []).length >= 3 ? `<h2>Score by swing</h2><div class="viz-block"><div class="trend-wrap" id="trendHost"></div></div>` : ""}

    <h2>Swing by swing <span class="count">${r.shotCount}</span></h2>
    ${shots}

    <h2>Practice plan</h2>
    <p class="h2-sub">About 55 balls, built on what motor-learning research says makes practice stick.</p>
    <div class="plan">${plan}</div>

    <h2>How this is scored</h2>
    <ul class="method">${(r.method?.points || []).map((p) => `<li>${esc(p)}</li>`).join("")}${
    basisText ? `<li>Norm basis for this session's measurements: ${esc(basisText)}.</li>` : ""
  }</ul>

    <h2>References</h2>
    <ol class="refs">${(r.references || [])
      .map(
        (ref) =>
          `<li id="ref-${ref.id}"><strong>${esc(ref.label)}.</strong> ${esc(ref.finding)} <a href="${esc(ref.url)}" target="_blank" rel="noopener">${esc(
            ref.url.replace(/^https?:\/\//, "").split("/")[0]
          )}</a></li>`
      )
      .join("")}</ol>
  </div>`;
}

function wireReport(r) {
  els.reportView.querySelectorAll("[data-swing]").forEach((el) => {
    el.onclick = () => {
      state.selectedSwingId = el.dataset.swing;
      setModule("analyze");
    };
  });
  els.reportView.querySelectorAll(".cite").forEach((a) => {
    a.onclick = (e) => {
      e.preventDefault();
      $(`ref-${a.dataset.ref}`)?.scrollIntoView({ behavior: "smooth", block: "center" });
    };
  });
  $("btnExportReport")?.addEventListener("click", () => exportReport(r));
  $("btnRenameSession")?.addEventListener("click", () => renameSession(state.collection));
}

// ---------------- Report charts (variance strip plot + score trend)

const CHART = {
  surface: "#1a1a1a",
  band: "#232323",
  bandCore: "#2b2b2b",
  axis: "#474747",
  dot: "#ececec",
  out: "#fbb315",
  mean: "#338ced",
  excluded: "#6a6a6a",
};

function drawReportCharts() {
  const entry = state.reportCache[state.collection];
  if (!entry) return;
  const r = entry.data;
  document.querySelectorAll(".variance-host").forEach((host) => {
    const vb = (r.views || []).find((v) => v.view === host.dataset.view);
    if (vb) host.innerHTML = varianceSvg(vb, host.clientWidth || 820);
  });
  const th = $("trendHost");
  if (th) th.innerHTML = trendSvg(r.overview.trend.series, th.clientWidth || 820);
  wireChartTips();
}

function varianceSvg(vb, W) {
  const rows = vb.metrics.filter((m) => m.n > 0 || (m.values || []).length);
  const labelW = Math.min(210, W * 0.26);
  const rightW = 128;
  const x0 = labelW;
  const x1 = W - rightW;
  const rowH = 32;
  const top = 4;
  const H = top + rows.length * rowH + 30;
  const ZMAX = 4;
  const xz = (z) => x0 + ((Math.max(-ZMAX, Math.min(ZMAX, z)) + ZMAX) / (2 * ZMAX)) * (x1 - x0);
  const parts = [];

  // Shared Tour window band across all rows
  const bandTop = top;
  const bandH = rows.length * rowH;
  parts.push(`<rect x="${xz(-1.645)}" y="${bandTop}" width="${xz(1.645) - xz(-1.645)}" height="${bandH}" fill="${CHART.band}" rx="3" />`);
  parts.push(`<rect x="${xz(-1)}" y="${bandTop}" width="${xz(1) - xz(-1)}" height="${bandH}" fill="${CHART.bandCore}" />`);
  parts.push(`<line x1="${xz(0)}" y1="${bandTop}" x2="${xz(0)}" y2="${bandTop + bandH}" stroke="${CHART.axis}" stroke-width="1" />`);

  rows.forEach((m, i) => {
    const y = top + i * rowH + rowH / 2;
    if (i > 0) parts.push(`<line x1="0" y1="${top + i * rowH}" x2="${W}" y2="${top + i * rowH}" stroke="#222" stroke-width="1" />`);
    parts.push(`<text class="lbl" x="0" y="${y + 4}">${esc(m.name)}</text>`);
    parts.push(
      `<text x="${W}" y="${y + 4}" text-anchor="end">${m.n ? `avg ${fmtVal(m.mean, m.unit)} · ${m.hits}/${m.n} in` : "no valid readings"}</text>`
    );
    const sd = m.tourSd;
    const zOf = (v) => (v - m.tourMean) / sd;

    if (m.n >= 4 && m.ciLow !== null && m.ciLow !== undefined) {
      const a = xz(zOf(m.ciLow));
      const b = xz(zOf(m.ciHigh));
      parts.push(`<line x1="${a}" y1="${y + 11}" x2="${b}" y2="${y + 11}" stroke="${CHART.mean}" stroke-width="2" stroke-linecap="round" />`);
    }
    if (m.n) {
      const mx = xz(zOf(m.mean));
      parts.push(`<line x1="${mx}" y1="${y - 10}" x2="${mx}" y2="${y + 11}" stroke="${CHART.mean}" stroke-width="2" stroke-linecap="round" />`);
    }

    (m.values || []).forEach((v, j) => {
      const zr = zOf(v.value);
      const cx = xz(zr);
      const cy = y + ((j % 3) - 1) * 4;
      const tip = `<strong>Shot ${v.shot}</strong> · ${esc(m.name)}<br>${fmtVal(v.value, m.unit)} <span class='muted'>(Tour ${windowText(m.tourLo, m.tourHi, m.unit)})</span><br>${
        v.excluded ? `<span class='muted'>Left out: ${v.reason === "outlier" ? "statistical outlier" : "tracking failure"}</span>` : `z ${zr >= 0 ? "+" : ""}${zr.toFixed(1)} · score ${Math.round(v.score)}`
      }`;
      if (v.excluded) {
        parts.push(`<circle cx="${cx}" cy="${cy}" r="3.5" fill="none" stroke="${CHART.excluded}" stroke-width="1.5" />`);
      } else {
        parts.push(`<circle cx="${cx}" cy="${cy}" r="4" fill="${v.inWindow ? CHART.dot : CHART.out}" stroke="${CHART.surface}" stroke-width="2" />`);
      }
      parts.push(`<circle class="hit" cx="${cx}" cy="${cy}" r="9" fill="transparent" data-ctip="${esc(tip)}" />`);
    });
  });

  const ay = top + bandH + 16;
  parts.push(`<text x="${x0}" y="${ay}">Lower</text>`);
  parts.push(`<text x="${xz(0)}" y="${ay}" text-anchor="middle">Tour mean</text>`);
  parts.push(`<text x="${x1}" y="${ay}" text-anchor="end">Higher</text>`);
  return `<svg class="variance" viewBox="0 0 ${W} ${H}" height="${H}" role="img" aria-label="Variance of each measurement from the Tour norm">${parts.join("")}</svg>`;
}

function trendSvg(series, W) {
  const H = 120;
  const padL = 30;
  const padR = 40;
  const padT = 10;
  const padB = 22;
  const scores = series.map((p) => p.score);
  const yMin = Math.max(0, Math.floor((Math.min(...scores) - 5) / 10) * 10);
  const yMax = 100;
  const xs = series.map((p) => p.shot);
  const xMin = Math.min(...xs);
  const xMax = Math.max(...xs);
  const x = (v) => padL + ((v - xMin) / Math.max(1, xMax - xMin)) * (W - padL - padR);
  const y = (v) => padT + (1 - (v - yMin) / (yMax - yMin)) * (H - padT - padB);
  const parts = [];
  for (let g = yMin; g <= yMax; g += yMax - yMin > 40 ? 20 : 10) {
    parts.push(`<line x1="${padL}" y1="${y(g)}" x2="${W - padR}" y2="${y(g)}" stroke="#262626" stroke-width="1" />`);
    parts.push(`<text x="${padL - 8}" y="${y(g) + 3.5}" text-anchor="end">${g}</text>`);
  }
  parts.push(
    `<polyline points="${series.map((p) => `${x(p.shot)},${y(p.score)}`).join(" ")}" fill="none" stroke="${CHART.mean}" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" />`
  );
  series.forEach((p) => {
    parts.push(`<circle cx="${x(p.shot)}" cy="${y(p.score)}" r="4" fill="${CHART.mean}" stroke="${CHART.surface}" stroke-width="2" />`);
    parts.push(
      `<circle class="hit" cx="${x(p.shot)}" cy="${y(p.score)}" r="10" fill="transparent" data-ctip="${esc(`<strong>Shot ${p.shot}</strong><br>Score ${Math.round(p.score)}`)}" data-swing="${p.swingId}" style="cursor:pointer" />`
    );
    parts.push(`<text x="${x(p.shot)}" y="${H - 4}" text-anchor="middle">${p.shot}</text>`);
  });
  const last = series[series.length - 1];
  parts.push(`<text x="${x(last.shot) + 10}" y="${y(last.score) + 4}" style="fill:var(--text-1)">${Math.round(last.score)}</text>`);
  return `<svg class="trend" viewBox="0 0 ${W} ${H}" role="img" aria-label="Score for each swing in shot order">${parts.join("")}</svg>`;
}

function wireChartTips() {
  els.reportView.querySelectorAll("[data-ctip]").forEach((c) => {
    c.onmouseenter = (e) => showTip(c.getAttribute("data-ctip"), e.clientX, e.clientY);
    c.onmousemove = (e) => showTip(c.getAttribute("data-ctip"), e.clientX, e.clientY);
    c.onmouseleave = hideTip;
    if (c.dataset.swing) {
      c.onclick = () => {
        hideTip();
        state.selectedSwingId = c.dataset.swing;
        setModule("analyze");
      };
    }
  });
}

// ---------------- Session panel (right side in Report)

function renderSessionPanel() {
  const sess = sessionById(state.collection);
  if (!sess) {
    els.rightPanel.innerHTML = `<div class="insp-head"><div class="insp-meta">No session selected.</div></div>`;
    return;
  }
  const total = Math.max(sess.expected || 0, sess.uploaded || 0);
  els.rightPanel.innerHTML = `
    <div class="insp-head">
      <div class="insp-title-row"><div class="insp-title">${esc(sess.name)}</div></div>
      <div class="insp-meta">${fmtDate(sess.createdAt)} · ${sess.handedness === "LH" ? "Left-handed" : "Right-handed"} · camera ${
    sess.view === "AUTO" ? "auto" : sess.view
  }</div>
      <div class="score-block">
        <div class="hero-num">${sess.score !== null && sess.score !== undefined ? Math.round(sess.score) : "–"}</div>
        <div class="hero-side"><div class="hero-grade">${sess.shotCount} swings</div><div class="hero-caption">${
    sess.status === "complete" ? "Session score" : `Analyzing ${sess.processed}/${total}`
  }</div></div>
      </div>
      <div class="insp-actions">
        <button class="icon-btn" id="btnSessRename" title="Rename session">${icon("pencil")}</button>
        <button class="icon-btn" id="btnSessExport" title="Export report">${icon("download")}</button>
        <button class="icon-btn danger" id="btnSessDelete" title="Delete session and its swings">${icon("trash")}</button>
      </div>
    </div>
    ${
      sess.failed && sess.failed.length
        ? `<details class="insp-section" open><summary>${icon("chevron")}Couldn't analyze<span class="aside">${sess.failed.length}</span></summary>
          <div class="insp-body">${sess.failed
            .map((f) => `<div class="coach"><div class="coach-title"><span class="dot critical"></span><span>Shot ${f.shot} · ${esc(f.file)}</span></div><p>${esc(f.error)}</p></div>`)
            .join("")}</div></details>`
        : ""
    }
    <details class="insp-section" open>
      <summary>${icon("chevron")}About this report</summary>
      <div class="insp-body note">Scores compare every measurement with a Tour norm. Strengths come first on purpose: feedback after good swings helps skills stick. Click any swing in the report to open it.</div>
    </details>`;
  $("btnSessRename").onclick = () => renameSession(sess.id);
  $("btnSessExport").onclick = () => {
    const entry = state.reportCache[sess.id];
    if (entry) exportReport(entry.data);
  };
  $("btnSessDelete").onclick = async () => {
    if (!confirm(`Delete "${sess.name}" and its ${sess.shotCount} swings? This can't be undone.`)) return;
    const res = await fetch(`/api/sessions/${sess.id}`, { method: "DELETE" });
    state.collection = "all";
    state.module = "library";
    applyServerPayload(await res.json());
  };
}

async function renameSession(id) {
  const sess = sessionById(id);
  if (!sess) return;
  const next = prompt("Rename session", sess.name);
  if (!next || next.trim() === sess.name) return;
  const res = await fetch(`/api/sessions/${id}/rename`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name: next.trim() }),
  });
  applyServerPayload(await res.json());
}

async function exportReport(r) {
  const doc = $("reportDoc");
  if (!doc) return;
  toast("Preparing report…", { spinner: true, sticky: true });
  try {
    const clone = doc.cloneNode(true);
    clone.querySelectorAll(".no-export").forEach((n) => n.remove());
    const toDataUrl = async (url) => {
      const blob = await (await fetch(url)).blob();
      return await new Promise((res) => {
        const fr = new FileReader();
        fr.onload = () => res(fr.result);
        fr.readAsDataURL(blob);
      });
    };
    for (const el of clone.querySelectorAll("[style*='background-image']")) {
      const m = el.getAttribute("style").match(/url\('([^']+)'\)/);
      if (m && m[1] && !m[1].startsWith("data:")) {
        try {
          el.style.backgroundImage = `url('${await toDataUrl(m[1])}')`;
        } catch (e) {
          /* keep link */
        }
      }
    }
    const css = await (await fetch("/styles.css")).text();
    const sprite = document.querySelector("svg defs")?.parentElement.outerHTML || "";
    const html = `<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>${esc(
      r.name
    )} — Grooved session report</title><style>${css}
html,body{overflow:auto;height:auto;user-select:text}.report-view{overflow:visible}</style></head><body>${sprite}<div class="report-view">${clone.outerHTML}</div></body></html>`;
    const filename = `${(r.name || "session").replace(/[^\w\- ]+/g, "").trim().replace(/\s+/g, "_")}_report.html`;
    const dataUrl = `data:text/html;base64,${btoa(unescape(encodeURIComponent(html)))}`;
    if (window.webkit?.messageHandlers?.saveFile) {
      window.webkit.messageHandlers.saveFile.postMessage({ filename, dataUrl });
    } else {
      const a = document.createElement("a");
      a.download = filename;
      a.href = URL.createObjectURL(new Blob([html], { type: "text/html" }));
      a.click();
    }
    toast("Report exported");
  } catch (e) {
    toast("Export failed");
  }
}

// ============================================================ Video controls

function setPlayIcon(playing) {
  els.btnPlayPause.innerHTML = icon(playing ? "pause" : "play");
}
function updateVideoScrubberUI() {
  const s = currentSwing();
  if (!s || !els.swingVideo.duration) return;
  const t = els.swingVideo.currentTime;
  els.videoSlider.value = Math.round((t / els.swingVideo.duration) * 1000);
  els.timeReadout.textContent = `${t.toFixed(2)}s · F${Math.round(t * (s.fps || 30))}`;
}
els.swingVideo.addEventListener("timeupdate", () => {
  updateVideoScrubberUI();
  renderLiveVideoSvg();
});
els.swingVideo.addEventListener("ended", () => setPlayIcon(false));
els.videoSlider.addEventListener("input", () => {
  if (!els.swingVideo.duration) return;
  els.swingVideo.pause();
  setPlayIcon(false);
  els.swingVideo.currentTime = (parseFloat(els.videoSlider.value) / 1000) * els.swingVideo.duration;
  updateVideoScrubberUI();
  renderLiveVideoSvg();
});
els.btnPlayPause.addEventListener("click", () => {
  if (els.swingVideo.paused) {
    els.swingVideo.playbackRate = parseFloat(els.speedSelect.value);
    els.swingVideo.play();
    setPlayIcon(true);
  } else {
    els.swingVideo.pause();
    setPlayIcon(false);
  }
});
els.speedSelect.addEventListener("change", () => (els.swingVideo.playbackRate = parseFloat(els.speedSelect.value)));
function stepVideoFrames(delta) {
  const s = currentSwing();
  if (!s) return;
  els.swingVideo.pause();
  setPlayIcon(false);
  els.swingVideo.currentTime = Math.max(0, Math.min(els.swingVideo.duration || 3.5, els.swingVideo.currentTime + delta / (s.fps || 30)));
  updateVideoScrubberUI();
  renderLiveVideoSvg();
}
els.btnStepBack.addEventListener("click", () => stepVideoFrames(-1));
els.btnStepFwd.addEventListener("click", () => stepVideoFrames(1));

// ============================================================ Telestrator drawing

function syncCanvasSize() {
  const rect = els.primaryWrap.getBoundingClientRect();
  if (rect.width > 0 && rect.height > 0) {
    const w = Math.round(rect.width);
    const h = Math.round(rect.height);
    if (els.drawCanvas.width !== w || els.drawCanvas.height !== h) {
      els.drawCanvas.width = w;
      els.drawCanvas.height = h;
    }
  }
}
function canvasNormPoint(evt) {
  const rect = els.drawCanvas.getBoundingClientRect();
  return { x: (evt.clientX - rect.left) / rect.width, y: (evt.clientY - rect.top) / rect.height };
}
els.drawCanvas.addEventListener("pointerdown", (e) => {
  if (state.drawTool === "none") return;
  const pt = canvasNormPoint(e);
  if (state.drawTool === "angle") {
    state.angleClicks.push(pt);
    if (state.angleClicks.length === 3) {
      (state.drawingsByKey[drawingKey()] ||= []).push({ type: "angle", color: state.drawColor, pts: [...state.angleClicks] });
      state.angleClicks = [];
    }
    redrawManualCanvas();
    return;
  }
  state.activeDraft = { type: state.drawTool, color: state.drawColor, p1: pt, p2: pt };
  els.drawCanvas.setPointerCapture(e.pointerId);
});
els.drawCanvas.addEventListener("pointermove", (e) => {
  if (!state.activeDraft) return;
  state.activeDraft.p2 = canvasNormPoint(e);
  redrawManualCanvas();
});
els.drawCanvas.addEventListener("pointerup", () => {
  if (!state.activeDraft) return;
  const d = state.activeDraft;
  state.activeDraft = null;
  if (Math.hypot(d.p2.x - d.p1.x, d.p2.y - d.p1.y) > 0.01) (state.drawingsByKey[drawingKey()] ||= []).push(d);
  redrawManualCanvas();
});

function drawSingleShape(ctx, w, h, sh) {
  const scale = Math.max(1, Math.min(w, h) / 420);
  ctx.save();
  ctx.strokeStyle = sh.color;
  ctx.fillStyle = sh.color;
  ctx.lineWidth = 2.5 * scale;
  ctx.lineCap = "round";
  ctx.lineJoin = "round";
  ctx.shadowColor = "rgba(0,0,0,0.45)";
  ctx.shadowBlur = 3 * scale;
  if (sh.type === "line" || sh.type === "arrow") {
    const x1 = sh.p1.x * w, y1 = sh.p1.y * h, x2 = sh.p2.x * w, y2 = sh.p2.y * h;
    ctx.beginPath();
    ctx.moveTo(x1, y1);
    ctx.lineTo(x2, y2);
    ctx.stroke();
    if (sh.type === "arrow") {
      const ang = Math.atan2(y2 - y1, x2 - x1);
      const len = 12 * scale;
      ctx.beginPath();
      ctx.moveTo(x2, y2);
      ctx.lineTo(x2 - len * Math.cos(ang - 0.45), y2 - len * Math.sin(ang - 0.45));
      ctx.lineTo(x2 - len * Math.cos(ang + 0.45), y2 - len * Math.sin(ang + 0.45));
      ctx.closePath();
      ctx.fill();
    }
  } else if (sh.type === "circle") {
    ctx.beginPath();
    ctx.arc(sh.p1.x * w, sh.p1.y * h, Math.hypot((sh.p2.x - sh.p1.x) * w, (sh.p2.y - sh.p1.y) * h), 0, Math.PI * 2);
    ctx.stroke();
  } else if (sh.type === "angle" && sh.pts.length === 3) {
    const [a, v, b] = sh.pts.map((p) => ({ x: p.x * w, y: p.y * h }));
    ctx.beginPath();
    ctx.moveTo(a.x, a.y);
    ctx.lineTo(v.x, v.y);
    ctx.lineTo(b.x, b.y);
    ctx.stroke();
    const v1x = a.x - v.x, v1y = a.y - v.y, v2x = b.x - v.x, v2y = b.y - v.y;
    const deg = ((Math.acos(Math.max(-1, Math.min(1, (v1x * v2x + v1y * v2y) / (Math.hypot(v1x, v1y) * Math.hypot(v2x, v2y) || 1)))) * 180) / Math.PI).toFixed(1);
    ctx.shadowBlur = 0;
    ctx.font = `600 ${12 * scale}px -apple-system, sans-serif`;
    const tw = ctx.measureText(`${deg}°`).width;
    ctx.fillStyle = "rgba(14,14,14,0.8)";
    ctx.fillRect(v.x + 8 * scale, v.y - 22 * scale, tw + 12 * scale, 20 * scale);
    ctx.fillStyle = "#f2f2f2";
    ctx.fillText(`${deg}°`, v.x + 14 * scale, v.y - 7.5 * scale);
  }
  ctx.restore();
}

function redrawManualCanvas() {
  syncCanvasSize();
  const ctx = els.drawCanvas.getContext("2d");
  const w = els.drawCanvas.width;
  const h = els.drawCanvas.height;
  ctx.clearRect(0, 0, w, h);
  (state.drawingsByKey[drawingKey()] || []).forEach((sh) => drawSingleShape(ctx, w, h, sh));
  if (state.activeDraft) drawSingleShape(ctx, w, h, state.activeDraft);
  state.angleClicks.forEach((pt) => {
    ctx.fillStyle = state.drawColor;
    ctx.beginPath();
    ctx.arc(pt.x * w, pt.y * h, 4, 0, Math.PI * 2);
    ctx.fill();
  });
}

function setDrawTool(tool) {
  state.drawTool = tool;
  state.angleClicks = [];
  document.querySelectorAll("[data-tool]").forEach((b) => b.classList.toggle("active", b.dataset.tool === tool));
  els.drawCanvas.classList.toggle("passthrough", tool === "none");
  els.viewerToolbar.classList.toggle("pinned", tool !== "none");
  redrawManualCanvas();
}

els.btnExportFrame.addEventListener("click", async () => {
  const s = currentSwing();
  if (!s) return;
  const w = s.width || 1080;
  const h = s.height || 1920;
  const crop = computeSmartCrop(s);
  const ew = Math.round(crop.cw);
  const eh = Math.round(crop.ch);
  const c = document.createElement("canvas");
  c.width = ew;
  c.height = eh;
  const ctx = c.getContext("2d");

  const srcEl = viewMode() === "video" ? els.swingVideo : els.freezeImg;
  const srcW = (viewMode() === "video" ? els.swingVideo.videoWidth : els.freezeImg.naturalWidth) || w;
  const srcH = (viewMode() === "video" ? els.swingVideo.videoHeight : els.freezeImg.naturalHeight) || h;
  ctx.drawImage(
    srcEl,
    (crop.cx / w) * srcW,
    (crop.cy / h) * srcH,
    (crop.cw / w) * srcW,
    (crop.ch / h) * srcH,
    0,
    0,
    ew,
    eh
  );

  if ((state.showMarkup || state.showGrid) && els.liveSvg.innerHTML.trim()) {
    try {
      const svgClone = els.liveSvg.cloneNode(true);
      svgClone.setAttribute("xmlns", "http://www.w3.org/2000/svg");
      svgClone.setAttribute("viewBox", `${crop.cx} ${crop.cy} ${crop.cw} ${crop.ch}`);
      svgClone.setAttribute("width", String(ew));
      svgClone.setAttribute("height", String(eh));
      const blob = new Blob([svgClone.outerHTML], { type: "image/svg+xml;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      await new Promise((resolve) => {
        const img = new Image();
        img.onload = () => {
          ctx.drawImage(img, 0, 0, ew, eh);
          URL.revokeObjectURL(url);
          resolve();
        };
        img.onerror = () => {
          URL.revokeObjectURL(url);
          resolve();
        };
        img.src = url;
      });
    } catch (e) {
      console.warn("SVG export composite failed", e);
    }
  }

  (state.drawingsByKey[drawingKey()] || []).forEach((sh) => drawSingleShape(ctx, ew, eh, sh));
  // Discreet caption, bottom-left
  const p = s.positions[state.selectedPos];
  const fs = Math.round(Math.min(ew, eh) / 34);
  const label = viewMode() === "video" ? `${s.title} · ${els.swingVideo.currentTime.toFixed(2)}s` : `${s.title} · ${state.selectedPos} ${p.name} · ${p.grade} ${Math.round(p.score)}`;
  ctx.font = `600 ${fs}px -apple-system, sans-serif`;
  ctx.shadowColor = "rgba(0,0,0,0.7)";
  ctx.shadowBlur = fs * 0.4;
  ctx.fillStyle = "rgba(255,255,255,0.92)";
  ctx.fillText(label, fs, eh - fs * 1.4);
  ctx.font = `500 ${Math.round(fs * 0.7)}px -apple-system, sans-serif`;
  ctx.fillStyle = "rgba(255,255,255,0.6)";
  ctx.fillText("Grooved", fs, eh - fs * 0.5);

  const filename = `${s.title.replace(/\s+/g, "_")}_${viewMode() === "video" ? "video" : state.selectedPos}.png`;
  const dataUrl = c.toDataURL("image/png");
  if (window.webkit?.messageHandlers?.saveImage) {
    window.webkit.messageHandlers.saveImage.postMessage({ filename, dataUrl });
  } else {
    const a = document.createElement("a");
    a.download = filename;
    a.href = dataUrl;
    a.click();
  }
});

// ============================================================ Import (single clip or session)

function segValue(id) {
  return document.querySelector(`#${id} button.active`)?.dataset.value;
}

async function importFiles(fileList) {
  const files = Array.from(fileList || []).filter((f) => /\.(mov|mp4|m4v)$/i.test(f.name) || f.type.startsWith("video/"));
  if (!files.length) return;
  files.sort((a, b) => (a.lastModified - b.lastModified) || a.name.localeCompare(b.name, undefined, { numeric: true }));
  const handedness = segValue("segHanded") || "RH";
  const view = segValue("segView") || "AUTO";

  if (files.length === 1) {
    const fd = new FormData();
    fd.append("handedness", handedness);
    fd.append("view", view);
    fd.append("files", files[0]);
    toast("Analyzing swing…", { spinner: true, sticky: true });
    try {
      const data = await (await fetch("/api/swings/upload", { method: "POST", body: fd })).json();
      if (data.error) throw new Error(data.error);
      const newest = data.added?.[0]?.id || data.duplicates?.[0] || null;
      if (!state.collection || sessionById(state.collection)) state.collection = "all";
      applyServerPayload(data, newest);
      setModule("analyze");
      toast(data.duplicates?.length ? "Already in your library — showing the existing swing" : "Swing analyzed");
    } catch (err) {
      toast(`Couldn't analyze that clip: ${esc(err.message)}`);
    } finally {
      els.fileInput.value = "";
    }
    return;
  }

  try {
    const created = await (
      await fetch("/api/sessions", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ handedness, view, expected: files.length }),
      })
    ).json();
    const sess = created.session;
    state.importJob = { sessionId: sess.id, total: files.length, uploaded: 0 };
    state.collection = sess.id;
    state.module = "library";
    applyServerPayload(created);

    for (let i = 0; i < files.length; i++) {
      toast(`Uploading ${i + 1} of ${files.length} — analysis runs as clips arrive`, { spinner: true, sticky: true });
      const fd = new FormData();
      fd.append("shot", String(i + 1));
      fd.append("files", files[i]);
      const res = await fetch(`/api/sessions/${sess.id}/files`, { method: "POST", body: fd });
      if (!res.ok) throw new Error((await res.json()).error || res.statusText);
      state.importJob.uploaded = i + 1;
    }
    const fin = await (await fetch(`/api/sessions/${sess.id}/finalize`, { method: "POST", body: "{}" })).json();
    toast(`All ${files.length} clips uploaded — analyzing…`, { spinner: true, sticky: true });
    applyServerPayload(fin);
  } catch (err) {
    state.importJob = null;
    toast(`Import stopped: ${esc(err.message)}`);
  } finally {
    els.fileInput.value = "";
  }
}

$("btnImport").addEventListener("click", () => els.fileInput.click());
els.fileInput.addEventListener("change", () => importFiles(els.fileInput.files));

let dragDepth = 0;
window.addEventListener("dragenter", (e) => {
  if (!e.dataTransfer?.types?.includes("Files")) return;
  dragDepth += 1;
  els.dropOverlay.classList.remove("hidden");
});
window.addEventListener("dragleave", () => {
  dragDepth = Math.max(0, dragDepth - 1);
  if (!dragDepth) els.dropOverlay.classList.add("hidden");
});
window.addEventListener("dragover", (e) => e.preventDefault());
window.addEventListener("drop", (e) => {
  e.preventDefault();
  dragDepth = 0;
  els.dropOverlay.classList.add("hidden");
  importFiles(e.dataTransfer.files);
});

// ============================================================ Chrome wiring & keyboard

document.querySelectorAll("#moduleNav .module").forEach((b) => (b.onclick = () => setModule(b.dataset.module)));
document.querySelectorAll(".segmented").forEach((seg) => {
  seg.querySelectorAll("button").forEach((b) => {
    b.addEventListener("click", () => {
      seg.querySelectorAll("button").forEach((x) => x.classList.toggle("active", x === b));
      if (seg.id === "segMedia") {
        state.media = b.dataset.value;
        renderAll();
      }
    });
  });
});
els.btnToggleCrop.addEventListener("click", () => {
  state.autoCrop = !state.autoCrop;
  renderStage();
  renderInspector();
});
els.btnToggleGrid.addEventListener("click", () => {
  state.showGrid = !state.showGrid;
  renderStage();
  renderInspector();
});
els.btnToggleMarkup.addEventListener("click", () => {
  state.showMarkup = !state.showMarkup;
  renderStage();
  renderInspector();
});
els.btnLayerMenu.addEventListener("click", (e) => {
  e.stopPropagation();
  state.layerMenuOpen = !state.layerMenuOpen;
  els.layerPopover.classList.toggle("hidden", !state.layerMenuOpen);
});
document.addEventListener("click", (e) => {
  if (state.layerMenuOpen && els.layerMenuWrap && !els.layerMenuWrap.contains(e.target)) {
    state.layerMenuOpen = false;
    els.layerPopover.classList.add("hidden");
  }
});
document.querySelectorAll("[data-tool]").forEach((b) => b.addEventListener("click", () => setDrawTool(b.dataset.tool)));
document.querySelectorAll(".swatch").forEach((d) =>
  d.addEventListener("click", () => {
    document.querySelectorAll(".swatch").forEach((x) => x.classList.toggle("active", x === d));
    state.drawColor = d.dataset.color;
  })
);
els.btnUndoDraw.addEventListener("click", () => {
  const list = state.drawingsByKey[drawingKey()];
  if (list && list.length) {
    list.pop();
    redrawManualCanvas();
  }
});
els.btnClearDraw.addEventListener("click", () => {
  state.drawingsByKey[drawingKey()] = [];
  state.angleClicks = [];
  redrawManualCanvas();
});

function togglePanel(side, force) {
  const cls = side === "left" ? "no-left" : "no-right";
  const hide = force !== undefined ? force : !els.workspace.classList.contains(cls);
  els.workspace.classList.toggle(cls, hide);
  setTimeout(() => {
    layoutFrames();
    redrawManualCanvas();
    if (state.module === "report") drawReportCharts();
  }, 200);
}
$("btnToggleLeft").addEventListener("click", () => togglePanel("left"));
$("btnToggleRight").addEventListener("click", () => togglePanel("right"));

window.addEventListener("keydown", (e) => {
  const tag = e.target.tagName;
  if (tag === "INPUT" || tag === "SELECT" || tag === "TEXTAREA" || e.metaKey || e.ctrlKey) return;
  const key = e.key.toLowerCase();
  if (e.code === "Tab") {
    e.preventDefault();
    const bothHidden = els.workspace.classList.contains("no-left") && els.workspace.classList.contains("no-right");
    togglePanel("left", !bothHidden);
    togglePanel("right", !bothHidden);
    return;
  }
  if (key === "g") return setModule("library");
  if (key === "e") return setModule("analyze");
  if (key === "c") return setModule("compare");
  if (key === "r") return setModule("report");
  if (key === "o") return els.btnToggleMarkup.click();
  if (key === "z") return els.btnToggleCrop.click();
  if (key === "x") return els.btnToggleGrid.click();
  if (key === "f") {
    state.focusMode = !state.focusMode;
    if (state.focusMode) state.showMarkup = true;
    renderStage();
    renderInspector();
    return;
  }
  if (key === "escape") return setDrawTool("none");
  if (state.module === "library" || state.module === "report") return;

  if (viewMode() === "video") {
    if (e.code === "Space") {
      e.preventDefault();
      els.btnPlayPause.click();
    } else if (e.code === "ArrowLeft") {
      e.preventDefault();
      stepVideoFrames(-1);
    } else if (e.code === "ArrowRight") {
      e.preventDefault();
      stepVideoFrames(1);
    }
    return;
  }
  const idx = POSITIONS.indexOf(state.selectedPos);
  if (e.code === "ArrowLeft" && idx > 0) {
    e.preventDefault();
    selectPosition(POSITIONS[idx - 1]);
  } else if (e.code === "ArrowRight" && idx < POSITIONS.length - 1) {
    e.preventDefault();
    selectPosition(POSITIONS[idx + 1]);
  } else if (e.code === "ArrowUp" || e.code === "ArrowDown") {
    e.preventDefault();
    const vis = visibleSwings();
    const i = vis.findIndex((s) => s.id === state.selectedSwingId);
    const next = vis[i + (e.code === "ArrowDown" ? 1 : -1)];
    if (next) {
      state.selectedSwingId = next.id;
      renderAll();
    }
  }
});

fetchLibrary();
