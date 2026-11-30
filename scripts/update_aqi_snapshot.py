"""Fetch MOENV AQI data and retain at most 48 hourly snapshots."""

import json
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests


API_URL = "https://data.moenv.gov.tw/api/v2/aqx_p_432"
HISTORY_LIMIT = 48
RETENTION = timedelta(hours=48)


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
    payload = None
    for attempt in range(3):
        try:
            response = requests.get(API_URL, params=params, timeout=(10, 45))
            if response.status_code >= 500 and attempt < 2:
                print(f"MOENV API returned HTTP {response.status_code}; retrying.")
                time.sleep(5 * (attempt + 1))
                continue
            if response.status_code != 200:
                raise RuntimeError(f"MOENV API returned HTTP {response.status_code}.")
            payload = response.json()
            break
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

    records = extract_records(payload)
    if not records:
        raise RuntimeError("MOENV API returned no AQI records; previous snapshots were kept.")

    now = datetime.now(timezone.utc).replace(microsecond=0)
    fetched_at = now.isoformat().replace("+00:00", "Z")
    snapshot = {"fetched_at": fetched_at, "records": records}
    output_dir.mkdir(parents=True, exist_ok=True)
    history_dir = output_dir / "history"
    history_dir.mkdir(exist_ok=True)

    current_file = output_dir / "current.json"
    current_file.write_text(
        json.dumps(snapshot, ensure_ascii=False, separators=(",", ":")) + "\n",
        encoding="utf-8",
    )

    hour = now.replace(minute=0, second=0, microsecond=0)
    history_file = history_dir / f"{hour:%Y%m%dT%H0000Z}.json"
    history_file.write_text(
        json.dumps(snapshot, ensure_ascii=False, separators=(",", ":")) + "\n",
        encoding="utf-8",
    )
    retained = prune_history(history_dir, now)
    print(f"Saved {len(records)} records; retained {retained} hourly snapshots.")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Usage: update_aqi_snapshot.py OUTPUT_DIRECTORY")
    try:
        main(Path(sys.argv[1]))
    except RuntimeError as error:
        print(str(error), file=sys.stderr)
        raise SystemExit(1) from None
