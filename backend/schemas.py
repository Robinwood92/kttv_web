from datetime import datetime
from typing import Literal

from pydantic import BaseModel


class Station(BaseModel):
    id: str
    name: str
    province: str
    station_type: Literal["weather", "water"]
    source_type: str | None = None
    lat: float | None
    lon: float | None
    river: str | None = None
    status: Literal["normal", "watch", "warning"]
    api_link_url: str | None = None
    api_matram: str | None = None
    api_ten_table: str | None = None
    api_tinhtong: str | None = None


class HydrologyLevel(BaseModel):
    station_id: str
    station_name: str
    river: str | None
    alarm_1: float
    alarm_2: float
    alarm_3: float
    historical_max: float


class WeatherObservation(BaseModel):
    station_id: str
    station_name: str
    observed_at: datetime
    temperature: float | None = None
    temperature_max: float | None = None
    temperature_min: float | None = None
    rain_1h: float
    rain_6h: float
    rain_24h: float
    wind_speed: float | None = None
    wind_direction: str | None = None
    humidity: int | None = None
    pressure: int | None = None


class WeatherSeriesPoint(BaseModel):
    station_id: str
    station_name: str
    observed_at: datetime
    temperature: float | None = None
    rain_1h: float
    wind_speed: float | None = None
    humidity: int | None = None
    pressure: int | None = None


class WaterLevelObservation(BaseModel):
    station_id: str
    station_name: str
    observed_at: datetime
    water_level: float
    alarm_1: float
    alarm_2: float
    alarm_3: float


class StormPoint(BaseModel):
    observed_at: datetime
    lat: float
    lon: float
    wind_kmh: int
    category: str
    forecast: bool


class Alert(BaseModel):
    id: str
    severity: Literal["info", "watch", "warning", "danger"]
    title: str
    message: str
    created_at: datetime


class Overview(BaseModel):
    hottest_station: str | None = None
    highest_temperature: float | None = None
    coldest_station: str | None = None
    lowest_temperature: float | None = None
    rainiest_station: str
    highest_rain_24h: float
    average_rain: float
    strongest_wind_station: str | None = None
    strongest_wind: float | None = None
    average_humidity: int | None = None
    average_pressure: int | None = None
    active_storms: int = 0
