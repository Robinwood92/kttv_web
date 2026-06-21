from threading import Lock, Thread
from time import monotonic
from datetime import datetime

from fastapi import Depends, FastAPI, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.auto_station_fetcher import (
    get_auto_sync_status,
    get_cached_auto_station_series,
    get_cached_auto_weather,
    sync_auto_stations,
)
from backend.database import (
    AutoRainObservationModel,
    HydrologyLevelModel,
    StationModel,
    WaterLevelObservationModel,
    get_db,
    initialize_database,
)
from backend.hydrology_fetcher import (
    get_cached_hydrology_series,
    get_hydrology_sync_status,
    sync_hydrology_stations,
)
from backend.schemas import Alert, HydrologyLevel, Overview, Station, StormPoint, WaterLevelObservation, WeatherObservation, WeatherSeriesPoint

app = FastAPI(title="KTTV Monitoring API", version="0.1.0")
initialize_database()
_sync_start_lock = Lock()
_last_sync_start = 0.0
_hydrology_sync_start_lock = Lock()
_last_hydrology_sync_start = 0.0
SYNC_COOLDOWN_SECONDS = 300


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/data-status")
def data_status(db: Session = Depends(get_db)) -> dict:
    rain_count, rain_observed_at, rain_fetched_at = db.execute(
        select(
            func.count(),
            func.max(AutoRainObservationModel.observed_at),
            func.max(AutoRainObservationModel.fetched_at),
        )
    ).one()
    water_count, water_observed_at, water_fetched_at = db.execute(
        select(
            func.count(),
            func.max(WaterLevelObservationModel.observed_at),
            func.max(WaterLevelObservationModel.fetched_at),
        )
    ).one()
    return {
        "rain": {
            "observations": rain_count,
            "latest_observed_at": rain_observed_at,
            "last_fetched_at": rain_fetched_at,
        },
        "water": {
            "observations": water_count,
            "latest_observed_at": water_observed_at,
            "last_fetched_at": water_fetched_at,
        },
    }


@app.post("/sync-auto-stations")
def start_auto_station_sync(hours: int = 72) -> dict:
    global _last_sync_start

    capped_hours = max(1, min(hours, 72))
    status = get_auto_sync_status()
    with _sync_start_lock:
        now = monotonic()
        if status["running"]:
            return {"started": False, "reason": "already_running", **status}
        if now - _last_sync_start < SYNC_COOLDOWN_SECONDS:
            return {"started": False, "reason": "cooldown", **status}

        _last_sync_start = now
        Thread(
            target=sync_auto_stations,
            kwargs={"hours": capped_hours},
            daemon=True,
            name="auto-station-sync",
        ).start()

    return {"started": True, "hours": capped_hours, **get_auto_sync_status()}


@app.get("/sync-auto-stations/status")
def auto_station_sync_status() -> dict:
    return get_auto_sync_status()


@app.post("/sync-hydrology-stations")
def start_hydrology_station_sync(hours: int = 72) -> dict:
    global _last_hydrology_sync_start

    capped_hours = max(1, min(hours, 72))
    status = get_hydrology_sync_status()
    with _hydrology_sync_start_lock:
        now = monotonic()
        if status["running"]:
            return {"started": False, "reason": "already_running", **status}
        if now - _last_hydrology_sync_start < SYNC_COOLDOWN_SECONDS:
            return {"started": False, "reason": "cooldown", **status}

        _last_hydrology_sync_start = now
        Thread(
            target=sync_hydrology_stations,
            kwargs={"hours": capped_hours},
            daemon=True,
            name="hydrology-station-sync",
        ).start()

    return {"started": True, "hours": capped_hours, **get_hydrology_sync_status()}


@app.get("/sync-hydrology-stations/status")
def hydrology_station_sync_status() -> dict:
    return get_hydrology_sync_status()


@app.get("/stations", response_model=list[Station])
def stations(station_type: str | None = None, db: Session = Depends(get_db)) -> list[Station]:
    query = select(StationModel).order_by(StationModel.display_name)
    if station_type is not None:
        if station_type not in {"weather", "water"}:
            raise HTTPException(status_code=422, detail="station_type must be 'weather' or 'water'")
        query = query.where(StationModel.station_type == station_type)

    return [
        Station(
            id=station.id,
            name=station.display_name,
            province="Nghệ An",
            station_type=station.station_type,
            source_type=station.source_type,
            lat=station.lat,
            lon=station.lon,
            river=station.river,
            status=station.status,
            api_link_url=station.api_link_url,
            api_matram=station.api_matram,
            api_ten_table=station.api_ten_table,
            api_tinhtong=station.api_tinhtong,
        )
        for station in db.scalars(query)
    ]


@app.get("/hydrology-levels", response_model=list[HydrologyLevel])
def hydrology_levels(station_id: str | None = None, db: Session = Depends(get_db)) -> list[HydrologyLevel]:
    query = (
        select(HydrologyLevelModel, StationModel)
        .join(StationModel, HydrologyLevelModel.station_id == StationModel.id)
        .order_by(StationModel.display_name)
    )
    if station_id is not None:
        query = query.where(HydrologyLevelModel.station_id == station_id)

    return [
        HydrologyLevel(
            station_id=levels.station_id,
            station_name=station.display_name,
            river=station.river,
            alarm_1=levels.alarm_1,
            alarm_2=levels.alarm_2,
            alarm_3=levels.alarm_3,
            historical_max=levels.historical_max,
        )
        for levels, station in db.execute(query)
    ]


@app.get("/weather", response_model=list[WeatherObservation])
def weather(
    start_time: datetime | None = None,
    end_time: datetime | None = None,
    db: Session = Depends(get_db),
) -> list[WeatherObservation]:
    return get_cached_auto_weather(db, start_time=start_time, end_time=end_time)


@app.get("/weather-series", response_model=list[WeatherSeriesPoint])
def weather_series_endpoint(
    station_id: str = "091223",
    points: int = 9,
    hours: int | None = None,
    start_time: datetime | None = None,
    end_time: datetime | None = None,
    db: Session = Depends(get_db),
) -> list[WeatherSeriesPoint]:
    station = db.get(StationModel, station_id)
    requested_hours = max(hours if hours is not None else max(points - 1, 1), 1)

    if station and station.api_link_url and station.api_matram and station.api_ten_table:
        return get_cached_auto_station_series(
            db,
            station,
            hours=requested_hours,
            start_time=start_time,
            end_time=end_time,
        )

    return []


@app.get("/water-levels", response_model=list[WaterLevelObservation])
def water_levels(
    station_id: str = "72421",
    hours: int = 72,
    start_time: datetime | None = None,
    end_time: datetime | None = None,
    db: Session = Depends(get_db),
) -> list[WaterLevelObservation]:
    station = db.get(StationModel, station_id)
    levels = db.get(HydrologyLevelModel, station_id)
    if station is None or levels is None:
        raise HTTPException(status_code=404, detail="Hydrology station not found")
    return get_cached_hydrology_series(
        db,
        station,
        levels,
        hours=hours,
        start_time=start_time,
        end_time=end_time,
    )


@app.get("/storm-track", response_model=list[StormPoint])
def storm_track() -> list[StormPoint]:
    return []


@app.get("/alerts", response_model=list[Alert])
def alerts(db: Session = Depends(get_db)) -> list[Alert]:
    generated = []
    for observation in get_cached_auto_weather(db):
        if observation.rain_24h >= 100:
            severity = "danger"
            title = f"Mưa đặc biệt lớn: {observation.station_name}"
        elif observation.rain_24h >= 50:
            severity = "warning"
            title = f"Mưa lớn: {observation.station_name}"
        else:
            continue

        generated.append(
            Alert(
                id=f"rain-{observation.station_id}-{observation.observed_at:%Y%m%d%H}",
                severity=severity,
                title=title,
                message=(
                    f"Lượng mưa 24 giờ đạt {observation.rain_24h:.1f} mm, "
                    f"cập nhật lúc {observation.observed_at:%H:%M %d/%m/%Y}."
                ),
                created_at=observation.observed_at,
            )
        )

    return sorted(
        generated,
        key=lambda item: (
            1 if item.severity == "danger" else 0,
            item.created_at,
        ),
        reverse=True,
    )


@app.get("/overview", response_model=Overview)
def weather_overview(db: Session = Depends(get_db)) -> Overview:
    observations = get_cached_auto_weather(db)
    if not observations:
        return Overview(
            rainiest_station="Chưa có dữ liệu",
            highest_rain_24h=0,
            average_rain=0,
        )

    rainiest = max(observations, key=lambda item: item.rain_24h)
    return Overview(
        rainiest_station=rainiest.station_name,
        highest_rain_24h=rainiest.rain_24h,
        average_rain=sum(item.rain_24h for item in observations) / len(observations),
    )
