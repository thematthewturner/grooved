"""
Tour norms and the objective z-score scoring model.

Every graded metric is compared against a Tour norm expressed as a mean and a standard
deviation. The published "Tour window" (lo..hi) for a metric is treated as the central 90%
of Tour players, so mean = (lo + hi) / 2 and sd = (hi - lo) / 2 / 1.645.

    z     = (value - mean) / sd            (one-sided metrics only penalize one direction)
    score = 100 * exp(-z^2 / (2 * k^2))    with k = SCORE_BANDWIDTH_SD = 2

With k = 2 the expected score of a Tour player drawn from the norm is 100 / sqrt(1.25) ~ 89,
|z| = 1 scores 88, the edge of the Tour window (|z| = 1.645) scores 71 and |z| = 2 scores 61.
"""

from __future__ import annotations

import math
import re
from typing import Any, Dict, Optional, Tuple

SCORE_BANDWIDTH_SD = 2.0
TOUR_WINDOW_Z = 1.645  # published Tour window = central 90% of the Tour population
SCORING_VERSION = 3

# Evidence library used by the norms, the coaching knowledge base and the session report.
REFERENCES: Dict[str, Dict[str, str]] = {
    "tpi_early_extension": {
        "label": "Titleist Performance Institute — Early Extension",
        "finding": "TPI reports that 67% of the 90,000+ golfers it has screened early extend, while 99% of the 100+ PGA, European and LPGA Tour players it tested do not.",
        "url": "https://www.mytpi.com/articles/swing/early-extension-swing-characteristic",
    },
    "tpi_screen_faults": {
        "label": "TPI Level 1 movement screens vs golf swing faults (PubMed)",
        "finding": "Golfers who failed specific balance and squat screens were 2–3× more likely to show early extension, loss of posture or slide.",
        "url": "https://pubmed.ncbi.nlm.nih.gov/24476744/",
    },
    "tour_tempo": {
        "label": "Novosel — Tour Tempo (3:1 backswing:downswing)",
        "finding": "Tour players cluster around a 3:1 backswing-to-downswing time ratio (e.g. 21 frames back / 7 down at 30 fps), regardless of overall swing speed.",
        "url": "https://www.mytpi.com/articles/biomechanics/measuring-the-timing-of-the-golf-swing-from-video",
    },
    "grober_tempo": {
        "label": "Grober (Yale) — swing tempo research",
        "finding": "Club-sensor research describes skilled players' swings as running on a consistent internal 'clock' — the rhythm repeats from swing to swing.",
        "url": "https://www.golfdigest.com/story/yale-professor-robert-grober-golf-swing-tempo-lecture",
    },
    "golftec_swingtru": {
        "label": "GOLFTEC SwingTRU Motion Study (13,440 swings)",
        "finding": "Hip sway, hip turn and shoulder tilt at the top and at impact separated Tour players from high handicappers; pros' hips move ~1.5\" toward the target by impact while 30-handicappers' move ~0.5\" away.",
        "url": "https://golf.com/instruction/sponsored-golftec-swingtru-motion-study-hip-sway-through-impact/",
    },
    "sportsbox_tour": {
        "label": "Sportsbox AI Tour data (Golf Digest)",
        "finding": "Tour pelvises sway less than ~2\" away from the target in the backswing, then move up to ~5\" toward the target by impact; chest forward bend is ~30° at both setup and impact.",
        "url": "https://www.golfdigest.com/story/useful-golf-swingfacts-sportsbox-ai-graph",
    },
    "ball_best_cop": {
        "label": "Ball & Best (2007) — centre-of-pressure styles",
        "finding": "Force-plate analysis of 40 golfers found two distinct weight-transfer styles (Front Foot, n=28; Reverse, n=12) — weight shift varies even among skilled players.",
        "url": "https://ojs.ub.uni-konstanz.de/cpa/article/view/663",
    },
    "trackman_attack": {
        "label": "TrackMan — attack angle Tour averages",
        "finding": "Tour players strike every iron with a descending (negative) attack angle, which requires the hands to lead the clubhead at impact.",
        "url": "https://www.trackman.com/blog/attack-angle",
    },
    "langdown_variability": {
        "label": "Langdown, Bridge & Li (2012) — movement variability in the golf swing",
        "finding": "Some swing-to-swing variability is functional; skilled golfers mainly differ by lower variability in key alignments (e.g. stance vs shoulders at address).",
        "url": "https://oro.open.ac.uk/47025",
    },
    "wulf_external_focus": {
        "label": "Wulf & Su (2007) — external focus in golf",
        "finding": "Focusing on the club's motion (external) rather than the arms (internal) improved pitch-shot accuracy in both beginners and experts.",
        "url": "https://pubmed.ncbi.nlm.nih.gov/17941543/",
    },
    "perkins_skill_focus": {
        "label": "Perkins-Ceccato et al. (2003) — focus depends on skill",
        "finding": "Highly skilled golfers did best with external cues; low-skill golfers sometimes benefited from internal (body) cues early in learning.",
        "url": "https://pubmed.ncbi.nlm.nih.gov/12875310/",
    },
    "good_trial_feedback": {
        "label": "Chiviacowsky & Wulf (2007) — feedback after good trials",
        "finding": "Learners who received feedback after their best attempts retained the skill better than learners given feedback after their worst attempts.",
        "url": "https://informahealthcare.com/doi/abs/10.1080/02701367.2007.10599402",
    },
    "reduced_feedback": {
        "label": "Winstein & Schmidt (1990) — reduced feedback frequency",
        "finding": "Feedback on ~50% of practice attempts produced better retention than feedback on every attempt.",
        "url": "https://doi.org/10.1037/0278-7393.16.4.677",
    },
    "random_practice_putting": {
        "label": "Fazeli et al. (2017) — random vs blocked practice in golf",
        "finding": "Random practice looked worse during practice but produced more accurate retention and better mental representations than blocked practice.",
        "url": "https://pubmed.ncbi.nlm.nih.gov/28449601/",
    },
    "modified_z": {
        "label": "Iglewicz & Hoaglin — modified z-score outliers (NIST handbook)",
        "finding": "Values with a median/MAD-based modified z-score above 3.5 are flagged as potential outliers.",
        "url": "https://itl.nist.gov/div898/handbook/eda/section3/eda35h.htm",
    },
}

# Tour norms per metric id.
#   lo/hi      : published Tour window (central 90%)
#   penalize   : "both" | "high" (only values above the mean lose points)
#   plausible  : physical bounds; values outside are treated as tracking failures
#   basis      : "published" (direct Tour data), "derived" (inferred from published data),
#                "consensus" (instruction consensus, no direct Tour dataset)
NORMS: Dict[str, Dict[str, Any]] = {
    # ---------- Down-the-line ----------
    "spine_address": {"lo": 32.0, "hi": 44.0, "penalize": "both", "plausible": (10.0, 70.0), "basis": "derived", "refs": ["sportsbox_tour"]},
    "knee_flex": {"lo": 18.0, "hi": 32.0, "penalize": "both", "plausible": (8.0, 60.0), "basis": "consensus", "refs": []},
    "plane_transition": {"lo": -6.5, "hi": 2.5, "penalize": "both", "plausible": (-30.0, 30.0), "basis": "consensus", "refs": ["golftec_swingtru"]},
    "delivery_plane": {"lo": -4.0, "hi": 9.0, "penalize": "both", "plausible": (-35.0, 35.0), "basis": "consensus", "refs": []},
    "tush_line": {"lo": -3.5, "hi": 4.5, "penalize": "both", "plausible": (-40.0, 40.0), "basis": "derived", "refs": ["tpi_early_extension", "tpi_screen_faults"]},
    "posture_retention": {"lo": -4.5, "hi": 4.5, "penalize": "both", "plausible": (-30.0, 30.0), "basis": "derived", "refs": ["sportsbox_tour", "tpi_screen_faults"]},
    "head_box": {"lo": -4.0, "hi": 7.0, "penalize": "both", "plausible": (-40.0, 40.0), "basis": "consensus", "refs": []},
    "tempo": {"lo": 2.5, "hi": 3.5, "penalize": "both", "plausible": (1.2, 6.0), "basis": "published", "refs": ["tour_tempo", "grober_tempo"]},
    "finish_balance": {"lo": 0.0, "hi": 15.0, "penalize": "high", "plausible": (0.0, 60.0), "basis": "consensus", "refs": []},
    # ---------- Face-on ----------
    "secondary_tilt": {"lo": 2.0, "hi": 11.0, "penalize": "both", "plausible": (-25.0, 30.0), "basis": "derived", "refs": ["sportsbox_tour"]},
    "stance_width": {"lo": 0.98, "hi": 1.38, "penalize": "both", "plausible": (0.5, 2.6), "basis": "consensus", "refs": []},
    "hip_sway": {"lo": -8.0, "hi": 6.0, "penalize": "both", "plausible": (-45.0, 45.0), "basis": "derived", "refs": ["sportsbox_tour", "golftec_swingtru"]},
    "lead_arm_top": {"lo": 52.0, "hi": 95.0, "penalize": "both", "plausible": (20.0, 140.0), "basis": "consensus", "refs": []},
    "wrist_lag": {"lo": 65.0, "hi": 108.0, "penalize": "both", "plausible": (15.0, 178.0), "basis": "consensus", "refs": []},
    "weight_shift": {"lo": 8.0, "hi": 30.0, "penalize": "both", "plausible": (-40.0, 60.0), "basis": "derived", "refs": ["golftec_swingtru", "sportsbox_tour", "ball_best_cop"]},
    "shaft_lean": {"lo": 2.0, "hi": 13.0, "penalize": "both", "plausible": (-30.0, 35.0), "basis": "derived", "refs": ["trackman_attack"]},
    "head_stability_fo": {"lo": 0.0, "hi": 9.0, "penalize": "high", "plausible": (0.0, 60.0), "basis": "consensus", "refs": []},
}


# Club-class norm adjustments where Tour biomechanics genuinely differ from mid-irons
# (drivers have taller setup posture, wider stance, slightly more axis tilt away, and neutral/slight-up shaft lean).
CLUB_NORM_OVERRIDES: Dict[str, Dict[str, Dict[str, float]]] = {
    "driver": {
        "spine_address": {"lo": 24.0, "hi": 36.0},
        "stance_width": {"lo": 1.08, "hi": 1.52},
        "secondary_tilt": {"lo": 3.0, "hi": 14.0},
        "shaft_lean": {"lo": -4.0, "hi": 6.0},
    },
    "wood": {
        "spine_address": {"lo": 26.0, "hi": 38.0},
        "stance_width": {"lo": 1.02, "hi": 1.46},
        "secondary_tilt": {"lo": 2.0, "hi": 13.0},
        "shaft_lean": {"lo": -1.0, "hi": 8.0},
    },
}


def infer_club_from_text(text: Optional[str]) -> Tuple[str, str]:
    """
    Infers (club_class, club_label) from an OnForm filename or explicit club label.
    club_class is one of: 'driver', 'wood', 'iron'.
    """
    raw = (text or "").strip()
    if not raw:
        return "iron", ""
    # Replace underscores, hyphens, and dots with spaces so OnForm filenames like
    # "..._5 Wood_Auto-Detect.mp4" and "..._Driver_Auto-Detect.mp4" match word boundaries cleanly.
    low = re.sub(r"[_\-.]+", " ", raw.lower())
    if re.search(r"\bdriver\b|\b1\s*wood\b|\b1w\b", low):
        return "driver", "Driver"
    m_wood = re.search(r"\b([2-9])\s*(wood|w)\b", low)
    if m_wood:
        return "wood", f"{m_wood.group(1)} Wood"
    if re.search(r"\b(fairway|wood|hybrid|rescue)\b", low):
        return "wood", "Fairway / Hybrid"
    m_wedge = re.search(r"\b(pitching|gap|sand|lob)\s*wedge\b", low)
    if m_wedge:
        return "iron", f"{m_wedge.group(1).title()} Wedge"
    if re.search(r"\b(wedge|pw|gw|sw|lw)\b", low):
        return "iron", "Wedge"
    m_iron = re.search(r"\b([1-9])\s*iron\b", low)
    if m_iron:
        return "iron", f"{m_iron.group(1)} Iron"
    if re.search(r"\biron\b", low):
        return "iron", "Iron"
    return "iron", ""


def _norm_for(metric_id: str, club_class: Optional[str] = None) -> Dict[str, Any]:
    base = NORMS[metric_id]
    if club_class and club_class in CLUB_NORM_OVERRIDES and metric_id in CLUB_NORM_OVERRIDES[club_class]:
        return {**base, **CLUB_NORM_OVERRIDES[club_class][metric_id]}
    return base


def mean_sd_from_band(lo: float, hi: float) -> Tuple[float, float]:
    mean = 0.5 * (lo + hi)
    sd = max(1e-6, 0.5 * (hi - lo) / TOUR_WINDOW_Z)
    return mean, sd


def norm_mean_sd(metric_id: str, club_class: Optional[str] = None) -> Tuple[float, float]:
    n = _norm_for(metric_id, club_class)
    return mean_sd_from_band(n["lo"], n["hi"])


def z_from_band(value: float, lo: float, hi: float, penalize: str = "both") -> float:
    mean, sd = mean_sd_from_band(lo, hi)
    z = (value - mean) / sd
    if penalize == "high":
        z = max(0.0, z)
    elif penalize == "low":
        z = min(0.0, z)
    return z


def metric_z(metric_id: str, value: float, club_class: Optional[str] = None) -> float:
    n = _norm_for(metric_id, club_class)
    return z_from_band(value, n["lo"], n["hi"], n.get("penalize", "both"))


def score_from_z(z: float) -> float:
    return round(100.0 * math.exp(-(z * z) / (2.0 * SCORE_BANDWIDTH_SD * SCORE_BANDWIDTH_SD)), 1)


def metric_score(metric_id: str, value: float, club_class: Optional[str] = None) -> float:
    return score_from_z(metric_z(metric_id, value, club_class))


def band_score(value: float, lo: float, hi: float) -> float:
    """Objective score for sub-measures that only have a band (no named Tour norm)."""
    return score_from_z(z_from_band(value, lo, hi))


def is_plausible(metric_id: str, value: Optional[float]) -> bool:
    if value is None or not isinstance(value, (int, float)) or math.isnan(value):
        return False
    bounds = NORMS.get(metric_id, {}).get("plausible")
    if not bounds:
        return True
    return bounds[0] <= value <= bounds[1]


def norm_payload(metric_id: str, club_class: Optional[str] = None) -> Dict[str, Any]:
    n = _norm_for(metric_id, club_class)
    mean, sd = mean_sd_from_band(n["lo"], n["hi"])
    return {
        "lo": n["lo"],
        "hi": n["hi"],
        "mean": round(mean, 3),
        "sd": round(sd, 3),
        "penalize": n.get("penalize", "both"),
        "basis": n["basis"],
        "refs": list(n.get("refs", [])),
    }
