import argparse
from pathlib import Path

from app.services.catalog import DEFAULT_SEED, write_catalog


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate the deterministic synthetic equipment catalog")
    parser.add_argument("--output", type=Path, default=Path("data/catalog.json"))
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    args = parser.parse_args()
    total = write_catalog(args.output, args.seed)
    print(f"Wrote {total} synthetic records to {args.output}")


if __name__ == "__main__":
    main()
