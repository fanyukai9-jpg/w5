import pandas as pd
import streamlit as st
import altair as alt
from config import *
from .utils import *

def show_interval_compare(history_filtered):
    history_times = sorted(history_filtered.publishtime.unique())
    history_end_time = history_filtered.publishtime.max() if len(history_times) else None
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

