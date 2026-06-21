from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from io import StringIO
from threading import Lock
from typing import Any
from urllib.parse import quote

import pandas as pd
import requests
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.database import (
    AUTO_STATION_SO_PHUT,
    AutoRainObservationModel,
    SessionLocal,
    StationModel,
)
from backend.schemas import WeatherObservation, WeatherSeriesPoint

TIME_COLUMNS = {
    "thoigian",
    "thoi_gian",
    "thời gian",
    "time",
    "datetime",
    "date",
    "ngay",
    "ngày",
    "ngaygio",
    "thoidiem",
    "observed_at",
}
RAIN_COLUMNS = {
    "mua",
    "mưa",
    "rain",
    "rain_1h",
    "solieu",
    "so_lieu",
    "số liệu",
    "giatri",
    "gia_tri",
    "giá trị",
    "value",
    "tong",
    "tổng",
    "luongmua",
    "lượng mưa",
    "rr",
}


class AutoStationFetchError(RuntimeError):
    pass


_sync_lock = Lock()
_sync_state: dict[str, Any] = {
    "running": False,
    "started_at": None,
    "finished_at": None,
    "stations_total": 0,
    "stations_updated": 0,
    "observations_saved": 0,
    "errors": 0,
}


def build_auto_station_url(
    station: StationModel,
    start_time: datetime,
    end_time: datetime,
) -> str:
    if not station.api_link_url or not station.api_matram or not station.api_ten_table:
        raise AutoStationFetchError(f"Station {station.id} does not have auto API metadata")

    params = {
        "matram": station.api_matram,
        "ten_table": station.api_ten_table,
        "sophut": AUTO_STATION_SO_PHUT,
        "tinhtong": station.api_tinhtong or "1",
        "thoigianbd": f"'{start_time:%Y-%m-%d %H:%M}'",
        "thoigiankt": f"'{end_time:%Y-%m-%d %H:%M}'",
    }
    query = "&".join(
        f"{key}={quote(str(value), safe=':')}"
        for key, value in params.items()
    )
    return f"{station.api_link_url}?{query}"


def fetch_auto_station_series(
    station: StationModel,
    hours: int = 72,
    end_time: datetime | None = None,
    timeout: float = 4.0,
) -> list[WeatherSeriesPoint]:
    capped_hours = max(1, min(int(hours), 72))
    end_at = (end_time or datetime.now(timezone.utc)).astimezone().replace(
        minute=0,
        second=0,
        microsecond=0,
    )
    start_at = end_at - timedelta(hours=capped_hours - 1)
    url = build_auto_station_url(station, start_at, end_at)

    try:
        response = requests.get(url, timeout=timeout)
        response.raise_for_status()
    except requests.RequestException as exc:
        raise AutoStationFetchError(str(exc)) from exc

    frame = parse_auto_station_response(response)
    if frame.empty:
        return []

    time_column = choose_column(frame, TIME_COLUMNS)
    rain_column = choose_column(frame, RAIN_COLUMNS)
    if time_column is None or rain_column is None:
        raise AutoStationFetchError(
            f"Cannot find time/rain columns in auto API response: {list(frame.columns)}"
        )

    output = frame[[time_column, rain_column]].copy()
    raw_times = output[time_column].astype(str).str.strip()
    iso_mask = raw_times.str.match(r"^\d{4}-\d{2}-\d{2}")
    output["observed_at"] = pd.concat(
        [
            pd.to_datetime(
                raw_times[iso_mask],
                errors="coerce",
                utc=True,
            ),
            pd.to_datetime(
                raw_times[~iso_mask],
                errors="coerce",
                utc=True,
                dayfirst=True,
            ),
        ]
    ).sort_index()
    output["rain_1h"] = pd.to_numeric(output[rain_column], errors="coerce").fillna(0.0)
    output = output.dropna(subset=["observed_at"]).sort_values("observed_at")

    return [
        WeatherSeriesPoint(
            station_id=station.id,
            station_name=station.display_name,
            observed_at=row.observed_at.to_pydatetime(),
            rain_1h=float(row.rain_1h),
        )
        for row in output.itertuples(index=False)
    ]


def save_auto_station_series(
    db: Session,
    points: list[WeatherSeriesPoint],
    fetched_at: datetime | None = None,
) -> int:
    saved_at = _as_utc_naive(fetched_at or datetime.now(timezone.utc))
    for point in points:
        observed_at = _as_utc_naive(point.observed_at)
        observation = db.get(
            AutoRainObservationModel,
            {"station_id": point.station_id, "observed_at": observed_at},
        ) or AutoRainObservationModel(
            station_id=point.station_id,
            observed_at=observed_at,
        )
        observation.rain_1h = point.rain_1h
        observation.fetched_at = saved_at
        db.add(observation)
    return len(points)


def get_cached_auto_station_series(
    db: Session,
    station: StationModel,
    hours: int = 72,
    start_time: datetime | None = None,
    end_time: datetime | None = None,
) -> list[WeatherSeriesPoint]:
    if start_time is not None:
        cutoff = _as_utc_naive(start_time)
    else:
        cutoff = datetime.utcnow() - timedelta(hours=max(1, int(hours)))
    query = (
        select(AutoRainObservationModel)
        .where(
            AutoRainObservationModel.station_id == station.id,
            AutoRainObservationModel.observed_at >= cutoff,
        )
        .order_by(AutoRainObservationModel.observed_at)
    )
    if end_time is not None:
        query = query.where(
            AutoRainObservationModel.observed_at <= _as_utc_naive(end_time)
        )
    return [
        WeatherSeriesPoint(
            station_id=station.id,
            station_name=station.display_name,
            observed_at=observation.observed_at.replace(tzinfo=timezone.utc),
            rain_1h=observation.rain_1h,
        )
        for observation in db.scalars(query)
    ]


def get_cached_auto_weather(
    db: Session,
    start_time: datetime | None = None,
    end_time: datetime | None = None,
) -> list[WeatherObservation]:
    query = (
        select(AutoRainObservationModel, StationModel)
        .join(StationModel, AutoRainObservationModel.station_id == StationModel.id)
        .where(
            StationModel.api_link_url.is_not(None),
            StationModel.api_matram.is_not(None),
            StationModel.api_ten_table.is_not(None),
        )
        .order_by(
            AutoRainObservationModel.station_id,
            AutoRainObservationModel.observed_at,
        )
    )
    if start_time is not None:
        query = query.where(
            AutoRainObservationModel.observed_at >= _as_utc_naive(start_time)
        )
    if end_time is not None:
        query = query.where(
            AutoRainObservationModel.observed_at <= _as_utc_naive(end_time)
        )
    observations_by_station: dict[str, tuple[StationModel, list[AutoRainObservationModel]]] = {}
    for observation, station in db.execute(query):
        if station.id not in observations_by_station:
            observations_by_station[station.id] = (station, [])
        observations_by_station[station.id][1].append(observation)

    output = []
    for station, observations in observations_by_station.values():
        latest = observations[-1]
        six_hour_cutoff = latest.observed_at - timedelta(hours=6)
        day_cutoff = latest.observed_at - timedelta(hours=24)
        rain_total = (
            sum(item.rain_1h for item in observations)
            if start_time is not None or end_time is not None
            else sum(
                item.rain_1h
                for item in observations
                if day_cutoff < item.observed_at <= latest.observed_at
            )
        )
        output.append(
            WeatherObservation(
                station_id=station.id,
                station_name=station.display_name,
                observed_at=latest.observed_at.replace(tzinfo=timezone.utc),
                rain_1h=latest.rain_1h,
                rain_6h=sum(
                    item.rain_1h
                    for item in observations
                    if six_hour_cutoff < item.observed_at <= latest.observed_at
                ),
                rain_24h=rain_total,
            )
        )
    return output


def sync_auto_stations(hours: int = 72, timeout: float = 4.0, workers: int = 8) -> None:
    with _sync_lock:
        if _sync_state["running"]:
            return
        _sync_state.update(
            {
                "running": True,
                "started_at": datetime.now(timezone.utc).isoformat(),
                "finished_at": None,
                "stations_total": 0,
                "stations_updated": 0,
                "observations_saved": 0,
                "errors": 0,
            }
        )

    try:
        with SessionLocal() as db:
            stations = list(
                db.scalars(
                    select(StationModel).where(
                        StationModel.api_link_url.is_not(None),
                        StationModel.api_matram.is_not(None),
                        StationModel.api_ten_table.is_not(None),
                    )
                )
            )

        with _sync_lock:
            _sync_state["stations_total"] = len(stations)

        results: list[list[WeatherSeriesPoint]] = []
        errors = 0
        with ThreadPoolExecutor(max_workers=max(1, min(workers, 12))) as executor:
            futures = {
                executor.submit(fetch_auto_station_series, station, hours, None, timeout): station.id
                for station in stations
            }
            for future in as_completed(futures):
                try:
                    points = future.result()
                    if points:
                        results.append(points)
                except AutoStationFetchError:
                    errors += 1

        observations_saved = 0
        with SessionLocal() as db:
            for points in results:
                observations_saved += save_auto_station_series(db, points)
            db.commit()

        with _sync_lock:
            _sync_state["stations_updated"] = len(results)
            _sync_state["observations_saved"] = observations_saved
            _sync_state["errors"] = errors
    finally:
        with _sync_lock:
            _sync_state["running"] = False
            _sync_state["finished_at"] = datetime.now(timezone.utc).isoformat()


def get_auto_sync_status() -> dict[str, Any]:
    with _sync_lock:
        return dict(_sync_state)


def _as_utc_naive(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value
    return value.astimezone(timezone.utc).replace(tzinfo=None)


def parse_auto_station_response(response: requests.Response) -> pd.DataFrame:
    payload: Any
    try:
        payload = response.json()
    except ValueError:
        payload = None

    if payload is not None:
        records = extract_records(payload)
        if records:
            return pd.DataFrame(records)

    text = response.text.strip()
    if not text:
        return pd.DataFrame()

    try:
        tables = pd.read_html(StringIO(text))
    except ValueError:
        tables = []
    if tables:
        return tables[0]

    for separator in [None, ",", ";", "\t"]:
        try:
            return pd.read_csv(StringIO(text), sep=separator, engine="python")
        except Exception:
            continue

    return pd.DataFrame()


def extract_records(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]

    if isinstance(payload, dict):
        for key in ["data", "rows", "result", "results", "items", "records"]:
            value = payload.get(key)
            if isinstance(value, list):
                return [item for item in value if isinstance(item, dict)]
        if all(not isinstance(value, (list, dict)) for value in payload.values()):
            return [payload]

    return []


def choose_column(frame: pd.DataFrame, candidates: set[str]) -> str | None:
    normalized = {
        str(column).strip().lower().replace(" ", "").replace("-", "_"): column
        for column in frame.columns
    }
    compact_candidates = {
        candidate.strip().lower().replace(" ", "").replace("-", "_")
        for candidate in candidates
    }

    for normalized_name, original_name in normalized.items():
        if normalized_name in compact_candidates:
            return original_name

    for normalized_name, original_name in normalized.items():
        if any(candidate in normalized_name for candidate in compact_candidates):
            return original_name

    return None
