"""Import of tank calibration (sounding) tables from files.

Calibration tables come from shipyards in every imaginable layout, so the
importer does not expect a fixed format. It reads CSV/TSV/TXT (any common
delimiter, decimal point or comma) and XLSX files, finds the numeric block and
works out which column is the level and which columns are volumes. A table may
carry one volume column or one column per trim value, for example::

    Sounding (cm); Trim -1.0; Trim 0.0; Trim 1.0
    0;             0.52;      0.77;     1.01
    1;             0.81;      1.08;     1.36

Levels are converted to centimetres, the unit used throughout the app.
"""

from __future__ import annotations

import csv
import io
import itertools
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional, Sequence, Union

from ..core.models import LEVEL_SOUNDING, LEVEL_ULLAGE
from ..core.tables import SoundingTable, direction_changes, volumes_by_trim

Cell = Union[str, float, int, None]

UNIT_FACTORS = {"mm": 0.1, "cm": 1.0, "m": 100.0}

_LEVEL_WORDS = re.compile(
    r"sound|ullage|level|depth|height|innage|gauge|dip|замер|уров|взлив|пустот"
)
_VOLUME_WORDS = re.compile(r"vol|m3|m³|m\^3|cbm|cub|capac|объ[её]м")
_OTHER_WORDS = re.compile(
    r"weight|mass|\bmt\b|ton|%|percent|lcg|tcg|vcg|kg|fsm|moment|inertia|area"
)
_TRIM_WORDS = re.compile(r"trim|диффер")
_TRIM_VALUE = re.compile(r"(?:trim|диффер)[^\d+\-−]*([-+−]?\d+(?:[.,]\d+)?)")
_ULLAGE_WORDS = re.compile(r"ullage|outage|пустот")
_LITRE_WORDS = re.compile(r"\bl\b|\(l\)|lit(er|re)s?|\bltr\b|dm3|dm³|\bл\b|литр")
_NUMBER = re.compile(r"[-+−]?\d+(?:[.,]\d+)?")
_GROUPED = re.compile(r"[-+]?\d{1,3}(?: \d{3})+(?:[.,]\d+)?$")
_DELIMITERS = ("\t", ";", "|", ",")
# Characters of a cell that holds a number, and numbers whose separator may
# stand for thousands: "1,234" or "12.345.678", but not "0,529".
_NUMERIC_CELL = re.compile(r"[-+−]?[\d.,]+$")
_GROUPS = {mark: re.compile(rf"[-+−]?[1-9]\d{{0,2}}(?:{re.escape(mark)}\d{{3}})+$") for mark in ",."}
_FOREIGN_VOLUME = re.compile(r"\bft3\b|ft³|\bcu\.? ?ft\b|cubic f|\bbbls?\b|barrel|\bgal")

DECIMAL, THOUSANDS = "decimal", "thousands"

# Far above any real calibration table; they stop files made to exhaust the
# memory of the phone.
MAX_BYTES = 8_000_000
MAX_UNZIPPED = 25_000_000
MAX_CELLS = 600_000  # in all sheets together
MAX_INDEX = 1_000_000  # bytes of the parts that only list other parts
MAX_ROWS = 20_000
MAX_COLUMNS = 64
MAX_SHEETS = 60
MAX_HEADER_ROWS = 15
MAX_HEADER_CELL = 200


class TableImportError(ValueError):
    """Raised when no usable table can be found in the file."""


@dataclass
class ParsedTable:
    rows: list[tuple[float, float, float]]  # (trim, level in cm, volume in m3)
    level_unit: str
    level_kind: str
    warnings: list[str] = field(default_factory=list)
    direction_changes: int = 0
    # A comma or a dot that may mean either thing, what it was taken for, and
    # whether the file gives no hint, so that the user has to decide.
    separator: str = ""
    separator_is: str = DECIMAL
    ambiguous: bool = False

    @property
    def table(self) -> SoundingTable:
        return SoundingTable.from_rows(self.rows)

    @property
    def trims(self) -> tuple[float, ...]:
        return self.table.trims


# -- reading files into a grid of cells --------------------------------------


def _decode(data: bytes) -> str:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16")
    for encoding in ("utf-8-sig", "cp1251"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1")


def _number(
    cell: Cell, decimal_comma: bool = True, thousands: str = ""
) -> Optional[float]:
    """Parse a cell that holds nothing but a number, else return None.

    ``thousands`` names separators, "," or ".", that only group digits.
    """
    if cell is None or isinstance(cell, bool):
        return None
    if isinstance(cell, (int, float)):
        return float(cell)
    if len(cell) > MAX_HEADER_CELL:
        return None  # checked before any work on the text
    text = cell.strip().replace("\u00a0", " ").replace("−", "-")
    if not text:
        return None
    if " " in text:
        # Spaces are accepted only as thousands separators: "1 234,5".
        if not _GROUPED.match(text):
            return None
        text = text.replace(" ", "")
    if len(text) > 40:
        return None
    for mark in thousands:
        if _GROUPS[mark].match(text):
            text = text.replace(mark, "")
    if "," in text and "." in text:
        # "1,234.56" or "1.234,56": the last separator is the decimal one.
        if text.rfind(",") > text.rfind("."):
            text = text.replace(".", "").replace(",", ".")
        else:
            text = text.replace(",", "")
    elif "," in text:
        if not decimal_comma:
            return None
        text = text.replace(",", ".")
    try:
        value = float(text)
    except ValueError:
        return None
    return value if value == value and abs(value) != float("inf") else None


def _numeric_rows(grid: Sequence[Sequence[Cell]]) -> int:
    return sum(
        1
        for row in grid
        if sum(_number(cell, thousands=",.") is not None for cell in row) >= 2
    )


def _split_text(text: str) -> list[list[Cell]]:
    lines = [line for line in text.splitlines() if line.strip()]
    if not lines:
        raise TableImportError("File is empty")
    if len(lines) > MAX_ROWS:
        raise TableImportError(f"File has more than {MAX_ROWS} rows")
    best: list[list[Cell]] = []
    best_score = 0
    for delimiter in _DELIMITERS:
        grid: list[list[Cell]] = [
            [cell.strip() for cell in row[:MAX_COLUMNS]]
            for row in csv.reader(lines, delimiter=delimiter)
        ]
        if delimiter == ",":
            # With a comma delimiter the comma cannot be a decimal mark.
            score = sum(
                1
                for row in grid
                if sum(_number(cell, False, ",") is not None for cell in row) >= 2
            )
        else:
            score = _numeric_rows(grid)
        if score > best_score:
            best, best_score = grid, score
    whitespace: list[list[Cell]] = [line.split()[:MAX_COLUMNS] for line in lines]
    if _numeric_rows(whitespace) > best_score:
        best = whitespace
    if not best:
        raise TableImportError("No numeric rows found")
    return best


def _open_workbook(data: bytes):
    """Open a workbook, refusing one whose list of sheets is a trap.

    The check sits between two steps of openpyxl, so it sees exactly the
    sheets that openpyxl is about to read.
    """
    from openpyxl.packaging.relationship import get_rels_path
    from openpyxl.reader.excel import ExcelReader, _find_workbook_part

    class CheckedReader(ExcelReader):
        def _limit(self, *names: str) -> None:
            for name in names:
                if (
                    name in self.valid_files
                    and self.archive.getinfo(name).file_size > MAX_INDEX
                ):
                    raise TableImportError("The workbook is too large")

        def read_manifest(self):
            self._limit("[Content_Types].xml")
            super().read_manifest()

        def read_workbook(self):
            part = _find_workbook_part(self.package).PartName[1:]
            self._limit(part, get_rels_path(part))
            super().read_workbook()
            self.parser.assign_names = lambda: None  # named ranges are not used

        def read_worksheets(self):
            targets = [
                rel.target
                for _, rel in itertools.islice(self.parser.find_sheets(), MAX_SHEETS + 1)
            ]
            if len(targets) > MAX_SHEETS:
                raise TableImportError(f"The workbook has more than {MAX_SHEETS} sheets")
            if len(set(targets)) != len(targets):
                raise TableImportError("The workbook lists the same sheet several times")
            self._limit(*(get_rels_path(target) for target in targets))
            super().read_worksheets()

        def read_chartsheet(self, sheet, rel):
            """Charts and their drawings hold no table, so they stay unread."""

    reader = CheckedReader(
        io.BytesIO(data), read_only=True, data_only=True, keep_links=False
    )
    reader.read()
    return reader.wb


def _read_xlsx(data: bytes) -> list[list[Cell]]:
    try:
        import openpyxl  # noqa: F401
    except ImportError as exc:  # pragma: no cover - depends on the build
        raise TableImportError("XLSX files are not supported in this build") from exc
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            if sum(item.file_size for item in archive.infolist()) > MAX_UNZIPPED:
                raise TableImportError("The workbook is too large")
    except zipfile.BadZipFile as exc:
        raise TableImportError("The workbook is damaged") from exc
    try:
        book = _open_workbook(data)
    except Exception as exc:
        for reason in (exc, exc.__cause__):  # openpyxl wraps what it raises
            if isinstance(reason, TableImportError):
                raise reason from None
        raise TableImportError(f"Cannot open the workbook: {exc}") from exc
    best: list[list[Cell]] = []
    best_score = 0
    cells = 0
    try:
        for sheet in book.worksheets:
            grid: list[list[Cell]] = []
            for row in sheet.iter_rows(
                values_only=True, max_col=MAX_COLUMNS, max_row=MAX_ROWS
            ):
                cells += len(row)
                if cells > MAX_CELLS:
                    raise TableImportError("The workbook is too large")
                grid.append(
                    [
                        cell[:MAX_HEADER_CELL] if isinstance(cell, str)
                        else cell if isinstance(cell, (int, float)) else None
                        for cell in row
                    ]
                )
            score = _numeric_rows(grid)
            if score > best_score:
                best, best_score = grid, score
    finally:
        book.close()
    if not best:
        raise TableImportError("No numeric rows found in the workbook")
    return best


def read_cells(data: bytes, filename: str = "") -> list[list[Cell]]:
    """Read a file into a grid of cells (strings or numbers)."""
    if len(data) > MAX_BYTES:
        raise TableImportError(f"File is larger than {MAX_BYTES // 1_000_000} MB")
    suffix = Path(filename).suffix.lower()
    if suffix in (".xlsx", ".xlsm") or data.startswith(b"PK\x03\x04"):
        return _read_xlsx(data)
    if suffix == ".xls" or data.startswith(b"\xd0\xcf\x11\xe0"):
        raise TableImportError("Old .xls files are not supported, save as .xlsx or .csv")
    return _split_text(_decode(data))


# -- finding the table in the grid -------------------------------------------


def _header_text(header_rows: Sequence[Sequence[Cell]], column: int) -> str:
    parts = []
    for row in header_rows[-MAX_HEADER_ROWS:]:
        if column < len(row) and row[column] is not None:
            parts.append(str(row[column])[:MAX_HEADER_CELL])
    return " ".join(parts).lower()


def _trim_value(header_rows: Sequence[Sequence[Cell]], column: int) -> Optional[float]:
    """Trim a volume column stands for, taken from its header, if any."""
    for row in reversed(header_rows):
        if column < len(row):
            value = _number(row[column])
            if value is not None:
                return value
    text = _header_text(header_rows, column)
    # The number must follow the word: "Vol m3 trim -1" is trim -1, not 3.
    found = _TRIM_VALUE.search(text)
    if found:
        return _number(found.group(1))
    return None


def _detect_unit(header: str) -> str:
    """Unit of the levels, or an empty string when the header names none."""
    if re.search(r"\bmm\b|\(mm\)|мм", header):
        return "mm"
    if re.search(r"(\b|_)cm\b|\(cm\)|см|\bsound_id\b", header):
        return "cm"
    if re.search(r"\(m\)|\bm\b|\bmet(er|re)s?\b|\(м\)", header):
        return "m"
    return ""


def _separators(grid: Sequence[Sequence[Cell]]) -> tuple[str, str]:
    """Find out which separators group thousands.

    Returns ``(certain, doubtful)``: separators that surely only group digits,
    and one that may be a decimal mark or not.
    """
    cells = {
        cell.strip() for row in grid for cell in row if isinstance(cell, str)
    }
    cells = {cell for cell in cells if len(cell) <= 40 and _NUMERIC_CELL.match(cell)}
    both = [cell for cell in cells if "," in cell and "." in cell]
    if any(cell.rfind(",") > cell.rfind(".") for cell in both):
        return ".", ""  # "1.234,5"
    if both:
        return ",", ""  # "1,234.5"
    certain = ""
    for mark, other in ((",", "."), (".", ",")):
        marked = [cell for cell in cells if mark in cell]
        if not marked or not all(_GROUPS[mark].match(cell) for cell in marked):
            continue  # unused, or some "0,77" shows that it is a decimal mark
        if any(cell.count(mark) > 1 for cell in marked):
            certain += mark
        elif any(other in cell for cell in cells):
            certain += mark if mark == "," else ""  # "1,234" next to "900.5"
        else:
            return certain, mark
    return certain, ""


def parse_cells(
    grid: Sequence[Sequence[Cell]],
    level_unit: Optional[str] = None,
    separator_is: Optional[str] = None,
) -> ParsedTable:
    """Find the sounding table in a grid of cells.

    ``separator_is`` settles the meaning of a doubtful separator: "decimal" or
    "thousands". Without it the reading with the steadier volumes is taken,
    and the result is marked as ambiguous when both look alike.
    """
    certain, doubtful = _separators(grid)
    if not doubtful:
        return _parse(grid, level_unit, certain)
    if separator_is:
        grouping = certain + (doubtful if separator_is == THOUSANDS else "")
        parsed = _parse(grid, level_unit, grouping)
        parsed.separator, parsed.separator_is = doubtful, separator_is
        return parsed
    found = {}
    for meaning, grouping in ((DECIMAL, certain), (THOUSANDS, certain + doubtful)):
        try:
            found[meaning] = _parse(grid, level_unit, grouping)
        except TableImportError:
            if meaning == THOUSANDS and not found:
                raise
    meaning = min(found, key=lambda name: found[name].direction_changes)
    parsed = found[meaning]
    parsed.separator, parsed.separator_is = doubtful, meaning
    changes = {item.direction_changes for item in found.values()}
    # A dot with three digits after it is usual for volumes: "1.062".
    parsed.ambiguous = len(found) == 2 and len(changes) == 1 and doubtful == ","
    return parsed


def _parse(
    grid: Sequence[Sequence[Cell]], level_unit: Optional[str], grouping: str
) -> ParsedTable:
    numbers = [[_number(cell, thousands=grouping) for cell in row] for row in grid]
    candidates = [
        index
        for index, row in enumerate(numbers)
        if sum(value is not None for value in row) >= 2
    ]
    if len(candidates) < 2:
        raise TableImportError("No table found: need at least two numeric rows")

    width = max(len(numbers[index]) for index in candidates)
    hits = [0] * width
    for index in candidates:
        for column, value in enumerate(numbers[index]):
            if value is not None:
                hits[column] += 1
    numeric_columns = [
        column for column in range(width) if hits[column] >= 0.6 * len(candidates)
    ]
    if len(numeric_columns) < 2:
        raise TableImportError("No table found: need a level and a volume column")

    def is_data(index: int, level_column: int) -> bool:
        row = numbers[index]
        return level_column < len(row) and row[level_column] is not None

    # First guess the level column as the leftmost numeric one, then let the
    # header overrule it.
    level_column = numeric_columns[0]
    first_data = next(i for i in candidates if is_data(i, level_column))
    header_rows = [grid[i] for i in range(first_data)]
    for column in numeric_columns:
        if _LEVEL_WORDS.search(_header_text(header_rows, column)):
            level_column = column
            break
    data_rows = [i for i in candidates if is_data(i, level_column)]
    header_rows = [grid[i] for i in range(data_rows[0])]
    level_header = _header_text(header_rows, level_column)

    warnings: list[str] = []
    value_columns = [column for column in numeric_columns if column != level_column]
    trims = {column: _trim_value(header_rows, column) for column in value_columns}
    trim_columns = {
        column: trim for column, trim in trims.items() if trim is not None
    }
    if len(trim_columns) >= 2 and len(set(trim_columns.values())) == len(trim_columns):
        columns = trim_columns
        ignored = [column for column in value_columns if column not in trim_columns]
    else:
        named = [
            column
            for column in value_columns
            if _VOLUME_WORDS.search(_header_text(header_rows, column))
        ]
        plain = [
            column
            for column in value_columns
            if not _OTHER_WORDS.search(_header_text(header_rows, column))
        ]
        chosen = (named or plain or value_columns)[0]
        columns = {chosen: 0.0}
        ignored = [column for column in value_columns if column != chosen]
    if ignored:
        labels = ", ".join(
            _header_text(header_rows, column).strip() or f"#{column + 1}"
            for column in ignored
        )
        warnings.append(f"Ignored columns: {labels}")

    if any(_FOREIGN_VOLUME.search(_header_text(header_rows, column)) for column in columns):
        raise TableImportError(
            "Volumes are in cubic feet, barrels or gallons: convert them to m³ first"
        )
    # Volumes given in litres are converted to cubic metres.
    volume_factor = 1.0
    if any(_LITRE_WORDS.search(_header_text(header_rows, column)) for column in columns):
        volume_factor = 0.001
        warnings.append("Volumes are in litres: converted to m3")

    unit = level_unit or _detect_unit(level_header)
    if not unit:
        unit = "cm"
        warnings.append("The file names no unit for the levels: cm assumed, please check")
    if unit not in UNIT_FACTORS:
        raise TableImportError(f"Unknown level unit {unit}")
    factor = UNIT_FACTORS[unit]

    points: dict[tuple[float, float], float] = {}
    duplicates = 0
    negative = 0
    for index in data_rows:
        row = numbers[index]
        level = round(row[level_column] * factor, 6)
        for column, trim in columns.items():
            volume = row[column] if column < len(row) else None
            if volume is None:
                continue
            if volume < 0 or level < 0:
                negative += 1
                continue
            key = (float(trim), level)
            if key in points:
                duplicates += 1
            points[key] = volume * volume_factor
    if negative:
        warnings.append(f"Skipped {negative} negative value(s)")
    if duplicates:
        warnings.append(f"{duplicates} duplicated level(s): the last value was kept")

    changes = 0
    rows = sorted((trim, level, volume) for (trim, level), volume in points.items())
    for trim, volumes in volumes_by_trim(rows).items():
        if len(volumes) < 2:
            raise TableImportError("Table needs at least two rows")
        odd = direction_changes(volumes)
        if odd:
            changes += odd
            suffix = f" at trim {trim:g}" if len(columns) > 1 else ""
            warnings.append(f"Volume changes direction {odd} time(s){suffix}")
    if not rows:
        raise TableImportError("No usable rows found")

    level_kind = (
        LEVEL_ULLAGE if _ULLAGE_WORDS.search(level_header) else LEVEL_SOUNDING
    )
    return ParsedTable(rows, unit, level_kind, warnings, changes)


def parse_bytes(
    data: bytes,
    filename: str = "",
    level_unit: Optional[str] = None,
    separator_is: Optional[str] = None,
) -> ParsedTable:
    try:
        return parse_cells(read_cells(data, filename), level_unit, separator_is)
    except TableImportError:
        raise
    except Exception as exc:  # a file may be broken in any imaginable way
        raise TableImportError(f"The file cannot be read: {exc}") from exc


def parse_file(path: str, level_unit: Optional[str] = None) -> ParsedTable:
    return parse_bytes(Path(path).read_bytes(), str(path), level_unit)


def parse_text(text: str, level_unit: Optional[str] = None) -> ParsedTable:
    """Parse a table pasted as text."""
    return parse_cells(_split_text(text), level_unit)


def table_to_csv(table: SoundingTable) -> str:
    """Render a table as CSV that ``parse_text`` reads back unchanged."""
    trims = table.trims
    levels = sorted({level for trim in trims for level in table.curve(trim).levels})
    lookup = {
        trim: dict(zip(table.curve(trim).levels, table.curve(trim).volumes))
        for trim in trims
    }
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")

    def exact(value: float) -> str:
        return f"{value:.12g}"

    if len(trims) == 1:
        writer.writerow(["sounding_cm", "volume_m3"])
    else:
        writer.writerow(["sounding_cm"] + [f"trim {exact(trim)}" for trim in trims])
    for level in levels:
        writer.writerow(
            [exact(level)]
            + [
                exact(lookup[trim][level]) if level in lookup[trim] else ""
                for trim in trims
            ]
        )
    return out.getvalue()
