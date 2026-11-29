"""
Coaching knowledge base for session reports.

For each graded metric:
  name        short display name
  importance  weight used when ranking session priorities (ball-striking impact)
  why         why the position matters (backed by REFERENCES ids in `refs`)
  praise      positive reinforcement when the position is a session strength
  high / low  the fault when the session sits above / below the Tour window:
              fault (name), drill, cue (external focus — club, ball, target or environment)
Cues are written as external focus where possible (Wulf & Su 2007).
"""

from __future__ import annotations

from typing import Any, Dict

KB: Dict[str, Dict[str, Any]] = {
    # ---------------- Down-the-line ----------------
    "spine_address": {
        "name": "Setup posture",
        "importance": 0.9,
        "refs": ["sportsbox_tour"],
        "why": "Forward bend at address sets the plane your shoulders turn on. Tour players keep roughly the same chest bend from setup to impact, so a good setup carries through the swing.",
        "praise": "Athletic, Tour-like hip hinge — your shoulders start on plane before the club moves.",
        "low": {
            "fault": "Upright setup",
            "drill": "Hip-hinge with a shaft: hold a club along your spine (head, upper back and tailbone touching). Hinge from the hips until your arms hang straight under your shoulders, then take your grip.",
            "cue": "Push your back pockets toward a wall behind you until the shaft on your back tilts out over the ball.",
        },
        "high": {
            "fault": "Over-bent setup",
            "drill": "Same shaft-on-back hinge, but stop as soon as your arms hang freely — keep the shaft touching your head and tailbone.",
            "cue": "Let the butt of the club point at your belt buckle, not your thighs.",
        },
    },
    "knee_flex": {
        "name": "Knee flex",
        "importance": 0.6,
        "refs": [],
        "why": "Soft, athletic knees let you push against the ground and rotate without swaying.",
        "praise": "Soft, athletic knees — ready to use the ground.",
        "low": {
            "fault": "Straight-legged setup",
            "drill": "Ready-position check: bounce lightly on the balls of your feet, then settle with your knees over your shoelaces before every shot.",
            "cue": "Feel the ground under the balls of your feet, like waiting to return a serve.",
        },
        "high": {
            "fault": "Squatting setup",
            "drill": "Stand tall, then flex just until your knees cover your shoelaces — no further.",
            "cue": "Keep your kneecaps over your shoelaces, not past your toes.",
        },
    },
    "plane_transition": {
        "name": "Transition shallowing",
        "importance": 1.15,
        "refs": ["golftec_swingtru"],
        "why": "The downswing should drop onto or slightly under the backswing path. Steepening in transition (over the top) is the classic out-to-in slice pattern; dropping far under can produce blocks and hooks.",
        "praise": "Your downswing shallows onto plane — one of the moves that separates good ball-strikers.",
        "high": {
            "fault": "Steep transition (over the top)",
            "drill": "Headcover gate: set a headcover just outside and behind the ball. Hit half swings that miss it, then build to full swings.",
            "cue": "Start the clubhead down inside the headcover, then swing it out past the ball.",
        },
        "low": {
            "fault": "Dropping under plane",
            "drill": "Pump drill: stop halfway down with the shaft parallel to your toe line, pump twice, then swing through — keep the shaft from falling behind your hands.",
            "cue": "Point the butt of the club at the ball halfway down.",
        },
    },
    "delivery_plane": {
        "name": "Delivery plane (P6)",
        "importance": 1.0,
        "refs": [],
        "why": "At delivery the shaft should sit inside the wedge between your address shaft plane and shoulder plane — that gives a neutral path into the ball.",
        "praise": "Club delivered inside the plane wedge — a neutral path from the inside.",
        "high": {
            "fault": "Delivery above plane",
            "drill": "Plane stick: push an alignment stick into the ground behind the ball along your address shaft angle. Rehearse delivery with the shaft under the stick, then hit half shots.",
            "cue": "Swing the clubhead under the stick on the way down.",
        },
        "low": {
            "fault": "Delivery below plane",
            "drill": "Same plane stick, but rehearse keeping the shaft on or just above it at delivery.",
            "cue": "Keep the clubhead in front of your hands at delivery.",
        },
    },
    "tush_line": {
        "name": "Tush line (early extension)",
        "importance": 1.3,
        "refs": ["tpi_early_extension", "tpi_screen_faults"],
        "why": "When the pelvis moves toward the ball the arms lose room, forcing a timing flip with the hands. TPI finds about two-thirds of golfers early extend, while 99% of the Tour players it tested do not.",
        "praise": "You hold your tush line through impact — something only about a third of golfers manage.",
        "high": {
            "fault": "Early extension",
            "drill": "Chair drill: set a chair or golf bag lightly against your glutes at address. Make swings where your lead glute stays in contact through impact. If this won't stick, try TPI's pelvic-tilt and deep-squat screens — mobility limits are a common cause.",
            "cue": "Keep your back pockets on the chair through the strike.",
        },
        "low": {
            "fault": "Pelvis backing away from the ball",
            "drill": "Chair drill with light contact only — keep touching the chair without pushing into it.",
            "cue": "Brush the chair, don't lean on it.",
        },
    },
    "posture_retention": {
        "name": "Posture retention",
        "importance": 1.2,
        "refs": ["sportsbox_tour", "tpi_screen_faults"],
        "why": "Keeping your forward bend from setup to impact keeps the bottom of the swing in the same place. Tour players arrive at impact with about the same chest bend they set up with.",
        "praise": "You keep your posture through the ball — the foundation of consistent contact.",
        "low": {
            "fault": "Standing up through impact",
            "drill": "Chest-down half shots: hit 30-yard shots and freeze just after impact with your chest still facing the ground in front of the ball.",
            "cue": "Keep your shirt logo covering the ball until it's gone.",
        },
        "high": {
            "fault": "Dipping into impact",
            "drill": "Tee-brush drill: set a tee in the ground just ahead of the ball and brush it out with half swings, without hitting the turf behind it.",
            "cue": "Brush the tee in front of the ball, not the ground behind it.",
        },
    },
    "head_box": {
        "name": "Head height",
        "importance": 0.9,
        "refs": [],
        "why": "A steady head height from setup to impact keeps the bottom of the arc predictable.",
        "praise": "Quiet, level head through impact.",
        "high": {
            "fault": "Head dipping",
            "drill": "Shadow drill: with the sun behind you, keep the shadow of your head on a ball marker through impact.",
            "cue": "Keep your cap's shadow on the marker.",
        },
        "low": {
            "fault": "Head lifting",
            "drill": "Shadow drill: keep the shadow of your head on a ball marker until after the strike.",
            "cue": "Keep your cap's shadow on the marker until the ball is gone.",
        },
    },
    "tempo": {
        "name": "Tempo",
        "importance": 1.0,
        "refs": ["tour_tempo", "grober_tempo"],
        "why": "Tour players cluster around a 3:1 backswing:downswing ratio (e.g. 21 frames back / 7 down). A repeatable ratio gives your body the same timing to sequence every swing.",
        "praise": "Tour-like 3:1 rhythm — the timing backbone of a repeatable swing.",
        "low": {
            "fault": "Quick backswing",
            "drill": "Tempo tones: use a 3-beat metronome or Tour Tempo audio at 21/7 — club back on beats one and two, strike on three. Start at 27/9 if 21/7 feels rushed.",
            "cue": "Let the club finish going back before the strike tone.",
        },
        "high": {
            "fault": "Slow backswing / decelerating downswing",
            "drill": "Tempo tones at 18/6 or 21/7: let the backswing flow faster and swing through to a full finish on the strike tone.",
            "cue": "Swing to your finish and hold it for three seconds.",
        },
    },
    "finish_balance": {
        "name": "Finish balance",
        "importance": 0.6,
        "refs": [],
        "why": "A tall, balanced finish shows that pressure reached your lead side and your body rotated fully.",
        "praise": "Tall, stacked, balanced finishes.",
        "high": {
            "fault": "Unbalanced finish",
            "drill": "Hold-the-finish: on every ball, hold your finish for a 3-count with the trail toe down and belt buckle facing the target.",
            "cue": "Point your belt buckle at the target and hold it.",
        },
        "low": {
            "fault": "Unbalanced finish",
            "drill": "Hold-the-finish for a 3-count on every ball.",
            "cue": "Point your belt buckle at the target and hold it.",
        },
    },
    # ---------------- Face-on ----------------
    "secondary_tilt": {
        "name": "Setup tilt",
        "importance": 0.8,
        "refs": ["sportsbox_tour"],
        "why": "Because the trail hand sits lower on the grip, Tour players set the upper body slightly away from the target at address. That puts the head behind the ball for impact.",
        "praise": "Neat setup tilt — your head starts behind the ball.",
        "low": {
            "fault": "Upper body ahead of the ball at address",
            "drill": "Setup checkpoint: from a balanced stance, bump your hips about an inch toward the target and let your trail shoulder drop until the trail hand reaches the grip.",
            "cue": "Let your sternum sit just behind the ball.",
        },
        "high": {
            "fault": "Too much tilt away at address",
            "drill": "Setup checkpoint: with irons, center your sternum over the middle of your stance before you tilt.",
            "cue": "Sternum over the back edge of the ball.",
        },
    },
    "stance_width": {
        "name": "Stance width",
        "importance": 0.5,
        "refs": [],
        "why": "A stance a little wider than your shoulders gives a stable base to turn on without restricting hip rotation.",
        "praise": "Stable, athletic stance width.",
        "low": {
            "fault": "Narrow stance",
            "drill": "Place an alignment stick across your toes and check that your insteps sit about shoulder-width for mid irons, slightly wider for driver.",
            "cue": "Feet just outside your shoulders.",
        },
        "high": {
            "fault": "Wide stance",
            "drill": "Alignment-stick check: bring your insteps in to about shoulder width for mid irons.",
            "cue": "Feet just outside your shoulders — no wider.",
        },
    },
    "hip_sway": {
        "name": "Backswing hip sway",
        "importance": 1.1,
        "refs": ["sportsbox_tour", "golftec_swingtru"],
        "why": "Tour pelvises slide less than about 2 inches away from the target in the backswing; high handicappers often sway several inches, which moves the low point and makes timing harder.",
        "praise": "Centered, rotational backswing — no lateral sway.",
        "high": {
            "fault": "Backswing sway",
            "drill": "Stick drill: push an alignment stick into the ground just outside your trail hip. Turn back without bumping it.",
            "cue": "Turn your trail pocket behind you without touching the stick.",
        },
        "low": {
            "fault": "Reverse pivot",
            "drill": "Stick drill on the lead side: keep your lead hip off the stick going back and let pressure load into your trail heel.",
            "cue": "Feel your trail heel press into the ground at the top.",
        },
    },
    "lead_arm_top": {
        "name": "Width at the top",
        "importance": 0.8,
        "refs": [],
        "why": "Width at the top keeps your swing arc long, which stores leverage for speed. A collapsing arc shortens the lever.",
        "praise": "Wide arc at the top — a long lever for speed.",
        "low": {
            "fault": "Narrow arc at the top",
            "drill": "Trail-palm push: from takeaway to the top, feel your trail palm push the grip away from your trail shoulder. Stop when your shoulders stop turning.",
            "cue": "Push the grip away from your trail ear.",
        },
        "high": {
            "fault": "Over-extended arms at the top",
            "drill": "Let the trail elbow fold naturally to about 90° at the top — rehearse in a mirror.",
            "cue": "Let the clubhead point at the sky at the top, not behind you.",
        },
    },
    "wrist_lag": {
        "name": "Delivery lag",
        "importance": 1.15,
        "refs": ["trackman_attack"],
        "why": "Holding your wrist hinge into delivery lets the club release late with the hands ahead — the descending strike every Tour player has with irons.",
        "praise": "Lag stored into delivery — the source of effortless speed.",
        "high": {
            "fault": "Early release (casting)",
            "drill": "Pump-and-hold: swing down to lead-arm parallel and check that the shaft still points up at the sky. Hit half shots from that feel.",
            "cue": "Keep the butt of the club pointing at the ball until your hands pass your trail thigh.",
        },
        "low": {
            "fault": "Holding lag too long",
            "drill": "Upside-down swish: swing a club holding the head end and make the loudest swoosh at or just after the ball.",
            "cue": "Make the swoosh happen past the ball.",
        },
    },
    "weight_shift": {
        "name": "Pressure to lead side",
        "importance": 1.3,
        "refs": ["golftec_swingtru", "sportsbox_tour", "ball_best_cop"],
        "why": "By impact, Tour players' pelvises have moved toward the target (about 1.5–5 inches), which puts the low point in front of the ball. Skilled players use different pressure styles, so this judges where your pelvis ends up, not one 'correct' pattern.",
        "praise": "Your pelvis gets onto the lead side by impact — the Tour pattern for ball-first contact.",
        "low": {
            "fault": "Hanging back",
            "drill": "Step-through drill: hit shots and let your trail foot step toward the target as you swing through.",
            "cue": "Strike the ball, then walk after it.",
        },
        "high": {
            "fault": "Sliding past the ball",
            "drill": "Lead-hip post: set an alignment stick upright just outside your lead hip. Turn through without bumping past it.",
            "cue": "Turn your lead pocket behind you at impact.",
        },
    },
    "shaft_lean": {
        "name": "Shaft lean at impact",
        "importance": 1.2,
        "refs": ["trackman_attack"],
        "why": "Tour players hit down on every iron, which needs the hands ahead of the clubhead at impact. Flipping adds loft and moves the low point behind the ball.",
        "praise": "Hands ahead at impact — compressing the ball like a Tour player.",
        "low": {
            "fault": "Flipping at impact",
            "drill": "Towel drill: lay a towel about 4 inches behind the ball and strike without touching it.",
            "cue": "Brush the turf in front of the ball.",
        },
        "high": {
            "fault": "Too much shaft lean",
            "drill": "Hit three-quarter shots letting the clubhead catch up and pass your hands just after the ball.",
            "cue": "Let the clubhead pass your hands after the strike.",
        },
    },
    "head_stability_fo": {
        "name": "Head stability",
        "importance": 0.8,
        "refs": [],
        "why": "A head that drifts sideways in the backswing moves the low point; a centered head anchors strike depth.",
        "praise": "Head stays centered — it anchors your strike.",
        "high": {
            "fault": "Head drift in the backswing",
            "drill": "Mirror line: put a strip of tape on a mirror through your trail eye at address and keep it there to the top.",
            "cue": "Keep your trail eye on the tape line.",
        },
        "low": {
            "fault": "Head drift in the backswing",
            "drill": "Mirror line: keep your trail eye on a tape line from address to the top.",
            "cue": "Keep your trail eye on the tape line.",
        },
    },
}


def kb_entry(metric_id: str) -> Dict[str, Any]:
    return KB.get(metric_id, {
        "name": metric_id.replace("_", " ").title(),
        "importance": 1.0,
        "refs": [],
        "why": "",
        "praise": "This position matches the Tour standard.",
        "high": {"fault": "Above the Tour window", "drill": "", "cue": ""},
        "low": {"fault": "Below the Tour window", "drill": "", "cue": ""},
    })
