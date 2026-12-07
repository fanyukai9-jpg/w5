import pandas as pd
import streamlit as st
import altair as alt
from config import *
from .utils import *
import json
import pydeck as pdk
from math import ceil, log, pi, tan, radians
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
                    "dragPan": True,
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
    path = COUNTY_MAP_PATH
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



def show_map(data, location=None):
    st.subheader("空品地圖")
    level = st.selectbox("AQI 分級", ["全部"] + [x[6] for x in AQI_CATEGORIES], key="local_map_grade")
    if level != "全部":
        _, lo, hi, *_ = next(x for x in AQI_CATEGORIES if x[6] == level)
        data = data[data.aqi.ge(lo) if lo == 0 else data.aqi.gt(lo)]
        if hi is not None: data = data[data.aqi.le(hi)]
    focus = st.session_state.get("map_focus_county")
    center, zoom = county_view([focus]) if focus else ((23.7,121.0),6.4)
    reset_col, hint_col = st.columns([1, 3])
    if reset_col.button("恢復全台視野",key="map_reset"):
        st.session_state["map_focus_county"] = None
        st.rerun()
    hint_col.caption("點選地圖縣市可聚焦；側欄「縣市」可篩選資料。按左側按鈕回到全台視野。")
    if data.empty and not location: return st.info("沒有符合條件的測站。")
    draw_map(data,"aqi",0,300,st.empty(),center=center,zoom=zoom,focused_county=focus,location=location)
