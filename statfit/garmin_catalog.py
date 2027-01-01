"""Garmin's strength exercises: name, category, exercise id and muscles.
Combines garminconnect's catalog (which has Garmin's display names) with
garmin_exercises.json (Garmin's own list, supplied by Rick 2027-01-01), which
adds muscles and a few exercises the library lacks."""
import json
import re
from pathlib import Path
from typing import Any, Optional

from garminconnect import exercises


def _norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def _load() -> dict[str, dict[str, Any]]:
    categories = json.loads((Path(__file__).parent / "garmin_exercises.json").read_text())["categories"]
    entries = {(e["category"], e["exercise"]): e["name"] for e in exercises.EXERCISES}
    taken = {_norm(name) for name in entries.values()}
    for category, data in categories.items():
        for exercise in data.get("exercises", {}):
            if (category, exercise) in entries:
                continue
            name = exercise.replace("_", " ").title()
            if " " not in name or _norm(name) in taken:  # e.g. SLED / PULL
                name = f"{category.replace('_', ' ').title()} {name}"
            entries[category, exercise] = name
            taken.add(_norm(name))

    catalog = {}
    for (category, exercise), name in entries.items():
        data = categories.get(category, {})
        # A category's own entry (e.g. SLED / SLED) takes the category's muscles.
        muscles = data.get("exercises", {}).get(exercise) or (data if exercise == category else {})
        catalog[_norm(name)] = {
            "name": name, "category": category, "exercise": exercise,
            **{key: ", ".join(m.replace("_", " ").lower() for m in muscles.get(source) or [] if m)
               for key, source in (("primary", "primaryMuscles"), ("secondary", "secondaryMuscles"))},
        }
    return catalog


CATALOG = _load()

# The watch can only title a step with a Garmin name (otherwise it shows "Go"),
# so exercises Garmin lacks are shown as the closest one, with the real name in
# the step's note. Overridden by watch_name in the Exercises tab.
WATCH_NAMES = {
    "Machine Chest Press": "Bench Press",
    "Incline Chest Press Machine": "Incline Smith Machine Bench Press",
    "Seated Row Machine": "Row",
    "Suitcase Carry": "Farmer's Carry",
    "Machine Shoulder Press": "Shoulder Press",
    "Machine Standing Calf Raise": "Standing Calf Raise",
    "Pec Deck Fly": "Fly",
    "Single-leg Glute Bridge": "Single-leg Hip Raise",
}


def find(name: str) -> Optional[dict[str, Any]]:
    """Catalog entry for a display name, ignoring case and punctuation."""
    return CATALOG.get(_norm(name))
