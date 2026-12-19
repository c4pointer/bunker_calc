"""Vessel files: export, import, bundled defaults and legacy databases.

A vessel file is a JSON document that carries a vessel with all of its tanks
and sounding tables. It is used for the vessels bundled with the application
and for moving a vessel from one phone to another.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any, Optional

from ..core.models import (
    LEVEL_KINDS,
    LEVEL_SOUNDING,
    MODE_DIRECT,
    MODE_TABLE,
    MODES,
)
from .db import Database, StorageError

FORMAT_NAME = "bunkercalc.vessel"
FORMAT_VERSION = 1
SEED_SETTING = "seeded"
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
             "color": fuel.color}
            for fuel in fuels.values()
            if fuel.code in used
        ],
        "tanks": tanks,
    }


def dumps(data: dict[str, Any]) -> str:
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"))


def loads(text: str) -> dict[str, Any]:
    try:
        data = json.loads(text)
    except (TypeError, ValueError) as exc:
        raise VesselFileError("File is not a BunkerCalc vessel file") from exc
    if not isinstance(data, dict) or data.get("format") != FORMAT_NAME:
        raise VesselFileError("File is not a BunkerCalc vessel file")
    try:
        version = int(data.get("version", 0))
    except (TypeError, ValueError) as exc:
        raise VesselFileError("File is not a BunkerCalc vessel file") from exc
    if version > FORMAT_VERSION:
        raise VesselFileError("Vessel file was made by a newer BunkerCalc version")
    if not isinstance(data.get("tanks"), list):
        raise VesselFileError("Vessel file has no tanks")
    return data


def _fuel_id(db: Database, code: str, declared: dict[str, dict]) -> int:
    code = (code or "HFO").strip().upper()
    fuel = db.fuel_by_code(code)
    if fuel is not None:
        return fuel.id
    spec = declared.get(code, {})
    color = spec.get("color") or _EXTRA_COLORS[len(db.fuels()) % len(_EXTRA_COLORS)]
    return db.save_fuel(
        code, spec.get("name") or code, float(spec.get("density") or 0.95), color
    )


def import_vessel(
    db: Database, data: dict[str, Any], name: Optional[str] = None
) -> int:
    """Create a vessel from a parsed vessel file and return its id."""
    declared = {
        str(fuel.get("code", "")).upper(): fuel
        for fuel in data.get("fuels", [])
        if isinstance(fuel, dict)
    }
    vessel_id = db.add_vessel(db.unique_vessel_name(name or str(data.get("name", ""))))
    try:
        for item in data["tanks"]:
            mode = item.get("mode", MODE_TABLE)
            level_kind = item.get("level_kind", LEVEL_SOUNDING)
            if mode not in MODES or level_kind not in LEVEL_KINDS:
                raise VesselFileError(f"Tank {item.get('name')!r} is malformed")
            tank_id = db.add_tank(
                vessel_id,
                str(item["name"]),
                _fuel_id(db, item.get("fuel", ""), declared),
                mode=mode,
                density=float(item["density"]),
                level_kind=level_kind,
                capacity=item.get("capacity"),
                height=item.get("height"),
            )
            rows = [
                (float(curve["trim"]), float(level), float(volume))
                for curve in item.get("table") or []
                for level, volume in zip(curve["levels"], curve["volumes"])
            ]
            if rows:
                db.set_table(tank_id, rows)
    except Exception as exc:  # whatever went wrong, leave no half-made vessel
        db.delete_vessel(vessel_id)
        if isinstance(exc, (VesselFileError, StorageError)):
            raise
        raise VesselFileError(f"Vessel file is malformed: {exc}") from exc
    return vessel_id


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
    try:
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
            rows = conn.execute(
                f"SELECT * FROM {quoted} ORDER BY sound_id"
            ).fetchall()
            if not rows or "volume" not in rows[0].keys():
                continue
            first = rows[0]
            keys = first.keys()
            density_row = rows[1] if len(rows) > 1 else first
            density = density_row["density"] if "density" in keys else None
            direct = "type" in keys and first["type"] == 1
            tank: dict[str, Any] = {
                "name": tank_name,
                "fuel": "MDO" if "state" in keys and first["state"] == 1 else "HFO",
                "mode": MODE_DIRECT if direct else MODE_TABLE,
                "level_kind": LEVEL_SOUNDING,
                "density": float(density or 0.95),
            }
            if not direct:
                points = [
                    (float(row["sound_id"]), float(row["volume"]))
                    for row in rows
                    if row["volume"] is not None
                ]
                tank["table"] = [
                    {
                        "trim": 0.0,
                        "levels": [level for level, _ in points],
                        "volumes": [volume for _, volume in points],
                    }
                ]
            tanks.append(tank)
    except sqlite3.DatabaseError as exc:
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
    }
