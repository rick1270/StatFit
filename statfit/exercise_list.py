"""Exercise names for whoever writes the Workouts tab:
"Exercises" — the names in use (everything in Sets, plus names added by hand),
with what was last lifted. "Garmin Exercises" — Garmin's own catalog, for
picking something new. Using one name per exercise keeps its history together."""
from typing import Any

import gspread

from statfit import garmin_catalog, sheets_writer
from statfit.daily import _rows_as_dicts

TAB = "Exercises"
HEADERS = ["exercise", "type", "watch_name", "sets_logged", "last_date", "last_reps",
           "last_seconds", "last_weight_lb", "muscles", "notes"]
CATALOG_TAB = "Garmin Exercises"
CATALOG_HEADERS = ["exercise", "category", "primary_muscles", "secondary_muscles"]


def _replace(ws: gspread.Worksheet, rows: list[list[Any]]) -> None:
    """Write rows over the tab if anything changed, blanking leftover rows in
    the same call so the tab is never empty."""
    text = [[str(c) for c in row] for row in rows]
    existing = ws.get_all_values()
    if text == existing:
        return
    width = len(rows[0])
    if len(rows) > ws.row_count or width != ws.col_count:
        ws.resize(rows=max(len(rows), ws.row_count), cols=width)
    rows = rows + [[""] * width] * (len(existing) - len(rows))
    ws.update(values=rows, range_name="A1", value_input_option="RAW")


def build_exercises(sheet: gspread.Spreadsheet) -> int:
    """Rebuild both tabs. Names and notes typed into Exercises by hand are
    kept, as are watch_name and muscles for custom exercises. Returns the number of names in Exercises."""
    ws = sheets_writer.ensure_worksheet(sheet, TAB)
    typed = {r["exercise"].strip(): r for r in _rows_as_dicts(ws) if r.get("exercise", "").strip()}

    logged: dict[str, list[dict[str, str]]] = {}
    for s in _rows_as_dicts(sheets_writer.ensure_worksheet(sheet, "Sets")):
        name = s.get("exercise", "")
        if name and name != "Unknown" and not name.endswith("(watch guess)"):
            logged.setdefault(name, []).append(s)

    rows: list[list[Any]] = [HEADERS]
    for name in sorted(set(typed) | set(logged), key=str.lower):
        sets = logged.get(name, [])
        garmin = garmin_catalog.find(name)
        mine = typed.get(name, {})
        if garmin:
            watch_name = garmin["name"]
        else:
            watch_name = mine.get("watch_name", "").strip() or garmin_catalog.WATCH_NAMES.get(name, "")
        last = max(sets, key=lambda s: (s["date"], int(s["set"] or 0))) if sets else {}
        timed = bool(last) and not last["reps"]
        rows.append([
            name, "Garmin" if garmin else "custom", watch_name, len(sets),
            last.get("date", ""), last.get("reps", ""), last["duration_s"] if timed else "",
            last.get("weight_lb", ""),
            garmin["primary"] if garmin else mine.get("muscles", ""), mine.get("notes", ""),
        ])
    _replace(ws, rows)

    catalog = sorted((e["name"], e["category"], e["primary"], e["secondary"])
                     for e in garmin_catalog.CATALOG.values())
    _replace(sheets_writer.ensure_worksheet(sheet, CATALOG_TAB), [CATALOG_HEADERS, *map(list, catalog)])
    return len(rows) - 1
