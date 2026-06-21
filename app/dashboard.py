import html
import json
import os
import sys
from datetime import datetime, time, timedelta
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import requests
import streamlit as st
import streamlit.components.v1 as components
from dotenv import load_dotenv

from backend.sample_data import STATIONS

load_dotenv()

API_BASE_URL = os.getenv("KTTV_API_BASE_URL", "http://localhost:8000")
st.set_page_config(page_title="Giám sát KTTV", page_icon="🌧️", layout="wide")
now_time = datetime.now().replace(second=0, microsecond=0)

if "pending_start" not in st.session_state:
    st.session_state.pending_start = now_time - timedelta(hours=72)
if "pending_end" not in st.session_state:
    st.session_state.pending_end = now_time
if "applied_start" not in st.session_state:
    st.session_state.applied_start = st.session_state.pending_start
if "applied_end" not in st.session_state:
    st.session_state.applied_end = st.session_state.pending_end
if "pending_start_date" not in st.session_state:
    st.session_state.pending_start_date = st.session_state.pending_start.date()
if "pending_start_clock" not in st.session_state:
    st.session_state.pending_start_clock = st.session_state.pending_start.strftime("%H:%M")
if "pending_end_date" not in st.session_state:
    st.session_state.pending_end_date = st.session_state.pending_end.date()
if "pending_end_clock" not in st.session_state:
    st.session_state.pending_end_clock = st.session_state.pending_end.strftime("%H:%M")

start_time = st.session_state.applied_start
end_time = st.session_state.applied_end
selected_range_hours = (end_time - start_time).total_seconds() / 3600
selected_range_hours_text = (
    f"{int(selected_range_hours)}"
    if selected_range_hours.is_integer()
    else f"{selected_range_hours:.1f}"
)
rain_range_label = f"Mưa {selected_range_hours_text}h"


def load_api(path: str, fallback, params: dict | None = None):
    try:
        response = requests.get(f"{API_BASE_URL}{path}", params=params, timeout=1.5)
        response.raise_for_status()
        return response.json()
    except requests.RequestException:
        return fallback


def trigger_auto_station_sync():
    try:
        requests.post(
            f"{API_BASE_URL}/sync-auto-stations",
            params={"hours": 72},
            timeout=1.5,
        )
    except requests.RequestException:
        pass


def trigger_hydrology_station_sync():
    try:
        requests.post(
            f"{API_BASE_URL}/sync-hydrology-stations",
            params={"hours": 72},
            timeout=1.5,
        )
    except requests.RequestException:
        pass


@st.cache_data(ttl=60, show_spinner=False)
def load_current_water_level(
    station_id: str,
    range_start: str,
    range_end: str,
):
    observations = load_api(
        "/water-levels",
        [],
        params={
            "station_id": station_id,
            "start_time": range_start,
            "end_time": range_end,
        },
    )
    if not observations:
        return None
    latest = max(observations, key=lambda item: item["observed_at"])
    return {
        "value": float(latest["water_level"]),
        "observed_at": latest["observed_at"],
    }


def as_records(items):
    return [item.model_dump() if hasattr(item, "model_dump") else item for item in items]


trigger_auto_station_sync()
trigger_hydrology_station_sync()
weather = load_api(
    "/weather",
    [],
    params={
        "start_time": start_time.isoformat(),
        "end_time": end_time.isoformat(),
    },
)
stations = load_api("/stations", as_records(STATIONS))
storm_track = load_api("/storm-track", [])
alerts = load_api("/alerts", [])
hydrology_levels = load_api("/hydrology-levels", [])
sync_status = load_api("/sync-auto-stations/status", {})
hydrology_sync_status = load_api("/sync-hydrology-stations/status", {})
data_status = load_api("/data-status", {})
summary = load_api(
    "/overview",
    {
        "hottest_station": None,
        "highest_temperature": None,
        "coldest_station": None,
        "lowest_temperature": None,
        "rainiest_station": "Chưa có dữ liệu",
        "highest_rain_24h": 0,
        "average_rain": 0,
        "strongest_wind_station": None,
        "strongest_wind": None,
        "average_humidity": None,
        "average_pressure": None,
        "active_storms": 0,
    },
)

weather_columns = [
    "station_id",
    "station_name",
    "observed_at",
    "temperature",
    "temperature_max",
    "temperature_min",
    "rain_1h",
    "rain_6h",
    "rain_24h",
    "wind_speed",
    "wind_direction",
    "humidity",
    "pressure",
]
weather_df = pd.DataFrame(weather, columns=weather_columns)
stations_df = pd.DataFrame(stations)
storm_df = pd.DataFrame(storm_track)
hydrology_levels_df = pd.DataFrame(
    hydrology_levels,
    columns=["station_id", "station_name", "river", "alarm_1", "alarm_2", "alarm_3", "historical_max"],
)
alerts_df = pd.DataFrame(alerts)

if not weather_df.empty:
    weather_df["observed_at"] = pd.to_datetime(weather_df["observed_at"], errors="coerce", utc=True)
    latest_weather_df = (
        weather_df.sort_values("observed_at")
        .drop_duplicates(subset=["station_id"], keep="last")
        .reset_index(drop=True)
    )
else:
    latest_weather_df = weather_df.copy()

weather_stations_df = stations_df[stations_df["station_type"] == "weather"].copy()
all_weather_df = weather_stations_df.merge(
    latest_weather_df,
    how="left",
    left_on="id",
    right_on="station_id",
    suffixes=("", "_observation"),
)
weather_map_df = all_weather_df.copy()


def format_data_time(value) -> str:
    parsed = pd.to_datetime(value, errors="coerce", utc=True)
    if pd.isna(parsed):
        return "Chưa có"
    return parsed.tz_convert("Asia/Ho_Chi_Minh").strftime("%H:%M %d/%m")


def format_observation_time(value) -> str:
    parsed = pd.to_datetime(value, errors="coerce")
    if pd.isna(parsed):
        return "Chưa có"
    if parsed.tzinfo is not None:
        parsed = parsed.tz_localize(None)
    return parsed.strftime("%H:%M %d/%m")


def freshness_text(value) -> str:
    parsed = pd.to_datetime(value, errors="coerce", utc=True)
    if pd.isna(parsed):
        return "Chưa có dữ liệu"
    age_hours = max(
        0,
        (pd.Timestamp.now(tz="UTC") - parsed).total_seconds() / 3600,
    )
    if age_hours <= 3:
        return "Mới"
    if age_hours <= 24:
        return "Chậm"
    return "Cũ"


def temperature_tone_inline(value) -> str:
    if pd.isna(value):
        return "normal"
    if float(value) >= 38:
        return "danger"
    if float(value) >= 35:
        return "watch"
    return "normal"


def rain_tone_inline(value) -> str:
    if pd.isna(value):
        return "normal"
    if float(value) >= 100:
        return "danger"
    if float(value) >= 50:
        return "watch"
    return "normal"


def wind_tone_inline(value) -> str:
    if pd.isna(value):
        return "normal"
    if float(value) >= 15:
        return "danger"
    if float(value) >= 10:
        return "watch"
    return "normal"


def water_tone_inline(value, alarm_1, alarm_2, alarm_3) -> str:
    if pd.isna(value) or pd.isna(alarm_1):
        return "normal"
    if float(value) >= float(alarm_3):
        return "danger"
    if float(value) >= float(alarm_1):
        return "watch"
    return "normal"


st.markdown(
    """
    <style>
    [data-testid="stSidebar"] {
        background: #06233c;
        color: #f8fbff;
    }
    [data-testid="stSidebar"] * {
        color: #f8fbff;
    }
    [data-testid="stSidebar"] input {
        color: #0b1726;
    }
    .st-key-pending_start_date,
    .st-key-pending_end_date {
        max-width: 165px;
    }
    .st-key-pending_start_clock,
    .st-key-pending_end_clock {
        max-width: 92px;
    }
    .st-key-apply_time_range {
        max-width: 92px;
        padding-top: 28px;
    }
    .st-key-pending_start_date input,
    .st-key-pending_end_date input,
    .st-key-pending_start_clock input,
    .st-key-pending_end_clock input {
        min-height: 38px;
        padding-left: 9px;
        padding-right: 9px;
    }
    [data-testid="stSidebar"] .st-key-module_tabs [role="radiogroup"] {
        display: flex;
        gap: 6px;
    }
    [data-testid="stSidebar"] .st-key-module_tabs label {
        flex: 1;
        align-items: center;
        justify-content: center;
        margin: 0;
        padding: 9px 8px;
        border: 1px solid #c7d5e3;
        border-radius: 7px;
        background: #ffffff;
        cursor: pointer;
    }
    [data-testid="stSidebar"] .st-key-module_tabs label > div:first-child {
        display: none;
    }
    [data-testid="stSidebar"] .st-key-module_tabs label:has(input:checked) {
        background: #1874c9;
        border-color: #1874c9;
    }
    [data-testid="stSidebar"] .st-key-module_tabs label * {
        color: #17324d !important;
        font-size: 0.86rem;
        font-weight: 800;
    }
    [data-testid="stSidebar"] .st-key-module_tabs label:has(input:checked) * {
        color: #ffffff !important;
    }
    [data-testid="stSidebar"] .st-key-module_tabs [data-testid="stMarkdownContainer"] p {
        margin: 0;
        width: 100%;
        text-align: center;
    }
    [data-testid="stSidebar"] .st-key-status_filter [role="radiogroup"],
    [data-testid="stSidebar"] .st-key-type_filter [role="radiogroup"] {
        display: flex;
        gap: 4px;
    }
    [data-testid="stSidebar"] .st-key-status_filter label,
    [data-testid="stSidebar"] .st-key-type_filter label {
        flex: 1 1 0;
        width: 0;
        align-items: center;
        justify-content: center;
        min-height: 34px;
        margin: 0;
        padding: 6px 5px;
        border: 1px solid #c7d5e3;
        border-radius: 6px;
        background: #ffffff;
        cursor: pointer;
    }
    [data-testid="stSidebar"] .st-key-status_filter label > div:first-child,
    [data-testid="stSidebar"] .st-key-type_filter label > div:first-child {
        display: none;
    }
    [data-testid="stSidebar"] .st-key-status_filter label *,
    [data-testid="stSidebar"] .st-key-type_filter label * {
        color: #17324d !important;
        font-size: 0.72rem;
        font-weight: 700;
        white-space: nowrap;
    }
    [data-testid="stSidebar"] .st-key-status_filter label:has(input:checked),
    [data-testid="stSidebar"] .st-key-type_filter label:has(input:checked) {
        background: #1874c9;
        border-color: #1874c9;
    }
    [data-testid="stSidebar"] .st-key-status_filter label:has(input:checked) *,
    [data-testid="stSidebar"] .st-key-type_filter label:has(input:checked) * {
        color: #ffffff !important;
    }
    [data-testid="stSidebar"] .st-key-status_filter [data-testid="stMarkdownContainer"] p,
    [data-testid="stSidebar"] .st-key-type_filter [data-testid="stMarkdownContainer"] p {
        margin: 0;
        width: 100%;
        text-align: center;
    }
    [data-testid="stSidebar"] {
        min-width: 310px;
        max-width: 310px;
    }
    [data-testid="stSidebar"] [class*="st-key-sidebar_station_"] label p {
        font-size: 0.82rem;
        line-height: 1.35;
    }
    [data-testid="stSidebar"] [class*="st-key-sidebar_station_"] label {
        display: flex;
        width: 100%;
        min-width: 100%;
        max-width: 100%;
        align-items: center;
        border: 1px solid #d6e0ea;
        border-radius: 6px;
        background: #f7f9fc;
        padding: 8px 7px;
        margin: 0 0 5px;
    }
    [data-testid="stSidebar"] [class*="st-key-sidebar_station_"] label * {
        color: #17324d !important;
    }
    [data-testid="stSidebar"] [class*="st-key-sidebar_station_"] [role="radiogroup"] {
        width: 100%;
    }
    [data-testid="stSidebar"] [class*="st-key-sidebar_station_"] [data-testid="stMarkdownContainer"] {
        width: 100%;
    }
    [data-testid="stSidebar"] [class*="st-key-sidebar_station_"] label:has(input:checked) {
        background: #dcecff;
        border-color: #4285c5;
    }
    [data-testid="stSidebar"] [class*="st-key-sidebar_station_"] label:has(input:checked) * {
        color: #0b4f8a !important;
        font-weight: 700;
    }
    .sidebar-brand {
        color: #ffffff;
        font-size: 1.15rem;
        font-weight: 800;
        letter-spacing: 0;
    }
    .sidebar-meta {
        color: #b9cce0;
        font-size: 0.76rem;
        margin-top: 3px;
    }
    .sidebar-counts {
        display: flex;
        gap: 12px;
        color: #d7e4f1;
        font-size: 0.76rem;
        margin: 8px 0 4px;
    }
    .sidebar-counts strong {
        color: #ffffff;
    }
    .sidebar-alert {
        border-left: 3px solid #e3a313;
        padding: 7px 9px;
        margin: 6px 0;
        background: rgba(255,255,255,.06);
        font-size: 0.78rem;
    }
    .block-container {
        padding-top: 1rem;
        padding-bottom: 1.5rem;
    }
    .metric-band {
        border: 1px solid #dde6f2;
        border-radius: 8px;
        padding: 12px;
        min-height: 92px;
        background: #ffffff;
    }
    .metric-band p {
        margin: 0;
        color: #52647a;
        font-size: 0.76rem;
        font-weight: 700;
        text-transform: uppercase;
    }
    .metric-band strong {
        color: #0f4fa8;
        display: block;
        font-size: 1.45rem;
        margin-top: 6px;
    }
    .metric-band span {
        color: #43556a;
        font-size: 0.84rem;
    }
    .tone-normal {
        border-color: #b9dfc7;
        background: #f2fbf5;
    }
    .tone-normal strong, .tone-normal .hydro-current, .tone-normal .hydro-delta {
        color: #148447;
    }
    .tone-watch {
        border-color: #efd482;
        background: #fffaf0;
    }
    .tone-watch strong, .tone-watch .hydro-current, .tone-watch .hydro-delta {
        color: #b77900;
    }
    .tone-danger {
        border-color: #efb2b7;
        background: #fff4f4;
    }
    .tone-danger strong, .tone-danger .hydro-current, .tone-danger .hydro-delta {
        color: #d1283c;
    }
    .status-dot {
        display: inline-block;
        height: 9px;
        width: 9px;
        border-radius: 50%;
        margin-right: 8px;
    }
    .normal { background: #20b15a; }
    .watch { background: #f5b51b; }
    .warning { background: #e6333f; }
    .hydro-panel {
        border: 1px solid #dce5ef;
        border-radius: 6px;
        padding: 14px;
        background: #ffffff;
        margin-bottom: 12px;
    }
    .hydro-panel-title {
        color: #1761a8;
        font-size: 0.78rem;
        font-weight: 800;
        margin-bottom: 10px;
        text-transform: uppercase;
    }
    .hydro-detail {
        display: grid;
        grid-template-columns: 74px 1fr;
        gap: 7px 10px;
        color: #34465a;
        font-size: 0.82rem;
    }
    .hydro-detail strong {
        color: #142c44;
    }
    .hydro-current {
        color: #1266c3;
        font-size: 1.8rem;
        font-weight: 800;
        line-height: 1.1;
    }
    .hydro-delta {
        color: #159447;
        font-weight: 700;
        margin-top: 12px;
    }
    .hydro-stat {
        border: 1px solid #dce5ef;
        border-radius: 6px;
        min-height: 108px;
        padding: 13px;
        background: #ffffff;
    }
    .hydro-stat p {
        color: #52647a;
        font-size: 0.72rem;
        font-weight: 800;
        margin: 0 0 10px;
        text-transform: uppercase;
    }
    .hydro-stat strong {
        color: #155ea8;
        font-size: 1.35rem;
    }
    @media (max-width: 1100px) {
        .st-key-pending_start_date,
        .st-key-pending_end_date {
            max-width: 145px;
        }
        .st-key-pending_start_clock,
        .st-key-pending_end_clock,
        .st-key-apply_time_range {
            max-width: 82px;
        }
        [data-testid="stSidebar"] {
            min-width: 285px;
            max-width: 285px;
        }
    }
    </style>
    """,
    unsafe_allow_html=True,
)

with st.sidebar:
    sync_running = sync_status.get("running") or hydrology_sync_status.get("running")
    sync_text = "Đang đồng bộ" if sync_running else "Sẵn sàng"
    rain_status = data_status.get("rain", {})
    water_status = data_status.get("water", {})
    st.markdown(
        f"""
        <div class="sidebar-brand">GIÁM SÁT KTTV</div>
        <div class="sidebar-meta">{sync_text} · Mưa {format_data_time(rain_status.get("last_fetched_at"))}</div>
        <div class="sidebar-meta">Mực nước {format_data_time(water_status.get("last_fetched_at"))}</div>
        """,
        unsafe_allow_html=True,
    )
    module = st.radio(
        "Module",
        ["KHÍ TƯỢNG", "THỦY VĂN"],
        horizontal=True,
        label_visibility="collapsed",
        key="module_tabs",
    )
    search = st.text_input(
        "Tìm kiếm trạm",
        placeholder="Tìm kiếm trạm...",
        label_visibility="collapsed",
    )
    status_filter = st.radio(
        "Trạng thái",
        ["Tất cả", "Cảnh báo", "Bình thường"],
        horizontal=True,
        label_visibility="collapsed",
        key="status_filter",
    )

    if module == "KHÍ TƯỢNG":
        type_filter = st.radio(
            "Loại trạm",
            ["Tất cả", "Tự động", "Cơ bản"],
            horizontal=True,
            label_visibility="collapsed",
            key="type_filter",
        )
        sidebar_df = all_weather_df.copy()

        def weather_row_tone(row):
            if all(
                pd.isna(row.get(field))
                for field in ["temperature", "rain_24h", "wind_speed"]
            ):
                return "unavailable"
            tones = [
                temperature_tone_inline(row.get("temperature")),
                rain_tone_inline(row.get("rain_24h")),
                wind_tone_inline(row.get("wind_speed")),
            ]
            return "danger" if "danger" in tones else "watch" if "watch" in tones else "normal"

        sidebar_df["tone"] = sidebar_df.apply(weather_row_tone, axis=1)
        sidebar_df["rain_tone"] = sidebar_df["rain_24h"].apply(rain_tone_inline)
        rain_markers = {
            "danger": "🔴",
            "watch": "🟠",
            "normal": "🟢",
        }
        sidebar_df["label"] = sidebar_df.apply(
            lambda row: (
                f"{rain_markers[row['rain_tone']] if pd.notna(row.get('rain_24h')) else '⚪'} "
                f"{row['name']} | "
                + (
                    f"{row['temperature']:.1f} C · {row['rain_24h']:.1f} mm"
                    if pd.notna(row.get("temperature"))
                    else (
                        f"{rain_range_label}: {row['rain_24h']:.1f} mm · "
                        f"{freshness_text(row.get('observed_at'))}"
                        if pd.notna(row.get("rain_24h"))
                        else "Chưa có dữ liệu"
                    )
                )
            ),
            axis=1,
        )
        if type_filter == "Tự động":
            sidebar_df = sidebar_df[sidebar_df["source_type"] == "auto"]
        elif type_filter == "Cơ bản":
            basic_stations_df = stations_df[
                stations_df["source_type"].isin(["Meteorology", "Hydrology"])
            ].copy()
            sidebar_df = basic_stations_df.merge(
                latest_weather_df,
                how="left",
                left_on="id",
                right_on="station_id",
                suffixes=("", "_observation"),
            )
            sidebar_df["tone"] = sidebar_df.apply(weather_row_tone, axis=1)
            sidebar_df["rain_tone"] = sidebar_df["rain_24h"].apply(rain_tone_inline)
            sidebar_df["label"] = sidebar_df.apply(
                lambda row: (
                    f"{rain_markers[row['rain_tone']] if pd.notna(row.get('rain_24h')) else '⚪'} "
                    f"{row['name']} | "
                    + (
                        f"{rain_range_label}: {row['rain_24h']:.1f} mm · "
                        f"{freshness_text(row.get('observed_at'))}"
                        if pd.notna(row.get("rain_24h"))
                        else "Chưa có dữ liệu mưa"
                    )
                ),
                axis=1,
            )
        sidebar_df = sidebar_df.sort_values(
            ["rain_24h", "name"],
            ascending=[False, True],
            na_position="last",
        )
    else:
        sidebar_df = stations_df[stations_df["station_type"] == "water"].merge(
            hydrology_levels_df,
            how="left",
            left_on="id",
            right_on="station_id",
        )
        current_observations = {
            station_id: load_current_water_level(
                str(station_id),
                start_time.isoformat(),
                end_time.isoformat(),
            )
            for station_id in sidebar_df["id"]
        }
        sidebar_df["current_level"] = sidebar_df["id"].map(
            lambda station_id: (
                current_observations[station_id]["value"]
                if current_observations[station_id]
                else None
            )
        )
        sidebar_df["current_observed_at"] = sidebar_df["id"].map(
            lambda station_id: (
                current_observations[station_id]["observed_at"]
                if current_observations[station_id]
                else None
            )
        )
        sidebar_df["tone"] = sidebar_df.apply(
            lambda row: (
                water_tone_inline(
                    row["current_level"],
                    row["alarm_1"],
                    row["alarm_2"],
                    row["alarm_3"],
                )
                if pd.notna(row["current_level"])
                else "unavailable"
            ),
            axis=1,
        )
        sidebar_df["label"] = sidebar_df.apply(
            lambda row: (
                f"{row['name']} | "
                + (
                    f"{row['current_level']:.1f} m · "
                    f"{'Trên BĐ3' if row['tone'] == 'danger' else 'Trên BĐ1' if row['tone'] == 'watch' else 'Dưới BĐ1'} · "
                    f"{freshness_text(row.get('current_observed_at'))}"
                    if pd.notna(row["current_level"])
                    else "Chưa có dữ liệu"
                )
            ),
            axis=1,
        )
        sidebar_df = sidebar_df.sort_values(
            ["current_level", "name"],
            ascending=[False, True],
            na_position="last",
        )

    if search:
        sidebar_df = sidebar_df[
            sidebar_df["name"].str.contains(search, case=False, na=False)
        ]
    if status_filter == "Cảnh báo":
        sidebar_df = sidebar_df[sidebar_df["tone"].isin(["watch", "danger"])]
    elif status_filter == "Bình thường":
        sidebar_df = sidebar_df[sidebar_df["tone"] == "normal"]

    if module == "KHÍ TƯỢNG":
        weather_map_df = sidebar_df.copy()

    warning_count = int(sidebar_df["tone"].isin(["watch", "danger"]).sum())
    normal_count = int((sidebar_df["tone"] == "normal").sum())
    unavailable_count = int((sidebar_df["tone"] == "unavailable").sum())
    st.markdown(
        f'<div class="sidebar-counts"><span><strong>{warning_count}</strong> cảnh báo</span>'
        f'<span><strong>{normal_count}</strong> bình thường</span>'
        f'<span><strong>{unavailable_count}</strong> chưa có</span></div>',
        unsafe_allow_html=True,
    )

    if sidebar_df.empty:
        st.info("Không có trạm phù hợp.")
        fallback_stations = (
            weather_stations_df
            if module == "KHÍ TƯỢNG"
            else stations_df[stations_df["station_type"] == "water"]
        )
        selected_sidebar_station = str(fallback_stations.iloc[0]["id"])
    else:
        station_labels = sidebar_df.set_index(sidebar_df["id"].astype(str))["label"].to_dict()
        with st.container(height=390, border=False):
            selected_sidebar_station = st.radio(
                "Danh sách trạm",
                sidebar_df["id"].astype(str).tolist(),
                format_func=lambda station_id: station_labels[station_id],
                label_visibility="collapsed",
                key=f"sidebar_station_{module}",
            )

    st.markdown("#### Cảnh báo")
    if module == "KHÍ TƯỢNG":
        module_alerts = alerts_df
    else:
        module_alerts = pd.DataFrame(
            [
                {
                    "title": row["name"],
                    "message": row["label"].split(" | ", 1)[-1],
                }
                for _, row in sidebar_df[
                    sidebar_df["tone"].isin(["watch", "danger"])
                ].head(4).iterrows()
            ]
        )
    if module_alerts.empty:
        st.caption("Không có cảnh báo nổi bật.")
    else:
        for row in module_alerts.head(4).itertuples():
            st.markdown(
                f'<div class="sidebar-alert"><strong>{html.escape(str(row.title))}</strong><br>'
                f'{html.escape(str(row.message))}</div>',
                unsafe_allow_html=True,
            )

toolbar_cols = st.columns([1.15, 0.55, 1.15, 0.55, 0.62, 2.4])
with toolbar_cols[0]:
    pending_start_date = st.date_input(
        "Ngày bắt đầu",
        key="pending_start_date",
    )
with toolbar_cols[1]:
    pending_start_clock_text = st.text_input(
        "Giờ bắt đầu",
        key="pending_start_clock",
        placeholder="HH:MM",
    )
with toolbar_cols[2]:
    pending_end_date = st.date_input(
        "Ngày kết thúc",
        key="pending_end_date",
    )
with toolbar_cols[3]:
    pending_end_clock_text = st.text_input(
        "Giờ kết thúc",
        key="pending_end_clock",
        placeholder="HH:MM",
    )
with toolbar_cols[4]:
    apply_range = st.button(
        "Áp dụng",
        use_container_width=True,
        type="primary",
        key="apply_time_range",
    )

def parse_clock(value: str) -> time:
    for clock_format in ("%H:%M", "%H:%M:%S"):
        try:
            return datetime.strptime(value.strip(), clock_format).time()
        except ValueError:
            continue
    raise ValueError("Giờ phải có định dạng HH:MM hoặc HH:MM:SS.")

if apply_range:
    try:
        pending_start = datetime.combine(
            pending_start_date,
            parse_clock(pending_start_clock_text),
        )
        pending_end = datetime.combine(
            pending_end_date,
            parse_clock(pending_end_clock_text),
        )
        if pending_end <= pending_start:
            st.error("Thời gian kết thúc phải sau thời gian bắt đầu.")
        else:
            st.session_state.pending_start = pending_start
            st.session_state.pending_end = pending_end
            st.session_state.applied_start = pending_start
            st.session_state.applied_end = pending_end
            st.session_state.range_applied_notice = True
            st.rerun()
    except ValueError as exc:
        st.error(str(exc))

start_time = st.session_state.applied_start
end_time = st.session_state.applied_end
st.caption(
    f"Đang áp dụng: {start_time:%H:%M %d/%m/%Y} - "
    f"{end_time:%H:%M %d/%m/%Y} ({selected_range_hours_text} giờ)"
)
if st.session_state.pop("range_applied_notice", False):
    st.toast("Đã cập nhật biểu đồ, danh sách trạm và bản đồ.")


def temperature_tone(value) -> str:
    if pd.isna(value):
        return "neutral"
    if float(value) >= 38:
        return "danger"
    if float(value) >= 35:
        return "watch"
    return "normal"


def rain_tone(value, period: str = "24h") -> str:
    if pd.isna(value):
        return "neutral"
    thresholds = {
        "1h": (20, 50),
        "6h": (50, 100),
        "24h": (50, 100),
    }
    watch, danger = thresholds[period]
    if float(value) >= danger:
        return "danger"
    if float(value) >= watch:
        return "watch"
    return "normal"


def wind_tone(value) -> str:
    if pd.isna(value):
        return "neutral"
    if float(value) >= 15:
        return "danger"
    if float(value) >= 10:
        return "watch"
    return "normal"


def water_tone(value, alarm_1: float, alarm_2: float, alarm_3: float) -> str:
    if float(value) >= alarm_3:
        return "danger"
    if float(value) >= alarm_1:
        return "watch"
    return "normal"


def nearest_alarm_comparison(
    value: float,
    alarm_1: float,
    alarm_2: float,
    alarm_3: float,
) -> str:
    alarms = [
        ("BĐ1", float(alarm_1)),
        ("BĐ2", float(alarm_2)),
        ("BĐ3", float(alarm_3)),
    ]
    alarm_name, alarm_value = min(
        alarms,
        key=lambda alarm: abs(float(value) - alarm[1]),
    )
    difference = float(value) - alarm_value
    if abs(difference) < 0.05:
        return f"Bằng {alarm_name}"
    relation = "Cao hơn" if difference > 0 else "Thấp hơn"
    return f"{relation} {alarm_name}: {difference:+.1f} m"


def tone_style(tone: str) -> str:
    return {
        "normal": "background-color:#eaf7ef;color:#157a43;font-weight:700",
        "watch": "background-color:#fff3cd;color:#946200;font-weight:700",
        "danger": "background-color:#fde8e9;color:#c6283b;font-weight:700",
    }.get(tone, "")


def metric_card(title: str, value: str, subtitle: str, tone: str = "neutral"):
    tone_class = f" tone-{tone}" if tone in {"normal", "watch", "danger"} else ""
    st.markdown(
        f"""
        <div class="metric-band{tone_class}">
          <p>{title}</p>
          <strong>{value}</strong>
          <span>{subtitle}</span>
        </div>
        """,
        unsafe_allow_html=True,
    )


def metric_value(value, unit: str, decimals: int = 1) -> str:
    if value is None or pd.isna(value):
        return "--"
    return f"{float(value):.{decimals}f} {unit}"


def metric_subtitle(value) -> str:
    return str(value) if value else "Chưa có dữ liệu"


def dataframe_csv(dataframe: pd.DataFrame) -> bytes:
    return dataframe.to_csv(index=False).encode("utf-8-sig")


def render_operational_weather_map(
    map_df: pd.DataFrame,
    storm_df: pd.DataFrame,
    selected_station_id: str | None = None,
):
    stations = []
    for _, row in map_df.iterrows():
        if pd.isna(row.get("lat")) or pd.isna(row.get("lon")):
            continue
        has_data = pd.notna(row.get("observed_at"))
        temperature = row.get("temperature")
        rain_24h = row.get("rain_24h")
        wind_speed = row.get("wind_speed")
        humidity = row.get("humidity")
        stations.append(
            {
                "id": str(row["id"]),
                "name": str(row["name"]),
                "lat": float(row["lat"]),
                "lon": float(row["lon"]),
                "has_data": bool(has_data),
                "temp": float(temperature) if pd.notna(temperature) else None,
                "rain_24h": float(rain_24h) if pd.notna(rain_24h) else None,
                "wind": float(wind_speed) if pd.notna(wind_speed) else None,
                "humidity": int(humidity) if pd.notna(humidity) else None,
                "updated": format_observation_time(row.get("observed_at")),
                "freshness": freshness_text(row.get("observed_at")),
            }
        )
    storms = [
        {
            "lat": float(row.lat),
            "lon": float(row.lon),
            "category": str(row.category),
            "wind_kmh": int(row.wind_kmh),
            "observed_at": str(row.observed_at),
            "forecast": bool(row.forecast),
        }
        for row in storm_df.itertuples()
    ]

    stations_json = json.dumps(stations, ensure_ascii=False)
    storms_json = json.dumps(storms, ensure_ascii=False)
    selected_station_json = json.dumps(
        str(selected_station_id) if selected_station_id is not None else None
    )

    map_html = f"""
    <style>
      .kttv-map-wrap {{
        position: relative;
        height: 665px;
        overflow: hidden;
        border: 1px solid #cfdbe8;
        border-radius: 8px;
        background: #0b2236;
        box-shadow: inset 0 0 120px rgba(1, 22, 38, .45);
        font-family: Inter, system-ui, -apple-system, Segoe UI, sans-serif;
      }}
      .map-title {{
        position: absolute;
        top: 14px;
        left: 16px;
        z-index: 40;
        color: #f7fbff;
        font-weight: 800;
        font-size: 15px;
        text-shadow: 0 2px 8px rgba(0,0,0,.45);
      }}
      .map-layer-label {{
        position: absolute;
        top: 12px;
        right: 14px;
        z-index: 40;
        background: rgba(255,255,255,.94);
        border: 1px solid rgba(15, 41, 66, .16);
        border-radius: 6px;
        padding: 8px 12px;
        color: #0d2942;
        font-size: 12px;
        box-shadow: 0 8px 20px rgba(7, 23, 41, .18);
      }}
      .zoom-box, .tool-stack {{
        position: absolute;
        left: 14px;
        z-index: 40;
        display: grid;
        gap: 8px;
      }}
      .zoom-box {{ top: 52px; }}
      .tool-stack {{ top: 136px; }}
      .map-btn {{
        width: 34px;
        height: 34px;
        display: grid;
        place-items: center;
        background: rgba(255,255,255,.96);
        border: 1px solid rgba(15, 41, 66, .12);
        border-radius: 6px;
        color: #153a5a;
        font-weight: 800;
        box-shadow: 0 6px 16px rgba(7, 23, 41, .18);
        cursor: pointer;
        user-select: none;
      }}
      .map-btn:hover {{
        background: #eaf4ff;
        color: #075ea8;
      }}
      .map-btn:active {{
        transform: translateY(1px);
      }}
      .map-btn:focus-visible {{
        outline: 3px solid rgba(15, 113, 223, .35);
        outline-offset: 1px;
      }}
      .map-shell {{
        position: absolute;
        inset: 0;
        z-index: 1;
      }}
      #kttv-map {{
        position: absolute;
        inset: 0;
        width: 100%;
        height: 100%;
      }}
      .legend {{
        position: absolute;
        right: 20px;
        bottom: 22px;
        z-index: 40;
        width: 250px;
        padding: 12px 14px;
        border-radius: 7px;
        background: rgba(8, 28, 46, .86);
        color: white;
        box-shadow: 0 10px 24px rgba(0,0,0,.36);
      }}
      .legend-title {{
        font-size: 12px;
        font-weight: 800;
        margin-bottom: 8px;
      }}
      .legend-items {{
        display: grid;
        grid-template-columns: 1fr 1fr;
        gap: 7px 10px;
        font-size: 10px;
        color: #d8e7f4;
      }}
      .legend-item {{
        display: flex;
        align-items: center;
        gap: 6px;
      }}
      .legend-dot {{
        width: 11px;
        height: 11px;
        flex: 0 0 11px;
        border: 1px solid rgba(255,255,255,.7);
        border-radius: 50%;
      }}
      .map-note {{
        position: absolute;
        left: 18px;
        bottom: 18px;
        z-index: 40;
        color: rgba(255,255,255,.86);
        font-size: 11px;
        text-shadow: 0 1px 5px rgba(0,0,0,.8);
      }}
      .station-dot {{
        border: 2px solid #fff;
        border-radius: 999px;
        box-shadow: 0 3px 10px rgba(0,0,0,.35);
        transition: opacity .18s ease, transform .18s ease, box-shadow .18s ease;
      }}
      .station-dot.is-selected {{
        border-width: 3px;
        box-shadow: 0 0 0 5px rgba(255,255,255,.35), 0 5px 18px rgba(0,0,0,.55);
        transform: scale(1.16);
      }}
      .station-count {{
        width: 100%;
        height: 100%;
        display: grid;
        place-items: center;
        color: #fff;
        font-size: 12px;
        font-weight: 800;
        text-shadow: 0 1px 2px rgba(0,0,0,.55);
      }}
      .leaflet-tooltip.station-tip {{
        background: rgba(8, 31, 52, .92);
        color: #fff;
        border: 1px solid rgba(255,255,255,.15);
        border-radius: 6px;
        box-shadow: 0 8px 18px rgba(0,0,0,.34);
      }}
      .leaflet-tooltip.storm-tip {{
        background: rgba(8, 31, 52, .92);
        color: #fff;
        border: 1px solid rgba(255,255,255,.15);
        border-radius: 6px;
        box-shadow: 0 8px 18px rgba(0,0,0,.34);
      }}
      .map-label {{
        color: #fff;
        font-size: 12px;
        font-weight: 700;
        text-shadow: 0 1px 4px rgba(0,0,0,.85);
        white-space: nowrap;
      }}
      .city-label {{
        opacity: .9;
      }}
    </style>
    <div class="kttv-map-wrap">
      <div class="map-title">BẢN ĐỒ KHÍ TƯỢNG</div>
      <div id="map-layer-label" class="map-layer-label">Nền: Vệ tinh</div>
      <div class="zoom-box">
        <button id="map-zoom-in" class="map-btn" type="button" title="Phóng to" aria-label="Phóng to">+</button>
        <button id="map-zoom-out" class="map-btn" type="button" title="Thu nhỏ" aria-label="Thu nhỏ">−</button>
      </div>
      <div class="tool-stack">
        <button id="map-show-all" class="map-btn" type="button" title="Hiện tất cả trạm" aria-label="Hiện tất cả trạm">▣</button>
        <button id="map-focus-selected" class="map-btn" type="button" title="Về trạm đang chọn" aria-label="Về trạm đang chọn">⌖</button>
        <button id="map-toggle-layer" class="map-btn" type="button" title="Đổi lớp nền" aria-label="Đổi lớp nền">◇</button>
      </div>
      <div class="map-shell"><div id="kttv-map"></div></div>
      <div class="legend">
        <div class="legend-title">Phân cấp lượng mưa (mm)</div>
        <div class="legend-items">
          <div class="legend-item"><span class="legend-dot" style="background:#2ab06b"></span><span>&lt; 16 · Mưa nhỏ</span></div>
          <div class="legend-item"><span class="legend-dot" style="background:#2f80d0"></span><span>16 - &lt;50 · Mưa vừa</span></div>
          <div class="legend-item"><span class="legend-dot" style="background:#ef8d22"></span><span>50 - &lt;100 · Mưa to</span></div>
          <div class="legend-item"><span class="legend-dot" style="background:#d9364a"></span><span>≥ 100 · Mưa rất to</span></div>
          <div class="legend-item"><span class="legend-dot" style="background:#66788a"></span><span>Chưa có dữ liệu</span></div>
        </div>
      </div>
      <div class="map-note">Ngưỡng phân cấp tham chiếu 24 giờ · Giá trị theo khoảng đang áp dụng</div>
    </div>
    <link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css" />
    <script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
    <script>
      const stations = {stations_json};
      const storms = {storms_json};
      const selectedStationId = {selected_station_json};
      const map = L.map("kttv-map", {{
        zoomControl: false,
        attributionControl: false,
        preferCanvas: true,
        minZoom: 4,
        maxZoom: 14
      }}).setView([16.6, 110.5], 5);
      const imagery = L.tileLayer(
        "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{{z}}/{{y}}/{{x}}",
        {{ maxZoom: 14 }}
      );
      const labels = L.tileLayer(
        "https://server.arcgisonline.com/ArcGIS/rest/services/Reference/World_Boundaries_and_Places/MapServer/tile/{{z}}/{{y}}/{{x}}",
        {{ maxZoom: 14 }}
      );
      imagery.addTo(map);
      labels.addTo(map);
      const streets = L.tileLayer(
        "https://{{s}}.tile.openstreetmap.org/{{z}}/{{x}}/{{y}}.png",
        {{ maxZoom: 19 }}
      );
      L.control.scale({{ imperial: false, position: "bottomleft" }}).addTo(map);

      document.getElementById("map-zoom-in").addEventListener("click", () => map.zoomIn());
      document.getElementById("map-zoom-out").addEventListener("click", () => map.zoomOut());

      const stationBounds = stations.map(s => [s.lat, s.lon]);
      const showAllStations = () => {{
        if (stationBounds.length === 1) {{
          map.setView(stationBounds[0], 11);
        }} else if (stationBounds.length > 1) {{
          map.fitBounds(stationBounds, {{ padding: [42, 42], maxZoom: 10 }});
        }} else {{
          map.setView([18.7, 105.7], 8);
        }}
      }};
      document.getElementById("map-show-all").addEventListener("click", showAllStations);
      let satelliteLayerActive = true;
      document.getElementById("map-toggle-layer").addEventListener("click", () => {{
        if (satelliteLayerActive) {{
          map.removeLayer(imagery);
          map.removeLayer(labels);
          streets.addTo(map);
          document.getElementById("map-layer-label").textContent = "Nền: Bản đồ";
        }} else {{
          map.removeLayer(streets);
          imagery.addTo(map);
          labels.addTo(map);
          document.getElementById("map-layer-label").textContent = "Nền: Vệ tinh";
        }}
        satelliteLayerActive = !satelliteLayerActive;
      }});

      const cityLabels = [
        ["Hà Nội", 21.03, 105.84],
        ["Thanh Hóa", 19.80, 105.78],
        ["Vinh", 18.67, 105.69],
        ["Đà Nẵng", 16.07, 108.22],
        ["Nha Trang", 12.24, 109.19],
        ["TP. HCM", 10.78, 106.70],
        ["BIỂN ĐÔNG", 13.5, 114.8]
      ];
      cityLabels.forEach(([name, lat, lon]) => {{
        L.marker([lat, lon], {{
          icon: L.divIcon({{
            className: "",
            html: `<div class="map-label city-label">${{name}}</div>`,
            iconSize: [1, 1]
          }})
        }}).addTo(map);
      }});

      const stormLatLngs = storms.map(p => [p.lat, p.lon]);
      L.polyline(stormLatLngs, {{
        color: "#fff",
        weight: 3,
        dashArray: "8 8",
        opacity: 0.92
      }}).addTo(map);

      storms.forEach((p, index) => {{
        const coneRadius = 12000 + index * 7000;
        L.circle([p.lat, p.lon], {{
          radius: coneRadius,
          color: "#8fe2cf",
          weight: 1,
          fillColor: "#8fe2cf",
          fillOpacity: 0.08
        }}).addTo(map);
        const stormIcon = L.divIcon({{
          className: "",
          html: `<div class="station-dot storm-pin" style="width:${{36 + index * 2}}px;height:${{36 + index * 2}}px;"><div class="station-count storm-arrow">↻</div></div>`,
          iconSize: [40, 40],
          iconAnchor: [20, 20]
        }});
        const marker = L.marker([p.lat, p.lon], {{ icon: stormIcon }}).addTo(map);
        const day = String(p.observed_at).slice(8, 10);
        const month = String(p.observed_at).slice(5, 7);
        marker.bindTooltip(
          `<b>${{day}}/${{month}} 07:00</b><br/>${{p.category}} · ${{p.wind_kmh}} km/h`,
          {{ permanent: index === 0 || index === storms.length - 1, direction: "right", className: "storm-tip" }}
        );
      }});

      const stationMarkers = new Map();
      stations.forEach(s => {{
        const rain = s.rain_24h ?? 0;
        const size = s.has_data ? Math.max(20, Math.min(38, 18 + rain / 8)) : 18;
        const color = !s.has_data ? "#66788a" : rain >= 100 ? "#d9364a" : rain >= 50 ? "#ef8d22" : rain >= 16 ? "#2f80d0" : "#2ab06b";
        const rainClass = !s.has_data ? "Chưa có dữ liệu" : rain >= 100 ? "Mưa rất to" : rain >= 50 ? "Mưa to" : rain >= 16 ? "Mưa vừa" : "Mưa nhỏ/không mưa";
        const label = s.has_data ? Math.round(rain) : "—";
        const selectedClass = s.id === selectedStationId ? " is-selected" : "";
        const stationIcon = L.divIcon({{
          className: "",
          html: `<div class="station-dot${{selectedClass}}" style="width:${{size}}px;height:${{size}}px;background:${{color}};"><div class="station-count">${{label}}</div></div>`,
          iconSize: [size, size],
          iconAnchor: [size / 2, size / 2]
        }});
        const marker = L.marker([s.lat, s.lon], {{ icon: stationIcon }}).addTo(map);
        const detailRows = [];
        if (s.rain_24h !== null) detailRows.push(`Mưa khoảng: ${{rain.toFixed(1)}} mm · ${{rainClass}}`);
        if (s.temp !== null) detailRows.push(`Nhiệt độ: ${{s.temp.toFixed(1)}} °C`);
        if (s.humidity !== null) detailRows.push(`Độ ẩm: ${{s.humidity}} %`);
        if (s.wind !== null) detailRows.push(`Gió: ${{s.wind.toFixed(1)}} m/s`);
        detailRows.push(`Cập nhật: ${{s.updated}} · ${{s.freshness}}`);
        const details = detailRows.length ? detailRows.join("<br/>") : "Chưa có dữ liệu quan trắc";
        marker.bindTooltip(
          `<b>${{s.name}}</b><br/>${{details}}`,
          {{ direction: "top", className: "station-tip" }}
        );
        stationMarkers.set(s.id, marker);
      }});

      const focusSelectedStation = () => {{
        const selectedMarker = stationMarkers.get(selectedStationId);
        const selectedStation = stations.find(s => s.id === selectedStationId);
        if (!selectedMarker || !selectedStation) return false;
        map.setView([selectedStation.lat, selectedStation.lon], 11);
        selectedMarker.openTooltip();
        return true;
      }};
      document.getElementById("map-focus-selected").addEventListener("click", focusSelectedStation);

      setTimeout(() => {{
        map.invalidateSize();
        if (!focusSelectedStation()) {{
          showAllStations();
        }}
      }}, 200);
    </script>
    """
    components.html(map_html, height=690, scrolling=False)


if module == "KHÍ TƯỢNG":
    left, right = st.columns([1.9, 1])
    with left:
        render_operational_weather_map(
            weather_map_df,
            storm_df,
            selected_sidebar_station,
        )

    with right:
        st.subheader("Tổng quan toàn vùng · 24 giờ gần nhất")
        st.caption("Các chỉ số tổng quan sử dụng dữ liệu trong 24 giờ gần nhất.")
        metric_cols = st.columns(2)
        with metric_cols[0]:
            metric_card(
                "Nhiệt độ cao nhất",
                metric_value(summary["highest_temperature"], "°C"),
                metric_subtitle(summary["hottest_station"]),
                temperature_tone(summary["highest_temperature"]),
            )
            metric_card(
                "Mưa lớn nhất 24h",
                metric_value(summary["highest_rain_24h"], "mm"),
                summary["rainiest_station"],
                rain_tone(summary["highest_rain_24h"]),
            )
            metric_card(
                "Độ ẩm trung bình",
                metric_value(summary["average_humidity"], "%", decimals=0),
                "Toàn vùng",
            )
        with metric_cols[1]:
            metric_card(
                "Nhiệt độ thấp nhất",
                metric_value(summary["lowest_temperature"], "°C"),
                metric_subtitle(summary["coldest_station"]),
                temperature_tone(summary["lowest_temperature"]),
            )
            metric_card(
                "Gió mạnh nhất",
                metric_value(summary["strongest_wind"], "m/s"),
                metric_subtitle(summary["strongest_wind_station"]),
                wind_tone(summary["strongest_wind"]),
            )
            metric_card(
                "Áp suất trung bình",
                metric_value(summary["average_pressure"], "hPa", decimals=0),
                "Toàn vùng",
            )

        st.subheader("Biểu đồ theo trạm")
        selected_station_id = selected_sidebar_station
        selected_station_name = stations_df.loc[
            stations_df["id"].astype(str) == selected_station_id,
            "name",
        ].iloc[0]
        st.caption(f"Trạm đang chọn: {selected_station_name}")
        station_series = load_api(
            "/weather-series",
            [],
            params={
                "station_id": selected_station_id,
                "start_time": start_time.isoformat(),
                "end_time": end_time.isoformat(),
            },
        )
        rain_chart = pd.DataFrame(station_series)
        if not rain_chart.empty and "station_id" in rain_chart:
            rain_chart = rain_chart[
                rain_chart["station_id"].astype(str) == selected_station_id
            ].copy()
        if rain_chart.empty:
            st.info("Chưa có chuỗi số liệu mưa cho trạm này.")
        else:
            rain_chart["observed_at"] = pd.to_datetime(
                rain_chart["observed_at"],
                errors="coerce",
                utc=True,
            )
            rain_chart["rain_1h"] = pd.to_numeric(
                rain_chart["rain_1h"],
                errors="coerce",
            ).fillna(0)
            rain_chart = rain_chart.dropna(subset=["observed_at"]).sort_values("observed_at")
            chart_start = pd.Timestamp(start_time, tz="UTC")
            chart_end = pd.Timestamp(end_time, tz="UTC")
            rain_chart = rain_chart[
                rain_chart["observed_at"].between(chart_start, chart_end)
            ]
        if rain_chart.empty:
            st.info("Không có số liệu mưa trong khoảng thời gian đã chọn.")
        else:
            fig = px.bar(
                rain_chart,
                x="observed_at",
                y="rain_1h",
                text="rain_1h",
                labels={"rain_1h": "Lượng mưa (mm)", "observed_at": ""},
            )
            rain_colors = {
                "normal": "#22a65a",
                "watch": "#e3a313",
                "danger": "#d92d42",
            }
            fig.update_traces(
                marker_color=[
                    rain_colors[rain_tone(value, "1h")]
                    for value in rain_chart["rain_1h"]
                ],
                texttemplate="%{text:.1f}",
                textposition="outside",
                cliponaxis=False,
            )
            fig.update_layout(
                height=270,
                margin={"l": 0, "r": 0, "t": 24, "b": 0},
                yaxis={"rangemode": "tozero"},
                xaxis={
                    "range": [chart_start, chart_end],
                    "tickformat": "%H:%M\n%d/%m",
                },
            )
            st.plotly_chart(
                fig,
                use_container_width=True,
                key=f"rain-{selected_station_id}-{start_time.isoformat()}-{end_time.isoformat()}",
            )

    st.subheader("Bảng số liệu")
    rain_tab, meteo_tab = st.tabs(
        ["Mưa tất cả trạm", "Đầy đủ trạm khí tượng"]
    )

    rain_table = stations_df.merge(
        latest_weather_df,
        how="left",
        left_on="id",
        right_on="station_id",
        suffixes=("", "_observation"),
    )
    rain_table["observed_at"] = pd.to_datetime(
        rain_table["observed_at"],
        errors="coerce",
        utc=True,
    )
    rain_table["data_status"] = rain_table["observed_at"].apply(freshness_text)
    rain_table["observed_at"] = rain_table["observed_at"].dt.strftime("%H:%M %d/%m/%Y")
    rain_table["observed_at"] = rain_table["observed_at"].fillna("Chưa có dữ liệu")
    rain_table = rain_table.rename(
        columns={
            "name": "Trạm",
            "source_type": "Loại trạm",
            "observed_at": "Cập nhật",
            "rain_1h": "Mưa 1h (mm)",
            "rain_6h": "Mưa 6h (mm)",
            "rain_24h": f"Mưa {selected_range_hours_text}h (mm)",
            "data_status": "Trạng thái",
        }
    ).sort_values(
        f"Mưa {selected_range_hours_text}h (mm)",
        ascending=False,
        na_position="last",
    )
    rain_table_style = (
        rain_table[
            [
                "Trạm",
                "Loại trạm",
                "Mưa 1h (mm)",
                "Mưa 6h (mm)",
                f"Mưa {selected_range_hours_text}h (mm)",
                "Cập nhật",
                "Trạng thái",
            ]
        ]
        .style.map(lambda value: tone_style(rain_tone(value, "1h")), subset=["Mưa 1h (mm)"])
        .map(lambda value: tone_style(rain_tone(value, "6h")), subset=["Mưa 6h (mm)"])
        .map(
            lambda value: tone_style(rain_tone(value, "24h")),
            subset=[f"Mưa {selected_range_hours_text}h (mm)"],
        )
        .format(
            {
                "Mưa 1h (mm)": "{:.1f}",
                "Mưa 6h (mm)": "{:.1f}",
                f"Mưa {selected_range_hours_text}h (mm)": "{:.1f}",
            },
            na_rep="--",
        )
    )
    with rain_tab:
        st.caption("Nhấp tiêu đề cột để sắp xếp. Kéo mép tiêu đề để đổi độ rộng cột.")
        st.dataframe(
            rain_table_style,
            use_container_width=True,
            hide_index=True,
            height=420,
            column_config={
                "Trạm": st.column_config.TextColumn("Trạm", width="medium"),
                "Loại trạm": st.column_config.TextColumn("Loại trạm", width="small"),
                "Mưa 1h (mm)": st.column_config.NumberColumn(
                    "Mưa 1h (mm)", format="%.1f", width="small"
                ),
                "Mưa 6h (mm)": st.column_config.NumberColumn(
                    "Mưa 6h (mm)", format="%.1f", width="small"
                ),
                f"Mưa {selected_range_hours_text}h (mm)": st.column_config.NumberColumn(
                    f"Mưa {selected_range_hours_text}h (mm)",
                    help="Tổng lượng mưa trong khoảng thời gian đang áp dụng.",
                    format="%.1f",
                    width="small",
                ),
                "Cập nhật": st.column_config.TextColumn("Cập nhật", width="medium"),
                "Trạng thái": st.column_config.TextColumn("Trạng thái", width="small"),
            },
        )
        st.download_button(
            "Tải CSV mưa",
            dataframe_csv(
                rain_table[
                    [
                        "Trạm",
                        "Loại trạm",
                        "Mưa 1h (mm)",
                        "Mưa 6h (mm)",
                        f"Mưa {selected_range_hours_text}h (mm)",
                        "Cập nhật",
                        "Trạng thái",
                    ]
                ]
            ),
            file_name=f"mua_tat_ca_tram_{start_time:%Y%m%d%H%M}_{end_time:%Y%m%d%H%M}.csv",
            mime="text/csv",
        )

    meteo_table = all_weather_df[all_weather_df["source_type"] == "Meteorology"].copy()
    meteo_table["observed_at"] = pd.to_datetime(
        meteo_table["observed_at"],
        errors="coerce",
        utc=True,
    )
    meteo_table["data_status"] = meteo_table["observed_at"].apply(freshness_text)
    meteo_table["observed_at"] = meteo_table["observed_at"].dt.strftime("%H:%M %d/%m/%Y")
    meteo_table["observed_at"] = meteo_table["observed_at"].fillna("Chưa có dữ liệu")
    meteo_table = meteo_table.rename(
        columns={
            "name": "Trạm",
            "observed_at": "Cập nhật",
            "temperature": "Hiện tại (°C)",
            "temperature_max": "Cao nhất (°C)",
            "temperature_min": "Thấp nhất (°C)",
            "rain_1h": "Mưa 1h (mm)",
            "rain_6h": "Mưa 6h (mm)",
            "rain_24h": "Mưa 24h (mm)",
            "wind_speed": "Gió (m/s)",
            "wind_direction": "Hướng gió",
            "humidity": "Độ ẩm (%)",
            "pressure": "Áp suất (hPa)",
            "data_status": "Trạng thái",
        }
    )
    meteo_table_style = (
        meteo_table[
            [
                "Trạm",
                "Hiện tại (°C)",
                "Cao nhất (°C)",
                "Thấp nhất (°C)",
                "Mưa 6h (mm)",
                "Mưa 24h (mm)",
                "Gió (m/s)",
                "Hướng gió",
                "Độ ẩm (%)",
                "Áp suất (hPa)",
                "Cập nhật",
                "Trạng thái",
            ]
        ]
        .style.map(
            lambda value: tone_style(temperature_tone(value)),
            subset=["Hiện tại (°C)", "Cao nhất (°C)", "Thấp nhất (°C)"],
        )
        .map(lambda value: tone_style(rain_tone(value, "6h")), subset=["Mưa 6h (mm)"])
        .map(lambda value: tone_style(rain_tone(value, "24h")), subset=["Mưa 24h (mm)"])
        .map(lambda value: tone_style(wind_tone(value)), subset=["Gió (m/s)"])
        .format(
            {
                "Hiện tại (°C)": "{:.1f}",
                "Cao nhất (°C)": "{:.1f}",
                "Thấp nhất (°C)": "{:.1f}",
                "Mưa 6h (mm)": "{:.1f}",
                "Mưa 24h (mm)": "{:.1f}",
                "Gió (m/s)": "{:.1f}",
                "Độ ẩm (%)": "{:.1f}",
                "Áp suất (hPa)": "{:.1f}",
            },
            na_rep="--",
        )
    )
    with meteo_tab:
        st.caption("Nhấp tiêu đề cột để sắp xếp. Cuộn ngang để xem toàn bộ biến.")
        st.dataframe(
            meteo_table_style,
            use_container_width=True,
            hide_index=True,
            height=420,
            column_config={
                "Trạm": st.column_config.TextColumn("Trạm", width="medium"),
                "Hiện tại (°C)": st.column_config.NumberColumn(
                    "Hiện tại (°C)", format="%.1f", width="small"
                ),
                "Cao nhất (°C)": st.column_config.NumberColumn(
                    "Cao nhất (°C)", format="%.1f", width="small"
                ),
                "Thấp nhất (°C)": st.column_config.NumberColumn(
                    "Thấp nhất (°C)", format="%.1f", width="small"
                ),
                "Mưa 6h (mm)": st.column_config.NumberColumn(
                    "Mưa 6h (mm)", format="%.1f", width="small"
                ),
                "Mưa 24h (mm)": st.column_config.NumberColumn(
                    "Mưa 24h (mm)", format="%.1f", width="small"
                ),
                "Gió (m/s)": st.column_config.NumberColumn(
                    "Gió (m/s)", format="%.1f", width="small"
                ),
                "Hướng gió": st.column_config.TextColumn("Hướng gió", width="small"),
                "Độ ẩm (%)": st.column_config.NumberColumn(
                    "Độ ẩm (%)", format="%.1f", width="small"
                ),
                "Áp suất (hPa)": st.column_config.NumberColumn(
                    "Áp suất (hPa)", format="%.1f", width="small"
                ),
                "Cập nhật": st.column_config.TextColumn("Cập nhật", width="medium"),
                "Trạng thái": st.column_config.TextColumn("Trạng thái", width="small"),
            },
        )
        st.download_button(
            "Tải CSV khí tượng",
            dataframe_csv(
                meteo_table[
                    [
                        "Trạm",
                        "Hiện tại (°C)",
                        "Cao nhất (°C)",
                        "Thấp nhất (°C)",
                        "Mưa 6h (mm)",
                        "Mưa 24h (mm)",
                        "Gió (m/s)",
                        "Hướng gió",
                        "Độ ẩm (%)",
                        "Áp suất (hPa)",
                        "Cập nhật",
                        "Trạng thái",
                    ]
                ]
            ),
            file_name=f"khi_tuong_{start_time:%Y%m%d%H%M}_{end_time:%Y%m%d%H%M}.csv",
            mime="text/csv",
        )

else:
    st.subheader("Biểu đồ mực nước")
    water_stations = stations_df[stations_df["station_type"] == "water"].copy()
    selected_water_station_id = selected_sidebar_station
    selected_water_station = water_stations.loc[
        water_stations["id"].astype(str) == selected_water_station_id,
        "name",
    ].iloc[0]
    selected_station_row = water_stations[
        water_stations["id"].astype(str) == selected_water_station_id
    ].iloc[0]
    level_row = hydrology_levels_df[
        hydrology_levels_df["station_id"] == selected_water_station_id
    ]
    if level_row.empty:
        st.error("Không tìm thấy ngưỡng báo động cho trạm thủy văn này.")
        st.stop()
    else:
        level = level_row.iloc[0]
        historical_max = float(level["historical_max"])
    water_df = pd.DataFrame(
        load_api(
            "/water-levels",
            [],
            params={
                "station_id": selected_water_station_id,
                "start_time": start_time.isoformat(),
                "end_time": end_time.isoformat(),
            },
        )
    )
    if water_df.empty:
        status_text = (
            f"Đồng bộ đang chạy ({hydrology_sync_status.get('stations_updated', 0)}/"
            f"{hydrology_sync_status.get('stations_total', 11)} trạm)."
            if hydrology_sync_status.get("running")
            else "API nguồn chưa trả dữ liệu hoặc lần đồng bộ gần nhất chưa thành công."
        )
        st.warning(f"Chưa có số liệu mực nước thực cho trạm {selected_water_station}. {status_text}")
        st.stop()

    water_df["observed_at"] = pd.to_datetime(water_df["observed_at"], errors="coerce")
    water_df = water_df[
        water_df["observed_at"].between(start_time, end_time)
    ].sort_values("observed_at")
    if water_df.empty:
        st.warning("Không có số liệu mực nước trong khoảng thời gian đã chọn.")
        st.stop()

    alarm_1 = float(water_df.iloc[0]["alarm_1"])
    alarm_2 = float(water_df.iloc[0]["alarm_2"])
    alarm_3 = float(water_df.iloc[0]["alarm_3"])
    current = water_df.iloc[-1]
    highest = water_df.loc[water_df["water_level"].idxmax()]
    lowest = water_df.loc[water_df["water_level"].idxmin()]
    average_level = water_df["water_level"].mean()
    amplitude = water_df["water_level"].max() - water_df["water_level"].min()
    chart_reference_values = [
        float(water_df["water_level"].min()),
        float(water_df["water_level"].max()),
        alarm_1,
        alarm_2,
        alarm_3,
    ]
    chart_min = min(chart_reference_values)
    chart_max = max(chart_reference_values)
    chart_span = max(chart_max - chart_min, 1.0)
    chart_padding = max(chart_span * 0.12, 0.3)
    chart_y_min = chart_min - chart_padding
    chart_y_max = chart_max + chart_padding
    current_water_tone = water_tone(current["water_level"], alarm_1, alarm_2, alarm_3)
    current_alarm_comparison = nearest_alarm_comparison(
        current["water_level"],
        alarm_1,
        alarm_2,
        alarm_3,
    )

    chart_info, chart_area = st.columns([1, 4])
    with chart_info:
        lat_text = f"{float(selected_station_row['lat']):.5f}°N" if pd.notna(selected_station_row["lat"]) else "Chưa có"
        lon_text = f"{float(selected_station_row['lon']):.5f}°E" if pd.notna(selected_station_row["lon"]) else "Chưa có"
        river_text = selected_station_row.get("river") or "Chưa có"
        st.markdown(
            f"""
            <div class="hydro-panel">
              <div class="hydro-panel-title">Thông tin trạm</div>
              <div class="hydro-detail">
                <span>Sông:</span><strong>{html.escape(str(river_text))}</strong>
                <span>Tỉnh:</span><strong>Nghệ An</strong>
                <span>Tọa độ:</span><strong>{lat_text}<br>{lon_text}</strong>
                <span>Ngưỡng BĐ1:</span><strong>{alarm_1:.1f} m</strong>
                <span>Ngưỡng BĐ2:</span><strong>{alarm_2:.1f} m</strong>
                <span>Ngưỡng BĐ3:</span><strong>{alarm_3:.1f} m</strong>
                <span>Lịch sử:</span><strong>{historical_max:.1f} m</strong>
              </div>
            </div>
            <div class="hydro-panel tone-{current_water_tone}">
              <div class="hydro-panel-title">Mực nước hiện tại</div>
              <div class="hydro-current">{current['water_level']:.1f} m</div>
              <div style="color:#52647a;font-size:.8rem;margin-top:7px">{current['observed_at']:%H:%M %d/%m/%Y}</div>
              <div class="hydro-delta">{current_alarm_comparison}</div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    with chart_area:
        chart = go.Figure()
        chart.add_trace(
            go.Scatter(
                x=water_df["observed_at"],
                y=water_df["water_level"],
                mode="lines+markers",
                fill=None,
                fillcolor="rgba(15, 113, 223, 0.12)",
                name="Mực nước",
                line={"color": "#0f71df", "width": 3},
                marker={
                    "size": 6,
                    "color": [
                        {
                            "normal": "#22a65a",
                            "watch": "#e3a313",
                            "danger": "#d92d42",
                        }[water_tone(value, alarm_1, alarm_2, alarm_3)]
                        for value in water_df["water_level"]
                    ],
                },
                hovertemplate="%{x|%H:%M %d/%m}<br>Mực nước: %{y:.1f} m<extra></extra>",
            )
        )
        for level, color, name in [
            (alarm_1, "#d4b21f", "Báo động 1"),
            (alarm_2, "#d28724", "Báo động 2"),
            (alarm_3, "#d9364a", "Báo động 3"),
        ]:
            chart.add_hline(
                y=level,
                line_dash="dash",
                line_color=color,
                annotation_text=f"{name}: {level:.1f} m",
                annotation_position="top right",
            )
        chart.update_layout(
            height=500,
            margin={"l": 0, "r": 10, "t": 25, "b": 0},
            yaxis_title="Mực nước (m)",
            yaxis={
                "range": [chart_y_min, chart_y_max],
                "fixedrange": False,
                "tickformat": ".1f",
            },
            legend={"orientation": "h", "y": 1.08},
            hovermode="x unified",
            xaxis={"rangeslider": {"visible": True, "thickness": 0.08}},
        )
        st.plotly_chart(chart, use_container_width=True, key=f"water-{selected_water_station_id}")

    water_table = water_df.copy()
    water_table["so_voi_bd1"] = water_table["water_level"] - water_table["alarm_1"]
    water_table["so_voi_bd2"] = water_table["water_level"] - water_table["alarm_2"]
    water_table["so_voi_bd3"] = water_table["water_level"] - water_table["alarm_3"]
    def water_status(value):
        if value >= alarm_3:
            return "Trên BĐ3"
        if value >= alarm_2:
            return "Trên BĐ2"
        if value >= alarm_1:
            return "Trên BĐ1"
        return "Dưới BĐ1"

    water_table["trang_thai"] = water_table["water_level"].apply(water_status)
    water_table = water_table.sort_values("observed_at", ascending=False).rename(
        columns={
            "observed_at": "Thời gian",
            "water_level": "Mực nước (m)",
            "so_voi_bd1": "So với BĐ1",
            "so_voi_bd2": "So với BĐ2",
            "so_voi_bd3": "So với BĐ3",
            "trang_thai": "Trạng thái",
        }
    )
    water_table_view = water_table[
        ["Thời gian", "Mực nước (m)", "So với BĐ1", "So với BĐ2", "So với BĐ3", "Trạng thái"]
    ]
    water_table_style = water_table_view.style.map(
        lambda value: tone_style(water_tone(value, alarm_1, alarm_2, alarm_3)),
        subset=["Mực nước (m)"],
    ).map(
        lambda value: {
            "Dưới BĐ1": tone_style("normal"),
            "Trên BĐ1": tone_style("watch"),
            "Trên BĐ2": tone_style("watch"),
            "Trên BĐ3": tone_style("danger"),
        }.get(value, ""),
        subset=["Trạng thái"],
    ).format(
        {
            "Mực nước (m)": "{:.1f}",
            "So với BĐ1": "{:+.1f}",
            "So với BĐ2": "{:+.1f}",
            "So với BĐ3": "{:+.1f}",
        },
        na_rep="--",
    )

    table_area, stats_area = st.columns([1.35, 1])
    with table_area:
        st.subheader("Bảng số liệu mực nước (m)")
        st.caption("Nhấp tiêu đề cột để sắp xếp theo thời gian, mực nước hoặc độ lệch.")
        st.dataframe(
            water_table_style,
            use_container_width=True,
            hide_index=True,
            height=420,
            column_config={
                "Thời gian": st.column_config.DatetimeColumn(
                    "Thời gian",
                    format="HH:mm DD/MM/YYYY",
                    width="medium",
                ),
                "Mực nước (m)": st.column_config.NumberColumn(
                    "Mực nước (m)", format="%.1f", width="small"
                ),
                "So với BĐ1": st.column_config.NumberColumn(
                    "So với BĐ1", format="%+.1f", width="small"
                ),
                "So với BĐ2": st.column_config.NumberColumn(
                    "So với BĐ2", format="%+.1f", width="small"
                ),
                "So với BĐ3": st.column_config.NumberColumn(
                    "So với BĐ3", format="%+.1f", width="small"
                ),
                "Trạng thái": st.column_config.TextColumn("Trạng thái", width="small"),
            },
        )
        st.download_button(
            "Tải CSV mực nước",
            dataframe_csv(water_table_view),
            file_name=(
                f"muc_nuoc_{selected_water_station_id}_"
                f"{start_time:%Y%m%d%H%M}_{end_time:%Y%m%d%H%M}.csv"
            ),
            mime="text/csv",
        )

    with stats_area:
        st.subheader("Thống kê mực nước trong khoảng thời gian")
        stat_cols = st.columns(4)
        stat_values = [
            (
                "Mực nước cao nhất",
                f"{highest['water_level']:.1f} m",
                water_tone(highest["water_level"], alarm_1, alarm_2, alarm_3),
            ),
            (
                "Mực nước thấp nhất",
                f"{lowest['water_level']:.1f} m",
                water_tone(lowest["water_level"], alarm_1, alarm_2, alarm_3),
            ),
            (
                "Trung bình",
                f"{average_level:.1f} m",
                water_tone(average_level, alarm_1, alarm_2, alarm_3),
            ),
            ("Biên độ", f"{amplitude:.1f} m", "neutral"),
        ]
        for column, (title, value, tone) in zip(stat_cols, stat_values):
            with column:
                tone_class = f" tone-{tone}" if tone != "neutral" else ""
                st.markdown(
                    f'<div class="hydro-stat{tone_class}"><p>{title}</p><strong>{value}</strong></div>',
                    unsafe_allow_html=True,
                )

        interval_hours = (
            water_df["observed_at"].diff().dropna().dt.total_seconds().median() / 3600
            if len(water_df) > 1
            else 0
        )
        threshold_cols = st.columns(2)
        with threshold_cols[0]:
            st.markdown("**Thống kê vượt ngưỡng**")
            st.write(f"Vượt báo động 1: **{int((water_df['water_level'] >= alarm_1).sum())} lần**")
            st.write(f"Vượt báo động 2: **{int((water_df['water_level'] >= alarm_2).sum())} lần**")
            st.write(f"Vượt báo động 3: **{int((water_df['water_level'] >= alarm_3).sum())} lần**")
        with threshold_cols[1]:
            st.markdown("**Thời gian vượt ngưỡng**")
            st.write(f"Trên báo động 1: **{(water_df['water_level'] >= alarm_1).sum() * interval_hours:.1f} giờ**")
            st.write(f"Trên báo động 2: **{(water_df['water_level'] >= alarm_2).sum() * interval_hours:.1f} giờ**")
            st.write(f"Trên báo động 3: **{(water_df['water_level'] >= alarm_3).sum() * interval_hours:.1f} giờ**")

st.caption(
    f"Khoảng dữ liệu áp dụng: {start_time:%H:%M %d/%m/%Y} - "
    f"{end_time:%H:%M %d/%m/%Y} · Nguồn: SQLite"
)
