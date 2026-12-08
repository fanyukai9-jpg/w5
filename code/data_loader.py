import pandas as pd
import streamlit as st
import requests, gzip, json, os, threading, time
from io import BytesIO
from datetime import datetime
from zoneinfo import ZoneInfo
from concurrent.futures import ThreadPoolExecutor
from config import *

def clean(df: pd.DataFrame) -> pd.DataFrame:
    """統一欄位名稱、轉數字與時間格式，並加上區域和測站標籤。"""
    df.columns = [
        ALIASES.get(str(column).strip().lower(), str(column).strip().lower())
        for column in df.columns
    ]
    if df.columns.has_duplicates:
        # Historical and current datasets use aliases such as windspeed/wind_speed
        # and datacreationdate/publishtime; combine their non-null values.
        df = df.T.groupby(level=0, sort=False).first().T

    for column in NUMERIC:
        if column in df.columns:
            df[column] = pd.to_numeric(df[column], errors="coerce").astype("float32")

    if "publishtime" in df.columns:
        df["publishtime"] = pd.to_datetime(
            df["publishtime"],
            errors="coerce",
        )

    if {"county", "sitename"} <= set(df.columns):
        df["region"] = df["county"].map(COUNTY_TO_REGION).fillna("其他")
        df["station"] = df["county"] + " " + df["sitename"]

    return df


def compact_observations(data: pd.DataFrame) -> pd.DataFrame:
    """Reduce repeated station labels and numeric columns in long history frames."""
    for column in ("county", "sitename", "station", "region", "status", "pollutant", "siteid"):
        if column in data.columns:
            data[column] = data[column].astype("category")
    for column in NUMERIC:
        if column in data.columns and data[column].dtype != "float32":
            data[column] = pd.to_numeric(data[column], errors="coerce").astype("float32")
    return data


def taipei_naive_timestamp(value):
    timestamp = pd.Timestamp(value)
    if pd.isna(timestamp):
        return pd.NaT
    if timestamp.tzinfo is not None:
        return timestamp.tz_convert("Asia/Taipei").tz_localize(None)
    return timestamp


@st.cache_data(ttl=300, show_spinner="向環境部抓取最新資料…")
def load_live(api_key: str):
    """抓取最近 1000 筆資料，並回傳資料與抓取時間。"""
    params = {
        "language": "zh",
        "offset": 0,
        "limit": 1000,
        "sort": "ImportDate desc",
        "format": "JSON",
        "api_key": api_key,
    }
    response = requests.get(API_URL, params=params, timeout=20)

    try:
        payload = response.json()
    except ValueError:
        body = response.text.strip()
        if "API KEY" in body.upper() and ("不存在" in body or "失效" in body):
            raise RuntimeError(
                "環境部拒絕此 API 金鑰。請確認它是環境部資料開放平台核發的會員 API Key。"
            )
        content_type = response.headers.get("content-type", "未知格式")
        preview = body[:160] or "空白回應"
        raise RuntimeError(
            f"環境部回傳非 JSON 資料（HTTP {response.status_code}，"
            f"{content_type}）：{preview}"
        )

    if response.status_code != 200:
        raise RuntimeError(f"環境部 API 回傳 HTTP {response.status_code}：{payload}")

    if isinstance(payload, list):
        records = payload
    else:
        records = None
    if records is None and isinstance(payload, dict):
        result = payload.get("result")
        if isinstance(result, dict):
            records = result.get("records")
        if records is None:
            records = payload.get("records")
    if not records:
        detail = (
            payload.get("message")
            or payload.get("error")
            or payload.get("result")
            if isinstance(payload, dict)
            else payload
        )
        raise RuntimeError(f"API 沒有回傳資料：{str(detail)[:160]}")

    df = clean(pd.DataFrame(records))
    return deduplicate_observations(df), datetime.now(ZoneInfo("Asia/Taipei"))


@st.cache_data(ttl=300, show_spinner="載入 GitHub Actions 空品快照…")
def load_snapshot(url: str):
    """從公開的 GitHub 資料分支讀取最近一次排程快照。"""
    response = requests.get(url, timeout=15)
    if response.status_code == 404:
        raise FileNotFoundError("GitHub Actions 尚未建立空品資料快照。")
    if response.status_code != 200:
        raise RuntimeError(
            f"GitHub 快照回傳 HTTP {response.status_code}，請確認資料分支。"
        )

    try:
        payload = response.json()
    except ValueError as error:
        raise RuntimeError("GitHub 快照不是有效的 JSON。") from error

    records = payload.get("records") if isinstance(payload, dict) else None
    fetched_at = payload.get("fetched_at") if isinstance(payload, dict) else None
    if not isinstance(records, list) or not records or not fetched_at:
        raise RuntimeError("GitHub 快照缺少 records 或 fetched_at。")

    df = clean(pd.DataFrame(records))
    fetched = datetime.fromisoformat(str(fetched_at))
    if fetched.tzinfo is None:
        fetched = fetched.replace(tzinfo=ZoneInfo("Asia/Taipei"))
    return deduplicate_observations(df), fetched.astimezone(ZoneInfo("Asia/Taipei"))


@st.cache_data(ttl=900, show_spinner=False)
def load_history_month(base_url: str, month_name: str):
    """Load and cache one compressed archive month."""
    try:
        response = requests.get(f"{base_url}/{month_name}.json.gz", timeout=60)
    except requests.RequestException:
        return pd.DataFrame(), False
    if response.status_code != 200:
        return pd.DataFrame(), False

    blob = response.content
    frames = []

    def append_records(records):
        if records is None or len(records) == 0:
            return
        month_frame = clean(
            records
            if isinstance(records, pd.DataFrame)
            else pd.DataFrame.from_records(records)
        )
        frames.append(compact_observations(month_frame))

    try:
        stream = gzip.GzipFile(fileobj=BytesIO(blob), mode="rb")
        prefix = stream.read(256)
        stream.seek(0)
    except OSError:
        return pd.DataFrame(), False

    try:
        if b'"records"' in prefix:
            text = gzip.decompress(blob).decode("utf-8")
            records_start = text.index("[", text.index('"records"')) + 1
            decoder = json.JSONDecoder()
            position = records_start
            batch = []
            while position < len(text):
                while position < len(text) and text[position] in " \r\n\t,":
                    position += 1
                if position >= len(text) or text[position] == "]":
                    break
                record, position = decoder.raw_decode(text, position)
                batch.append(record)
                if len(batch) == 10000:
                    append_records(batch)
                    batch = []
            append_records(batch)
        else:
            for chunk in pd.read_json(stream, lines=True, chunksize=10000):
                append_records(chunk)
    except (OSError, ValueError, KeyError):
        stream.close()
        return pd.DataFrame(), False
    finally:
        stream.close()

    if not frames:
        return pd.DataFrame(), True
    month_data = compact_observations(
        pd.concat(frames, ignore_index=True, copy=False)
    )
    month_data["publishtime"] = month_data["publishtime"].map(
        taipei_naive_timestamp
    )
    return compact_observations(deduplicate_observations(month_data)), True


def load_history(base_url: str, start, end):
    """Load only the archive months intersecting a requested range, reusing cached months."""
    now = pd.Timestamp.now(tz=ZoneInfo("Asia/Taipei")).tz_localize(None)
    cutoff = now - pd.DateOffset(months=6)
    start = max(taipei_naive_timestamp(start), cutoff)
    end = min(taipei_naive_timestamp(end), now)
    if start > end:
        return pd.DataFrame(), 0, 0

    month_names = pd.period_range(
        start=start.to_period("M"), end=end.to_period("M"), freq="M"
    ).strftime("%Y-%m").tolist()
    with ThreadPoolExecutor(max_workers=min(7, len(month_names))) as executor:
        month_results = list(
            executor.map(
                lambda month_name: load_history_month(base_url, month_name),
                month_names,
            )
        )

    failed_months = sum(not succeeded for _, succeeded in month_results)
    frames = [frame for frame, succeeded in month_results if succeeded and not frame.empty]
    if not frames:
        return pd.DataFrame(), failed_months, len(month_names)

    history = pd.concat(frames, ignore_index=True, copy=False)
    history = history[history["publishtime"].between(start, end)]
    return (
        compact_observations(deduplicate_observations(history)),
        failed_months,
        len(month_names),
    )


def deduplicate_observations(data: pd.DataFrame, keep: str = "last") -> pd.DataFrame:
    """Keep one row per station and publish time, even when siteid is absent."""
    if "publishtime" not in data.columns:
        return data
    if {"county", "sitename"} <= set(data.columns):
        station_columns = ["county", "sitename"]
        if "siteid" in data.columns and data["siteid"].notna().all():
            station_columns = ["siteid"]
    elif "siteid" in data.columns:
        station_columns = ["siteid"]
    else:
        return data
    return data.drop_duplicates([*station_columns, "publishtime"], keep=keep)


def validate_observations(data: pd.DataFrame) -> pd.DataFrame:
    """Check fields needed by the dashboard and supply optional display fields."""
    missing = [column for column in REQUIRED if column not in data.columns]
    if missing:
        raise ValueError(f"資料缺少必要欄位：{', '.join(missing)}")
    if data["publishtime"].isna().all():
        raise ValueError("資料沒有有效的發布時間。")

    if "status" not in data.columns:
        data["status"] = "資料未提供"
        missing_status = pd.Series(True, index=data.index)
    else:
        status_text = data["status"].astype("string").str.strip()
        missing_status = status_text.isna() | status_text.str.lower().isin(
            {"", "none", "nan", "null", "<na>", "資料未提供"}
        )
        data["status"] = status_text.mask(missing_status, "資料未提供")

    # Some station feeds use AQI 0 together with a missing status as a placeholder.
    # Keep the station and its distance, but exclude the invalid AQI from summaries.
    missing_aqi_placeholder = missing_status & data["aqi"].eq(0)
    data.loc[missing_aqi_placeholder, "aqi"] = float("nan")
    if data["aqi"].isna().all():
        raise ValueError("資料沒有有效的 AQI 數值。")

    if "pollutant" not in data.columns:
        data["pollutant"] = pd.NA
    return data


def secret_key() -> str:
    """讀取 Streamlit secrets 裡的環境部 API 金鑰。"""
    try:
        return st.secrets.get("MOENV_API_KEY", "")
    except Exception:
        return ""



def normalize(data):
    data = validate_observations(data.copy())
    data["publishtime"] = data["publishtime"].map(taipei_naive_timestamp)
    data = data.dropna(subset=["publishtime", "county", "sitename"])
    data["county"] = data["county"].astype(str).str.replace("台", "臺")
    data["station"] = data["county"] + " " + data["sitename"].astype(str)
    data["region"] = data["county"].map(COUNTY_TO_REGION).fillna("其他")
    return data.drop_duplicates(["station", "publishtime"], keep="last").sort_values("publishtime")

@st.cache_data
def load_history_data(version=None):
    return normalize(clean(pd.read_csv(HISTORY_DATA_PATH)))

def load_current_data():
    data = load_history_data(HISTORY_DATA_PATH.stat().st_mtime_ns)
    return data[data.publishtime == data.publishtime.max()].copy()

REFRESH_COOLDOWN_SECONDS = 300


@st.cache_resource
def _refresh_gate():
    """全站共用的冷卻狀態（cache_resource 會被所有使用者共用）。"""
    return {"last": 0.0, "lock": threading.Lock()}


def clear_remote_cache() -> bool:
    """手動更新：全站每 5 分鐘最多清一次即時資料快取。

    st.cache_data 是所有訪客共用的，若不限制，任何人都能一直清快取，
    讓伺服器反覆打環境部 API（消耗金鑰額度）並重新下載歷史資料。
    歷史月份快取本身有 ttl，這裡不清。
    """
    gate = _refresh_gate()
    with gate["lock"]:
        now = time.monotonic()
        if gate["last"] and now - gate["last"] < REFRESH_COOLDOWN_SECONDS:
            return False
        gate["last"] = now
    load_live.clear()
    load_snapshot.clear()
    return True

def load_recent_data():
    key = secret_key() or os.getenv("MOENV_API_KEY", "")
    errors = []
    for source, fn, arg in [("環境部即時 API", load_live, key), ("GitHub Actions 快照", load_snapshot, AQI_SNAPSHOT_URL)]:
        if not arg:
            continue
        try:
            data, fetched = fn(arg)
            data = normalize(data)
            try:
                recent, _ = load_snapshot(AQI_RECENT_URL)
                data = normalize(pd.concat([normalize(recent), data], ignore_index=True))
            except Exception:
                errors.append("近期快照無法讀取，近期資料可能不完整。")
            st.session_state["_last_good_aqi"] = (data, fetched, source)
            return data, fetched, source, errors
        except Exception:
            errors.append(source + "無法取得有效資料。")
    last = st.session_state.get("_last_good_aqi")
    if last is not None:
        return last[0], last[1], "沿用上次成功資料", errors
    return load_history_data(HISTORY_DATA_PATH.stat().st_mtime_ns), None, "本地備援 CSV（非即時）", errors

def query_history(recent, start, end):
    archive, failed, total = load_history(AQI_HISTORY_URL, start, end)
    frames = [recent]
    if not archive.empty:
        frames.insert(0, normalize(archive))
    data = normalize(pd.concat(frames, ignore_index=True))
    return data[data.publishtime.between(start, end)], failed, total
