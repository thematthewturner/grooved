"""
Session statistics and the coaching session report.

Input: the ordered shots of one practice session (already analyzed swing records).
Output: a JSON report with
  * per-metric variance-from-standard statistics (bias, spread, Tour-window hit rate, 95% CI, trend)
  * strengths (positive reinforcement) and 1-2 focus priorities with evidence, drill, cue and target
  * a practice plan built on motor-learning research
  * the scoring method and the references it relies on
"""

from __future__ import annotations

import math
import time
from typing import Any, Dict, List, Optional, Tuple

from coaching_kb import kb_entry
from norms import (
    REFERENCES,
    SCORING_VERSION,
    TOUR_WINDOW_Z,
    infer_club_from_text,
    is_plausible,
    metric_z,
    norm_payload,
    score_from_z,
)

_T95 = [12.706, 4.303, 3.182, 2.776, 2.571, 2.447, 2.365, 2.306, 2.262, 2.228, 2.201, 2.179, 2.160, 2.145,
        2.131, 2.120, 2.110, 2.101, 2.093, 2.086, 2.080, 2.074, 2.069, 2.064, 2.060, 2.056, 2.052, 2.048,
        2.045, 2.042]

OUTLIER_MODIFIED_Z = 3.5


def _letter_grade(score: float) -> str:
    for cut, g in ((95, "A+"), (90, "A"), (86, "A-"), (82, "B+"), (78, "B"), (74, "B-"), (70, "C+"), (65, "C"), (60, "C-")):
        if score >= cut:
            return g
    return "D"


def _mean(xs: List[float]) -> float:
    return sum(xs) / len(xs)


def _sd(xs: List[float]) -> float:
    if len(xs) < 2:
        return 0.0
    m = _mean(xs)
    return math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - 1))


def _median(xs: List[float]) -> float:
    s = sorted(xs)
    n = len(s)
    return s[n // 2] if n % 2 else 0.5 * (s[n // 2 - 1] + s[n // 2])


def _t95(df: int) -> float:
    return _T95[df - 1] if 1 <= df <= len(_T95) else 1.96


def _ols_slope(xs: List[float], ys: List[float]) -> float:
    if len(xs) < 3:
        return 0.0
    mx, my = _mean(xs), _mean(ys)
    den = sum((x - mx) ** 2 for x in xs)
    return 0.0 if den < 1e-9 else sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / den


def _fmt(v: float, unit: str) -> str:
    if unit in (":1",):
        return f"{v:.2f}{unit}"
    if unit == "×":
        return f"{v:.2f}{unit}"
    return f"{v:+.1f}{unit}" if unit == "%" and v != 0 else f"{v:.1f}{unit}"


def _window_text(lo: float, hi: float, unit: str) -> str:
    if unit in (":1", "×"):
        return f"{lo:.2f}–{hi:.2f}{unit}"
    return f"{lo:g}–{hi:g}{unit}"


# --------------------------------------------------------------------------------------
# Shot screening
# --------------------------------------------------------------------------------------

def _shot_club_class(rec: Dict[str, Any]) -> str:
    if rec.get("clubClass"):
        return str(rec["clubClass"])
    cls, _ = infer_club_from_text(rec.get("club") or rec.get("originalFilename"))
    return cls


def _screen_shots(shots: List[Tuple[int, Dict[str, Any]]]) -> Dict[str, Dict[str, Any]]:
    """Flags tracking failures (>= 2 implausible metrics OR physically impossible swing timing) per swing id."""
    screened: Dict[str, Dict[str, Any]] = {}
    for _, rec in shots:
        bad = [m["id"] for m in rec.get("metrics", []) if not is_plausible(m["id"], m.get("value"))]
        tempo = rec.get("tempo") or {}
        bs = float(tempo.get("backswingSec", 0.7))
        ds = float(tempo.get("downswingSec", 0.25))
        bad_timing = bs < 0.30 or ds < 0.12
        excluded = len(bad) >= 2 or bad_timing
        if bad_timing:
            reason = f"Tracking failure (swing timing {bs:.2f}s / {ds:.2f}s outside full-swing bounds)"
        elif len(bad) >= 2:
            reason = f"Tracking failure ({', '.join(bad)} outside physical limits)"
        else:
            reason = ""
        screened[rec["id"]] = {
            "excluded": excluded,
            "reason": reason,
            "implausible": set(bad),
        }
    return screened


# --------------------------------------------------------------------------------------
# Per-metric variance-from-standard statistics
# --------------------------------------------------------------------------------------

def _metric_stats(view: str, shots: List[Tuple[int, Dict[str, Any]]], screened: Dict[str, Dict[str, Any]]) -> List[Dict[str, Any]]:
    metric_order: List[str] = []
    meta: Dict[str, Dict[str, Any]] = {}
    for _, rec in shots:
        for m in rec.get("metrics", []):
            if m["id"] not in meta:
                metric_order.append(m["id"])
                meta[m["id"]] = {"label": m["label"], "unit": m["unit"], "position": m["position"]}

    # Determine dominant/uniform club class in this view for display bands
    view_clubs = [_shot_club_class(rec) for _, rec in shots if not screened[rec["id"]]["excluded"]]
    unique_clubs = set(view_clubs)
    display_club = next(iter(unique_clubs)) if len(unique_clubs) == 1 else None

    out: List[Dict[str, Any]] = []
    for mid in metric_order:
        try:
            norm = norm_payload(mid, display_club)
        except KeyError:
            continue
        rows: List[Dict[str, Any]] = []
        for shot_no, rec in shots:
            m = next((x for x in rec.get("metrics", []) if x["id"] == mid), None)
            if not m:
                continue
            val = float(m["value"])
            scr = screened[rec["id"]]
            reason = ""
            if scr["excluded"]:
                reason = "tracking"
            elif mid in scr["implausible"]:
                reason = "tracking"
            rows.append({
                "shot": shot_no,
                "swingId": rec["id"],
                "value": round(val, 3),
                "clubClass": _shot_club_class(rec),
                "excluded": bool(reason),
                "reason": reason,
            })

        # Compute club-aware z-scores before outlier rejection (so mixed irons + drivers
        # aren't falsely rejected as outliers just for having different address posture)
        for r in rows:
            z = metric_z(mid, r["value"], r["clubClass"])
            r["z"] = round(z, 2)
            r["score"] = score_from_z(z)
            r["inWindow"] = abs(z) <= TOUR_WINDOW_Z

        # Robust outlier rejection on club-normalized z-scores (Iglewicz & Hoaglin modified z-score)
        kept = [r for r in rows if not r["excluded"]]
        if len(kept) >= 5:
            med = _median([r["z"] for r in kept])
            mad = _median([abs(r["z"] - med) for r in kept])
            if mad > 1e-9:
                for r in kept:
                    if abs(0.6745 * (r["z"] - med) / mad) > OUTLIER_MODIFIED_Z:
                        r["excluded"], r["reason"] = True, "outlier"

        used = [r for r in rows if not r["excluded"]]
        unit = meta[mid]["unit"]
        stat: Dict[str, Any] = {
            "id": mid,
            "view": view,
            "label": meta[mid]["label"],
            "name": kb_entry(mid)["name"],
            "unit": unit,
            "position": meta[mid]["position"],
            "tourLo": norm["lo"],
            "tourHi": norm["hi"],
            "tourMean": norm["mean"],
            "tourSd": norm["sd"],
            "penalize": norm["penalize"],
            "basis": norm["basis"],
            "values": rows,
            "n": len(used),
            "excludedCount": len(rows) - len(used),
        }
        if not used:
            stat.update({"class": "insufficient"})
            out.append(stat)
            continue

        xs = [r["value"] for r in used]
        zs = [r["z"] for r in used]
        n = len(xs)
        mean, sd = _mean(xs), _sd(xs)
        z_mean = _mean(zs)
        z_sd = _sd(zs) if n >= 2 else 0.0
        hits = sum(1 for r in used if r["inWindow"])
        hit_rate = hits / n
        mean_score = _mean([r["score"] for r in used])
        # Use club-normalized z_sd when clubs are mixed so iron+driver spine changes don't inflate spread
        z_spread = z_sd if len(unique_clubs) > 1 else (sd / norm["sd"] if n >= 2 else 0.0)
        ci: Optional[Tuple[float, float]] = None
        ci_z: Optional[Tuple[float, float]] = None
        if n >= 3:
            half = _t95(n - 1) * sd / math.sqrt(n)
            ci = (mean - half, mean + half)
            half_z = _t95(n - 1) * z_sd / math.sqrt(n)
            ci_z = (z_mean - half_z, z_mean + half_z)

        if ci_z and norm["penalize"] == "high":
            systematic = ci_z[0] > TOUR_WINDOW_Z
        elif ci_z:
            systematic = ci_z[0] > TOUR_WINDOW_Z or ci_z[1] < -TOUR_WINDOW_Z
        else:
            systematic = False

        if systematic:
            klass = "systematic"
        elif abs(z_mean) <= 1.0 and hit_rate >= 0.75 and mean_score >= 82:
            klass = "strength"
        elif abs(z_mean) <= TOUR_WINDOW_Z and hit_rate < 0.6:
            klass = "inconsistent"
        elif abs(z_mean) > TOUR_WINDOW_Z:
            klass = "tendency"
        else:
            klass = "solid"

        misses_high = sum(1 for r in used if not r["inWindow"] and r["z"] > 0)
        misses_low = sum(1 for r in used if not r["inWindow"] and r["z"] < 0)
        if klass == "inconsistent":
            direction = "high" if misses_high >= misses_low else "low"
        else:
            direction = "high" if z_mean > 0 else "low"

        stat.update({
            "class": klass,
            "direction": direction,
            "mean": round(mean, 3),
            "sd": round(sd, 3),
            "median": round(_median(xs), 3),
            "min": round(min(xs), 3),
            "max": round(max(xs), 3),
            "ciLow": round(ci[0], 3) if ci else None,
            "ciHigh": round(ci[1], 3) if ci else None,
            "zMean": round(z_mean, 2),
            "zSpread": round(z_spread, 2),
            "hits": hits,
            "hitRate": round(hit_rate, 3),
            "meanScore": round(mean_score, 1),
            "consistency": round(100.0 * math.exp(-(z_spread ** 2) / 2.0), 1) if n >= 3 else None,
            "trendSlopeZ": round(_ols_slope([r["shot"] for r in used], [r["z"] for r in used]), 3),
        })
        out.append(stat)
    return out


# --------------------------------------------------------------------------------------
# Coaching narrative
# --------------------------------------------------------------------------------------

def _strength_item(st: Dict[str, Any]) -> Dict[str, Any]:
    kb = kb_entry(st["id"])
    unit = st["unit"]
    detail = (
        f"{st['hits']}/{st['n']} swings inside the Tour window ({_window_text(st['tourLo'], st['tourHi'], unit)}), "
        f"averaging {_fmt(st['mean'], unit)}"
    )
    if st.get("consistency") is not None and st["zSpread"] <= 0.6:
        detail += " — and very repeatable"
    return {
        "metricId": st["id"],
        "view": st["view"],
        "name": kb["name"],
        "headline": kb["praise"],
        "detail": detail + ".",
        "why": kb["why"],
        "refs": kb["refs"],
        "keepCue": kb[st["direction"]]["cue"] if st.get("direction") in ("high", "low") else "",
        "stats": _compact_stats(st),
    }


def _priority_item(st: Dict[str, Any], rank: int) -> Dict[str, Any]:
    kb = kb_entry(st["id"])
    unit = st["unit"]
    lo, hi = st["tourLo"], st["tourHi"]
    window = _window_text(lo, hi, unit)
    fault = kb[st["direction"]]
    n, hits = st["n"], st["hits"]

    if st["class"] == "systematic":
        diagnosis = (
            f"A consistent pattern, not a one-off: your average was {_fmt(st['mean'], unit)} against a Tour window of {window}, "
            f"with {hits}/{n} swings inside it. The 95% confidence range for your average ({_fmt(st['ciLow'], unit)} to "
            f"{_fmt(st['ciHigh'], unit)}) sits entirely outside the window."
        )
    elif st["class"] == "inconsistent":
        diagnosis = (
            f"Your average ({_fmt(st['mean'], unit)}) is Tour-like, but only {hits}/{n} swings landed inside the {window} window — "
            f"your shot-to-shot spread is {st['zSpread']:.1f}× the spread of the whole Tour. The position is in your swing; it isn't repeating yet."
        )
    else:
        diagnosis = (
            f"Your average of {_fmt(st['mean'], unit)} sits outside the Tour window ({window}); {hits}/{n} swings landed inside it."
        )

    tour_sd = st["tourSd"]
    if st["class"] == "inconsistent":
        target = (
            f"Cut your spread by a third (SD {_fmt(st['sd'], unit)} → {_fmt(st['sd'] * 0.67, unit)}) and land at least "
            f"{max(70, int(round(st['hitRate'] * 100)) + 20)}% of swings in the window."
        )
    else:
        goal = (hi - 0.5 * tour_sd) if st["direction"] == "high" else (lo + 0.5 * tour_sd)
        target = (
            f"Move your average to about {_fmt(goal, unit)} and get at least "
            f"{max(60, int(round(st['hitRate'] * 100)) + 30)}% of swings inside {window}."
        )

    return {
        "rank": rank,
        "metricId": st["id"],
        "view": st["view"],
        "name": kb["name"],
        "kind": st["class"],
        "direction": st["direction"],
        "fault": fault["fault"],
        "diagnosis": diagnosis,
        "why": kb["why"],
        "drill": fault["drill"],
        "cue": fault["cue"],
        "target": target,
        "refs": kb["refs"],
        "stats": _compact_stats(st),
    }


def _compact_stats(st: Dict[str, Any]) -> Dict[str, Any]:
    keys = ("n", "mean", "sd", "ciLow", "ciHigh", "zMean", "zSpread", "hits", "hitRate", "meanScore",
            "tourLo", "tourHi", "unit", "basis", "class")
    return {k: st.get(k) for k in keys}


def _priority_rank_score(st: Dict[str, Any]) -> float:
    kb = kb_entry(st["id"])
    base = (100.0 - st["meanScore"]) * kb["importance"] * (0.5 + (1.0 - st["hitRate"]))
    return base * (1.15 if st["class"] == "systematic" else 1.0)


def build_session_report(session: Dict[str, Any], shots: List[Tuple[int, Dict[str, Any]]]) -> Dict[str, Any]:
    shots = sorted(shots, key=lambda t: t[0])
    screened = _screen_shots(shots)

    by_view: Dict[str, List[Tuple[int, Dict[str, Any]]]] = {}
    for shot_no, rec in shots:
        by_view.setdefault(rec["cameraView"], []).append((shot_no, rec))

    view_blocks = []
    all_stats: List[Dict[str, Any]] = []
    for view in ("DTL", "FO"):
        if view not in by_view:
            continue
        stats = _metric_stats(view, by_view[view], screened)
        all_stats.extend(stats)
        view_blocks.append({"view": view, "count": len(by_view[view]), "metrics": stats})

    included = [(n, r) for n, r in shots if not screened[r["id"]]["excluded"]]
    graded = [s for s in all_stats if s.get("class") not in (None, "insufficient")]

    # ---- Overview ----
    session_score = round(_mean([r["overallScore"] for _, r in included]), 1) if included else 0.0
    consistencies = [s["consistency"] for s in graded if s.get("consistency") is not None]
    consistency = round(_mean(consistencies), 1) if consistencies else None
    total_vals = sum(s["n"] for s in graded)
    window_rate = round(sum(s["hits"] for s in graded) / total_vals, 3) if total_vals else 0.0

    tempos = [r["tempo"]["ratio"] for _, r in included if is_plausible("tempo", r["tempo"]["ratio"])]
    tempo_block = None
    if tempos:
        tempo_block = {
            "mean": round(_mean(tempos), 2),
            "sd": round(_sd(tempos), 2),
            "backswingSec": round(_mean([r["tempo"]["backswingSec"] for _, r in included]), 3),
            "downswingSec": round(_mean([r["tempo"]["downswingSec"] for _, r in included]), 3),
        }

    series = [{"shot": n, "swingId": r["id"], "score": r["overallScore"], "view": r["cameraView"]} for n, r in included]
    trend: Dict[str, Any] = {"label": "n/a", "series": series}
    if len(series) >= 6:
        # Compute trend within each camera view so switching from DTL to FO mid-session
        # never creates a false "Faded" drop from comparing different metric sets!
        view_means: Dict[str, float] = {}
        view_groups: Dict[str, List[Dict[str, Any]]] = {}
        for p in series:
            view_groups.setdefault(p["view"], []).append(p)
        for v, grp in view_groups.items():
            view_means[v] = _mean([p["score"] for p in grp])

        if len(view_groups) == 1:
            third = max(2, len(series) // 3)
            early = _mean([p["score"] for p in series[:third]])
            late = _mean([p["score"] for p in series[-third:]])
            delta = late - early
            slope = _ols_slope([p["shot"] for p in series], [p["score"] for p in series])
        else:
            # Average the within-view early->late delta weighted by shot count in each view
            deltas_w: List[Tuple[float, int]] = []
            slopes_w: List[Tuple[float, int]] = []
            per_view_trend: Dict[str, Dict[str, Any]] = {}
            for v, grp in view_groups.items():
                if len(grp) >= 4:
                    th = max(2, len(grp) // 3)
                    e_v = _mean([p["score"] for p in grp[:th]])
                    l_v = _mean([p["score"] for p in grp[-th:]])
                    d_v = l_v - e_v
                    sl_v = _ols_slope(list(range(len(grp))), [p["score"] for p in grp])
                    deltas_w.append((d_v, len(grp)))
                    slopes_w.append((sl_v, len(grp)))
                    per_view_trend[v] = {"early": round(e_v, 1), "late": round(l_v, 1), "delta": round(d_v, 1)}
            tot_w = sum(w for _, w in deltas_w)
            delta = sum(d * w for d, w in deltas_w) / tot_w if tot_w else 0.0
            slope = sum(s * w for s, w in slopes_w) / tot_w if tot_w else 0.0
            early = session_score - 0.5 * delta
            late = session_score + 0.5 * delta
            trend["perView"] = per_view_trend

        trend.update({
            "early": round(early, 1),
            "late": round(late, 1),
            "delta": round(delta, 1),
            "slopePerShot": round(slope, 2),
            "label": "improved" if delta >= 4 else ("faded" if delta <= -4 else "steady"),
        })

    best = sorted(included, key=lambda t: -t[1]["overallScore"])[:3]
    best_shots = [{
        "shot": n,
        "swingId": r["id"],
        "title": r.get("title"),
        "view": r["cameraView"],
        "score": r["overallScore"],
        "grade": r["overallGrade"],
        "thumbnailUrl": r.get("thumbnailUrl"),
    } for n, r in best]

    # ---- Strengths (positive reinforcement first) ----
    strength_pool = [s for s in graded if s["class"] == "strength" or (s["class"] == "solid" and s["meanScore"] >= 85)]
    strength_pool.sort(key=lambda s: -(s["meanScore"] * kb_entry(s["id"])["importance"] * (0.5 + s["hitRate"])))
    strengths = [_strength_item(s) for s in strength_pool[:3]]
    if not strengths and graded:
        top = max(graded, key=lambda s: s["meanScore"])
        item = _strength_item(top)
        item["headline"] = f"Your closest-to-Tour position this session: {item['name'].lower()}."
        strengths = [item]

    highlights: List[str] = []
    if best_shots:
        b = best_shots[0]
        highlights.append(f"Best swing: shot {b['shot']} scored {round(b['score'])} ({b['grade']}). Pin it as your reference to compare future swings against it.")
    if trend["label"] == "improved":
        highlights.append(f"You got better as the session went on — the last third averaged {trend['late']} vs {trend['early']} early.")
    if tempo_block and len(tempos) >= 3 and tempo_block["sd"] <= 0.25:
        if 2.5 <= tempo_block["mean"] <= 3.5:
            highlights.append(f"Repeatable, Tour-like rhythm: tempo held at {tempo_block['mean']}:1 ± {tempo_block['sd']} across the session.")
        else:
            highlights.append(
                f"Repeatable rhythm: tempo held at {tempo_block['mean']}:1 ± {tempo_block['sd']}. Consistent timing is the hard part — "
                f"nudging it toward 3:1 is the easier change."
            )

    # ---- Priorities ----
    candidates = [s for s in graded if s["class"] in ("systematic", "tendency", "inconsistent") or s["meanScore"] < 78]
    strength_keys = {(x["view"], x["metricId"]) for x in strengths}
    candidates = [s for s in candidates if (s["view"], s["id"]) not in strength_keys]
    candidates.sort(key=_priority_rank_score, reverse=True)
    priorities = [_priority_item(s, i + 1) for i, s in enumerate(candidates[:2])]
    watch = [{
        "metricId": s["id"],
        "view": s["view"],
        "name": kb_entry(s["id"])["name"],
        "fault": kb_entry(s["id"])[s["direction"]]["fault"],
        "note": f"{s['hits']}/{s['n']} in window, average {_fmt(s['mean'], s['unit'])} (Tour {_window_text(s['tourLo'], s['tourHi'], s['unit'])})",
    } for s in candidates[2:4]]

    # ---- Practice plan ----
    plan: List[Dict[str, Any]] = []
    anchor = strengths[0] if strengths else None
    plan.append({
        "title": "Warm-up",
        "balls": 10,
        "detail": (
            f"Half swings that start from your strength — {anchor['name'].lower()}. Remind yourself what a good one feels like."
            if anchor else "Half swings at 50–70% speed, building to full swings."
        ),
        "refs": [],
    })
    if priorities:
        p1 = priorities[0]
        plan.append({
            "title": f"Block A — Learn: {p1['fault'].lower()}",
            "balls": 15,
            "detail": f"One club, one target. {p1['drill']} Check video or feedback on every other swing, not every one.",
            "refs": ["reduced_feedback"],
        })
        plan.append({
            "title": "Block B — Transfer",
            "balls": 15,
            "detail": f"Change club and target every ball while keeping one thought: “{p1['cue']}”",
            "refs": ["random_practice_putting", "wulf_external_focus"],
        })
    if len(priorities) > 1:
        p2 = priorities[1]
        plan.append({
            "title": f"Block C — {p2['fault']}",
            "balls": 10,
            "detail": p2["drill"],
            "refs": [],
        })
    if best_shots:
        plan.append({
            "title": "Finish on a good one",
            "balls": 5,
            "detail": f"Rehearse your best swing (shot {best_shots[0]['shot']}). When you review the session, start with your best swings.",
            "refs": ["good_trial_feedback"],
        })

    # ---- Shot list ----
    stat_lookup = {(s["view"], s["id"]): s for s in all_stats}
    shot_rows = []
    for n, r in shots:
        scr = screened[r["id"]]
        worst = None
        for m in r.get("metrics", []):
            st = stat_lookup.get((r["cameraView"], m["id"]))
            if not st:
                continue
            row = next((v for v in st["values"] if v["swingId"] == r["id"]), None)
            if row and not row["excluded"] and (worst is None or abs(row["z"]) > abs(worst[1])):
                worst = (m["id"], row["z"])
        shot_rows.append({
            "shot": n,
            "swingId": r["id"],
            "title": r.get("title"),
            "view": r["cameraView"],
            "score": r["overallScore"],
            "grade": r["overallGrade"],
            "tempo": r["tempo"]["ratio"],
            "thumbnailUrl": r.get("thumbnailUrl"),
            "excluded": scr["excluded"],
            "excludeReason": scr["reason"],
            "biggestMiss": {"metricId": worst[0], "name": kb_entry(worst[0])["name"], "z": worst[1]} if worst and abs(worst[1]) > TOUR_WINDOW_Z else None,
        })

    # ---- Headline ----
    if included:
        parts = [f"{len(included)} swings analyzed, session score {round(session_score)} ({_letter_grade(session_score)})."]
        if strengths:
            parts.append(f"Strongest: {', '.join(s['name'].lower() for s in strengths[:2])}.")
        if priorities:
            parts.append(f"Biggest opportunity: {priorities[0]['fault'].lower()}.")
        headline = " ".join(parts)
    else:
        headline = "No swings could be analyzed in this session yet."

    # ---- References actually cited ----
    cited: List[str] = []
    for item in strengths + priorities:
        cited.extend(item["refs"])
    for step in plan:
        cited.extend(step["refs"])
    cited.extend(["modified_z", "langdown_variability"])
    seen = set()
    refs = []
    for rid in cited:
        if rid in REFERENCES and rid not in seen:
            seen.add(rid)
            refs.append({"id": rid, **REFERENCES[rid]})

    basis_counts: Dict[str, int] = {}
    for s in graded:
        basis_counts[s["basis"]] = basis_counts.get(s["basis"], 0) + 1

    return {
        "sessionId": session["id"],
        "name": session.get("name"),
        "createdAt": session.get("createdAt"),
        "generatedAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "scoringVersion": SCORING_VERSION,
        "shotCount": len(shots),
        "includedCount": len(included),
        "viewCounts": {v: len(by_view.get(v, [])) for v in ("DTL", "FO")},
        "overview": {
            "headline": headline,
            "score": session_score,
            "grade": _letter_grade(session_score) if included else "–",
            "consistency": consistency,
            "consistencyGrade": _letter_grade(consistency) if consistency is not None else None,
            "tourWindowRate": window_rate,
            "tempo": tempo_block,
            "trend": trend,
            "bestShots": best_shots,
        },
        "highlights": highlights,
        "strengths": strengths,
        "priorities": priorities,
        "watchList": watch,
        "practicePlan": plan,
        "views": view_blocks,
        "shots": shot_rows,
        "method": {
            "normBasis": basis_counts,
            "points": [
                "Each measurement is turned into a z-score against a Tour norm. The published Tour window is treated as the middle 90% of Tour players (±1.645 SD).",
                "Score = 100 · e^(−z²/8). A typical Tour swing averages about 89; the edge of the Tour window scores 71.",
                "Session score is the average of the analyzed swings. Consistency averages 100 · e^(−r²/2) across positions, where r is your swing-to-swing SD divided by the Tour SD.",
                "A pattern is called consistent when the 95% confidence interval of your session average lies entirely outside the Tour window.",
                "Physically impossible readings (tracking failures) and statistical outliers (modified z-score above 3.5) are left out of the averages.",
                "Limits: measurements come from a single 2D camera. Norms marked derived or consensus are estimates, and some swing-to-swing variation is normal — even useful.",
            ],
        },
        "references": refs,
    }
