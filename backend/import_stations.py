import argparse
from pathlib import Path

from backend.database import Base, DEFAULT_WORKBOOK_PATH, engine, import_workbook, migrate_database


def main() -> None:
    parser = argparse.ArgumentParser(description="Import KTTV stations and hydrology levels from Excel.")
    parser.add_argument(
        "workbook",
        nargs="?",
        type=Path,
        default=DEFAULT_WORKBOOK_PATH,
        help="Path to the station workbook.",
    )
    args = parser.parse_args()

    migrate_database()
    Base.metadata.create_all(bind=engine)
    station_count, level_count = import_workbook(args.workbook)
    print(f"Imported {station_count} stations and {level_count} hydrology level records.")


if __name__ == "__main__":
    main()
