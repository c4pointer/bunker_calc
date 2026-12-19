"""SQLite storage: vessels, tanks, sounding tables and readings.

Everything lives in one database file kept in the application's private data
directory, so it survives application updates. Schema changes are applied
through numbered migrations tracked with ``PRAGMA user_version``.
"""

from __future__ import annotations

import math
import re
import sqlite3
from datetime import datetime
from typing import Iterable, Optional, Sequence

from ..core.models import (
    LEVEL_KINDS,
    LEVEL_SOUNDING,
    MODE_TABLE,
    MODES,
    Fuel,
    FuelTotal,
    Reading,
    Tank,
    TankStatus,
    Vessel,
)
from ..core.tables import SoundingTable
from ..core.vcf import MAX_DENSITY_KG_M3, MIN_DENSITY_KG_M3

# The same range the calculation accepts, in kg/l.
MIN_DENSITY = MIN_DENSITY_KG_M3 / 1000.0
MAX_DENSITY = MAX_DENSITY_KG_M3 / 1000.0

MIGRATIONS: tuple[str, ...] = (
    # 1: initial schema
    """
    CREATE TABLE fuel (
        id INTEGER PRIMARY KEY,
        code TEXT NOT NULL UNIQUE COLLATE NOCASE,
        name TEXT NOT NULL,
        density REAL NOT NULL,
        color TEXT NOT NULL,
        position INTEGER NOT NULL DEFAULT 0
    );
    CREATE TABLE vessel (
        id INTEGER PRIMARY KEY,
        name TEXT NOT NULL UNIQUE COLLATE NOCASE,
        trim REAL NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL
    );
    CREATE TABLE tank (
        id INTEGER PRIMARY KEY,
        vessel_id INTEGER NOT NULL REFERENCES vessel(id) ON DELETE CASCADE,
        name TEXT NOT NULL COLLATE NOCASE,
        fuel_id INTEGER NOT NULL REFERENCES fuel(id),
        mode TEXT NOT NULL,
        level_kind TEXT NOT NULL DEFAULT 'sounding',
        density REAL NOT NULL,
        capacity REAL,
        position INTEGER NOT NULL DEFAULT 0,
        UNIQUE (vessel_id, name)
    );
    CREATE TABLE table_row (
        tank_id INTEGER NOT NULL REFERENCES tank(id) ON DELETE CASCADE,
        trim REAL NOT NULL DEFAULT 0,
        level REAL NOT NULL,
        volume REAL NOT NULL,
        PRIMARY KEY (tank_id, trim, level)
    ) WITHOUT ROWID;
    CREATE TABLE reading (
        id INTEGER PRIMARY KEY,
        tank_id INTEGER NOT NULL REFERENCES tank(id) ON DELETE CASCADE,
        taken_at TEXT NOT NULL,
        level REAL,
        trim REAL NOT NULL DEFAULT 0,
        temperature REAL NOT NULL,
        density REAL NOT NULL,
        volume REAL NOT NULL,
        vcf REAL NOT NULL,
        mass REAL NOT NULL
    );
    CREATE INDEX reading_tank ON reading (tank_id, id);
    CREATE TABLE setting (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL
    ) WITHOUT ROWID;
    """,
    # 2: ullage and sounding can be entered for any tank
    """
    ALTER TABLE tank ADD COLUMN height REAL;
    ALTER TABLE tank ADD COLUMN input_kind TEXT;
    ALTER TABLE reading ADD COLUMN measured REAL;
    ALTER TABLE reading ADD COLUMN measured_kind TEXT;
    """,
)

DEFAULT_FUELS = (
    ("HFO", "Heavy fuel oil", 0.9482, "#F2A33A"),
    ("MDO", "Marine diesel oil", 0.8600, "#4FC3F7"),
)


COLOR_PATTERN = re.compile(r"#[0-9A-Fa-f]{6}(?:[0-9A-Fa-f]{2})?")


class StorageError(ValueError):
    """Raised for user-facing storage problems (duplicates, bad values)."""


def _number(value, what: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise StorageError(f"{what} is not a number") from exc
    if not math.isfinite(number):
        raise StorageError(f"{what} is not a number")
    return number


def _positive(value, what: str) -> Optional[float]:
    """``None`` or a finite positive number."""
    if value is None:
        return None
    number = _number(value, what)
    if number <= 0:
        raise StorageError(f"{what} must be positive")
    return number


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


class Database:
    def __init__(self, path: str = ":memory:"):
        self.path = path
        self._conn = sqlite3.connect(path)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._tables: dict[int, Optional[SoundingTable]] = {}
        self._migrate()

    def close(self) -> None:
        self._conn.close()

    # -- schema ------------------------------------------------------------

    def _migrate(self) -> None:
        version = self._conn.execute("PRAGMA user_version").fetchone()[0]
        for number, script in enumerate(MIGRATIONS, start=1):
            if number <= version:
                continue
            self._conn.executescript(
                f"BEGIN;\n{script}\nPRAGMA user_version = {number};\nCOMMIT;"
            )
        # Seeded on an empty table rather than once per migration, so an
        # interrupted first start cannot leave the app without fuel grades.
        if not self._conn.execute("SELECT 1 FROM fuel LIMIT 1").fetchone():
            with self._conn:
                self._conn.executemany(
                    "INSERT INTO fuel (code, name, density, color, position) "
                    "VALUES (?, ?, ?, ?, ?)",
                    [(*fuel, pos) for pos, fuel in enumerate(DEFAULT_FUELS)],
                )

    # -- settings ----------------------------------------------------------

    def get_setting(self, key: str, default: Optional[str] = None) -> Optional[str]:
        row = self._conn.execute(
            "SELECT value FROM setting WHERE key = ?", (key,)
        ).fetchone()
        return row["value"] if row else default

    def set_setting(self, key: str, value: str) -> None:
        with self._conn:
            self._conn.execute(
                "INSERT INTO setting (key, value) VALUES (?, ?) "
                "ON CONFLICT (key) DO UPDATE SET value = excluded.value",
                (key, str(value)),
            )

    # -- fuels -------------------------------------------------------------

    @staticmethod
    def _fuel(row: sqlite3.Row) -> Fuel:
        return Fuel(
            row["id"], row["code"], row["name"], row["density"], row["color"],
            row["position"],
        )

    def fuels(self) -> list[Fuel]:
        rows = self._conn.execute("SELECT * FROM fuel ORDER BY position, id")
        return [self._fuel(row) for row in rows]

    def fuel(self, fuel_id: int) -> Fuel:
        row = self._conn.execute(
            "SELECT * FROM fuel WHERE id = ?", (fuel_id,)
        ).fetchone()
        if row is None:
            raise StorageError("Fuel grade not found")
        return self._fuel(row)

    def fuel_by_code(self, code: str) -> Optional[Fuel]:
        row = self._conn.execute(
            "SELECT * FROM fuel WHERE code = ?", (code.strip(),)
        ).fetchone()
        return self._fuel(row) if row else None

    def save_fuel(
        self,
        code: str,
        name: str,
        density: float,
        color: str,
        fuel_id: Optional[int] = None,
    ) -> int:
        code = code.strip().upper()
        if not code:
            raise StorageError("Fuel code is required")
        if not isinstance(color, str) or not COLOR_PATTERN.fullmatch(color):
            raise StorageError("Colour must look like #F2A33A")
        density = _number(density, "Density")
        if not MIN_DENSITY <= density <= MAX_DENSITY:
            raise StorageError(f"Density must be within {MIN_DENSITY:.3f}..{MAX_DENSITY:.3f} kg/l")
        try:
            with self._conn:
                if fuel_id is None:
                    position = self._conn.execute(
                        "SELECT COALESCE(MAX(position), -1) + 1 FROM fuel"
                    ).fetchone()[0]
                    cursor = self._conn.execute(
                        "INSERT INTO fuel (code, name, density, color, position) "
                        "VALUES (?, ?, ?, ?, ?)",
                        (code, name.strip() or code, float(density), color, position),
                    )
                    return cursor.lastrowid
                self._conn.execute(
                    "UPDATE fuel SET code = ?, name = ?, density = ?, color = ? "
                    "WHERE id = ?",
                    (code, name.strip() or code, float(density), color, fuel_id),
                )
                return fuel_id
        except sqlite3.IntegrityError as exc:
            raise StorageError(f"Fuel grade {code} already exists") from exc

    def delete_fuel(self, fuel_id: int) -> None:
        used = self._conn.execute(
            "SELECT COUNT(*) FROM tank WHERE fuel_id = ?", (fuel_id,)
        ).fetchone()[0]
        if used:
            raise StorageError(f"Fuel grade is used by {used} tank(s)")
        if len(self.fuels()) <= 1:
            raise StorageError("At least one fuel grade must remain")
        with self._conn:
            self._conn.execute("DELETE FROM fuel WHERE id = ?", (fuel_id,))

    # -- vessels -----------------------------------------------------------

    def vessels(self) -> list[Vessel]:
        rows = self._conn.execute(
            "SELECT id, name, trim FROM vessel ORDER BY name COLLATE NOCASE"
        )
        return [Vessel(row["id"], row["name"], row["trim"]) for row in rows]

    def vessel(self, vessel_id: int) -> Optional[Vessel]:
        row = self._conn.execute(
            "SELECT id, name, trim FROM vessel WHERE id = ?", (vessel_id,)
        ).fetchone()
        return Vessel(row["id"], row["name"], row["trim"]) if row else None

    def add_vessel(self, name: str) -> int:
        name = name.strip()
        if not name:
            raise StorageError("Vessel name is required")
        try:
            with self._conn:
                cursor = self._conn.execute(
                    "INSERT INTO vessel (name, created_at) VALUES (?, ?)",
                    (name, _now()),
                )
                return cursor.lastrowid
        except sqlite3.IntegrityError as exc:
            raise StorageError(f"Vessel {name} already exists") from exc

    def unique_vessel_name(self, name: str) -> str:
        """Return ``name`` or ``name (2)``, ``name (3)``... if it is taken."""
        name = name.strip() or "Vessel"
        taken = {vessel.name.lower() for vessel in self.vessels()}
        candidate, counter = name, 1
        while candidate.lower() in taken:
            counter += 1
            candidate = f"{name} ({counter})"
        return candidate

    def rename_vessel(self, vessel_id: int, name: str) -> None:
        name = name.strip()
        if not name:
            raise StorageError("Vessel name is required")
        try:
            with self._conn:
                self._conn.execute(
                    "UPDATE vessel SET name = ? WHERE id = ?", (name, vessel_id)
                )
        except sqlite3.IntegrityError as exc:
            raise StorageError(f"Vessel {name} already exists") from exc

    def set_vessel_trim(self, vessel_id: int, trim: float) -> None:
        with self._conn:
            self._conn.execute(
                "UPDATE vessel SET trim = ? WHERE id = ?", (float(trim), vessel_id)
            )

    def delete_vessel(self, vessel_id: int) -> None:
        tank_ids = [
            row[0]
            for row in self._conn.execute(
                "SELECT id FROM tank WHERE vessel_id = ?", (vessel_id,)
            )
        ]
        with self._conn:
            self._conn.execute("DELETE FROM vessel WHERE id = ?", (vessel_id,))
        for tank_id in tank_ids:
            self._tables.pop(tank_id, None)

    # -- tanks -------------------------------------------------------------

    @staticmethod
    def _tank(row: sqlite3.Row) -> Tank:
        return Tank(
            id=row["id"],
            vessel_id=row["vessel_id"],
            name=row["name"],
            fuel_id=row["fuel_id"],
            mode=row["mode"],
            level_kind=row["level_kind"],
            density=row["density"],
            capacity=row["capacity"],
            position=row["position"],
            height=row["height"],
            input_kind=row["input_kind"],
        )

    def tanks(self, vessel_id: int) -> list[Tank]:
        rows = self._conn.execute(
            "SELECT * FROM tank WHERE vessel_id = ? ORDER BY position, id",
            (vessel_id,),
        )
        return [self._tank(row) for row in rows]

    def tank(self, tank_id: int) -> Optional[Tank]:
        row = self._conn.execute(
            "SELECT * FROM tank WHERE id = ?", (tank_id,)
        ).fetchone()
        return self._tank(row) if row else None

    @staticmethod
    def _check_tank(name: str, mode: str, level_kind: str, density: float) -> str:
        name = str(name).strip()
        if not name:
            raise StorageError("Tank name is required")
        if mode not in MODES:
            raise StorageError(f"Unknown tank mode {mode}")
        if level_kind not in LEVEL_KINDS:
            raise StorageError(f"Unknown level kind {level_kind}")
        if not MIN_DENSITY <= _number(density, "Density") <= MAX_DENSITY:
            raise StorageError(f"Density must be within {MIN_DENSITY:.3f}..{MAX_DENSITY:.3f} kg/l")
        return name

    def add_tank(
        self,
        vessel_id: int,
        name: str,
        fuel_id: int,
        mode: str = MODE_TABLE,
        density: Optional[float] = None,
        level_kind: str = LEVEL_SOUNDING,
        capacity: Optional[float] = None,
        height: Optional[float] = None,
    ) -> int:
        if density is None:
            density = self.fuel(fuel_id).density
        name = self._check_tank(name, mode, level_kind, density)
        capacity = _positive(capacity, "Capacity")
        height = _positive(height, "Height")
        try:
            with self._conn:
                position = self._conn.execute(
                    "SELECT COALESCE(MAX(position), -1) + 1 FROM tank "
                    "WHERE vessel_id = ?",
                    (vessel_id,),
                ).fetchone()[0]
                cursor = self._conn.execute(
                    "INSERT INTO tank (vessel_id, name, fuel_id, mode, level_kind, "
                    "density, capacity, position, height) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (vessel_id, name, fuel_id, mode, level_kind, float(density),
                     capacity, position, height),
                )
                return cursor.lastrowid
        except sqlite3.IntegrityError as exc:
            raise StorageError(f"Tank {name} already exists") from exc

    def update_tank(
        self,
        tank_id: int,
        name: str,
        fuel_id: int,
        mode: str,
        density: float,
        level_kind: str = LEVEL_SOUNDING,
        capacity: Optional[float] = None,
        height: Optional[float] = None,
    ) -> None:
        name = self._check_tank(name, mode, level_kind, density)
        capacity = _positive(capacity, "Capacity")
        height = _positive(height, "Height")
        try:
            with self._conn:
                self._conn.execute(
                    "UPDATE tank SET name = ?, fuel_id = ?, mode = ?, "
                    "level_kind = ?, density = ?, capacity = ?, height = ? "
                    "WHERE id = ?",
                    (name, fuel_id, mode, level_kind, float(density), capacity,
                     height, tank_id),
                )
        except sqlite3.IntegrityError as exc:
            raise StorageError(f"Tank {name} already exists") from exc

    def set_tank_input(self, tank_id: int, kind: str) -> None:
        """Remember whether the level is entered as sounding or ullage."""
        if kind not in LEVEL_KINDS:
            raise StorageError(f"Unknown level kind {kind}")
        with self._conn:
            self._conn.execute(
                "UPDATE tank SET input_kind = ? WHERE id = ?", (kind, tank_id)
            )

    def set_tank_density(self, tank_id: int, density: float) -> None:
        with self._conn:
            self._conn.execute(
                "UPDATE tank SET density = ? WHERE id = ?", (float(density), tank_id)
            )

    def delete_tank(self, tank_id: int) -> None:
        with self._conn:
            self._conn.execute("DELETE FROM tank WHERE id = ?", (tank_id,))
        self._tables.pop(tank_id, None)

    def move_tank(self, tank_id: int, offset: int) -> None:
        """Move a tank up (negative offset) or down in its vessel's list."""
        tank = self.tank(tank_id)
        if tank is None:
            return
        ids = [item.id for item in self.tanks(tank.vessel_id)]
        index = ids.index(tank_id)
        target = max(0, min(len(ids) - 1, index + offset))
        ids.insert(target, ids.pop(index))
        with self._conn:
            self._conn.executemany(
                "UPDATE tank SET position = ? WHERE id = ?",
                [(position, item) for position, item in enumerate(ids)],
            )

    # -- sounding tables ---------------------------------------------------

    def set_table(self, tank_id: int, rows: Iterable[Sequence[float]]) -> int:
        """Replace the tank's table with ``(trim, level, volume)`` rows."""
        table = SoundingTable.from_rows(rows)  # validates and de-duplicates
        data = [(tank_id, *row) for row in table.rows()]
        with self._conn:
            self._conn.execute("DELETE FROM table_row WHERE tank_id = ?", (tank_id,))
            self._conn.executemany(
                "INSERT INTO table_row (tank_id, trim, level, volume) "
                "VALUES (?, ?, ?, ?)",
                data,
            )
        self._tables[tank_id] = table
        return len(data)

    def clear_table(self, tank_id: int) -> None:
        with self._conn:
            self._conn.execute("DELETE FROM table_row WHERE tank_id = ?", (tank_id,))
        self._tables[tank_id] = None

    def table(self, tank_id: int) -> Optional[SoundingTable]:
        if tank_id not in self._tables:
            rows = self._conn.execute(
                "SELECT trim, level, volume FROM table_row WHERE tank_id = ?",
                (tank_id,),
            ).fetchall()
            self._tables[tank_id] = (
                SoundingTable.from_rows(tuple(row) for row in rows) if rows else None
            )
        return self._tables[tank_id]

    def tank_capacity(self, tank: Tank) -> Optional[float]:
        if tank.capacity:
            return tank.capacity
        if tank.mode == MODE_TABLE:
            row = self._conn.execute(
                "SELECT MAX(volume) FROM table_row WHERE tank_id = ?", (tank.id,)
            ).fetchone()
            return row[0]
        return None

    # -- readings ----------------------------------------------------------

    @staticmethod
    def _reading(row: sqlite3.Row) -> Reading:
        return Reading(
            id=row["id"],
            tank_id=row["tank_id"],
            taken_at=row["taken_at"],
            level=row["level"],
            trim=row["trim"],
            temperature=row["temperature"],
            density=row["density"],
            volume=row["volume"],
            vcf=row["vcf"],
            mass=row["mass"],
            measured=row["measured"],
            measured_kind=row["measured_kind"],
        )

    def add_reading(
        self,
        tank_id: int,
        level: Optional[float],
        trim: float,
        temperature: float,
        density: float,
        volume: float,
        vcf: float,
        mass: float,
        taken_at: Optional[str] = None,
        measured: Optional[float] = None,
        measured_kind: Optional[str] = None,
    ) -> int:
        with self._conn:
            cursor = self._conn.execute(
                "INSERT INTO reading (tank_id, taken_at, level, trim, temperature, "
                "density, volume, vcf, mass, measured, measured_kind) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (tank_id, taken_at or _now(), level, trim, temperature, density,
                 volume, vcf, mass, measured, measured_kind),
            )
            return cursor.lastrowid

    def last_reading(self, tank_id: int) -> Optional[Reading]:
        row = self._conn.execute(
            "SELECT * FROM reading WHERE tank_id = ? ORDER BY id DESC LIMIT 1",
            (tank_id,),
        ).fetchone()
        return self._reading(row) if row else None

    def readings(self, tank_id: int, limit: int = 100) -> list[Reading]:
        rows = self._conn.execute(
            "SELECT * FROM reading WHERE tank_id = ? ORDER BY id DESC LIMIT ?",
            (tank_id, limit),
        )
        return [self._reading(row) for row in rows]

    def delete_reading(self, reading_id: int) -> None:
        with self._conn:
            self._conn.execute("DELETE FROM reading WHERE id = ?", (reading_id,))

    # -- aggregated views --------------------------------------------------

    def overview(self, vessel_id: int) -> list[TankStatus]:
        fuels = {fuel.id: fuel for fuel in self.fuels()}
        capacities = dict(
            self._conn.execute(
                "SELECT tank_id, MAX(volume) FROM table_row "
                "WHERE tank_id IN (SELECT id FROM tank WHERE vessel_id = ?) "
                "GROUP BY tank_id",
                (vessel_id,),
            ).fetchall()
        )
        latest = {
            row["tank_id"]: self._reading(row)
            for row in self._conn.execute(
                "SELECT * FROM reading WHERE id IN ("
                " SELECT MAX(id) FROM reading WHERE tank_id IN"
                " (SELECT id FROM tank WHERE vessel_id = ?) GROUP BY tank_id)",
                (vessel_id,),
            )
        }
        return [
            TankStatus(
                tank=tank,
                fuel=fuels[tank.fuel_id],
                capacity=tank.capacity or capacities.get(tank.id),
                reading=latest.get(tank.id),
            )
            for tank in self.tanks(vessel_id)
        ]

    def totals(self, vessel_id: int) -> list[FuelTotal]:
        """Totals per fuel grade from the latest reading of every tank."""
        grouped: dict[int, list[TankStatus]] = {}
        for status in self.overview(vessel_id):
            grouped.setdefault(status.fuel.id, []).append(status)
        totals = []
        for statuses in grouped.values():
            measured = [item.reading for item in statuses if item.reading]
            totals.append(
                FuelTotal(
                    fuel=statuses[0].fuel,
                    volume=sum(reading.volume for reading in measured),
                    mass=sum(reading.mass for reading in measured),
                    tanks_total=len(statuses),
                    tanks_measured=len(measured),
                )
            )
        totals.sort(key=lambda total: (total.fuel.position, total.fuel.id))
        return totals
