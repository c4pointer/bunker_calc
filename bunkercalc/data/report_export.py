"""Write the bunker report as CSV, XLSX or PDF. Everything is made offline."""

from __future__ import annotations

import csv
import io
import os
import re

from ..core.report_table import COLUMNS, BunkerReport, Totals

NAVY = (14, 27, 42)
AMBER = (255, 179, 0)
NOTE = 4.2  # mm per note line
SIGNATURE = 18  # mm below the table for the signature line


def _safe(text: str) -> str:
    """Keep spreadsheets from running a part of a name as a formula.

    Names may come from a vessel file made by someone else. Depending on the
    region, a spreadsheet splits cells at a semicolon or a tab as well, so
    these must not let a name start a new cell.
    """
    text = " ".join(re.sub(r"[;\t\r\n\x00-\x1f]", " ", text).split())
    return "'" + text if text[:1] in ("=", "+", "-", "@") else text


def _total_label(name: str, totals: Totals) -> str:
    return f"{name} ({totals.tanks_measured} of {totals.tanks_total} tanks)"


def _cell(value, decimals):
    if value is None:
        return ""
    return value if decimals is None else round(value, decimals)


def to_csv(report: BunkerReport) -> bytes:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\r\n", quoting=csv.QUOTE_ALL)
    writer.writerow(["Bunker report", _safe(report.vessel)])
    writer.writerow(["Date", report.date_text])
    for title, value in report.details.lines:
        writer.writerow([title, _safe(value)])
    writer.writerow(["Trim", report.trim])
    writer.writerow([])
    writer.writerow([title for title, _, _ in COLUMNS])

    def text(value, decimals) -> str:
        if value is None:
            return ""
        return _safe(value) if decimals is None else f"{value:.{decimals}f}"

    def total(label: str, totals: Totals) -> None:
        writer.writerow(
            [
                _safe(label) if name == "tank"
                else text(getattr(totals, name, None), decimals)
                for _, name, decimals in COLUMNS
            ]
        )

    for group in report.groups:
        for row in group.rows:
            writer.writerow([text(getattr(row, name), dec) for _, name, dec in COLUMNS])
        total(_total_label(f"Total {group.code}", group.totals), group.totals)
    total(_total_label("TOTAL", report.totals), report.totals)
    for note in report.notes:
        writer.writerow(["Note", _safe(note)])
    writer.writerow([])
    writer.writerow([_safe(report.details.signed_as), _safe(report.details.officer)])
    writer.writerow(["Signature", ""])
    return out.getvalue().encode("utf-8-sig")  # the mark makes Excel read UTF-8


def to_xlsx(report: BunkerReport) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    book = Workbook()
    sheet = book.active
    sheet.title = "Bunker report"

    def put(row: int, column: int, value, **style):
        cell = sheet.cell(row=row, column=column, value=value)
        if isinstance(value, str):
            cell.data_type = "s"  # never a formula
        for name, item in style.items():
            setattr(cell, name, item)
        return cell

    put(1, 1, f"{report.vessel} - bunker report", font=Font(bold=True, size=14))
    facts = [report.date_text, *(f"{t}: {v}" for t, v in report.details.lines)]
    put(2, 1, "  ·  ".join(facts))
    put(3, 1, report.trim)
    head = 5
    line = Side(style="thin", color="B8C2CC")
    for column, (title, _, _) in enumerate(COLUMNS, start=1):
        put(head, column, title, font=Font(bold=True, color="FFFFFF"),
            fill=PatternFill("solid", fgColor="0E1B2A"),
            alignment=Alignment(horizontal="center", vertical="center", wrap_text=True))
    row_number = head

    def fill_row(source, label=None, color=None) -> None:
        nonlocal row_number
        row_number += 1
        for column, (_, name, decimals) in enumerate(COLUMNS, start=1):
            value = label if label and name == "tank" else getattr(source, name, None)
            cell = put(row_number, column, _cell(value, decimals) if value != "" else None,
                       border=Border(bottom=line))
            if decimals is not None:
                cell.number_format = "0." + "0" * decimals
            if color:
                cell.font = Font(bold=True)
                cell.fill = PatternFill("solid", fgColor=color)

    for group in report.groups:
        for row in group.rows:
            fill_row(row)
        fill_row(group.totals, _total_label(f"Total {group.code}", group.totals), "E8EDF2")
    fill_row(report.totals, _total_label("TOTAL", report.totals), "FFD980")
    for note in report.notes:
        row_number += 1
        put(row_number, 1, "Note: " + note, font=Font(color="B3261E", size=9))
    sign = row_number + 3
    put(sign, 1, report.details.signed_as, font=Font(bold=True))
    put(sign, 4, report.details.officer or None)
    put(sign, 8, "Signature", font=Font(bold=True))
    for column in (4, 5, 6, 9, 10, 11):  # lines to write on
        sheet.cell(row=sign, column=column).border = Border(bottom=Side(style="thin"))
    put(sign + 2, 1, report.method, font=Font(italic=True, size=9))
    for column, width in enumerate((28, 8, 11, 10, 9, 11, 12, 9, 12, 12, 17), start=1):
        sheet.column_dimensions[get_column_letter(column)].width = width
    sheet.row_dimensions[head].height = 32
    sheet.freeze_panes = sheet.cell(row=head + 1, column=2)
    sheet.page_setup.orientation = "landscape"
    sheet.page_setup.paperSize = sheet.PAPERSIZE_A4
    sheet.page_setup.fitToWidth, sheet.page_setup.fitToHeight = 1, 0
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def to_pdf(report: BunkerReport, font_dir: str) -> bytes:
    """``font_dir`` holds Roboto-Regular.ttf and Roboto-Bold.ttf (from Kivy)."""
    from fpdf import FPDF

    widths = (40, 15, 22, 20, 19, 25, 26, 18, 30, 28, 34)  # 277 mm: A4 landscape
    # Rows get a little lower when that keeps everything on a single page.
    lines = sum(len(group.rows) + 2 for group in report.groups) + 1
    below = SIGNATURE + NOTE * len(report.notes)
    room = 210 - 15 - 39 - below - 2.5 - 1.5 * len(report.groups)
    height = min(6.6, room / lines) if room / lines >= 4.7 else 6.6

    class Document(FPDF):
        def header(self) -> None:
            self.set_fill_color(*NAVY)
            self.rect(0, 0, self.w, 24, style="F")
            self.set_fill_color(*AMBER)
            self.rect(0, 24, self.w, 1.2, style="F")
            self.set_text_color(255)
            self.set_xy(10, 6)
            self.set_font("Roboto", "B", 17)
            self.cell(150, 8, _fit(self, report.vessel, 150))
            self.set_font("Roboto", "", 10)
            facts = "  ·  ".join(f"{title}: {value}" for title, value in report.details.lines)
            self.set_xy(160, 6)
            self.cell(127, 6, report.date_text, align="R")
            self.set_xy(130, 14.5)
            self.cell(157, 5, _fit(self, facts, 157), align="R")
            self.set_xy(10, 14.5)
            self.cell(120, 5, "Bunker report  ·  " + report.trim)
            self.set_xy(10, 31)
            self.set_font("Roboto", "B", 8.5)
            self.set_fill_color(*NAVY)
            for (title, _, _), width in zip(COLUMNS, widths):
                self.cell(width, 8, title, align="L" if title == "Tank" else "C", fill=True)
            self.ln(8)

        def footer(self) -> None:
            self.set_y(-12)
            self.set_font("Roboto", "", 7.5)
            self.set_text_color(110)
            self.cell(220, 5, _fit(self, report.method, 220))
            self.cell(0, 5, f"BunkerCalc  ·  page {self.page_no()} of {{nb}}", align="R")

    def _fit(pdf, text: str, width: float) -> str:
        if pdf.get_string_width(text) <= width - 2:
            return text
        while text and pdf.get_string_width(text + "…") > width - 2:
            text = text[:-1]
        return text + "…"

    pdf = Document(orientation="L", unit="mm", format="A4")
    pdf.add_font("Roboto", "", os.path.join(font_dir, "Roboto-Regular.ttf"))
    pdf.add_font("Roboto", "B", os.path.join(font_dir, "Roboto-Bold.ttf"))
    pdf.set_title(f"{report.vessel} - bunker report {report.date_text}")
    pdf.set_creator("BunkerCalc")
    pdf.set_margins(10, 31, 10)
    pdf.set_auto_page_break(False)
    pdf.add_page()

    def new_page_if_needed(rows: float = 1) -> None:
        if pdf.get_y() + rows * height > pdf.h - 15:
            pdf.add_page()

    def row_cells(source, fill, label=None) -> None:
        pdf.set_fill_color(*fill)
        for (_, name, decimals), width in zip(COLUMNS, widths):
            if label and name in ("tank", "fuel", "sounding", "ullage", "temperature",
                                  "density"):
                if name == "tank":
                    pdf.cell(sum(widths[:6]), height, label, fill=True)
                continue
            value = getattr(source, name, None)
            text = "" if value is None else (
                value if decimals is None else f"{value:.{decimals}f}"
            )
            align = "L" if name == "tank" else "C" if name in ("fuel", "taken_at") else "R"
            pdf.cell(width, height, _fit(pdf, text, width), align=align, fill=True)
        pdf.ln(height)

    for group in report.groups:
        new_page_if_needed(3)  # the title is not left alone at the bottom
        red, green, blue = (int(group.color[i:i + 2], 16) for i in (1, 3, 5))
        pdf.ln(1.5)
        pdf.set_fill_color(red, green, blue)
        pdf.rect(10, pdf.get_y() + 1.2, 2.2, height - 2.4, style="F")
        pdf.set_x(14)
        pdf.set_font("Roboto", "B", 10)
        pdf.set_text_color(*NAVY)
        pdf.cell(0, height, f"{group.code}  ·  {group.name}")
        pdf.ln(height)
        for index, row in enumerate(group.rows):
            new_page_if_needed()
            pdf.set_font("Roboto", "", 9)
            pdf.set_text_color(*(NAVY if row.measured else (140, 150, 160)))
            if row.measured:
                row_cells(row, (244, 247, 250) if index % 2 else (255, 255, 255))
            else:
                pdf.set_fill_color(*((244, 247, 250) if index % 2 else (255, 255, 255)))
                pdf.cell(widths[0], height, _fit(pdf, row.tank, widths[0]), fill=True)
                pdf.cell(widths[1], height, row.fuel, align="C", fill=True)
                pdf.cell(sum(widths[2:5]), height, "not measured", align="C", fill=True)
                pdf.cell(widths[5], height, f"{row.density:.4f}", align="R", fill=True)
                pdf.cell(sum(widths[6:]), height, "", fill=True)
                pdf.ln(height)
        new_page_if_needed()
        pdf.set_font("Roboto", "B", 9)
        pdf.set_text_color(*NAVY)
        row_cells(group.totals, (226, 232, 238), _total_label(f"Total {group.code}", group.totals))
    if pdf.get_y() + height + 2.5 + below > pdf.h - 15:
        pdf.add_page()  # the total and the signature stay together
    pdf.ln(2.5)
    pdf.set_font("Roboto", "B", 10.5)
    pdf.set_text_color(*NAVY)
    row_cells(report.totals, (255, 217, 128), _total_label("TOTAL", report.totals))

    pdf.set_font("Roboto", "", 8)
    pdf.set_text_color(179, 38, 30)
    for note in report.notes:
        if pdf.get_y() + NOTE > pdf.h - 15:
            pdf.add_page()
            pdf.set_font("Roboto", "", 8)
            pdf.set_text_color(179, 38, 30)
        pdf.cell(277, NOTE, _fit(pdf, "Note: " + note, 277))
        pdf.ln(NOTE)
    if pdf.get_y() + SIGNATURE > pdf.h - 13:
        pdf.add_page()
    pdf.set_text_color(*NAVY)
    line_y = pdf.get_y() + 11
    pdf.set_draw_color(*NAVY)
    pdf.set_line_width(0.25)
    fields = (
        (10, 125, report.details.signed_as, report.details.officer),
        (145, 75, "Signature", ""),
        (230, 57, "Date", ""),
    )
    for x, width, caption, value in fields:
        pdf.line(x, line_y, x + width, line_y)
        pdf.set_font("Roboto", "B", 10)
        pdf.set_xy(x, line_y - 6)
        pdf.cell(width, 5.5, _fit(pdf, value, width))
        pdf.set_font("Roboto", "", 8)
        pdf.set_xy(x, line_y + 0.6)
        pdf.cell(width, 4, _fit(pdf, caption, width))
    return bytes(pdf.output())
