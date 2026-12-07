import pandas as pd
import streamlit as st
import altair as alt
from config import *
from .utils import *

def show_analysis(analysis_snap):
    if analysis_snap.empty:
        st.info("沒有資料。")
        return
    metrics = available_metrics(analysis_snap)
    if not metrics: return
    status_opts = STATUS_ORDER + [x for x in analysis_snap.status.dropna().unique() if x not in STATUS_ORDER]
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


