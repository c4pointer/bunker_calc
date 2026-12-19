"""Plain text bunker report that can be shared from the phone."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Optional, Sequence

from .models import FuelTotal, TankStatus


def number(value: Optional[float], decimals: int = 2) -> str:
    """Format a number for display; ``None`` becomes a dash."""
    if value is None:
        return "-"
    text = f"{value:.{decimals}f}"
    return "0" + text[2:] if text.startswith("-0") and float(text) == 0 else text


def trimmed(value: float, decimals: int = 4) -> str:
    """Format without trailing zeros: 45.0 -> "45", 0.9500 -> "0.95"."""
    text = f"{value:.{decimals}f}"
    if "." in text:  # the zero of 240 is not a decimal
        text = text.rstrip("0").rstrip(".")
    return "0" if text in ("", "-0") else text


def short_time(iso: str) -> str:
    """ "2026-12-19T14:05:00" -> "19 Dec 14:05"."""
    try:
        return datetime.fromisoformat(iso).strftime("%d %b %H:%M")
    except (TypeError, ValueError):
        return ""


def measured_note(reading) -> str:
    """ "ullage 40 cm" when the tape reading was converted, else ""."""
    if reading.measured is None or not reading.measured_kind:
        return ""
    return f"{reading.measured_kind} {trimmed(reading.measured, 2)} cm"


def reading_notes(statuses: Sequence[TankStatus], when: datetime) -> list[str]:
    """What a reader of the report has to know about the readings in it."""
    notes, old, later = [], [], []
    for status in statuses:
        reading, name = status.reading, status.tank.name
        if reading is None:
            continue
        if reading.trim_clamped:
            notes.append(
                f"{name}: trim {trimmed(reading.trim_entered, 2)} m is outside the "
                f"table, calculated with {trimmed(reading.trim, 2)} m"
            )
        if reading.fuel_code and reading.fuel_code != status.fuel.code:
            notes.append(
                f"{name}: measured as {reading.fuel_code}, the tank was changed to "
                f"{status.fuel.code} later"
            )
        try:
            taken = datetime.fromisoformat(reading.taken_at)
        except ValueError:
            continue
        if taken < when - timedelta(hours=24):
            old.append((taken, name))
        elif taken > when + timedelta(minutes=1):
            later.append((taken, name))
    if old:
        oldest = min(old)[0].strftime("%d %b %Y %H:%M")
        names = ", ".join(name for _, name in old)
        notes.append(f"Measured more than 24 h before the report (oldest {oldest}): {names}")
    if later:
        notes.append(
            "Measured after the report date: " + ", ".join(name for _, name in later)
        )
    return notes


def build_report(
    vessel_name: str,
    statuses: Sequence[TankStatus],
    totals: Sequence[FuelTotal],
    when: Optional[datetime] = None,
) -> str:
    when = when or datetime.now()
    lines = [f"{vessel_name} - bunker report", when.strftime("%d %b %Y %H:%M"), ""]
    for total in totals:
        lines.append(
            f"{total.fuel.code}: {number(total.mass, 3)} MT / "
            f"{number(total.volume, 3)} m3 "
            f"({total.tanks_measured} of {total.tanks_total} tanks)"
        )
        for status in statuses:
            if status.fuel.id != total.fuel.id:
                continue
            reading = status.reading
            if reading is None:
                lines.append(f"  {status.tank.name}: not measured")
                continue
            level = (
                f"{trimmed(reading.level, 2)} cm, " if reading.level is not None else ""
            )
            note = measured_note(reading)
            if note:
                level += f"{note}, "
            lines.append(
                f"  {status.tank.name}: {level}{trimmed(reading.temperature, 1)} C, "
                f"{reading.density:.4f}, {number(reading.volume, 3)} m3, "
                f"{number(reading.mass, 3)} MT, {short_time(reading.taken_at)}"
            )
        lines.append("")
    if not totals:
        lines.append("No tanks yet.")
    elif len(totals) > 1:
        lines.append(
            f"TOTAL: {number(sum(total.mass for total in totals), 3)} MT / "
            f"{number(sum(total.volume for total in totals), 3)} m3"
        )
    notes = reading_notes(statuses, when)
    if notes:
        lines += ["", "Notes:", *(f"- {note}" for note in notes)]
    return "\n".join(lines).rstrip() + "\n"
