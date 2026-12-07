import pandas as pd
import streamlit as st
import altair as alt
from config import *
from .utils import *

def show_trend(history_filtered):
    if history_filtered.empty:
        st.info("沒有資料。")
        return
    metrics = available_metrics(history_filtered)
    if not metrics: return
    history_end_snapshot = snapshot(history_filtered)
    recent_window_data = history_filtered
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

