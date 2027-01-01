"""Strength workouts: the "Workouts" tab (written by Claude or by hand) is
turned into Garmin Connect workouts, scheduled on their date so they sync to
the watch. The completed sets come back through fit_decoder into "Sets".

One Garmin workout is kept per workout name and updated in place with the next
upcoming date's rows. StatFit recognizes its own workouts by the MARKER in
their description and never touches any others."""
import datetime
import hashlib
import json
import re
from typing import Any, Optional

import gspread

from statfit import config, garmin_catalog, sheets_writer
from statfit.daily import _rows_as_dicts

TAB = "Workouts"
HEADERS = ["date", "workout", "order", "exercise", "sets", "reps", "seconds",
           "weight_lb", "rest_sec", "notes", "status"]
MARKER = "Managed by StatFit"
MARKER_RE = re.compile(re.escape(MARKER) + r" \[(\w+)\]")
MAX_NOTES = 200

SPORT = {"sportTypeId": 5, "sportTypeKey": "strength_training", "displayOrder": 3}
POUND = {"unitId": 9, "unitKey": "pound", "factor": 453.59237}
NO_TARGET = {"workoutTargetTypeId": 1, "workoutTargetTypeKey": "no.target", "displayOrder": 1}


def _number(value: str, label: str, low: float, high: float, whole: bool = True) -> Optional[float]:
    value = str(value).strip()
    if not value:
        return None
    try:
        number = float(value)
    except ValueError:
        raise ValueError(f"{label} must be a number, got '{value}'") from None
    if not low <= number <= high or (whole and number != int(number)):
        raise ValueError(f"{label} must be {'a whole number ' if whole else ''}from {low} to {high}, got '{value}'")
    return number


def parse_row(row: dict[str, str], watch_names: Optional[dict[str, str]] = None) -> dict[str, Any]:
    """Validate one sheet row; raises ValueError with a message for `status`."""
    name = row["exercise"].strip()
    if not name:
        raise ValueError("exercise is blank")
    reps = _number(row["reps"], "reps", 1, 200)
    seconds = _number(row["seconds"], "seconds", 1, 3600)
    if (reps is None) == (seconds is None):
        raise ValueError("fill in either reps or seconds, not both")
    notes = row["notes"].strip()
    if len(notes) > MAX_NOTES:
        raise ValueError(f"notes are {len(notes)} characters; the limit is {MAX_NOTES}")
    own = garmin_catalog.find(name)
    shown_as = {**garmin_catalog.WATCH_NAMES, **(watch_names or {})}.get(name, "")
    match = own or garmin_catalog.find(shown_as)
    return {
        "exercise": name,
        "stand_in": None if own else (match or {}).get("name"),
        "category": match["category"] if match else None,
        "garmin_name": match["exercise"] if match else None,
        "order": _number(row["order"], "order", 0, 1000, whole=False),
        "sets": int(_number(row["sets"], "sets", 1, 20) or 1),
        "reps": reps,
        "seconds": seconds,
        "weight_lb": _number(row["weight_lb"], "weight_lb", 0, 1500, whole=False),
        "rest_sec": _number(row["rest_sec"], "rest_sec", 1, 3600),
        "notes": notes,
    }


def _condition(reps: Optional[float], seconds: Optional[float]) -> dict[str, Any]:
    if reps is not None:
        return {"endCondition": {"conditionTypeId": 10, "conditionTypeKey": "reps",
                                 "displayOrder": 10, "displayable": True},
                "endConditionValue": reps}
    return {"endCondition": {"conditionTypeId": 2, "conditionTypeKey": "time",
                             "displayOrder": 2, "displayable": True},
            "endConditionValue": seconds}


def build_workout(name: str, items: list[dict[str, Any]]) -> dict[str, Any]:
    """Garmin workout JSON: one repeat group (exercise, rest) per sheet row."""
    steps = []
    order = 1
    for child, item in enumerate(items, start=1):
        # Garmin has no entry for some machines; those go up as the closest
        # exercise (see garmin_catalog.WATCH_NAMES) with the real name leading
        # the note. fit_decoder.step_exercise() reads it back.
        text = item["notes"]
        if item["category"] is None or item["stand_in"]:
            text = f"[{item['exercise']}] {text}".strip()
        exercise = {
            "type": "ExecutableStepDTO", "stepOrder": order + 1, "childStepId": child,
            "stepType": {"stepTypeId": 3, "stepTypeKey": "interval", "displayOrder": 3},
            "targetType": NO_TARGET, "description": text,
            **_condition(item["reps"], item["seconds"]),
        }
        if item["category"] is not None:
            exercise |= {"category": item["category"], "exerciseName": item["garmin_name"]}
        if item["weight_lb"] is not None:
            exercise |= {"weightValue": item["weight_lb"], "weightUnit": POUND}
        children = [exercise]
        if item["rest_sec"] is not None:
            children.append({
                "type": "ExecutableStepDTO", "stepOrder": order + 2, "childStepId": child,
                "stepType": {"stepTypeId": 5, "stepTypeKey": "rest", "displayOrder": 5},
                "targetType": NO_TARGET, **_condition(None, item["rest_sec"]),
            })
        steps.append({
            "type": "RepeatGroupDTO", "stepOrder": order, "childStepId": child,
            "stepType": {"stepTypeId": 6, "stepTypeKey": "repeat", "displayOrder": 6},
            "numberOfIterations": item["sets"], "smartRepeat": False,
            "endCondition": {"conditionTypeId": 7, "conditionTypeKey": "iterations",
                             "displayOrder": 7, "displayable": False},
            "endConditionValue": float(item["sets"]), "workoutSteps": children,
        })
        order += 1 + len(children)
    workout = {"workoutName": name, "sportType": SPORT,
               "workoutSegments": [{"segmentOrder": 1, "sportType": SPORT, "workoutSteps": steps}]}
    digest = hashlib.sha256(json.dumps(workout, sort_keys=True).encode()).hexdigest()[:12]
    workout["description"] = f"{MARKER} [{digest}]"
    return workout


def _managed_workouts(client) -> dict[int, dict[str, Any]]:
    """Garmin workouts StatFit created, by id."""
    found = {}
    start = 0
    while True:
        page = client.get_workouts(start, 100)
        for w in page:
            if MARKER_RE.search(w.get("description") or ""):
                found[w["workoutId"]] = w
        if len(page) < 100:
            return found
        start += 100


def _calendar(client, dates: list[datetime.date]) -> list[dict[str, Any]]:
    """Scheduled workouts in the months of `dates` (a month's view can include
    days of its neighbors, hence the de-duplication)."""
    items = {}
    for year, month in sorted({(d.year, d.month) for d in dates}):
        for item in (client.get_scheduled_workouts(year, month) or {}).get("calendarItems") or []:
            if item.get("itemType") == "workout" and item.get("workoutId"):
                items[item["id"]] = item
    return list(items.values())


def sync_workouts(client, sheet: gspread.Spreadsheet, today: Optional[datetime.date] = None) -> int:
    """Send the next upcoming date of each workout name to Garmin and schedule
    it. Problems with a row are reported in its `status` cell, not raised.
    Returns the number of workouts created or updated."""
    now = datetime.datetime.now(config.LOCAL_TZ)
    today = today or now.date()
    ws = sheets_writer.ensure_worksheet(sheet, TAB)
    values = ws.get_all_values()
    if not any(any(r) for r in values):  # new tab: gspread returns [[]]
        ws.resize(cols=len(HEADERS))
        ws.update(values=[HEADERS], range_name="A1", value_input_option="RAW")
        ws.freeze(rows=1)
        return 0
    missing = set(HEADERS) - set(values[0])
    if missing:
        raise ValueError(f"{TAB} tab is missing columns: {', '.join(sorted(missing))}")

    status: dict[int, str] = {}
    groups: dict[tuple[str, datetime.date], list[tuple[int, dict[str, str]]]] = {}
    for number, cells in enumerate(values[1:], start=2):
        row = dict(zip(values[0], cells))
        if not any(v.strip() for k, v in row.items() if k != "status"):
            continue
        name = row["workout"].strip()
        if not name or not row["date"].strip():
            status[number] = "NOT SENT: needs a date and a workout name"
            continue
        try:
            date = datetime.date.fromisoformat(row["date"].strip())
        except ValueError:
            status[number] = "ERROR: date must be YYYY-MM-DD"
            continue
        if date >= today:  # past rows are history; leave their status alone
            groups.setdefault((name, date), []).append((number, row))

    try:
        watch_names = {r["exercise"].strip(): r["watch_name"].strip()
                       for r in _rows_as_dicts(sheet.worksheet("Exercises")) if r.get("watch_name", "").strip()}
    except gspread.WorksheetNotFound:
        watch_names = {}

    ready: dict[str, dict[str, Any]] = {}
    for (name, date), rows in sorted(groups.items(), key=lambda g: g[0][1]):
        if name in ready:
            for number, _ in rows:
                status[number] = f"WAITING: sends after {ready[name]['date']}"
            continue
        items, errors = [], {}
        for number, row in rows:
            try:
                items.append((number, parse_row(row, watch_names)))
            except ValueError as exc:
                errors[number] = f"ERROR: {exc}"
        if errors:
            for number, _ in rows:
                status[number] = errors.get(number, "NOT SENT: another row in this workout has an error")
        else:
            items.sort(key=lambda i: (i[1]["order"] is None, i[1]["order"] or 0, i[0]))
        ready[name] = {"date": date, "items": items, "ok": not errors}

    changed = 0
    managed = _managed_workouts(client)
    by_name = {w["workoutName"]: w for w in managed.values()}
    wanted: dict[int, str] = {}
    held: set[int] = set()
    for name, group in ready.items():
        existing = by_name.get(name)
        if not group["ok"]:
            if existing:
                held.add(existing["workoutId"])
            continue
        workout = build_workout(name, [item for _, item in group["items"]])
        verb = None
        if existing is None:
            workout_id = client.upload_workout(workout)["workoutId"]
            verb = "SENT"
        else:
            workout_id = existing["workoutId"]
            if existing["description"] != workout["description"]:
                client.update_workout(workout_id, workout)
                verb = "UPDATED"
        wanted[workout_id] = group["date"].isoformat()
        changed += verb is not None
        for number, item in group["items"]:
            old = dict(zip(values[0], values[number - 1]))["status"]
            if verb or not old.startswith(("SENT", "UPDATED")):
                custom = ""
                if item["stand_in"]:
                    custom = f" (watch shows: {item['stand_in']})"
                elif not item["category"]:
                    custom = ' (WARNING: watch shows "Go"; set watch_name in Exercises)'
                status[number] = f"{verb or 'SENT'} {now:%Y-%m-%d %H:%M}{custom}"

    # Make the calendar match: on the right date once, and nowhere else ahead.
    ours = set(managed) | set(wanted)
    if ours:
        dates = [today, today + datetime.timedelta(days=31)] + [g["date"] for g in ready.values()]
        scheduled = set()
        for item in _calendar(client, dates):
            workout_id = item["workoutId"]
            if workout_id not in ours or workout_id in held or item["date"] < today.isoformat():
                continue
            if wanted.get(workout_id) == item["date"] and workout_id not in scheduled:
                scheduled.add(workout_id)
            else:
                client.unschedule_workout(item["id"])
        for workout_id, date in wanted.items():
            if workout_id not in scheduled:
                client.schedule_workout(workout_id, date)

    column = values[0].index("status")
    updates = [{"range": gspread.utils.rowcol_to_a1(number, column + 1), "values": [[text]]}
               for number, text in status.items() if values[number - 1][column] != text]
    if updates:
        ws.batch_update(updates, value_input_option="RAW")
    return changed
