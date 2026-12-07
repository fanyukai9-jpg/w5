import pandas as pd
import streamlit as st
from math import radians, sin, cos, asin, sqrt
from config import *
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


def snapshot(data):
    return data[data.publishtime == data.publishtime.max()].copy()

def available_metrics(data):
    return [m for m in LABELS if m in data and data[m].notna().any()]
