import os
import subprocess
import sys
import traceback
from pathlib import Path

from statfit import (
    cloud_state, config, daily, definitions, exercise_list, garmin_client,
    sheets_writer, splits, sync,
)

BUCKET = os.environ["STATFIT_STATE_BUCKET"]
OMRAMIN_BIN = Path(os.environ.get("OMRAMIN_BIN", "/opt/omramin/bin"))
OMRAMIN_CONFIG = config.STATE_DIR / "omramin" / "config.json"


# Runs in omramin's venv: stores the Garmin session read from stdin where
# omramin looks for its own.
SAVE_GARMIN_SESSION = """
import json, sys
import omramin
config_path = sys.argv[1]
email = json.load(open(config_path))["garmin"]["email"]
sys.exit(not omramin.save_service_tokens(config_path, "garmin", email, sys.stdin.read()))
"""


def _omramin_env() -> dict[str, str]:
    """omramin prefers GARMIN_* env vars over its own config, and a mismatched
    email means it can't find its saved tokens, so StatFit's are withheld.

    TZ is set to the local timezone: omramin builds its OMRON window from the
    system clock (UTC here) but queries Garmin by those dates as local dates,
    so under UTC an evening reading at the window's edge is never found in
    Garmin and gets re-added every run."""
    return {**{k: v for k, v in os.environ.items() if not k.startswith("GARMIN_")},
            "TZ": config.LOCAL_TZ.key, "OMRAMIN_KEYRING_BACKEND": "file"}


def share_garmin_session() -> None:
    """Give omramin StatFit's Garmin session. omramin refreshes an expired
    session in memory but never saves it, so its own copy stops working within
    days of a login. connect() renews and saves StatFit's first if it's about
    to expire, so omramin never needs to refresh (and so invalidate) it."""
    garmin_client.connect()
    session = (config.GARTH_SESSION_DIR / "garmin_tokens.json").read_text()
    subprocess.run(
        [str(OMRAMIN_BIN / "python"), "-c", SAVE_GARMIN_SESSION, str(OMRAMIN_CONFIG)],
        input=session, text=True, env=_omramin_env(), timeout=60, check=True,
    )


def push_omron_readings() -> bool:
    """Copy new Omron cuff readings from OMRON connect to Garmin Connect so
    sync.run() picks them up. omramin's config and login tokens live in
    state/omramin/ and round-trip through GCS like the garth session. If the
    OMRON token has expired, omramin tries to prompt and fails (no TTY) —
    re-login on the Mac and re-upload (see CLAUDE.md)."""
    if not OMRAMIN_CONFIG.exists():
        print("No omramin config in state/; skipping Omron sync.")
        return True
    share_garmin_session()
    result = subprocess.run(
        [str(OMRAMIN_BIN / "omramin"), "--config", str(OMRAMIN_CONFIG), "--keyring-backend", "file",
         "sync", "--days", "3"],
        env=_omramin_env(),
        stdin=subprocess.DEVNULL, timeout=180,
    )
    return result.returncode == 0


def main() -> None:
    cloud_state.download_state(BUCKET)

    failed = False
    try:
        # A failed Omron sync shouldn't block the Garmin sync.
        if not push_omron_readings():
            print("omramin sync failed.")
            failed = True
    except Exception:
        traceback.print_exc()
        failed = True

    try:
        sync.run()
    except Exception:
        traceback.print_exc()
        failed = True
    finally:
        # Always persist whatever state exists (garth session refresh, or a
        # partially-advanced watermark), even if the sync itself failed.
        cloud_state.upload_state(BUCKET)

    try:
        sheet = sheets_writer.connect_sheet()
        n = daily.build_daily(sheet)
        print(f"Built Daily tab: {n} rows.")
        n = daily.build_weekly(sheet)
        print(f"Built Weekly tab: {n} rows.")
        n = splits.fill_treadmill_elevation(sheet)
        print(f"Filled treadmill elevation from Planned: {n} runs.")
        n = exercise_list.build_exercises(sheet)
        print(f"Exercises tab: {n} names.")
        n = definitions.build_definitions(sheet)
        print(f"Definitions tab: {n} rows.")
    except Exception:
        traceback.print_exc()
        failed = True

    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
