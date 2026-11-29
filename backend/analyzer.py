"""
Golf Swing Biomechanical P-System Detector & Tour / Reference Grading Engine.
Supports both Down-the-Line (DTL) and Face-On (FO) camera views, RH and LH golfers.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Tuple


P_POSITION_INFO: Dict[str, Dict[str, str]] = {
    "P1": {"name": "Address", "subtitle": "Athletic posture, balance & shaft plane baseline"},
    "P2": {"name": "Takeaway", "subtitle": "Shaft parallel to ground — one-piece takeaway"},
    "P3": {"name": "Lead Arm Parallel", "subtitle": "Mid-backswing width, coil & plane check"},
    "P4": {"name": "Top of Swing", "subtitle": "Full shoulder turn, arm structure & club position"},
    "P5": {"name": "Transition", "subtitle": "Lower-body initiation & downswing shallowing slot"},
    "P6": {"name": "Delivery", "subtitle": "Last parallel before impact — lag & club path"},
    "P7": {"name": "Impact", "subtitle": "Moment of truth — shaft lean, pelvis depth & strike"},
    "P8": {"name": "Release", "subtitle": "Post-impact extension & clubface rotation"},
    "P9": {"name": "Finish", "subtitle": "Full rotation, weight on lead side & balanced hold"},
}


def _pt(joints: Dict[str, Any], name: str) -> Optional[Tuple[float, float, float]]:
    p = joints.get(name)
    if not p:
        return None
    return (float(p["x"]), float(p["y"]), float(p.get("confidence", 0.5)))


def _mid(
    a: Optional[Tuple[float, float, float]],
    b: Optional[Tuple[float, float, float]],
) -> Optional[Tuple[float, float]]:
    if a and b:
        return (0.5 * (a[0] + b[0]), 0.5 * (a[1] + b[1]))
    if a:
        return (a[0], a[1])
    if b:
        return (b[0], b[1])
    return None


def _dist(p1: Tuple[float, float], p2: Tuple[float, float]) -> float:
    return math.hypot(p2[0] - p1[0], p2[1] - p1[1])


def _interior_angle_deg(
    a: Tuple[float, float],
    vertex: Tuple[float, float],
    b: Tuple[float, float],
) -> float:
    v1x, v1y = a[0] - vertex[0], a[1] - vertex[1]
    v2x, v2y = b[0] - vertex[0], b[1] - vertex[1]
    n1 = math.hypot(v1x, v1y)
    n2 = math.hypot(v2x, v2y)
    if n1 < 1e-5 or n2 < 1e-5:
        return 180.0
    cos_val = max(-1.0, min(1.0, (v1x * v2x + v1y * v2y) / (n1 * n2)))
    return math.degrees(math.acos(cos_val))


def _angle_from_vertical_deg(bottom: Tuple[float, float], top: Tuple[float, float]) -> float:
    """Angle in degrees between upward vertical (0, -1) and vector bottom -> top."""
    dx = top[0] - bottom[0]
    dy = bottom[1] - top[1]  # positive when top is visually higher (smaller y)
    if abs(dx) < 1e-5 and abs(dy) < 1e-5:
        return 0.0
    return math.degrees(math.atan2(abs(dx), max(1e-5, dy)))


def _signed_angle_from_vertical_deg(bottom: Tuple[float, float], top: Tuple[float, float]) -> float:
    """Signed angle in degrees relative to upward vertical: +x tilt is positive, -x tilt is negative."""
    dx = top[0] - bottom[0]
    dy = bottom[1] - top[1]
    return math.degrees(math.atan2(dx, max(1e-5, dy)))


def _point_to_line_signed_dist(
    pt: Tuple[float, float],
    line_a: Tuple[float, float],
    line_b: Tuple[float, float],
) -> float:
    """Signed perpendicular distance from pt to directed line line_a -> line_b (pixels)."""
    vx = line_b[0] - line_a[0]
    vy = line_b[1] - line_a[1]
    norm = math.hypot(vx, vy)
    if norm < 1e-5:
        return 0.0
    # Cross product in screen coords (x right, y down):
    # If line goes from ball (bottom-right) to shoulder/grip (upper-left), vx < 0, vy < 0
    return ((pt[0] - line_a[0]) * vy - (pt[1] - line_a[1]) * vx) / norm


def _score_corridor(
    val: float,
    ideal_min: float,
    ideal_max: float,
    tol_low: float,
    tol_high: float,
) -> float:
    """Returns a 0..100 biomechanical grade for a metric vs target corridor."""
    if ideal_min <= val <= ideal_max:
        # Bonus precision near center of corridor (93..100)
        mid = 0.5 * (ideal_min + ideal_max)
        half = max(1e-5, 0.5 * (ideal_max - ideal_min))
        centrality = 1.0 - abs(val - mid) / half
        return round(93.0 + 7.0 * centrality, 1)
    if val < ideal_min:
        err = ideal_min - val
        score = 92.0 - 52.0 * (err / max(1e-4, tol_low))
        return round(max(32.0, min(92.0, score)), 1)
    else:
        err = val - ideal_max
        score = 92.0 - 52.0 * (err / max(1e-4, tol_high))
        return round(max(32.0, min(92.0, score)), 1)


def _letter_grade(score: float) -> str:
    if score >= 95:
        return "A+"
    if score >= 90:
        return "A"
    if score >= 86:
        return "A-"
    if score >= 82:
        return "B+"
    if score >= 78:
        return "B"
    if score >= 74:
        return "B-"
    if score >= 70:
        return "C+"
    if score >= 65:
        return "C"
    if score >= 60:
        return "C-"
    return "D"


def _status_tag(score: float) -> str:
    if score >= 88:
        return "tour"
    if score >= 75:
        return "solid"
    return "work"


def detect_p_positions(vision: Dict[str, Any]) -> Dict[str, int]:
    """
    Detects exact frame indices for P1..P9 using fused acoustic transient + wrist/club kinematics.
    Works across 30fps, 120fps, and 240fps clips.
    """
    frames = vision["frames"]
    n = len(frames)
    fps = max(15.0, float(vision.get("fps", 30.0)))
    view = vision.get("cameraView", "DTL")
    handed = vision.get("handedness", "RH")
    ball = vision["ball"]
    bx, by = float(ball["x"]), float(ball["y"])

    grip_x = [float(f["grip"]["x"]) for f in frames]
    grip_y = [float(f["grip"]["y"]) for f in frames]
    grip_speed = [0.0] * n
    for i in range(1, n):
        grip_speed[i] = math.hypot(grip_x[i] - grip_x[i - 1], grip_y[i] - grip_y[i - 1]) * fps

    # Baseline setup grip position from quiet early frames
    early_n = max(3, min(10, n // 7))
    base_gx = sorted(grip_x[:early_n])[early_n // 2]
    base_gy = sorted(grip_y[:early_n])[early_n // 2]

    # 1. Identify P7 Impact first (anchor of swing) or P4 -> P7 pair
    audio = vision.get("audioImpact", {})
    has_strong_audio = bool(audio.get("hasAudio")) and float(audio.get("peakRatio", 0.0)) >= 8.0
    audio_idx = int(audio.get("frameIndex", -1))

    # Find P4 Top candidate window (hands high before impact)
    # If strong audio impact is present, P4 MUST precede audio_idx by at least 0.14s
    min_downswing_frames = max(3, int(round(0.14 * fps)))
    max_downswing_frames = max(10, int(round(0.55 * fps)))

    if has_strong_audio and min_downswing_frames + 3 <= audio_idx <= n - 3:
        # Refine exact P7 within [audio_idx - 2 .. audio_idx + 1] where grip is closest to impact zone
        cand_lo = max(min_downswing_frames + 2, audio_idx - 2)
        cand_hi = min(n - 2, audio_idx + 1)
        best_p7 = audio_idx
        best_p7_cost = 1e18
        for idx in range(cand_lo, cand_hi + 1):
            # At impact, hands are back down near setup height and moving fast toward/past ball
            dy_pen = abs(grip_y[idx] - base_gy) * 1.3 + abs(grip_x[idx] - base_gx) * 0.7
            audio_pen = abs(idx - audio_idx) * 26.0
            cost = dy_pen + audio_pen
            if cost < best_p7_cost:
                best_p7_cost = cost
                best_p7 = idx
        p7 = best_p7
    else:
        # Pure kinematic detection: find fast downward/through-ball sweep after highest backswing peak
        # First locate overall swing peak hand speed in middle 20%..85% of clip
        lo_s = max(4, int(n * 0.20))
        hi_s = min(n - 3, int(n * 0.85))
        best_p7 = (lo_s + hi_s) // 2
        best_score = -1e18
        for idx in range(lo_s, hi_s + 1):
            # Must have had significantly higher hands (smaller y) within prior 0.14..0.50s
            p4_lo = max(1, idx - max_downswing_frames)
            p4_hi = max(1, idx - min_downswing_frames)
            if p4_lo > p4_hi:
                continue
            min_prior_y = min(grip_y[p4_lo : p4_hi + 1])
            drop = base_gy - min_prior_y
            near_setup = -math.hypot(grip_x[idx] - base_gx, grip_y[idx] - base_gy)
            score = drop * 1.8 + grip_speed[idx] * 0.14 + near_setup * 1.2
            if score > best_score:
                best_score = score
                best_p7 = idx
        p7 = best_p7

    # 2. P4 Top of Backswing: apex of backswing coil & hand elevation prior to P7
    p4_lo = max(2, p7 - max_downswing_frames)
    p4_hi = max(2, p7 - min_downswing_frames)
    best_p4 = p4_lo
    best_p4_score = -1e18
    for idx in range(p4_lo, p4_hi + 1):
        # High hands (-grip_y) + away-from-target coil in FO or deep turn in DTL + pause/transition minimum speed
        height_gain = base_gy - grip_y[idx]
        if view == "FO":
            coil = (base_gx - grip_x[idx]) if handed == "RH" else (grip_x[idx] - base_gx)
        else:
            coil = (base_gx - grip_x[idx]) if handed == "RH" else (grip_x[idx] - base_gx)
        # Prefer the true transition turnaround (slightly lower grip speed at apex)
        pause_bonus = -0.025 * grip_speed[idx]
        score = height_gain * 1.45 + coil * 0.55 + pause_bonus
        if score > best_p4_score:
            best_p4_score = score
            best_p4 = idx
    p4 = best_p4

    # 3. P1 Address: walk backward from P4 to where grip first leaves the setup zone (> 18px displacement)
    disp_thresh = max(14.0, (base_gy - grip_y[p4]) * 0.075)
    takeaway_start = max(1, p4 - int(round(1.15 * fps)))
    for idx in range(p4, 0, -1):
        d = math.hypot(grip_x[idx] - base_gx, grip_y[idx] - base_gy)
        if d <= disp_thresh:
            takeaway_start = idx
            break
    # Step slightly back into calm address (2 frames before takeaway motion begins)
    p1 = max(0, takeaway_start - max(1, int(round(0.06 * fps))))

    # Ensure strictly ordered window P1 < P2 < P3 < P4
    lead_shoulder_key = "leftShoulder" if handed == "RH" else "rightShoulder"
    lead_wrist_key = "leftWrist" if handed == "RH" else "rightWrist"

    total_rise = max(20.0, grip_y[p1] - grip_y[p4])

    # 4. P2 Takeaway (Shaft Parallel to ground ~35% hand rise or shaft near horizontal)
    p2_lo = min(p4 - 2, p1 + 1)
    p2_hi = max(p2_lo, p4 - 2)
    best_p2 = p2_lo
    best_p2_err = 1e18
    for idx in range(p2_lo, p2_hi + 1):
        frac_rise = (grip_y[p1] - grip_y[idx]) / total_rise
        ang = float(frames[idx]["shaft"]["angleDeg"])
        # Horizontal shaft is near 0 deg or +/-180 deg in image
        horiz_err = min(abs(ang), abs(abs(ang) - 180.0))
        err = abs(frac_rise - 0.34) * 100.0 + (horiz_err * 0.45 if view == "FO" else abs(frac_rise - 0.36) * 40.0)
        if err < best_p2_err:
            best_p2_err = err
            best_p2 = idx
    p2 = best_p2

    # 5. P3 Lead Arm Parallel (Lead wrist level with lead shoulder, ~68% hand rise)
    p3_lo = min(p4 - 1, p2 + 1)
    p3_hi = max(p3_lo, p4 - 1)
    best_p3 = p3_lo
    best_p3_err = 1e18
    for idx in range(p3_lo, p3_hi + 1):
        j = frames[idx]["joints"]
        ls = _pt(j, lead_shoulder_key)
        lw = _pt(j, lead_wrist_key)
        frac_rise = (grip_y[p1] - grip_y[idx]) / total_rise
        if ls and lw:
            arm_horiz_err = abs(lw[1] - ls[1]) * 0.65
        else:
            arm_horiz_err = 30.0
        err = arm_horiz_err + abs(frac_rise - 0.68) * 85.0
        if err < best_p3_err:
            best_p3_err = err
            best_p3 = idx
    p3 = best_p3

    # 6. P5 Transition & P6 Delivery (Last parallel before impact)
    down_span = max(2, p7 - p4)
    p5 = min(p7 - 1, max(p4 + 1, p4 + max(1, int(round(down_span * 0.35)))))

    # P6: hands at trail-thigh / waist height (~68-76% of drop from P4 to P7)
    p6_lo = min(p7 - 1, max(p5, p4 + 1))
    p6_hi = max(p6_lo, p7 - 1)
    best_p6 = p6_hi
    total_drop = max(20.0, grip_y[p7] - grip_y[p4])
    best_p6_err = 1e18
    for idx in range(p6_lo, p6_hi + 1):
        frac_drop = (grip_y[idx] - grip_y[p4]) / total_drop
        err = abs(frac_drop - 0.70) * 100.0
        if err < best_p6_err:
            best_p6_err = err
            best_p6 = idx
    p6 = best_p6
    if p5 >= p6 and p6 > p4 + 1:
        p5 = p6 - 1

    # 7. P8 Release (Shaft parallel follow-through, ~0.08-0.14s after P7)
    p8_target_offset = max(2, int(round(0.10 * fps)))
    p8_lo = min(n - 2, p7 + 1)
    p8_hi = min(n - 2, p7 + max(3, int(round(0.22 * fps))))
    best_p8 = min(n - 2, p7 + p8_target_offset)
    best_p8_err = 1e18
    for idx in range(p8_lo, p8_hi + 1):
        # Hands around chest/waist height on follow-through
        j = frames[idx]["joints"]
        ls = _pt(j, lead_shoulder_key)
        lh = _pt(j, "leftHip")
        if ls and lh:
            target_y = 0.45 * ls[1] + 0.55 * lh[1]
            err = abs(grip_y[idx] - target_y) + abs(idx - (p7 + p8_target_offset)) * 12.0
        else:
            err = abs(idx - (p7 + p8_target_offset)) * 20.0
        if err < best_p8_err:
            best_p8_err = err
            best_p8 = idx
    p8 = best_p8

    # 8. P9 Finish (High balanced finish pose after P8 before post-swing arm drop)
    p9_lo = min(n - 1, p8 + max(2, int(round(0.18 * fps))))
    p9_hi = min(n - 1, p7 + max(8, int(round(1.35 * fps))))
    if p9_lo > p9_hi:
        p9_lo = p9_hi
    best_p9 = p9_lo
    best_p9_score = -1e18
    for idx in range(p9_lo, p9_hi + 1):
        # High hands (small grip_y) + steady pose (low grip_speed & motionEnergy)
        j = frames[idx]["joints"]
        ls = _pt(j, lead_shoulder_key)
        high_hands = (base_gy - grip_y[idx])
        above_shoulder_bonus = 45.0 if (ls and grip_y[idx] <= ls[1] + 35.0) else -40.0
        steadiness = -0.10 * grip_speed[idx] - 3.5 * float(frames[idx].get("motionEnergy", 0.0))
        score = high_hands * 0.9 + above_shoulder_bonus + steadiness
        if score > best_p9_score:
            best_p9_score = score
            best_p9 = idx
    p9 = best_p9

    return {
        "P1": p1,
        "P2": p2,
        "P3": p3,
        "P4": p4,
        "P5": p5,
        "P6": p6,
        "P7": p7,
        "P8": p8,
        "P9": p9,
    }


def _extract_body_landmarks(frame: Dict[str, Any], handed: str) -> Dict[str, Tuple[float, float]]:
    j = frame["joints"]
    ls = _pt(j, "leftShoulder")
    rs = _pt(j, "rightShoulder")
    le = _pt(j, "leftElbow")
    re = _pt(j, "rightElbow")
    lw = _pt(j, "leftWrist")
    rw = _pt(j, "rightWrist")
    lh = _pt(j, "leftHip")
    rh = _pt(j, "rightHip")
    lk = _pt(j, "leftKnee")
    rk = _pt(j, "rightKnee")
    la = _pt(j, "leftAnkle")
    ra = _pt(j, "rightAnkle")
    nose = _pt(j, "nose")
    neck = _pt(j, "neck")
    lear = _pt(j, "leftEar")
    rear = _pt(j, "rightEar")

    shoulder_mid = _mid(ls, rs) or (float(frame["grip"]["x"]), float(frame["grip"]["y"]) - 100.0)
    if neck:
        upper_spine = (0.5 * (neck[0] + shoulder_mid[0]), 0.5 * (neck[1] + shoulder_mid[1]))
    else:
        upper_spine = shoulder_mid

    hip_mid = _mid(lh, rh) or (shoulder_mid[0], shoulder_mid[1] + 160.0)
    knee_mid = _mid(lk, rk) or (hip_mid[0], hip_mid[1] + 120.0)
    ankle_mid = _mid(la, ra) or (knee_mid[0], knee_mid[1] + 120.0)

    head_pts = [p for p in [nose, lear, rear] if p is not None]
    if head_pts:
        head_center = (
            sum(p[0] for p in head_pts) / len(head_pts),
            sum(p[1] for p in head_pts) / len(head_pts),
        )
    else:
        head_center = (upper_spine[0], upper_spine[1] - 42.0)

    is_rh = handed == "RH"
    lead_s = ls if is_rh else rs
    trail_s = rs if is_rh else ls
    lead_e = le if is_rh else re
    trail_e = re if is_rh else le
    lead_w = lw if is_rh else rw
    trail_w = rw if is_rh else lw
    lead_h = lh if is_rh else rh
    trail_h = rh if is_rh else lh
    lead_k = lk if is_rh else rk
    trail_k = rk if is_rh else lk
    lead_a = la if is_rh else ra
    trail_a = ra if is_rh else la

    out: Dict[str, Tuple[float, float]] = {
        "upperSpine": upper_spine,
        "shoulderMid": shoulder_mid,
        "hipMid": hip_mid,
        "kneeMid": knee_mid,
        "ankleMid": ankle_mid,
        "head": head_center,
        "grip": (float(frame["grip"]["x"]), float(frame["grip"]["y"])),
        "clubTip": (float(frame["shaft"]["tipX"]), float(frame["shaft"]["tipY"])),
    }
    for k, v in [
        ("leadShoulder", lead_s),
        ("trailShoulder", trail_s),
        ("leadElbow", lead_e),
        ("trailElbow", trail_e),
        ("leadWrist", lead_w),
        ("trailWrist", trail_w),
        ("leadHip", lead_h),
        ("trailHip", trail_h),
        ("leadKnee", lead_k),
        ("trailKnee", trail_k),
        ("leadAnkle", lead_a),
        ("trailAnkle", trail_a),
    ]:
        if v:
            out[k] = (v[0], v[1])
    return out


def analyze_swing(
    vision: Dict[str, Any],
    reference_analysis: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Computes full biomechanical analysis, Tour & optional Reference grading,
    swing path arcs, exact freeze-frame diagnoses, and prioritized drills.
    """
    frames = vision["frames"]
    view = vision["cameraView"]
    handed = vision.get("handedness", "RH")
    fps = max(15.0, float(vision.get("fps", 30.0)))
    ball = (float(vision["ball"]["x"]), float(vision["ball"]["y"]))

    p_idx = detect_p_positions(vision)
    lm = {p: _extract_body_landmarks(frames[idx], handed) for p, idx in p_idx.items()}

    # Reference scale: standing leg+torso height at P1
    p1_lm = lm["P1"]
    torso_len = max(60.0, _dist(p1_lm["hipMid"], p1_lm["upperSpine"]))
    body_h = max(140.0, p1_lm["ankleMid"][1] - p1_lm["upperSpine"][1])

    # Swing Tempo (Backswing P1->P4 vs Downswing P4->P7)
    t_p1 = float(frames[p_idx["P1"]]["timestamp"])
    t_p4 = float(frames[p_idx["P4"]]["timestamp"])
    t_p7 = float(frames[p_idx["P7"]]["timestamp"])
    backswing_sec = max(0.05, t_p4 - t_p1)
    downswing_sec = max(0.03, t_p7 - t_p4)
    tempo_ratio = round(backswing_sec / downswing_sec, 2)
    tempo_score = _score_corridor(tempo_ratio, 2.55, 3.45, 0.95, 1.25)

    # Full Swing Path Arcs (Hand Arc + Clubhead Arc) divided into Backswing (P1..P4) and Downswing (P4..P8)
    backswing_hand_arc = [
        [round(float(frames[i]["grip"]["x"]), 1), round(float(frames[i]["grip"]["y"]), 1)]
        for i in range(p_idx["P1"], p_idx["P4"] + 1)
    ]
    downswing_hand_arc = [
        [round(float(frames[i]["grip"]["x"]), 1), round(float(frames[i]["grip"]["y"]), 1)]
        for i in range(p_idx["P4"], min(len(frames), p_idx["P8"] + 2))
    ]
    backswing_club_arc = [
        [round(float(frames[i]["shaft"]["tipX"]), 1), round(float(frames[i]["shaft"]["tipY"]), 1)]
        for i in range(p_idx["P1"], p_idx["P4"] + 1)
    ]
    downswing_club_arc = [
        [round(float(frames[i]["shaft"]["tipX"]), 1), round(float(frames[i]["shaft"]["tipY"]), 1)]
        for i in range(p_idx["P4"], min(len(frames), p_idx["P8"] + 2))
    ]

    metrics: List[Dict[str, Any]] = []
    p_details: Dict[str, Dict[str, Any]] = {}
    reference_lines: Dict[str, Any] = {}
    faults_and_drills: List[Dict[str, Any]] = []

    if view == "DTL":
        # Direction toward ball horizontally (+1 for RH golfer facing right, -1 for LH)
        ball_dir = 1.0 if ball[0] >= p1_lm["hipMid"][0] else -1.0

        # 1. Spine Tilt at Address (P1) & Impact (P7)
        spine_p1 = round(_angle_from_vertical_deg(p1_lm["hipMid"], p1_lm["upperSpine"]), 1)
        spine_p4 = round(_angle_from_vertical_deg(lm["P4"]["hipMid"], lm["P4"]["upperSpine"]), 1)
        spine_p7 = round(_angle_from_vertical_deg(lm["P7"]["hipMid"], lm["P7"]["upperSpine"]), 1)
        spine_delta_p7 = round(spine_p7 - spine_p1, 1)  # negative = standing up / losing posture

        # 2. Knee Flex at Address (P1)
        knee_interior = _interior_angle_deg(p1_lm["hipMid"], p1_lm["kneeMid"], p1_lm["ankleMid"])
        knee_flex_p1 = round(max(5.0, 180.0 - knee_interior), 1)

        # 3. Primary Shaft Plane & Hogan Shoulder Plane at Address
        dx_sb = abs(ball[0] - p1_lm["grip"][0])
        dy_sb = max(10.0, ball[1] - p1_lm["grip"][1])
        shaft_plane_deg = round(math.degrees(math.atan2(dy_sb, max(10.0, dx_sb))), 1)

        dx_sh = abs(ball[0] - p1_lm["upperSpine"][0])
        dy_sh = max(10.0, ball[1] - p1_lm["upperSpine"][1])
        shoulder_plane_deg = round(math.degrees(math.atan2(dy_sh, max(10.0, dx_sh))), 1)

        # 4. Tush Line & Early Extension (Pelvis depth retention P1 -> P7)
        glute_offset = torso_len * 0.24 * ball_dir
        tush_line_x = p1_lm["hipMid"][0] - glute_offset
        pelvis_shift_px_p4 = (lm["P4"]["hipMid"][0] - p1_lm["hipMid"][0]) * ball_dir
        pelvis_shift_px_p7 = (lm["P7"]["hipMid"][0] - p1_lm["hipMid"][0]) * ball_dir
        early_ext_pct = round((pelvis_shift_px_p7 / torso_len) * 100.0, 1)

        # 5. Head Box Stability (P1 -> P7 vertical & horizontal drift)
        head_vert_pct = round(((lm["P7"]["head"][1] - p1_lm["head"][1]) / torso_len) * 100.0, 1)  # negative = head lifted up
        head_horiz_pct = round(((lm["P7"]["head"][0] - p1_lm["head"][0]) * ball_dir / torso_len) * 100.0, 1)

        # 6. Backswing vs Downswing Plane Slot (P2/P3 vs P5/P6 hand & clubhead path angle from ball)
        def _ray_elev_from_ball(pt: Tuple[float, float]) -> float:
            dx = abs(ball[0] - pt[0])
            dy = ball[1] - pt[1]
            return math.degrees(math.atan2(dy, max(12.0, dx)))

        p2_hand_plane = _ray_elev_from_ball(lm["P2"]["grip"])
        p3_hand_plane = _ray_elev_from_ball(lm["P3"]["grip"])
        p5_hand_plane = _ray_elev_from_ball(lm["P5"]["grip"])
        p6_hand_plane = _ray_elev_from_ball(lm["P6"]["grip"])

        # Compare mid-downswing (avg P5,P6) vs mid-backswing (avg P2,P3):
        # Positive = steeper / over-the-top; Negative/Zero = shallowed into slot!
        plane_transition_delta = round((0.5 * (p5_hand_plane + p6_hand_plane)) - (0.5 * (p2_hand_plane + p3_hand_plane)), 1)
        p6_vs_corridor = round(p6_hand_plane - shaft_plane_deg, 1)

        # 7. Trail Elbow Structure at P4 Top
        if "trailShoulder" in lm["P4"] and "trailElbow" in lm["P4"] and "trailWrist" in lm["P4"]:
            trail_elbow_p4 = round(
                _interior_angle_deg(lm["P4"]["trailShoulder"], lm["P4"]["trailElbow"], lm["P4"]["trailWrist"]), 1
            )
        else:
            trail_elbow_p4 = 88.0

        # 8. Finish Spine Balance (P9)
        finish_spine_deg = round(_angle_from_vertical_deg(lm["P9"]["hipMid"], lm["P9"]["upperSpine"]), 1)

        # Score each DTL metric against Tour Corridors
        s_spine_p1 = _score_corridor(spine_p1, 32.0, 44.0, 10.0, 10.0)
        s_knee_p1 = _score_corridor(knee_flex_p1, 18.0, 32.0, 10.0, 12.0)
        s_early_ext = _score_corridor(early_ext_pct, -3.5, 4.5, 8.0, 11.0)
        s_posture_ret = _score_corridor(spine_delta_p7, -4.5, 4.5, 9.0, 9.0)
        s_transition = _score_corridor(plane_transition_delta, -6.5, 2.5, 8.0, 9.5)
        s_delivery_plane = _score_corridor(p6_vs_corridor, -4.0, 9.0, 9.0, 11.0)
        s_head_box = _score_corridor(head_vert_pct, -4.0, 7.0, 9.0, 9.0)
        s_finish = _score_corridor(finish_spine_deg, 0.0, 15.0, 8.0, 14.0)

        metrics = [
            {
                "id": "spine_address",
                "label": "Setup Spine Angle",
                "position": "P1",
                "value": spine_p1,
                "unit": "°",
                "tourRange": "32° – 44°",
                "idealMin": 32.0,
                "idealMax": 44.0,
                "score": s_spine_p1,
                "status": _status_tag(s_spine_p1),
                "insight": (
                    f"Athletic {spine_p1}° hip hinge puts shoulders squarely over toes."
                    if s_spine_p1 >= 85
                    else (
                        f"Too upright at {spine_p1}° — hinge more from the hip sockets (target 36°–40°)."
                        if spine_p1 < 32.0
                        else f"Excessive forward bend ({spine_p1}°) — stand slightly taller for freer turn."
                    )
                ),
            },
            {
                "id": "knee_flex",
                "label": "Setup Knee Flex",
                "position": "P1",
                "value": knee_flex_p1,
                "unit": "°",
                "tourRange": "18° – 32°",
                "idealMin": 18.0,
                "idealMax": 32.0,
                "score": s_knee_p1,
                "status": _status_tag(s_knee_p1),
                "insight": (
                    f"Balanced {knee_flex_p1}° athletic knee flex engages ground force."
                    if s_knee_p1 >= 85
                    else f"Knee flex is {knee_flex_p1}° — aim for soft ~24° athletic knee bend."
                ),
            },
            {
                "id": "plane_transition",
                "label": "Transition Shallowing",
                "position": "P5",
                "value": plane_transition_delta,
                "unit": "°",
                "tourRange": "-6.5° – +2.5°",
                "idealMin": -6.5,
                "idealMax": 2.5,
                "score": s_transition,
                "status": _status_tag(s_transition),
                "insight": (
                    f"Downswing drops {abs(plane_transition_delta):.1f}° shallower/on-plane into the delivery slot."
                    if plane_transition_delta <= 2.5 and plane_transition_delta >= -6.5
                    else (
                        f"Downswing steepens +{plane_transition_delta}° above backswing plane (over-the-top tendency)."
                        if plane_transition_delta > 2.5
                        else f"Drops {plane_transition_delta}° very deep underneath plane — monitor stuck blocks/hooks."
                    )
                ),
            },
            {
                "id": "delivery_plane",
                "label": "Delivery Corridor (P6)",
                "position": "P6",
                "value": p6_vs_corridor,
                "unit": "°",
                "tourRange": "-4° – +9° vs Shaft Plane",
                "idealMin": -4.0,
                "idealMax": 9.0,
                "score": s_delivery_plane,
                "status": _status_tag(s_delivery_plane),
                "insight": (
                    f"Hands & club track cleanly inside the Hogan swing-plane wedge ({p6_vs_corridor:+.1f}°)."
                    if s_delivery_plane >= 84
                    else f"Delivery sits {p6_vs_corridor:+.1f}° outside ideal shaft-plane corridor."
                ),
            },
            {
                "id": "tush_line",
                "label": "Pelvis Depth (Tush Line)",
                "position": "P7",
                "value": early_ext_pct,
                "unit": "%",
                "tourRange": "-3.5% – +4.5%",
                "idealMin": -3.5,
                "idealMax": 4.5,
                "score": s_early_ext,
                "status": _status_tag(s_early_ext),
                "insight": (
                    f"Pelvis holds the tush line cleanly ({early_ext_pct:+.1f}% shift) creating room for the arms."
                    if s_early_ext >= 84
                    else f"Early extension detected: pelvis thrusts {early_ext_pct:+.1f}% toward ball off the tush line."
                ),
            },
            {
                "id": "posture_retention",
                "label": "Spine Angle Retention",
                "position": "P7",
                "value": spine_delta_p7,
                "unit": "°",
                "tourRange": "-4.5° – +4.5°",
                "idealMin": -4.5,
                "idealMax": 4.5,
                "score": s_posture_ret,
                "status": _status_tag(s_posture_ret),
                "insight": (
                    f"Chest stays down through the strike ({spine_p1}° → {spine_p7}°, Δ {spine_delta_p7:+.1f}°)."
                    if s_posture_ret >= 84
                    else (
                        f"Loss of posture: spine rises {abs(spine_delta_p7):.1f}° more upright ({spine_p1}° → {spine_p7}°) through impact."
                        if spine_delta_p7 < -4.5
                        else f"Excessive dip ({spine_delta_p7:+.1f}°) through impact."
                    )
                ),
            },
            {
                "id": "head_box",
                "label": "Head Box Stability",
                "position": "P7",
                "value": head_vert_pct,
                "unit": "%",
                "tourRange": "-4% – +7%",
                "idealMin": -4.0,
                "idealMax": 7.0,
                "score": s_head_box,
                "status": _status_tag(s_head_box),
                "insight": (
                    f"Steady head level from setup to impact ({head_vert_pct:+.1f}% vertical)."
                    if s_head_box >= 84
                    else f"Head shifts vertically {head_vert_pct:+.1f}% before the ball leaves the clubface."
                ),
            },
            {
                "id": "tempo",
                "label": "Tour Tempo Ratio",
                "position": "P4",
                "value": tempo_ratio,
                "unit": ":1",
                "tourRange": "2.6:1 – 3.4:1",
                "idealMin": 2.55,
                "idealMax": 3.45,
                "score": tempo_score,
                "status": _status_tag(tempo_score),
                "insight": (
                    f"Rhythmic {tempo_ratio}:1 Tour Tempo ({backswing_sec:.2f}s back / {downswing_sec:.2f}s down)."
                    if tempo_score >= 84
                    else f"Tempo is {tempo_ratio}:1 ({backswing_sec:.2f}s back / {downswing_sec:.2f}s down) — Tour target is ~3.0:1."
                ),
            },
            {
                "id": "finish_balance",
                "label": "Balanced Finish",
                "position": "P9",
                "value": finish_spine_deg,
                "unit": "°",
                "tourRange": "0° – 15°",
                "idealMin": 0.0,
                "idealMax": 15.0,
                "score": s_finish,
                "status": _status_tag(s_finish),
                "insight": (
                    f"Stacked, tall {finish_spine_deg}° finish fully posted on the lead leg."
                    if s_finish >= 84
                    else f"Finish spine tilt is {finish_spine_deg}° — work toward a tall, stacked post over lead heel."
                ),
            },
        ]

        reference_lines = {
            "view": "DTL",
            "ball": [round(ball[0], 1), round(ball[1], 1)],
            "shaftPlaneOrigin": [round(ball[0], 1), round(ball[1], 1)],
            "shaftPlaneTop": [
                round(ball[0] - ball_dir * body_h * 0.95 / max(0.35, math.tan(math.radians(shaft_plane_deg))), 1),
                round(ball[1] - body_h * 0.95, 1),
            ],
            "shoulderPlaneTop": [
                round(ball[0] - ball_dir * body_h * 0.95 / max(0.35, math.tan(math.radians(shoulder_plane_deg))), 1),
                round(ball[1] - body_h * 0.95, 1),
            ],
            "tushLineX": round(tush_line_x, 1),
            "tushLineYTop": round(p1_lm["upperSpine"][1] - torso_len * 0.15, 1),
            "tushLineYBot": round(p1_lm["ankleMid"][1], 1),
            "headBox": [
                round(p1_lm["head"][0] - torso_len * 0.18, 1),
                round(p1_lm["head"][1] - torso_len * 0.18, 1),
                round(torso_len * 0.36, 1),
                round(torso_len * 0.36, 1),
            ],
            "p1Spine": [
                [round(p1_lm["hipMid"][0], 1), round(p1_lm["hipMid"][1], 1)],
                [round(p1_lm["upperSpine"][0], 1), round(p1_lm["upperSpine"][1], 1)],
            ],
            "shaftPlaneDeg": shaft_plane_deg,
            "shoulderPlaneDeg": shoulder_plane_deg,
        }

        # Specific DTL Faults & Actionable Tour Drills
        if early_ext_pct > 4.5 or spine_delta_p7 < -4.5:
            faults_and_drills.append({
                "severity": "primary",
                "title": "Early Extension / Loss of Tush Line Through Impact",
                "positions": ["P5", "P6", "P7"],
                "diagnosis": (
                    f"Between P4 and P7, your pelvis moves {early_ext_pct:+.1f}% toward the golf ball and your spine stands up "
                    f"by {abs(spine_delta_p7):.1f}° ({spine_p1}° → {spine_p7}°). This crowds your arm space at P6–P7, forcing high hands or a timing flip."
                ),
                "drill": "Chair / Alignment-Stick Tush Line Drill: Place a golf bag or chair lightly against your glutes at address. Feel your LEFT glute push the bag backward at P5–P7 while keeping chest angles covering the ball.",
            })
        if plane_transition_delta > 2.5 or p6_vs_corridor > 9.0:
            faults_and_drills.append({
                "severity": "primary" if plane_transition_delta > 5.0 else "secondary",
                "title": "Steep Transition / Over-the-Plane Delivery",
                "positions": ["P4", "P5", "P6"],
                "diagnosis": (
                    f"In transition (P4 → P5), the hands and shaft shift {plane_transition_delta:+.1f}° steeper than your backswing arc "
                    f"({p6_vs_corridor:+.1f}° relative to setup shaft plane at P6)."
                ),
                "drill": "Split-Grip Pump & Headcover Gate Drill: Place a headcover 6 inches outside and behind the ball. Feel your trail elbow pitch in front of your trail hip while your back stays to the target for a split second at P5.",
            })
        if tempo_score < 80:
            faults_and_drills.append({
                "severity": "secondary",
                "title": f"Swing Tempo Pacing ({tempo_ratio}:1)",
                "positions": ["P1", "P4", "P7"],
                "diagnosis": (
                    f"Backswing took {backswing_sec:.2f}s vs {downswing_sec:.2f}s downswing ({tempo_ratio}:1 ratio vs 3.0:1 Tour benchmark)."
                ),
                "drill": "21/7 or 24/8 Tour Tempo Count: Hum a smooth 3-count ('one-and-two') to P4 and crisp 'three' at P7 impact.",
            })

        # Per-position P1..P9 grades & specific callouts
        p_scores_map = {
            "P1": round(0.55 * s_spine_p1 + 0.45 * s_knee_p1, 1),
            "P2": _score_corridor(p2_hand_plane - shaft_plane_deg, -8.0, 9.0, 10.0, 12.0),
            "P3": _score_corridor(p3_hand_plane - shaft_plane_deg, -4.0, 14.0, 10.0, 12.0),
            "P4": round(0.55 * _score_corridor(trail_elbow_p4, 70.0, 108.0, 18.0, 22.0) + 0.45 * tempo_score, 1),
            "P5": s_transition,
            "P6": s_delivery_plane,
            "P7": round(0.45 * s_early_ext + 0.35 * s_posture_ret + 0.20 * s_head_box, 1),
            "P8": round(0.55 * s_posture_ret + 0.45 * s_finish, 1),
            "P9": s_finish,
        }
        p_callouts = {
            "P1": f"Spine {spine_p1}° | Knee flex {knee_flex_p1}° | Shaft plane {shaft_plane_deg}°",
            "P2": f"Takeaway plane {p2_hand_plane - shaft_plane_deg:+.1f}° vs baseline shaft line",
            "P3": f"Lead-arm parallel plane {p3_hand_plane - shaft_plane_deg:+.1f}° inside Hogan wedge",
            "P4": f"Top coil spine {spine_p4}° | Trail elbow {trail_elbow_p4}° | Backswing {backswing_sec:.2f}s",
            "P5": f"Transition plane shift {plane_transition_delta:+.1f}° vs backswing path",
            "P6": f"Delivery slot {p6_vs_corridor:+.1f}° vs setup shaft plane",
            "P7": f"Tush line {early_ext_pct:+.1f}% | Spine {spine_p7}° (Δ {spine_delta_p7:+.1f}°)",
            "P8": f"Post-impact extension | Head vertical {head_vert_pct:+.1f}%",
            "P9": f"Finish spine {finish_spine_deg}° from vertical | Full rotation hold",
        }

    else:
        # ==================== FACE-ON (FO) BIOMECHANICS ====================
        # Target horizontal direction in FO frame (+1 if lead ankle is to viewer's right of trail ankle)
        if "leadAnkle" in p1_lm and "trailAnkle" in p1_lm:
            target_dir = 1.0 if p1_lm["leadAnkle"][0] >= p1_lm["trailAnkle"][0] else -1.0
            stance_w = max(45.0, abs(p1_lm["leadAnkle"][0] - p1_lm["trailAnkle"][0]))
            lead_ankle_x = p1_lm["leadAnkle"][0]
            trail_ankle_x = p1_lm["trailAnkle"][0]
        else:
            target_dir = 1.0 if handed == "RH" else -1.0
            stance_w = torso_len * 0.72
            lead_ankle_x = p1_lm["hipMid"][0] + target_dir * 0.5 * stance_w
            trail_ankle_x = p1_lm["hipMid"][0] - target_dir * 0.5 * stance_w

        shoulder_w = (
            max(40.0, abs(p1_lm["leadShoulder"][0] - p1_lm["trailShoulder"][0]))
            if ("leadShoulder" in p1_lm and "trailShoulder" in p1_lm)
            else stance_w * 0.85
        )

        # 1. Stance Width Ratio & Secondary Spine Tilt Away From Target at P1
        stance_ratio = round(stance_w / shoulder_w, 2)
        # Away from target means upperSpine shifted toward -target_dir relative to hipMid
        spine_tilt_away_p1 = round(
            -_signed_angle_from_vertical_deg(p1_lm["hipMid"], p1_lm["upperSpine"]) * target_dir, 1
        )

        # 2. Lateral Hip Sway at P4 (away from target) & Forward Weight Shift at P7 (toward target)
        hip_shift_p4_pct = round(
            ((lm["P4"]["hipMid"][0] - p1_lm["hipMid"][0]) * (-target_dir) / stance_w) * 100.0, 1
        )  # positive = swayed away from target
        hip_shift_p7_pct = round(
            ((lm["P7"]["hipMid"][0] - p1_lm["hipMid"][0]) * target_dir / stance_w) * 100.0, 1
        )  # positive = shifted toward target (good!)

        # 3. Lateral Head Box Stability (P1 -> P4 & P1 -> P7)
        head_sway_p4_pct = round(
            ((lm["P4"]["head"][0] - p1_lm["head"][0]) * (-target_dir) / torso_len) * 100.0, 1
        )
        head_drift_p7_pct = round(
            ((lm["P7"]["head"][0] - p1_lm["head"][0]) * target_dir / torso_len) * 100.0, 1
        )

        # 4. Hand Arc Width / Structure at P3 & P4 (immune to 2D cross-chest foreshortening!)
        hand_width_p3_pct = round((_dist(lm["P3"]["grip"], lm["P3"]["upperSpine"]) / torso_len) * 100.0, 1)
        hand_width_p4_pct = round((_dist(lm["P4"]["grip"], lm["P4"]["upperSpine"]) / torso_len) * 100.0, 1)

        # 5. Downswing Wrist Lag Angle at P6 (angle between lead forearm wrist->elbow and shaft grip->tip)
        d6 = lm["P6"]
        if "leadElbow" in d6:
            lag_p6 = round(_interior_angle_deg(d6["leadElbow"], d6["grip"], d6["clubTip"]), 1)
        else:
            lag_p6 = round(_interior_angle_deg(d6["upperSpine"], d6["grip"], d6["clubTip"]), 1)

        # 6. Impact Forward Shaft Lean (P7): positive when hands lead ahead of clubhead/ball toward target
        imp_grip = lm["P7"]["grip"]
        # Use ball position as true strike point if ball confidence is solid, blended with shaft vector
        strike_pt = ball if float(vision["ball"]["confidence"]) >= 0.35 else lm["P7"]["clubTip"]
        shaft_lean_p7 = round(
            math.degrees(math.atan2((imp_grip[0] - strike_pt[0]) * target_dir, max(20.0, strike_pt[1] - imp_grip[1]))),
            1,
        )

        # 7. Post-Impact Extension (Hand Release Width at P8)
        hand_ext_p8_pct = round((_dist(lm["P8"]["grip"], lm["P8"]["upperSpine"]) / torso_len) * 100.0, 1)

        # Score FO Metrics
        s_spine_p1 = _score_corridor(spine_tilt_away_p1, 2.0, 11.0, 6.0, 8.0)
        s_stance = _score_corridor(stance_ratio, 0.98, 1.38, 0.25, 0.30)
        s_sway_p4 = _score_corridor(hip_shift_p4_pct, -8.0, 8.0, 10.0, 12.0)
        s_lead_arm = _score_corridor(hand_width_p4_pct, 52.0, 95.0, 18.0, 20.0)
        s_lag_p6 = _score_corridor(lag_p6, 65.0, 112.0, 18.0, 24.0)
        s_weight_p7 = _score_corridor(hip_shift_p7_pct, 7.0, 30.0, 12.0, 14.0)
        s_shaft_lean = _score_corridor(shaft_lean_p7, 1.5, 13.0, 8.0, 9.0)
        s_head_fo = _score_corridor(abs(head_sway_p4_pct), 0.0, 9.0, 5.0, 11.0)
        s_ext_p8 = _score_corridor(hand_ext_p8_pct, 50.0, 98.0, 18.0, 20.0)

        metrics = [
            {
                "id": "secondary_tilt",
                "label": "Secondary Spine Tilt",
                "position": "P1",
                "value": spine_tilt_away_p1,
                "unit": "°",
                "tourRange": "2° – 11° away",
                "idealMin": 2.0,
                "idealMax": 11.0,
                "score": s_spine_p1,
                "status": _status_tag(s_spine_p1),
                "insight": (
                    f"Clean {spine_tilt_away_p1}° secondary axis tilt sets your head nicely behind the golf ball."
                    if s_spine_p1 >= 84
                    else (
                        f"Upper body leans toward target ({spine_tilt_away_p1:+.1f}°) — bump hips slightly forward to set ~6° tilt away."
                        if spine_tilt_away_p1 < 2.0
                        else f"Excessive tilt away from target ({spine_tilt_away_p1}°) — can cause low-point behind ball."
                    )
                ),
            },
            {
                "id": "stance_width",
                "label": "Stance Width Ratio",
                "position": "P1",
                "value": stance_ratio,
                "unit": "×",
                "tourRange": "1.00× – 1.38× shoulders",
                "idealMin": 0.98,
                "idealMax": 1.38,
                "score": s_stance,
                "status": _status_tag(s_stance),
                "insight": f"Stance is {stance_ratio}× shoulder width — stable athletic base.",
            },
            {
                "id": "hip_sway",
                "label": "Backswing Pelvis Coil",
                "position": "P4",
                "value": hip_shift_p4_pct,
                "unit": "%",
                "tourRange": "-8% – +6% sway",
                "idealMin": -8.0,
                "idealMax": 6.0,
                "score": s_sway_p4,
                "status": _status_tag(s_sway_p4),
                "insight": (
                    f"Centered hip turn ({hip_shift_p4_pct:+.1f}% lateral shift) stays inside the trail leg post."
                    if s_sway_p4 >= 84
                    else (
                        f"Lateral hip sway of +{hip_shift_p4_pct:.1f}% away from target — coil inside trail heel instead of sliding."
                        if hip_shift_p4_pct > 6.0
                        else f"Reverse pivot tendency ({hip_shift_p4_pct:+.1f}% toward target at top)."
                    )
                ),
            },
            {
                "id": "lead_arm_top",
                "label": "Top Hand Arc Width",
                "position": "P4",
                "value": hand_width_p4_pct,
                "unit": "%",
                "tourRange": "52% – 95% torso",
                "idealMin": 52.0,
                "idealMax": 95.0,
                "score": s_lead_arm,
                "status": _status_tag(s_lead_arm),
                "insight": (
                    f"Wide {hand_width_p4_pct}% hand-to-sternum arc maintains strong leverage at P4."
                    if s_lead_arm >= 84
                    else f"Hands collapse narrow ({hand_width_p4_pct}% torso) at P4 — push grip wider away from right shoulder."
                ),
            },
            {
                "id": "wrist_lag",
                "label": "Delivery Wrist Lag",
                "position": "P6",
                "value": lag_p6,
                "unit": "°",
                "tourRange": "65° – 108°",
                "idealMin": 65.0,
                "idealMax": 108.0,
                "score": s_lag_p6,
                "status": _status_tag(s_lag_p6),
                "insight": (
                    f"Strong {lag_p6}° wrist-to-shaft lag stored into P6 delivery."
                    if s_lag_p6 >= 84
                    else f"Early release / casting tendency ({lag_p6}° angle at P6) — retain wrist hinge longer as hips turn."
                ),
            },
            {
                "id": "weight_shift",
                "label": "Pelvis Shift to Lead Side",
                "position": "P7",
                "value": hip_shift_p7_pct,
                "unit": "%",
                "tourRange": "+8% – +30% stance",
                "idealMin": 8.0,
                "idealMax": 30.0,
                "score": s_weight_p7,
                "status": _status_tag(s_weight_p7),
                "insight": (
                    f"Dynamic +{hip_shift_p7_pct:.1f}% pelvis shift onto lead post moves low-point forward of ball."
                    if s_weight_p7 >= 84
                    else f"Pelvis shifts only {hip_shift_p7_pct:+.1f}% toward target by P7 — bump pressure into lead heel in transition."
                ),
            },
            {
                "id": "shaft_lean",
                "label": "Impact Forward Shaft Lean",
                "position": "P7",
                "value": shaft_lean_p7,
                "unit": "°",
                "tourRange": "+2° – +13° forward",
                "idealMin": 2.0,
                "idealMax": 13.0,
                "score": s_shaft_lean,
                "status": _status_tag(s_shaft_lean),
                "insight": (
                    f"Crisp +{shaft_lean_p7:.1f}° forward shaft lean compresses the ball with hands leading."
                    if s_shaft_lean >= 84
                    else f"Shaft lean is {shaft_lean_p7:+.1f}° at impact — work on keeping lead wrist flat (bowed) ahead of ball."
                ),
            },
            {
                "id": "head_stability_fo",
                "label": "Head Lateral Stability",
                "position": "P4",
                "value": round(abs(head_sway_p4_pct), 1),
                "unit": "%",
                "tourRange": "0% – 9%",
                "idealMin": 0.0,
                "idealMax": 9.0,
                "score": s_head_fo,
                "status": _status_tag(s_head_fo),
                "insight": (
                    f"Quiet head box ({head_sway_p4_pct:+.1f}% lateral motion) anchors consistent strike depth."
                    if s_head_fo >= 84
                    else f"Head drifts {head_sway_p4_pct:+.1f}% laterally in backswing — keep sternum & eyes centered."
                ),
            },
            {
                "id": "tempo",
                "label": "Tour Tempo Ratio",
                "position": "P4",
                "value": tempo_ratio,
                "unit": ":1",
                "tourRange": "2.6:1 – 3.4:1",
                "idealMin": 2.55,
                "idealMax": 3.45,
                "score": tempo_score,
                "status": _status_tag(tempo_score),
                "insight": (
                    f"Rhythmic {tempo_ratio}:1 Tour Tempo ({backswing_sec:.2f}s back / {downswing_sec:.2f}s down)."
                    if tempo_score >= 84
                    else f"Tempo is {tempo_ratio}:1 ({backswing_sec:.2f}s back / {downswing_sec:.2f}s down) — Tour target is ~3.0:1."
                ),
            },
        ]

        reference_lines = {
            "view": "FO",
            "targetDir": target_dir,
            "ball": [round(ball[0], 1), round(ball[1], 1)],
            "leadPostX": round(lead_ankle_x, 1),
            "trailPostX": round(trail_ankle_x, 1),
            "postYTop": round(p1_lm["upperSpine"][1] - torso_len * 0.15, 1),
            "postYBot": round(p1_lm["ankleMid"][1] + 10.0, 1),
            "ballLineX": round(ball[0], 1),
            "headBox": [
                round(p1_lm["head"][0] - torso_len * 0.18, 1),
                round(p1_lm["head"][1] - torso_len * 0.18, 1),
                round(torso_len * 0.36, 1),
                round(torso_len * 0.36, 1),
            ],
            "p1Spine": [
                [round(p1_lm["hipMid"][0], 1), round(p1_lm["hipMid"][1], 1)],
                [round(p1_lm["upperSpine"][0], 1), round(p1_lm["upperSpine"][1], 1)],
            ],
        }

        if shaft_lean_p7 < 2.0 or lag_p6 > 108.0:
            faults_and_drills.append({
                "severity": "primary",
                "title": "Early Release / Scooping Through Impact",
                "positions": ["P6", "P7", "P8"],
                "diagnosis": (
                    f"Delivery lag opens to {lag_p6}° at P6 with {shaft_lean_p7:+.1f}° shaft lean at P7. "
                    f"Letting the clubhead pass or catch the hands early adds loft and hurts turf compression."
                ),
                "drill": "Punisher / Alignment-Stick Lead-Side Drill: Grip an alignment stick extending 18\" past the butt of the club along your lead hip. Hit half-speed 8-irons without the stick slapping your lead ribs before P8.",
            })
        if hip_shift_p7_pct < 8.0:
            faults_and_drills.append({
                "severity": "primary",
                "title": "Insufficient Forward Pelvis Shift Before Impact",
                "positions": ["P5", "P6", "P7"],
                "diagnosis": (
                    f"Pelvis shifts {hip_shift_p7_pct:+.1f}% of stance width toward the target by P7 (Tour range +8% to +30%). "
                    f"Hanging back keeps swing low-point behind the golf ball."
                ),
                "drill": "Step-Through / Pressure-Board Drill: Take your backswing to P3, feel your lead foot stomp pressure into the turf before your arms start down, and let your trail foot walk through after the shot.",
            })
        if hand_width_p4_pct < 52.0:
            faults_and_drills.append({
                "severity": "secondary",
                "title": f"Narrow Hand Arc at Top ({hand_width_p4_pct}%)",
                "positions": ["P3", "P4"],
                "diagnosis": (
                    f"Hands pull narrow ({hand_width_p4_pct}% of torso height from sternum) at P4, reducing swing arc width."
                ),
                "drill": "Smart-Ball / Trail-Thumb Push Drill: Feel your trail palm gently push the grip away from your right shoulder from P2 to P4, stopping your swing as soon as your shoulders stop turning.",
            })

        p_scores_map = {
            "P1": round(0.55 * s_spine_p1 + 0.45 * s_stance, 1),
            "P2": round(0.55 * s_head_fo + 0.45 * _score_corridor(hand_width_p3_pct, 52.0, 98.0, 18.0, 20.0), 1),
            "P3": _score_corridor(hand_width_p3_pct, 52.0, 98.0, 18.0, 20.0),
            "P4": round(0.40 * s_sway_p4 + 0.35 * s_lead_arm + 0.25 * tempo_score, 1),
            "P5": round(0.55 * s_weight_p7 + 0.45 * s_lag_p6, 1),
            "P6": s_lag_p6,
            "P7": round(0.50 * s_shaft_lean + 0.35 * s_weight_p7 + 0.15 * s_head_fo, 1),
            "P8": s_ext_p8,
            "P9": round(0.60 * s_weight_p7 + 0.40 * s_ext_p8, 1),
        }
        p_callouts = {
            "P1": f"Secondary tilt {spine_tilt_away_p1:+.1f}° | Stance {stance_ratio}× shoulders",
            "P2": f"Wide one-piece takeaway | Head box centered",
            "P3": f"Arc width {hand_width_p3_pct}% torso | Coiling inside trail post",
            "P4": f"Top width {hand_width_p4_pct}% | Hip coil {hip_shift_p4_pct:+.1f}% | Tempo {tempo_ratio}:1",
            "P5": f"Pressure shifting into lead post | Retaining wrist hinge",
            "P6": f"Delivery wrist lag {lag_p6}° | Club slotting into ball",
            "P7": f"Forward shaft lean {shaft_lean_p7:+.1f}° | Pelvis shift {hip_shift_p7_pct:+.1f}%",
            "P8": f"Post-impact extension width {hand_ext_p8_pct}% torso",
            "P9": f"Balanced finish stacked over lead ankle post",
        }

    if not faults_and_drills:
        faults_and_drills.append({
            "severity": "positive",
            "title": "Tour-Caliber Kinematic Sequence",
            "positions": ["P1", "P4", "P7", "P9"],
            "diagnosis": "All primary posture, plane, lag, and tempo checkpoints fall inside Tour biomechanical corridors.",
            "drill": "Random-Target Tempo Maintenance: Alternate clubs and targets on every ball while holding your 3:1 rhythm and balanced 3-second P9 finish.",
        })

    for p_code in ["P1", "P2", "P3", "P4", "P5", "P6", "P7", "P8", "P9"]:
        idx = p_idx[p_code]
        sc = p_scores_map[p_code]
        p_details[p_code] = {
            "position": p_code,
            "name": P_POSITION_INFO[p_code]["name"],
            "subtitle": P_POSITION_INFO[p_code]["subtitle"],
            "frameIndex": idx,
            "timestamp": round(float(frames[idx]["timestamp"]), 3),
            "score": sc,
            "grade": _letter_grade(sc),
            "status": _status_tag(sc),
            "callout": p_callouts[p_code],
            "landmarks": {k: [round(v[0], 1), round(v[1], 1)] for k, v in lm[p_code].items()},
            "shaftAngleDeg": round(float(frames[idx]["shaft"]["angleDeg"]), 1),
        }

    overall_score = round(sum(m["score"] for m in metrics) / max(1, len(metrics)), 1)

    # Category Sub-Scores
    setup_scores = [m["score"] for m in metrics if m["position"] == "P1"]
    backswing_scores = [p_scores_map["P2"], p_scores_map["P3"], p_scores_map["P4"]]
    downswing_scores = [p_scores_map["P5"], p_scores_map["P6"]]
    impact_scores = [p_scores_map["P7"], p_scores_map["P8"], p_scores_map["P9"]]

    categories = {
        "setup": round(sum(setup_scores) / max(1, len(setup_scores)), 1),
        "backswing": round(sum(backswing_scores) / len(backswing_scores), 1),
        "transition": round(sum(downswing_scores) / len(downswing_scores), 1),
        "impactFinish": round(sum(impact_scores) / len(impact_scores), 1),
        "tempo": tempo_score,
    }

    # Optional Comparison vs Pinned "My Best Swing" Reference Video (when same camera view)
    reference_comparison = None
    if reference_analysis and reference_analysis.get("cameraView") == view:
        ref_metrics_by_id = {m["id"]: m for m in reference_analysis.get("metrics", [])}
        deltas = []
        sim_scores = []
        for m in metrics:
            rm = ref_metrics_by_id.get(m["id"])
            if not rm:
                continue
            diff = round(m["value"] - rm["value"], 2)
            span = max(2.0, m["idealMax"] - m["idealMin"])
            match_pct = max(25.0, min(100.0, 100.0 - 45.0 * (abs(diff) / span)))
            sim_scores.append(match_pct)
            deltas.append({
                "id": m["id"],
                "label": m["label"],
                "position": m["position"],
                "current": m["value"],
                "reference": rm["value"],
                "delta": diff,
                "unit": m["unit"],
                "similarity": round(match_pct, 1),
            })
        ref_match = round(sum(sim_scores) / max(1, len(sim_scores)), 1)
        reference_comparison = {
            "referenceId": reference_analysis.get("id"),
            "referenceName": reference_analysis.get("title", "Reference Swing"),
            "similarityScore": ref_match,
            "similarityGrade": _letter_grade(ref_match),
            "deltas": deltas,
        }

    return {
        "cameraView": view,
        "cameraConfidence": round(float(vision.get("cameraConfidence", 0.9)), 2),
        "handedness": handed,
        "width": vision["width"],
        "height": vision["height"],
        "fps": round(fps, 1),
        "duration": round(float(vision["duration"]), 2),
        "frameCount": len(frames),
        "overallScore": overall_score,
        "overallGrade": _letter_grade(overall_score),
        "categories": categories,
        "tempo": {
            "backswingSec": round(backswing_sec, 3),
            "downswingSec": round(downswing_sec, 3),
            "ratio": tempo_ratio,
            "score": tempo_score,
        },
        "metrics": metrics,
        "positions": p_details,
        "referenceLines": reference_lines,
        "arcs": {
            "backswingHand": backswing_hand_arc,
            "downswingHand": downswing_hand_arc,
            "backswingClub": backswing_club_arc,
            "downswingClub": downswing_club_arc,
        },
        "faults": faults_and_drills,
        "referenceComparison": reference_comparison,
    }
