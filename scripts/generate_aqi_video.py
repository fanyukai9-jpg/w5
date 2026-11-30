"""Render recent hourly AQI snapshots as a downloadable MP4 map animation."""

import json
import sys
from pathlib import Path

import imageio.v2 as imageio
import matplotlib
import numpy as np

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Polygon
from matplotlib.lines import Line2D
import pandas as pd


TAIPEI = "Asia/Taipei"
AQI_COLORS = [
    (50, "#29b765"),
    (100, "#f3ca32"),
    (150, "#f28b32"),
    (200, "#e34b45"),
    (300, "#8b5db7"),
    (float("inf"), "#7e0023"),
]


def load_snapshots(data_dir: Path) -> pd.DataFrame:
    files = [*sorted((data_dir / "history").glob("*.json")), data_dir / "current.json"]
    records_by_key = {}
    for path in files:
        if not path.is_file():
            continue
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            print(f"Skipping invalid snapshot {path.name}: {error}")
            continue
        for record in payload.get("records", []):
            if not isinstance(record, dict):
                continue
            row = {str(key).strip().lower(): value for key, value in record.items()}
            published = row.get("publishtime") or row.get("datacreationdate")
            if published and not row.get("publishtime"):
                row["publishtime"] = published
            station = row.get("siteid")
            if not station and row.get("county") and row.get("sitename"):
                station = (row["county"], row["sitename"])
            if published and station:
                records_by_key[(str(station), str(published))] = row

    if not records_by_key:
        raise RuntimeError("No usable AQI records found in the snapshot directory.")

    frame = pd.DataFrame(records_by_key.values())
    for field in ("longitude", "latitude", "aqi"):
        frame[field] = pd.to_numeric(frame.get(field), errors="coerce")
    frame["publishtime"] = frame["publishtime"].map(
        lambda value: pd.to_datetime(value, errors="coerce")
    )
    frame = frame.dropna(subset=["longitude", "latitude", "aqi", "publishtime"])
    site_ids = frame.get("siteid", pd.Series(index=frame.index, dtype="string"))
    counties = frame.get("county", pd.Series("", index=frame.index)).fillna("").astype(str)
    site_names = frame.get("sitename", pd.Series("", index=frame.index)).fillna("").astype(str)
    station_keys = site_ids.fillna("").astype(str)
    missing_ids = station_keys.eq("")
    station_keys.loc[missing_ids] = counties.loc[missing_ids] + "|" + site_names.loc[missing_ids]
    frame["station_key"] = station_keys
    frame = frame.drop_duplicates(["station_key", "publishtime"], keep="last")
    frame = frame[frame["longitude"].between(117, 123.5) & frame["latitude"].between(20, 27.5)]
    frame["frame_time"] = frame["publishtime"].dt.floor("h")
    if frame.empty:
        raise RuntimeError("AQI records have no valid coordinates, values, or timestamps.")
    return frame


def add_county_boundaries(axis, boundary_file: Path):
    if not boundary_file.is_file():
        return
    try:
        features = json.loads(boundary_file.read_text(encoding="utf-8")).get("features", [])
    except (OSError, json.JSONDecodeError):
        return
    for feature in features:
        geometry = feature.get("geometry") or {}
        kind, coordinates = geometry.get("type"), geometry.get("coordinates", [])
        polygons = [coordinates] if kind == "Polygon" else coordinates if kind == "MultiPolygon" else []
        for polygon in polygons:
            if not polygon:
                continue
            exterior = polygon[0]
            if len(exterior) < 3:
                continue
            axis.add_patch(
                Polygon(
                    exterior,
                    closed=True,
                    facecolor="#223447",
                    edgecolor="#718398",
                    linewidth=0.65,
                    zorder=1,
                )
            )


def color_for_aqi(value: float) -> str:
    return next(color for threshold, color in AQI_COLORS if value <= threshold)


def render_video(frame: pd.DataFrame, boundary_file: Path, output_file: Path):
    frames = sorted(frame["frame_time"].dropna().unique())
    output_file.parent.mkdir(parents=True, exist_ok=True)
    with imageio.get_writer(
        output_file,
        format="FFMPEG",
        mode="I",
        fps=2,
        codec="libx264",
        quality=8,
        macro_block_size=16,
        ffmpeg_params=["-movflags", "+faststart"],
    ) as writer:
        for value in frames:
            stamp = pd.Timestamp(value)
            if stamp.tzinfo is None:
                stamp = stamp.tz_localize(TAIPEI)
            else:
                stamp = stamp.tz_convert(TAIPEI)
            observations = frame[frame["frame_time"] == value]
            fig, axis = plt.subplots(figsize=(8, 8.96), dpi=100)
            fig.patch.set_facecolor("#101923")
            axis.set_facecolor("#101923")
            add_county_boundaries(axis, boundary_file)
            colors = [color_for_aqi(float(aqi)) for aqi in observations["aqi"]]
            sizes = observations["aqi"].clip(lower=0, upper=200) * 0.42 + 22
            axis.scatter(
                observations["longitude"],
                observations["latitude"],
                s=sizes,
                c=colors,
                edgecolors="#f3f6f8",
                linewidths=0.35,
                alpha=0.94,
                zorder=2,
            )
            axis.set_xlim(119.0, 122.2)
            axis.set_ylim(21.7, 25.5)
            axis.set_aspect("equal", adjustable="box")
            axis.axis("off")
            average = observations["aqi"].mean()
            axis.set_title(
                f"TAIWAN AIR QUALITY   ·   {stamp:%Y/%m/%d %H:%M}",
                color="#f5f7fa",
                fontsize=15,
                fontweight="bold",
                loc="left",
                pad=20,
            )
            fig.text(
                0.12,
                0.08,
                f"Average AQI  {average:.0f}     {len(observations)} monitoring stations",
                color="#d8e1ea",
                fontsize=11,
            )
            labels = ("0–50", "51–100", "101–150", "151–200", "201–300", ">300")
            legend = [
                Line2D(
                    [0], [0], marker="o", linestyle="none", markersize=7,
                    markerfacecolor=color, markeredgecolor="#f3f6f8", label=label,
                )
                for (threshold, color), label in zip(AQI_COLORS, labels)
            ]
            fig.legend(
                handles=legend,
                loc="lower center",
                bbox_to_anchor=(0.54, 0.035),
                ncol=6,
                frameon=False,
                labelcolor="#cad4df",
                fontsize=9,
            )
            fig.tight_layout(rect=(0.06, 0.12, 0.96, 0.94))
            fig.canvas.draw()
            image = np.asarray(fig.canvas.buffer_rgba())[:, :, :3].copy()
            writer.append_data(image)
            plt.close(fig)
    print(f"Rendered {len(frames)} AQI frames into {output_file}.")


def main():
    if len(sys.argv) != 4:
        raise SystemExit(
            "Usage: generate_aqi_video.py DATA_DIRECTORY COUNTY_GEOJSON OUTPUT_MP4"
        )
    data_dir, boundary_file, output_file = map(Path, sys.argv[1:])
    render_video(load_snapshots(data_dir), boundary_file, output_file)


if __name__ == "__main__":
    main()
