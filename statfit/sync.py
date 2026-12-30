import datetime
import json
from typing import Any

import gspread

from statfit import config, fit_decoder, garmin_client, sheets_writer, splits, workouts

DATE_FMT = "%Y-%m-%d"

# omramin pushes Omron readings to Garmin only when run by hand, so readings can
# land days after they were taken — behind the watermark. Re-fetching a window
# is one request and idempotent (upsert on measurement_key).
BP_LOOKBACK_DAYS = 30

# A day's step total keeps growing until the watch's last sync of that day,
# which can happen after the watermark has moved on.
STEPS_LOOKBACK_DAYS = 7


def _today() -> datetime.date:
    return datetime.datetime.now(config.LOCAL_TZ).date()


def load_state() -> dict[str, str]:
    if config.SYNC_STATE_FILE.exists():
        return json.loads(config.SYNC_STATE_FILE.read_text())
    start = (_today() - datetime.timedelta(days=config.INITIAL_SYNC_DAYS)).strftime(DATE_FMT)
    return {"last_synced_date": start}


def save_state(state: dict[str, str]) -> None:
    config.SYNC_STATE_FILE.write_text(json.dumps(state, indent=2))


def _flatten_scalars(d: dict[str, Any]) -> dict[str, Any]:
    """Keep only scalar top-level fields; nested dicts/lists need bespoke
    handling per-endpoint since their shape varies."""
    return {k: v for k, v in d.items() if v is None or isinstance(v, (str, int, float, bool))}


def build_set_rows(activity_id, activity_row: dict, sets: list[dict]) -> list[dict]:
    date = str(activity_row.get("start_time_local") or "")[:10]
    return [{"set_key": f"{activity_id}_{n}", "date": date, "activity_id": activity_id,
             **{k: "" if v is None else v for k, v in s.items()}}
            for n, s in enumerate(sets, start=1)]


def sync_activities(client, sheet, start_date: str, end_date: str) -> int:
    activities_ws = sheets_writer.ensure_worksheet(sheet, "Activities")
    laps_ws = sheets_writer.ensure_worksheet(sheet, "Laps")
    splits_ws = sheets_writer.ensure_worksheet(sheet, splits.TAB)

    activities = garmin_client.list_activities_since(client, start_date, end_date)
    activity_rows = []
    lap_rows = []
    split_rows = []
    set_rows = []

    for activity in activities:
        activity_id = activity["activityId"]
        try:
            fit_path = garmin_client.download_fit(client, activity_id)
            decoded = fit_decoder.decode_fit(fit_path)
        except Exception as exc:
            print(f"  skipping activity {activity_id} ({activity.get('activityName')}): {exc}")
            continue

        row = {
            "activity_id": activity_id,
            "activity_name": activity.get("activityName"),
            "activity_type": (activity.get("activityType") or {}).get("typeKey"),
            "start_time_local": activity.get("startTimeLocal"),
        }
        row.update(decoded["session"])
        activity_rows.append(row)

        for lap in decoded["laps"]:
            lap_row = {"activity_id": activity_id, "lap_key": f"{activity_id}_{lap['lap_index']}"}
            lap_row.update(lap)
            lap_rows.append(lap_row)

        if decoded["splits"]:
            split_rows.append(splits.build_row(activity_id, row, decoded["splits"]))
        set_rows += build_set_rows(activity_id, row, decoded["sets"])

    if activity_rows:
        sheets_writer.upsert_rows(activities_ws, activity_rows, key_field="activity_id")
    if lap_rows:
        sheets_writer.upsert_rows(laps_ws, lap_rows, key_field="lap_key")
    if split_rows:
        sheets_writer.upsert_rows(splits_ws, split_rows, key_field="activity_id")
    if set_rows:
        sets_ws = sheets_writer.ensure_worksheet(sheet, "Sets")
        sheets_writer.upsert_rows(sets_ws, set_rows, key_field="set_key")

    return len(activity_rows)


def sync_sleep(client, sheet, start_date: str, end_date: str) -> int:
    sleep_ws = sheets_writer.ensure_worksheet(sheet, "Sleep")

    start = datetime.datetime.strptime(start_date, DATE_FMT).date()
    end = datetime.datetime.strptime(end_date, DATE_FMT).date()

    rows = []
    day = start
    while day <= end:
        date_str = day.strftime(DATE_FMT)
        data = garmin_client.get_sleep(client, date_str)
        daily = (data or {}).get("dailySleepDTO") or {}
        if daily:
            row = {"date": date_str}
            row.update(_flatten_scalars(daily))
            row.update(_flatten_scalars({k: v for k, v in (data or {}).items() if k != "dailySleepDTO"}))
            rows.append(row)
        day += datetime.timedelta(days=1)

    if rows:
        sheets_writer.upsert_rows(sleep_ws, rows, key_field="date")
    return len(rows)


def sync_weight(client, sheet, start_date: str, end_date: str) -> int:
    weight_ws = sheets_writer.ensure_worksheet(sheet, "Weight")

    data = garmin_client.get_body_composition(client, start_date, end_date)
    entries = (data or {}).get("dateWeightList") or []

    rows = []
    for entry in entries:
        row = {"date": entry.get("calendarDate") or entry.get("date")}
        row.update(_flatten_scalars(entry))
        rows.append(row)

    if rows:
        sheets_writer.upsert_rows(weight_ws, rows, key_field="date")
    return len(rows)


def sync_steps(client, sheet, start_date: str, end_date: str) -> int:
    steps_ws = sheets_writer.ensure_worksheet(sheet, "Steps")

    rows = []
    for day in garmin_client.get_daily_steps(client, start_date, end_date) or []:
        row = {"date": day.get("calendarDate")}
        row.update(_flatten_scalars(day))
        rows.append(row)
    rows.sort(key=lambda r: r["date"])

    if rows:
        sheets_writer.upsert_rows(steps_ws, rows, key_field="date")
    return len(rows)


def sync_blood_pressure(client, sheet, start_date: str, end_date: str) -> int:
    """One row per reading (several a day is normal), keyed on the GMT timestamp —
    `version` looks like an upload timestamp, so it could change on re-upload."""
    bp_ws = sheets_writer.ensure_worksheet(sheet, "BloodPressure")

    data = garmin_client.get_blood_pressure(client, start_date, end_date)

    rows = []
    for summary in (data or {}).get("measurementSummaries") or []:
        for m in summary.get("measurements") or []:
            local = m.get("measurementTimestampLocal") or ""
            row = {
                "measurement_key": m.get("measurementTimestampGMT"),
                "date": local[:10],
                "time_local": local[11:16],
            }
            row.update(_flatten_scalars(m))
            rows.append(row)

    if rows:
        sheets_writer.upsert_rows(bp_ws, rows, key_field="measurement_key")
        # Garmin returns newest first, and a late upload can add an older reading,
        # so keep the tab chronological (the key is an ISO timestamp).
        key_col = bp_ws.row_values(1).index("measurement_key") + 1
        # Explicit range: by default sort() moves the header too unless it's frozen.
        last_cell = gspread.utils.rowcol_to_a1(bp_ws.row_count, bp_ws.col_count)
        bp_ws.sort((key_col, "asc"), range=f"A2:{last_cell}")
    return len(rows)


def run() -> None:
    state = load_state()
    start_date = state["last_synced_date"]
    end_date = _today().strftime(DATE_FMT)

    client = garmin_client.connect()
    sheet = sheets_writer.connect_sheet()

    n_activities = sync_activities(client, sheet, start_date, end_date)
    n_sleep = sync_sleep(client, sheet, start_date, end_date)
    n_weight = sync_weight(client, sheet, start_date, end_date)
    bp_start = (datetime.datetime.strptime(start_date, DATE_FMT).date()
                - datetime.timedelta(days=BP_LOOKBACK_DAYS)).strftime(DATE_FMT)
    n_bp = sync_blood_pressure(client, sheet, bp_start, end_date)

    steps_start = (datetime.datetime.strptime(start_date, DATE_FMT).date()
                   - datetime.timedelta(days=STEPS_LOOKBACK_DAYS)).strftime(DATE_FMT)
    n_steps = sync_steps(client, sheet, steps_start, end_date)

    save_state({"last_synced_date": end_date})

    # After save_state: a Garmin problem here shouldn't hold back the data sync.
    n_workouts = workouts.sync_workouts(client, sheet)
    print(f"Sent {n_workouts} new or changed workouts to Garmin.")

    print(f"Synced {n_activities} activities, {n_sleep} sleep days, {n_weight} weight entries, "
          f"{n_bp} blood pressure readings, {n_steps} step days "
          f"({start_date} to {end_date}).")
