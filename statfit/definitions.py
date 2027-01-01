"""Builds the "Definitions" tab: data definitions and analysis rules written
for an AI assistant (or person) reading the Sheet. Edit the text here, not in
the Sheet — rows marked "statfit" are overwritten. Rows added by hand in the
Sheet, with anything else in managed_by, are kept."""
import gspread

from statfit import sheets_writer

TAB = "Definitions"
HEADERS = ["section", "item", "unit_format", "definition", "managed_by"]
MANAGED = "statfit"

# (section, item, unit/format, definition). Keep health details out: this file
# is in the GitHub repo.
ROWS = [
    # --- Rules -------------------------------------------------------------
    ("RULES", "Read this first", "", "Definitions and rules for analyzing this spreadsheet. Rows marked statfit in managed_by are maintained by the StatFit code and get overwritten. To add your own rule, add a row at the bottom and put anything else (e.g. rick) in managed_by; it will be kept."),
    ("RULES", "Read every row", "", "Tabs grow. Never use a fixed last row: a range ending at row 200 silently hides newer runs. Use open-ended ranges, e.g. Splits!A1:AZ, and check the newest date you received before saying data is missing."),
    ("RULES", "Find columns by header", "", "Look columns up by header name, not letter. New columns can be added."),
    ("RULES", "Row order", "", "Daily and Weekly are newest first. Activities, Laps, Splits, Sleep, Weight, BloodPressure and Steps have the newest rows at the bottom; sort by date if order matters."),
    ("RULES", "Where to start", "", "Use Daily for day-level questions, Weekly for running volume, Splits for pace within a run. Go to the raw tabs only for something those don't have."),
    ("RULES", "Blank means not recorded", "", "Blank is unknown, not zero. Don't fill it, carry a value forward, or count it as 0 in an average."),
    ("RULES", "Today is incomplete", "", "Today's row and the current week are partial: steps, blood pressure and activities are still coming in. Don't compare them with full days or weeks."),
    ("RULES", "Data freshness", "", "Syncs hourly, and also when Garmin reports a new activity. Data must reach Garmin Connect first."),
    ("RULES", "Time zone", "", "Dates and local times are America/New_York. Fields containing GMT, and timestamp / start_time in Activities and Laps, are UTC."),
    ("RULES", "Do not write to StatFit tabs", "", "Never edit Activities, Laps, Splits, Sleep, Weight, BloodPressure, Steps, Sets, Daily or Weekly. Daily and Weekly are rebuilt from scratch every sync. To plan strength workouts, write to Workouts (see its rows below)."),
    ("RULES", "Two kinds of pace", "", "Daily and Weekly pace use timer time (pauses excluded). Splits pace uses elapsed time (pauses included). Use Daily for a run's overall pace."),
    ("RULES", "Paused runs", "", "If Splits.paused_min is filled in, one or more mile paces are inflated by a pause. Don't read that as slowing down."),
    ("RULES", "Treadmill incline", "", "The watch doesn't record incline. Take it from the Planned tab for that date, assuming the plan was run as written. Don't assume flat."),
    ("RULES", "Heart rate drift", "", "hr_drift only suggests aerobic fatigue on steady running. Incline, pace changes and heat also raise it, and it means little for strength or interval sessions."),
    ("RULES", "Suspicious heart rate", "", "The wrist sensor can lock onto running cadence (about 170-180). A sudden jump to that range at a steady pace is probably an error, not effort. It isn't filtered out."),
    ("RULES", "Runs entered by hand", "", "A run typed into Garmin Connect has distance and time but no heart rate, cadence or Splits row, and its steps may be missing from the day's total. That's expected, not a sync failure."),
    ("RULES", "Report sample size", "", "Several fields are sparse (effort, feel, overnight_hrv, weight, blood pressure). Say how many days a trend or comparison is based on."),
    # --- Tabs --------------------------------------------------------------
    ("TABS", "Daily", "1 row per day", "Main summary, built from Activities, Sleep, Weight, BloodPressure and Steps."),
    ("TABS", "Weekly", "1 row per week", "All runs in each Monday-Sunday week. Weeks without runs are kept as zero rows."),
    ("TABS", "Splits", "1 row per run", "Pace, heart rate and elevation for each mile. Join to Activities on activity_id."),
    ("TABS", "Activities", "1 row per activity", "Raw Garmin session summary for every activity type."),
    ("TABS", "Laps", "1 row per lap", "Raw watch laps. Join to Activities on activity_id."),
    ("TABS", "Sleep", "1 row per night", "Raw Garmin sleep data, dated by the morning you woke up."),
    ("TABS", "Weight", "1 row per weigh-in", "Raw scale data."),
    ("TABS", "BloodPressure", "1 row per reading", "Omron cuff readings, by way of Garmin Connect. Starts 2026-10-28."),
    ("TABS", "Steps", "1 row per day", "Raw Garmin daily steps."),
    ("TABS", "Workouts", "1 row per exercise", "Planned strength workouts. Claude writes here; StatFit sends them to Garmin, and they reach the watch on its next sync."),
    ("TABS", "Exercises", "1 row per exercise", "The exercise names to use in Workouts, with what was last lifted for each."),
    ("TABS", "Garmin Exercises", "1 row per exercise", "Garmin's full catalog of about 1,550 names, with the muscles each one works. Long: search it only when adding an exercise that isn't in Exercises."),
    ("TABS", "Sets", "1 row per set", "Strength sets actually done, from 2026-10-09. Recorded by the watch since 2026-12-29; earlier sets were imported from LiftTrack. Use this to decide the next weights."),
    ("TABS", "Trend Data", "formulas", "Feeds Dashboard; three side-by-side tables (weekly, weight, runs). Pace here is decimal minutes: 11.63 means 11:38. Don't edit."),
    ("TABS", "Dashboard", "formulas", "Trends, projections and race estimates, driven by its Settings cells. Projections are straight-line, not forecasts of what will happen."),
    ("TABS", "Planned", "1 row per workout", "Prescribed workouts. Not maintained by StatFit, but it reads them for treadmill incline."),
    ("TABS", "Labs", "1 row per test", "Lab results, entered by hand."),
    ("TABS", "Meds", "1 row per item", "Medications and related records, entered by hand. Check status and last_verified before relying on a row."),
    ("TABS", "Check-In", "1 row per entry", "Personal journal entries."),
    ("TABS", "Update Log", "1 row per briefing", "Log kept by the daily-briefing assistant. Notes, not measurements: confirm numbers against Daily."),
    # --- Daily -------------------------------------------------------------
    ("Daily", "date", "YYYY-MM-DD", "Local calendar day. Sleep columns are for the night ending that morning."),
    ("Daily", "resting_hr", "bpm", "Garmin resting heart rate."),
    ("Daily", "sleep_hours", "hours", "Total sleep, excluding time awake."),
    ("Daily", "deep_hours", "hours", "Deep sleep."),
    ("Daily", "rem_hours", "hours", "REM sleep."),
    ("Daily", "bedtime", "HH:MM, 24-hour", "Time sleep started, usually the evening before this date."),
    ("Daily", "sleep_stress", "0-100", "Garmin average stress during sleep. Lower is calmer."),
    ("Daily", "overnight_hrv", "ms", "Average overnight heart rate variability. Missing for many days. Compare with your own recent values."),
    ("Daily", "weight_lbs", "lb", "Weigh-in that day."),
    ("Daily", "body_fat_pct", "%", "Scale estimate. Use the trend, not single readings."),
    ("Daily", "muscle_lbs", "lb", "Scale estimate of muscle mass."),
    ("Daily", "activity_type", "Garmin type", "The day's primary activity: the longest run if there was one, otherwise the longest activity. Fishing and diving never count. Every activity column through training_effect, plus effort and feel, describes only this activity."),
    ("Daily", "distance_mi", "miles", "Primary activity distance. 0 for strength training."),
    ("Daily", "duration_min", "minutes", "Primary activity timer time, pauses excluded."),
    ("Daily", "pace_min_mi", "M:SS per mile", "duration_min / distance_mi."),
    ("Daily", "cadence_spm", "steps/min", "Both feet. Running only."),
    ("Daily", "avg_hr", "bpm", "Primary activity average heart rate."),
    ("Daily", "hr_first_half", "bpm", "Average heart rate in the first half of the activity, by time."),
    ("Daily", "hr_second_half", "bpm", "Average heart rate in the second half, by time."),
    ("Daily", "hr_drift", "bpm", "hr_second_half - hr_first_half. See the drift rule."),
    ("Daily", "max_hr", "bpm", "Primary activity maximum heart rate."),
    ("Daily", "temp_f", "F", "Average from the watch's own sensor, which body heat can push up. Not the weather."),
    ("Daily", "training_effect", "0-5", "Garmin aerobic training effect."),
    ("Daily", "fished", "TRUE/FALSE", "Any fishing activity that day."),
    ("Daily", "dove", "TRUE/FALSE", "Any diving activity that day."),
    ("Daily", "activity_count", "count", "All activities that day, including fishing and diving."),
    ("Daily", "bp_systolic", "mmHg", "Average of that day's readings. Individual readings are in BloodPressure."),
    ("Daily", "bp_diastolic", "mmHg", "Average of that day's readings."),
    ("Daily", "bp_pulse", "bpm", "Average pulse from the cuff. Not the same as resting_hr."),
    ("Daily", "bp_readings", "count", "Number of readings averaged."),
    ("Daily", "steps", "steps", "Garmin total for the whole day, including runs. Only counts while the watch is worn."),
    ("Daily", "effort", "1-10", "Rick's own rating of how hard the primary activity was (Garmin perceived effort). Higher is harder. Blank if not rated."),
    ("Daily", "feel", "Very Weak / Weak / Normal / Strong / Very Strong", "Rick's own rating of how the body felt during the primary activity. Blank if not rated."),
    # --- Weekly ------------------------------------------------------------
    ("Weekly", "week_start", "YYYY-MM-DD", "Monday of the week."),
    ("Weekly", "runs", "count", "All outdoor and treadmill runs, including several in one day."),
    ("Weekly", "miles", "miles", "Total running distance."),
    ("Weekly", "run_min", "minutes", "Total running timer time, pauses excluded."),
    ("Weekly", "avg_pace", "M:SS per mile", "run_min / miles."),
    ("Weekly", "avg_hr", "bpm", "Average weighted by run time. Runs without heart rate are left out."),
    ("Weekly", "long_run_mi", "miles", "Longest single run."),
    ("Weekly", "avg_cadence_spm", "steps/min", "Average weighted by run time, both feet."),
    # --- Splits ------------------------------------------------------------
    ("Splits", "activity_id", "id", "Garmin activity id."),
    ("Splits", "date", "YYYY-MM-DD", "Local date of the run."),
    ("Splits", "activity_type", "Garmin type", "running (outdoor) or treadmill_running."),
    ("Splits", "distance_mi", "miles", "Full miles plus the partial mile."),
    ("Splits", "elev_source", "watch / planned / blank", "Where elevation came from: watch = measured outdoors; planned = calculated from the Planned tab's incline; blank = no elevation."),
    ("Splits", "partial_mi", "miles", "Distance after the last full mile. Blank if under 0.05 mi. A run within 0.005 mi below a whole mile counts as the full mile."),
    ("Splits", "partial_pace", "M:SS per mile", "Pace of the partial mile, already scaled to a full mile. It is a pace, not a time. Noisy when partial_mi is small."),
    ("Splits", "partial_hr", "bpm", "Average heart rate in the partial mile."),
    ("Splits", "partial_elev_ft", "feet", "Net elevation change in the partial mile."),
    ("Splits", "mile_N_pace", "M:SS per mile", "Pace of mile N on elapsed time, pauses included. N = 1, 2, 3... Blank beyond the run's length."),
    ("Splits", "mile_N_hr", "bpm", "Average heart rate in mile N, weighted by time."),
    ("Splits", "mile_N_elev_ft", "feet", "Net change over mile N (end minus start), not total climb. Negative is downhill."),
    ("Splits", "paused_min", "minutes", "Time the timer was stopped, only if over 1 minute. Doesn't say which mile."),
    # --- Raw tabs ----------------------------------------------------------
    ("Activities", "Units", "", "Garmin raw units: distance m, time s, speed m/s, temperature C, ascent and descent m, step length mm. Miles = m / 1609.34."),
    ("Activities", "total_timer_time / total_elapsed_time", "seconds", "Timer excludes pauses; elapsed includes them."),
    ("Activities", "avg_running_cadence", "one foot/min", "Counts one foot. Double it, plus avg_fractional_cadence, for steps/min. Daily already does."),
    ("Activities", "unknown_192 / unknown_193", "", "Source of Daily feel (0-100) and effort (rating x 10)."),
    ("Activities", "Other unknown_N columns", "", "Garmin fields with no known meaning. Ignore them, and don't guess."),
    ("Laps", "Units", "", "Same raw units as Activities."),
    ("Laps", "lap_trigger", "", "Why the lap ended: distance = automatic mile lap; session_end = leftover when the run was ended; manual = lap button; time = timed lap."),
    ("Laps", "Very short last laps", "", "A session_end lap of a few feet is normal. Ignore its pace. Use Splits for mile analysis."),
    ("Sleep", "date / calendarDate", "YYYY-MM-DD", "The morning you woke up."),
    ("Sleep", "*Seconds columns", "seconds", "Divide by 3600 for hours."),
    ("Sleep", "*Timestamp* columns", "epoch ms", "Milliseconds since 1970. The Local ones are already shifted to local time, so don't convert them again."),
    ("Weight", "calendarDate", "YYYY-MM-DD", "Use this as the date. The date column is epoch milliseconds."),
    ("Weight", "weight / muscleMass / boneMass", "grams", "Divide by 453.592 for pounds."),
    ("BloodPressure", "date / time_local", "local", "When the reading was taken."),
    ("BloodPressure", "systolic / diastolic / pulse", "mmHg / mmHg / bpm", "A single reading."),
    ("BloodPressure", "category / categoryName", "", "Garmin's label for that one reading, not a diagnosis."),
    ("BloodPressure", "measurement_key", "UTC time", "Unique key for the reading."),
    ("BloodPressure", "version", "", "Upload marker, not when the reading was taken. Ignore."),
    ("Steps", "date / calendarDate", "YYYY-MM-DD", "Local day."),
    ("Steps", "totalSteps", "steps", "Same number as Daily.steps."),
    ("Steps", "totalDistance", "meters", "All-day distance, not just runs."),
    ("Steps", "stepGoal", "steps", "Garmin's goal for that day, which changes over time."),
    ("Workouts", "How to add a workout", "", "Add one row per exercise at the bottom, all with the same date and workout name. Write all of a workout's rows at once. Keep past rows as history: don't edit or delete them. Never change the headers."),
    ("Workouts", "How sending works", "", "Checked at every sync (hourly). Each workout name is one Garmin workout, updated with the rows for its next date (today or later) and put on the Garmin calendar for that date. Later dates for the same name wait their turn. Editing upcoming rows updates Garmin; deleting them takes the workout off the calendar."),
    ("Workouts", "date", "YYYY-MM-DD", "Day the workout is scheduled for. Required."),
    ("Workouts", "workout", "text", "Workout name as shown on the watch, e.g. A - Horizontal Push/Pull. Reuse the exact same name each time. Required."),
    ("Workouts", "order", "number", "Position of the exercise in the workout. Blank rows go last, in sheet order."),
    ("Workouts", "exercise", "text", "Copy the name exactly from the Exercises tab. Never swap in a similar Garmin exercise: Machine Chest Press is not Bench Press, and a different name splits its history. Custom names are fine: StatFit shows the closest Garmin name on the watch and puts the real name in the note. For a genuinely new exercise, use a name from Garmin Exercises if one truly matches, otherwise a clear custom name, and add it to Exercises with a watch_name."),
    ("Workouts", "sets", "1-20", "Number of sets. Blank means 1."),
    ("Workouts", "reps", "whole number", "Reps per set. Digits only: put 'per leg' or 'per side' in notes. Fill in reps or seconds, not both."),
    ("Workouts", "seconds", "whole number", "For timed exercises such as planks and carries, instead of reps."),
    ("Workouts", "weight_lb", "lb", "Weight in pounds. Blank for bodyweight."),
    ("Workouts", "rest_sec", "seconds", "Rest after each set. Blank means no rest step."),
    ("Workouts", "notes", "text, up to 200 characters", "Shown on the watch during the exercise. Don't start it with [ because StatFit puts the real name of custom exercises there in brackets."),
    ("Workouts", "status", "written by StatFit", "Leave blank when adding rows. SENT or UPDATED = in Garmin; WAITING = an earlier date for this workout goes first; ERROR or NOT SENT = fix the row. (watch shows: X) is normal for custom exercises; a WARNING about Go means it needs a watch_name in Exercises. If any row has an error, none of that workout is sent. Check this after the next sync."),
    ("Exercises", "exercise", "text", "The one name to use for this exercise everywhere. Names found in Sets are added automatically. To add one before it is first done, type it in a new row at the bottom."),
    ("Exercises", "type", "Garmin / custom", "Garmin = in Garmin's catalog. custom = not in it. Both are fine to use."),
    ("Exercises", "watch_name", "Garmin name", "What the watch shows as the title. The watch can only show names from Garmin Exercises, so a custom exercise needs the closest one here; without it the watch shows Go. Only for display: never use it in Workouts in place of the real name. Editable for custom exercises."),
    ("Exercises", "sets_logged", "count", "Sets recorded in Sets. 0 means never done."),
    ("Exercises", "last_date / last_reps / last_seconds / last_weight_lb", "", "The final set of the most recent session. See Sets for the whole session before choosing a weight."),
    ("Exercises", "muscles", "text", "Main muscles worked, from Garmin. For custom exercises, type them in by hand; they are kept."),
    ("Exercises", "notes", "text", "Free text, kept when the tab updates. Everything else is overwritten, except watch_name and muscles on custom exercises."),
    ("Garmin Exercises", "exercise / category / primary_muscles / secondary_muscles", "", "Garmin's name, its exercise group, and the muscles worked. Blank muscles means Garmin lists none."),
    ("Sets", "set_key / activity_id", "id", "Unique set key, and the Garmin activity to join to Activities. Keys starting with lifttrack are imported history: they have no activity_id, rest or planned values, and duration only for timed exercises."),
    ("Sets", "date", "YYYY-MM-DD", "Local date the sets were done."),
    ("Sets", "workout", "text", "Name of the workout followed on the watch. Blank if none was."),
    ("Sets", "exercise", "text", "Exercise from the plan. '(watch guess)' means no plan was followed and the watch guessed from movement: unreliable."),
    ("Sets", "set", "count", "Set number for that exercise in that session."),
    ("Sets", "reps", "count", "Reps recorded by the watch, as confirmed or edited there. A set left unedited can be off."),
    ("Sets", "weight_lb", "lb", "Weight recorded, to the nearest 0.5 lb. 0 is bodyweight."),
    ("Sets", "duration_s", "seconds", "Time from starting the set to ending it, which can include setup."),
    ("Sets", "rest_after_s", "seconds", "Rest recorded after the set."),
    ("Sets", "planned_reps / planned_seconds / planned_weight_lb", "", "What the workout asked for."),
    ("Planned", "segments", "start-end @ speed incline", "Treadmill plans must use this form: 0.50-2.75 @ 4.2mph 1.0%; with segments separated by semicolons. StatFit reads it to calculate elevation. Outdoor plans can be free text."),
    ("Planned", "type", "", "Must contain the word treadmill for a treadmill plan. Keep to one treadmill plan per date, or its elevation can't be matched."),
    ("Planned", "avg_pace_min_mi / total_time", "text", "Write these as text. Sheets turns a typed 43:08 into 43 hours."),
]


def build_definitions(sheet: gspread.Spreadsheet) -> int:
    """Write ROWS, then any hand-added rows after them. Does nothing if the tab
    is already current. Returns the number of data rows."""
    ws = sheets_writer.ensure_worksheet(sheet, TAB)
    existing = ws.get_all_values()
    managed_col = HEADERS.index("managed_by")
    manual = [r for r in existing[1:]
              if any(r) and (len(r) <= managed_col or r[managed_col].strip().lower() != MANAGED)]
    values = [HEADERS] + [[*row, MANAGED] for row in ROWS] + manual
    width = max(len(r) for r in values)
    values = [list(r) + [""] * (width - len(r)) for r in values]
    n = len(values) - 1
    if values == existing:
        return n

    if len(values) > ws.row_count or width != ws.col_count:
        ws.resize(rows=max(len(values), ws.row_count), cols=width)
    # One write covering any leftover old rows, so the tab is never empty.
    values += [[""] * width] * (len(existing) - len(values))
    ws.update(values=values, range_name="A1", value_input_option="RAW")
    return n
