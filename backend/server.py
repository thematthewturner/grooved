"""
Grooved — Local macOS Golf Swing Analyzer HTTP API & Media Server.
Zero external Python web dependencies required (built on ThreadingHTTPServer + Pillow + SQLite/JSON).
Supports HTTP Range streaming for frame-accurate slow-mo video scrubbing, batch video uploads,
automatic SHA-256 deduplication, Tour corridor grading, and "My Best Swing" reference comparisons.
"""

from __future__ import annotations

import email.parser
import email.policy
import hashlib
import json
import mimetypes
import os
import queue
import re
import shutil
import subprocess
import threading
import time
import urllib.parse
import uuid
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, List, Optional, Tuple

from analyzer import analyze_swing
from norms import SCORING_VERSION
from session_report import _screen_shots, build_session_report
from telestrator import RENDER_VERSION, render_annotated_freeze_frames

# Ensure Homebrew tools (ffmpeg, ffprobe) are on PATH when launched from macOS Dock / Finder (.app)
for _extra_bin in ("/opt/homebrew/bin", "/usr/local/bin"):
    if os.path.isdir(_extra_bin) and _extra_bin not in os.environ.get("PATH", ""):
        os.environ["PATH"] = f"{_extra_bin}:{os.environ.get('PATH', '')}"

PROJECT_ROOT = os.environ.get(
    "GROOVED_RESOURCE_ROOT",
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
)
ENGINE_BIN = os.environ.get("GROOVED_ENGINE_BIN", os.path.join(PROJECT_ROOT, "engine", "swing_vision"))
DATA_DIR = os.environ.get("GROOVED_DATA_DIR", os.path.join(PROJECT_ROOT, "data"))
SWINGS_DIR = os.path.join(DATA_DIR, "swings")
DB_JSON_PATH = os.path.join(DATA_DIR, "library.json")
TOUR_COMPS_DIR = os.path.join(DATA_DIR, "tour_comps")
TOUR_COMPS_JSON_PATH = os.path.join(DATA_DIR, "tour_comps.json")
SESSIONS_JSON_PATH = os.path.join(DATA_DIR, "sessions.json")
SAMPLE_VIDEOS_DIR = os.environ.get("GROOVED_SAMPLES_DIR", os.path.join(PROJECT_ROOT, "sample_videos"))
FRONTEND_DIR = os.path.join(PROJECT_ROOT, "frontend")

os.makedirs(SWINGS_DIR, exist_ok=True)
os.makedirs(TOUR_COMPS_DIR, exist_ok=True)
_DB_LOCK = threading.RLock()


def _load_json_file(path: str, default: Dict[str, Any]) -> Dict[str, Any]:
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return default


def _save_json_file(path: str, data: Dict[str, Any]) -> None:
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    os.replace(tmp, path)


def _load_db() -> Dict[str, Any]:
    return _load_json_file(DB_JSON_PATH, {"swings": [], "referenceByView": {"DTL": None, "FO": None}})


def _save_db(db: Dict[str, Any]) -> None:
    _save_json_file(DB_JSON_PATH, db)


def _load_tour_comps() -> Dict[str, Any]:
    return _load_json_file(TOUR_COMPS_JSON_PATH, {"comps": []})


def _save_tour_comps(data: Dict[str, Any]) -> None:
    _save_json_file(TOUR_COMPS_JSON_PATH, data)


def _load_sessions() -> Dict[str, Any]:
    return _load_json_file(SESSIONS_JSON_PATH, {"sessions": []})


def _save_sessions(data: Dict[str, Any]) -> None:
    _save_json_file(SESSIONS_JSON_PATH, data)


def _frame_url(media_prefix: str, item_id: str, fname: str) -> str:
    # Cache-buster so re-rendered telestrator frames are never served stale by WebKit
    return f"{media_prefix}/{item_id}/frames/{fname}?v={int(time.time())}"


def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


def _run_vision_and_render(
    src_video_path: str,
    original_filename: str,
    target_dir: str,
    item_id: str,
    media_prefix: str,
    handedness: str = "RH",
    forced_view: str = "AUTO",
    reference_lookup: Optional[Any] = None,
) -> Tuple[Dict[str, Any], str]:
    """Run Vision pose/shaft tracking, P1-P9 analysis, and 2x telestrator rendering into target_dir."""
    frames_dir = os.path.join(target_dir, "frames")
    os.makedirs(frames_dir, exist_ok=True)

    ext = os.path.splitext(original_filename)[1].lower() or ".mp4"
    stored_video_name = f"video{ext}"
    stored_video_path = os.path.join(target_dir, stored_video_name)
    shutil.copy2(src_video_path, stored_video_path)

    vision_json_path = os.path.join(target_dir, "vision.json")
    cmd = [
        ENGINE_BIN,
        stored_video_path,
        vision_json_path,
        "--handedness",
        handedness,
        "--view",
        forced_view,
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0 or not os.path.exists(vision_json_path):
        shutil.rmtree(target_dir, ignore_errors=True)
        raise RuntimeError(f"Vision engine failed: {proc.stderr or proc.stdout}")

    with open(vision_json_path, "r", encoding="utf-8") as f:
        vision_data = json.load(f)

    ref_record = reference_lookup(vision_data["cameraView"]) if reference_lookup else None
    analysis = analyze_swing(vision_data, reference_analysis=ref_record, club_hint=original_filename)
    frame_files = render_annotated_freeze_frames(stored_video_path, vision_data, analysis, frames_dir)
    analysis["renderVersion"] = RENDER_VERSION

    for p_code, f_dict in frame_files.items():
        if p_code in analysis["positions"]:
            analysis["positions"][p_code]["rawUrl"] = _frame_url(media_prefix, item_id, f_dict["raw"])
            analysis["positions"][p_code]["annotatedUrl"] = _frame_url(media_prefix, item_id, f_dict["annotated"])

    live_track = [
        {
            "t": round(float(fr["timestamp"]), 4),
            "grip": [round(float(fr["grip"]["x"]), 1), round(float(fr["grip"]["y"]), 1)],
            "tip": [round(float(fr["shaft"]["tipX"]), 1), round(float(fr["shaft"]["tipY"]), 1)],
            "joints": {
                k: [round(float(v["x"]), 1), round(float(v["y"]), 1)]
                for k, v in fr["joints"].items()
                if v.get("confidence", 0) > 0.15
            },
        }
        for fr in vision_data["frames"]
    ]
    with open(os.path.join(target_dir, "track.json"), "w", encoding="utf-8") as f:
        json.dump(live_track, f)

    return analysis, stored_video_name


def process_video_into_library(
    src_video_path: str,
    original_filename: str,
    handedness: str = "RH",
    forced_view: str = "AUTO",
    custom_title: Optional[str] = None,
    session_id: Optional[str] = None,
    shot_number: Optional[int] = None,
) -> Tuple[Dict[str, Any], bool]:
    """
    Runs Apple Silicon Vision + Shaft tracker, P1..P9 biomechanical grading, and 2x telestrator rendering.
    Returns (swing_record, is_duplicate).
    """
    file_hash = _sha256_file(src_video_path)
    with _DB_LOCK:
        db = _load_db()
        for existing in db["swings"]:
            if existing.get("sha256") == file_hash:
                return existing, True

    swing_id = uuid.uuid4().hex[:10]
    swing_dir = os.path.join(SWINGS_DIR, swing_id)

    def _find_ref(view: str) -> Optional[Dict[str, Any]]:
        with _DB_LOCK:
            cur_db = _load_db()
            ref_id = cur_db.get("referenceByView", {}).get(view)
            return next((s for s in cur_db["swings"] if s["id"] == ref_id), None)

    analysis, stored_video_name = _run_vision_and_render(
        src_video_path,
        original_filename,
        swing_dir,
        swing_id,
        "/media",
        handedness=handedness,
        forced_view=forced_view,
        reference_lookup=_find_ref,
    )

    with _DB_LOCK:
        db = _load_db()
        view_count = sum(1 for s in db["swings"] if s["cameraView"] == analysis["cameraView"]) + 1
        if custom_title:
            title = custom_title
        elif shot_number is not None:
            title = f"Shot {shot_number}"
        else:
            title = f"{analysis['cameraView']} Swing #{view_count}"

        record: Dict[str, Any] = {
            "id": swing_id,
            "title": title,
            "originalFilename": original_filename,
            "sha256": file_hash,
            "createdAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "sessionId": session_id,
            "shotNumber": shot_number,
            "videoUrl": f"/media/{swing_id}/{stored_video_name}",
            "trackUrl": f"/media/{swing_id}/track.json",
            "thumbnailUrl": analysis["positions"]["P7"].get("annotatedUrl")
            or analysis["positions"]["P4"].get("annotatedUrl"),
            **analysis,
        }
        db["swings"].append(record)
        _save_db(db)
        return record, False


def process_tour_comp(
    src_video_path: str,
    player: str,
    club: str = "Iron",
    forced_view: str = "AUTO",
    handedness: str = "RH",
    comp_notes: str = "",
) -> Dict[str, Any]:
    """Analyze a Pro Tour reference video into data/tour_comps/ with full P1-P9 annotations."""
    file_hash = _sha256_file(src_video_path)
    with _DB_LOCK:
        tc_db = _load_tour_comps()
        for existing in tc_db["comps"]:
            if existing.get("sha256") == file_hash:
                return existing

    comp_id = f"comp_{uuid.uuid4().hex[:8]}"
    comp_dir = os.path.join(TOUR_COMPS_DIR, comp_id)
    original_filename = os.path.basename(src_video_path)

    analysis, stored_video_name = _run_vision_and_render(
        src_video_path,
        original_filename,
        comp_dir,
        comp_id,
        "/tour-media",
        handedness=handedness,
        forced_view=forced_view,
    )

    view_label = "DTL" if analysis["cameraView"] == "DTL" else "Face-On"
    record: Dict[str, Any] = {
        "id": comp_id,
        "isTourComp": True,
        "player": player,
        "club": club,
        "title": f"{player} — {club} ({view_label})",
        "compNotes": comp_notes,
        "originalFilename": original_filename,
        "sha256": file_hash,
        "createdAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "videoUrl": f"/tour-media/{comp_id}/{stored_video_name}",
        "trackUrl": f"/tour-media/{comp_id}/track.json",
        "thumbnailUrl": analysis["positions"]["P7"].get("annotatedUrl")
        or analysis["positions"]["P4"].get("annotatedUrl"),
        **analysis,
    }
    with _DB_LOCK:
        tc_db = _load_tour_comps()
        tc_db["comps"].append(record)
        _save_tour_comps(tc_db)
    return record


def reanalyze_existing_swing(
    swing_id: str,
    handedness: Optional[str] = None,
    forced_view: Optional[str] = None,
    new_title: Optional[str] = None,
) -> Dict[str, Any]:
    swing_dir = os.path.join(SWINGS_DIR, swing_id)
    vision_json_path = os.path.join(swing_dir, "vision.json")
    if not os.path.exists(vision_json_path):
        raise FileNotFoundError(f"Swing {swing_id} not found")

    with _DB_LOCK:
        db = _load_db()
        idx = next((i for i, s in enumerate(db["swings"]) if s["id"] == swing_id), -1)
        if idx < 0:
            raise FileNotFoundError(f"Swing {swing_id} not in library")
        cur = db["swings"][idx]

    video_file = next(
        (os.path.join(swing_dir, f) for f in os.listdir(swing_dir) if f.startswith("video.")),
        None,
    )
    if not video_file:
        raise FileNotFoundError("Stored video missing")

    h_val = handedness or cur.get("handedness", "RH")
    v_val = forced_view or cur.get("cameraView", "AUTO")

    if handedness or forced_view:
        cmd = [ENGINE_BIN, video_file, vision_json_path, "--handedness", h_val, "--view", v_val]
        subprocess.run(cmd, check=True, capture_output=True, text=True)

    with open(vision_json_path, "r", encoding="utf-8") as f:
        vision_data = json.load(f)

    if handedness or forced_view:
        live_track = [
            {
                "t": round(float(fr["timestamp"]), 4),
                "grip": [round(float(fr["grip"]["x"]), 1), round(float(fr["grip"]["y"]), 1)],
                "tip": [round(float(fr["shaft"]["tipX"]), 1), round(float(fr["shaft"]["tipY"]), 1)],
                "joints": {
                    k: [round(float(v["x"]), 1), round(float(v["y"]), 1)]
                    for k, v in fr["joints"].items()
                    if v.get("confidence", 0) > 0.15
                },
            }
            for fr in vision_data["frames"]
        ]
        with open(os.path.join(swing_dir, "track.json"), "w", encoding="utf-8") as tf:
            json.dump(live_track, tf)

    with _DB_LOCK:
        db = _load_db()
        ref_id = db.get("referenceByView", {}).get(vision_data["cameraView"])
        ref_rec = next((s for s in db["swings"] if s["id"] == ref_id and s["id"] != swing_id), None)

    analysis = analyze_swing(vision_data, reference_analysis=ref_rec, club_hint=cur.get("originalFilename"))
    frames_dir = os.path.join(swing_dir, "frames")
    frame_files = render_annotated_freeze_frames(video_file, vision_data, analysis, frames_dir)
    analysis["renderVersion"] = RENDER_VERSION
    for p_code, f_dict in frame_files.items():
        if p_code in analysis["positions"]:
            analysis["positions"][p_code]["rawUrl"] = _frame_url("/media", swing_id, f_dict["raw"])
            analysis["positions"][p_code]["annotatedUrl"] = _frame_url("/media", swing_id, f_dict["annotated"])

    with _DB_LOCK:
        db = _load_db()
        idx = next((i for i, s in enumerate(db["swings"]) if s["id"] == swing_id), -1)
        updated = {
            **db["swings"][idx],
            **analysis,
            "title": new_title or db["swings"][idx]["title"],
            "thumbnailUrl": analysis["positions"]["P7"].get("annotatedUrl"),
        }
        db["swings"][idx] = updated
        _save_db(db)
        return updated


def refresh_all_reference_comparisons() -> Dict[str, Any]:
    """Recomputes referenceComparison across all swings whenever the pinned reference swing changes."""
    with _DB_LOCK:
        db = _load_db()
        ref_by_view = db.get("referenceByView", {"DTL": None, "FO": None})
        swings_by_id = {s["id"]: s for s in db["swings"]}

        for i, s in enumerate(db["swings"]):
            swing_dir = os.path.join(SWINGS_DIR, s["id"])
            vpath = os.path.join(swing_dir, "vision.json")
            if not os.path.exists(vpath):
                continue
            with open(vpath, "r", encoding="utf-8") as vf:
                vision_data = json.load(vf)
            ref_id = ref_by_view.get(s["cameraView"])
            ref_rec = swings_by_id.get(ref_id) if (ref_id and ref_id != s["id"]) else None
            recomputed = analyze_swing(vision_data, reference_analysis=ref_rec, club_hint=s.get("originalFilename"))
            s["referenceComparison"] = recomputed["referenceComparison"]
            db["swings"][i] = s

        _save_db(db)
        return db


def compute_collection_summary(db: Dict[str, Any]) -> Dict[str, Any]:
    swings = db.get("swings", [])
    if not swings:
        return {"count": 0}

    avg_score = round(sum(s["overallScore"] for s in swings) / len(swings), 1)
    best_swing = max(swings, key=lambda s: s["overallScore"])
    dtl_swings = [s for s in swings if s["cameraView"] == "DTL"]
    fo_swings = [s for s in swings if s["cameraView"] == "FO"]

    # Aggregate recurring faults across the batch
    fault_counts: Dict[str, Dict[str, Any]] = {}
    for s in swings:
        for flt in s.get("faults", []):
            if flt["severity"] == "positive":
                continue
            key = flt["title"]
            if key not in fault_counts:
                fault_counts[key] = {
                    "title": key,
                    "count": 0,
                    "severity": flt["severity"],
                    "drill": flt["drill"],
                    "positions": flt["positions"],
                    "cameraView": s["cameraView"],
                }
            fault_counts[key]["count"] += 1

    recurring = sorted(fault_counts.values(), key=lambda x: (-x["count"], x["severity"]))
    avg_tempo = round(sum(s["tempo"]["ratio"] for s in swings) / len(swings), 2)

    return {
        "count": len(swings),
        "dtlCount": len(dtl_swings),
        "foCount": len(fo_swings),
        "averageScore": avg_score,
        "bestSwingId": best_swing["id"],
        "bestSwingTitle": best_swing["title"],
        "bestSwingScore": best_swing["overallScore"],
        "averageTempoRatio": avg_tempo,
        "recurringPriorities": recurring[:4],
    }


# --------------------------------------------------------------------------------------
# Practice sessions: batch upload -> background analysis queue -> session report
# --------------------------------------------------------------------------------------

_JOB_QUEUE: "queue.Queue[Dict[str, Any]]" = queue.Queue()
_WORKERS_STARTED = False
SESSION_WORKERS = int(os.environ.get("GROOVED_SESSION_WORKERS", "2"))


def _find_session(sess_db: Dict[str, Any], session_id: str) -> Optional[Dict[str, Any]]:
    return next((s for s in sess_db["sessions"] if s["id"] == session_id), None)


def _refresh_session_status(sess: Dict[str, Any]) -> None:
    done = sess.get("processed", 0)
    if not sess.get("finalized"):
        sess["status"] = "uploading"
    elif done >= sess.get("uploaded", 0):
        sess["status"] = "complete"
    else:
        sess["status"] = "processing"


def create_session(name: Optional[str], handedness: str, view: str, expected: int) -> Dict[str, Any]:
    now = time.localtime()
    sess = {
        "id": f"ses_{uuid.uuid4().hex[:8]}",
        "name": (name or "").strip() or time.strftime("Session · %b %-d, %-I:%M %p", now),
        "createdAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "handedness": handedness,
        "view": view,
        "status": "uploading",
        "finalized": False,
        "expected": max(0, int(expected or 0)),
        "uploaded": 0,
        "processed": 0,
        "failed": [],
        "shots": [],
    }
    with _DB_LOCK:
        sess_db = _load_sessions()
        sess_db["sessions"].insert(0, sess)
        _save_sessions(sess_db)
    return sess


def _process_session_job(job: Dict[str, Any]) -> None:
    sid, shot, fname, tmp_path = job["sessionId"], job["shot"], job["filename"], job["path"]
    try:
        rec, is_dup = process_video_into_library(
            tmp_path,
            fname,
            handedness=job["handedness"],
            forced_view=job["view"],
            session_id=sid,
            shot_number=shot,
        )
        with _DB_LOCK:
            sess_db = _load_sessions()
            sess = _find_session(sess_db, sid)
            if sess is not None:
                sess["pending"] = [p for p in sess.get("pending", []) if p.get("path") != tmp_path]
                if not any(x["swingId"] == rec["id"] for x in sess["shots"]):
                    sess["shots"].append({"shot": shot, "swingId": rec["id"], "file": fname, "duplicate": is_dup})
                    sess["shots"].sort(key=lambda x: x["shot"])
                sess["processed"] = sess.get("processed", 0) + 1
                _refresh_session_status(sess)
                _save_sessions(sess_db)
    except Exception as exc:  # keep the queue alive; surface the failure on the session
        with _DB_LOCK:
            sess_db = _load_sessions()
            sess = _find_session(sess_db, sid)
            if sess is not None:
                sess["pending"] = [p for p in sess.get("pending", []) if p.get("path") != tmp_path]
                sess["failed"].append({"shot": shot, "file": fname, "error": str(exc)[:400]})
                sess["processed"] = sess.get("processed", 0) + 1
                _refresh_session_status(sess)
                _save_sessions(sess_db)
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)


def _session_worker() -> None:
    while True:
        job = _JOB_QUEUE.get()
        try:
            _process_session_job(job)
        finally:
            _JOB_QUEUE.task_done()


def start_session_workers() -> None:
    global _WORKERS_STARTED
    if _WORKERS_STARTED:
        return
    _WORKERS_STARTED = True
    for i in range(max(1, SESSION_WORKERS)):
        threading.Thread(target=_session_worker, name=f"grooved-session-{i}", daemon=True).start()


def resume_interrupted_sessions() -> None:
    """Re-queues uploads that were waiting for analysis when the app last quit."""
    jobs = []
    with _DB_LOCK:
        sess_db = _load_sessions()
        for sess in sess_db["sessions"]:
            if sess.get("status") == "complete":
                continue
            sess["finalized"] = True  # an unfinished upload from a previous launch is closed with what arrived
            for p in sess.get("pending", []):
                if os.path.exists(p.get("path", "")):
                    jobs.append({
                        "sessionId": sess["id"],
                        "shot": p["shot"],
                        "filename": p["file"],
                        "path": p["path"],
                        "handedness": sess.get("handedness", "RH"),
                        "view": sess.get("view", "AUTO"),
                    })
                else:
                    sess["failed"].append({"shot": p["shot"], "file": p["file"], "error": "Upload was interrupted"})
                    sess["processed"] = sess.get("processed", 0) + 1
            sess["pending"] = [p for p in sess.get("pending", []) if os.path.exists(p.get("path", ""))]
            _refresh_session_status(sess)
        _save_sessions(sess_db)
    for job in jobs:
        _JOB_QUEUE.put(job)


def enqueue_session_file(session_id: str, shot: int, fname: str, payload: bytes) -> Dict[str, Any]:
    tmp_dir = os.path.join(DATA_DIR, "tmp_uploads")
    os.makedirs(tmp_dir, exist_ok=True)
    tmp_path = os.path.join(tmp_dir, f"{uuid.uuid4().hex}_{os.path.basename(fname)}")
    with _DB_LOCK:
        sess_db = _load_sessions()
        sess = _find_session(sess_db, session_id)
        if sess is None:
            raise FileNotFoundError("Session not found")
        with open(tmp_path, "wb") as tf:
            tf.write(payload)
        sess["uploaded"] = sess.get("uploaded", 0) + 1
        sess.setdefault("pending", []).append({"shot": shot, "file": os.path.basename(fname), "path": tmp_path})
        _refresh_session_status(sess)
        _save_sessions(sess_db)
        job = {
            "sessionId": session_id,
            "shot": shot,
            "filename": os.path.basename(fname),
            "path": tmp_path,
            "handedness": sess.get("handedness", "RH"),
            "view": sess.get("view", "AUTO"),
        }
    _JOB_QUEUE.put(job)
    return sess


def _session_shots(sess: Dict[str, Any], swings_by_id: Dict[str, Dict[str, Any]]) -> List[Tuple[int, Dict[str, Any]]]:
    return [(x["shot"], swings_by_id[x["swingId"]]) for x in sess.get("shots", []) if x["swingId"] in swings_by_id]


def _session_summaries(db: Dict[str, Any]) -> List[Dict[str, Any]]:
    swings_by_id = {s["id"]: s for s in db["swings"]}
    with _DB_LOCK:
        sess_db = _load_sessions()
    out = []
    for sess in sess_db["sessions"]:
        shots = _session_shots(sess, swings_by_id)
        screened = _screen_shots(shots) if shots else {}
        scores = [r["overallScore"] for _, r in shots if not screened[r["id"]]["excluded"]]
        avg = round(sum(scores) / len(scores), 1) if scores else None
        out.append({
            **{k: sess.get(k) for k in ("id", "name", "createdAt", "status", "expected", "uploaded", "processed", "handedness", "view")},
            "failedCount": len(sess.get("failed", [])),
            "failed": sess.get("failed", []),
            "shotCount": len(shots),
            "swingIds": [r["id"] for _, r in sorted(shots, key=lambda t: t[0])],
            "score": avg,
            "views": sorted({r["cameraView"] for _, r in shots}),
            "coverThumbnailUrl": max(shots, key=lambda t: t[1]["overallScore"])[1].get("thumbnailUrl") if shots else None,
        })
    return out


def get_session_report(session_id: str) -> Optional[Dict[str, Any]]:
    with _DB_LOCK:
        db = _load_db()
        sess = _find_session(_load_sessions(), session_id)
    if sess is None:
        return None
    swings_by_id = {s["id"]: s for s in db["swings"]}
    report = build_session_report(sess, _session_shots(sess, swings_by_id))
    report["status"] = sess.get("status")
    report["failed"] = sess.get("failed", [])
    return report


def delete_session(session_id: str) -> None:
    with _DB_LOCK:
        sess_db = _load_sessions()
        sess_db["sessions"] = [s for s in sess_db["sessions"] if s["id"] != session_id]
        _save_sessions(sess_db)
        db = _load_db()
        doomed = [s["id"] for s in db["swings"] if s.get("sessionId") == session_id]
        db["swings"] = [s for s in db["swings"] if s["id"] not in doomed]
        for v in ("DTL", "FO"):
            if db.get("referenceByView", {}).get(v) in doomed:
                db["referenceByView"][v] = None
        _save_db(db)
    for sid in doomed:
        shutil.rmtree(os.path.join(SWINGS_DIR, sid), ignore_errors=True)


def _unlink_swing_from_sessions(swing_id: str) -> None:
    with _DB_LOCK:
        sess_db = _load_sessions()
        for sess in sess_db["sessions"]:
            sess["shots"] = [x for x in sess.get("shots", []) if x["swingId"] != swing_id]
        _save_sessions(sess_db)


def _library_payload(db: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    if db is None:
        with _DB_LOCK:
            db = _load_db()
    return {
        "swings": db["swings"],
        "referenceByView": db.get("referenceByView", {"DTL": None, "FO": None}),
        "summary": compute_collection_summary(db),
        "sessions": _session_summaries(db),
        "scoringVersion": SCORING_VERSION,
        "maintenance": dict(_MAINTENANCE),
    }


_MAINTENANCE: Dict[str, Any] = {"running": False, "done": 0, "total": 0}


def _needs_rescore(rec: Dict[str, Any]) -> bool:
    return (
        rec.get("scoringVersion") != SCORING_VERSION
        or rec.get("renderVersion") != RENDER_VERSION
        or any("plausible" not in m for m in rec.get("metrics", []))
    )


def migrate_scoring_if_needed() -> None:
    """Re-scores (and re-renders) swings and Tour comps analyzed with an older scoring model."""
    with _DB_LOCK:
        stale = [s["id"] for s in _load_db()["swings"] if _needs_rescore(s)]
        stale_comps = [c["id"] for c in _load_tour_comps()["comps"] if _needs_rescore(c)]
    if not stale and not stale_comps:
        return
    _MAINTENANCE.update({"running": True, "done": 0, "total": len(stale) + len(stale_comps)})
    print(f"[Grooved] Re-scoring {len(stale)} swings and {len(stale_comps)} Tour comps with scoring model v{SCORING_VERSION}...", flush=True)
    for sid in stale:
        try:
            reanalyze_existing_swing(sid)
        except Exception as e:
            print(f"  ! Could not re-score swing {sid}: {e}", flush=True)
        _MAINTENANCE["done"] += 1
    for cid in stale_comps:
        try:
            comp_dir = os.path.join(TOUR_COMPS_DIR, cid)
            with open(os.path.join(comp_dir, "vision.json"), "r", encoding="utf-8") as f:
                vision_data = json.load(f)
            video_file = next(os.path.join(comp_dir, f) for f in os.listdir(comp_dir) if f.startswith("video."))
            with _DB_LOCK:
                tc_meta = next((c for c in _load_tour_comps()["comps"] if c["id"] == cid), {})
            analysis = analyze_swing(vision_data, club_hint=tc_meta.get("club") or tc_meta.get("title"))
            frame_files = render_annotated_freeze_frames(video_file, vision_data, analysis, os.path.join(comp_dir, "frames"))
            analysis["renderVersion"] = RENDER_VERSION
            for p_code, f_dict in frame_files.items():
                if p_code in analysis["positions"]:
                    analysis["positions"][p_code]["rawUrl"] = _frame_url("/tour-media", cid, f_dict["raw"])
                    analysis["positions"][p_code]["annotatedUrl"] = _frame_url("/tour-media", cid, f_dict["annotated"])
            with _DB_LOCK:
                tc_db = _load_tour_comps()
                for i, c in enumerate(tc_db["comps"]):
                    if c["id"] == cid:
                        tc_db["comps"][i] = {**c, **analysis, "thumbnailUrl": analysis["positions"]["P7"].get("annotatedUrl")}
                _save_tour_comps(tc_db)
        except Exception as e:
            print(f"  ! Could not re-score Tour comp {cid}: {e}", flush=True)
        _MAINTENANCE["done"] += 1
    _MAINTENANCE["running"] = False
    print("[Grooved] Re-scoring complete.", flush=True)


def _parse_multipart(content_type: str, body: bytes) -> Tuple[Dict[str, str], List[Tuple[str, bytes]]]:
    """Parses a multipart/form-data payload with the standard library email parser (modern policy)."""
    header_bytes = f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n".encode("utf-8")
    msg = email.parser.BytesParser(policy=email.policy.default).parsebytes(header_bytes + body)
    fields: Dict[str, str] = {}
    files: List[Tuple[str, bytes]] = []
    if msg.is_multipart():
        for part in msg.iter_parts():
            name = part.get_param("name", header="content-disposition")
            fname = part.get_filename()
            payload = part.get_payload(decode=True) or b""
            if fname:
                files.append((os.path.basename(fname), payload))
            elif name:
                fields[str(name)] = payload.decode("utf-8", errors="replace")
    return fields, files


class SwingRequestHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args: Any) -> None:
        return  # Keep console tidy

    def _send_json(self, data: Any, status: int = 200) -> None:
        raw = json.dumps(data).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def _serve_file(self, file_path: str) -> None:
        if not os.path.isfile(file_path):
            self.send_error(HTTPStatus.NOT_FOUND, "File not found")
            return
        ctype, _ = mimetypes.guess_type(file_path)
        ctype = ctype or "application/octet-stream"
        file_size = os.path.getsize(file_path)
        range_header = self.headers.get("Range")

        if range_header:
            m = re.match(r"bytes=(\d*)-(\d*)", range_header)
            if m:
                start = int(m.group(1)) if m.group(1) else 0
                end = int(m.group(2)) if m.group(2) else file_size - 1
                end = min(end, file_size - 1)
                if start <= end < file_size:
                    length = end - start + 1
                    self.send_response(HTTPStatus.PARTIAL_CONTENT)
                    self.send_header("Content-Type", ctype)
                    self.send_header("Accept-Ranges", "bytes")
                    self.send_header("Content-Range", f"bytes {start}-{end}/{file_size}")
                    self.send_header("Content-Length", str(length))
                    self.send_header("Access-Control-Allow-Origin", "*")
                    self.end_headers()
                    with open(file_path, "rb") as f:
                        f.seek(start)
                        remaining = length
                        while remaining > 0:
                            chunk = f.read(min(65536, remaining))
                            if not chunk:
                                break
                            self.wfile.write(chunk)
                            remaining -= len(chunk)
                    return

        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(file_size))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        with open(file_path, "rb") as f:
            shutil.copyfileobj(f, self.wfile)

    def do_OPTIONS(self) -> None:
        self.send_response(HTTPStatus.NO_CONTENT)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Range")
        self.end_headers()

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        if path == "/api/swings":
            self._send_json(_library_payload())
            return

        if path == "/api/tour-comps":
            with _DB_LOCK:
                tc_db = _load_tour_comps()
            self._send_json({"comps": tc_db.get("comps", [])})
            return

        if path == "/api/sessions":
            self._send_json({"sessions": _library_payload()["sessions"]})
            return

        m_rep = re.match(r"^/api/sessions/([a-zA-Z0-9_-]+)/report$", path)
        if m_rep:
            report = get_session_report(m_rep.group(1))
            if report is None:
                self._send_json({"error": "Session not found"}, status=404)
            else:
                self._send_json(report)
            return

        if path.startswith("/media/"):
            rel = path[len("/media/") :]
            safe_rel = os.path.normpath(rel)
            if safe_rel.startswith(".."):
                self.send_error(HTTPStatus.FORBIDDEN)
                return
            self._serve_file(os.path.join(SWINGS_DIR, safe_rel))
            return

        if path.startswith("/tour-media/"):
            rel = path[len("/tour-media/") :]
            safe_rel = os.path.normpath(rel)
            if safe_rel.startswith(".."):
                self.send_error(HTTPStatus.FORBIDDEN)
                return
            self._serve_file(os.path.join(TOUR_COMPS_DIR, safe_rel))
            return

        # Serve Frontend SPA
        if path == "/" or path == "/index.html":
            self._serve_file(os.path.join(FRONTEND_DIR, "index.html"))
            return

        cand = os.path.normpath(os.path.join(FRONTEND_DIR, path.lstrip("/")))
        if cand.startswith(FRONTEND_DIR) and os.path.isfile(cand):
            self._serve_file(cand)
            return

        self._serve_file(os.path.join(FRONTEND_DIR, "index.html"))

    def do_POST(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length) if length > 0 else b""

        try:
            if path == "/api/swings/upload":
                ctype = self.headers.get("Content-Type", "")
                fields, files = _parse_multipart(ctype, body)
                handed = fields.get("handedness", "RH").upper()
                view = fields.get("view", "AUTO").upper()
                added = []
                duplicates = []
                tmp_dir = os.path.join(DATA_DIR, "tmp_uploads")
                os.makedirs(tmp_dir, exist_ok=True)

                for fname, payload in files:
                    tmp_path = os.path.join(tmp_dir, f"{uuid.uuid4().hex}_{fname}")
                    with open(tmp_path, "wb") as tf:
                        tf.write(payload)
                    try:
                        rec, is_dup = process_video_into_library(tmp_path, fname, handedness=handed, forced_view=view)
                        if is_dup:
                            duplicates.append(rec["id"])
                        else:
                            added.append(rec)
                    finally:
                        if os.path.exists(tmp_path):
                            os.remove(tmp_path)

                self._send_json({"added": added, "duplicates": duplicates, **_library_payload()})
                return

            if path == "/api/sessions":
                payload = json.loads(body.decode("utf-8") or "{}")
                sess = create_session(
                    payload.get("name"),
                    str(payload.get("handedness", "RH")).upper(),
                    str(payload.get("view", "AUTO")).upper(),
                    int(payload.get("expected", 0) or 0),
                )
                self._send_json({"session": sess, **_library_payload()})
                return

            m_files = re.match(r"^/api/sessions/([a-zA-Z0-9_-]+)/files$", path)
            if m_files:
                fields, files = _parse_multipart(self.headers.get("Content-Type", ""), body)
                if not files:
                    self._send_json({"error": "No video file in upload"}, status=400)
                    return
                shot = int(fields.get("shot", "0") or 0)
                sess = None
                for i, (fname, payload) in enumerate(files):
                    sess = enqueue_session_file(m_files.group(1), shot + i, fname, payload)
                self._send_json({"session": sess})
                return

            m_fin = re.match(r"^/api/sessions/([a-zA-Z0-9_-]+)/finalize$", path)
            if m_fin:
                with _DB_LOCK:
                    sess_db = _load_sessions()
                    sess = _find_session(sess_db, m_fin.group(1))
                    if sess is None:
                        self._send_json({"error": "Session not found"}, status=404)
                        return
                    sess["finalized"] = True
                    _refresh_session_status(sess)
                    _save_sessions(sess_db)
                self._send_json(_library_payload())
                return

            m_ren = re.match(r"^/api/sessions/([a-zA-Z0-9_-]+)/rename$", path)
            if m_ren:
                payload = json.loads(body.decode("utf-8") or "{}")
                with _DB_LOCK:
                    sess_db = _load_sessions()
                    sess = _find_session(sess_db, m_ren.group(1))
                    if sess is not None and str(payload.get("name", "")).strip():
                        sess["name"] = str(payload["name"]).strip()[:80]
                        _save_sessions(sess_db)
                self._send_json(_library_payload())
                return

            if path == "/api/swings/set-reference":
                payload = json.loads(body.decode("utf-8") or "{}")
                view = payload.get("view")
                swing_id = payload.get("swingId")  # None clears reference
                with _DB_LOCK:
                    db = _load_db()
                    if "referenceByView" not in db:
                        db["referenceByView"] = {"DTL": None, "FO": None}
                    if view in ("DTL", "FO"):
                        db["referenceByView"][view] = swing_id
                    _save_db(db)
                db = refresh_all_reference_comparisons()
                self._send_json(_library_payload(db))
                return

            m_re = re.match(r"^/api/swings/([a-zA-Z0-9_-]+)/reanalyze$", path)
            if m_re:
                sid = m_re.group(1)
                payload = json.loads(body.decode("utf-8") or "{}")
                updated = reanalyze_existing_swing(
                    sid,
                    handedness=payload.get("handedness"),
                    forced_view=payload.get("view"),
                    new_title=payload.get("title"),
                )
                self._send_json({"swing": updated, **_library_payload()})
                return

            self.send_error(HTTPStatus.NOT_FOUND, "Unknown endpoint")
        except Exception as exc:
            self._send_json({"error": str(exc)}, status=500)

    def do_DELETE(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        m_sess = re.match(r"^/api/sessions/([a-zA-Z0-9_-]+)$", parsed.path)
        if m_sess:
            delete_session(m_sess.group(1))
            db = refresh_all_reference_comparisons()
            self._send_json(_library_payload(db))
            return
        m = re.match(r"^/api/swings/([a-zA-Z0-9_-]+)$", parsed.path)
        if not m:
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        sid = m.group(1)
        with _DB_LOCK:
            db = _load_db()
            db["swings"] = [s for s in db["swings"] if s["id"] != sid]
            for v in ("DTL", "FO"):
                if db.get("referenceByView", {}).get(v) == sid:
                    db["referenceByView"][v] = None
            _save_db(db)
        shutil.rmtree(os.path.join(SWINGS_DIR, sid), ignore_errors=True)
        _unlink_swing_from_sessions(sid)
        db = refresh_all_reference_comparisons()
        self._send_json(_library_payload(db))


def ingest_sample_videos_if_empty() -> None:
    db = _load_db()
    if not db["swings"] and os.path.isdir(SAMPLE_VIDEOS_DIR):
        files = sorted(
            f for f in os.listdir(SAMPLE_VIDEOS_DIR) if f.lower().endswith((".mp4", ".mov", ".m4v"))
        )
        if files:
            print(f"[Grooved] Auto-analyzing {len(files)} videos in sample_videos/...")
            for fname in files:
                fpath = os.path.join(SAMPLE_VIDEOS_DIR, fname)
                try:
                    rec, is_dup = process_video_into_library(fpath, fname, handedness="RH", forced_view="AUTO")
                    if is_dup:
                        print(f"  - Skipped duplicate clip: {fname} (matches {rec['title']})")
                    else:
                        print(f"  + Analyzed {rec['title']} ({rec['cameraView']}): Grade {rec['overallGrade']} ({rec['overallScore']})")
                except Exception as e:
                    print(f"  ! Error processing {fname}: {e}")
            db = _load_db()

    # Ensure initial sample swings are grouped into a starter session if no sessions exist yet
    if db["swings"] and not os.path.exists(SESSIONS_JSON_PATH):
        sess = {
            "id": "ses_sample01",
            "name": "Range Session · Irons",
            "createdAt": db["swings"][0].get("createdAt", time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())),
            "handedness": "RH",
            "view": "AUTO",
            "status": "complete",
            "finalized": True,
            "expected": len(db["swings"]),
            "uploaded": len(db["swings"]),
            "processed": len(db["swings"]),
            "failed": [],
            "shots": [],
        }
        for idx, s in enumerate(db["swings"], start=1):
            s["sessionId"] = sess["id"]
            s["shotNumber"] = idx
            sess["shots"].append({
                "shot": idx,
                "swingId": s["id"],
                "file": s.get("originalFilename", f"shot_{idx}.mov"),
                "duplicate": False,
            })
        _save_sessions({"sessions": [sess]})
        _save_db(db)


class FastThreadingHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True

    def server_bind(self) -> None:
        import socketserver
        socketserver.TCPServer.server_bind(self)
        host, port = self.server_address[:2]
        self.server_name = str(host)
        self.server_port = int(port)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Grooved Local macOS Golf Analyzer")
    parser.add_argument("--port", type=int, default=8420)
    parser.add_argument("--ingest-only", action="store_true")
    args = parser.parse_args()

    if args.ingest_only:
        ingest_sample_videos_if_empty()
        migrate_scoring_if_needed()
        raise SystemExit(0)

    def _background_boot() -> None:
        ingest_sample_videos_if_empty()
        migrate_scoring_if_needed()

    start_session_workers()
    resume_interrupted_sessions()
    server = FastThreadingHTTPServer(("127.0.0.1", args.port), SwingRequestHandler)
    threading.Thread(target=_background_boot, name="grooved-boot", daemon=True).start()
    print(f"\n⛳ Grooved Golf Analyzer running locally at http://127.0.0.1:{args.port}\n", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down...")
        server.server_close()
