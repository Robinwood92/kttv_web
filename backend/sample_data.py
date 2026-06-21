from datetime import datetime, timedelta, timezone

from backend.schemas import Alert, Overview, Station, StormPoint, WaterLevelObservation, WeatherObservation, WeatherSeriesPoint

NOW = datetime(2025, 5, 19, 9, 30, tzinfo=timezone.utc)

STATIONS = [
    Station(id="48/74", name="Quỳ Châu", province="Nghệ An", station_type="weather", source_type="Meteorology", lat=19.544680, lon=105.097917, status="normal"),
    Station(id="48/79", name="Con Cuông", province="Nghệ An", station_type="weather", source_type="Meteorology", lat=19.053688, lon=104.882548, status="normal"),
    Station(id="48844", name="Tương Dương", province="Nghệ An", station_type="weather", source_type="Meteorology", lat=19.256802, lon=104.463671, status="warning"),
    Station(id="ARG0000038", name="Mường Xén", province="Nghệ An", station_type="weather", source_type="auto", lat=19.400000, lon=104.116700, status="watch"),
    Station(id="ARG0000016", name="Quế Phong", province="Nghệ An", station_type="weather", source_type="auto", lat=19.683330, lon=104.950000, status="watch"),
    Station(id="72436", name="Cửa Hội", province="Nghệ An", station_type="water", source_type="Hydrology", lat=18.756389, lon=105.736107, river="Cả", status="normal"),
    Station(id="72429", name="Chợ Tràng", province="Nghệ An", station_type="water", source_type="Hydrology", lat=18.583870, lon=105.646111, river="Cả", status="normal"),
    Station(id="72428", name="Nam Đàn", province="Nghệ An", station_type="water", source_type="Hydrology", lat=18.703700, lon=105.487290, river="Cả", status="normal"),
    Station(id="72421", name="Quỳ Châu", province="Nghệ An", station_type="water", source_type="Hydrology", lat=19.553521, lon=105.158240, river="Hiếu", status="normal"),
]

WEATHER = [
    WeatherObservation(
        station_id="48/74",
        station_name="Quỳ Châu",
        observed_at=NOW,
        temperature=37.2,
        temperature_max=39.2,
        temperature_min=22.1,
        rain_1h=0.0,
        rain_6h=12.4,
        rain_24h=48.2,
        wind_speed=16.2,
        wind_direction="Tây Nam",
        humidity=64,
        pressure=1006,
    ),
    WeatherObservation(
        station_id="48/79",
        station_name="Con Cuông",
        observed_at=NOW,
        temperature=36.5,
        temperature_max=38.5,
        temperature_min=21.7,
        rain_1h=0.6,
        rain_6h=18.8,
        rain_24h=64.7,
        wind_speed=18.6,
        wind_direction="Tây",
        humidity=67,
        pressure=1005,
    ),
    WeatherObservation(
        station_id="48844",
        station_name="Tương Dương",
        observed_at=NOW,
        temperature=34.8,
        temperature_max=37.0,
        temperature_min=20.3,
        rain_1h=5.2,
        rain_6h=48.6,
        rain_24h=152.0,
        wind_speed=14.3,
        wind_direction="Tây Bắc",
        humidity=72,
        pressure=1004,
    ),
    WeatherObservation(
        station_id="ARG0000038",
        station_name="Mường Xén",
        observed_at=NOW,
        temperature=33.6,
        temperature_max=36.2,
        temperature_min=19.8,
        rain_1h=2.8,
        rain_6h=36.4,
        rain_24h=82.1,
        wind_speed=12.8,
        wind_direction="Tây Bắc",
        humidity=71,
        pressure=1004,
    ),
    WeatherObservation(
        station_id="ARG0000016",
        station_name="Quế Phong",
        observed_at=NOW,
        temperature=35.2,
        temperature_max=38.1,
        temperature_min=21.0,
        rain_1h=1.2,
        rain_6h=22.4,
        rain_24h=55.9,
        wind_speed=15.4,
        wind_direction="Tây",
        humidity=69,
        pressure=1005,
    ),
]

WEATHER_BY_ID = {item.station_id: item for item in WEATHER}


def water_series(
    station_id: str = "72421",
    station_name: str = "Quỳ Châu",
    alarm_1: float = 72.5,
    alarm_2: float = 74.5,
    alarm_3: float = 76.5,
) -> list[WaterLevelObservation]:
    relative_values = [1.95, 1.86, 1.82, 1.92, 2.05, 1.84, 1.62, 1.58, 1.66, 1.78, 1.94, 2.12, 2.32, 2.61, 2.88, 2.95, 2.72, 2.58, 3.05, 3.94, 4.28, 3.98, 3.62, 3.28, 3.07, 2.96, 2.72, 2.55, 2.48]
    values = [round(value + alarm_1 - 3.5, 2) for value in relative_values]
    start = datetime(2025, 5, 16, 9, 30, tzinfo=timezone.utc)
    return [
        WaterLevelObservation(
            station_id=station_id,
            station_name=station_name,
            observed_at=start + timedelta(hours=3 * index),
            water_level=value,
            alarm_1=alarm_1,
            alarm_2=alarm_2,
            alarm_3=alarm_3,
        )
        for index, value in enumerate(values)
    ]


def weather_series(station_id: str = "48/74", points: int = 9) -> list[WeatherSeriesPoint]:
    base = WEATHER_BY_ID.get(station_id, WEATHER[0])
    sample_count = max(3, min(points, 25))
    start = NOW - timedelta(hours=3 * (sample_count - 1))

    temperature_offsets = [-1.3, -0.9, -0.4, 0.1, 0.8, 1.2, 1.8, 1.4, 0.7, 0.2, -0.5, -1.0]
    rain_offsets = [0.0, 0.1, 0.0, 0.6, 1.4, 0.8, 2.2, 1.1, 0.3, 0.0, 0.2, 0.0]
    wind_offsets = [-2.0, -1.3, -0.8, -0.2, 0.5, 1.1, 1.6, 1.2, 0.6, 0.0, -0.5, -1.0]
    humidity_offsets = [3, 2, 1, 0, -1, -2, -3, -2, -1, 0, 1, 2]
    pressure_offsets = [-2, -1, 0, 1, 2, 1, 0, -1, -2, -1, 0, 1]

    points_out: list[WeatherSeriesPoint] = []
    for index in range(sample_count):
        cycle = index % len(temperature_offsets)
        points_out.append(
            WeatherSeriesPoint(
                station_id=base.station_id,
                station_name=base.station_name,
                observed_at=start + timedelta(hours=3 * index),
                temperature=round(base.temperature + temperature_offsets[cycle], 1),
                rain_1h=round(max(0.0, base.rain_1h + rain_offsets[cycle]), 1),
                wind_speed=round(max(0.0, base.wind_speed + wind_offsets[cycle]), 1),
                humidity=max(0, min(100, base.humidity + humidity_offsets[cycle])),
                pressure=max(980, min(1035, base.pressure + pressure_offsets[cycle])),
            )
        )

    return points_out


STORM_TRACK = [
    StormPoint(observed_at=datetime(2025, 5, 19, 7, tzinfo=timezone.utc), lat=13.0, lon=119.0, wind_kmh=88, category="Cấp 9", forecast=False),
    StormPoint(observed_at=datetime(2025, 5, 20, 7, tzinfo=timezone.utc), lat=14.2, lon=116.6, wind_kmh=98, category="Cấp 10", forecast=True),
    StormPoint(observed_at=datetime(2025, 5, 21, 7, tzinfo=timezone.utc), lat=15.5, lon=113.7, wind_kmh=98, category="Cấp 10", forecast=True),
    StormPoint(observed_at=datetime(2025, 5, 22, 7, tzinfo=timezone.utc), lat=16.7, lon=110.8, wind_kmh=83, category="Cấp 9", forecast=True),
]

ALERTS = [
    Alert(id="storm-1", severity="danger", title="ATNĐ đang hoạt động", message="ATNĐ trên Biển Đông đang di chuyển theo hướng Tây Tây Bắc.", created_at=NOW),
    Alert(id="rain-1", severity="warning", title="Mưa lớn", message="Trạm Tương Dương ghi nhận lượng mưa 24h đạt 152 mm.", created_at=NOW),
    Alert(id="wind-1", severity="watch", title="Gió mạnh", message="Khu vực Mường Xén có khả năng gió mạnh cấp 6-7.", created_at=NOW),
]


def overview() -> Overview:
    hottest = max(WEATHER, key=lambda item: item.temperature_max)
    coldest = min(WEATHER, key=lambda item: item.temperature_min)
    rainiest = max(WEATHER, key=lambda item: item.rain_24h)
    windy = max(WEATHER, key=lambda item: item.wind_speed)
    return Overview(
        hottest_station=hottest.station_name,
        highest_temperature=hottest.temperature_max,
        coldest_station=coldest.station_name,
        lowest_temperature=coldest.temperature_min,
        rainiest_station=rainiest.station_name,
        highest_rain_24h=rainiest.rain_24h,
        average_rain=round(sum(item.rain_24h for item in WEATHER) / len(WEATHER), 1),
        strongest_wind_station=windy.station_name,
        strongest_wind=windy.wind_speed,
        average_humidity=round(sum(item.humidity for item in WEATHER) / len(WEATHER)),
        average_pressure=round(sum(item.pressure for item in WEATHER) / len(WEATHER)),
        active_storms=1,
    )
