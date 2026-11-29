# ⛳ Grooved — Native macOS Golf Swing Analyzer

**Grooved** is a 100% local, privacy-first golf swing analyzer for Apple Silicon macOS built for slow-motion **OnForm** video exports (`.mov`, `.mp4`, `.m4v` — 30 / 120 / 240 fps).

It combines Apple's native **Neural Engine `Vision` pose framework**, acoustic ball-impact transient detection, and a Viterbi thin-shaft/clubhead tracker to grade your swings against **PGA Tour biomechanical corridors** (or a pinned **"My Best Swing" Reference Video**) with exact **P1–P9 marked-up freeze frames**, calculated angles, telestrator tools, and dual swing-path arcs.

---

## Features
- **Native macOS Desktop App (`Grooved.app`)**: Runs locally with zero cloud uploads, native Finder drag-and-drop / multi-file sheets, and native PNG save dialogs.
- **Auto Camera-View Detection (`DTL` & `Face-On`)**: Automatically distinguishes Down-the-Line vs. Face-On swings (with manual override and RH/LH support).
- **Exact P1–P9 Freeze-Frame Extraction**: Fuses acoustic ball-strike transient detection with wrist/club kinematics to isolate *Address (P1)*, *Takeaway (P2)*, *Lead Arm Parallel (P3)*, *Top (P4)*, *Transition (P5)*, *Delivery (P6)*, *Impact (P7)*, *Release (P8)*, and *Finish (P9)*.
- **2× Supersampled Broadcast Telestrator Overlays**:
  - **Down-the-Line**: Ben Hogan swing-plane corridor wedge (shaft plane + shoulder plane), tush line / early-extension tracking, head stability box, P1 ghost spine vs. live spine protractor arc, and cyan backswing vs. orange downswing slot arcs.
  - **Face-On**: Lead & trail ankle stability posts, secondary spine tilt, top hand arc width, P6 wrist-to-shaft lag protractor, and P7 forward shaft lean.
- **Interactive Studio Tools**:
  - **Freeze-Frame Telestrator** (toggle AI overlays on/off + draw custom lines, arrows, circles, and 3-point protractor angles).
  - **Slow-Mo Video Scrubber (`0.12×`–`1.0×` + `-1f`/`+1f` frame-stepping)** with live progressive SVG swing-path arcs.
  - **Side-by-Side Synchronized Compare** against Tour benchmarks or your pinned ★ Reference Swing.
  - **Pro Tour Comps**: one-click compare against analyzed Tour pro swings (DTL & Face-On) with a live similarity grade, tempo ratio, and angle-by-angle deltas.

- **Practice Sessions & Coaching Reports**: drop 2+ clips to create a session. Clips upload one by one and are analyzed in the background, then Grooved writes a session report — what's working (positive reinforcement first), one or two focus areas with drills, external-focus swing thoughts and next-session targets, a variance-from-Tour chart, a swing-by-swing table and an evidence-based practice plan with cited sources. Reports export as a standalone HTML file.
- **Objective Tour-norm scoring**: every measurement becomes a z-score against a Tour norm (the published Tour window = middle 90% of Tour players), scored as `100 · e^(−z²/8)` — a typical Tour swing averages ~89. Sessions add bias, swing-to-swing spread, Tour-window hit rate, 95% confidence intervals and trend, with tracking failures and statistical outliers (modified z > 3.5) left out. See `backend/norms.py`.

---

## Studio shortcuts
`G` Library · `E` Analyze · `C` Compare · `R` Report · `Tab` hide panels · `O` overlays · `←/→` positions or frames · `↑/↓` previous/next swing · `Space` play/pause · `Esc` stop drawing

---

## Requirements (macOS Apple Silicon)
- macOS 13.0+ with Xcode Command Line Tools (`swiftc`)
- Python 3.10+ with `Pillow` (`pip install pillow`)
- `ffmpeg` (`brew install ffmpeg`)

---

## Build & Launch `Grooved.app`
```bash
./build_app.sh
open Grooved.app
```
*(You can also drag `Grooved.app` straight into `/Applications`!)*

### Web / CLI Mode (Optional)
```bash
python3 backend/server.py --port 8420
```

---

## Project Structure
- `macos/GroovedApp.swift` — Native macOS `Cocoa` + `WebKit` desktop application shell.
- `engine/SwingVisionEngine.swift` — Apple `Vision` (`VNDetectHumanBodyPoseRequest`) + `AVFoundation` acoustic transient + golf ball + Viterbi shaft/clubhead tracker.
- `backend/analyzer.py` — P1–P9 biomechanical detector, Tour corridor & Reference Swing grading engine, and drill prescriptions.
- `backend/telestrator.py` — 2× supersampled anti-aliased freeze-frame telestrator renderer.
- `backend/norms.py` — Tour norms, z-score scoring model and the evidence library.
- `backend/session_report.py` — Session statistics and the coaching report.
- `backend/coaching_kb.py` — Drills, cues and rationale per measurement.
- `backend/server.py` — Multi-threaded local HTTP Range media server, session queue and API.
- `frontend/` — Interactive studio UI (`index.html`, `styles.css`, `app.js`).
