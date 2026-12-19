import io

import pytest

from bunkercalc.core.models import LEVEL_SOUNDING, LEVEL_ULLAGE
from bunkercalc.data.table_import import (
    TableImportError,
    parse_bytes,
    parse_text,
    table_to_csv,
)


def levels_volumes(parsed, trim=0.0):
    return [(level, volume) for t, level, volume in parsed.rows if t == trim]


def test_version_1_csv_format():
    parsed = parse_text("sound_id,volume\n0,0.77\n1,1.08\n2,1.43\n")
    assert levels_volumes(parsed) == [(0.0, 0.77), (1.0, 1.08), (2.0, 1.43)]
    assert parsed.level_unit == "cm"
    assert parsed.level_kind == LEVEL_SOUNDING
    assert parsed.warnings == []


@pytest.mark.parametrize(
    "text",
    [
        "Sounding;Volume\n0;0,77\n1;1,08\n2;1,43\n",  # semicolon, decimal comma
        "Sounding\tVolume\n0\t0.77\n1\t1.08\n2\t1.43\n",  # tab
        "Sounding | Volume\n0 | 0.77\n1 | 1.08\n2 | 1.43\n",  # pipe
        "0   0.77\n1   1.08\n2   1.43\n",  # whitespace, no header
        "0 0,77\n1 1,08\n2 1,43\n",  # whitespace with decimal comma
        '"0","0.77"\n"1","1.08"\n"2","1.43"\n',  # quoted
        "\ufeffsound,vol\r\n0,0.77\r\n1,1.08\r\n2,1.43\r\n",  # BOM and CRLF
    ],
)
def test_delimiters_and_decimal_marks(text):
    assert levels_volumes(parse_text(text)) == [(0.0, 0.77), (1.0, 1.08), (2.0, 1.43)]


def test_title_lines_and_units_row_are_skipped():
    text = (
        "M/V EXAMPLE - TANK CALIBRATION\n"
        "Tank: No.1 HFO (P)   Frames 45-60\n"
        "\n"
        "Sounding;Volume;Weight;LCG\n"
        "(mm);(m3);(MT);(m)\n"
        "0;0,5;0,48;12,1\n"
        "100;4,2;3,99;12,1\n"
        "200;9,0;8,55;12,2\n"
    )
    parsed = parse_text(text)
    assert parsed.level_unit == "mm"
    assert levels_volumes(parsed) == [(0.0, 0.5), (10.0, 4.2), (20.0, 9.0)]
    assert any("Ignored columns" in warning for warning in parsed.warnings)


def test_metres_are_converted():
    parsed = parse_text("Sounding (m),Volume (m3)\n0.00,1.0\n0.50,8.0\n1.25,21.0\n")
    assert parsed.level_unit == "m"
    assert levels_volumes(parsed) == [(0.0, 1.0), (50.0, 8.0), (125.0, 21.0)]


def test_unit_can_be_forced():
    parsed = parse_text("0,1.0\n500,8.0\n", level_unit="mm")
    assert levels_volumes(parsed) == [(0.0, 1.0), (50.0, 8.0)]


def test_volume_column_found_by_name_not_position():
    text = "Sounding,Weight MT,Volume m3\n0,0.9,1.0\n10,4.5,5.0\n20,9.0,10.0\n"
    parsed = parse_text(text)
    assert levels_volumes(parsed) == [(0.0, 1.0), (10.0, 5.0), (20.0, 10.0)]


def test_level_column_found_by_name():
    text = "No;Sounding cm;Volume m3\n1;0;1,0\n2;10;5,0\n3;20;10,0\n"
    parsed = parse_text(text)
    assert levels_volumes(parsed) == [(0.0, 1.0), (10.0, 5.0), (20.0, 10.0)]


def test_trim_columns_in_header():
    text = (
        "Sounding (cm);Trim -1.0 m;Trim 0.0 m;Trim 1.0 m\n"
        "0;0,52;0,77;1,01\n"
        "10;4,10;4,60;5,05\n"
        "20;8,90;9,50;10,2\n"
    )
    parsed = parse_text(text)
    assert parsed.trims == (-1.0, 0.0, 1.0)
    assert levels_volumes(parsed, -1.0) == [(0.0, 0.52), (10.0, 4.1), (20.0, 8.9)]
    assert parsed.table.lookup(10, 0.5).volume == pytest.approx((4.6 + 5.05) / 2)


def test_trim_values_on_their_own_header_row():
    text = (
        ";Trim (m);;\n"
        "Sounding;-0,5;0;0,5\n"
        "0;1;2;3\n"
        "10;11;12;13\n"
    )
    parsed = parse_text(text)
    assert parsed.trims == (-0.5, 0.0, 0.5)
    assert levels_volumes(parsed, 0.5) == [(0.0, 3.0), (10.0, 13.0)]


def test_ullage_table():
    parsed = parse_text("Ullage (cm),Volume\n0,100\n50,60\n100,0\n")
    assert parsed.level_kind == LEVEL_ULLAGE
    assert parsed.warnings == []
    assert parsed.table.lookup(25).volume == pytest.approx(80.0)


def test_rows_are_sorted_and_duplicates_reported():
    parsed = parse_text("20,9.0\n0,0.5\n10,4.2\n10,4.3\n")
    assert levels_volumes(parsed) == [(0.0, 0.5), (10.0, 4.3), (20.0, 9.0)]
    assert any("duplicated" in warning for warning in parsed.warnings)


def test_non_monotonic_table_gives_warning():
    parsed = parse_text("0,1\n1,2\n2,1.5\n3,4\n4,5\n")
    assert any("changes direction" in warning for warning in parsed.warnings)


def test_thousands_separators():
    parsed = parse_text("Sounding;Volume\n1 000;1.234,5\n2 000;2.468,0\n", level_unit="mm")
    assert levels_volumes(parsed) == [(100.0, 1234.5), (200.0, 2468.0)]


def test_blank_cells_are_skipped():
    parsed = parse_text("s;v\n0;1\n5;\n10;3\n20;7\n")
    assert levels_volumes(parsed) == [(0.0, 1.0), (10.0, 3.0), (20.0, 7.0)]


def test_cp1251_file():
    data = "Замер, см;Объём, м3\n0;1,5\n10;3,5\n".encode("cp1251")
    parsed = parse_bytes(data, "tank.csv")
    assert levels_volumes(parsed) == [(0.0, 1.5), (10.0, 3.5)]


@pytest.mark.parametrize("text", ["", "   \n\n", "hello\nworld\n", "a,b\n1,x\n", "1,2\n"])
def test_files_without_a_table_are_rejected(text):
    with pytest.raises(TableImportError):
        parse_text(text)


def test_old_xls_is_rejected_with_a_hint():
    with pytest.raises(TableImportError, match="xlsx"):
        parse_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 64, "tank.xls")


def test_xlsx_file():
    openpyxl = pytest.importorskip("openpyxl")
    book = openpyxl.Workbook()
    cover = book.active
    cover.title = "Cover"
    cover.append(["Tank calibration booklet"])
    sheet = book.create_sheet("No.1 HFO")
    sheet.append(["No.1 HFO TANK (P)"])
    sheet.append(["Sounding (cm)", "Volume (m3)", "Weight (MT)"])
    for level, volume in [(0, 0.77), (1, 1.08), (2, 1.43)]:
        sheet.append([level, volume, round(volume * 0.95, 3)])
    buffer = io.BytesIO()
    book.save(buffer)

    parsed = parse_bytes(buffer.getvalue(), "booklet.xlsx")
    assert levels_volumes(parsed) == [(0.0, 0.77), (1.0, 1.08), (2.0, 1.43)]


def test_csv_export_roundtrip():
    text = "Sounding (cm);Trim -1;Trim 0;Trim 1\n0;0,5;0,7;1,0\n10;4,1;4,6;5,0\n"
    parsed = parse_text(text)
    again = parse_text(table_to_csv(parsed.table))
    assert again.rows == parsed.rows

    single = parse_text("0,0.77\n1,1.08\n")
    assert parse_text(table_to_csv(single.table)).rows == single.rows


def test_trim_number_is_the_one_after_the_word():
    text = "Sounding;Vol m3 trim -1;Vol m3 trim 0;Vol m3 trim 1\n0;1;2;3\n10;11;12;13\n"
    parsed = parse_text(text)
    assert parsed.trims == (-1.0, 0.0, 1.0)
    assert levels_volumes(parsed, -1.0) == [(0.0, 1.0), (10.0, 11.0)]


def test_russian_ullage_header():
    data = "Пустота, см;Объем, м3\n0;100\n50;60\n".encode("utf-8")
    assert parse_bytes(data, "tank.csv").level_kind == LEVEL_ULLAGE


def test_litres_are_converted_to_cubic_metres():
    parsed = parse_text("Sounding cm;Volume, l\n0;500\n10;1500\n")
    assert levels_volumes(parsed) == [(0.0, 0.5), (10.0, 1.5)]
    assert any("litres" in warning for warning in parsed.warnings)


def test_cubic_metre_header_is_not_mistaken_for_litres():
    parsed = parse_text("Level (cm);Volume (m3)\n0;500\n10;1500\n")
    assert levels_volumes(parsed) == [(0.0, 500.0), (10.0, 1500.0)]
