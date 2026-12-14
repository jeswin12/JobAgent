"""Excel tracker export: data/exports/JobAgent_tracker_<date>.xlsx"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from jobagent.db import Database

COLUMNS = [
    ("#", "num", 6), ("Score", "score", 7), ("Status", "status", 10), ("Filter", "filter_status", 8),
    ("Company", "company", 22), ("Title", "title", 36), ("Location", "location_text", 22),
    ("Posted", "posted_at", 12), ("Salary", "salary_text", 22), ("Summary", "summary", 45),
    ("Fit", "fit_reasons", 45), ("Gaps", "gaps", 40), ("Red flags", "red_flags", 35),
    ("Ask in screen", "asks", 45), ("Filter reasons", "filter_reasons", 45),
    ("Source", "source", 18), ("Link", "url", 50),
]


def export_tracker(db: Database, folder: Path) -> Path:
    workbook = Workbook()
    rows = sorted(db.all_jobs(), key=lambda r: (r["filter_status"] == "reject", -(r["score"] or -1)))
    # Sheet 1: only jobs that passed the rules (what you act on). Sheet 2: everything, for auditing.
    _fill(workbook.active, "Matches", [r for r in rows if r["filter_status"] != "reject" and r["status"] != "dropped"])
    _fill(workbook.create_sheet(), "All jobs", rows)

    path = folder / f"JobAgent_tracker_{datetime.now():%Y-%m-%d_%H%M}.xlsx"
    workbook.save(path)
    return path


def _fill(sheet, title: str, rows) -> None:
    sheet.title = title
    sheet.append([name for name, _, _ in COLUMNS])
    for cell in sheet[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="1F4E78")
    for row in rows:
        sheet.append([_cell(row[key], key) for _, key, _ in COLUMNS])
    for index, (_, _, width) in enumerate(COLUMNS, start=1):
        sheet.column_dimensions[get_column_letter(index)].width = width
    for row in sheet.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(wrap_text=True, vertical="top")
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions


def _cell(value, key):
    if value is None:
        return ""
    if key in ("fit_reasons", "gaps", "red_flags", "asks", "filter_reasons"):
        try:
            return "\n".join(json.loads(value))
        except (TypeError, ValueError):
            return value
    if key == "posted_at":
        return str(value)[:10]
    return value
