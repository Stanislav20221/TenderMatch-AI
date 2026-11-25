import argparse
from pathlib import Path

from app.db.session import SessionLocal
from app.services.catalog import load_catalog_file


def main() -> None:
    parser = argparse.ArgumentParser(description="Idempotently load the synthetic equipment catalog")
    parser.add_argument("--file", type=Path, default=Path("data/catalog.json"))
    args = parser.parse_args()
    with SessionLocal.begin() as session:
        processed = load_catalog_file(session, args.file)
    print(f"Processed {processed} SKU records (upsert by SKU)")


if __name__ == "__main__":
    main()
