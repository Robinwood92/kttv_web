from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from threading import Lock
from typing import Any

import pandas as pd
import requests
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.auto_station_fetcher import choose_column, parse_auto_station_response
from backend.database import (
    HydrologyLevelModel,
    SessionLocal,
    StationModel,
    WaterLevelObservationModel,
)
from backend.schemas import WaterLevelObservation

HYDROLOGY_API_URL = os.getenv(
    "KTTV_HYDROLOGY_API_URL",
    "http://203.209.181.170:2018/data/ttb",
)
TIME_COLUMNS = {
    "thoigian",
    "thoi_gian",
    "thời gian",
    "time",
    "times",
    "datetime",
    "date",
    "ngay",
    "ngày",
    "ngaygio",
    "thoidiem",
    "observed_at",
}
LEVEL_COLUMNS = {
    "mucnuoc",
    "muc_nuoc",
    "mực nước",
    "waterlevel",
    "water_level",
    "solieu",
    "so_lieu",
    "số liệu",
    "giatri",
    "gia_tri",
    "giá trị",
    "value",
    "h",
}


class HydrologyFetchError(RuntimeError):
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


def build_hydrology_url_params(
    station_id: str,
    start_time: datetime,
    end_time: datetime,
) -> dict[str, str | int]:
    return {
        "matram": station_id,
        "ten_table": "mucnuoc_dienbao",
        "sophut": 60,
        "tinhtong": 0,
        "thoigianbd": start_time.strftime("%Y-%m-%d %H:%M:%S"),
        "thoigiankt": end_time.strftime("%Y-%m-%d %H:%M:%S"),
    }


def fetch_hydrology_series(
    station: StationModel,
    levels: HydrologyLevelModel,
    hours: int = 72,
    end_time: datetime | None = None,
    timeout: float = 10.0,
) -> list[WaterLevelObservation]:
    capped_hours = max(1, min(int(hours), 72))
    end_at = (end_time or datetime.now()).replace(minute=0, second=0, microsecond=0)
    start_at = end_at - timedelta(hours=capped_hours)

    try:
        response = requests.get(
            HYDROLOGY_API_URL,
            params=build_hydrology_url_params(station.id, start_at, end_at),
            timeout=timeout,
        )
        response.raise_for_status()
    except requests.RequestException as exc:
        raise HydrologyFetchError(str(exc)) from exc

    frame = parse_auto_station_response(response)
    if frame.empty:
        return []

    time_column = choose_column(frame, TIME_COLUMNS)
    level_column = choose_column(frame, LEVEL_COLUMNS)
    if time_column is None or level_column is None:
        raise HydrologyFetchError(
            f"Cannot find time/water-level columns in hydrology response: {list(frame.columns)}"
        )

    output = frame[[time_column, level_column]].copy()
    output["observed_at"] = pd.to_datetime(
        output[time_column],
        errors="coerce",
    )
    output["water_level"] = pd.to_numeric(output[level_column], errors="coerce")
    output = output.dropna(subset=["observed_at", "water_level"]).sort_values("observed_at")

    return [
        WaterLevelObservation(
            station_id=station.id,
            station_name=station.display_name,
            observed_at=row.observed_at.to_pydatetime(),
            water_level=float(row.water_level),
            alarm_1=levels.alarm_1,
            alarm_2=levels.alarm_2,
            alarm_3=levels.alarm_3,
        )
        for row in output.itertuples(index=False)
    ]


def save_hydrology_series(
    db: Session,
    points: list[WaterLevelObservation],
    fetched_at: datetime | None = None,
) -> int:
    saved_at = _as_utc_naive(fetched_at or datetime.now(timezone.utc))
    for point in points:
        observed_at = _as_utc_naive(point.observed_at)
        observation = db.get(
            WaterLevelObservationModel,
            {"station_id": point.station_id, "observed_at": observed_at},
        ) or WaterLevelObservationModel(
            station_id=point.station_id,
            observed_at=observed_at,
        )
        observation.water_level = point.water_level
        observation.fetched_at = saved_at
        db.add(observation)
    return len(points)


def get_cached_hydrology_series(
    db: Session,
    station: StationModel,
    levels: HydrologyLevelModel,
    hours: int = 72,
    start_time: datetime | None = None,
    end_time: datetime | None = None,
) -> list[WaterLevelObservation]:
    if start_time is not None:
        cutoff = _as_utc_naive(start_time)
    else:
        latest_at = db.scalar(
            select(WaterLevelObservationModel.observed_at)
            .where(WaterLevelObservationModel.station_id == station.id)
            .order_by(WaterLevelObservationModel.observed_at.desc())
            .limit(1)
        )
        if latest_at is None:
            return []
        cutoff = latest_at - timedelta(hours=max(1, int(hours)))
    query = (
        select(WaterLevelObservationModel)
        .where(
            WaterLevelObservationModel.station_id == station.id,
            WaterLevelObservationModel.observed_at >= cutoff,
        )
        .order_by(WaterLevelObservationModel.observed_at)
    )
    if end_time is not None:
        query = query.where(
            WaterLevelObservationModel.observed_at <= _as_utc_naive(end_time)
        )
    return [
        WaterLevelObservation(
            station_id=station.id,
            station_name=station.display_name,
            observed_at=observation.observed_at,
            water_level=observation.water_level,
            alarm_1=levels.alarm_1,
            alarm_2=levels.alarm_2,
            alarm_3=levels.alarm_3,
        )
        for observation in db.scalars(query)
    ]


def sync_hydrology_stations(
    hours: int = 72,
    timeout: float = 10.0,
    workers: int = 6,
) -> None:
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
                db.execute(
                    select(StationModel, HydrologyLevelModel)
                    .join(
                        HydrologyLevelModel,
                        HydrologyLevelModel.station_id == StationModel.id,
                    )
                    .where(StationModel.station_type == "water")
                )
            )

        with _sync_lock:
            _sync_state["stations_total"] = len(stations)

        results: list[list[WaterLevelObservation]] = []
        errors = 0
        with ThreadPoolExecutor(max_workers=max(1, min(workers, 11))) as executor:
            futures = {
                executor.submit(
                    fetch_hydrology_series,
                    station,
                    levels,
                    hours,
                    None,
                    timeout,
                ): station.id
                for station, levels in stations
            }
            for future in as_completed(futures):
                try:
                    points = future.result()
                    if points:
                        results.append(points)
                except HydrologyFetchError:
                    errors += 1

        observations_saved = 0
        with SessionLocal() as db:
            for points in results:
                observations_saved += save_hydrology_series(db, points)
            db.commit()

        with _sync_lock:
            _sync_state["stations_updated"] = len(results)
            _sync_state["observations_saved"] = observations_saved
            _sync_state["errors"] = errors
    finally:
        with _sync_lock:
            _sync_state["running"] = False
            _sync_state["finished_at"] = datetime.now(timezone.utc).isoformat()


def get_hydrology_sync_status() -> dict[str, Any]:
    with _sync_lock:
        return dict(_sync_state)


def _as_utc_naive(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value
    return value.astimezone(timezone.utc).replace(tzinfo=None)
