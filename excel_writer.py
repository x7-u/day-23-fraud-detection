"""Day 23. Excel writer for fraud detection."""
from __future__ import annotations

import datetime as dt
import logging
import re
from io import BytesIO
from pathlib import Path

from openpyxl import Workbook
from openpyxl.drawing.image import Image as XLImage
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

log = logging.getLogger(__name__)

GBP_FMT = '"GBP "#,##0.00'
INT_FMT = "#,##0"

INK = "FF0E0F12"
RED = "FFE54B4B"
AMBER = "FFE0A235"
GREEN = "FF3FB984"
GREY = "FF5A5F6A"

THIN = Font(name="Inter", size=10, color=INK)
BOLD = Font(name="Inter", size=10, bold=True, color=INK)
H1 = Font(name="Inter", size=18, bold=True, color="FFFFFFFF")
SMALL = Font(name="Inter", size=9, bold=True, color="FFFFFFFF")

INK_FILL = PatternFill("solid", fgColor=INK)
RED_FILL = PatternFill("solid", fgColor="FFFCE7E7")
AMBER_FILL = PatternFill("solid", fgColor="FFFDF3DC")
GREEN_FILL = PatternFill("solid", fgColor="FFE6F6EE")


def _slug(s: str) -> str:
    s = (s or "").strip().lower()
    s = re.sub(r"[^a-z0-9]+", "_", s).strip("_")
    return s or "company"


def _sev_fill(sev: str) -> PatternFill:
    return {"high": RED_FILL, "medium": AMBER_FILL,
             "low": GREEN_FILL}.get(sev, GREEN_FILL)


def _autosize(ws, max_col: int) -> None:
    for col_idx in range(1, max_col + 1):
        letter = get_column_letter(col_idx)
        longest = 0
        for cell in ws[letter]:
            v = cell.value
            if v is None: continue
            longest = max(longest, len(str(v)))
        ws.column_dimensions[letter].width = min(max(12, longest + 2), 55)


def _set_row(ws, row, values, font=None, fill=None, fmts=None):
    for i, v in enumerate(values, 1):
        c = ws.cell(row=row, column=i, value=v)
        if font: c.font = font
        if fill: c.fill = fill
        if fmts and i - 1 < len(fmts) and fmts[i - 1]:
            c.number_format = fmts[i - 1]


def _write_summary(wb: Workbook, analysis, charts: dict[str, Path]) -> None:
    ws = wb.active
    ws.title = "Summary"
    r = analysis.result

    ws.merge_cells("A1:E1")
    c = ws.cell(row=1, column=1,
                 value=f"FRAUD DETECTION  /  {r.company_name}")
    c.font = H1; c.fill = INK_FILL
    c.alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws.row_dimensions[1].height = 30

    ws.cell(row=2, column=1, value=f"Period: {r.period_label}").font = BOLD
    ws.cell(row=2, column=3, value=f"Currency: {r.base_currency}").font = BOLD
    ws.cell(row=3, column=1,
             value=f"Generated {dt.datetime.now().strftime('%Y-%m-%d %H:%M')}").font = THIN

    rows = [
        ("Transactions in ledger", r.total_transactions, INT_FMT),
        ("Total flagged",           r.total_flagged,     INT_FMT),
        ("High severity",           r.severity_counts.get("high", 0),   INT_FMT),
        ("Medium severity",         r.severity_counts.get("medium", 0), INT_FMT),
        ("Low severity",            r.severity_counts.get("low", 0),    INT_FMT),
    ]
    for i, (k, v, fmt) in enumerate(rows, start=5):
        ws.cell(row=i, column=1, value=k).font = BOLD
        c = ws.cell(row=i, column=2, value=v); c.font = THIN
        if fmt: c.number_format = fmt

    row = 12
    for key, label in (("severity", "Severity breakdown"),
                        ("rules", "Rule hit count"),
                        ("top", "Top flagged transactions")):
        path = charts.get(key)
        if path and path.exists():
            ws.cell(row=row, column=1, value=label).font = BOLD
            row += 1
            try:
                img = XLImage(BytesIO(path.read_bytes()))
                img.width = 640; img.height = 290
                ws.add_image(img, f"A{row}")
                row += 17
            except Exception as e:
                log.warning("embed failed: %s", e); row += 2
    _autosize(ws, 5)


def _write_flagged(wb: Workbook, analysis) -> None:
    ws = wb.create_sheet("Flagged transactions")
    headers = ["TX ID", "Date / time", "Amount", "Currency",
                "Counterparty", "Description",
                "Severity", "Score", "Rules", "Reasons"]
    _set_row(ws, 1, headers, font=SMALL, fill=INK_FILL)
    for i, fl in enumerate(analysis.result.flagged, start=2):
        t = fl.transaction
        rules = "; ".join(x.rule_id for x in fl.flags)
        reasons = "; ".join(x.reason for x in fl.flags)
        _set_row(ws, i,
                  [t.transaction_id, t.date_time, t.amount, t.currency,
                   t.counterparty, t.description,
                   fl.aggregate_severity, fl.score, rules, reasons],
                  font=THIN,
                  fmts=[None, None, GBP_FMT, None, None, None,
                          None, INT_FMT, None, None])
        ws.cell(row=i, column=7).fill = _sev_fill(fl.aggregate_severity)
    _autosize(ws, len(headers))


def _write_rules(wb: Workbook, analysis) -> None:
    ws = wb.create_sheet("Rule hits")
    headers = ["Rule ID", "Hits"]
    _set_row(ws, 1, headers, font=SMALL, fill=INK_FILL)
    items = sorted(analysis.result.rule_counts.items(),
                    key=lambda x: x[1], reverse=True)
    for i, (k, v) in enumerate(items, start=2):
        _set_row(ws, i, [k, v], font=THIN, fmts=[None, INT_FMT])
    _autosize(ws, len(headers))


def _write_notes(wb: Workbook, analysis) -> None:
    ws = wb.create_sheet("Investigation notes")
    inv = analysis.investigation
    if not inv:
        ws.cell(row=1, column=1, value="No notes drafted.").font = THIN
        return
    ws.merge_cells("A1:E1")
    c = ws.cell(row=1, column=1, value="INVESTIGATION NOTES")
    c.font = H1; c.fill = INK_FILL
    c.alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws.row_dimensions[1].height = 28

    ws.merge_cells("A3:E3")
    s = ws.cell(row=3, column=1, value=inv.summary or "")
    s.font = BOLD; s.alignment = Alignment(wrap_text=True, vertical="top")
    ws.row_dimensions[3].height = 36

    headers = ["TX ID", "What to investigate", "Controls implicated",
                "Next evidence", "Confidence"]
    _set_row(ws, 5, headers, font=SMALL, fill=INK_FILL)
    for i, n in enumerate(inv.notes, start=6):
        ne = " | ".join(n.get("next_evidence") or [])
        _set_row(ws, i,
                  [n.get("transaction_id"), n.get("what_to_investigate"),
                   n.get("controls_implicated"), ne,
                   n.get("confidence_level")],
                  font=THIN)
        for col in range(2, 6):
            ws.cell(row=i, column=col).alignment = Alignment(wrap_text=True)
        ws.row_dimensions[i].height = 56
    _autosize(ws, len(headers))


def _write_inputs(wb: Workbook, analysis) -> None:
    ws = wb.create_sheet("Inputs")
    _set_row(ws, 1, ["Key", "Value"], font=SMALL, fill=INK_FILL)
    d = analysis.inputs.to_dict()
    row = 2
    for k, v in d.items():
        if isinstance(v, (list, dict)):
            v = f"<{type(v).__name__} of {len(v)} items>"
        _set_row(ws, row, [k, v], font=THIN); row += 1
    _autosize(ws, 2)


def write_workbook(analysis, out_dir: Path,
                   charts: dict[str, Path] | None = None) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    slug = _slug(analysis.result.company_name)
    period_slug = _slug(analysis.result.period_label)
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M")
    out = out_dir / f"fraud_{slug}_{period_slug}_{stamp}.xlsx"
    wb = Workbook()
    _write_summary(wb, analysis, charts or {})
    _write_flagged(wb, analysis)
    _write_rules(wb, analysis)
    _write_notes(wb, analysis)
    _write_inputs(wb, analysis)
    wb.save(out)
    return out
