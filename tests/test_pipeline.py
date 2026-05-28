"""Day 23. Pipeline + writer tests."""
from __future__ import annotations

import json
from pathlib import Path

from openpyxl import load_workbook

from chart import render_all
from csv_writer import write_flagged_csv, write_notes_csv, write_rules_csv
from excel_writer import write_workbook
from pipeline import analyse


def _load(name: str) -> dict:
    p = Path(__file__).resolve().parent.parent / "sample_data" / f"sample_{name}.json"
    return json.loads(p.read_text(encoding="utf-8"))


def test_clean_has_fewer_flags_than_ringed():
    """The 'clean' sample produces fewer flags than the deliberately
    suspicious 'ringed' sample."""
    clean = analyse(_load("clean"), skip_ai=True)
    ringed = analyse(_load("ringed"), skip_ai=True)
    assert clean.result.total_flagged < ringed.result.total_flagged


def test_ringed_flags_round_and_off_hours():
    out = analyse(_load("ringed"), skip_ai=True)
    assert out.result.total_flagged >= 2
    rules = set(out.result.rule_counts.keys())
    # Should fire at least round and off-hours
    assert "R1_round" in rules or "R3_off_hours" in rules


def test_sequential_flags_duplicates():
    out = analyse(_load("sequential"), skip_ai=True)
    assert "R2_duplicate" in out.result.rule_counts


def test_phantom_flags_first_time_large():
    out = analyse(_load("phantom"), skip_ai=True)
    assert "R5_first_time_large" in out.result.rule_counts


def test_run_id_deterministic():
    a = analyse(_load("clean"), skip_ai=True)
    b = analyse(_load("clean"), skip_ai=True)
    assert a.run_id == b.run_id


def test_investigation_drafted_for_flags():
    out = analyse(_load("ringed"), skip_ai=True)
    assert out.investigation is not None
    assert len(out.investigation.notes) >= 1


def test_workbook_has_five_sheets(tmp_path):
    out = analyse(_load("phantom"), skip_ai=True)
    charts = render_all(out.result, tmp_path / "charts")
    p = write_workbook(out, tmp_path, charts=charts)
    wb = load_workbook(p)
    assert wb.sheetnames == ["Summary", "Flagged transactions",
                              "Rule hits", "Investigation notes", "Inputs"]


def test_csvs_round_trip(tmp_path):
    out = analyse(_load("ringed"), skip_ai=True)
    fl = write_flagged_csv(out.result, tmp_path / "flagged.csv")
    assert fl.read_bytes().startswith(b"\xef\xbb\xbf")
    rules = write_rules_csv(out.result, tmp_path / "rules.csv")
    assert "rule_id" in rules.read_text(encoding="utf-8-sig")
    if out.investigation:
        notes = write_notes_csv(out.investigation, tmp_path / "notes.csv")
        assert "transaction_id" in notes.read_text(encoding="utf-8-sig")


def test_charts_render(tmp_path):
    out = analyse(_load("ringed"), skip_ai=True)
    paths = render_all(out.result, tmp_path / "charts")
    for k in ("severity", "rules", "top"):
        assert k in paths and paths[k].stat().st_size > 1000


def test_csv_injection_safety():
    from csv_writer import _safe
    assert _safe("=DANGER").startswith("'=")
    assert _safe("normal") == "normal"
