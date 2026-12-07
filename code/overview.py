import base64
from html import escape
import pandas as pd
import streamlit as st
import altair as alt
from config import *
from .utils import *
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


def get_location():
    result = location_component(data={"located":bool(st.session_state.get("nearby_location")),"error":None},default={"location":None,"error":None},on_location_change=lambda:None,on_error_change=lambda:None,key="nearby_device_location_component")
    if result.location: st.session_state["nearby_location"] = result.location
    if result.error: st.warning(result.error.get("message","定位失敗"))
    return st.session_state.get("nearby_location")

def show_nearby(current, location):
    if not location: return
    nearby = nearest_stations(current,location["latitude"],location["longitude"]).head(5)
    st.subheader("附近五個測站")
    st.dataframe(nearby[["county","sitename","距離（公里）","aqi","status"]],hide_index=True)


@st.cache_data
def hero_image_data_uri():
    path = BASE_DIR / "assets" / "clouds.jpg"
    return "data:image/jpeg;base64," + base64.b64encode(path.read_bytes()).decode("ascii") if path.exists() else ""


def show_aqi_hero(current, location=None, nearby_current=None, source_note="空品觀測資料"):
    """Render the original hero design using local snapshot data."""
    pool = current if nearby_current is None else nearby_current
    nearby = nearest_stations(pool, location["latitude"], location["longitude"]).head(5) if location else pool.iloc[:0]
    data = nearby if not nearby.empty else current
    valid = data.dropna(subset=["aqi"])
    current_aqi = valid.aqi.mean()
    aqi_text = f"{current_aqi:.0f}" if pd.notna(current_aqi) else "—"
    aqi_category = next((label for _, low, high, _, _, _, label in AQI_CATEGORIES if pd.notna(current_aqi) and (high is None or current_aqi <= high)), "無資料")
    hero_aqi_color = "#" + "".join(f"{v:02x}" for v in rgb_for("aqi", current_aqi, 0, 500))
    status_text_color = "#17202a" if pd.notna(current_aqi) and current_aqi <= 150 else "#fff"
    if not nearby.empty:
        first = nearby.iloc[0]
        scope_label = "你附近 · 最近 5 站平均"
        hero_place_label = str(first.county)
        hero_aqi_label = "你附近的 AQI"
        hero_location_detail = f"最近測站：{first.county} {first.sitename} · {first['距離（公里）']:.1f} 公里"
        highest_station_label = "附近最高測站"
    else:
        counties = list(current.county.dropna().unique())
        scope_label = "所選地區 · 測站平均"
        hero_place_label = counties[0] if len(counties) == 1 else "全台" if len(counties) == 22 else f"{len(counties)} 個縣市"
        hero_aqi_label = "平均 AQI"
        hero_location_detail = "尚未取得定位，顯示所選地區資料。" if not location else "附近測站無座標，顯示所選地區資料。"
        highest_station_label = "最高 AQI 測站"
    worst = valid.loc[valid.aqi.idxmax()] if not valid.empty else None
    worst_text = f"{worst.sitename}　AQI {worst.aqi:.0f}" if worst is not None else "—"
    summary_station_count = f"{len(valid)} / {len(data)} 個有效測站"

    t_sel = data.publishtime.max()
    time_text = t_sel.strftime("%Y/%m/%d %H:%M") if pd.notna(t_sel) else "—"
    image_uri = hero_image_data_uri()
    st.html(f"""
            <style>
              .aqi-hero {{
                position: relative;
                isolation: isolate;
                overflow: hidden;
                min-height: 310px;
                box-sizing: border-box;
                display: grid;
                grid-template-columns: minmax(0, .9fr) minmax(0, 1.25fr) minmax(0, .9fr);
                align-items: center;
                gap: clamp(1.25rem, 3vw, 3rem);
                padding: clamp(1.4rem, 3.5vw, 2.5rem);
                border: 1px solid rgba(255, 255, 255, .42);
                border-radius: 20px;
                background-image:
                  linear-gradient(90deg, rgba(7, 24, 42, .9) 0%, rgba(7, 25, 43, .78) 48%, rgba(7, 25, 43, .55) 100%),
                  url('{image_uri}');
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
                color: {status_text_color};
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
                <div class="aqi-hero__reading"><span class="aqi-hero__value">{aqi_text}</span><span class="aqi-hero__unit">AQI</span><span class="aqi-hero__status">{escape(aqi_category)}</span></div>
                <p class="aqi-hero__subtitle">{escape(advice(current_aqi))}</p>
              </div>
              <div class="aqi-hero__details">
                <div class="aqi-hero__summary">
                  <div><small>{highest_station_label}</small><strong>{escape(worst_text)}</strong></div>
                  <div><small>統計測站</small><strong>{escape(summary_station_count)}</strong></div>
                </div>
                <div class="aqi-hero__meta">{escape(source_note)} · 測站資料 {escape(time_text)}</div>
              </div>
            </section>
            """, width="stretch")

def show_overview(current, history, location=None, nearby_current=None, source_note="空品觀測資料"):
    if current.empty: return st.info("沒有資料。")
    show_aqi_hero(current, location, nearby_current, source_note)
    pool = current if nearby_current is None else nearby_current
    data = nearest_stations(pool,location["latitude"],location["longitude"]).head(5) if location else current
    if data.empty: data = current
    if data.empty: return st.info("沒有測站。")
    st.caption(f"資料時間：{current.publishtime.max()}；統計範圍：{'附近五站' if location else '所選地區'}")
    mean = data.aqi.mean()
    st.metric("AQI > 100",int(data.aqi.gt(100).sum()))
    previous = history[history.publishtime < current.publishtime.max()]
    pairs = data[["station","aqi"]].merge(snapshot(previous)[["station","aqi"]],on="station",suffixes=("_now","_before")).dropna()
    st.metric("平均 AQI 變化",f"{(pairs.aqi_now-pairs.aqi_before).mean():+.1f}" if len(pairs) else "—")
    st.caption(f"與前一個可用時間點比較，共 {len(pairs)} 個有效共同測站。")
