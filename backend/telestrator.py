"""
Broadcast-Grade Golf Telestrator Freeze-Frame Renderer (Pillow 2x Supersampled Anti-Aliased).
Renders swing-plane corridors, tush lines, head boxes, dual backswing/downswing path arcs,
protractor angle arcs, and frosted HUD telemetry badges onto exact P1..P9 freeze frames.
"""

from __future__ import annotations

import math
import os
import subprocess
from typing import Any, Dict, List, Optional, Tuple
from PIL import Image, ImageDraw, ImageFont


# Broadcast Color Palette (RGBA)
COL_CYAN = (56, 189, 248, 245)       # Backswing path & shoulder plane
COL_AMBER = (251, 191, 36, 245)      # Shaft plane & caution
COL_EMERALD = (16, 185, 129, 245)    # Tour corridor / good metric / downswing on-plane
COL_CORAL = (244, 63, 94, 245)       # Fault / steep / early extension alert
COL_ORANGE = (249, 115, 22, 245)     # Downswing clubhead arc
COL_WHITE = (248, 250, 252, 245)
COL_SLATE_BG = (15, 23, 42, 212)
COL_PANEL_BORDER = (148, 163, 184, 110)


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


def _status_rgba(status: str, alpha: int = 245) -> Tuple[int, int, int, int]:
    if status == "tour":
        return (16, 185, 129, alpha)
    if status == "solid":
        return (251, 191, 36, alpha)
    return (244, 63, 94, alpha)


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


def _draw_glow_polyline(
    draw: ImageDraw.ImageDraw,
    pts: List[Tuple[float, float]],
    color: Tuple[int, int, int, int],
    width: int = 6,
    arrows: bool = True,
) -> None:
    if len(pts) < 2:
        return
    smooth = _catmull_rom_chain(pts, subdivisions=5)
    glow = (color[0], color[1], color[2], 68)
    draw.line(smooth, fill=glow, width=width * 3, joint="curve")
    draw.line(smooth, fill=color, width=width, joint="curve")

    if arrows and len(smooth) >= 10:
        mid_idx = int(len(smooth) * 0.62)
        p_prev = smooth[max(0, mid_idx - 2)]
        p_curr = smooth[mid_idx]
        ang = math.atan2(p_curr[1] - p_prev[1], p_curr[0] - p_prev[0])
        wing = width * 2.8
        left_pt = (
            p_curr[0] - wing * math.cos(ang - 0.55),
            p_curr[1] - wing * math.sin(ang - 0.55),
        )
        right_pt = (
            p_curr[0] - wing * math.cos(ang + 0.55),
            p_curr[1] - wing * math.sin(ang + 0.55),
        )
        draw.polygon([p_curr, left_pt, right_pt], fill=color)


def _draw_angle_arc(
    draw: ImageDraw.ImageDraw,
    vertex: Tuple[float, float],
    ray_a: Tuple[float, float],
    ray_b: Tuple[float, float],
    radius: float,
    color: Tuple[int, int, int, int],
    label: str,
    font: ImageFont.ImageFont,
) -> None:
    ang_a = math.degrees(math.atan2(ray_a[1] - vertex[1], ray_a[0] - vertex[0]))
    ang_b = math.degrees(math.atan2(ray_b[1] - vertex[1], ray_b[0] - vertex[0]))

    diff = (ang_b - ang_a + 180.0) % 360.0 - 180.0
    if diff >= 0:
        start_deg, end_deg = ang_a, ang_a + diff
    else:
        start_deg, end_deg = ang_a + diff, ang_a

    bbox = [
        vertex[0] - radius,
        vertex[1] - radius,
        vertex[0] + radius,
        vertex[1] + radius,
    ]
    # Wedge fill
    draw.pieslice(bbox, start=start_deg, end=end_deg, fill=(color[0], color[1], color[2], 46))
    draw.arc(bbox, start=start_deg, end=end_deg, fill=color, width=5)

    mid_rad = math.radians(0.5 * (start_deg + end_deg))
    lx = vertex[0] + (radius + 36.0) * math.cos(mid_rad)
    ly = vertex[1] + (radius + 36.0) * math.sin(mid_rad)
    _draw_pill(draw, (lx, ly), label, font, accent=color, center=True)


def _draw_pill(
    draw: ImageDraw.ImageDraw,
    pos: Tuple[float, float],
    text: str,
    font: ImageFont.ImageFont,
    accent: Tuple[int, int, int, int] = COL_CYAN,
    center: bool = False,
) -> None:
    bbox = draw.textbbox((0, 0), text, font=font)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]
    pad_x, pad_y = 18, 10
    w = tw + pad_x * 2
    h = th + pad_y * 2
    x0 = pos[0] - w * 0.5 if center else pos[0]
    y0 = pos[1] - h * 0.5 if center else pos[1]
    rect = [x0, y0, x0 + w, y0 + h]
    draw.rounded_rectangle(rect, radius=h * 0.45, fill=COL_SLATE_BG, outline=accent, width=3)
    draw.text((x0 + pad_x, y0 + pad_y - bbox[1]), text, font=font, fill=COL_WHITE)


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
    # Build select filter for exact frame numbers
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


def render_annotated_freeze_frames(
    video_path: str,
    vision: Dict[str, Any],
    analysis: Dict[str, Any],
    out_dir: str,
) -> Dict[str, Dict[str, str]]:
    """
    Extracts P1..P9 freeze frames and renders high-resolution 2x-supersampled telestrator overlays.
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

    p_order = ["P1", "P2", "P3", "P4", "P5", "P6", "P7", "P8", "P9"]
    p1_idx = frame_indices["P1"]
    p4_idx = frame_indices["P4"]
    p8_idx = frame_indices["P8"]

    result_files: Dict[str, Dict[str, str]] = {}

    for p_code in p_order:
        raw_path = raw_paths.get(p_code)
        if not raw_path or not os.path.exists(raw_path):
            continue

        base_img = Image.open(raw_path).convert("RGBA")
        w, h = base_img.size
        S = 2  # 2x supersampling for crisp anti-aliased lines & arcs
        ow, oh = w * S, h * S
        overlay = Image.new("RGBA", (ow, oh), (0, 0, 0, 0))
        draw = ImageDraw.Draw(overlay)

        font_title = _load_font(34 * S // 2, bold=True)
        font_sub = _load_font(23 * S // 2, bold=False)
        font_pill = _load_font(22 * S // 2, bold=True)
        font_badge = _load_font(28 * S // 2, bold=True)

        p_info = positions[p_code]
        cur_idx = int(p_info["frameIndex"])
        lm = {k: (v[0] * S, v[1] * S) for k, v in p_info["landmarks"].items()}

        def sc_pt(pt_list: List[float]) -> Tuple[float, float]:
            return (pt_list[0] * S, pt_list[1] * S)

        # 1. Camera-Specific Telestrator Geometry (Corridors, Tush Line, Head Box, Posts)
        if view == "DTL":
            ball_pt = sc_pt(ref["ball"])
            shaft_top = sc_pt(ref["shaftPlaneTop"])
            shoulder_top = sc_pt(ref["shoulderPlaneTop"])

            # Translucent Hogan Swing-Plane Corridor Wedge
            draw.polygon(
                [ball_pt, shaft_top, shoulder_top],
                fill=(16, 185, 129, 26),
            )
            _draw_dashed_line(draw, ball_pt, shaft_top, COL_AMBER, width=4, dash_len=26, gap_len=14)
            _draw_dashed_line(draw, ball_pt, shoulder_top, COL_CYAN, width=4, dash_len=26, gap_len=14)
            # Place Shaft Plane label cleanly near the lower-right above the golf ball so it never overlaps the Head Box
            _draw_pill(draw, (ball_pt[0] + 24, ball_pt[1] - 78), f"Plane {ref['shaftPlaneDeg']}°", font_pill, COL_AMBER)

            # Tush Line (Vertical Pelvis Depth Reference)
            tx = ref["tushLineX"] * S
            ty_top = ref["tushLineYTop"] * S
            ty_bot = ref["tushLineYBot"] * S
            tush_metric = metrics_by_id.get("tush_line", {})
            tush_col = (
                _status_rgba(tush_metric.get("status", "tour"))
                if p_code in ("P5", "P6", "P7", "P8")
                else (56, 189, 248, 205)
            )
            _draw_dashed_line(draw, (tx, ty_top), (tx, ty_bot), tush_col, width=5, dash_len=22, gap_len=12)
            _draw_pill(draw, (tx - 160, ty_top - 48), "Tush Line", font_pill, tush_col)

            # Head Box
            hb = [v * S for v in ref["headBox"]]
            draw.rounded_rectangle(
                [hb[0], hb[1], hb[0] + hb[2], hb[1] + hb[3]],
                radius=14,
                outline=(56, 189, 248, 195),
                width=4,
            )

            # P1 Ghost Spine vs Current Spine + Protractor Angle Arc
            p1_hip = sc_pt(ref["p1Spine"][0])
            p1_up = sc_pt(ref["p1Spine"][1])
            if p_code != "P1":
                _draw_dashed_line(draw, p1_hip, p1_up, (248, 250, 252, 120), width=4, dash_len=16, gap_len=12)

            cur_hip = lm["hipMid"]
            cur_up = lm["upperSpine"]
            spine_col = COL_EMERALD if p_info["score"] >= 82 else COL_AMBER
            draw.line([cur_hip, cur_up], fill=spine_col, width=8)
            # Vertical reference up from current hip for Spine Angle Arc
            vert_ref = (cur_hip[0], cur_hip[1] - 180.0)
            _draw_dashed_line(draw, cur_hip, vert_ref, (248, 250, 252, 150), width=3, dash_len=12, gap_len=10)
            dx_sp = abs(cur_up[0] - cur_hip[0])
            dy_sp = max(1e-3, cur_hip[1] - cur_up[1])
            cur_spine_deg = round(math.degrees(math.atan2(dx_sp, dy_sp)), 1)
            _draw_angle_arc(
                draw,
                cur_hip,
                vert_ref,
                cur_up,
                radius=95.0,
                color=spine_col,
                label=f"Spine {cur_spine_deg}°",
                font=font_pill,
            )

            # Knee Flex Angle at P1
            if p_code == "P1":
                draw.line([lm["hipMid"], lm["kneeMid"], lm["ankleMid"]], fill=COL_CYAN, width=6)
                kf = metrics_by_id.get("knee_flex", {}).get("value", 24.0)
                _draw_pill(draw, (lm["kneeMid"][0] - 190, lm["kneeMid"][1] - 10), f"Knee Flex {kf}°", font_pill, COL_CYAN)

        else:
            # FACE-ON Telestrator Geometry
            lead_x = ref["leadPostX"] * S
            trail_x = ref["trailPostX"] * S
            y_top = ref["postYTop"] * S
            y_bot = ref["postYBot"] * S

            # Lead & Trail Stability Posts
            _draw_dashed_line(draw, (lead_x, y_top), (lead_x, y_bot), COL_EMERALD, width=5, dash_len=24, gap_len=14)
            _draw_dashed_line(draw, (trail_x, y_top), (trail_x, y_bot), COL_AMBER, width=5, dash_len=24, gap_len=14)
            _draw_pill(draw, (lead_x, y_bot + 28), "Lead Post", font_pill, COL_EMERALD, center=True)
            _draw_pill(draw, (trail_x, y_bot + 28), "Trail Post", font_pill, COL_AMBER, center=True)

            # Ball Target Vertical Line
            bx_s = ref["ballLineX"] * S
            _draw_dashed_line(draw, (bx_s, y_bot - 220), (bx_s, y_bot + 12), (248, 250, 252, 165), width=3, dash_len=12, gap_len=10)

            # Head Stability Box
            hb = [v * S for v in ref["headBox"]]
            draw.rounded_rectangle(
                [hb[0], hb[1], hb[0] + hb[2], hb[1] + hb[3]],
                radius=14,
                outline=COL_CYAN,
                width=4,
            )

            # Spine Axis Line
            cur_hip = lm["hipMid"]
            cur_up = lm["upperSpine"]
            draw.line([cur_hip, cur_up], fill=COL_EMERALD, width=7)

            # Position-Specific FO Angle Overlays
            if p_code in ("P3", "P4"):
                draw.line([lm["upperSpine"], lm["grip"]], fill=COL_CYAN, width=6)
                w_pct = metrics_by_id.get("lead_arm_top", {}).get("value", 72.0)
                mid_arm = (0.5 * (lm["upperSpine"][0] + lm["grip"][0]), 0.5 * (lm["upperSpine"][1] + lm["grip"][1]) - 36.0)
                _draw_pill(draw, mid_arm, f"Arc Width {w_pct}%", font_pill, COL_CYAN, center=True)
            elif p_code in ("P5", "P6") and "leadElbow" in lm:
                draw.line([lm["leadElbow"], lm["grip"]], fill=COL_CYAN, width=7)
                lag_deg = metrics_by_id.get("wrist_lag", {}).get("value", 88.0)
                _draw_angle_arc(
                    draw,
                    lm["grip"],
                    lm["leadElbow"],
                    lm["clubTip"],
                    radius=82.0,
                    color=COL_AMBER,
                    label=f"Lag {lag_deg}°",
                    font=font_pill,
                )
            elif p_code == "P7":
                lean_m = metrics_by_id.get("shaft_lean", {})
                lean_deg = lean_m.get("value", 4.0)
                lean_col = _status_rgba(lean_m.get("status", "solid"))
                vert_up = (lm["clubTip"][0], lm["clubTip"][1] - 240.0)
                _draw_dashed_line(draw, lm["clubTip"], vert_up, COL_WHITE, width=3, dash_len=12, gap_len=10)
                _draw_pill(
                    draw,
                    (lm["grip"][0] + 40, lm["grip"][1] - 50),
                    f"Shaft Lean {lean_deg:+.1f}°",
                    font_pill,
                    lean_col,
                )

        # 2. Progressive Swing Path Arcs (Backswing in Cyan, Downswing in Orange/Emerald)
        if cur_idx > p1_idx:
            bs_end = min(cur_idx, p4_idx)
            bs_hand_pts = [
                (float(frames[i]["grip"]["x"]) * S, float(frames[i]["grip"]["y"]) * S)
                for i in range(p1_idx, bs_end + 1)
            ]
            bs_club_pts = [
                (float(frames[i]["shaft"]["tipX"]) * S, float(frames[i]["shaft"]["tipY"]) * S)
                for i in range(p1_idx, bs_end + 1)
            ]
            _draw_glow_polyline(draw, bs_hand_pts, (56, 189, 248, 210), width=5, arrows=False)
            _draw_glow_polyline(draw, bs_club_pts, COL_CYAN, width=7, arrows=True)

        if cur_idx > p4_idx:
            ds_end = min(cur_idx, min(len(frames) - 1, p8_idx + 1))
            ds_hand_pts = [
                (float(frames[i]["grip"]["x"]) * S, float(frames[i]["grip"]["y"]) * S)
                for i in range(p4_idx, ds_end + 1)
            ]
            ds_club_pts = [
                (float(frames[i]["shaft"]["tipX"]) * S, float(frames[i]["shaft"]["tipY"]) * S)
                for i in range(p4_idx, ds_end + 1)
            ]
            _draw_glow_polyline(draw, ds_hand_pts, (16, 185, 129, 215), width=5, arrows=False)
            _draw_glow_polyline(draw, ds_club_pts, COL_ORANGE, width=8, arrows=True)

        # 3. Highlight Current Club Shaft & Ball Marker
        draw.line([lm["grip"], lm["clubTip"]], fill=COL_WHITE, width=9)
        draw.line([lm["grip"], lm["clubTip"]], fill=COL_AMBER, width=5)
        for pt_marker, col_m, rad in [(lm["grip"], COL_CYAN, 11), (lm["clubTip"], COL_ORANGE, 13), (lm["hipMid"], COL_EMERALD, 10)]:
            draw.ellipse(
                [pt_marker[0] - rad, pt_marker[1] - rad, pt_marker[0] + rad, pt_marker[1] + rad],
                fill=col_m,
                outline=COL_WHITE,
                width=3,
            )

        ball_sc = sc_pt(ref["ball"])
        if cur_idx <= frame_indices["P7"]:
            r_ball = 16.0
            draw.ellipse(
                [ball_sc[0] - r_ball, ball_sc[1] - r_ball, ball_sc[0] + r_ball, ball_sc[1] + r_ball],
                outline=COL_AMBER,
                width=4,
            )

        # 4. Top-Left Broadcast Header & Grade Badge + Bottom Telemetry Strip
        margin = 36
        header_rect = [margin, margin, ow - margin, margin + 128]
        draw.rounded_rectangle(header_rect, radius=24, fill=COL_SLATE_BG, outline=COL_PANEL_BORDER, width=3)

        p_badge_col = _status_rgba(p_info["status"])
        draw.rounded_rectangle(
            [margin + 22, margin + 22, margin + 128, margin + 106],
            radius=16,
            fill=(p_badge_col[0], p_badge_col[1], p_badge_col[2], 215),
            outline=COL_WHITE,
            width=3,
        )
        draw.text((margin + 44, margin + 40), p_code, font=font_title, fill=(10, 15, 28, 255))

        draw.text(
            (margin + 152, margin + 24),
            f"{p_info['name'].upper()}  •  {view}",
            font=font_title,
            fill=COL_WHITE,
        )
        draw.text(
            (margin + 152, margin + 74),
            f"t = {p_info['timestamp']:.2f}s  (Frame #{cur_idx})  —  {p_info['subtitle']}",
            font=font_sub,
            fill=(148, 163, 184, 240),
        )

        # Right-side Grade Pill inside header
        grade_text = f"{p_info['grade']}  •  {int(round(p_info['score']))}"
        gb = draw.textbbox((0, 0), grade_text, font=font_badge)
        gw_box = (gb[2] - gb[0]) + 48
        gx0 = ow - margin - gw_box - 24
        draw.rounded_rectangle(
            [gx0, margin + 26, gx0 + gw_box, margin + 102],
            radius=18,
            fill=(p_badge_col[0], p_badge_col[1], p_badge_col[2], 55),
            outline=p_badge_col,
            width=4,
        )
        draw.text((gx0 + 24, margin + 44), grade_text, font=font_badge, fill=COL_WHITE)

        # Bottom Callout Telemetry Bar + Path Legend
        bot_h = 124
        bot_rect = [margin, oh - margin - bot_h, ow - margin, oh - margin]
        draw.rounded_rectangle(bot_rect, radius=22, fill=COL_SLATE_BG, outline=COL_PANEL_BORDER, width=3)
        draw.text(
            (margin + 28, oh - margin - bot_h + 22),
            p_info["callout"],
            font=font_badge,
            fill=COL_WHITE,
        )
        legend_y = oh - margin - 44
        draw.line([(margin + 28, legend_y + 10), (margin + 76, legend_y + 10)], fill=COL_CYAN, width=7)
        draw.text((margin + 88, legend_y - 4), "Backswing Arc", font=font_sub, fill=(203, 213, 225, 235))
        draw.line([(margin + 310, legend_y + 10), (margin + 358, legend_y + 10)], fill=COL_ORANGE, width=7)
        draw.text((margin + 370, legend_y - 4), "Downswing Slot Arc", font=font_sub, fill=(203, 213, 225, 235))
        draw.line([(margin + 645, legend_y + 10), (margin + 693, legend_y + 10)], fill=COL_AMBER, width=6)
        draw.text(
            (margin + 705, legend_y - 4),
            "Shaft Plane Corridor" if view == "DTL" else "Stance / Lag Reference",
            font=font_sub,
            fill=(203, 213, 225, 235),
        )

        # Downsample 2x overlay cleanly and composite over crystal-clear raw frame
        smooth_overlay = overlay.resize((w, h), resample=Image.Resampling.LANCZOS)
        composited = Image.alpha_composite(base_img, smooth_overlay).convert("RGB")
        annot_path = os.path.join(out_dir, f"{p_code}_annotated.jpg")
        composited.save(annot_path, format="JPEG", quality=93, subsampling=0)

        result_files[p_code] = {
            "raw": os.path.basename(raw_path),
            "annotated": os.path.basename(annot_path),
        }

    return result_files
