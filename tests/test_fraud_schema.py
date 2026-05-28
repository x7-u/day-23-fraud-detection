"""Day 23. Fraud schema tests."""
from __future__ import annotations

import pytest

from fraud_schema import FraudInput, FraudInputError, parse_inputs


def _good():
    return {
        "company_name": "Test Ltd", "period_label": "2026-03",
        "base_currency": "GBP",
        "transactions": [
            {"transaction_id": "TX-1", "date_time": "2026-03-01T10:00:00",
              "amount": 1000, "currency": "GBP", "counterparty": "AcmeCo"},
            {"transaction_id": "TX-2", "date_time": "2026-03-05T14:30:00",
              "amount": 2500, "currency": "GBP", "counterparty": "BetaLtd"},
        ],
    }


def test_happy_path():
    inp = parse_inputs(_good())
    assert isinstance(inp, FraudInput)
    assert len(inp.transactions) == 2


def test_empty_transactions_rejected():
    raw = _good(); raw["transactions"] = []
    with pytest.raises(FraudInputError, match="transactions"):
        parse_inputs(raw)


def test_too_many_transactions_rejected():
    raw = _good()
    raw["transactions"] = raw["transactions"] * 3000   # 6000 rows
    with pytest.raises(FraudInputError, match="capped"):
        parse_inputs(raw)


def test_duplicate_transaction_id_rejected():
    raw = _good()
    raw["transactions"].append(dict(raw["transactions"][0]))
    with pytest.raises(FraudInputError, match="duplicate"):
        parse_inputs(raw)


def test_negative_amount_rejected():
    raw = _good(); raw["transactions"][0]["amount"] = -50
    with pytest.raises(FraudInputError, match="amount"):
        parse_inputs(raw)


def test_invalid_currency_rejected():
    raw = _good(); raw["transactions"][0]["currency"] = "DOLLAR"
    with pytest.raises(FraudInputError, match="currency"):
        parse_inputs(raw)


def test_invalid_date_time_rejected():
    raw = _good(); raw["transactions"][0]["date_time"] = "yesterday"
    with pytest.raises(FraudInputError, match="date_time"):
        parse_inputs(raw)


def test_thresholds_bounds():
    raw = _good(); raw["thresholds"] = {"off_hours_start": 25}
    with pytest.raises(FraudInputError, match="off_hours_start"):
        parse_inputs(raw)


def test_currency_uppercased():
    raw = _good(); raw["transactions"][0]["currency"] = "gbp"
    inp = parse_inputs(raw)
    assert inp.transactions[0].currency == "GBP"
