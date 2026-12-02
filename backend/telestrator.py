"""
Studio telestrator: renders P1..P9 freeze frames with swing-plane corridors, tush line, head box,
stability posts, backswing/downswing path arcs and protractor angles (2x supersampled, anti-aliased).

Style: thin, crisp lines with a soft shadow for legibility, a restrained palette that matches the
studio UI, and small neutral labels. Line widths and text scale with the video resolution so the
overlay reads the same on a 720p broadcast clip and a 4K slow-motion export. The frame itself stays
clean — position names, grades and callouts are shown by the studio UI (and added as a caption on export).
"""

from __future__ import annotations

import math
import os
import subprocess
from typing import Any, Dict, List, Tuple

from PIL import Image, ImageDraw, ImageFont

RENDER_VERSION = 3

# Studio palette (RGB) — matches the app accent; status colors match the UI
C_BACK = (90, 167, 240)    # backswing path, shoulder plane, arc width
C_DOWN = (240, 140, 80)    # downswing path, clubhead
C_PLANE = (242, 209, 107)  # shaft plane, trail post, lag
C_WHITE = (245, 245, 245)
C_GOOD = (63, 191, 106)
C_WARN = (242, 181, 68)
C_BAD = (229, 83, 75)
SHADOW = (0, 0, 0, 80)


def _rgba(c: Tuple[int, int, int], a: int = 235) -> Tuple[int, int, int, int]:
    return (c[0], c[1], c[2], a)


def _status_rgb(status: str) -> Tuple[int, int, int]:
    return C_GOOD if status == "tour" else (C_WARN if status == "solid" else C_BAD)


def _load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = (
        [
            "/System/Library/Fonts/SFNS.ttf",
            "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
            "/System/Library/Fonts/HelveticaNeue.ttc",
            "/Library/Fonts/Arial Unicode.ttf",
        ]
        if bold
        else [
            "/System/Library/Fonts/SFNS.ttf",
            "/System/Library/Fonts/HelveticaNeue.ttc",
            "/System/Library/Fonts/Supplemental/Arial.ttf",
        ]
    )
    for path in candidates:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size=size)
            except Exception:
                continue
    return ImageFont.load_default()


def _catmull_rom_chain(pts: List[Tuple[float, float]], subdivisions: int = 6) -> List[Tuple[float, float]]:
    if len(pts) < 3:
        return pts
    out: List[Tuple[float, float]] = []
    ext = [pts[0]] + pts + [pts[-1]]
    for i in range(1, len(ext) - 2):
        p0, p1, p2, p3 = ext[i - 1], ext[i], ext[i + 1], ext[i + 2]
        for s in range(subdivisions):
            t = s / float(subdivisions)
            t2 = t * t
            t3 = t2 * t
            x = 0.5 * (
                (2.0 * p1[0])
                + (-p0[0] + p2[0]) * t
                + (2.0 * p0[0] - 5.0 * p1[0] + 4.0 * p2[0] - p3[0]) * t2
                + (-p0[0] + 3.0 * p1[0] - 3.0 * p2[0] + p3[0]) * t3
            )
            y = 0.5 * (
                (2.0 * p1[1])
                + (-p0[1] + p2[1]) * t
                + (2.0 * p0[1] - 5.0 * p1[1] + 4.0 * p2[1] - p3[1]) * t2
                + (-p0[1] + 3.0 * p1[1] - 3.0 * p2[1] + p3[1]) * t3
            )
            out.append((x, y))
    out.append(pts[-1])
    return out


def _draw_dashed_line(
    draw: ImageDraw.ImageDraw,
    p1: Tuple[float, float],
    p2: Tuple[float, float],
    color: Tuple[int, int, int, int],
    width: int = 4,
    dash_len: float = 22.0,
    gap_len: float = 14.0,
) -> None:
    dx = p2[0] - p1[0]
    dy = p2[1] - p1[1]
    dist = math.hypot(dx, dy)
    if dist < 1.0:
        return
    ux, uy = dx / dist, dy / dist
    pos = 0.0
    while pos < dist:
        end = min(dist, pos + dash_len)
        a = (p1[0] + ux * pos, p1[1] + uy * pos)
        b = (p1[0] + ux * end, p1[1] + uy * end)
        draw.line([a, b], fill=color, width=width)
        pos += dash_len + gap_len


# ---------------------------------------------------------------- drawing primitives

def _line(draw: ImageDraw.ImageDraw, pts: List[Tuple[float, float]], color, width: float, shadow: bool = True) -> None:
    if len(pts) < 2:
        return
    if shadow:
        draw.line(pts, fill=SHADOW, width=max(1, int(round(width * 2.2))), joint="curve")
    draw.line(pts, fill=color, width=max(1, int(round(width))), joint="curve")


def _dashed(draw, p1, p2, color, width: float, dash: float, gap: float, shadow: bool = True) -> None:
    if shadow:
        _draw_dashed_line(draw, p1, p2, SHADOW, width=max(1, int(round(width * 2.2))), dash_len=dash, gap_len=gap)
    _draw_dashed_line(draw, p1, p2, color, width=max(1, int(round(width))), dash_len=dash, gap_len=gap)


def _path(draw, pts: List[Tuple[float, float]], color, width: float, u: float, arrow: bool, shadow: bool = True) -> None:
    if len(pts) < 2:
        return
    smooth = _catmull_rom_chain(pts, subdivisions=5)
    _line(draw, smooth, color, width, shadow=shadow)
    if arrow and len(smooth) >= 10:
        i = int(len(smooth) * 0.62)
        p_prev, p_cur = smooth[max(0, i - 2)], smooth[i]
        ang = math.atan2(p_cur[1] - p_prev[1], p_cur[0] - p_prev[0])
        wing = 5.5 * u
        left = (p_cur[0] - wing * math.cos(ang - 0.5), p_cur[1] - wing * math.sin(ang - 0.5))
        right = (p_cur[0] - wing * math.cos(ang + 0.5), p_cur[1] - wing * math.sin(ang + 0.5))
        draw.polygon([p_cur, left, right], fill=color)


def _dot(draw, pt, r: float, fill, ring=(14, 14, 14, 200), ring_w: float = 1.0) -> None:
    draw.ellipse([pt[0] - r - ring_w, pt[1] - r - ring_w, pt[0] + r + ring_w, pt[1] + r + ring_w], fill=ring)
    draw.ellipse([pt[0] - r, pt[1] - r, pt[0] + r, pt[1] + r], fill=fill)


def _label(draw, pos, text: str, font, accent: Tuple[int, int, int], center: bool = False, right: bool = False) -> None:
    """Small neutral pill: translucent dark background, colored key dot, white text."""
    bbox = draw.textbbox((0, 0), text, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    h = th * 1.9
    pad = h * 0.42
    dot_r = h * 0.16
    w = pad + dot_r * 2 + pad * 0.7 + tw + pad
    x0 = pos[0] - w * 0.5 if center else (pos[0] - w if right else pos[0])
    y0 = pos[1] - h * 0.5 if center else pos[1]
    draw.rounded_rectangle([x0, y0, x0 + w, y0 + h], radius=h * 0.5, fill=(12, 12, 12, 175))
    cy = y0 + h * 0.5
    draw.ellipse([x0 + pad, cy - dot_r, x0 + pad + 2 * dot_r, cy + dot_r], fill=_rgba(accent, 255))
    draw.text((x0 + pad + 2 * dot_r + pad * 0.7, cy - th * 0.5 - bbox[1]), text, font=font, fill=(245, 245, 245, 245))


def _angle(draw, vertex, ray_a, ray_b, radius: float, color: Tuple[int, int, int], label: str, font, u: float) -> None:
    ang_a = math.degrees(math.atan2(ray_a[1] - vertex[1], ray_a[0] - vertex[0]))
    ang_b = math.degrees(math.atan2(ray_b[1] - vertex[1], ray_b[0] - vertex[0]))
    diff = (ang_b - ang_a + 180.0) % 360.0 - 180.0
    start, end = (ang_a, ang_a + diff) if diff >= 0 else (ang_a + diff, ang_a)
    box = [vertex[0] - radius, vertex[1] - radius, vertex[0] + radius, vertex[1] + radius]
    draw.pieslice(box, start=start, end=end, fill=_rgba(color, 40))
    draw.arc(box, start=start, end=end, fill=_rgba(color, 240), width=max(1, int(round(2.6 * u))))
    mid = math.radians(0.5 * (start + end))
    off = radius + 34.0 * u
    _label(draw, (vertex[0] + off * math.cos(mid), vertex[1] + off * math.sin(mid)), label, font, color, center=True)


def _head_box(draw, ref_box: List[float], S: int, u: float) -> None:
    hb = [v * S for v in ref_box]
    rect = [hb[0], hb[1], hb[0] + hb[2], hb[1] + hb[3]]
    draw.rounded_rectangle(rect, radius=8 * u, outline=(0, 0, 0, 70), width=max(1, int(round(4.5 * u))))
    draw.rounded_rectangle(rect, radius=8 * u, outline=(245, 245, 245, 170), width=max(1, int(round(2.0 * u))))


# ---------------------------------------------------------------- frame extraction

def extract_raw_frames_ffmpeg(
    video_path: str,
    frame_indices: Dict[str, int],
    out_dir: str,
) -> Dict[str, str]:
    """
    Extracts exact frame indices from video_path using ffmpeg in a single fast pass.
    Returns mapping {p_code: raw_image_path}.
    """
    os.makedirs(out_dir, exist_ok=True)
    unique_indices = sorted(set(frame_indices.values()))
    select_expr = "+".join(f"eq(n\\,{idx})" for idx in unique_indices)
    tmp_pattern = os.path.join(out_dir, "_extract_%03d.jpg")

    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        video_path,
        "-vf",
        f"select='{select_expr}'",
        "-vsync",
        "0",
        "-q:v",
        "2",
        tmp_pattern,
        "-loglevel",
        "error",
    ]
    subprocess.run(cmd, check=True)

    idx_to_extracted: Dict[int, str] = {}
    for seq_i, f_idx in enumerate(unique_indices, start=1):
        p = os.path.join(out_dir, f"_extract_{seq_i:03d}.jpg")
        if os.path.exists(p):
            idx_to_extracted[f_idx] = p

    raw_paths: Dict[str, str] = {}
    for p_code, f_idx in frame_indices.items():
        src = idx_to_extracted.get(f_idx)
        dst = os.path.join(out_dir, f"{p_code}_raw.jpg")
        if src and os.path.exists(src):
            with open(src, "rb") as rf, open(dst, "wb") as wf:
                wf.write(rf.read())
            raw_paths[p_code] = dst

    for f in idx_to_extracted.values():
        if os.path.exists(f):
            os.remove(f)

    return raw_paths


# ---------------------------------------------------------------- telestrator

def render_annotated_freeze_frames(
    video_path: str,
    vision: Dict[str, Any],
    analysis: Dict[str, Any],
    out_dir: str,
) -> Dict[str, Dict[str, str]]:
    """
    Extracts P1..P9 freeze frames and renders 2x-supersampled telestrator overlays.
    Returns {p_code: {"raw": filename, "annotated": filename}}.
    """
    os.makedirs(out_dir, exist_ok=True)
    positions = analysis["positions"]
    frame_indices = {p: int(info["frameIndex"]) for p, info in positions.items()}
    raw_paths = extract_raw_frames_ffmpeg(video_path, frame_indices, out_dir)

    view = analysis["cameraView"]
    ref = analysis["referenceLines"]
    frames = vision["frames"]
    metrics_by_id = {m["id"]: m for m in analysis["metrics"]}

    p1_idx, p4_idx, p8_idx = frame_indices["P1"], frame_indices["P4"], frame_indices["P8"]
    result_files: Dict[str, Dict[str, str]] = {}

    for p_code in ["P1", "P2", "P3", "P4", "P5", "P6", "P7", "P8", "P9"]:
        raw_path = raw_paths.get(p_code)
        if not raw_path or not os.path.exists(raw_path):
            continue

        base_img = Image.open(raw_path).convert("RGBA")
        w, h = base_img.size
        S = 2  # supersampling factor
        overlay = Image.new("RGBA", (w * S, h * S), (0, 0, 0, 0))
        draw = ImageDraw.Draw(overlay)

        # One "unit" = 1px on a frame whose short side is 1080px, in supersampled space
        u = max(0.6, min(w, h) / 1080.0) * S
        font = _load_font(max(12, int(round(25 * u))), bold=True)

        p_info = positions[p_code]
        cur_idx = int(p_info["frameIndex"])
        lm = {k: (v[0] * S, v[1] * S) for k, v in p_info["landmarks"].items()}

        def sc(pt: List[float]) -> Tuple[float, float]:
            return (pt[0] * S, pt[1] * S)

        dash, gap = 11.0 * u, 7.0 * u

        if view == "DTL":
            ball_pt = sc(ref["ball"])
            shaft_top = sc(ref["shaftPlaneTop"])
            shoulder_top = sc(ref["shoulderPlaneTop"])

            # Swing-plane corridor between the shaft plane and the shoulder plane
            draw.polygon([ball_pt, shaft_top, shoulder_top], fill=(255, 255, 255, 16))
            _dashed(draw, ball_pt, shaft_top, _rgba(C_PLANE, 225), 2.6 * u, dash, gap)
            _dashed(draw, ball_pt, shoulder_top, _rgba(C_BACK, 215), 2.6 * u, dash, gap)
            _label(draw, (ball_pt[0] + 16 * u, ball_pt[1] - 64 * u), f"Plane {ref['shaftPlaneDeg']}°", font, C_PLANE)

            # Tush line — takes the status color from transition through release
            tx, ty_top, ty_bot = ref["tushLineX"] * S, ref["tushLineYTop"] * S, ref["tushLineYBot"] * S
            tush_status = metrics_by_id.get("tush_line", {}).get("status", "tour")
            tush_col = _status_rgb(tush_status) if p_code in ("P5", "P6", "P7", "P8") else C_WHITE
            _dashed(draw, (tx, ty_top), (tx, ty_bot), _rgba(tush_col, 200), 2.6 * u, dash, gap)
            _label(draw, (tx - 8 * u, ty_top - 44 * u), "Tush line", font, tush_col, right=True)

            _head_box(draw, ref["headBox"], S, u)

            # Address spine (ghost) vs current spine with protractor
            p1_hip, p1_up = sc(ref["p1Spine"][0]), sc(ref["p1Spine"][1])
            if p_code != "P1":
                _dashed(draw, p1_hip, p1_up, (245, 245, 245, 110), 2.2 * u, 8 * u, 6 * u, shadow=False)
            cur_hip, cur_up = lm["hipMid"], lm["upperSpine"]
            spine_col = _status_rgb(p_info["status"])
            _line(draw, [cur_hip, cur_up], (245, 245, 245, 240), 3.4 * u)
            vert_ref = (cur_hip[0], cur_hip[1] - 100.0 * u)
            _dashed(draw, cur_hip, vert_ref, (245, 245, 245, 120), 1.8 * u, 7 * u, 6 * u, shadow=False)
            spine_deg = round(math.degrees(math.atan2(abs(cur_up[0] - cur_hip[0]), max(1e-3, cur_hip[1] - cur_up[1]))), 1)
            _angle(draw, cur_hip, vert_ref, cur_up, 52.0 * u, spine_col, f"Spine {spine_deg}°", font, u)

            if p_code == "P1":
                _line(draw, [lm["hipMid"], lm["kneeMid"], lm["ankleMid"]], (245, 245, 245, 220), 2.8 * u)
                kf = metrics_by_id.get("knee_flex", {}).get("value", 24.0)
                _label(draw, (lm["kneeMid"][0] - 18 * u, lm["kneeMid"][1] - 16 * u), f"Knee flex {kf}°", font, C_WHITE, right=True)
        else:
            lead_x, trail_x = ref["leadPostX"] * S, ref["trailPostX"] * S
            y_top, y_bot = ref["postYTop"] * S, ref["postYBot"] * S

            _dashed(draw, (lead_x, y_top), (lead_x, y_bot), _rgba(C_GOOD, 215), 2.6 * u, dash, gap)
            _dashed(draw, (trail_x, y_top), (trail_x, y_bot), _rgba(C_PLANE, 215), 2.6 * u, dash, gap)
            _label(draw, (lead_x, y_bot + 26 * u), "Lead post", font, C_GOOD, center=True)
            _label(draw, (trail_x, y_bot + 26 * u), "Trail post", font, C_PLANE, center=True)

            bx = ref["ballLineX"] * S
            by = ref["ball"][1] * S
            ball_line_bot = max(y_bot + 6 * u, by)
            _dashed(draw, (bx, min(y_bot - 120 * u, by - 120 * u)), (bx, ball_line_bot), (245, 245, 245, 150), 1.8 * u, 7 * u, 6 * u, shadow=False)

            _head_box(draw, ref["headBox"], S, u)
            _line(draw, [lm["hipMid"], lm["upperSpine"]], (245, 245, 245, 235), 3.2 * u)

            if p_code in ("P3", "P4"):
                _line(draw, [lm["upperSpine"], lm["grip"]], _rgba(C_BACK, 235), 2.8 * u)
                w_pct = metrics_by_id.get("lead_arm_top", {}).get("value", 72.0)
                mid_arm = (0.5 * (lm["upperSpine"][0] + lm["grip"][0]), 0.5 * (lm["upperSpine"][1] + lm["grip"][1]) - 34 * u)
                _label(draw, mid_arm, f"Arc width {w_pct}%", font, C_BACK, center=True)
            elif p_code in ("P5", "P6") and "leadElbow" in lm:
                _line(draw, [lm["leadElbow"], lm["grip"]], _rgba(C_BACK, 235), 2.8 * u)
                lag_deg = metrics_by_id.get("wrist_lag", {}).get("value", 88.0)
                _angle(draw, lm["grip"], lm["leadElbow"], lm["clubTip"], 44.0 * u, C_PLANE, f"Lag {lag_deg}°", font, u)
            elif p_code == "P7":
                lean_m = metrics_by_id.get("shaft_lean", {})
                lean_col = _status_rgb(lean_m.get("status", "solid"))
                vert_up = (lm["clubTip"][0], lm["clubTip"][1] - 130.0 * u)
                _dashed(draw, lm["clubTip"], vert_up, (245, 245, 245, 170), 1.8 * u, 7 * u, 6 * u, shadow=False)
                _label(
                    draw,
                    (lm["grip"][0] + 28 * u, lm["grip"][1] - 48 * u),
                    f"Shaft lean {lean_m.get('value', 4.0):+.1f}°",
                    font,
                    lean_col,
                )

        # Swing paths: backswing (blue) to the top, downswing (orange) through release
        def _pts(i0: int, i1: int, key: str) -> List[Tuple[float, float]]:
            if key == "grip":
                return [(float(frames[i]["grip"]["x"]) * S, float(frames[i]["grip"]["y"]) * S) for i in range(i0, i1 + 1)]
            return [(float(frames[i]["shaft"]["tipX"]) * S, float(frames[i]["shaft"]["tipY"]) * S) for i in range(i0, i1 + 1)]

        if cur_idx > p1_idx:
            end = min(cur_idx, p4_idx)
            _path(draw, _pts(p1_idx, end, "grip"), (245, 245, 245, 120), 1.8 * u, u, arrow=False, shadow=False)
            _path(draw, _pts(p1_idx, end, "tip"), _rgba(C_BACK, 240), 3.6 * u, u, arrow=True)
        if cur_idx > p4_idx:
            end = min(cur_idx, min(len(frames) - 1, p8_idx + 1))
            _path(draw, _pts(p4_idx, end, "grip"), (245, 245, 245, 120), 1.8 * u, u, arrow=False, shadow=False)
            _path(draw, _pts(p4_idx, end, "tip"), _rgba(C_DOWN, 245), 3.8 * u, u, arrow=True)

        # Current shaft, grip, clubhead and pelvis markers
        _line(draw, [lm["grip"], lm["clubTip"]], (245, 245, 245, 245), 3.0 * u)
        _dot(draw, lm["grip"], 3.6 * u, (245, 245, 245, 255), ring_w=1.2 * u)
        _dot(draw, lm["clubTip"], 4.4 * u, _rgba(C_DOWN, 255), ring_w=1.2 * u)
        _dot(draw, lm["hipMid"], 3.2 * u, (245, 245, 245, 230), ring_w=1.2 * u)

        if cur_idx <= frame_indices["P7"]:
            b = sc(ref["ball"])
            r_ball = 8.0 * u
            draw.ellipse(
                [b[0] - r_ball, b[1] - r_ball, b[0] + r_ball, b[1] + r_ball],
                outline=(245, 245, 245, 210),
                width=max(1, int(round(2.0 * u))),
            )

        smooth_overlay = overlay.resize((w, h), resample=Image.Resampling.LANCZOS)
        composited = Image.alpha_composite(base_img, smooth_overlay).convert("RGB")
        annot_path = os.path.join(out_dir, f"{p_code}_annotated.jpg")
        composited.save(annot_path, format="JPEG", quality=93, subsampling=0)
        result_files[p_code] = {"raw": os.path.basename(raw_path), "annotated": os.path.basename(annot_path)}

    return result_files
