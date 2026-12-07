import pandas as pd
import streamlit as st
import altair as alt
from config import *
from .utils import *

def show_data_table(analysis_filtered):
    if analysis_filtered.empty: return st.info("沒有資料。")
    analysis_snap = snapshot(analysis_filtered)
    analysis_time = analysis_snap.publishtime.max()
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

