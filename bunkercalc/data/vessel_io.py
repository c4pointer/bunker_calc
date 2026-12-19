"""Vessel files: export, import, bundled defaults and legacy databases.

A vessel file is a JSON document that carries a vessel with all of its tanks
and sounding tables. It is used for the vessels bundled with the application
and for moving a vessel from one phone to another.
"""

from __future__ import annotations

import json
import math
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

from ..core.models import (
    LEVEL_KINDS,
    LEVEL_SOUNDING,
    MODE_DIRECT,
    MODE_TABLE,
    MODES,
)
from ..core.tables import direction_changes, volumes_by_trim
from .db import (
    MAX_CODE,
    MAX_NAME,
    MAX_TABLE_ROWS,
    MAX_TANKS,
    Database,
    StorageError,
    clean_name,
)

FORMAT_NAME = "bunkercalc.vessel"
FORMAT_VERSION = 1
SEED_SETTING = "seeded"
MAX_FILE = 20_000_000
MAX_TRIMS = 64
LEGACY_COLUMNS = ("sound_id", "volume", "density", "type", "state")
LEGACY_STEPS = 400  # x 100 000 SQLite steps; a real file needs a fraction
ASSETS_DIR = Path(__file__).resolve().parent.parent / "assets" / "vessels"

# Colours handed out to fuel grades created while importing a vessel file.
_EXTRA_COLORS = ("#81C784", "#BA68C8", "#FF8A65", "#90A4AE", "#DCE775")


class VesselFileError(ValueError):
    """Raised when a vessel file cannot be understood."""


def export_vessel(db: Database, vessel_id: int) -> dict[str, Any]:
    vessel = db.vessel(vessel_id)
    if vessel is None:
        raise VesselFileError("Vessel not found")
    fuels = {fuel.id: fuel for fuel in db.fuels()}
    tanks = []
    for tank in db.tanks(vessel_id):
        fuel = fuels[tank.fuel_id]
        item: dict[str, Any] = {
            "name": tank.name,
            "fuel": fuel.code,
            "mode": tank.mode,
            "level_kind": tank.level_kind,
            "density": tank.density,
        }
        if tank.capacity:
            item["capacity"] = tank.capacity
        if tank.height:
            item["height"] = tank.height
        table = db.table(tank.id)
        if table is not None:
            item["table"] = [
                {
                    "trim": trim,
                    "levels": list(table.curve(trim).levels),
                    "volumes": list(table.curve(trim).volumes),
                }
                for trim in table.trims
            ]
        tanks.append(item)
    used = {tank["fuel"] for tank in tanks}
    return {
        "format": FORMAT_NAME,
        "version": FORMAT_VERSION,
        "name": vessel.name,
        "fuels": [
            {"code": fuel.code, "name": fuel.name, "density": fuel.density,
             "color": fuel.color, "product": fuel.product}
            for fuel in fuels.values()
            if fuel.code in used
        ],
        "tanks": tanks,
    }


def dumps(data: dict[str, Any]) -> str:
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"))


def loads(text: str) -> dict[str, Any]:
    if len(text) > MAX_FILE:
        raise VesselFileError("The file is too large for a vessel file")
    try:
        data = json.loads(text)
    except (TypeError, ValueError, RecursionError) as exc:
        raise VesselFileError("File is not a BunkerCalc vessel file") from exc
    if not isinstance(data, dict) or data.get("format") != FORMAT_NAME:
        raise VesselFileError("File is not a BunkerCalc vessel file")
    try:
        version = int(data.get("version", 0))
    except (TypeError, ValueError, OverflowError) as exc:
        raise VesselFileError("File is not a BunkerCalc vessel file") from exc
    if version > FORMAT_VERSION:
        raise VesselFileError("Vessel file was made by a newer BunkerCalc version")
    if not isinstance(data.get("tanks"), list):
        raise VesselFileError("Vessel file has no tanks")
    return data


@dataclass(frozen=True)
class VesselSummary:
    """What a vessel file would add, shown before it is imported."""

    name: str
    tanks: int
    rows: int
    warnings: tuple[str, ...] = ()


def _real(value: Any, what: str) -> float:
    """A finite number that was written as a number."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise VesselFileError(f"{what} is not a number")
    try:
        number = float(value)
    except OverflowError as exc:
        raise VesselFileError(f"{what} is not a number") from exc
    if not math.isfinite(number):
        raise VesselFileError(f"{what} is not a number")
    return number


def _curves(tank: dict[str, Any], label: str) -> list[tuple[float, float, float]]:
    """Check the table of a tank and return its ``(trim, level, volume)`` rows."""
    rows: list[tuple[float, float, float]] = []
    curves = tank.get("table")
    if curves is None:
        return rows
    if not isinstance(curves, list):
        raise VesselFileError(f"{label}: the table is malformed")
    if len(curves) > MAX_TRIMS:
        raise VesselFileError(f"{label}: more than {MAX_TRIMS} trims")
    trims = set()
    for curve in curves:
        if not isinstance(curve, dict):
            raise VesselFileError(f"{label}: the table is malformed")
        trim = _real(curve.get("trim", 0), f"{label}: trim")
        levels, volumes = curve.get("levels"), curve.get("volumes")
        if not isinstance(levels, list) or not isinstance(volumes, list):
            raise VesselFileError(f"{label}: the table is malformed")
        if len(levels) != len(volumes):
            raise VesselFileError(
                f"{label}: {len(levels)} levels but {len(volumes)} volumes"
            )
        if trim in trims or len(set(map(str, levels))) != len(levels):
            raise VesselFileError(f"{label}: a level or a trim appears twice")
        trims.add(trim)
        if len(rows) + len(levels) > MAX_TABLE_ROWS:
            raise VesselFileError(f"{label}: the table is too long")
        for level, volume in zip(levels, volumes):
            row = (trim, _real(level, f"{label}: level"), _real(volume, f"{label}: volume"))
            if row[1] < 0 or row[2] < 0:
                raise VesselFileError(f"{label}: levels and volumes must not be negative")
            rows.append(row)
    return rows


def check_vessel(data: dict[str, Any]) -> VesselSummary:
    """Check a vessel file completely without storing anything."""
    warnings = [str(text) for text in data.get("warnings") or []][:20]
    tanks = data["tanks"]
    if len(tanks) > MAX_TANKS:
        raise VesselFileError(f"The file has more than {MAX_TANKS} tanks")
    names, total = set(), 0
    for number, tank in enumerate(tanks, start=1):
        if not isinstance(tank, dict):
            raise VesselFileError(f"Tank {number} is malformed")
        name = clean_name(tank.get("name"), f"The name of tank {number}")
        if name.casefold() in names:
            raise VesselFileError(f"Tank {name} appears twice")
        names.add(name.casefold())
        if tank.get("mode", MODE_TABLE) not in MODES:
            raise VesselFileError(f"{name}: unknown kind of tank")
        if tank.get("level_kind", LEVEL_SOUNDING) not in LEVEL_KINDS:
            raise VesselFileError(f"{name}: unknown kind of levels")
        _real(tank.get("density"), f"{name}: density")
        for key in ("capacity", "height"):
            if tank.get(key) is not None:
                _real(tank[key], f"{name}: {key}")
        rows = _curves(tank, name)
        total += len(rows)
        if tank.get("mode", MODE_TABLE) == MODE_TABLE and not rows:
            warnings.append(f"{name} has no sounding table")
        if any(map(direction_changes, volumes_by_trim(rows).values())):
            warnings.append(f"{name}: the volume goes up and down, check its table")
    name = clean_name(data.get("name") or "Vessel", "Vessel name", 4 * MAX_NAME)
    return VesselSummary(name[:MAX_NAME], len(tanks), total, tuple(warnings))


def _fuel_id(db: Database, code: str, declared: dict[str, dict]) -> int:
    code = clean_name(code or "HFO", "Fuel code", MAX_CODE).upper()
    fuel = db.fuel_by_code(code)
    if fuel is not None:
        return fuel.id
    spec = declared.get(code, {})
    color = spec.get("color") or _EXTRA_COLORS[len(db.fuels()) % len(_EXTRA_COLORS)]
    return db.save_fuel(
        code,
        spec.get("name") or code,
        float(spec.get("density") or 0.95),
        color,
        product=spec.get("product") or "fuel",
    )


def import_vessel(
    db: Database, data: dict[str, Any], name: Optional[str] = None
) -> int:
    """Create a vessel from a parsed vessel file and return its id.

    The file is checked first and stored in one step: either the complete
    vessel appears or nothing changes.
    """
    try:
        summary = check_vessel(data)
        fuels = data.get("fuels") or []
        if not isinstance(fuels, list):
            raise VesselFileError("The fuel grades are malformed")
        declared = {
            str(fuel.get("code", "")).strip().upper(): fuel
            for fuel in fuels
            if isinstance(fuel, dict)
        }
        with db.transaction():
            vessel_id = db.add_vessel(db.unique_vessel_name(name or summary.name))
            for item in data["tanks"]:
                tank_id = db.add_tank(
                    vessel_id,
                    item["name"],
                    _fuel_id(db, item.get("fuel", ""), declared),
                    mode=item.get("mode", MODE_TABLE),
                    density=item["density"],
                    level_kind=item.get("level_kind", LEVEL_SOUNDING),
                    capacity=item.get("capacity"),
                    height=item.get("height"),
                )
                rows = _curves(item, str(item["name"]))
                if rows:
                    db.set_table(tank_id, rows)
            return vessel_id
    except (VesselFileError, StorageError):
        raise
    except Exception as exc:
        raise VesselFileError(f"Vessel file is malformed: {exc}") from exc


def seed_defaults(db: Database) -> int:
    """Load the bundled vessels on the very first start. Returns their count."""
    if db.get_setting(SEED_SETTING):
        return 0
    count = 0
    if not db.vessels():
        for path in sorted(ASSETS_DIR.glob("*.json")):
            import_vessel(db, loads(path.read_text(encoding="utf-8")))
            count += 1
    db.set_setting(SEED_SETTING, "1")
    return count


# -- legacy BunkerCalc 1.x databases ----------------------------------------


def read_legacy_db(path: str, name: str, skip: tuple[str, ...] = ()) -> dict[str, Any]:
    """Convert a BunkerCalc 1.x vessel database into vessel file data.

    The old format kept one SQLite table per tank. The fuel kind (``state``:
    1 = MDO), the tank mode (``type``: 1 = reading is a volume) and the default
    density were repeated on every row.
    """
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    warnings = []
    steps = iter(range(LEGACY_STEPS))
    try:
        # The file comes from outside: nothing in it may run or grow.
        conn.execute("PRAGMA trusted_schema = OFF")
        conn.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 10_000)
        conn.set_progress_handler(lambda: next(steps, None) is None, 100_000)
        for kind, sql in conn.execute("SELECT type, sql FROM sqlite_master"):
            plain = (sql or "").upper()
            if kind not in ("table", "index") or "VIRTUAL" in plain or (
                "GENERATED" in plain or " AS (" in plain or " AS(" in plain
            ):
                raise VesselFileError("The database has parts BunkerCalc 1.x never made")
        names = [
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY rowid"
            )
        ]
        tanks = []
        for tank_name in names:
            if tank_name in skip:
                continue
            quoted = '"' + tank_name.replace('"', '""') + '"'
            columns = [row["name"] for row in conn.execute(f"PRAGMA table_info({quoted})")]
            if "sound_id" not in columns or "volume" not in columns:
                continue
            if len(tanks) >= MAX_TANKS:
                raise VesselFileError(f"The database has more than {MAX_TANKS} tanks")
            wanted = [c for c in LEGACY_COLUMNS if c in columns]
            rows = []
            # Row by row and unsorted: SQLite would collect everything for the
            # sorting before the first value could be checked.
            for row in conn.execute(f"SELECT {', '.join(wanted)} FROM {quoted}"):
                if not all(v is None or isinstance(v, (int, float)) for v in row):
                    raise VesselFileError(f"{tank_name}: the table holds no numbers")
                if len(rows) >= MAX_TABLE_ROWS:
                    raise VesselFileError(f"{tank_name}: the table is too long")
                rows.append(row)
            rows.sort(key=lambda row: (row["sound_id"] is not None, row["sound_id"] or 0))
            if not rows:
                continue
            first = rows[0]
            keys = first.keys()
            density_row = rows[1] if len(rows) > 1 else first
            density = density_row["density"] if "density" in keys else None
            if not density:
                density = 0.95
                warnings.append(f"{tank_name} has no density: 0.9500 is set, please check")
            direct = "type" in keys and first["type"] == 1
            tank: dict[str, Any] = {
                "name": tank_name,
                "fuel": "MDO" if "state" in keys and first["state"] == 1 else "HFO",
                "mode": MODE_DIRECT if direct else MODE_TABLE,
                "level_kind": LEVEL_SOUNDING,
                "density": float(density),
            }
            if not direct:
                points = [
                    (float(row["sound_id"]), float(row["volume"]))
                    for row in rows
                    if row["volume"] is not None and row["sound_id"] is not None
                ]
                tank["table"] = [
                    {
                        "trim": 0.0,
                        "levels": [level for level, _ in points],
                        "volumes": [volume for _, volume in points],
                    }
                ]
            tanks.append(tank)
    except (sqlite3.Error, TypeError, ValueError) as exc:
        if isinstance(exc, VesselFileError):
            raise
        raise VesselFileError(f"Not a BunkerCalc 1.x database: {exc}") from exc
    finally:
        conn.close()
    if not tanks:
        raise VesselFileError("Database has no tank tables")
    return {
        "format": FORMAT_NAME,
        "version": FORMAT_VERSION,
        "name": name,
        "tanks": tanks,
        "warnings": warnings,
    }
