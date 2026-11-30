"""Fetch current MOENV AQI data and backfill 24 hours of history."""

import json
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import requests


API_URL = "https://data.moenv.gov.tw/api/v2/aqx_p_432"
HISTORY_API_URL = "https://data.moenv.gov.tw/api/v2/aqx_p_488"
HISTORY_LIMIT = 48
RETENTION = timedelta(hours=48)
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
    cutoff = now - RETENTION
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
    last_month = end.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    while month <= last_month:
        yield month
        if month.month == 12:
            month = month.replace(year=month.year + 1, month=1)
        else:
            month = month.replace(month=month.month + 1)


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
    combined_history = []
    for history_file in sorted(history_dir.glob("*.json")):
        try:
            history_snapshot = json.loads(history_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        file_records = history_snapshot.get("records")
        if isinstance(file_records, list):
            combined_history.extend(file_records)
    save_snapshot(
        output_dir / "history.json",
        {"fetched_at": fetched_at, "records": combined_history},
    )
    print(
        f"Saved {len(records)} current records and backfilled "
        f"{len(grouped)} hourly snapshots; retained {retained} snapshots "
        f"({len(combined_history)} history records)."
    )


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Usage: update_aqi_snapshot.py OUTPUT_DIRECTORY")
    try:
        main(Path(sys.argv[1]))
    except RuntimeError as error:
        print(str(error), file=sys.stderr)
        raise SystemExit(1) from None
