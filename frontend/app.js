// Grooved — Interactive Telestrator, Slow-Mo Scrubber & Biomechanical Scorecard

const state = {
  swings: [],
  tourComps: [],
  referenceByView: { DTL: null, FO: null },
  summary: {},
  filter: "ALL",
  selectedSwingId: null,
  compareSwingId: null,
  selectedPos: "P7",
  mode: "freeze", // 'freeze' | 'video' | 'compare'
  showMarkup: true,
  drawTool: "none", // 'none' | 'line' | 'arrow' | 'circle' | 'angle'
  drawColor: "#38bdf8",
  drawingsByKey: {}, // key: `${swingId}:${mode === 'video' ? 'video' : selectedPos}` -> shape[]
  activeDraft: null,
  angleClicks: [],
  trackCache: {}, // swingId -> per-frame track array
};

const els = {
  uploadZone: document.getElementById("uploadZone"),
  fileInput: document.getElementById("fileInput"),
  uploadHandedness: document.getElementById("uploadHandedness"),
  uploadView: document.getElementById("uploadView"),
  sessionSummary: document.getElementById("sessionSummary"),
  swingList: document.getElementById("swingList"),
  btnToggleMarkup: document.getElementById("btnToggleMarkup"),
  speedGroup: document.getElementById("speedGroup"),
  btnStepBack: document.getElementById("btnStepBack"),
  btnPlayPause: document.getElementById("btnPlayPause"),
  btnStepFwd: document.getElementById("btnStepFwd"),
  speedSelect: document.getElementById("speedSelect"),
  compQuickBar: document.getElementById("compQuickBar"),
  primaryWrap: document.getElementById("primaryWrap"),
  primaryRoleBadge: document.getElementById("primaryRoleBadge"),
  freezeImg: document.getElementById("freezeImg"),
  swingVideo: document.getElementById("swingVideo"),
  liveSvg: document.getElementById("liveSvg"),
  drawCanvas: document.getElementById("drawCanvas"),
  compareWrap: document.getElementById("compareWrap"),
  compareSelect: document.getElementById("compareSelect"),
  compareImg: document.getElementById("compareImg"),
  videoScrubberBar: document.getElementById("videoScrubberBar"),
  videoSlider: document.getElementById("videoSlider"),
  timeReadout: document.getElementById("timeReadout"),
  pStrip: document.getElementById("pStrip"),
  inspectorPanel: document.getElementById("inspectorPanel"),
  loadingBanner: document.getElementById("loadingBanner"),
  btnExportFrame: document.getElementById("btnExportFrame"),
  btnUndoDraw: document.getElementById("btnUndoDraw"),
  btnClearDraw: document.getElementById("btnClearDraw"),
};

function currentSwing() {
  return state.swings.find((s) => s.id === state.selectedSwingId) || null;
}

function gradeClass(score) {
  if (score >= 88) return "grade-tour";
  if (score >= 75) return "grade-solid";
  return "grade-work";
}

function statusColor(status) {
  if (status === "tour") return "#10b981";
  if (status === "solid") return "#fbbf24";
  return "#f43f5e";
}

function drawingKey() {
  return `${state.selectedSwingId}:${state.mode === "video" ? "video" : state.selectedPos}`;
}

function findCompareTarget(id) {
  return state.tourComps.find((c) => c.id === id) || state.swings.find((s) => s.id === id) || null;
}

function computeLiveComparison(swing, comp) {
  if (!swing || !comp || swing.id === comp.id) return null;
  if (swing.cameraView !== comp.cameraView) {
    return {
      compName: comp.title,
      isTourComp: !!comp.isTourComp,
      viewMismatch: true,
      compView: comp.cameraView,
      deltas: [],
    };
  }
  const compById = Object.fromEntries((comp.metrics || []).map((m) => [m.id, m]));
  const deltas = [];
  let sumSim = 0;
  for (const m of swing.metrics || []) {
    const cm = compById[m.id];
    if (!cm) continue;
    const diff = Number((m.value - cm.value).toFixed(1));
    const tol = Math.max(1.0, (m.idealMax - m.idealMin) * 0.75);
    const sim = Math.max(0, Math.min(100, 100 - (Math.abs(diff) / tol) * 35));
    sumSim += sim;
    deltas.push({
      label: m.label,
      position: m.position,
      unit: m.unit,
      current: m.value,
      reference: cm.value,
      delta: diff,
      absNorm: Math.abs(diff) / tol,
    });
  }
  deltas.sort((a, b) => b.absNorm - a.absNorm);
  const simScore = deltas.length ? sumSim / deltas.length : 0;
  const simGrade = simScore >= 90 ? "A+" : simScore >= 82 ? "A" : simScore >= 74 ? "B+" : simScore >= 65 ? "B" : "C";
  return {
    compName: comp.title,
    isTourComp: !!comp.isTourComp,
    viewMismatch: false,
    similarityScore: simScore,
    similarityGrade: simGrade,
    tempoCurrent: swing.tempo?.ratio,
    tempoComp: comp.tempo?.ratio,
    deltas,
  };
}

async function fetchLibrary() {
  const [swingsRes, compsRes] = await Promise.all([fetch("/api/swings"), fetch("/api/tour-comps")]);
  const data = await swingsRes.json();
  const compData = await compsRes.json();
  state.tourComps = compData.comps || [];
  applyServerPayload(data);
}

function applyServerPayload(data, preferSwingId = null) {
  state.swings = data.swings || [];
  state.referenceByView = data.referenceByView || { DTL: null, FO: null };
  state.summary = data.summary || {};

  if (preferSwingId && state.swings.some((s) => s.id === preferSwingId)) {
    state.selectedSwingId = preferSwingId;
  } else if (!state.selectedSwingId || !state.swings.some((s) => s.id === state.selectedSwingId)) {
    state.selectedSwingId = state.swings.length ? state.swings[0].id : null;
  }

  renderAll();
}

function renderAll() {
  renderSummary();
  renderSwingList();
  renderStage();
  renderPStrip();
  renderInspector();
}

function renderSummary() {
  const sum = state.summary;
  if (!sum || !sum.count) {
    els.sessionSummary.innerHTML = `<div style="font-size:12px;color:var(--text-muted);text-align:center;">No swings analyzed yet — drop OnForm clips above.</div>`;
    return;
  }
  const topFault = sum.recurringPriorities && sum.recurringPriorities[0]
    ? `<div style="margin-top:8px;padding-top:8px;border-top:1px solid var(--border);font-size:11px;color:#cbd5e1;">
         <strong style="color:var(--amber);">Session Focus:</strong> ${sum.recurringPriorities[0].title} (${sum.recurringPriorities[0].count}/${sum.count} swings)
       </div>`
    : "";

  els.sessionSummary.innerHTML = `
    <div class="summary-grid">
      <div>
        <div class="stat-val">${sum.count}</div>
        <div class="stat-lbl">${sum.dtlCount} DTL • ${sum.foCount} FO</div>
      </div>
      <div>
        <div class="stat-val" style="color:${sum.averageScore >= 85 ? "var(--emerald)" : "var(--amber)"}">${sum.averageScore}</div>
        <div class="stat-lbl">Avg Grade</div>
      </div>
      <div>
        <div class="stat-val" style="color:var(--cyan)">${sum.averageTempoRatio}:1</div>
        <div class="stat-lbl">Avg Tempo</div>
      </div>
    </div>
    ${topFault}
  `;
}

function renderSwingList() {
  const filtered = state.swings.filter(
    (s) => state.filter === "ALL" || s.cameraView === state.filter
  );
  els.swingList.innerHTML = filtered
    .map((s) => {
      const isRef = state.referenceByView[s.cameraView] === s.id;
      const active = s.id === state.selectedSwingId ? "active" : "";
      return `
        <div class="swing-card ${active}" data-id="${s.id}">
          <img class="swing-thumb" src="${s.thumbnailUrl || ""}" alt="${s.title}" />
          <div class="swing-meta">
            <div class="swing-title-row">
              <div class="swing-title">${s.title}</div>
              <span class="grade-pill ${gradeClass(s.overallScore)}">${s.overallGrade} • ${Math.round(s.overallScore)}</span>
            </div>
            <div class="swing-tags">
              <span class="tag ${s.cameraView.toLowerCase()}">${s.cameraView}</span>
              <span class="tag">${s.tempo.ratio}:1</span>
              <span class="tag">${s.fps}fps</span>
              ${isRef ? `<span class="tag ref">★ Ref Standard</span>` : ""}
            </div>
          </div>
        </div>
      `;
    })
    .join("");

  els.swingList.querySelectorAll(".swing-card").forEach((card) => {
    card.addEventListener("click", () => {
      state.selectedSwingId = card.dataset.id;
      renderAll();
    });
  });
}

async function ensureTrackLoaded(swing) {
  if (!swing || state.trackCache[swing.id]) return;
  try {
    const res = await fetch(swing.trackUrl);
    state.trackCache[swing.id] = await res.json();
    if (state.mode === "video" && state.selectedSwingId === swing.id) {
      renderLiveVideoSvg();
    }
  } catch (e) {
    console.warn("Track load failed", e);
  }
}

function renderStage() {
  const s = currentSwing();
  if (!s) {
    els.freezeImg.src = "";
    return;
  }

  const posInfo = s.positions[state.selectedPos] || s.positions.P7;
  els.btnToggleMarkup.textContent = state.showMarkup ? "✨ AI Overlays: ON" : "✨ AI Overlays: OFF";
  els.btnToggleMarkup.classList.toggle("active", state.showMarkup);

  if (state.mode === "freeze") {
    els.swingVideo.pause();
    els.swingVideo.classList.add("hidden");
    els.liveSvg.classList.add("hidden");
    els.speedGroup.classList.add("hidden");
    els.videoScrubberBar.classList.add("hidden");
    els.compareWrap.classList.add("hidden");
    els.compQuickBar.classList.add("hidden");
    els.primaryRoleBadge.classList.add("hidden");
    els.freezeImg.classList.remove("hidden");

    els.freezeImg.src = state.showMarkup ? posInfo.annotatedUrl : posInfo.rawUrl;
  } else if (state.mode === "video") {
    els.freezeImg.classList.add("hidden");
    els.compareWrap.classList.add("hidden");
    els.compQuickBar.classList.add("hidden");
    els.primaryRoleBadge.classList.add("hidden");
    els.swingVideo.classList.remove("hidden");
    els.liveSvg.classList.toggle("hidden", !state.showMarkup);
    els.speedGroup.classList.remove("hidden");
    els.videoScrubberBar.classList.remove("hidden");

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
  } else if (state.mode === "compare") {
    els.swingVideo.pause();
    els.swingVideo.classList.add("hidden");
    els.liveSvg.classList.add("hidden");
    els.speedGroup.classList.add("hidden");
    els.videoScrubberBar.classList.add("hidden");
    els.freezeImg.classList.remove("hidden");
    els.compareWrap.classList.remove("hidden");
    els.primaryRoleBadge.classList.remove("hidden");
    els.primaryRoleBadge.textContent = `YOU • ${s.title} (${s.cameraView})`;

    els.freezeImg.src = state.showMarkup ? posInfo.annotatedUrl : posInfo.rawUrl;

    const comps = state.tourComps || [];
    const peers = state.swings.filter((x) => x.id !== s.id);
    const allTargets = [...comps, ...peers];
    const refId = state.referenceByView[s.cameraView];

    if (!state.compareSwingId || state.compareSwingId === s.id || !allTargets.some((x) => x.id === state.compareSwingId)) {
      const sameViewComp = comps.find((c) => c.cameraView === s.cameraView);
      const sameViewRef = peers.find((x) => x.id === refId);
      const sameViewAny = peers.find((x) => x.cameraView === s.cameraView);
      state.compareSwingId = (sameViewComp || comps[0] || sameViewRef || sameViewAny || peers[0] || s).id;
    }

    if (comps.length) {
      els.compQuickBar.classList.remove("hidden");
      const sortedComps = [...comps].sort((a, b) => (a.cameraView === s.cameraView ? -1 : 1) - (b.cameraView === s.cameraView ? -1 : 1));
      els.compQuickBar.innerHTML =
        `<span class="comp-quick-label">🏆 Pro Tour Comps:</span>` +
        sortedComps
          .map((c) => {
            const viewMatch = c.cameraView === s.cameraView;
            const viewTag = c.cameraView === "DTL" ? "DTL" : "FO";
            return `<button class="comp-pill ${c.id === state.compareSwingId ? "active" : ""}" data-comp-id="${c.id}">
              <span>${c.player}</span>
              <span class="comp-pill-view ${viewMatch ? "match" : ""}">${c.club} · ${viewTag}</span>
            </button>`;
          })
          .join("");
      els.compQuickBar.querySelectorAll(".comp-pill").forEach((btn) => {
        btn.addEventListener("click", () => {
          state.compareSwingId = btn.dataset.compId;
          renderStage();
          renderInspector();
        });
      });
    } else {
      els.compQuickBar.classList.add("hidden");
    }

    const compOpts = comps.length
      ? `<optgroup label="🏆 Pro Tour Comps">${comps
          .map(
            (c) =>
              `<option value="${c.id}" ${c.id === state.compareSwingId ? "selected" : ""}>${c.title} (${c.overallGrade})</option>`
          )
          .join("")}</optgroup>`
      : "";
    const peerOpts = peers.length
      ? `<optgroup label="📁 My Swings">${peers
          .map(
            (p) =>
              `<option value="${p.id}" ${p.id === state.compareSwingId ? "selected" : ""}>${p.title} (${p.overallGrade})${
                state.referenceByView[p.cameraView] === p.id ? " ★" : ""
              }</option>`
          )
          .join("")}</optgroup>`
      : "";

    els.compareSelect.innerHTML = compOpts || peerOpts ? `${compOpts}${peerOpts}` : `<option value="${s.id}">${s.title} (Self)</option>`;

    const compSwing = findCompareTarget(state.compareSwingId) || s;
    const compPos = compSwing.positions[state.selectedPos] || compSwing.positions.P7;
    els.compareImg.src = state.showMarkup ? compPos.annotatedUrl : compPos.rawUrl;
  }

  requestAnimationFrame(redrawManualCanvas);
}

function renderLiveVideoSvg() {
  const s = currentSwing();
  if (!s || state.mode !== "video" || !state.showMarkup) {
    els.liveSvg.innerHTML = "";
    return;
  }
  const w = s.width || 1080;
  const h = s.height || 1920;
  els.liveSvg.setAttribute("viewBox", `0 0 ${w} ${h}`);

  const ref = s.referenceLines || {};
  const track = state.trackCache[s.id] || [];
  const tNow = els.swingVideo.currentTime || 0;

  let curFrameIdx = 0;
  for (let i = 0; i < track.length; i++) {
    if (track[i].t <= tNow + 0.005) curFrameIdx = i;
  }

  const p1Idx = s.positions.P1.frameIndex;
  const p4Idx = s.positions.P4.frameIndex;
  const p8Idx = s.positions.P8.frameIndex;

  let parts = [];

  // Reference geometry
  if (s.cameraView === "DTL" && ref.ball) {
    const [bx, by] = ref.ball;
    const [stx, sty] = ref.shaftPlaneTop;
    const [shx, shy] = ref.shoulderPlaneTop;
    parts.push(`<polygon points="${bx},${by} ${stx},${sty} ${shx},${shy}" fill="rgba(16,185,129,0.10)" />`);
    parts.push(`<line x1="${bx}" y1="${by}" x2="${stx}" y2="${sty}" stroke="#fbbf24" stroke-width="4" stroke-dasharray="18 10" />`);
    parts.push(`<line x1="${bx}" y1="${by}" x2="${shx}" y2="${shy}" stroke="#38bdf8" stroke-width="4" stroke-dasharray="18 10" />`);
    parts.push(`<line x1="${ref.tushLineX}" y1="${ref.tushLineYTop}" x2="${ref.tushLineX}" y2="${ref.tushLineYBot}" stroke="#38bdf8" stroke-width="5" stroke-dasharray="16 10" />`);
    const [hx, hy, hw, hh] = ref.headBox;
    parts.push(`<rect x="${hx}" y="${hy}" width="${hw}" height="${hh}" rx="12" fill="none" stroke="#38bdf8" stroke-width="3.5" />`);
  } else if (s.cameraView === "FO" && ref.leadPostX !== undefined) {
    parts.push(`<line x1="${ref.leadPostX}" y1="${ref.postYTop}" x2="${ref.leadPostX}" y2="${ref.postYBot}" stroke="#10b981" stroke-width="4.5" stroke-dasharray="18 10" />`);
    parts.push(`<line x1="${ref.trailPostX}" y1="${ref.postYTop}" x2="${ref.trailPostX}" y2="${ref.postYBot}" stroke="#fbbf24" stroke-width="4.5" stroke-dasharray="18 10" />`);
    const [hx, hy, hw, hh] = ref.headBox;
    parts.push(`<rect x="${hx}" y="${hy}" width="${hw}" height="${hh}" rx="12" fill="none" stroke="#38bdf8" stroke-width="3.5" />`);
  }

  // Live progressive clubhead & hand swing arcs up to current frame!
  if (track.length && curFrameIdx > p1Idx) {
    const bsEnd = Math.min(curFrameIdx, p4Idx);
    const bsClub = track.slice(p1Idx, bsEnd + 1).map((f) => f.tip.join(",")).join(" ");
    const bsHand = track.slice(p1Idx, bsEnd + 1).map((f) => f.grip.join(",")).join(" ");
    parts.push(`<polyline points="${bsHand}" fill="none" stroke="rgba(56,189,248,0.65)" stroke-width="4" stroke-linecap="round" stroke-linejoin="round" />`);
    parts.push(`<polyline points="${bsClub}" fill="none" stroke="#38bdf8" stroke-width="7" stroke-linecap="round" stroke-linejoin="round" />`);
  }
  if (track.length && curFrameIdx > p4Idx) {
    const dsEnd = Math.min(curFrameIdx, Math.min(track.length - 1, p8Idx + 1));
    const dsClub = track.slice(p4Idx, dsEnd + 1).map((f) => f.tip.join(",")).join(" ");
    const dsHand = track.slice(p4Idx, dsEnd + 1).map((f) => f.grip.join(",")).join(" ");
    parts.push(`<polyline points="${dsHand}" fill="none" stroke="rgba(16,185,129,0.75)" stroke-width="4" stroke-linecap="round" stroke-linejoin="round" />`);
    parts.push(`<polyline points="${dsClub}" fill="none" stroke="#f97316" stroke-width="8" stroke-linecap="round" stroke-linejoin="round" />`);
  }

  // Current shaft & grip marker
  if (track[curFrameIdx]) {
    const [gx, gy] = track[curFrameIdx].grip;
    const [tx, ty] = track[curFrameIdx].tip;
    parts.push(`<line x1="${gx}" y1="${gy}" x2="${tx}" y2="${ty}" stroke="#ffffff" stroke-width="7" stroke-linecap="round" />`);
    parts.push(`<line x1="${gx}" y1="${gy}" x2="${tx}" y2="${ty}" stroke="#fbbf24" stroke-width="4" stroke-linecap="round" />`);
    parts.push(`<circle cx="${gx}" cy="${gy}" r="8" fill="#38bdf8" stroke="#fff" stroke-width="2.5" />`);
    parts.push(`<circle cx="${tx}" cy="${ty}" r="10" fill="#f97316" stroke="#fff" stroke-width="2.5" />`);
  }

  els.liveSvg.innerHTML = parts.join("");
}

function renderPStrip() {
  const s = currentSwing();
  if (!s) {
    els.pStrip.innerHTML = "";
    return;
  }
  const order = ["P1", "P2", "P3", "P4", "P5", "P6", "P7", "P8", "P9"];
  els.pStrip.innerHTML = order
    .map((code) => {
      const p = s.positions[code];
      const active = code === state.selectedPos ? "active" : "";
      return `
        <button class="p-btn ${active}" data-pos="${code}">
          <div class="p-code-row">
            <span class="p-dot ${p.status}"></span>
            <span>${code}</span>
            <span style="font-size:10px;opacity:0.8">${p.grade}</span>
          </div>
          <div class="p-name">${p.name}</div>
          <div class="p-time">${p.timestamp.toFixed(2)}s • F${p.frameIndex}</div>
        </button>
      `;
    })
    .join("");

  els.pStrip.querySelectorAll(".p-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      selectPosition(btn.dataset.pos);
    });
  });
}

function selectPosition(posCode) {
  state.selectedPos = posCode;
  const s = currentSwing();
  if (s && state.mode === "video") {
    els.swingVideo.pause();
    els.btnPlayPause.textContent = "▶ Play";
    els.swingVideo.currentTime = s.positions[posCode].timestamp;
    updateVideoScrubberUI();
    renderLiveVideoSvg();
  }
  renderStage();
  renderPStrip();
}

function renderInspector() {
  const s = currentSwing();
  if (!s) {
    els.inspectorPanel.innerHTML = "";
    return;
  }

  const isPinnedRef = state.referenceByView[s.cameraView] === s.id;
  const ringCol = s.overallScore >= 88 ? "var(--emerald)" : s.overallScore >= 75 ? "var(--amber)" : "var(--coral)";

  const catLabels = [
    ["setup", "Setup (P1)"],
    ["backswing", "Backswing (P2–P4)"],
    ["transition", "Transition (P5–P6)"],
    ["impactFinish", "Impact & Finish"],
    ["tempo", `Tempo (${s.tempo.ratio}:1)`],
  ];

  const catBarsHtml = catLabels
    .map(([key, lbl]) => {
      const val = Math.round(s.categories[key] || 0);
      const col = val >= 88 ? "var(--emerald)" : val >= 75 ? "var(--amber)" : "var(--coral)";
      return `
        <div class="cat-item">
          <div class="cat-lbl-row"><span>${lbl}</span><strong style="color:${col}">${val}</strong></div>
          <div class="cat-track"><div class="cat-fill" style="width:${val}%;background:${col}"></div></div>
        </div>
      `;
    })
    .join("");

  const liveComp = state.mode === "compare" ? computeLiveComparison(s, findCompareTarget(state.compareSwingId)) : null;
  const compBlockHtml = liveComp
    ? liveComp.viewMismatch
      ? `<div class="ref-box" style="border-color:rgba(251,191,36,0.4);">
           <div class="section-hdr" style="color:#fde047;margin-bottom:4px;">
             <span>🏆 vs ${liveComp.compName}</span>
             <span>${liveComp.compView} View</span>
           </div>
           <div style="font-size:11px;color:var(--text-muted);">
             Switch to a ${s.cameraView} Pro Comp (or select a ${liveComp.compView} swing) for angle-by-angle delta matching.
           </div>
         </div>`
      : `<div class="ref-box" style="border-color:rgba(56,189,248,0.45);background:rgba(56,189,248,0.08);">
           <div class="section-hdr" style="color:var(--cyan);margin-bottom:6px;">
             <span>${liveComp.isTourComp ? "🏆" : "⚖️"} vs ${liveComp.compName}</span>
             <span>${liveComp.similarityGrade} (${Math.round(liveComp.similarityScore)}% Match)</span>
           </div>
           ${
             liveComp.tempoCurrent && liveComp.tempoComp
               ? `<div class="delta-row" style="margin-bottom:4px;padding-bottom:4px;border-bottom:1px solid rgba(148,163,184,0.18);">
                    <span>Tempo Ratio</span>
                    <span style="font-family:var(--font-mono)">${liveComp.tempoCurrent}:1 vs <strong>${liveComp.tempoComp}:1</strong></span>
                  </div>`
               : ""
           }
           ${liveComp.deltas
             .slice(0, 6)
             .map(
               (d) => `
             <div class="delta-row">
               <span>${d.label} (${d.position})</span>
               <span style="font-family:var(--font-mono)">${d.current}${d.unit} vs ${d.reference}${d.unit} (<strong>${d.delta >= 0 ? "+" : ""}${d.delta}${d.unit}</strong>)</span>
             </div>`
             )
             .join("")}
         </div>`
    : "";

  const refBlockHtml = s.referenceComparison
    ? `
      <div class="ref-box">
        <div class="section-hdr" style="color:#fde047;margin-bottom:6px;">
          <span>★ vs ${s.referenceComparison.referenceName}</span>
          <span>${s.referenceComparison.similarityGrade} (${Math.round(s.referenceComparison.similarityScore)}% Match)</span>
        </div>
        ${s.referenceComparison.deltas
          .slice(0, 5)
          .map(
            (d) => `
          <div class="delta-row">
            <span>${d.label} (${d.position})</span>
            <span style="font-family:var(--font-mono)">${d.current}${d.unit} vs ${d.reference}${d.unit} (<strong>${d.delta >= 0 ? "+" : ""}${d.delta}${d.unit}</strong>)</span>
          </div>`
          )
          .join("")}
      </div>
    `
    : "";

  const faultsHtml = (s.faults || [])
    .map(
      (f) => `
      <div class="fault-card ${f.severity}">
        <div class="fault-title">
          <span>${f.title}</span>
          <div class="jump-pills">
            ${(f.positions || []).map((p) => `<button class="jump-pill" data-jump="${p}">${p}</button>`).join("")}
          </div>
        </div>
        <div class="fault-diag">${f.diagnosis}</div>
        <div class="fault-drill"><strong>Fix / Tour Drill:</strong> ${f.drill}</div>
      </div>
    `
    )
    .join("");

  const metricsHtml = (s.metrics || [])
    .map((m) => {
      const span = Math.max(0.5, m.idealMax - m.idealMin);
      // Corridor zone occupies [30% .. 70%] of visual bar
      const norm = 0.3 + 0.4 * ((m.value - m.idealMin) / span);
      const pct = Math.max(4, Math.min(96, norm * 100));
      const col = statusColor(m.status);
      return `
        <div class="metric-card" data-jump="${m.position}">
          <div class="metric-top">
            <div class="metric-name">
              <span class="jump-pill">${m.position}</span>
              <span>${m.label}</span>
            </div>
            <div class="metric-val" style="color:${col}">${m.value}${m.unit}</div>
          </div>
          <div class="corridor-bar">
            <div class="corridor-zone"></div>
            <div class="corridor-marker" style="left:${pct}%;background:${col}"></div>
          </div>
          <div class="metric-foot">
            <span>Tour Target: <strong>${m.tourRange}</strong></span>
            <span>Score: <strong>${Math.round(m.score)}/100</strong></span>
          </div>
          <div class="metric-insight">${m.insight}</div>
        </div>
      `;
    })
    .join("");

  els.inspectorPanel.innerHTML = `
    <div class="score-hero">
      <div class="grade-ring" style="border-color:${ringCol}">
        <div class="letter" style="color:${ringCol}">${s.overallGrade}</div>
        <div class="num">${s.overallScore}</div>
      </div>
      <div class="hero-details">
        <div class="hero-title-row">
          <div class="hero-title">${s.title}</div>
          <span class="tag ${s.cameraView.toLowerCase()}">${s.cameraView} • ${s.handedness}</span>
        </div>
        <div class="cat-bars">${catBarsHtml}</div>
      </div>
    </div>

    <div class="swing-actions-row">
      <button class="tool-btn ${isPinnedRef ? "active" : ""}" id="btnPinRef">
        ${isPinnedRef ? `★ Pinned ${s.cameraView} Reference` : `☆ Set as ${s.cameraView} Reference`}
      </button>
      <button class="tool-btn" id="btnSwitchView" title="Override DTL/FO view and re-run analysis">
        🔄 Switch to ${s.cameraView === "DTL" ? "FO" : "DTL"}
      </button>
      <button class="tool-btn" id="btnRenameSwing">✏️ Rename</button>
      <button class="tool-btn" id="btnDeleteSwing" style="color:var(--coral)">🗑</button>
    </div>

    ${compBlockHtml}
    ${refBlockHtml}

    <div class="section-hdr">
      <span>Specific Coaching Feedback &amp; Drills</span>
      <span>${s.faults.length} item(s)</span>
    </div>
    ${faultsHtml}

    <div class="section-hdr" style="margin-top:4px;">
      <span>Biomechanical Angles &amp; Corridors</span>
      <span>Click to Freeze-Frame</span>
    </div>
    <div class="metric-list">${metricsHtml}</div>
  `;

  // Wire inspector buttons
  els.inspectorPanel.querySelectorAll("[data-jump]").forEach((el) => {
    el.addEventListener("click", (e) => {
      e.stopPropagation();
      selectPosition(el.dataset.jump);
    });
  });

  document.getElementById("btnPinRef")?.addEventListener("click", async () => {
    const res = await fetch("/api/swings/set-reference", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        view: s.cameraView,
        swingId: isPinnedRef ? null : s.id,
      }),
    });
    applyServerPayload(await res.json(), s.id);
  });

  document.getElementById("btnSwitchView")?.addEventListener("click", async () => {
    const nextView = s.cameraView === "DTL" ? "FO" : "DTL";
    showLoading(`Re-analyzing ${s.title} as ${nextView}...`);
    try {
      const res = await fetch(`/api/swings/${s.id}/reanalyze`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ view: nextView }),
      });
      applyServerPayload(await res.json(), s.id);
    } finally {
      hideLoading();
    }
  });

  document.getElementById("btnRenameSwing")?.addEventListener("click", async () => {
    const nextTitle = prompt("Rename swing:", s.title);
    if (!nextTitle || nextTitle.trim() === s.title) return;
    const res = await fetch(`/api/swings/${s.id}/reanalyze`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ title: nextTitle.trim() }),
    });
    applyServerPayload(await res.json(), s.id);
  });

  document.getElementById("btnDeleteSwing")?.addEventListener("click", async () => {
    if (!confirm(`Remove "${s.title}" from library?`)) return;
    const res = await fetch(`/api/swings/${s.id}`, { method: "DELETE" });
    applyServerPayload(await res.json());
  });
}

// ==================== Video Slow-Mo & Frame Stepping ====================
function updateVideoScrubberUI() {
  const s = currentSwing();
  if (!s || !els.swingVideo.duration) return;
  const t = els.swingVideo.currentTime;
  const dur = els.swingVideo.duration;
  els.videoSlider.value = Math.round((t / dur) * 1000);
  const estFrame = Math.round(t * (s.fps || 30));
  els.timeReadout.textContent = `${t.toFixed(2)}s • F${estFrame}`;
}

els.swingVideo.addEventListener("timeupdate", () => {
  updateVideoScrubberUI();
  renderLiveVideoSvg();
});

els.videoSlider.addEventListener("input", () => {
  if (!els.swingVideo.duration) return;
  els.swingVideo.pause();
  els.btnPlayPause.textContent = "▶ Play";
  els.swingVideo.currentTime = (parseFloat(els.videoSlider.value) / 1000) * els.swingVideo.duration;
  updateVideoScrubberUI();
  renderLiveVideoSvg();
});

els.btnPlayPause.addEventListener("click", () => {
  if (els.swingVideo.paused) {
    els.swingVideo.playbackRate = parseFloat(els.speedSelect.value);
    els.swingVideo.play();
    els.btnPlayPause.textContent = "⏸ Pause";
  } else {
    els.swingVideo.pause();
    els.btnPlayPause.textContent = "▶ Play";
  }
});

els.speedSelect.addEventListener("change", () => {
  els.swingVideo.playbackRate = parseFloat(els.speedSelect.value);
});

function stepVideoFrames(delta) {
  const s = currentSwing();
  if (!s) return;
  els.swingVideo.pause();
  els.btnPlayPause.textContent = "▶ Play";
  const dt = delta / (s.fps || 30);
  els.swingVideo.currentTime = Math.max(0, Math.min(els.swingVideo.duration || 3.5, els.swingVideo.currentTime + dt));
  updateVideoScrubberUI();
  renderLiveVideoSvg();
}

els.btnStepBack.addEventListener("click", () => stepVideoFrames(-1));
els.btnStepFwd.addEventListener("click", () => stepVideoFrames(1));

window.addEventListener("keydown", (e) => {
  if (e.target.tagName === "INPUT" || e.target.tagName === "SELECT") return;
  if (state.mode === "video") {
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
  } else {
    const order = ["P1", "P2", "P3", "P4", "P5", "P6", "P7", "P8", "P9"];
    const idx = order.indexOf(state.selectedPos);
    if (e.code === "ArrowLeft" && idx > 0) {
      e.preventDefault();
      selectPosition(order[idx - 1]);
    } else if (e.code === "ArrowRight" && idx < order.length - 1) {
      e.preventDefault();
      selectPosition(order[idx + 1]);
    }
  }
});

// ==================== Interactive Telestrator Drawing Canvas ====================
function syncCanvasSize() {
  const rect = els.primaryWrap.getBoundingClientRect();
  if (rect.width > 0 && rect.height > 0) {
    if (els.drawCanvas.width !== Math.round(rect.width) || els.drawCanvas.height !== Math.round(rect.height)) {
      els.drawCanvas.width = Math.round(rect.width);
      els.drawCanvas.height = Math.round(rect.height);
    }
  }
}

window.addEventListener("resize", () => requestAnimationFrame(redrawManualCanvas));

function canvasNormPoint(evt) {
  const rect = els.drawCanvas.getBoundingClientRect();
  return {
    x: (evt.clientX - rect.left) / rect.width,
    y: (evt.clientY - rect.top) / rect.height,
  };
}

els.drawCanvas.addEventListener("pointerdown", (e) => {
  if (state.drawTool === "none") return;
  const pt = canvasNormPoint(e);
  if (state.drawTool === "angle") {
    state.angleClicks.push(pt);
    if (state.angleClicks.length === 3) {
      const key = drawingKey();
      if (!state.drawingsByKey[key]) state.drawingsByKey[key] = [];
      state.drawingsByKey[key].push({
        type: "angle",
        color: state.drawColor,
        pts: [...state.angleClicks],
      });
      state.angleClicks = [];
    }
    redrawManualCanvas();
    return;
  }
  state.activeDraft = {
    type: state.drawTool,
    color: state.drawColor,
    p1: pt,
    p2: pt,
  };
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
  if (Math.hypot(d.p2.x - d.p1.x, d.p2.y - d.p1.y) > 0.01) {
    const key = drawingKey();
    if (!state.drawingsByKey[key]) state.drawingsByKey[key] = [];
    state.drawingsByKey[key].push(d);
  }
  redrawManualCanvas();
});

function drawSingleShape(ctx, w, h, sh) {
  ctx.save();
  ctx.strokeStyle = sh.color;
  ctx.fillStyle = sh.color;
  ctx.lineWidth = 3;
  ctx.lineCap = "round";

  if (sh.type === "line" || sh.type === "arrow") {
    const x1 = sh.p1.x * w, y1 = sh.p1.y * h;
    const x2 = sh.p2.x * w, y2 = sh.p2.y * h;
    ctx.beginPath();
    ctx.moveTo(x1, y1);
    ctx.lineTo(x2, y2);
    ctx.stroke();

    if (sh.type === "arrow") {
      const ang = Math.atan2(y2 - y1, x2 - x1);
      const len = 13;
      ctx.beginPath();
      ctx.moveTo(x2, y2);
      ctx.lineTo(x2 - len * Math.cos(ang - 0.5), y2 - len * Math.sin(ang - 0.5));
      ctx.lineTo(x2 - len * Math.cos(ang + 0.5), y2 - len * Math.sin(ang + 0.5));
      ctx.closePath();
      ctx.fill();
    }
  } else if (sh.type === "circle") {
    const cx = sh.p1.x * w, cy = sh.p1.y * h;
    const r = Math.hypot((sh.p2.x - sh.p1.x) * w, (sh.p2.y - sh.p1.y) * h);
    ctx.beginPath();
    ctx.arc(cx, cy, r, 0, Math.PI * 2);
    ctx.stroke();
  } else if (sh.type === "angle" && sh.pts.length === 3) {
    const [a, v, b] = sh.pts.map((p) => ({ x: p.x * w, y: p.y * h }));
    ctx.beginPath();
    ctx.moveTo(a.x, a.y);
    ctx.lineTo(v.x, v.y);
    ctx.lineTo(b.x, b.y);
    ctx.stroke();

    const v1x = a.x - v.x, v1y = a.y - v.y;
    const v2x = b.x - v.x, v2y = b.y - v.y;
    const deg = (
      (Math.acos(
        Math.max(-1, Math.min(1, (v1x * v2x + v1y * v2y) / (Math.hypot(v1x, v1y) * Math.hypot(v2x, v2y) || 1)))
      ) *
        180) /
      Math.PI
    ).toFixed(1);

    ctx.font = "bold 13px -apple-system, sans-serif";
    ctx.fillStyle = "rgba(15,23,42,0.88)";
    ctx.fillRect(v.x + 8, v.y - 22, 56, 22);
    ctx.fillStyle = sh.color;
    ctx.fillText(`${deg}°`, v.x + 14, v.y - 7);
  }
  ctx.restore();
}

function redrawManualCanvas() {
  syncCanvasSize();
  const ctx = els.drawCanvas.getContext("2d");
  const w = els.drawCanvas.width;
  const h = els.drawCanvas.height;
  ctx.clearRect(0, 0, w, h);

  const list = state.drawingsByKey[drawingKey()] || [];
  list.forEach((sh) => drawSingleShape(ctx, w, h, sh));
  if (state.activeDraft) {
    drawSingleShape(ctx, w, h, state.activeDraft);
  }
  state.angleClicks.forEach((pt) => {
    ctx.fillStyle = state.drawColor;
    ctx.beginPath();
    ctx.arc(pt.x * w, pt.y * h, 4.5, 0, Math.PI * 2);
    ctx.fill();
  });
}

// ==================== Toolbar & Upload Wiring ====================
document.querySelectorAll(".mode-tab").forEach((tab) => {
  tab.addEventListener("click", () => {
    document.querySelectorAll(".mode-tab").forEach((t) => t.classList.remove("active"));
    tab.classList.add("active");
    state.mode = tab.dataset.mode;
    renderStage();
    renderInspector();
  });
});

document.querySelectorAll(".filter-pill").forEach((pill) => {
  pill.addEventListener("click", () => {
    document.querySelectorAll(".filter-pill").forEach((p) => p.classList.remove("active"));
    pill.classList.add("active");
    state.filter = pill.dataset.filter;
    renderSwingList();
  });
});

els.btnToggleMarkup.addEventListener("click", () => {
  state.showMarkup = !state.showMarkup;
  renderStage();
});

document.querySelectorAll("[data-tool]").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll("[data-tool]").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    state.drawTool = btn.dataset.tool;
    state.angleClicks = [];
    els.drawCanvas.classList.toggle("passthrough", state.drawTool === "none");
    redrawManualCanvas();
  });
});

document.querySelectorAll(".color-dot").forEach((dot) => {
  dot.addEventListener("click", () => {
    document.querySelectorAll(".color-dot").forEach((d) => d.classList.remove("active"));
    dot.classList.add("active");
    state.drawColor = dot.dataset.color;
  });
});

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

els.compareSelect.addEventListener("change", () => {
  state.compareSwingId = els.compareSelect.value;
  renderStage();
  renderInspector();
});

els.btnExportFrame.addEventListener("click", () => {
  const s = currentSwing();
  if (!s) return;
  const exportCanvas = document.createElement("canvas");
  const w = s.width || 1080;
  const h = s.height || 1920;
  exportCanvas.width = w;
  exportCanvas.height = h;
  const ectx = exportCanvas.getContext("2d");

  if (state.mode === "video") {
    ectx.drawImage(els.swingVideo, 0, 0, w, h);
  } else {
    ectx.drawImage(els.freezeImg, 0, 0, w, h);
  }
  const shapes = state.drawingsByKey[drawingKey()] || [];
  shapes.forEach((sh) => drawSingleShape(ectx, w, h, sh));

  const filename = `${s.title.replace(/\s+/g, "_")}_${state.selectedPos}_grooved.png`;
  const dataUrl = exportCanvas.toDataURL("image/png");
  if (window.webkit && window.webkit.messageHandlers && window.webkit.messageHandlers.saveImage) {
    window.webkit.messageHandlers.saveImage.postMessage({ filename, dataUrl });
  } else {
    const a = document.createElement("a");
    a.download = filename;
    a.href = dataUrl;
    a.click();
  }
});

function showLoading(msg) {
  els.loadingBanner.textContent = msg;
  els.loadingBanner.classList.remove("hidden");
}

function hideLoading() {
  els.loadingBanner.classList.add("hidden");
}

async function uploadFiles(fileList) {
  if (!fileList || !fileList.length) return;
  const fd = new FormData();
  fd.append("handedness", els.uploadHandedness.value);
  fd.append("view", els.uploadView.value);
  Array.from(fileList).forEach((f) => fd.append("files", f));

  showLoading(`Analyzing ${fileList.length} slow-mo swing video(s) locally on Mac...`);
  try {
    const res = await fetch("/api/swings/upload", { method: "POST", body: fd });
    const data = await res.json();
    if (data.error) {
      alert("Analysis error: " + data.error);
      return;
    }
    const newestId = data.added && data.added.length ? data.added[0].id : null;
    applyServerPayload(data, newestId);
  } catch (err) {
    alert("Upload failed: " + err.message);
  } finally {
    hideLoading();
    els.fileInput.value = "";
  }
}

els.uploadZone.addEventListener("click", () => els.fileInput.click());
els.fileInput.addEventListener("change", () => uploadFiles(els.fileInput.files));
els.uploadZone.addEventListener("dragover", (e) => {
  e.preventDefault();
  els.uploadZone.classList.add("dragover");
});
els.uploadZone.addEventListener("dragleave", () => els.uploadZone.classList.remove("dragover"));
els.uploadZone.addEventListener("drop", (e) => {
  e.preventDefault();
  els.uploadZone.classList.remove("dragover");
  uploadFiles(e.dataTransfer.files);
});

fetchLibrary();
