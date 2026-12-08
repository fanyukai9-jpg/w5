import streamlit as st
import pandas as pd
from streamlit_autorefresh import st_autorefresh
import importlib.util
import sys
import json
from pathlib import Path
folder = Path(__file__).resolve().parent / "code"
if "aqi_modules" not in sys.modules:
    spec = importlib.util.spec_from_file_location("aqi_modules", folder / "__init__.py", submodule_search_locations=[str(folder)])
    package = importlib.util.module_from_spec(spec)
    sys.modules["aqi_modules"] = package
    spec.loader.exec_module(package)
from config import HISTORY_DATA_PATH, COUNTY_MAP_PATH, REGIONS, COUNTY_TO_REGION
from aqi_modules.data_loader import load_recent_data, query_history, clear_remote_cache
from aqi_modules.utils import snapshot
from aqi_modules.overview import get_location, show_overview, show_nearby
from aqi_modules.map_view import show_map
from aqi_modules.trend import show_trend
from aqi_modules.interval_compare import show_interval_compare
from aqi_modules.heatmap import show_heatmap
from aqi_modules.analysis import show_analysis
from aqi_modules.station import show_station
from aqi_modules.data_table import show_data_table
st.set_page_config(page_title="呼吸地圖｜即時空品與歷史變化",layout="wide")
# ---------- 共用資料 ----------
with st.sidebar:
    st.title("呼吸地圖")
    st.caption("透過即時空品觀測、時空視覺化與比較分析，為日常活動安排提供參考。")
with st.sidebar.expander("資料更新", expanded=False):
    refresh_mode = st.radio("更新頻率", ["每 15 分鐘更新", "手動更新"])
    if st.button("立即更新資料"):
        if not clear_remote_cache():
            st.info("5 分鐘內已有人更新過資料，請稍後再試。")
if refresh_mode == "每 15 分鐘更新":
    st_autorefresh(interval=900000, key="aqi_refresh")
recent, fetched, source, errors = load_recent_data()
data = recent


PAGE_TITLES = {
    "即時概況": "即時空品概況",
    "空品地圖": "空品地圖",
    "時間趨勢": "空氣品質時間趨勢",
    "區間比較": "空氣品質區間比較",
    "時序熱圖": "空氣品質時序熱圖",
    "區域比較": "空氣品質區域比較",
    "測站分析": "測站分析",
    "資料下載": "空品資料查詢與下載",
}
TIME_PAGES = {"時間趨勢", "區間比較", "時序熱圖", "區域比較", "測站分析", "資料下載"}

NAV_GROUPS = {
    "現在與附近": ["即時概況", "空品地圖"],
    "歷史查詢": ["區間比較", "時間趨勢", "時序熱圖"],
    "分析與資料": ["區域比較", "測站分析", "資料下載"],
}

# ---------- 縣市順序與定位 ----------
# 依區域分組，區域內大致由北往南、同緯度由東往西。
COUNTY_ORDER = [
    "基隆市", "臺北市", "新北市", "桃園市", "新竹縣", "新竹市",
    "苗栗縣", "臺中市", "南投縣", "彰化縣", "雲林縣",
    "嘉義縣", "嘉義市", "臺南市", "高雄市", "屏東縣",
    "宜蘭縣", "花蓮縣", "臺東縣", "連江縣", "金門縣", "澎湖縣",
]

@st.cache_data
def county_boundaries(version):
    return json.loads(COUNTY_MAP_PATH.read_text(encoding="utf-8"))["features"]


def inside_ring(x, y, ring):
    inside = False
    for a, b in zip(ring, ring[1:] + ring[:1]):
        x1, y1 = a[:2]
        x2, y2 = b[:2]
        if (y1 > y) != (y2 > y) and x < (x2-x1)*(y-y1)/(y2-y1)+x1:
            inside = not inside
    return inside


def locate_county(location):
    x, y = float(location["longitude"]), float(location["latitude"])
    for feature in county_boundaries(COUNTY_MAP_PATH.stat().st_mtime_ns):
        geometry = feature.get("geometry") or {}
        coords = geometry.get("coordinates", [])
        polygons = [coords] if geometry.get("type") == "Polygon" else coords if geometry.get("type") == "MultiPolygon" else []
        for polygon in polygons:
            if polygon and inside_ring(x, y, polygon[0]) and not any(inside_ring(x, y, hole) for hole in polygon[1:]):
                return feature["properties"].get("COUNTYNAME", "").replace("台", "臺")
    return None


def choose_counties(values):
    st.session_state["global_counties"] = values

# ---------- 側邊欄 ----------
with st.sidebar:
    if st.session_state.get("nav_page") not in PAGE_TITLES:
        st.session_state["nav_page"] = "即時概況"
    # 三組 radio 共用單一頁面狀態；未選中的分類不顯示選取圓點。
    def change_nav(key):
        target = st.session_state[key]
        if target is not None:
            st.session_state["nav_page"] = target

    for i, (group, items) in enumerate(NAV_GROUPS.items()):
        key = f"nav_radio_{i}"
        active = st.session_state["nav_page"]
        st.session_state[key] = active if active in items else None
        with st.expander(group, expanded=(i == 0)):
            st.radio(group, items, index=None, key=key,
                     label_visibility="collapsed", on_change=change_nav, args=(key,))
    page = st.session_state["nav_page"]
    st.divider()
    available = set(data.county.unique())
    counties = [c for c in COUNTY_ORDER if c in available]
    counties += sorted(available - set(counties))
    if "global_counties" not in st.session_state:
        st.session_state["global_counties"] = counties.copy()
    st.session_state["global_counties"] = [c for c in st.session_state["global_counties"] if c in counties]
    county_slot = st.container()
    time_slot = st.container()
    # 定位元件常駐，切換分頁不會重新建立定位流程。
    st.divider()
    location = get_location()
    if location:
        event = (location.get("requestedAt"), location.get("latitude"), location.get("longitude"))
        if event != st.session_state.get("applied_location_event"):
            st.session_state["applied_location_event"] = event
            county = locate_county(location)
            region = COUNTY_TO_REGION.get(county)
            if region:
                regional = [c for c in counties if c in REGIONS[region]]
                if regional:
                    choose_counties(regional)
    with county_slot:
        st.caption("縣市快捷選擇（取代目前選擇）")
        for names in [("全選", "離島"), ("北部", "中部"), ("南部", "東部")]:
            cols = st.columns(2)
            for col, name in zip(cols, names):
                values = counties if name == "全選" else [c for c in counties if c in REGIONS[name]]
                col.button(name, key=f"county_preset_{name}", on_click=choose_counties, args=(values,), use_container_width=True)
        picks = st.multiselect("縣市", counties, key="global_counties")

    with time_slot:
        if page in TIME_PAGES:
            latest = pd.Timestamp(recent.publishtime.max())
            earliest = (latest - pd.DateOffset(months=6)).date()
            with st.form("history_dates"):
                dates = st.date_input("歷史查詢日期", value=(max(earliest, (latest-pd.Timedelta(days=1)).date()), latest.date()), min_value=earliest, max_value=latest.date())
                apply = st.form_submit_button("查詢歷史資料")
            if apply and len(dates) == 2:
                st.session_state["history_dates_applied"] = tuple(dates)
                st.session_state.pop("saved_time_range", None)
                st.session_state.pop("sidebar_time_range", None)
            selected = st.session_state.get("history_dates_applied")
            if selected:
                qstart = pd.Timestamp(selected[0]); qend = min(pd.Timestamp(selected[1])+pd.Timedelta(days=1)-pd.Timedelta(seconds=1), latest)
                if source.startswith("本地備援"):
                    data = recent[recent.publishtime.between(qstart,qend)]
                else:
                    data, failed, total = query_history(recent,qstart,qend)
                    if failed: st.warning(f"{failed}/{total} 個月份下載失敗，結果可能不完整。")
            times = sorted(data.publishtime.dropna().unique())
            if len(times) > 1:
                saved = st.session_state.get("saved_time_range", (times[0],times[-1]))
                if any(t not in times for t in saved): saved = (times[0],times[-1])
                start,end = st.select_slider("時間區間", options=times, value=saved, format_func=lambda t: pd.Timestamp(t).strftime("%m/%d %H:%M"), key="sidebar_time_range")
                st.session_state["saved_time_range"] = (start,end)
            elif len(times)==1: st.caption(f"資料時間：{times[0]}")
        else:
            times = []

# ---------- 共用篩選 ----------
filtered = data[data.county.isin(picks)]
if page in TIME_PAGES and len(times) > 1:
    filtered = filtered[filtered.publishtime.between(start, end)]

# ---------- 主頁面 ----------
st.title(PAGE_TITLES[page])
st.caption(f"資料來源：{source}｜最新觀測：{recent.publishtime.max()}" + (f"｜抓取時間：{fetched:%Y/%m/%d %H:%M}" if fetched else ""))
for error in errors: st.warning(error)
if source.startswith(("本地備援", "沿用")): st.warning("目前顯示備援資料，並非即時觀測。")
elif pd.Timestamp(recent.publishtime.max()) < pd.Timestamp.now(tz="Asia/Taipei").tz_localize(None).floor("h") - pd.Timedelta(hours=1): st.warning("最新觀測時間較舊，請留意資料時效。")

if filtered.empty: st.info("沒有符合條件的資料。")
elif page == "即時概況":
    show_overview(snapshot(recent)[lambda d: d.county.isin(picks)], recent, location, snapshot(recent), source)
    show_nearby(snapshot(recent),location)
elif page == "空品地圖": show_map(snapshot(recent)[lambda d: d.county.isin(picks)],location)
elif page == "時間趨勢": show_trend(filtered)
elif page == "區間比較": show_interval_compare(filtered)
elif page == "時序熱圖": show_heatmap(filtered)
elif page == "區域比較": show_analysis(snapshot(filtered))
elif page == "測站分析": show_station(filtered)
elif page == "資料下載": show_data_table(filtered)
