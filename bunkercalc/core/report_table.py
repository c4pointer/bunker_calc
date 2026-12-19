"""The bunker report as a table: one row per tank, totals per fuel and overall."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Optional, Sequence

from .models import LEVEL_SOUNDING, TankStatus
from .report import trimmed

# title, attribute of ReportRow, decimals (None for text)
COLUMNS = (
    ("Tank", "tank", None),
    ("Fuel", "fuel", None),
    ("Sounding, cm", "sounding", 1),
    ("Ullage, cm", "ullage", 1),
    ("Temp, °C", "temperature", 1),
    ("Density 15 °C", "density", 4),
    ("Volume, m³", "volume", 3),
    ("VCF", "vcf", 4),
    ("Volume 15 °C, m³", "volume15", 3),
    ("Mass, MT", "mass", 3),
    ("Measured", "taken_at", None),
)


@dataclass(frozen=True)
class ReportRow:
    tank: str
    fuel: str
    density: float
    measured: bool = False
    sounding: Optional[float] = None
    ullage: Optional[float] = None
    temperature: Optional[float] = None
    volume: Optional[float] = None
    vcf: Optional[float] = None
    volume15: Optional[float] = None
    mass: Optional[float] = None
    taken_at: str = ""


@dataclass(frozen=True)
class Totals:
    volume: float
    volume15: float
    mass: float
    tanks_measured: int
    tanks_total: int


@dataclass(frozen=True)
class ReportGroup:
    code: str
    name: str
    color: str
    rows: tuple[ReportRow, ...]
    totals: Totals


DEFAULT_POSITION = "Chief Engineer / Officer in charge"
DATE_FORMATS = ("%Y-%m-%d %H:%M", "%Y-%m-%d", "%d.%m.%Y %H:%M", "%d.%m.%Y")


@dataclass(frozen=True)
class ReportDetails:
    """What the user may add to a report; every part is optional."""

    port: str = ""
    voyage: str = ""
    officer: str = ""
    position: str = ""

    @property
    def signed_as(self) -> str:
        return self.position or DEFAULT_POSITION

    @property
    def lines(self) -> list[tuple[str, str]]:
        """The filled in parts as ``(title, value)``."""
        pairs = (("Port", self.port), ("Voyage", self.voyage))
        return [(title, value) for title, value in pairs if value]


def parse_date(text: str) -> Optional[datetime]:
    """Read a report date; ``None`` when it is not one."""
    for style in DATE_FORMATS:
        try:
            return datetime.strptime(" ".join(text.split()), style)
        except ValueError:
            continue
    return None


@dataclass(frozen=True)
class BunkerReport:
    vessel: str
    when: datetime
    groups: tuple[ReportGroup, ...]
    totals: Totals
    trim: str
    details: ReportDetails = ReportDetails()

    @property
    def date_text(self) -> str:
        return self.when.strftime("%Y-%m-%d %H:%M")


def _row(status: TankStatus) -> ReportRow:
    tank, fuel, reading = status.tank, status.fuel, status.reading
    if reading is None:
        return ReportRow(tank.name, fuel.code, tank.density)
    levels = {tank.level_kind: reading.level}
    if reading.measured is not None and reading.measured_kind:
        levels[reading.measured_kind] = reading.measured
    return ReportRow(
        tank=tank.name,
        fuel=fuel.code,
        # The density the mass was calculated with, not a later setting.
        density=reading.density,
        measured=True,
        sounding=levels.get(LEVEL_SOUNDING) if reading.level is not None else None,
        ullage=levels.get("ullage") if reading.level is not None else None,
        temperature=reading.temperature,
        volume=reading.volume,
        vcf=reading.vcf,
        volume15=reading.volume * reading.vcf,
        mass=reading.mass,
        taken_at=reading.taken_at[:16].replace("T", " "),
    )


def _totals(rows: Sequence[ReportRow]) -> Totals:
    done = [row for row in rows if row.measured]
    return Totals(
        volume=sum(row.volume for row in done),
        volume15=sum(row.volume15 for row in done),
        mass=sum(row.mass for row in done),
        tanks_measured=len(done),
        tanks_total=len(rows),
    )


def _trim_text(statuses: Sequence[TankStatus]) -> str:
    trims = sorted(
        {s.reading.trim for s in statuses if s.reading and s.reading.level is not None}
    )
    if not any(trims):
        return "Even keel (no trim or list correction)"
    return "Trim " + ", ".join(trimmed(trim, 2) for trim in trims) + " m, no list correction"


def make_report(
    vessel: str,
    statuses: Sequence[TankStatus],
    when: Optional[datetime] = None,
    details: ReportDetails = ReportDetails(),
) -> BunkerReport:
    """Arrange the latest reading of every tank by fuel grade."""
    by_fuel: dict[int, list[TankStatus]] = {}
    for status in statuses:
        by_fuel.setdefault(status.fuel.id, []).append(status)
    groups = []
    for items in sorted(
        by_fuel.values(), key=lambda group: (group[0].fuel.position, group[0].fuel.id)
    ):
        fuel, rows = items[0].fuel, tuple(_row(item) for item in items)
        groups.append(ReportGroup(fuel.code, fuel.name, fuel.color, rows, _totals(rows)))
    return BunkerReport(
        vessel=vessel,
        when=when or datetime.now(),
        groups=tuple(groups),
        totals=_totals([row for group in groups for row in group.rows]),
        trim=_trim_text(statuses),
        details=details,
    )
