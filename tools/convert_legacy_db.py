"""Convert a BunkerCalc 1.x vessel database into a vessel JSON file.

Usage:
    python tools/convert_legacy_db.py viking_sea.db "Viking Sea" out.json \
        [--skip TANK ...]
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from bunkercalc.data.vessel_io import dumps, read_legacy_db  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database")
    parser.add_argument("name")
    parser.add_argument("output")
    parser.add_argument("--skip", nargs="*", default=[])
    args = parser.parse_args()
    data = read_legacy_db(args.database, args.name, tuple(args.skip))
    Path(args.output).write_text(dumps(data) + "\n", encoding="utf-8")
    print(f"{args.output}: {len(data['tanks'])} tanks")


if __name__ == "__main__":
    main()
