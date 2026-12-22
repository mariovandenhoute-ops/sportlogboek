from datetime import date, datetime, timedelta, timezone
import json
import os
from pathlib import Path
import sys

from garminconnect import Garmin

ARCHIVE_PATH = Path(r"C:\sportlogboek\garmin_archive.json")
TOKEN_STORE = Path.home() / ".garminconnect"
DAYS_TO_SYNC = 35


def parse_maybe_json(value):
    if isinstance(value, str):
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            return None
    return value


def safe_call(fn, *args, **kwargs):
    if not callable(fn):
        return None
    try:
        return parse_maybe_json(fn(*args, **kwargs))
    except Exception:
        return None


def normalize_daily_metrics_map(raw_dm) -> dict:
    result = {}
    if isinstance(raw_dm, dict):
        for k, v in raw_dm.items():
            if isinstance(v, dict):
                day_key = str(v.get("calendarDate") or v.get("date") or k)
                result[day_key] = dict(v)
    elif isinstance(raw_dm, list):
        for item in raw_dm:
            if isinstance(item, dict):
                day_key = item.get("calendarDate") or item.get("date")
                if day_key:
                    result[str(day_key)] = dict(item)
    return result


def load_archive(path: Path) -> dict:
    if not path.exists():
        return {
            "meta": {
                "created_at": datetime.now(timezone.utc).isoformat(),
                "last_sync": None,
            },
            "daily_metrics": {},
            "activities": [],
        }

    with path.open("r", encoding="utf-8") as f:
        data = json.load(f)

    if not isinstance(data, dict):
        raise ValueError("garmin_archive.json moet een JSON-object (dict) bevatten.")

    data.setdefault("meta", {})
    data["daily_metrics"] = normalize_daily_metrics_map(data.get("daily_metrics"))
    data.setdefault("activities", [])
    return data


def get_garmin_client() -> Garmin:
    TOKEN_STORE.mkdir(parents=True, exist_ok=True)
    email = os.getenv("GARMIN_EMAIL")
    password = os.getenv("GARMIN_PASSWORD")

    if email and password:
        client = Garmin(email, password)
        client.login(str(TOKEN_STORE))
        return client

    client = Garmin()
    try:
        client.login(str(TOKEN_STORE))
        return client
    except Exception:
        if sys.stdin and sys.stdin.isatty():
            entered_email = input("Garmin e-mailadres: ").strip()
            entered_password = input("Garmin wachtwoord: ").strip()
            client = Garmin(entered_email, entered_password)
            client.login(str(TOKEN_STORE))
            return client
        raise RuntimeError(
            "Geen geldige Garmin-sessie gevonden. Stel GARMIN_EMAIL en GARMIN_PASSWORD in "
            "of draai garmin_sync.py eenmalig interactief in cmd om tokens op te slaan."
        )


def first_number(sources: list, keys: list):
    for src in sources:
        if not isinstance(src, dict):
            continue
        for k in keys:
            val = src.get(k)
            if isinstance(val, (int, float)) and not isinstance(val, bool):
                return val
    return None


def build_day_entry(day_str: str, client: Garmin, existing: dict | None = None) -> dict:
    entry = dict(existing) if isinstance(existing, dict) else {}
    entry["calendarDate"] = day_str
    entry["date"] = day_str

    stats = safe_call(getattr(client, "get_stats", None), day_str)
    sleep = safe_call(getattr(client, "get_sleep_data", None), day_str)
    hrv = safe_call(getattr(client, "get_hrv_data", None), day_str)
    stress = safe_call(getattr(client, "get_stress_data", None), day_str)
    body_batt = safe_call(getattr(client, "get_body_battery", None), day_str)
    readiness_raw = safe_call(getattr(client, "get_training_readiness", None), day_str)
    weigh_ins = safe_call(getattr(client, "get_weigh_ins", None), day_str, day_str)
    body_comp = safe_call(getattr(client, "get_body_composition", None), day_str, day_str)

    prev_stats = entry.get("stats") if isinstance(entry.get("stats"), dict) else {}
    if isinstance(stats, dict):
        merged_stats = {**prev_stats, **stats}
        merged_stats.setdefault("calendarDate", day_str)
        entry["stats"] = merged_stats
        for k, v in merged_stats.items():
            if k not in ("sleep", "hrv", "stress", "readiness", "body", "weigh_ins"):
                entry[k] = v
    else:
        stats = prev_stats if prev_stats else None

    if isinstance(sleep, dict):
        entry["sleep"] = sleep
    elif "sleep" not in entry:
        entry["sleep"] = {}

    if isinstance(hrv, dict):
        entry["hrv"] = hrv
    elif "hrv" not in entry:
        entry["hrv"] = {}

    if isinstance(stress, dict):
        entry["stress"] = stress

    if isinstance(body_batt, (dict, list)):
        entry["body_battery"] = body_batt

    if isinstance(readiness_raw, list):
        entry["readiness"] = [r for r in readiness_raw if isinstance(r, dict)]
    elif isinstance(readiness_raw, dict):
        entry["readiness"] = [readiness_raw]
    elif not isinstance(entry.get("readiness"), list):
        entry["readiness"] = []

    if isinstance(weigh_ins, dict):
        entry["weigh_ins"] = weigh_ins

    body_obj = dict(entry.get("body")) if isinstance(entry.get("body"), dict) else {}
    if isinstance(weigh_ins, dict):
        for k in ("dateWeightList", "dailyWeightSummaries", "weightList"):
            if isinstance(weigh_ins.get(k), list) and weigh_ins.get(k):
                body_obj[k] = weigh_ins[k]
    if isinstance(body_comp, dict):
        body_obj.update(body_comp)
    if body_obj:
        entry["body"] = body_obj

    sleep_dto = sleep.get("dailySleepDTO") if isinstance(sleep, dict) else None
    hrv_summary = hrv.get("hrvSummary") if isinstance(hrv, dict) else None
    readiness_first = entry["readiness"][0] if entry["readiness"] else None

    sources = [readiness_first, stats, sleep_dto, sleep, hrv_summary, hrv, stress]

    resting_hr = first_number(
        sources,
        ["restingHeartRate", "restingHr", "minAvgHeartRate", "restingHeartRateInBeatsPerMinute"],
    )
    sleep_score = first_number(
        [sleep_dto, sleep, stats],
        ["sleepScore", "overallScore", "score"],
    )
    hrv_last_night = first_number(
        [hrv_summary, hrv, stats],
        ["lastNightAvg", "lastNight5MinHigh", "weeklyAvg", "hrvValue", "rmssd"],
    )
    hrv_weekly_avg = first_number(
        [hrv_summary, hrv],
        ["weeklyAvg", "baseline"],
    )
    hrv_status = None
    for src in [hrv_summary, hrv]:
        if isinstance(src, dict) and isinstance(src.get("status"), str) and src.get("status"):
            hrv_status = src.get("status")
            break

    calories_total = first_number(
        [stats],
        ["totalKilocalories", "activeKilocalories", "bmrKilocalories"],
    )
    calories_active = first_number(
        [stats],
        ["activeKilocalories"],
    )
    stress_avg = first_number(
        [stress, stats],
        ["averageStressLevel", "avgStressLevel", "overallStressLevel"],
    )
    stress_max = first_number(
        [stress, stats],
        ["maxStressLevel", "highestStressLevel"],
    )
    readiness_score = first_number(
        sources,
        ["trainingReadinessScore", "readinessScore", "score"],
    )

    if resting_hr is not None:
        entry["resting_hr"] = resting_hr
    if sleep_score is not None:
        entry["sleep_score"] = sleep_score
    if hrv_last_night is not None:
        entry["hrv_last_night"] = hrv_last_night
    if hrv_weekly_avg is not None:
        entry["hrv_weekly_avg"] = hrv_weekly_avg
    if hrv_status is not None:
        entry["hrv_status"] = hrv_status
    if calories_total is not None:
        entry["calories_total"] = calories_total
    if calories_active is not None:
        entry["calories_active"] = calories_active
    if stress_avg is not None:
        entry["stress_avg"] = stress_avg
    if stress_max is not None:
        entry["stress_max"] = stress_max
    if readiness_score is not None:
        entry["readiness_score"] = readiness_score

    return entry


def merge_activities(existing_items: list, new_items: list) -> list:
    merged = {}
    ordered_keys = []

    for item in existing_items:
        if not isinstance(item, dict):
            continue
        k = item.get("activityId") or item.get("id")
        if k is not None:
            if k not in merged:
                ordered_keys.append(k)
            merged[k] = item

    for item in new_items:
        if not isinstance(item, dict):
            continue
        k = item.get("activityId") or item.get("id")
        if k is not None:
            if k not in merged:
                ordered_keys.append(k)
            merged[k] = {**merged.get(k, {}), **item}

    return [merged[k] for k in ordered_keys]


def sync_garmin_data(archive: dict) -> dict:
    client = get_garmin_client()
    today = date.today()
    start_date = today - timedelta(days=DAYS_TO_SYNC - 1)

    dm_map = normalize_daily_metrics_map(archive.get("daily_metrics"))
    latest_sync_gmt = None

    for offset in range(DAYS_TO_SYNC):
        day_str = (start_date + timedelta(days=offset)).isoformat()
        try:
            updated_day = build_day_entry(day_str, client, dm_map.get(day_str))
            dm_map[day_str] = updated_day
            sync_ts = updated_day.get("lastSyncTimestampGMT")
            if sync_ts and (latest_sync_gmt is None or str(sync_ts) > str(latest_sync_gmt)):
                latest_sync_gmt = sync_ts
        except Exception as exc:
            print(f"Waarschuwing: kon dagdata voor {day_str} niet ophalen ({exc})", file=sys.stderr)

    archive["daily_metrics"] = {d: dm_map[d] for d in sorted(dm_map.keys())}

    fetched_activities = []
    try:
        activities = safe_call(
            client.get_activities_by_date, start_date.isoformat(), today.isoformat()
        )
        if isinstance(activities, list):
            for act in activities:
                parsed_act = parse_maybe_json(act)
                if isinstance(parsed_act, dict):
                    fetched_activities.append(parsed_act)
    except Exception as exc:
        print(f"Waarschuwing: kon activiteiten niet ophalen ({exc})", file=sys.stderr)

    archive["activities"] = merge_activities(archive.get("activities", []), fetched_activities)

    now_iso = datetime.now(timezone.utc).isoformat()
    archive["meta"]["last_sync"] = now_iso
    if latest_sync_gmt:
        archive["meta"]["lastSyncTimestampGMT"] = latest_sync_gmt

    return archive


def save_archive(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = path.with_suffix(".json.tmp")

    with temp_path.open("w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")

    temp_path.replace(path)


def main() -> int:
    try:
        archive = load_archive(ARCHIVE_PATH)
        updated_archive = sync_garmin_data(archive)
        save_archive(ARCHIVE_PATH, updated_archive)
        print(
            f"Bijgewerkt: {ARCHIVE_PATH} "
            f"(dagen: {len(updated_archive['daily_metrics'])}, "
            f"activiteiten: {len(updated_archive['activities'])})"
        )
        return 0
    except Exception as exc:
        print(f"Fout bij bijwerken van {ARCHIVE_PATH}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())