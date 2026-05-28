"""Day 23. Fraud engine tests."""
from __future__ import annotations

import pytest

from fraud_engine import detect, _is_round, _is_off_hours, _parse_dt
from fraud_schema import FraudInput, FraudThresholds, FraudTransaction


def _tx(**overrides) -> FraudTransaction:
    base = dict(
        transaction_id="TX-1", date_time="2026-03-03T10:00:00",
        amount=2500, currency="GBP", counterparty="AcmeCo",
        description="", account="", posted_by="",
    )
    base.update(overrides)
    return FraudTransaction(**base)


def _inp(transactions, **threshold_overrides):
    th = FraudThresholds(**threshold_overrides)
    return FraudInput(
        company_name="Test Ltd", period_label="2026-03",
        base_currency="GBP", transactions=transactions, thresholds=th,
    )


# Rule R1: round-number
def test_r1_round_fires_on_round_above_threshold():
    res = detect(_inp([_tx(amount=10000)]))
    assert res.total_flagged == 1
    assert res.rule_counts.get("R1_round") == 1


def test_r1_round_does_not_fire_below_threshold():
    res = detect(_inp([_tx(amount=4000)]))
    assert "R1_round" not in res.rule_counts


def test_r1_round_does_not_fire_non_round():
    res = detect(_inp([_tx(amount=8765)]))
    assert "R1_round" not in res.rule_counts


# Rule R2: duplicate
def test_r2_duplicate_fires_within_window():
    tx1 = _tx(transaction_id="TX-1", date_time="2026-03-01T10:00:00",
              amount=1234.56, counterparty="AcmeCo")
    tx2 = _tx(transaction_id="TX-2", date_time="2026-03-03T11:00:00",
              amount=1234.56, counterparty="AcmeCo")
    res = detect(_inp([tx1, tx2]))
    assert res.rule_counts.get("R2_duplicate", 0) >= 2  # both tagged


def test_r2_duplicate_does_not_fire_outside_window():
    tx1 = _tx(transaction_id="TX-1", date_time="2026-03-01T10:00:00",
              amount=1234.56, counterparty="AcmeCo")
    tx2 = _tx(transaction_id="TX-2", date_time="2026-03-15T11:00:00",
              amount=1234.56, counterparty="AcmeCo")
    res = detect(_inp([tx1, tx2], duplicate_window_days=7))
    assert "R2_duplicate" not in res.rule_counts


# Rule R3: off-hours
def test_r3_off_hours_fires_on_weekend():
    res = detect(_inp([_tx(date_time="2026-03-07T10:00:00", amount=1000)]))  # Saturday
    assert res.rule_counts.get("R3_off_hours") == 1


def test_r3_off_hours_fires_late_night():
    res = detect(_inp([_tx(date_time="2026-03-03T23:30:00", amount=1000)]))  # Tuesday 23:30
    assert res.rule_counts.get("R3_off_hours") == 1


def test_r3_off_hours_does_not_fire_business_hours():
    res = detect(_inp([_tx(date_time="2026-03-03T14:00:00", amount=1000)]))  # Tuesday 14:00
    assert "R3_off_hours" not in res.rule_counts


# Rule R4: rapid sequential
def test_r4_rapid_sequential_fires():
    txs = [
        _tx(transaction_id="TX-1", date_time="2026-03-03T09:00:00",
            amount=1000, counterparty="AcmeCo"),
        _tx(transaction_id="TX-2", date_time="2026-03-03T11:00:00",
            amount=1100, counterparty="AcmeCo"),
        _tx(transaction_id="TX-3", date_time="2026-03-03T15:00:00",
            amount=1200, counterparty="AcmeCo"),
    ]
    res = detect(_inp(txs))
    assert res.rule_counts.get("R4_rapid_sequential", 0) >= 1


def test_r4_does_not_fire_with_fewer_payments():
    txs = [
        _tx(transaction_id="TX-1", date_time="2026-03-03T09:00:00",
            amount=1000, counterparty="AcmeCo"),
        _tx(transaction_id="TX-2", date_time="2026-03-03T11:00:00",
            amount=1100, counterparty="AcmeCo"),
    ]
    res = detect(_inp(txs))
    assert "R4_rapid_sequential" not in res.rule_counts


# Rule R5: first-time large counterparty
def test_r5_first_time_large_fires():
    res = detect(_inp([_tx(amount=15000, counterparty="NewCo")]))
    assert res.rule_counts.get("R5_first_time_large") == 1


def test_r5_does_not_fire_small_amount():
    res = detect(_inp([_tx(amount=2500, counterparty="NewCo")]))
    assert "R5_first_time_large" not in res.rule_counts


def test_r5_does_not_fire_on_second_payment_to_same_party():
    txs = [
        _tx(transaction_id="TX-1", date_time="2026-03-01T10:00:00",
            amount=15000, counterparty="NewCo"),
        _tx(transaction_id="TX-2", date_time="2026-03-15T10:00:00",
            amount=20000, counterparty="NewCo"),
    ]
    res = detect(_inp(txs))
    # Only TX-1 should fire R5
    assert res.rule_counts.get("R5_first_time_large") == 1


# Aggregate flag handling
def test_flagged_sorted_by_score_descending():
    txs = [
        _tx(transaction_id="TX-LOW", date_time="2026-03-03T15:00:00", amount=2500),  # no flag
        _tx(transaction_id="TX-MED", date_time="2026-03-03T23:00:00", amount=5000),  # R3 off-hours (low)
        _tx(transaction_id="TX-HI", date_time="2026-03-07T23:00:00", amount=20000, counterparty="NewCo"),
        # R1 (med), R3 (low), R5 (high) all fire
    ]
    res = detect(_inp(txs))
    assert res.flagged[0].transaction.transaction_id == "TX-HI"
    assert res.flagged[0].aggregate_severity == "high"


def test_no_flags_warning():
    """Boring legitimate transaction set."""
    res = detect(_inp([
        _tx(transaction_id="TX-1", date_time="2026-03-04T10:00:00", amount=1234, counterparty="Cust1"),
        _tx(transaction_id="TX-2", date_time="2026-03-05T11:00:00", amount=2345, counterparty="Cust2"),
    ]))
    assert res.total_flagged == 0
    assert any("no anomal" in w.lower() for w in res.warnings)


def test_helper_is_round():
    assert _is_round(5000, 5000) is True
    assert _is_round(10000, 5000) is True
    assert _is_round(12345, 5000) is False
    assert _is_round(2000, 5000) is False  # below threshold


def test_helper_is_off_hours():
    import datetime as dt
    th = FraudThresholds()
    # Saturday
    assert _is_off_hours(dt.datetime(2026, 3, 7, 10, 0), th) is True
    # Late night Tuesday
    assert _is_off_hours(dt.datetime(2026, 3, 3, 23, 0), th) is True
    # Business hours
    assert _is_off_hours(dt.datetime(2026, 3, 3, 14, 0), th) is False


def test_to_dict_round_trip():
    res = detect(_inp([_tx(amount=10000)]))
    d = res.to_dict()
    assert d["total_flagged"] == 1
    assert len(d["flagged"]) == 1
