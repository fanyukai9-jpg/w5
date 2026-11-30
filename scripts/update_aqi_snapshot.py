"""Fetch current MOENV AQI data and maintain six months of history."""

import gzip
import json
import os
import re
import sys
import time
from calendar import monthrange
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import requests


API_URL = "https://data.moenv.gov.tw/api/v2/aqx_p_432"
HISTORY_API_URL = "https://data.moenv.gov.tw/api/v2/aqx_p_488"
HISTORY_LIMIT = 48  # Keep the animation snapshots small and recent.
VIDEO_RETENTION = timedelta(hours=48)
ARCHIVE_MONTHS = 6
ARCHIVE_FIELDS = {
    "sitename", "county", "aqi", "pollutant", "status", "so2", "co", "o3",
    "pm10", "pm2.5", "no2", "windspeed", "wind_speed", "longitude",
    "latitude", "siteid", "publishtime", "datacreationdate",
}
TAIPEI = ZoneInfo("Asia/Taipei")


def extract_records(payload):
    if isinstance(payload, list):
        return payload
    if not isinstance(payload, dict):
        return None
    if isinstance(payload.get("records"), list):
        return payload["records"]
    result = payload.get("result")
    if isinstance(result, dict) and isinstance(result.get("records"), list):
        return result["records"]
    return None


def prune_history(history_dir, now):
    cutoff = now - VIDEO_RETENTION
    entries = []
    for path in history_dir.glob("*.json"):
        try:
            timestamp = datetime.strptime(path.stem, "%Y%m%dT%H%M%SZ").replace(
                tzinfo=timezone.utc
            )
        except ValueError:
            continue
        if timestamp < cutoff:
            path.unlink()
        else:
            entries.append((timestamp, path))

    entries.sort()
    for _, path in entries[:-HISTORY_LIMIT]:
        path.unlink()
    return min(len(entries), HISTORY_LIMIT)


def safe_error_detail(error, api_key):
    detail = str(error).replace(api_key, "[REDACTED]")
    return re.sub(r"(?i)(api_key=)[^&\s)]+", r"\1[REDACTED]", detail)[:500]


def request_records(url, params, api_key):
    """Fetch one API page with retries while keeping API keys out of logs."""
    for attempt in range(3):
        try:
            response = requests.get(url, params=params, timeout=(10, 45))
            if response.status_code >= 500 and attempt < 2:
                print(f"MOENV API returned HTTP {response.status_code}; retrying.")
                time.sleep(5 * (attempt + 1))
                continue
            if response.status_code != 200:
                raise RuntimeError(f"MOENV API returned HTTP {response.status_code}.")
            records = extract_records(response.json())
            if records is None:
                raise RuntimeError("MOENV API response did not contain a records list.")
            return records
        except requests.Timeout:
            if attempt == 2:
                raise RuntimeError("MOENV API request timed out after 3 attempts.") from None
            print(f"MOENV API request timed out; retrying ({attempt + 1}/3).")
            time.sleep(5 * (attempt + 1))
        except requests.RequestException as error:
            if attempt == 2:
                raise RuntimeError(
                    f"Could not reach MOENV API ({type(error).__name__}): "
                    f"{safe_error_detail(error, api_key)}"
                ) from None
            print(
                f"MOENV API request failed ({safe_error_detail(error, api_key)}); "
                f"retrying ({attempt + 1}/3)."
            )
            time.sleep(5 * (attempt + 1))
        except ValueError:
            raise RuntimeError("MOENV API returned invalid JSON.") from None
    return []


def parse_publish_time(record):
    value = next(
        (
            value
            for key, value in record.items()
            if str(key).strip().lower() in {"datacreationdate", "publishtime"}
        ),
        None,
    )
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=TAIPEI)
    return parsed.astimezone(TAIPEI)


def iter_months(start, end):
    month = start.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    last_included = end - timedelta(microseconds=1)
    last_month = last_included.replace(
        day=1, hour=0, minute=0, second=0, microsecond=0
    )
    while month <= last_month:
        yield month
        if month.month == 12:
            month = month.replace(year=month.year + 1, month=1)
        else:
            month = month.replace(month=month.month + 1)


def shift_month(month, offset):
    index = month.year * 12 + month.month - 1 + offset
    year, month_number = index // 12, index % 12 + 1
    day = min(month.day, monthrange(year, month_number)[1])
    return month.replace(year=year, month=month_number, day=day)


def save_month_archive(path, fetched_at, records):
    payload = json.dumps(
        {"fetched_at": fetched_at, "records": records},
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")
    path.write_bytes(gzip.compress(payload, mtime=0))


def load_month_archive(path):
    try:
        payload = json.loads(gzip.decompress(path.read_bytes()))
    except (OSError, ValueError, gzip.BadGzipFile):
        return []
    records = payload.get("records") if isinstance(payload, dict) else None
    return records if isinstance(records, list) else []


def record_key(record):
    row = {str(key).strip().lower(): value for key, value in record.items()}
    published = parse_publish_time(record)
    station = row.get("siteid")
    if not station and row.get("county") and row.get("sitename"):
        station = (row["county"], row["sitename"])
    if not published or not station:
        return None
    return str(station), published.isoformat()


def merge_records(*groups):
    merged = {}
    for records in groups:
        for record in records:
            if isinstance(record, dict):
                key = record_key(record)
                if key:
                    merged[key] = record
    return list(merged.values())


def fetch_history(api_key, start, end):
    """Load all hourly AQI records in the window from the historical dataset."""
    records = []
    # Include the boundary even if the API applies GR as a strict comparison.
    filter_start = start - timedelta(seconds=1)
    filters = (
        "datacreationdate,GR,"
        f"{filter_start.strftime('%Y-%m-%d %H:%M:%S')}|"
        "datacreationdate,LE,"
        f"{end.strftime('%Y-%m-%d %H:%M:%S')}"
    )
    for month in iter_months(start, end):
        offset = 0
        while True:
            page = request_records(
                HISTORY_API_URL,
                {
                    "format": "JSON",
                    "year_month": month.strftime("%Y_%m"),
                    "offset": offset,
                    "limit": 1000,
                    "sort": "DataCreationDate asc",
                    "filters": filters,
                    "api_key": api_key,
                },
                api_key,
            )
            records.extend(page)
            if len(page) < 1000:
                break
            offset += len(page)
    return records


def save_snapshot(path, snapshot):
    path.write_text(
        json.dumps(snapshot, ensure_ascii=False, separators=(",", ":")) + "\n",
        encoding="utf-8",
    )


def main(output_dir):
    api_key = os.environ.get("MOENV_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("MOENV_API_KEY is not configured in GitHub Actions secrets.")

    params = {
        "language": "zh",
        "offset": 0,
        "limit": 1000,
        "sort": "ImportDate desc",
        "format": "JSON",
        "api_key": api_key,
    }
    records = request_records(API_URL, params, api_key)
    if not records:
        raise RuntimeError("MOENV API returned no AQI records; previous snapshots were kept.")

    now = datetime.now(timezone.utc).replace(microsecond=0)
    fetched_at = now.isoformat().replace("+00:00", "Z")
    snapshot = {"fetched_at": fetched_at, "records": records}
    output_dir.mkdir(parents=True, exist_ok=True)
    history_dir = output_dir / "history"
    history_dir.mkdir(exist_ok=True)

    current_file = output_dir / "current.json"
    save_snapshot(current_file, snapshot)

    now_taipei = now.astimezone(TAIPEI)
    last_hour = now_taipei.replace(minute=0, second=0, microsecond=0)
    first_hour = last_hour - timedelta(hours=23)
    historical_records = fetch_history(api_key, first_hour, now_taipei)
    grouped = {}
    for record in historical_records:
        published_at = parse_publish_time(record)
        if published_at is None or not first_hour <= published_at <= now_taipei:
            continue
        hour = published_at.replace(minute=0, second=0, microsecond=0)
        grouped.setdefault(hour, []).append(record)

    if not grouped:
        raise RuntimeError(
            "MOENV historical AQI API returned no records for the last 24 hours; "
            "previous snapshots were kept."
        )

    # Merge current data under its actual published hour, which may lag the run time.
    live_grouped = {}
    for record in records:
        published_at = parse_publish_time(record)
        if published_at is None or not first_hour <= published_at <= now_taipei:
            continue
        hour = published_at.replace(minute=0, second=0, microsecond=0)
        live_grouped.setdefault(hour, []).append(record)
    grouped.update(live_grouped)
    for hour, hour_records in grouped.items():
        hour_utc = hour.astimezone(timezone.utc)
        history_file = history_dir / f"{hour_utc:%Y%m%dT%H0000Z}.json"
        hour_snapshot = {
            "fetched_at": hour_utc.isoformat().replace("+00:00", "Z"),
            "records": hour_records,
        }
        save_snapshot(history_file, hour_snapshot)

    retained = prune_history(history_dir, now)
    archive_dir = output_dir / "history_monthly"
    archive_dir.mkdir(exist_ok=True)
    archive_start = shift_month(now_taipei, -ARCHIVE_MONTHS).replace(microsecond=0)
    first_archive_month = archive_start.replace(day=1, hour=0, minute=0, second=0)
    current_month = now_taipei.replace(day=1, hour=0, minute=0, second=0)
    archive_months = list(iter_months(first_archive_month, now_taipei))
    for archive_file in archive_dir.glob("*.json.gz"):
        try:
            month = datetime.strptime(archive_file.stem.removesuffix(".json"), "%Y-%m")
        except ValueError:
            archive_file.unlink()
            continue
        if month.replace(tzinfo=TAIPEI) < first_archive_month:
            archive_file.unlink()

    recent_live_records = [
        record for record in records
        if (published := parse_publish_time(record)) is not None
        and first_hour <= published <= now_taipei
    ]
    for month in archive_months:
        month_start = max(month, archive_start)
        next_month = shift_month(month, 1)
        month_end = min(next_month, now_taipei)
        archive_file = archive_dir / f"{month:%Y-%m}.json.gz"
        existing_records = load_month_archive(archive_file) if archive_file.exists() else []
        needs_backfill = not archive_file.exists() or not existing_records
        needs_refresh = month.year == current_month.year and month.month == current_month.month
        fetched_records = []
        if needs_backfill:
            fetched_records = fetch_history(api_key, month_start, month_end)
        elif needs_refresh:
            fetched_records = historical_records
        month_records = [
            record for record in fetched_records + recent_live_records
            if (published := parse_publish_time(record)) is not None
            and month_start <= published < month_end
        ]
        month_records = merge_records(existing_records, month_records)
        if month_records:
            month_records = [
                {
                    key: value
                    for key, value in record.items()
                    if str(key).strip().lower() in ARCHIVE_FIELDS
                }
                for record in month_records
            ]
            save_month_archive(archive_file, fetched_at, month_records)

    # Remove the former single-file archive after migration to monthly chunks.
    (output_dir / "history.json").unlink(missing_ok=True)
    print(
        f"Saved {len(records)} current records and backfilled "
        f"{len(grouped)} recent hourly snapshots; retained {retained} video snapshots "
        f"and archived up to {ARCHIVE_MONTHS} months of history."
    )


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Usage: update_aqi_snapshot.py OUTPUT_DIRECTORY")
    try:
        main(Path(sys.argv[1]))
    except RuntimeError as error:
        print(str(error), file=sys.stderr)
        raise SystemExit(1) from None
