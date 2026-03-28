"""
exporter.py — Export combined rows to Excel (.xlsx) and CSV.

Commit: feat: implement Excel/CSV exporter

Sheet: "NA Documents"
- Bold headers
- Auto-adjusted column widths
"""

from __future__ import annotations

import csv
import logging
from pathlib import Path
from typing import Sequence

import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.utils import get_column_letter

from schema import CombinedRow

logger = logging.getLogger(__name__)

SHEET_NAME = "NA Documents"

COLUMNS: list[tuple[str, str]] = [
    ("sr_no",             "Sr.no."),
    ("village",           "Village"),
    ("survey_no",         "Survey No."),
    ("area_in_na_order",  "Area in NA Order"),
    ("dated",             "Dated"),
    ("na_order_no",       "NA Order No."),
    ("lease_deed_doc_no", "Lease Deed Doc. No."),
    ("lease_area",        "Lease Area"),
    ("lease_start",       "Lease Start"),
]


def export(rows: Sequence[CombinedRow], output_dir: str | Path = "output") -> None:
    """
    Write Excel and CSV files to output_dir.

    Args:
        rows:       Ordered list of CombinedRow instances.
        output_dir: Directory for output files (created if absent).
    """
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)

    xlsx_path = out / "compliance_report.xlsx"
    csv_path = out / "compliance_report.csv"

    _write_excel(rows, xlsx_path)
    _write_csv(rows, csv_path)

    logger.info("[export] Excel → %s", xlsx_path)
    logger.info("[export] CSV   → %s", csv_path)
    print(f"\n  Output Excel : {xlsx_path}")
    print(f"  Output CSV   : {csv_path}")


# ---------------------------------------------------------------------------
# Private writers
# ---------------------------------------------------------------------------

def _write_excel(rows: Sequence[CombinedRow], path: Path) -> None:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = SHEET_NAME

    header_font = Font(bold=True, color="FFFFFF")
    header_fill = PatternFill("solid", fgColor="2E4057")
    header_align = Alignment(horizontal="center", vertical="center")

    # Write headers
    for col_idx, (_, label) in enumerate(COLUMNS, start=1):
        cell = ws.cell(row=1, column=col_idx, value=label)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = header_align

    # Write data rows
    for row_idx, row in enumerate(rows, start=2):
        row_data = row.model_dump()
        for col_idx, (field, _) in enumerate(COLUMNS, start=1):
            value = row_data.get(field)
            ws.cell(row=row_idx, column=col_idx, value=value)

    # Auto-adjust column widths
    for col_idx, (_, label) in enumerate(COLUMNS, start=1):
        col_letter = get_column_letter(col_idx)
        max_width = len(label)
        for row_idx in range(2, ws.max_row + 1):
            cell_value = ws.cell(row=row_idx, column=col_idx).value
            if cell_value is not None:
                max_width = max(max_width, len(str(cell_value)))
        ws.column_dimensions[col_letter].width = max_width + 4

    # Freeze header row
    ws.freeze_panes = "A2"

    wb.save(path)


def _write_csv(rows: Sequence[CombinedRow], path: Path) -> None:
    headers = [label for _, label in COLUMNS]
    fields = [field for field, _ in COLUMNS]

    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(headers)
        for row in rows:
            row_data = row.model_dump()
            writer.writerow([row_data.get(f) for f in fields])
