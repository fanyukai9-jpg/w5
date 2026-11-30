"""臺灣空氣品質監測
資料：環境部 AQI 即時測站 API。
執行：streamlit run app.py
"""

import base64
import gzip
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
import json
from html import escape
from math import asin, ceil, cos, log, pi, radians, sin, sqrt, tan
from pathlib import Path
from datetime import datetime, time
from zoneinfo import ZoneInfo
import pandas as pd
import requests
import streamlit as st
import altair as alt
from streamlit_autorefresh import st_autorefresh

try:
    import pydeck as pdk
except ImportError:  # 沒有 pydeck 就退回 st.map
    pdk = None


API_URL = "https://data.moenv.gov.tw/api/v2/aqx_p_432"
AQI_SNAPSHOT_URL = "https://raw.githubusercontent.com/fanyukai9-jpg/w5/aqi-data/current.json"
AQI_HISTORY_URL = "https://raw.githubusercontent.com/fanyukai9-jpg/w5/aqi-data/history_monthly"
AQI_RECENT_URL = "https://raw.githubusercontent.com/fanyukai9-jpg/w5/aqi-data/recent.json"
HERO_IMAGE_PATH = Path(__file__).with_name("assets") / "clouds.jpg"

st.set_page_config(
    page_title="呼吸地圖｜即時空品與歷史變化",
    page_icon="🌫️",
    layout="wide",
)


@st.cache_data
def hero_image_data_uri() -> str:
    image_data = base64.b64encode(HERO_IMAGE_PATH.read_bytes()).decode("ascii")
    return f"data:image/jpeg;base64,{image_data}"

location_component = st.components.v2.component(
    name="air_quality_device_locator",
    html=(
        '<div id="location-status" role="status">正在取得裝置位置…</div>'
        '<button id="locate-device" hidden>重新定位</button>'
    ),
    css="""
    #location-status { margin: .25rem 0; color: var(--text-color); font-size: .82rem; }
    button {
        border: 1px solid var(--st-primary-color);
        border-radius: 0.5rem;
        padding: 0.45rem 0.8rem;
        color: white;
        background: var(--st-primary-color);
        font: inherit;
        font-weight: 650;
        cursor: pointer;
        box-shadow: 0 2px 8px rgba(0, 0, 0, .12);
    }
    button:not([hidden]) { display: inline-block; }
    button:disabled { opacity: 0.65; cursor: wait; }
    """,
    js="""
    export default function({ parentElement, setStateValue, data }) {
        const deviceButton = parentElement.querySelector("#locate-device");
        const status = parentElement.querySelector("#location-status");
        const requestKey = "__airQualityDeviceLocationRequested";

        const showError = (message) => {
            status.textContent = `無法取得裝置位置：${message}`;
            setStateValue("error", {message});
            deviceButton.disabled = false;
            deviceButton.hidden = false;
            deviceButton.textContent = "重試裝置定位";
        };

        const requestLocation = () => {
            if (!navigator.geolocation) {
                showError("此瀏覽器不支援裝置定位。請使用 Safari 或 Chrome。");
                return;
            }
            window[requestKey] = true;
            deviceButton.disabled = true;
            deviceButton.hidden = true;
            status.textContent = "正在取得裝置位置，完成後會顯示你附近的 AQI…";
            try {
                navigator.geolocation.getCurrentPosition(
                    ({coords}) => {
                        window[requestKey] = false;
                        deviceButton.disabled = false;
                        deviceButton.hidden = false;
                        deviceButton.textContent = "重新定位";
                        status.textContent = "已取得裝置位置，正在顯示你附近的 AQI。";
                        setStateValue("error", null);
                        setStateValue("location", {
                            latitude: coords.latitude,
                            longitude: coords.longitude,
                            accuracy: coords.accuracy,
                            requestedAt: Date.now(),
                            source: "device",
                        });
                    },
                    (error) => {
                        const messages = {
                            1: "瀏覽器拒絕提供裝置位置。",
                            2: "裝置目前無法取得座標。",
                            3: "裝置定位逾時。請用 Safari 或 Chrome 直接開啟頁面再試。",
                        };
                        window[requestKey] = false;
                        showError(messages[error.code] || error.message || "裝置定位失敗。");
                    },
                    {enableHighAccuracy: true, timeout: 60000, maximumAge: 30000}
                );
            } catch (error) {
                window[requestKey] = false;
                showError("無法啟動裝置定位，請使用 Safari 或 Chrome 重試。");
            }
        };

        deviceButton.onclick = requestLocation;
        if (data?.located) {
            window[requestKey] = false;
            status.textContent = "已使用裝置位置顯示附近 AQI。";
            deviceButton.hidden = false;
            deviceButton.disabled = false;
            deviceButton.textContent = "重新定位";
        } else if (data?.error?.message) {
            status.textContent = `無法取得裝置位置：${data.error.message}`;
            deviceButton.hidden = false;
            deviceButton.disabled = false;
            deviceButton.textContent = "重試裝置定位";
        } else if (!window[requestKey]) {
            requestLocation();
        }
    }
    """,
)

map_scroll_keeper = st.components.v2.component(
    name="air_quality_map_scroll_keeper",
    html="",
    css=":host { display: none !important; }",
    js="""
    export default function({ data }) {
        const key = "__airQualityMapScrollKeeper";
        const keeper = window[key] || (window[key] = {
            scrollY: window.scrollY,
            userIntentUntil: 0,
            userAction: 0,
            listening: false,
            restoring: false,
        });

        if (data?.mode === "watch" && !keeper.listening) {
            const markUserIntent = () => {
                keeper.userIntentUntil = Date.now() + 1200;
                keeper.userAction += 1;
            };
            window.addEventListener("wheel", markUserIntent, {passive: true});
            window.addEventListener("touchstart", markUserIntent, {passive: true});
            window.addEventListener("pointerdown", markUserIntent, {passive: true});
            window.addEventListener("keydown", (event) => {
                if (["ArrowUp", "ArrowDown", "PageUp", "PageDown", "Home", "End", " "].includes(event.key)) {
                    markUserIntent();
                }
            });
            window.addEventListener("scroll", () => {
                if (!keeper.restoring && Date.now() <= keeper.userIntentUntil) {
                    keeper.scrollY = window.scrollY;
                }
            }, {passive: true});
            keeper.listening = true;
        }

        if (data?.mode === "restore") {
            const savedScrollY = keeper.scrollY;
            const userActionAtStart = keeper.userAction;
            const restore = () => {
                if (keeper.userAction !== userActionAtStart) return;
                keeper.restoring = true;
                window.scrollTo(0, savedScrollY);
                requestAnimationFrame(() => {
                    if (keeper.userAction === userActionAtStart) {
                        window.scrollTo(0, savedScrollY);
                    }
                    keeper.restoring = false;
                });
            };
            requestAnimationFrame(restore);
            window.setTimeout(restore, 80);
        }
    };
    """,
)

map_scroll_keeper(data={"mode": "watch"}, key="map_scroll_keeper_watch")

ALIASES = {
    "pm2.5": "pm25",
    "pm2_5": "pm25",
    "pm2.5_avg": "pm25_avg",
    "pm2_5_avg": "pm25_avg",
    "windspeed": "wind_speed",
    "winddirec": "wind_direc",
    "datacreationdate": "publishtime",
}

REQUIRED = ["sitename", "county", "aqi", "latitude", "longitude", "publishtime"]
NUMERIC = [
    "aqi", "pm25", "pm10", "o3", "no2", "so2", "co",
    "wind_speed", "latitude", "longitude",
]

LABELS = {
    "aqi": "AQI",
    "pm25": "PM2.5",
    "pm10": "PM10",
    "o3": "臭氧 O₃",
    "no2": "二氧化氮 NO₂",
    "so2": "二氧化硫 SO₂",
    "co": "一氧化碳 CO",
    "wind_speed": "風速",
}

REGIONS = {
    "北部": ["基隆市", "臺北市", "新北市", "桃園市", "新竹市", "新竹縣"],
    "中部": ["苗栗縣", "臺中市", "彰化縣", "南投縣", "雲林縣"],
    "南部": ["嘉義市", "嘉義縣", "臺南市", "高雄市", "屏東縣"],
    "東部": ["宜蘭縣", "花蓮縣", "臺東縣"],
    "離島": ["澎湖縣", "金門縣", "連江縣"],
}

# 臺灣本島縣市相鄰關係；離島只關聯自身。
COUNTY_NEIGHBORS = {
    "基隆市": ["新北市"],
    "臺北市": ["新北市"],
    "新北市": ["基隆市", "臺北市", "桃園市", "宜蘭縣"],
    "桃園市": ["新北市", "新竹縣"],
    "新竹市": ["新竹縣"],
    "新竹縣": ["桃園市", "新竹市", "苗栗縣"],
    "苗栗縣": ["新竹縣", "臺中市"],
    "臺中市": ["苗栗縣", "彰化縣", "南投縣", "花蓮縣"],
    "彰化縣": ["臺中市", "南投縣", "雲林縣"],
    "南投縣": ["臺中市", "彰化縣", "雲林縣", "嘉義縣", "高雄市", "花蓮縣"],
    "雲林縣": ["彰化縣", "南投縣", "嘉義縣"],
    "嘉義市": ["嘉義縣"],
    "嘉義縣": ["雲林縣", "南投縣", "嘉義市", "臺南市", "高雄市"],
    "臺南市": ["嘉義縣", "高雄市"],
    "高雄市": ["臺南市", "嘉義縣", "南投縣", "臺東縣", "屏東縣"],
    "屏東縣": ["高雄市", "臺東縣"],
    "宜蘭縣": ["新北市", "花蓮縣"],
    "花蓮縣": ["宜蘭縣", "臺中市", "南投縣", "臺東縣"],
    "臺東縣": ["花蓮縣", "高雄市", "屏東縣"],
}

COUNTY_TO_REGION = {
    county: region
    for region, counties in REGIONS.items()
    for county in counties
}

STATUS_ORDER = [
    "良好",
    "普通",
    "對敏感族群不健康",
    "對所有族群不健康",
    "非常不健康",
    "危害",
]

AQI_STEPS = [
    (50, (0, 176, 80)),
    (100, (255, 212, 0)),
    (150, (255, 126, 0)),
    (200, (230, 0, 0)),
    (300, (143, 63, 151)),
]
AQI_CATEGORIES = [
    ("good", 0, 50, "🟢", "#00b050", "0–50", "良好"),
    ("moderate", 50, 100, "🟡", "#ffd400", "51–100", "普通"),
    ("sensitive", 100, 150, "🟠", "#ff7e00", "101–150", "對敏感族群不健康"),
    ("unhealthy", 150, 200, "🔴", "#e60000", "151–200", "對所有族群不健康"),
    ("very_unhealthy", 200, 300, "🟣", "#8f3f97", "201–300", "非常不健康"),
    ("hazardous", 300, None, "🟤", "#7e0023", ">300", "危害"),
]

GRAY = (153, 153, 153)
MAROON = (126, 0, 35)

# ---------- 資料 ----------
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


def rgb_for(metric: str, value: float, low: float, high: float):
    """依指標數值計算地圖標記顏色。"""
    if pd.isna(value):
        return GRAY

    if metric == "aqi":
        for limit, color in AQI_STEPS:
            if value <= limit:
                return color
        return MAROON

    ratio = 0.0 if high == low else min(
        1,
        max(0, (value - low) / (high - low)),
    )

    return (
        int(255 * min(1, 2 * ratio)),
        int(255 * min(1, 2 * (1 - ratio))),
        40,
    )


def advice(value: float) -> str:
    """依 AQI 提供簡短建議。"""
    if pd.isna(value):
        return "目前沒有 AQI 數值。"
    if value <= 50:
        return "空氣品質良好，適合正常戶外活動。"
    if value <= 100:
        return "空氣品質普通，極少數非常敏感的人可能略受影響。"
    if value <= 150:
        return (
            "敏感族群（氣喘、心肺疾病患者、老人與孩童）"
            "應減少長時間或劇烈的戶外活動。"
        )
    if value <= 200:
        return (
            "一般民眾也應減少戶外活動，敏感族群建議避免外出，"
            "外出可考慮配戴口罩。"
        )

    return "空氣品質很差，建議留在室內並減少戶外活動。"


def save_map_aqi_level():
    st.session_state["map_aqi_level_filter_saved"] = st.session_state[
        "map_aqi_level_filter"
    ]


def render_aqi_level_filter():
    """Show a single, explicit selector for the map's AQI grade."""
    labels = {"all": "全部分級"}
    options = ["all"]
    for key, _, _, icon, _, range_label, label in AQI_CATEGORIES:
        options.append(key)
        labels[key] = f"{icon} {range_label}｜{label}"
    if "map_aqi_level_filter_saved" not in st.session_state:
        st.session_state["map_aqi_level_filter_saved"] = st.session_state.get(
            "map_aqi_level_filter", "all"
        )
    st.session_state["map_aqi_level_filter"] = st.session_state[
        "map_aqi_level_filter_saved"
    ]
    st.selectbox(
        "地圖 AQI 分級",
        options,
        format_func=labels.get,
        key="map_aqi_level_filter",
        on_change=save_map_aqi_level,
        help="選擇一級後，地圖只顯示該級測站；全部分級仍套用左側門檻與狀態篩選。",
    )


def render_map_legend():
    """Explain AQI marker colors, marker sizes, and the current-location dot."""
    items = []
    for _, _, _, _, color, range_label, label in AQI_CATEGORIES:
        items.append(
            "<span style='display:inline-flex;align-items:center;gap:.35rem;"
            "padding:.3rem .5rem;border:1px solid rgba(128,128,128,.25);"
            "border-radius:8px;font-size:.76rem;line-height:1.25'>"
            f"<i style='width:11px;height:11px;flex:0 0 11px;border-radius:50%;"
            f"background:{color};border:1px solid rgba(0,0,0,.18)'></i>"
            f"<span><b>{range_label}</b> {label}</span></span>"
        )
    items.append(
        "<span style='display:inline-flex;align-items:center;gap:.35rem;"
        "padding:.3rem .5rem;border:1px solid rgba(128,128,128,.25);"
        "border-radius:8px;font-size:.76rem;line-height:1.25'>"
        "<i style='width:10px;height:10px;flex:0 0 10px;border-radius:50%;"
        "background:#1769ff;border:2px solid #fff;"
        "box-shadow:0 0 0 1px #1769ff'></i><span>你的位置</span></span>"
    )
    items.append(
        "<span style='display:inline-flex;align-items:center;"
        "padding:.3rem .5rem;font-size:.76rem;line-height:1.25'>"
        "測站點越大，AQI 數值越高</span>"
    )
    st.html(
        "<div aria-label='地圖圖例' style='display:flex;flex-wrap:wrap;"
        f"gap:.35rem;margin:.3rem 0 .8rem'>{''.join(items)}</div>"
    )


def draw_map(
    data: pd.DataFrame,
    metric: str,
    low: float,
    high: float,
    slot,
    zoom: float = 6.4,
    center: tuple[float, float] = (23.7, 121.0),
    highlighted_counties: list[str] | None = None,
    focused_county: str | None = None,
    selectable: bool = True,
    location: dict | None = None,
):
    """繪製測站地圖，並在可用時標出目前裝置位置。"""
    data = data.dropna(subset=["latitude", "longitude"]).copy()

    colors = [rgb_for(metric, value, low, high) for value in data[metric]]

    alpha = 32 if focused_county else 210
    data["rgba"] = [
        [*color, 255 if focused_county and county == focused_county else alpha]
        for color, county in zip(colors, data["county"])
    ]
    data["hex"] = ["#%02x%02x%02x" % color for color in colors]
    data["val"] = (
        data[metric]
        .round(1)
        .astype(object)
        .where(data[metric].notna(), "無資料")
    )
    ratio = (
        (data[metric] - low).div(high - low).clip(0, 1).fillna(0.5)
        if high != low
        else pd.Series(0.5, index=data.index)
    )
    data["radius_m"] = 2500 + ratio * 6500
    data["size_m"] = 100 + ratio * 900

    if pdk is None:
        fallback_data = data.copy()
        if location:
            fallback_data = pd.concat(
                [
                    fallback_data,
                    pd.DataFrame(
                        [
                            {
                                "latitude": float(location["latitude"]),
                                "longitude": float(location["longitude"]),
                                "hex": "#1769ff",
                                "size_m": 1800,
                            }
                        ]
                    ),
                ],
                ignore_index=True,
            )
        slot.map(
            fallback_data,
            latitude="latitude",
            longitude="longitude",
            color="hex",
            size="size_m",
            zoom=round(zoom),
        )
        return

    layers = []
    if not data.empty:
        layers.append(
            pdk.Layer(
                "ScatterplotLayer",
                data=data[
                    [
                        "sitename", "county", "status", "latitude", "longitude",
                        "rgba", "val", "radius_m",
                    ]
                ],
                get_position="[longitude, latitude]",
                get_fill_color="rgba",
                get_radius="radius_m",
                radius_min_pixels=5,
                radius_max_pixels=16,
                pickable=True,
                id="aqi-stations",
            )
        )

    location_layers = []
    if location:
        location_point = {
            "latitude": float(location["latitude"]),
            "longitude": float(location["longitude"]),
        }
        location_layers.append(
            pdk.Layer(
                "ScatterplotLayer",
                data=[location_point],
                get_position="[longitude, latitude]",
                get_fill_color=[23, 105, 255, 255],
                get_line_color=[255, 255, 255, 255],
                get_radius=350,
                radius_min_pixels=7,
                radius_max_pixels=9,
                line_width_min_pixels=2,
                stroked=True,
                filled=True,
                pickable=False,
                id="device-location",
            )
        )
        location_layers.append(
            pdk.Layer(
                "TextLayer",
                data=[{**location_point, "label": "你的位置"}],
                get_position="[longitude, latitude]",
                get_text="label",
                get_size=12,
                get_color=[255, 255, 255, 255],
                get_pixel_offset=[0, -15],
                get_text_anchor="middle",
                get_alignment_baseline="bottom",
                font_family="Arial",
                outline_width=2,
                outline_color=[15, 23, 42, 255],
                pickable=False,
                id="device-location-label",
            )
        )

    boundary_features = load_county_boundaries()
    highlighted = set(highlighted_counties or [])
    boundary_layers = []
    if focused_county:
        dim_features = [
            feature for feature in boundary_features
            if feature.get("properties", {}).get("COUNTYNAME") != focused_county
        ]
        if dim_features:
            boundary_layers.append(
                pdk.Layer(
                    "GeoJsonLayer",
                    data={"type": "FeatureCollection", "features": dim_features},
                    id="dim-unselected-counties",
                    stroked=False,
                    filled=True,
                    get_fill_color=[18, 18, 22, 175],
                    pickable=False,
                )
            )
    if boundary_features:
        boundary_layers.append(
            pdk.Layer(
                "PolygonLayer",
                data=county_polygon_data(),
                id="county-boundaries",
                stroked=False,
                filled=True,
                get_polygon="polygon",
                get_fill_color=[0, 0, 0, 1],
                pickable=True,
                auto_highlight=True,
            )
        )
        boundary_layers.append(
            pdk.Layer(
                "GeoJsonLayer",
                data={"type": "FeatureCollection", "features": boundary_features},
                id="county-outline",
                stroked=True,
                filled=False,
                get_line_color=[170, 180, 188, 155],
                line_width_min_pixels=0.8,
                pickable=False,
            )
        )
    highlighted_features = [
        feature for feature in boundary_features
        if feature.get("properties", {}).get("COUNTYNAME") in highlighted
    ]
    if highlighted_features:
        boundary_layers.append(
            pdk.Layer(
                "GeoJsonLayer",
                data={"type": "FeatureCollection", "features": highlighted_features},
                id="nearby-county-outline",
                stroked=True,
                filled=False,
                get_line_color=[255, 255, 255, 255],
                line_width_min_pixels=3,
                pickable=False,
            )
        )
    if focused_county:
        focused_features = [
            feature for feature in boundary_features
            if feature.get("properties", {}).get("COUNTYNAME") == focused_county
        ]
        if focused_features:
            focused_polygons = [
                polygon for polygon in county_polygon_data()
                if polygon["county"] == focused_county
            ]
            boundary_layers.append(
                pdk.Layer(
                    "PolygonLayer",
                    data=focused_polygons,
                    id="focused-county-toggle",
                    stroked=False,
                    filled=True,
                    get_polygon="polygon",
                    get_fill_color=[0, 0, 0, 1],
                    pickable=True,
                    auto_highlight=True,
                )
            )
            boundary_layers.append(
                pdk.Layer(
                    "GeoJsonLayer",
                    data={"type": "FeatureCollection", "features": focused_features},
                    id="focused-county-outline",
                    stroked=True,
                    filled=False,
                    get_line_color=[255, 255, 255, 255],
                    line_width_min_pixels=4,
                    pickable=False,
                )
            )

    deck = pdk.Deck(
        layers=[*boundary_layers, *layers, *location_layers],
        views=[
            pdk.View(
                type="MapView",
                controller={
                    "dragPan": False,
                    "dragRotate": False,
                    "scrollZoom": True,
                    "doubleClickZoom": False,
                    "touchZoom": True,
                    "touchRotate": False,
                },
            )
        ],
        initial_view_state=pdk.ViewState(
            latitude=center[0],
            longitude=center[1],
            zoom=zoom,
            min_zoom=5.5,
            max_zoom=11,
            pitch=0,
            bearing=0,
        ),
        tooltip={
            "html": (
                f"<b>{{county}} {{sitename}}</b><br/>"
                f"{LABELS[metric]}：{{val}}<br/>{{status}}"
            )
        },
    )

    if selectable:
        chart_key = (
            "air_quality_county_map_"
            f"{st.session_state.get('map_selection_epoch', 0)}_"
            "flat_"
            f"{st.session_state.get('map_aqi_level_filter', 'all')}_"
            f"{focused_county or 'all'}"
        )
        event = slot.pydeck_chart(
            deck,
            on_select="rerun",
            selection_mode="single-object",
            key=chart_key,
        )
        selection = getattr(event, "selection", {}) or {}
        selected_by_layer = selection.get("objects", {})

        def selected_county_name(selected_objects):
            if not selected_objects:
                return None
            selected_object = selected_objects[0]
            properties = selected_object.get("properties", selected_object)
            return (
                properties.get("COUNTYNAME")
                or properties.get("county")
                or selected_object.get("county")
                or selected_object.get("COUNTYNAME")
            )

        next_focus = st.session_state.get("map_focus_county")
        boundary_objects = selected_by_layer.get("county-boundaries")
        boundary_county = selected_county_name(boundary_objects)
        if focused_county and boundary_county and boundary_county != focused_county:
            next_focus = boundary_county
        elif focused_county and selected_by_layer.get("focused-county-toggle"):
            next_focus = None
        elif "county-boundaries" in selected_by_layer:
            next_focus = boundary_county

        if next_focus != st.session_state.get("map_focus_county"):
            st.session_state["map_focus_county"] = next_focus
            if next_focus is None:
                st.session_state["map_selection_epoch"] = (
                    st.session_state.get("map_selection_epoch", 0) + 1
                )
            st.rerun()
    else:
        slot.pydeck_chart(deck, key="animated_air_quality_map")


@st.cache_data
def load_county_boundaries():
    """載入縣界並略過遠離臺灣周邊的外海多邊形。"""
    path = Path(__file__).with_name("tw_county_boundaries.geojson")
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as boundary_file:
        features = json.load(boundary_file).get("features", [])

    west, east, south, north = 117.0, 123.5, 20.0, 27.5

    def polygon_is_near_taiwan(polygon):
        points = []

        def collect(value):
            if (
                isinstance(value, (list, tuple))
                and len(value) >= 2
                and isinstance(value[0], (int, float))
                and isinstance(value[1], (int, float))
            ):
                points.append(value)
            elif isinstance(value, (list, tuple)):
                for child in value:
                    collect(child)

        collect(polygon)
        return bool(points) and all(
            west <= point[0] <= east and south <= point[1] <= north
            for point in points
        )

    for feature in features:
        geometry = feature.get("geometry", {})
        geometry_type = geometry.get("type")
        coordinates = geometry.get("coordinates", [])
        if geometry_type == "MultiPolygon":
            geometry["coordinates"] = [
                polygon for polygon in coordinates if polygon_is_near_taiwan(polygon)
            ]
        elif geometry_type == "Polygon" and not polygon_is_near_taiwan(coordinates):
            geometry["coordinates"] = []
    return [
        feature for feature in features
        if feature.get("geometry", {}).get("coordinates")
    ]


@st.cache_data
def county_polygon_data():
    """Flatten GeoJSON polygons so PyDeck can report county names on clicks."""
    polygons = []
    for feature in load_county_boundaries():
        geometry = feature.get("geometry", {})
        coordinates = geometry.get("coordinates", [])
        if geometry.get("type") == "Polygon":
            county_polygons = [coordinates]
        elif geometry.get("type") == "MultiPolygon":
            county_polygons = coordinates
        else:
            continue
        county = feature.get("properties", {}).get("COUNTYNAME", "")
        for polygon in county_polygons:
            polygons.append(
                {
                    "county": county,
                    "polygon": polygon,
                    "sitename": "縣市界",
                    "val": "—",
                    "status": "點一下聚焦縣市",
                }
            )
    return polygons


def county_view(counties: list[str]):
    """依縣界範圍估算適合的地圖中心與縮放倍率。"""
    wanted = set(counties)
    points = []

    def walk_coordinates(value):
        if (
            isinstance(value, (list, tuple))
            and len(value) >= 2
            and isinstance(value[0], (int, float))
            and isinstance(value[1], (int, float))
        ):
            points.append((float(value[0]), float(value[1])))
        elif isinstance(value, (list, tuple)):
            for child in value:
                walk_coordinates(child)

    for feature in load_county_boundaries():
        if feature.get("properties", {}).get("COUNTYNAME") in wanted:
            walk_coordinates(feature.get("geometry", {}).get("coordinates", []))
    if not points:
        return (23.7, 121.0), 6.4

    west = min(point[0] for point in points)
    east = max(point[0] for point in points)
    south = min(point[1] for point in points)
    north = max(point[1] for point in points)
    center = ((south + north) / 2, (west + east) / 2)

    def mercator_y(latitude):
        latitude = max(-85.0, min(85.0, latitude))
        latitude_radians = radians(latitude)
        return log(tan(pi / 4 + latitude_radians / 2))

    longitude_fraction = max((east - west) / 360, 1e-5)
    latitude_fraction = max(
        abs(mercator_y(north) - mercator_y(south)) / (2 * pi),
        1e-5,
    )
    zoom_x = log(620 / (512 * longitude_fraction), 2)
    zoom_y = log(390 / (512 * latitude_fraction), 2)
    return center, max(5.0, min(11.0, min(zoom_x, zoom_y) - 0.5))


def nearest_stations(data: pd.DataFrame, latitude: float, longitude: float):
    """計算目前資料中每個測站與使用者位置的直線距離。"""
    data = data.dropna(subset=["latitude", "longitude"]).copy()
    lat1, lon1 = radians(latitude), radians(longitude)

    def distance_km(row):
        lat2, lon2 = radians(row["latitude"]), radians(row["longitude"])
        dlat, dlon = lat2 - lat1, lon2 - lon1
        a = sin(dlat / 2) ** 2 + cos(lat1) * cos(lat2) * sin(dlon / 2) ** 2
        return 6371 * 2 * asin(sqrt(a))

    data["距離（公里）"] = data.apply(distance_km, axis=1)
    return data.sort_values("距離（公里）")


def top_n_slider(label: str, total: int, key: str) -> int:
    """Choose a visible row count without creating an invalid one-value slider."""
    maximum = max(1, int(total))
    if maximum == 1:
        return 1
    if key not in st.session_state:
        st.session_state[key] = min(10, maximum)
    else:
        st.session_state[key] = min(maximum, max(1, int(st.session_state[key])))
    return st.slider(label, 1, maximum, key=key)


# ---------- 側邊欄：資料來源與篩選 ----------
st.sidebar.title("🌫️ 地區與空品篩選")
api_key = secret_key()

if st.session_state.get("refresh_mode") in {
    "整點更新",
    "每小時更新",
    "每 1 分鐘更新",
}:
    st.session_state["refresh_mode"] = "每 15 分鐘更新"
with st.sidebar.expander("資料更新", expanded=False):
    refresh_mode = st.selectbox(
        "更新頻率",
        ["手動更新", "每 15 分鐘更新"],
        index=1,
        key="refresh_mode",
    )
    refresh_requested = st.button("🔄 立即更新資料", use_container_width=True)

if refresh_mode == "每 15 分鐘更新":
    st_autorefresh(
        interval=15 * 60 * 1000,
        key="aqi_15_minute_refresh",
    )

if refresh_requested:
    load_live.clear()
    load_snapshot.clear()
    load_history_month.clear()

last_good = st.session_state.get("_last_good_aqi")
current = None
api_error = None
source_note = "環境部即時 API"
current_hour = pd.Timestamp.now(tz=ZoneInfo("Asia/Taipei")).tz_localize(None).floor("h")
if api_key:
    try:
        current, fetched = load_live(api_key)
        current = validate_observations(current)
    except Exception:
        # Request errors can contain URLs or secrets; show only a safe summary.
        api_error = "環境部即時 API 暫時無法連線。"
        current = None

if current is None:
    try:
        current, fetched = load_snapshot(AQI_SNAPSHOT_URL)
        current = validate_observations(current)
        source_note = "GitHub Actions 快照（環境部 API 暫時無法連線）" if api_key else "GitHub Actions 快照（未設定環境部 API 金鑰）"
    except Exception:
        current = None

if api_error:
    st.warning(f"{api_error}目前改用 GitHub 快照備援。" if current is not None else api_error)
elif not api_key:
    st.info("未設定環境部 API 金鑰，目前使用 GitHub 快照。")

if current is not None and source_note.startswith("環境部"):
    latest_live_hour = pd.Timestamp(current["publishtime"].max()).floor("h")
    if latest_live_hour < current_hour:
        st.warning("環境部目前尚未發布台灣當前小時資料，以下顯示 API 提供的最新資料。")

if current is None:
    if last_good:
        previous_data = last_good["data"]
        latest_previous_time = previous_data["publishtime"].max()
        current = previous_data[
            previous_data["publishtime"] >= latest_previous_time - pd.Timedelta(hours=24)
        ].copy()
        fetched = last_good["fetched"]
        source_note = f"沿用上次成功資料（{last_good['source']}）"
        st.warning(
            f"資料更新失敗，以下沿用上次成功資料；最後成功抓取時間為 "
            f"{fetched:%Y/%m/%d %H:%M:%S}，資料可能已過期。"
        )
    else:
        st.error("環境部即時 API 與 GitHub 快照都無法取得資料，請稍後按「重新抓取」。")
        st.stop()

latest_snapshot_data = current
try:
    recent_data, _ = load_snapshot(AQI_RECENT_URL)
    recent_data = validate_observations(recent_data)
    recent_window_data = pd.concat(
        [recent_data, latest_snapshot_data], ignore_index=True
    )
except Exception:
    # Keep the current dashboard available if the short-window snapshot is not published yet.
    recent_window_data = latest_snapshot_data

recent_window_data["publishtime"] = recent_window_data["publishtime"].map(
    taipei_naive_timestamp
)
recent_window_data = compact_observations(
    validate_observations(deduplicate_observations(recent_window_data))
)
current_times = sorted(recent_window_data["publishtime"].dropna().unique())
if not current_times:
    st.error("目前資料沒有可用的發布時間，請稍後重新抓取。")
    st.stop()

latest_current_time = pd.Timestamp(current_times[-1])
latest_current_date = latest_current_time.date()
earliest_calendar_date = (latest_current_time - pd.Timedelta(days=180)).date()
current_earliest_time = pd.Timestamp(current_times[0])
history_query = st.session_state.get("history_query_applied")
if not isinstance(history_query, dict):
    history_query = {
        "start": max(
            current_earliest_time,
            latest_current_time - pd.Timedelta(hours=24),
        ),
        "end": latest_current_time,
    }
    st.session_state["history_query_applied"] = history_query
history_start = pd.Timestamp(history_query["start"])
history_end = pd.Timestamp(history_query["end"])
history_query_active = True
st.session_state.pop("historical_data_requested", None)

st.session_state["_last_good_aqi"] = {
    "data": recent_window_data,
    "fetched": fetched,
    "source": source_note,
}

metrics = [metric for metric in LABELS if metric in recent_window_data.columns]
times = sorted(recent_window_data["publishtime"].dropna().unique())
times = [pd.Timestamp(value) for value in times]
if not times:
    st.error("目前資料沒有可用的發布時間，請稍後重新抓取。")
    st.stop()
if not metrics:
    st.error("目前資料沒有可用的空氣品質指標，請稍後重新抓取。")
    st.stop()

# 定位完成後，記錄最近測站所在縣市及其相鄰縣市作為地圖的預設視野。
stored_location = st.session_state.get("nearby_location")
if isinstance(stored_location, dict) and stored_location.get("source") == "ip":
    st.session_state.pop("nearby_location", None)
    st.session_state.pop("applied_location_token", None)
    st.session_state.pop("nearby_anchor_county", None)
    st.session_state.pop("nearby_counties", None)

locator_state = st.session_state.get("nearby_device_location_component")
component_location = (
    locator_state.get("location")
    if isinstance(locator_state, dict)
    else getattr(locator_state, "location", None)
)
if component_location:
    st.session_state["nearby_location"] = component_location
    st.session_state.pop("nearby_location_error", None)
component_error = (
    locator_state.get("error")
    if isinstance(locator_state, dict)
    else getattr(locator_state, "error", None)
)
if isinstance(component_error, dict):
    st.session_state["nearby_location_error"] = component_error.get(
        "message", "無法取得裝置位置。"
    )
location = st.session_state.get("nearby_location")
if location and times:
    location_token = (
        round(float(location["latitude"]), 4),
        round(float(location["longitude"]), 4),
        location.get("requestedAt"),
    )
    if location_token != st.session_state.get("applied_location_token"):
        latest_sites = recent_window_data[
            recent_window_data["publishtime"] == times[-1]
        ]
        closest = nearest_stations(
            latest_sites,
            float(location["latitude"]),
            float(location["longitude"]),
        )
        if not closest.empty:
            anchor_county = str(closest.iloc[0]["county"])
            nearby_counties = [
                anchor_county,
                *COUNTY_NEIGHBORS.get(anchor_county, []),
            ]
            available_counties = set(
                recent_window_data["county"].dropna().unique()
            )
            nearby_counties = sorted(
                set(nearby_counties) & available_counties
            )
            st.session_state["nearby_anchor_county"] = anchor_county
            st.session_state["nearby_counties"] = nearby_counties
            st.session_state["applied_location_token"] = location_token
            st.session_state["map_focus_county"] = None
            st.session_state["map_selection_epoch"] = (
                st.session_state.get("map_selection_epoch", 0) + 1
            )

# ---------- 側邊欄：篩選條件 ----------
regions_all = [
    region
    for region in [*REGIONS, "其他"]
    if region in recent_window_data["region"].unique()
]

if "region_filter" not in st.session_state:
    st.session_state["region_filter"] = regions_all
region_pick = st.sidebar.multiselect(
    "區域",
    regions_all,
    key="region_filter",
)

county_opts = sorted(
    recent_window_data[recent_window_data["region"].isin(region_pick)]["county"].unique()
)
previous_regions = st.session_state.get("_last_region_filter")
if previous_regions is not None and set(previous_regions) != set(region_pick):
    st.session_state["county_filter"] = []
st.session_state["_last_region_filter"] = list(region_pick)
if "county_filter" not in st.session_state:
    st.session_state["county_filter"] = []
else:
    selected_counties = [
        county
        for county in st.session_state["county_filter"]
        if county in county_opts
    ]
    if set(selected_counties) == set(county_opts):
        selected_counties = []
    st.session_state["county_filter"] = selected_counties

selected_counties = st.sidebar.multiselect(
    "指定縣市（留空顯示所選區域全部）",
    county_opts,
    key="county_filter",
)
county_pick = selected_counties or county_opts

t_sel = latest_current_time

aqi_max = max(500, ceil(float(recent_window_data["aqi"].max())))
st.session_state["aqi_min"] = min(
    aqi_max, max(0, int(st.session_state.get("aqi_min", 0)))
)

status_opts = [
    status
    for status in STATUS_ORDER
    if status in recent_window_data["status"].unique()
] or sorted(recent_window_data["status"].dropna().unique())
if "status_filter" not in st.session_state:
    st.session_state["status_filter"] = status_opts
else:
    st.session_state["status_filter"] = [
        status for status in st.session_state["status_filter"] if status in status_opts
    ]

with st.sidebar.expander("進階篩選", expanded=False):
    aqi_min = st.slider(
        "最低 AQI",
        0,
        aqi_max,
        key="aqi_min",
        help="即時頁立即套用；歷史查詢與分析資料按「搜尋」套用。",
    )
    status_pick = st.multiselect(
        "空氣品質狀態",
        status_opts,
        key="status_filter",
        help="即時頁立即套用；歷史查詢與分析資料按「搜尋」套用。",
    )


base = recent_window_data[recent_window_data["county"].isin(county_pick)]
date_base = base[base["publishtime"].dt.date == latest_current_date]
keep = date_base["aqi"].ge(aqi_min) & date_base["status"].isin(status_pick)
filtered = date_base[keep]
snap = filtered[filtered["publishtime"] == t_sel]

current_filter_snapshot = {
    "regions": list(region_pick),
    "counties": list(county_pick),
    "aqi_min": int(aqi_min),
    "statuses": list(status_pick),
}
if "filters" not in history_query:
    history_query["filters"] = current_filter_snapshot
    st.session_state["history_query_applied"] = history_query
history_filter_snapshot = history_query["filters"]
history_filters_pending = history_filter_snapshot != current_filter_snapshot

history_data = recent_window_data
history_base = history_data.iloc[0:0].copy()
history_filtered = history_base
history_times = []
history_end_time = None
history_end_snapshot = history_filtered
analysis_filtered = history_filtered
analysis_snap = history_end_snapshot
analysis_time = t_sel

# Keep the first-page summary independent from visual AQI/status filters.
summary_base = base
nearby_station_names = set()
nearby_latest = pd.DataFrame()
if location:
    nearby_latest = nearest_stations(
        recent_window_data[recent_window_data["publishtime"] == t_sel],
        float(location["latitude"]),
        float(location["longitude"]),
    ).head(5)
    nearby_station_names = set(nearby_latest["station"].dropna())
    if nearby_station_names:
        summary_base = recent_window_data[
            recent_window_data["station"].isin(nearby_station_names)
        ]
summary_snap = summary_base[
    (summary_base["publishtime"] == t_sel) & summary_base["aqi"].notna()
]

latest_snapshot = recent_window_data[
    recent_window_data["publishtime"] == t_sel
]
aqi_low, aqi_high = latest_snapshot["aqi"].min(), latest_snapshot["aqi"].max()

st.title("呼吸地圖")
st.caption("即時空品・附近測站・歷史變化")
tab_map, tab_history, tab_analysis = st.tabs(
    ["現在與附近", "歷史查詢", "分析與資料"],
    on_change="rerun",
    key="main_tabs",
)

# ---------- 標題與指標 ----------
if summary_snap.empty:
    st.warning("目前篩選條件下沒有測站，請放寬側邊欄的條件。")
    st.stop()

current_aqi = summary_snap["aqi"].mean()
summary_change = None
change_previous_time = None
change_station_count = 0
current_rows = (
    summary_snap[["station", "aqi"]]
    .dropna(subset=["aqi"])
    .drop_duplicates("station", keep="last")
)
previous_times = sorted(
    (value for value in times if value < t_sel),
    reverse=True,
)
for previous_time in previous_times:
    previous_rows = (
        summary_base.loc[
            summary_base["publishtime"] == previous_time,
            ["station", "aqi"],
        ]
        .dropna(subset=["aqi"])
        .drop_duplicates("station", keep="last")
    )
    paired_rows = current_rows.merge(
        previous_rows,
        on="station",
        suffixes=("_current", "_previous"),
    )
    if not paired_rows.empty:
        summary_change = (
            paired_rows["aqi_current"].mean()
            - paired_rows["aqi_previous"].mean()
        )
        change_previous_time = previous_time
        change_station_count = len(paired_rows)
        break
worst = summary_snap.loc[summary_snap["aqi"].idxmax()]
aqi_category = next(
    (
        category
        for limit, category in zip((50, 100, 150, 200, 300), STATUS_ORDER)
        if current_aqi <= limit
    ),
    STATUS_ORDER[-1],
)
hero_aqi_color = "#" + "".join(
    f"{channel:02x}" for channel in rgb_for("aqi", current_aqi, 0, 0)
)

all_counties_selected = set(county_pick) == set(
    recent_window_data["county"].dropna().unique()
)
if nearby_station_names:
    nearby_county = st.session_state.get("nearby_anchor_county", "附近地區")
    scope_label = "你附近 · 最近 5 站平均"
    hero_place_label = nearby_county
    hero_aqi_label = "你附近的 AQI"
    nearest_station = nearby_latest.iloc[0]
    hero_location_detail = (
        f"最近測站：{nearest_station['county']} {nearest_station['sitename']} · "
        f"{nearest_station['距離（公里）']:.1f} 公里"
    )
elif location:
    scope_label = "已取得位置 · 暫時沒有可用的附近測站"
    hero_place_label = "全台"
    hero_aqi_label = "全台平均 AQI"
    hero_location_detail = "目前附近測站缺少座標資料，暫時顯示全台平均。"
elif all_counties_selected:
    scope_label = (
        "無法定位"
        if st.session_state.get("nearby_location_error")
        else "正在自動定位"
    )
    hero_place_label = "全台"
    hero_aqi_label = "全台平均 AQI"
    hero_location_detail = (
        "正在透過裝置定位你的位置；完成後會自動切換成附近 AQI。"
        if not st.session_state.get("nearby_location_error")
        else (
            "目前無法定位，暫時顯示全台平均。請允許此網站使用裝置位置後重試。"
        )
    )
else:
    scope_label = "依所選地區"
    hero_place_label = (
        county_pick[0] if len(county_pick) == 1 else f"{len(county_pick)} 個縣市"
    )
    hero_aqi_label = f"{len(county_pick)} 個縣市平均 AQI"
    hero_location_detail = "選擇全台地區或允許裝置定位，即可查看你附近的空品。"
highest_station_label = (
    "附近最高測站" if nearby_station_names else "最高測站"
)
summary_station_count = (
    f"{len(summary_snap)} / {len(nearby_station_names)} 個最近測站"
    if nearby_station_names
    else f"{len(summary_snap)} / {base[base['publishtime'] == t_sel].shape[0]} 個測站"
)
risk_metric_label = (
    "最近測站 AQI > 100" if nearby_station_names else "AQI > 100 測站"
)
change_metric_label = (
    "附近 AQI 變化" if nearby_station_names else "整體 AQI 變化"
)
with tab_map:
    if tab_map.open:
        st.html(
            f"""
            <style>
              .aqi-hero {{
                position: relative;
                isolation: isolate;
                overflow: hidden;
                min-height: 310px;
                box-sizing: border-box;
                display: grid;
                grid-template-columns: minmax(230px, .9fr) minmax(280px, 1.25fr) minmax(230px, .9fr);
                align-items: center;
                gap: clamp(1.25rem, 3vw, 3rem);
                padding: clamp(1.4rem, 3.5vw, 2.5rem);
                border: 1px solid rgba(255, 255, 255, .42);
                border-radius: 20px;
                background-image:
                  linear-gradient(90deg, rgba(7, 24, 42, .9) 0%, rgba(7, 25, 43, .78) 48%, rgba(7, 25, 43, .55) 100%),
                  url('{hero_image_data_uri()}');
                background-size: cover;
                background-position: center 54%;
                box-shadow: 0 12px 30px rgba(17, 39, 61, .16);
                color: #fff;
              }}
              .aqi-hero__identity {{ min-width: 0; }}
              .aqi-hero__primary {{
                min-width: 0;
                padding-left: clamp(1rem, 2vw, 2rem);
                border-left: 1px solid rgba(255, 255, 255, .3);
              }}
              .aqi-hero__details {{
                min-width: 0;
                padding: 1.15rem 1.25rem;
                border: 1px solid rgba(255, 255, 255, .2);
                border-radius: 14px;
                background: rgba(8, 27, 45, .42);
                backdrop-filter: blur(5px);
              }}
              .aqi-hero__scope {{
                display: inline-flex;
                align-items: center;
                gap: .55rem;
                margin: .35rem 0 .15rem;
                color: rgba(255, 255, 255, .96);
                font-size: .9rem;
                font-weight: 650;
                letter-spacing: .02em;
              }}
              .aqi-hero__place {{
                margin: 0 0 .35rem;
                color: #fff;
                font-size: clamp(1.5rem, 3vw, 2rem);
                font-weight: 760;
                line-height: 1.1;
                letter-spacing: .01em;
                text-shadow: 0 2px 14px rgba(0, 0, 0, .28);
              }}
              .aqi-hero__eyebrow {{
                display: inline-flex;
                align-items: center;
                gap: .55rem;
                margin-bottom: .5rem;
                color: rgba(255, 255, 255, .96);
                font-size: .85rem;
                font-weight: 650;
                letter-spacing: .04em;
              }}
              .aqi-hero__dot {{
                width: 8px;
                height: 8px;
                border-radius: 50%;
                background: {hero_aqi_color};
                box-shadow: 0 0 12px {hero_aqi_color};
              }}
              .aqi-hero__reading {{
                display: flex;
                align-items: baseline;
                flex-wrap: wrap;
                gap: .75rem;
                color: #fff;
              }}
              .aqi-hero__reading-label {{
                margin: .15rem 0 .15rem;
                color: rgba(255, 255, 255, .9);
                font-size: .86rem;
                font-weight: 700;
                letter-spacing: .02em;
              }}
              .aqi-hero__value {{
                font-size: clamp(3.2rem, 7vw, 5.25rem);
                font-weight: 760;
                line-height: 1;
                letter-spacing: -.035em;
                text-shadow: 0 3px 18px rgba(0, 0, 0, .3);
              }}
              .aqi-hero__unit {{ font-size: 1.15rem; font-weight: 650; letter-spacing: .02em; }}
              .aqi-hero__status {{
                padding: .38rem .75rem;
                border: 1px solid rgba(255,255,255,.5);
                border-radius: 999px;
                background: {hero_aqi_color};
                color: #fff;
                font-size: .95rem;
                font-weight: 700;
                letter-spacing: 0;
                text-shadow: none;
              }}
              .aqi-hero__subtitle {{
                max-width: 520px;
                margin: .7rem 0 0;
                color: rgba(255, 255, 255, .9);
                font-size: .98rem;
                line-height: 1.5;
              }}
              .aqi-hero__location-detail {{
                margin: 1.25rem 0 0;
                color: rgba(255, 255, 255, .92);
                font-size: .85rem;
                line-height: 1.45;
              }}
              .aqi-hero__summary {{
                display: grid;
                gap: 1rem;
              }}
              .aqi-hero__summary div {{ display: grid; gap: .12rem; }}
              .aqi-hero__summary small {{
                color: rgba(255, 255, 255, .94);
                font-size: .72rem;
                opacity: .78;
              }}
              .aqi-hero__summary strong {{ font-size: .94rem; font-weight: 650; }}
              .aqi-hero__meta {{
                margin-top: 1.1rem;
                padding-top: .8rem;
                border-top: 1px solid rgba(255, 255, 255, .2);
                color: rgba(255,255,255,.75);
                font-size: .72rem;
                line-height: 1.45;
              }}
              @media (max-width: 900px) {{
                .aqi-hero {{
                  grid-template-columns: minmax(0, .9fr) minmax(0, 1.1fr);
                  gap: 1.25rem;
                  border-radius: 16px;
                }}
                .aqi-hero__details {{
                  grid-column: 1 / -1;
                  display: grid;
                  grid-template-columns: 1fr 1fr;
                  align-items: center;
                  gap: 1rem;
                }}
                .aqi-hero__meta {{ margin: 0; padding: 0 0 0 1rem; border-top: 0; border-left: 1px solid rgba(255,255,255,.2); }}
                .aqi-hero__summary {{ gap: 1rem; }}
              }}
              @media (max-width: 520px) {{
                .aqi-hero {{
                  grid-template-columns: 1fr;
                  gap: 1rem;
                  min-height: 0;
                  padding: 1.2rem;
                  background-position: center;
                }}
                .aqi-hero__primary {{ padding: 0; border-left: 0; }}
                .aqi-hero__details {{ grid-column: auto; display: block; padding: 1rem; }}
                .aqi-hero__summary {{ grid-template-columns: 1fr 1fr; }}
                .aqi-hero__meta {{ margin-top: 1rem; padding: .75rem 0 0; border-top: 1px solid rgba(255,255,255,.2); border-left: 0; }}
              }}
            </style>
            <section class="aqi-hero">
              <div class="aqi-hero__identity">
                <div class="aqi-hero__scope"><i class="aqi-hero__dot"></i>{escape(scope_label)}</div>
                <div class="aqi-hero__place">{escape(hero_place_label)}</div>
                <p class="aqi-hero__location-detail">{escape(hero_location_detail)}</p>
              </div>
              <div class="aqi-hero__primary">
                <div class="aqi-hero__reading-label">{escape(hero_aqi_label)}</div>
                <div class="aqi-hero__reading"><span class="aqi-hero__value">{current_aqi:.0f}</span><span class="aqi-hero__unit">AQI</span><span class="aqi-hero__status">{escape(aqi_category)}</span></div>
                <p class="aqi-hero__subtitle">{escape(advice(current_aqi))}</p>
              </div>
              <div class="aqi-hero__details">
                <div class="aqi-hero__summary">
                  <div><small>{highest_station_label}</small><strong>{escape(str(worst['sitename']))}　AQI {worst['aqi']:.0f}</strong></div>
                  <div><small>統計測站</small><strong>{escape(summary_station_count)}</strong></div>
                </div>
                <div class="aqi-hero__meta">{escape(source_note)} · 抓取 {fetched:%Y/%m/%d %H:%M:%S} · 測站資料 {t_sel:%Y/%m/%d %H:%M}</div>
              </div>
            </section>
            """,
            width="stretch",
        )

        location_result = location_component(
            data={
                "located": bool(st.session_state.get("nearby_location")),
                "error": (
                    {"message": st.session_state["nearby_location_error"]}
                    if st.session_state.get("nearby_location_error")
                    else None
                ),
            },
            default={"location": None, "error": None},
            on_location_change=lambda: None,
            on_error_change=lambda: None,
            key="nearby_device_location_component",
        )
        if location_result.location:
            st.session_state["nearby_location"] = location_result.location
            st.session_state.pop("nearby_location_error", None)
        if location_result.error:
            st.session_state["nearby_location_error"] = location_result.error.get(
                "message", "無法取得定位。"
            )

        location = st.session_state.get("nearby_location")
        if location:
            nearby_latest = nearest_stations(
                recent_window_data[recent_window_data["publishtime"] == times[-1]],
                float(location["latitude"]),
                float(location["longitude"]),
            ).head(5)
            if nearby_latest.empty:
                st.info("已取得裝置位置，但最新資料中沒有可計算距離的測站座標。")
            else:
                accuracy = location.get("accuracy")
                location_note = (
                    f"裝置定位精度約 {accuracy:.0f} 公尺"
                    if accuracy is not None
                    else "使用裝置定位"
                )
                st.caption(
                    f"📍 最近的五個測站 · {location_note} · "
                        f"資料時間 {t_sel:%m/%d %H:%M}"
                )
                nearby_display = nearby_latest.copy()
                nearby_display["距離（公里）"] = nearby_display["距離（公里）"].round(1)
                nearby_display["aqi"] = nearby_display["aqi"].map(
                    lambda value: "無資料" if pd.isna(value) else int(value)
                )
                st.dataframe(
                    nearby_display[
                        ["county", "sitename", "距離（公里）", "aqi", "status"]
                    ].rename(
                        columns={
                            "county": "縣市",
                            "sitename": "測站",
                            "aqi": "AQI",
                            "status": "狀態",
                        }
                    ),
                    hide_index=True,
                    use_container_width=True,
                )
        k1, k2 = st.columns(2)
        k1.metric(
            change_metric_label,
            "—" if summary_change is None else f"{summary_change:+.1f}",
            help=(
                "近期資料尚無可比較的較早測站時段。"
                if summary_change is None
                else (
                    f"與 {change_previous_time:%Y/%m/%d %H:%M} 比較，"
                    f"採用兩時段都有有效 AQI 的 {change_station_count} 個測站。"
                )
            ),
        )
        if summary_change is None:
            k1.caption("尚無可比時段")
        else:
            k1.caption(
                f"對比 {change_previous_time:%m/%d %H:%M} · "
                f"{change_station_count} 個共同測站"
            )
        k2.metric(
            risk_metric_label,
            int((summary_snap["aqi"] > 100).sum()),
            help="目前地區或最近五個測站中，AQI 超過 100 的測站數；不受 AQI 篩選影響。",
        )


def apply_history_query():
    start_date = st.session_state.get("history_search_start_date")
    end_date = st.session_state.get("history_search_end_date")
    if start_date is None or end_date is None:
        st.session_state["history_query_error"] = "請選擇開始與結束日期。"
        return
    start_time = st.session_state.get("history_search_start_time", time(0, 0))
    end_time = st.session_state.get("history_search_end_time", time(23, 0))
    start_value = pd.Timestamp(datetime.combine(start_date, start_time))
    end_value = pd.Timestamp(datetime.combine(end_date, end_time))
    if start_value > end_value:
        st.session_state["history_query_error"] = "結束時間需晚於開始時間。"
        return

    st.session_state["history_query_applied"] = {
        "start": start_value,
        "end": end_value,
        "filters": current_filter_snapshot,
    }
    st.session_state.pop("history_query_error", None)


with tab_history:
    if "history_search_start_date" not in st.session_state:
        st.session_state["history_search_start_date"] = history_start.date()
    if "history_search_end_date" not in st.session_state:
        st.session_state["history_search_end_date"] = history_end.date()
    if "history_search_start_time" not in st.session_state:
        st.session_state["history_search_start_time"] = history_start.time().replace(
            minute=0, second=0, microsecond=0
        )
    if "history_search_end_time" not in st.session_state:
        st.session_state["history_search_end_time"] = history_end.time().replace(
            minute=0, second=0, microsecond=0
        )

    st.markdown("#### 搜尋歷史資料")
    with st.container(border=True):
        start_group, end_group, search_group = st.columns(
            [2.2, 2.2, 0.7], vertical_alignment="bottom"
        )
        start_group.markdown("**開始**")
        start_date_column, start_time_column = start_group.columns(
            [1.5, 0.8], vertical_alignment="bottom"
        )
        start_date_column.date_input(
            "日期",
            min_value=earliest_calendar_date,
            max_value=latest_current_date,
            key="history_search_start_date",
        )
        hour_options = [time(hour) for hour in range(24)]
        start_time_column.selectbox(
            "時刻",
            hour_options,
            format_func=lambda value: value.strftime("%H:%M"),
            key="history_search_start_time",
        )

        end_group.markdown("**結束**")
        end_date_column, end_time_column = end_group.columns(
            [1.5, 0.8], vertical_alignment="bottom"
        )
        end_date_column.date_input(
            "日期",
            min_value=earliest_calendar_date,
            max_value=latest_current_date,
            key="history_search_end_date",
        )
        end_time_column.selectbox(
            "時刻",
            hour_options,
            format_func=lambda value: value.strftime("%H:%M"),
            key="history_search_end_time",
        )
        search_group.button(
            "搜尋",
            use_container_width=True,
            on_click=apply_history_query,
        )

    staged_start = pd.Timestamp(
        datetime.combine(
            st.session_state["history_search_start_date"],
            st.session_state["history_search_start_time"],
        )
    )
    staged_end = pd.Timestamp(
        datetime.combine(
            st.session_state["history_search_end_date"],
            st.session_state["history_search_end_time"],
        )
    )
    search_time_pending = staged_start != history_start or staged_end != history_end
    history_query_pending = history_filters_pending or search_time_pending

    if st.session_state.get("history_query_error"):
        st.error(st.session_state["history_query_error"])
    elif history_query_pending:
        st.caption(
            f"待搜尋：{staged_start:%Y/%m/%d %H:%M} – "
            f"{staged_end:%Y/%m/%d %H:%M} · 按「搜尋」套用至歷史查詢與分析資料"
        )
    else:
        st.caption(
            f"已套用：{history_start:%Y/%m/%d %H:%M} – "
            f"{history_end:%Y/%m/%d %H:%M} · 使用側欄篩選條件"
        )

    with st.container(border=True):
        st.markdown("**歷史資料檢視**")
        tab_history_compare, tab_trend, tab_station_time = st.tabs(
            ["區間比較", "時間趨勢", "縣市 AQI 時序熱圖"],
            on_change="rerun",
            key="history_tabs",
        )
with tab_analysis:
    with st.container(border=True):
        st.markdown("**分析功能**")
        tab_cmp, tab_station, tab_data = st.tabs(
            ["區域比較", "測站分析", "資料下載"],
            on_change="rerun",
            key="analysis_tabs",
        )

history_page_open = tab_history.open or tab_analysis.open
history_data_warning = None
if history_page_open and history_start < current_earliest_time:
    try:
        with st.spinner("載入搜尋範圍的歷史資料…"):
            archived_data, failed_history_months, total_history_months = load_history(
                AQI_HISTORY_URL, history_start, history_end
            )
        if not archived_data.empty:
            history_data = compact_observations(
                validate_observations(
                    deduplicate_observations(
                        pd.concat(
                            [archived_data, recent_window_data],
                            ignore_index=True,
                        )
                    )
                )
            )
        if failed_history_months:
            history_data_warning = (
                f"歷史資料有 {failed_history_months}/{total_history_months} "
                "個月份無法載入，結果僅包含已取得的資料。"
            )
    except Exception as error:
        history_data_warning = (
            str(error)[:160]
            if isinstance(error, RuntimeError)
            else "歷史資料暫時無法載入。"
        )

history_filter_counties = history_filter_snapshot.get("counties", county_pick)
history_base = history_data[
    history_data["county"].isin(history_filter_counties)
]
history_filtered = history_base[
    history_base["publishtime"].between(history_start, history_end)
]
history_filtered = history_filtered[
    history_filtered["aqi"].ge(history_filter_snapshot["aqi_min"])
    & history_filtered["status"].isin(history_filter_snapshot["statuses"])
]
history_times = sorted(
    pd.Timestamp(value)
    for value in history_filtered["publishtime"].dropna().unique()
)
history_end_time = history_times[-1] if history_times else None
history_end_snapshot = (
    history_filtered[history_filtered["publishtime"] == history_end_time]
    if history_end_time is not None
    else history_filtered.iloc[0:0].copy()
)
analysis_filtered = history_filtered
analysis_snap = history_end_snapshot
analysis_time = history_end_time if history_end_time is not None else t_sel


def show_history_data_warning():
    if history_data_warning:
        st.warning(history_data_warning)


# ---------- 地圖 ----------
with tab_map:
    if tab_map.open:
        render_aqi_level_filter()
        map_center = (23.7, 121.0)
        map_zoom = 6.4
        highlighted_counties = st.session_state.get("nearby_counties", [])
        focused_county = st.session_state.get("map_focus_county")
        if highlighted_counties and not location:
            map_center, map_zoom = county_view(highlighted_counties)
        if focused_county:
            map_center, map_zoom = county_view([focused_county])
        if focused_county:
            st.info(f"目前聚焦：{focused_county}｜再點一次該縣市可恢復附近區域視野。")
        st.caption(
            f"顯示時間：{t_sel:%Y/%m/%d %H:%M}。顏色與點大小都代表 AQI；"
            "可縮放，點縣市聚焦。"
        )
        render_map_legend()
        map_scroll_keeper(data={"mode": "restore", "revision": str(t_sel)}, key="map_scroll_keeper_restore")
        map_counties = set(county_pick)
        map_data = recent_window_data[
            recent_window_data["county"].isin(map_counties)
            & (recent_window_data["publishtime"] == t_sel)
        ]
        selected_level = st.session_state.get("map_aqi_level_filter", "all")
        selected_category = next(
            (
                category
                for category in AQI_CATEGORIES
                if category[0] == selected_level
            ),
            None,
        )
        if selected_category:
            _, lower, upper, _, _, _, _ = selected_category
            if lower == 0:
                map_data = map_data[map_data["aqi"] >= lower]
            else:
                map_data = map_data[map_data["aqi"] > lower]
            if upper is not None:
                map_data = map_data[map_data["aqi"] <= upper]
        else:
            map_data = map_data[
                map_data["aqi"].ge(aqi_min) & map_data["status"].isin(status_pick)
            ]
        grade_description = (
            f"{selected_category[5]} {selected_category[6]}"
            if selected_category
            else "全部分級（依左側篩選）"
        )
        st.caption(f"{grade_description} · 目前符合條件：{len(map_data)} 個測站")
        if map_data.empty and not location:
            st.info("目前地區、時間與 AQI 篩選條件下沒有符合的測站。")
        else:
            if map_data.empty:
                st.info("目前篩選條件下沒有符合的測站；地圖仍顯示你的目前位置。")
            draw_map(
                map_data,
                "aqi",
                aqi_low,
                aqi_high,
                st.empty(),
                zoom=map_zoom,
                center=map_center,
                highlighted_counties=highlighted_counties,
                focused_county=focused_county,
                selectable=True,
                location=location,
            )


# ---------- 趨勢 ----------
with tab_trend:
    if tab_history.open and tab_trend.open:
        show_history_data_warning()
        column1, column2 = st.columns(2)

        with column1:
            st.subheader("測站 AQI 與污染物趨勢")
            top3 = history_end_snapshot.nlargest(3, "aqi")["station"].tolist()
            location = st.session_state.get("nearby_location")
            nearby_counties = set(st.session_state.get("nearby_counties", []))
            if location and nearby_counties:
                nearby_now = history_end_snapshot[
                    history_end_snapshot["county"].isin(nearby_counties)
                ]
                preferred = nearest_stations(
                    nearby_now,
                    location["latitude"],
                    location["longitude"],
                )["station"].drop_duplicates().head(3).tolist()
                top3 = (preferred + [name for name in top3 if name not in preferred])[:3]

            picks = st.multiselect(
                "選擇測站（可多選）",
                sorted(
                    history_filtered["station"].unique(),
                    key=lambda name: (
                        history_filtered.loc[
                            history_filtered["station"] == name, "county"
                        ].iloc[0]
                        not in nearby_counties,
                        name,
                    ),
                ),
                default=top3,
            )

            metric1 = st.selectbox(
                "指標",
                metrics,
                format_func=LABELS.get,
                key="trend_metric",
            )
            if picks:
                line = history_filtered[
                    history_filtered["station"].isin(picks)
                ].pivot_table(
                    index="publishtime",
                    columns="station",
                    values=metric1,
                    aggfunc="mean",
                )
                st.line_chart(line)
            else:
                st.info("請至少選一個測站。")

        with column2:
            st.subheader("多縣市污染指標變化")

            grouping = st.radio(
                "分組方式",
                ["縣市", "區域"],
                horizontal=True,
            )
            group_column = "county" if grouping == "縣市" else "region"

            metric2 = st.selectbox(
                "指標",
                metrics,
                index=metrics.index("pm25") if "pm25" in metrics else 0,
                format_func=LABELS.get,
                key="area_metric",
            )

            area_options = sorted(history_filtered[group_column].dropna().unique())
            group_means = history_filtered.groupby(group_column)[metric2].mean().dropna()
            default_series_order = group_means.sort_values(ascending=False).index.tolist()
            nearby_counties = set(st.session_state.get("nearby_counties", []))
            if grouping == "縣市":
                nearby_groups = nearby_counties
            else:
                nearby_groups = set(
                    recent_window_data.loc[
                        recent_window_data["county"].isin(nearby_counties), "region"
                    ].dropna()
                )
            default_series = [
                group for group in default_series_order if group in nearby_groups
            ][:2]
            default_series += [
                group for group in default_series_order if group not in default_series
            ][: 2 - len(default_series)]
            area_options = sorted(
                area_options,
                key=lambda group: (group not in nearby_groups, group),
            )
            selected_series = st.multiselect(
                f"放在同一張圖的{grouping}（最多 5 個）",
                area_options,
                default=default_series,
                max_selections=5,
                key=f"area_series_{group_column}",
            )

            area_data = history_filtered[
                history_filtered[group_column].isin(selected_series)
            ].pivot_table(
                index="publishtime",
                columns=group_column,
                values=metric2,
                aggfunc="mean",
            )
            if area_data.empty:
                st.info(f"目前篩選條件下沒有可繪製的 {LABELS[metric2]} 資料。")
            else:
                st.area_chart(area_data, stack=False)


# ---------- 區間比較 ----------
with tab_history_compare:
    if tab_history.open and tab_history_compare.open:
        show_history_data_warning()
        st.subheader("所選時段內，空氣品質有什麼變化？")
        st.caption(
            "比較搜尋區間內最早與最晚有資料的時刻。"
            "AQI 差異為終點減起點，正值代表惡化，負值代表改善。"
        )
        comparison_times = (
            [value for value in history_times if value < history_end_time]
            if history_end_time is not None
            else []
        )
        if not comparison_times:
            st.info("所選區間至少需要兩個資料時間點才能比較。")
        else:
            baseline_time = comparison_times[0]
            st.caption(
                f"比較起點：{baseline_time:%Y/%m/%d %H:%M}　→　"
                f"比較終點：{history_end_time:%Y/%m/%d %H:%M}"
            )

            comparison_data = history_filtered[
                history_filtered["publishtime"].isin([baseline_time, history_end_time])
            ]
            earlier = (
                comparison_data[comparison_data["publishtime"] == baseline_time]
                [["station", "aqi"]]
                .dropna(subset=["aqi"])
                .drop_duplicates("station", keep="last")
                .rename(columns={"aqi": "基準 AQI"})
            )
            later = (
                comparison_data[comparison_data["publishtime"] == history_end_time]
                [["station", "county", "aqi"]]
                .dropna(subset=["aqi"])
                .drop_duplicates("station", keep="last")
                .rename(columns={"aqi": "期末 AQI"})
            )
            matched = later.merge(earlier, on="station", how="inner")
            if matched.empty:
                st.info("這兩個時間點沒有相同測站的有效 AQI，請調整搜尋時間範圍。")
            else:
                matched["AQI 變化"] = matched["期末 AQI"] - matched["基準 AQI"]
                matched = matched.sort_values("AQI 變化", ascending=False)
                mean_change = matched["期末 AQI"].mean() - matched["基準 AQI"].mean()
                improved_count = int(matched["AQI 變化"].lt(0).sum())
                worsened_count = int(matched["AQI 變化"].gt(0).sum())
                unchanged_count = int(matched["AQI 變化"].eq(0).sum())

                summary = st.columns(4)
                summary[0].metric(
                    "平均 AQI 變化",
                    f"{mean_change:+.1f}",
                    "期末 − 基準",
                    delta_color="inverse",
                )
                summary[1].metric("改善測站", improved_count, delta_color="normal")
                summary[2].metric("惡化測站", worsened_count, delta_color="inverse")
                summary[3].metric("持平測站", unchanged_count)
                unmatched = len(later) + len(earlier) - 2 * len(matched)
                st.caption(
                    f"以兩個時段都有資料的 {len(matched)} 個測站計算；"
                    f"另有 {unmatched} 個測站因其中一個時段缺值而未納入。"
                )

                worse, better = st.columns(2)
                worsening = matched[matched["AQI 變化"] > 0].head(10)
                improving = matched[matched["AQI 變化"] < 0].tail(10).sort_values("AQI 變化")
                with worse:
                    st.markdown("**AQI 上升最多的測站**")
                    if worsening.empty:
                        st.info("沒有 AQI 上升的測站。")
                    else:
                        chart = alt.Chart(worsening).mark_bar(color="#d85b50").encode(
                            x=alt.X("AQI 變化:Q", title="AQI 增加值"),
                            y=alt.Y("station:N", sort="-x", title=None),
                            tooltip=["station:N", "county:N", "基準 AQI:Q", "期末 AQI:Q", "AQI 變化:Q"],
                        )
                        st.altair_chart(chart, use_container_width=True)
                with better:
                    st.markdown("**AQI 下降最多的測站**")
                    if improving.empty:
                        st.info("沒有 AQI 下降的測站。")
                    else:
                        chart = alt.Chart(improving).mark_bar(color="#39a67a").encode(
                            x=alt.X("AQI 變化:Q", title="AQI 減少值"),
                            y=alt.Y("station:N", sort="x", title=None),
                            tooltip=["station:N", "county:N", "基準 AQI:Q", "期末 AQI:Q", "AQI 變化:Q"],
                        )
                        st.altair_chart(chart, use_container_width=True)

                st.markdown("**縣市平均 AQI 變化**")
                county_change = (
                    matched.groupby("county")["AQI 變化"]
                    .mean()
                    .sort_values(key=lambda values: values.abs(), ascending=False)
                    .head(12)
                )
                if county_change.empty:
                    st.info("目前沒有足夠資料計算縣市變化。")
                else:
                    st.bar_chart(county_change, horizontal=True)

                with st.expander("查看所有可比較測站"):
                    st.dataframe(
                        matched.rename(
                            columns={
                                "county": "縣市",
                                "station": "測站",
                            }
                        )[["縣市", "測站", "基準 AQI", "期末 AQI", "AQI 變化"]],
                        hide_index=True,
                        use_container_width=True,
                    )


# ---------- 比較 ----------
with tab_cmp:
    if tab_analysis.open and tab_cmp.open:
        show_history_data_warning()
        column1, column2 = st.columns(2)

        with column1:
            st.subheader("空氣品質區域排名")

            level = st.radio(
                "比較單位",
                ["縣市", "區域", "測站"],
                horizontal=True,
            )

            group_column = {
                "縣市": "county",
                "區域": "region",
                "測站": "station",
            }[level]

            bar_content = st.selectbox(
                "圖表內容",
                [
                    "指標平均值排名",
                    "各縣市／區域／測站狀態數",
                    "全台空品狀態分布",
                ],
            )
            if bar_content == "指標平均值排名":
                if st.session_state.get("rank_metric") not in metrics:
                    st.session_state["rank_metric"] = metrics[0]
                rank_metric = st.selectbox(
                    "排名指標",
                    metrics,
                    format_func=LABELS.get,
                    key="rank_metric",
                )
            bar_orientation = st.radio(
                "長條方向",
                ["直向", "橫向"],
                horizontal=True,
            )
            bar_stack_options = {
                "並排": False,
                "累加堆疊": True,
                "標準化 100%": "normalize",
                "中心堆疊": "center",
                "重疊": "layered",
            }
            bar_stack_label = st.selectbox(
                "系列呈現方式",
                list(bar_stack_options),
                disabled=bar_content != "各縣市／區域／測站狀態數",
            )
            if bar_content == "指標平均值排名":
                rank = (
                    analysis_snap.groupby(group_column)[rank_metric]
                    .mean()
                    .dropna()
                    .sort_values(ascending=False, kind="stable")
                )
                if rank.empty:
                    st.info("目前所選指標沒有可排名的資料。")
                else:
                    count = top_n_slider(
                        "顯示前幾名", len(rank), "aqi_rank_count"
                    )
                    rank = rank.head(count)
                    rank_data = (
                        rank.rename("value")
                        .rename_axis("group")
                        .reset_index()
                    )
                    rank_data["group"] = rank_data["group"].astype(str)
                    group_order = rank_data["group"].tolist()
                    if bar_orientation == "橫向":
                        x_axis = alt.X("value:Q", title=LABELS[rank_metric])
                        y_axis = alt.Y(
                            "group:N",
                            title=None,
                            sort=group_order,
                            scale=alt.Scale(reverse=True),
                        )
                    else:
                        x_axis = alt.X("group:N", title=None, sort=group_order)
                        y_axis = alt.Y("value:Q", title=LABELS[rank_metric])
                    chart_height = (
                        max(280, min(800, 32 * len(rank_data)))
                        if bar_orientation == "橫向"
                        else 360
                    )
                    rank_chart = (
                        alt.Chart(rank_data)
                        .mark_bar()
                        .encode(
                            x=x_axis,
                            y=y_axis,
                            tooltip=[
                                alt.Tooltip("group:N", title="項目"),
                                alt.Tooltip(
                                    "value:Q",
                                    title=LABELS[rank_metric],
                                    format=".1f",
                                ),
                            ],
                        )
                        .properties(height=chart_height)
                    )
                    st.altair_chart(rank_chart, use_container_width=True)
            elif bar_content == "各縣市／區域／測站狀態數":
                status_matrix = analysis_snap.groupby(
                    [group_column, "status"]
                ).size().unstack(fill_value=0).reindex(columns=status_opts, fill_value=0)
                status_matrix = status_matrix.loc[
                    status_matrix.sum(axis=1).sort_values(ascending=False).index
                ]
                count = top_n_slider(
                    "顯示前幾名", len(status_matrix), "status_bar_count"
                )
                status_matrix = status_matrix.head(count)
                st.bar_chart(
                    status_matrix,
                    horizontal=(bar_orientation == "橫向"),
                    stack=bar_stack_options[bar_stack_label],
                )
            else:
                status_counts = analysis_snap["status"].value_counts().reindex(
                    status_opts, fill_value=0
                )
                st.bar_chart(status_counts, horizontal=(bar_orientation == "橫向"))

        with column2:
            with st.expander("污染物與 AQI 關聯分析", expanded=False):
                st.caption("用散佈圖探索指標是否一起變動；相關不代表因果。")
                options = list(metrics)

                x_metric = st.selectbox(
                    "X 軸",
                    options,
                    index=options.index("wind_speed") if "wind_speed" in options else 0,
                    format_func=LABELS.get,
                )
                y_metric = st.selectbox(
                    "Y 軸",
                    options,
                    index=options.index("pm25") if "pm25" in options else 0,
                    format_func=LABELS.get,
                    key="y_axis",
                )
                category_column = st.selectbox(
                    "測站分類",
                    ["status", "region"],
                    format_func={"region": "區域", "status": "空品狀態"}.get,
                )
                points = analysis_snap.dropna(subset=[x_metric, y_metric]).copy()
                category_label = {"status": "空品狀態", "region": "區域"}[category_column]
                points[category_label] = points[category_column].fillna("未分類").astype(str)
                size_options = [m for m in options if m not in {x_metric, y_metric}] or options
                size_metric = st.selectbox(
                    "點大小依據指標",
                    size_options,
                    format_func=LABELS.get,
                )
                points["_scatter_size"] = pd.to_numeric(
                    points[size_metric], errors="coerce"
                ).fillna(0).clip(lower=0)
                x_label = LABELS[x_metric]
                y_label = LABELS[y_metric]
                size_label = f"點大小：{LABELS[size_metric]}"
                points[x_label] = points[x_metric]
                points[y_label] = points[y_metric]
                points[size_label] = points["_scatter_size"]

                if len(points) > 2 and x_metric != y_metric:
                    correlation = points[[x_metric, y_metric]].corr().iloc[0, 1]
                    st.caption(f"相關係數 r = {correlation:.2f}（{len(points)} 個測站）")
                st.scatter_chart(
                    points,
                    x=x_label,
                    y=y_label,
                    color=category_label,
                    size=size_label,
                )

        st.subheader("目前主要污染物")
        pollutants = (
            analysis_snap["pollutant"]
            .replace(r"^\s*$", pd.NA, regex=True)
            .dropna()
            .value_counts()
        )
        if pollutants.empty:
            st.info("這個時間點沒有測站標示主要污染物（代表空氣品質良好）。")
        else:
            st.bar_chart(pollutants, horizontal=True)


# ---------- 單一測站 ----------
with tab_station:
    if tab_analysis.open and tab_station.open:
        show_history_data_warning()
        if history_query_active and not analysis_filtered.empty:
            station_base = analysis_filtered
        elif nearby_station_names:
            station_base = summary_base
        else:
            station_base = base
        names = sorted(station_base["station"].unique())
        default_index = names.index(worst["station"]) if worst["station"] in names else 0
        location = st.session_state.get("nearby_location")
        if location:
            nearest_current = nearest_stations(
                station_base[
                    (
                        station_base["publishtime"]
                        == (history_end_time if history_query_active else t_sel)
                    )
                    & station_base["station"].isin(names)
                ],
                location["latitude"],
                location["longitude"],
            )
            if not nearest_current.empty:
                default_index = names.index(nearest_current.iloc[0]["station"])

        station = st.selectbox(
            "選擇測站",
            names,
            index=default_index,
        )

        station_period = (
            analysis_filtered
            if history_query_active
            else base[base["publishtime"].dt.date == latest_current_date]
        )
        one = station_period[
            station_period["station"] == station
        ].sort_values("publishtime")
        station_time = history_end_time if history_query_active else t_sel
        current_station = one[one["publishtime"] == station_time]

        if current_station.empty:
            st.warning("這個測站在所選時間沒有資料。")
        else:
            row = current_station.iloc[0]
            col1, col2, col3, col4 = st.columns(4)

            col1.metric(
                "AQI",
                "—" if pd.isna(row["aqi"]) else f"{row['aqi']:.0f}",
            )
            col2.metric(
                "狀態",
                row["status"] if pd.notna(row["status"]) else "—",
            )
            col3.metric(
                "主要污染物",
                row["pollutant"] if pd.notna(row.get("pollutant")) else "無",
            )
            col4.metric(
                "PM2.5",
                "—" if pd.isna(row.get("pm25")) else f"{row['pm25']:.0f}",
            )

            st.info(advice(row["aqi"]))

        show_metrics = st.multiselect(
            "要畫的指標",
            metrics,
            default=[m for m in ["aqi", "pm25"] if m in metrics],
            format_func=LABELS.get,
        )

        if show_metrics:
            chart_data = one.set_index("publishtime")[show_metrics].rename(
                columns=LABELS
            )
            st.line_chart(chart_data)


# ---------- 資料 ----------
with tab_data:
    if tab_analysis.open and tab_data.open:
        show_history_data_warning()
        st.caption("呈現目前查詢時間與篩選條件下的測站觀測資料，可排序或下載 CSV。")

        columns = [
            column
            for column in [
                "publishtime", "region", "county", "sitename", "aqi",
                "status", "pollutant", "pm25", "pm10", "o3", "no2",
                "wind_speed", "latitude", "longitude",
            ]
            if column in analysis_snap.columns
        ]

        table_labels = {
            "publishtime": "發布時間",
            "region": "區域",
            "county": "縣市",
            "sitename": "測站",
            "aqi": "AQI",
            "status": "空品狀態",
            "pollutant": "主要污染物",
            "pm25": "PM2.5",
            "pm10": "PM10",
            "o3": "臭氧 O₃",
            "no2": "二氧化氮 NO₂",
            "wind_speed": "風速",
            "latitude": "緯度",
            "longitude": "經度",
        }
        st.dataframe(
            analysis_snap[columns].sort_values("aqi", ascending=False).rename(columns=table_labels),
            hide_index=True,
        )

        download1, download2 = st.columns(2)

        download1.download_button(
            "⬇ 下載所選時間點（CSV）",
            analysis_snap[columns].to_csv(index=False).encode("utf-8-sig"),
            file_name=f"aqi_{analysis_time:%Y%m%d_%H%M}.csv",
            mime="text/csv",
        )

        download2.download_button(
            "⬇ 下載全部篩選結果（CSV）",
            analysis_filtered.to_csv(index=False).encode("utf-8-sig"),
            file_name="aqi_query_filtered.csv",
            mime="text/csv",
        )


# ---------- 進階圖表：Altair 熱圖 ----------
with tab_station_time:
    if tab_history.open and tab_station_time.open:
        show_history_data_warning()
        st.subheader("縣市測站 AQI 時序分布")
        st.caption(
            "選擇縣市查看該縣市各測站隨時間的 AQI 變化；移到色塊上可查看測站、時間與 AQI。"
        )

        heatmap_data = history_filtered.dropna(subset=["aqi", "publishtime"]).copy()
        if heatmap_data.empty:
            st.info("目前篩選條件下沒有可繪製的 AQI 時序資料。")
        else:
            county_options = sorted(heatmap_data["county"].dropna().unique())
            if not county_options:
                st.info("目前篩選條件下沒有可選的縣市。")
            else:
                nearby_anchor = st.session_state.get("nearby_anchor_county")
                nearby_counties = st.session_state.get("nearby_counties", [])
                default_counties = []
                if nearby_anchor in county_options:
                    default_counties.append(nearby_anchor)
                default_counties.extend(
                    county for county in nearby_counties
                    if county in county_options and county not in default_counties
                )
                if not default_counties:
                    county_avg = heatmap_data.groupby("county")["aqi"].mean()
                    default_counties = [str(county_avg.idxmax())]
                default_counties = default_counties[:5]

                selected_before = st.session_state.get("heatmap_counties")
                if "heatmap_counties" not in st.session_state:
                    st.session_state["heatmap_counties"] = default_counties
                elif isinstance(selected_before, list):
                    st.session_state["heatmap_counties"] = [
                        county for county in selected_before if county in county_options
                    ][:5]
                else:
                    st.session_state["heatmap_counties"] = default_counties

                selected_counties = st.multiselect(
                    "選擇縣市（可多選）",
                    county_options,
                    key="heatmap_counties",
                    max_selections=5,
                    placeholder="輸入縣市名稱快速搜尋",
                    help="可同時比較最多 5 個縣市；附近縣市會優先預選。",
                )
                if not selected_counties:
                    st.info("請選擇至少一個縣市以顯示時序分布。")
                else:
                    heatmap_data = heatmap_data[
                        heatmap_data["county"].isin(selected_counties)
                    ].copy()
                    station_order = []
                    for county in selected_counties:
                        county_stations = (
                            heatmap_data.loc[heatmap_data["county"] == county]
                            .groupby("station")["aqi"]
                            .mean()
                            .sort_values(ascending=False)
                            .index.tolist()
                        )
                        station_order.extend(county_stations)

                    st.caption(
                        f"已選 {len(selected_counties)} 個縣市、"
                        f"{len(station_order)} 個測站。"
                    )
                    heatmap_data["時間"] = heatmap_data["publishtime"].dt.strftime("%m/%d %H:%M")
                    heatmap_plot_data = pd.DataFrame(
                        {
                            "時間": heatmap_data["時間"].astype(str),
                            "測站": heatmap_data["station"].astype(str),
                            "縣市": heatmap_data["county"].astype(str),
                            "AQI": pd.to_numeric(
                                heatmap_data["aqi"], errors="coerce"
                            ).astype("float64"),
                        }
                    )

                    time_order = [
                        value.strftime("%m/%d %H:%M")
                        for value in sorted(heatmap_data["publishtime"].unique())
                    ]
                    heatmap = (
                        alt.Chart(heatmap_plot_data)
                        .mark_rect(stroke="white", strokeWidth=0.4)
                        .encode(
                            x=alt.X(
                                "時間:O",
                                sort=time_order,
                                title="發布時間",
                                axis=alt.Axis(labelAngle=-45),
                            ),
                            y=alt.Y(
                                "測站:N",
                                sort=station_order,
                                title="測站",
                                axis=alt.Axis(labelLimit=260),
                            ),
                            color=alt.Color(
                                "AQI:Q",
                                title="AQI",
                                scale=alt.Scale(
                                    domain=[0, 50, 100, 150, 200, 300],
                                    range=["#00b050", "#ffd400", "#ff7e00", "#e60000", "#8f3f97", "#7e0023"],
                                    clamp=True,
                                ),
                            ),
                            tooltip=[
                                alt.Tooltip("縣市:N"),
                                alt.Tooltip("測站:N"),
                                alt.Tooltip("時間:O"),
                                alt.Tooltip("AQI:Q", format=".0f"),
                            ],
                        )
                        .properties(height=max(360, 24 * len(station_order)))
                        .interactive()
                    )
                    st.altair_chart(
                        heatmap,
                        width="stretch",
                        theme="streamlit",
                        alt="各空氣品質測站 AQI 時序分布圖",
                    )
