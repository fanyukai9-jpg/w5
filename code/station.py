import pandas as pd
import streamlit as st
import altair as alt
from config import *
from .utils import *

def show_station(data):
    if data.empty: return st.info("沒有資料。")
    station = st.selectbox("選擇測站", sorted(data.station.unique()), key="detail_station")
    one = data[data.station == station].sort_values("publishtime")
    now = one[one.publishtime == data.publishtime.max()]
    if now.empty: st.warning("測站在期末沒有資料。")
    else:
        row = now.iloc[0]
        for col, field in zip(st.columns(4), ["aqi","status","pollutant","pm25"]):
            value = row.get(field)
            col.metric(LABELS.get(field, {"status":"狀態","pollutant":"主要污染物"}.get(field,field)), "—" if pd.isna(value) else str(value))
        st.info(advice(row.aqi))
    metrics = available_metrics(one)
    picks = st.multiselect("要畫的指標",metrics,default=[m for m in ["aqi","pm25"] if m in metrics],format_func=LABELS.get,key="detail_metrics")
    if picks: st.line_chart(one.set_index("publishtime")[picks].rename(columns=LABELS))
