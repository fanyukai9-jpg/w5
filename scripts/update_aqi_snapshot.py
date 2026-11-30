"""Fetch MOENV AQI data and retain at most 48 hourly snapshots."""

import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


API_URL = "https://data.moenv.gov.tw/api/v2/aqx_p_488"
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


def main(output_dir):
    api_key = os.environ.get("MOENV_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("MOENV_API_KEY is not configured in GitHub Actions secrets.")

    params = urlencode(
        {"language": "zh", "offset": 0, "limit": 1000, "api_key": api_key}
    )
    request = Request(
        f"{API_URL}?{params}",
        headers={"User-Agent": "w5-aqi-snapshot/1.0"},
    )
    try:
        with urlopen(request, timeout=30) as response:
            payload = json.load(response)
    except HTTPError as error:
        raise RuntimeError(f"MOENV API returned HTTP {error.code}.") from None
    except URLError as error:
        raise RuntimeError(f"Could not reach MOENV API ({type(error.reason).__name__}).") from None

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
