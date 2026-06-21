import os
from datetime import datetime
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv
from sqlalchemy import DateTime, Float, ForeignKey, String, create_engine, inspect, select, text
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, relationship, sessionmaker

load_dotenv()

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_WORKBOOK_PATH = PROJECT_ROOT / "intro" / "Stations_NA.xlsx"
DEFAULT_DATABASE_PATH = PROJECT_ROOT / "data" / "kttv.db"
DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite:///{DEFAULT_DATABASE_PATH}")
AUTO_STATION_API_URL = os.getenv(
    "KTTV_AUTO_STATION_API_URL",
    "http://203.209.181.170:2018/API_TB/BTB/XUAT/solieu.php",
)
AUTO_STATION_SO_PHUT = int(os.getenv("KTTV_AUTO_STATION_SO_PHUT", "60"))
AUTO_STATION_TINH_TONG = os.getenv("KTTV_AUTO_STATION_TINH_TONG", "1")
AUTO_STATION_API_OVERRIDES = {
    "ARG0000043": {"matram": "cuahoi", "ten_table": "mua_wb8"},
}

if DATABASE_URL.startswith("sqlite"):
    DEFAULT_DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)

engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {},
)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


class StationModel(Base):
    __tablename__ = "stations"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    station_name: Mapped[str] = mapped_column(String(160), nullable=False)
    display_name: Mapped[str] = mapped_column(String(160), nullable=False)
    station_type: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    source_type: Mapped[str] = mapped_column(String(32), nullable=False)
    lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    lon: Mapped[float | None] = mapped_column(Float, nullable=True)
    river: Mapped[str | None] = mapped_column(String(160), nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="normal")
    api_link_url: Mapped[str | None] = mapped_column(String(255), nullable=True)
    api_matram: Mapped[str | None] = mapped_column(String(32), nullable=True)
    api_ten_table: Mapped[str | None] = mapped_column(String(80), nullable=True)
    api_tinhtong: Mapped[str | None] = mapped_column(String(16), nullable=True)

    hydrology_levels: Mapped["HydrologyLevelModel | None"] = relationship(
        back_populates="station",
        cascade="all, delete-orphan",
        uselist=False,
    )


class HydrologyLevelModel(Base):
    __tablename__ = "hydrology_levels"

    station_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey("stations.id", ondelete="CASCADE"),
        primary_key=True,
    )
    alarm_1: Mapped[float] = mapped_column(Float, nullable=False)
    alarm_2: Mapped[float] = mapped_column(Float, nullable=False)
    alarm_3: Mapped[float] = mapped_column(Float, nullable=False)
    historical_max: Mapped[float] = mapped_column(Float, nullable=False)

    station: Mapped[StationModel] = relationship(back_populates="hydrology_levels")


class AutoRainObservationModel(Base):
    __tablename__ = "auto_rain_observations"

    station_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey("stations.id", ondelete="CASCADE"),
        primary_key=True,
    )
    observed_at: Mapped[datetime] = mapped_column(DateTime, primary_key=True)
    rain_1h: Mapped[float] = mapped_column(Float, nullable=False)
    fetched_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class WaterLevelObservationModel(Base):
    __tablename__ = "water_level_observations"

    station_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey("stations.id", ondelete="CASCADE"),
        primary_key=True,
    )
    observed_at: Mapped[datetime] = mapped_column(DateTime, primary_key=True)
    water_level: Mapped[float] = mapped_column(Float, nullable=False)
    fetched_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


def normalize_station_type(source_type: str) -> str:
    return "water" if source_type.strip().lower() == "hydrology" else "weather"


def _nullable_text(value) -> str | None:
    if pd.isna(value):
        return None
    text_value = str(value).strip()
    return text_value or None


def _nullable_float(value) -> float | None:
    return None if pd.isna(value) else float(value)


def _migrate_sqlite_stations_table() -> None:
    if not DATABASE_URL.startswith("sqlite") or not DEFAULT_DATABASE_PATH.exists():
        return

    with engine.begin() as connection:
        table_exists = connection.execute(
            text("SELECT name FROM sqlite_master WHERE type='table' AND name='stations'")
        ).first()
        if table_exists is None:
            return

        columns = connection.execute(text("PRAGMA table_info(stations)")).mappings().all()
        by_name = {column["name"]: column for column in columns}
        needs_rebuild = (
            by_name.get("lat", {}).get("notnull") == 1
            or by_name.get("lon", {}).get("notnull") == 1
        )
        missing_api_columns = [
            column
            for column in ["api_link_url", "api_matram", "api_ten_table", "api_tinhtong"]
            if column not in by_name
        ]

        if not needs_rebuild:
            for column in missing_api_columns:
                connection.execute(text(f"ALTER TABLE stations ADD COLUMN {column} VARCHAR"))
            return

        connection.execute(text("PRAGMA foreign_keys=OFF"))
        connection.execute(text("ALTER TABLE stations RENAME TO stations_old"))
        connection.execute(
            text(
                """
                CREATE TABLE stations (
                    id VARCHAR(32) NOT NULL PRIMARY KEY,
                    station_name VARCHAR(160) NOT NULL,
                    display_name VARCHAR(160) NOT NULL,
                    station_type VARCHAR(16) NOT NULL,
                    source_type VARCHAR(32) NOT NULL,
                    lat FLOAT,
                    lon FLOAT,
                    river VARCHAR(160),
                    status VARCHAR(16) NOT NULL,
                    api_link_url VARCHAR(255),
                    api_matram VARCHAR(32),
                    api_ten_table VARCHAR(80),
                    api_tinhtong VARCHAR(16)
                )
                """
            )
        )
        existing_columns = set(by_name)
        optional_selects = {
            "api_link_url": "api_link_url" if "api_link_url" in existing_columns else "NULL",
            "api_matram": "api_matram" if "api_matram" in existing_columns else "NULL",
            "api_ten_table": "api_ten_table" if "api_ten_table" in existing_columns else "NULL",
            "api_tinhtong": "api_tinhtong" if "api_tinhtong" in existing_columns else "NULL",
        }
        connection.execute(
            text(
                f"""
                INSERT INTO stations (
                    id, station_name, display_name, station_type, source_type,
                    lat, lon, river, status,
                    api_link_url, api_matram, api_ten_table, api_tinhtong
                )
                SELECT
                    id, station_name, display_name, station_type, source_type,
                    lat, lon, river, status,
                    {optional_selects["api_link_url"]},
                    {optional_selects["api_matram"]},
                    {optional_selects["api_ten_table"]},
                    {optional_selects["api_tinhtong"]}
                FROM stations_old
                """
            )
        )
        connection.execute(text("DROP TABLE stations_old"))
        connection.execute(text("CREATE INDEX ix_stations_station_type ON stations (station_type)"))
        connection.execute(text("PRAGMA foreign_keys=ON"))


def migrate_database() -> None:
    if DATABASE_URL.startswith("sqlite"):
        _migrate_sqlite_stations_table()
        return

    inspector = inspect(engine)
    if "stations" not in inspector.get_table_names():
        return

    existing_columns = {column["name"] for column in inspector.get_columns("stations")}
    with engine.begin() as connection:
        for column_name, column_type in {
            "api_link_url": "VARCHAR(255)",
            "api_matram": "VARCHAR(32)",
            "api_ten_table": "VARCHAR(80)",
            "api_tinhtong": "VARCHAR(16)",
        }.items():
            if column_name not in existing_columns:
                connection.execute(text(f"ALTER TABLE stations ADD COLUMN {column_name} {column_type}"))


def import_workbook(
    workbook_path: Path = DEFAULT_WORKBOOK_PATH,
    session: Session | None = None,
) -> tuple[int, int]:
    stations_df = pd.read_excel(workbook_path, sheet_name="auto", dtype={"id": str})
    levels_df = pd.read_excel(workbook_path, sheet_name="cap_bao_dong", dtype={"id": str})

    required_station_columns = {"id", "station", "Name", "type", "lat", "lon", "River", "Table"}
    required_level_columns = {"id", "station", "type", "BD1", "BD2", "BD3", "history"}
    if missing := required_station_columns.difference(stations_df.columns):
        raise ValueError(f"Sheet 'auto' is missing columns: {sorted(missing)}")
    if missing := required_level_columns.difference(levels_df.columns):
        raise ValueError(f"Sheet 'cap_bao_dong' is missing columns: {sorted(missing)}")

    owns_session = session is None
    db = session or SessionLocal()
    try:
        workbook_station_ids = {str(station_id).strip() for station_id in stations_df["id"]}
        for station in db.scalars(select(StationModel)):
            if station.id not in workbook_station_ids:
                db.delete(station)

        for row in stations_df.itertuples(index=False):
            station_id = str(row.id).strip()
            source_type = str(row.type).strip()
            api_table = _nullable_text(row.Table)
            api_override = AUTO_STATION_API_OVERRIDES.get(station_id, {})
            station = db.get(StationModel, station_id) or StationModel(id=station_id)
            station.station_name = str(row.station).strip()
            station.display_name = str(row.Name).strip()
            station.station_type = normalize_station_type(source_type)
            station.source_type = source_type
            station.lat = _nullable_float(row.lat)
            station.lon = _nullable_float(row.lon)
            station.river = _nullable_text(row.River)
            station.status = station.status or "normal"
            station.api_link_url = AUTO_STATION_API_URL if api_table else None
            station.api_matram = api_override.get("matram", station_id) if api_table else None
            station.api_ten_table = api_override.get("ten_table", api_table)
            station.api_tinhtong = AUTO_STATION_TINH_TONG if api_table else None
            db.add(station)

        db.flush()

        for row in levels_df.itertuples(index=False):
            station_id = str(row.id).strip()
            station = db.get(StationModel, station_id)
            if station is None:
                raise ValueError(f"Hydrology station {station_id} is absent from sheet 'auto'")
            if station.station_type != "water":
                raise ValueError(f"Station {station_id} has hydrology levels but type is {station.source_type}")

            levels = db.get(HydrologyLevelModel, station_id) or HydrologyLevelModel(station_id=station_id)
            levels.alarm_1 = float(row.BD1)
            levels.alarm_2 = float(row.BD2)
            levels.alarm_3 = float(row.BD3)
            levels.historical_max = float(row.history)
            db.add(levels)

        db.commit()
        return len(stations_df), len(levels_df)
    except Exception:
        db.rollback()
        raise
    finally:
        if owns_session:
            db.close()


def initialize_database() -> None:
    migrate_database()
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        has_stations = db.scalar(select(StationModel.id).limit(1)) is not None
        if not has_stations:
            import_workbook(session=db)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
