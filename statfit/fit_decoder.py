import bisect
import datetime
import re
from pathlib import Path
from typing import Any

import fitparse

# We don't write raw per-record (per-second) streams to Sheets — that's
# thousands of rows per activity and Sheets isn't built for it. Session and
# lap summaries already carry the expanded metrics (running dynamics,
# training effect, power, respiration, etc.) that Strava's API doesn't
# expose. Revisit if a specific need for raw streams comes up. Records are
# only read to derive a few summary numbers (see _hr_halves, _mile_splits).

# A gap between HR samples longer than this is treated as a pause rather than
# held at the last reading.
MAX_SAMPLE_GAP_S = 60

METERS_PER_MILE = 1609.34
FEET_PER_METER = 3.28084
# A leftover after the last full mile shorter than this is GPS/stop-button
# noise, not a real partial mile.
MIN_PARTIAL_MI = 0.05
# A run stopped this close below a whole mile (Garmin shows "5.00 mi") ends on
# a full mile rather than a 0.99x partial.
WHOLE_MILE_TOLERANCE_MI = 0.005


def _serialize(value: Any) -> Any:
    if isinstance(value, (datetime.datetime, datetime.date)):
        return value.isoformat()
    if isinstance(value, datetime.timedelta):
        return value.total_seconds()
    if isinstance(value, (list, tuple)):
        if all(v is None for v in value):
            return None
        return ",".join("" if v is None else str(_serialize(v)) for v in value)
    return value


def _message_to_dict(message: fitparse.records.DataMessage) -> dict[str, Any]:
    serialized = ((field, _serialize(value)) for field, value in message.get_values().items())
    return {field: value for field, value in serialized if value is not None}


def _hr_halves(fit_file: fitparse.FitFile) -> tuple[int, int] | None:
    """Time-weighted average HR over the first and second half of the
    activity, split at the midpoint between the first and last HR sample.
    Shows cardiac drift ("HR crept up 15 bpm") on steady efforts."""
    points = []
    for m in fit_file.get_messages("record"):
        values = m.get_values()
        if values.get("timestamp") is not None and values.get("heart_rate") is not None:
            points.append((values["timestamp"], values["heart_rate"]))
    if len(points) < 2:
        return None

    midpoint = points[0][0] + (points[-1][0] - points[0][0]) / 2
    weighted = [0.0, 0.0]
    seconds = [0.0, 0.0]
    for (t, hr), (t_next, _) in zip(points, points[1:]):
        if (t_next - t).total_seconds() > MAX_SAMPLE_GAP_S:
            continue
        for half, (start, end) in enumerate(((t, min(t_next, midpoint)), (max(t, midpoint), t_next))):
            d = (end - start).total_seconds()
            if d > 0:
                weighted[half] += hr * d
                seconds[half] += d
    if not all(seconds):
        return None
    return round(weighted[0] / seconds[0]), round(weighted[1] / seconds[1])


def _interp(xs: list[float], ys: list[float], x: float) -> float:
    """Linear interpolation of y at x over ascending xs, clamped at the ends.
    bisect_left picks the first sample reaching x, so a pause sitting exactly
    on a boundary counts toward the later segment."""
    i = bisect.bisect_left(xs, x)
    if i == 0:
        return ys[0]
    if i == len(xs):
        return ys[-1]
    x0, x1 = xs[i - 1], xs[i]
    if x1 == x0:
        return ys[i]
    return ys[i - 1] + (ys[i] - ys[i - 1]) * (x - x0) / (x1 - x0)


def _mile_splits(fit_file: fitparse.FitFile, indoor: bool, total_distance: float | None) -> list[dict[str, Any]]:
    """Per-mile splits from the record stream: elapsed seconds (pauses
    included), time-weighted HR, and net elevation change in feet, with the
    exact crossing of each mile interpolated between samples. A final partial
    mile is included if at least MIN_PARTIAL_MI long.

    Indoor (treadmill) runs: altitude is ignored — the barometer there
    measures nothing useful — and record distances (the watch's wrist-based
    estimate) are scaled to the session total, which Garmin replaces with the
    treadmill's distance when it's entered at save time."""
    dists: list[float] = []
    secs: list[float] = []
    alt_dists: list[float] = []
    alts: list[float] = []
    hr_points = []
    t0 = None
    for m in fit_file.get_messages("record"):
        values = m.get_values()
        t, d = values.get("timestamp"), values.get("distance")
        if t is None:
            continue
        if t0 is None:
            t0 = t
        s = (t - t0).total_seconds()
        if values.get("heart_rate") is not None:
            hr_points.append((s, values["heart_rate"]))
        # Distance is cumulative; drop samples that would run it backwards.
        if d is None or (dists and d < dists[-1]):
            continue
        dists.append(d)
        secs.append(s)
        alt = values.get("enhanced_altitude", values.get("altitude"))
        if not indoor and alt is not None:
            alt_dists.append(d)
            alts.append(alt)
    if len(dists) < 2 or dists[-1] <= 0:
        return []
    if indoor and total_distance:
        scale = total_distance / dists[-1]
        dists = [d * scale for d in dists]

    total_mi = dists[-1] / METERS_PER_MILE
    if abs(total_mi - round(total_mi)) < WHOLE_MILE_TOLERANCE_MI:
        # _interp clamps, so a last edge just past the final sample ends there.
        total_mi = float(round(total_mi))
    full_miles = int(total_mi)
    edges = [float(k) for k in range(full_miles + 1)]
    if total_mi - full_miles >= MIN_PARTIAL_MI:
        edges.append(total_mi)

    def hr_between(start: float, end: float) -> int | None:
        weighted = seconds = 0.0
        for (s, hr), (s_next, _) in zip(hr_points, hr_points[1:]):
            if s_next - s > MAX_SAMPLE_GAP_S:
                continue
            overlap = min(s_next, end) - max(s, start)
            if overlap > 0:
                weighted += hr * overlap
                seconds += overlap
        return round(weighted / seconds) if seconds else None

    splits = []
    for a, b in zip(edges, edges[1:]):
        start = _interp(dists, secs, a * METERS_PER_MILE) if a else 0.0
        end = _interp(dists, secs, b * METERS_PER_MILE)
        elev_ft = None
        if alts:
            rise = _interp(alt_dists, alts, b * METERS_PER_MILE) - _interp(alt_dists, alts, a * METERS_PER_MILE)
            elev_ft = round(rise * FEET_PER_METER)
        splits.append({
            "distance_mi": b - a,
            "elapsed_s": end - start,
            "hr": hr_between(start, end),
            "elev_ft": elev_ft,
        })
    return splits


LB_PER_KG = 2.2046226
# Invisible characters LiftTrack used to encode ids in step notes.
_INVISIBLE = dict.fromkeys(range(0x200B, 0x2070))


def step_exercise(notes: str) -> str:
    """Exercise name from the notes of a step Garmin has no exercise for:
    "[<name>] <text>", or LiftTrack's "<name> Notes: <text>" or "<name>"."""
    notes = notes.translate(_INVISIBLE)
    return bracketed_exercise(notes) or notes.split("Notes:")[0].strip()


def bracketed_exercise(notes: str) -> str:
    """The real name StatFit puts first in the note when the step's Garmin
    exercise is only a stand-in (see workouts.build_workout)."""
    match = re.match(r"\s*\[([^\]]+)\]", notes)
    return match.group(1).strip() if match else ""


def _strength_sets(fit_file: fitparse.FitFile) -> list[dict[str, Any]]:
    """Completed sets, with the plan's reps/weight when a workout was followed.
    Watch weights are in 1/16 kg, so pounds are rounded to the nearest 0.5."""
    def values(kind: str) -> list[dict[str, Any]]:
        return [m.get_values() for m in fit_file.get_messages(kind)]

    def pounds(kg: float | None) -> float | None:
        return None if kg is None else round(kg * LB_PER_KG * 2) / 2

    titles = {(t.get("exercise_category"), t.get("exercise_name")): t.get("wkt_step_name")
              for t in values("exercise_title")}
    steps = {s.get("message_index"): s for s in values("workout_step")}
    workout = next((w.get("wkt_name") for w in values("workout")), None)

    sets: list[dict[str, Any]] = []
    count: dict[str, int] = {}
    for s in values("set"):
        if s.get("set_type") == "rest":
            if sets:
                sets[-1]["rest_after_s"] = round(s.get("duration") or 0)
            continue
        step = steps.get(s.get("wkt_step_index")) or {}
        name = titles.get((step.get("exercise_category"), step.get("exercise_name")))
        real_name = bracketed_exercise(step.get("notes") or "")
        if real_name:
            name = real_name
        elif not name or step.get("exercise_category") is None:
            name = step_exercise(step.get("notes") or "")
        if not step and not s.get("repetitions"):
            continue  # stub recorded between the last set and pressing stop
        if not name:  # no plan: the watch's own best guess at the movement
            category = next((c for c in s.get("category") or () if isinstance(c, str)), None)
            name = f"{category.replace('_', ' ').title()} (watch guess)" if category else "Unknown"
        count[name] = count.get(name, 0) + 1
        sets.append({
            "workout": workout, "exercise": name, "set": count[name],
            "reps": s.get("repetitions"), "weight_lb": pounds(s.get("weight")),
            "duration_s": round(s.get("duration") or 0), "rest_after_s": None,
            "planned_reps": step.get("duration_reps"), "planned_seconds": step.get("duration_time"),
            "planned_weight_lb": pounds(step.get("exercise_weight")),
        })
    return sets


def decode_fit(fit_path: Path) -> dict[str, Any]:
    """Decode a FIT file into an activity-level session summary plus a list
    of lap summaries. Field sets vary by device/activity type — we return
    whatever fields the file actually contains rather than a fixed schema."""
    fit_file = fitparse.FitFile(str(fit_path))
    fit_file.parse()

    sessions = [_message_to_dict(m) for m in fit_file.get_messages("session")]
    laps = [_message_to_dict(m) for m in fit_file.get_messages("lap")]

    if not sessions:
        raise ValueError(f"No session message found in {fit_path}")

    session = sessions[0]
    halves = _hr_halves(fit_file)
    if halves:
        session["hr_first_half"], session["hr_second_half"] = halves
    for lap_index, lap in enumerate(laps, start=1):
        lap["lap_index"] = lap_index

    splits = []
    if session.get("sport") == "running":
        splits = _mile_splits(fit_file, indoor=session.get("sub_sport") == "treadmill",
                              total_distance=session.get("total_distance"))

    sets = _strength_sets(fit_file) if session.get("sub_sport") == "strength_training" else []

    return {"session": session, "laps": laps, "splits": splits, "sets": sets}
