"""Day 23. Fraud-detection inputs.

A ledger of transactions plus optional rule thresholds. Each
transaction:
    transaction_id, date_time (ISO), amount, currency, counterparty,
    description, account, posted_by

The engine runs five anomaly rules:
    1. Round-number flag: amount is exactly divisible by 1000 / 5000
    2. Duplicate amount: same amount + same counterparty within N days
    3. Off-hours timestamp: weekend, or before 06:00 / after 22:00
    4. Rapid sequential payments: 3+ payments to same counterparty
       within a short window
    5. Unusual counterparty: first time seen in the ledger, with a
       large amount on the first transaction
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field


class FraudInputError(ValueError):
    pass


@dataclass
class FraudTransaction:
    transaction_id: str
    date_time: str               # ISO YYYY-MM-DDTHH:MM:SS
    amount: float
    currency: str
    counterparty: str
    description: str = ""
    account: str = ""
    posted_by: str = ""

    def to_dict(self) -> dict:
        return {
            "transaction_id": self.transaction_id,
            "date_time": self.date_time,
            "amount": self.amount,
            "currency": self.currency,
            "counterparty": self.counterparty,
            "description": self.description,
            "account": self.account,
            "posted_by": self.posted_by,
        }


@dataclass
class FraudThresholds:
    round_threshold: float = 5000.0           # only flag round above this
    duplicate_window_days: int = 7
    sequential_min_count: int = 3
    sequential_window_hours: int = 24
    first_time_min_amount: float = 10_000.0
    off_hours_start: int = 22                 # 22:00 onwards = off-hours
    off_hours_end: int = 6                    # before 06:00 = off-hours

    def to_dict(self) -> dict:
        return {
            "round_threshold": self.round_threshold,
            "duplicate_window_days": self.duplicate_window_days,
            "sequential_min_count": self.sequential_min_count,
            "sequential_window_hours": self.sequential_window_hours,
            "first_time_min_amount": self.first_time_min_amount,
            "off_hours_start": self.off_hours_start,
            "off_hours_end": self.off_hours_end,
        }


@dataclass
class FraudInput:
    company_name: str = "Untitled Company Ltd"
    period_label: str = "2026-03"
    base_currency: str = "GBP"
    transactions: list[FraudTransaction] = field(default_factory=list)
    thresholds: FraudThresholds = field(default_factory=FraudThresholds)
    notes: str = ""

    def to_dict(self) -> dict:
        return {
            "company_name": self.company_name,
            "period_label": self.period_label,
            "base_currency": self.base_currency,
            "transactions": [t.to_dict() for t in self.transactions],
            "thresholds": self.thresholds.to_dict(),
            "notes": self.notes,
        }


def _f(d: dict, key: str, default: float = 0.0) -> float:
    v = d.get(key, default)
    if v is None or v == "":
        return float(default)
    try:
        return float(v)
    except (TypeError, ValueError) as e:
        raise FraudInputError(f"{key} not a number: {v!r}") from e


def _i(d: dict, key: str, default: int = 0) -> int:
    v = d.get(key, default)
    if v is None or v == "":
        return int(default)
    try:
        return int(v)
    except (TypeError, ValueError) as e:
        raise FraudInputError(f"{key} not an integer: {v!r}") from e


def _validate_datetime(raw: str, name: str) -> str:
    s = str(raw or "").strip()
    if not s:
        raise FraudInputError(f"{name} is required (ISO date-time)")
    # Allow either YYYY-MM-DD or YYYY-MM-DDTHH:MM:SS
    try:
        if "T" in s or " " in s:
            sep = "T" if "T" in s else " "
            date_part, time_part = s.split(sep, 1)
            dt.date.fromisoformat(date_part[:10])
            # crude time validation
            h, m, *rest = time_part.split(":")
            int(h); int(m)
            return f"{date_part[:10]}T{int(h):02d}:{int(m):02d}:00"
        else:
            dt.date.fromisoformat(s[:10])
            return f"{s[:10]}T00:00:00"
    except (ValueError, IndexError) as e:
        raise FraudInputError(
            f"{name} {s!r} is not a valid ISO date-time") from e


def parse_inputs(d: dict) -> FraudInput:
    if not isinstance(d, dict):
        raise FraudInputError(f"expected dict, got {type(d).__name__}")

    base = str(d.get("base_currency", "GBP")).upper().strip()
    if base not in {"GBP", "USD", "EUR"}:
        raise FraudInputError(
            f"base_currency must be GBP / USD / EUR; got {base!r}")

    tx_raw = d.get("transactions") or []
    if not isinstance(tx_raw, list) or not tx_raw:
        raise FraudInputError("transactions must be a non-empty list")
    if len(tx_raw) > 5000:
        raise FraudInputError(
            f"transactions capped at 5000 (got {len(tx_raw)})")

    transactions: list[FraudTransaction] = []
    seen_ids: set[str] = set()
    for i, t in enumerate(tx_raw, start=1):
        if not isinstance(t, dict):
            raise FraudInputError(f"transactions[{i}] must be a dict")
        tx_id = str(t.get("transaction_id") or f"TX-{i:05d}").strip()[:40]
        if tx_id in seen_ids:
            raise FraudInputError(
                f"transactions[{i}] duplicate transaction_id {tx_id!r}")
        seen_ids.add(tx_id)
        date_time = _validate_datetime(t.get("date_time") or "",
                                         f"transactions[{i}].date_time")
        amount = _f(t, "amount")
        if amount <= 0:
            raise FraudInputError(
                f"transactions[{i}].amount must be > 0; got {amount}")
        ccy = str(t.get("currency") or base).upper().strip()
        if len(ccy) != 3:
            raise FraudInputError(
                f"transactions[{i}].currency must be 3-letter ISO; got {ccy!r}")
        counterparty = str(t.get("counterparty") or "").strip()[:120]
        description = str(t.get("description") or "").strip()[:200]
        account = str(t.get("account") or "").strip()[:60]
        posted_by = str(t.get("posted_by") or "").strip()[:60]
        transactions.append(FraudTransaction(
            transaction_id=tx_id, date_time=date_time, amount=amount,
            currency=ccy, counterparty=counterparty,
            description=description, account=account, posted_by=posted_by,
        ))

    # Thresholds
    th_raw = d.get("thresholds") or {}
    if not isinstance(th_raw, dict):
        raise FraudInputError("thresholds must be a dict if supplied")
    thresholds = FraudThresholds(
        round_threshold=_f(th_raw, "round_threshold", 5000.0),
        duplicate_window_days=_i(th_raw, "duplicate_window_days", 7),
        sequential_min_count=_i(th_raw, "sequential_min_count", 3),
        sequential_window_hours=_i(th_raw, "sequential_window_hours", 24),
        first_time_min_amount=_f(th_raw, "first_time_min_amount", 10_000.0),
        off_hours_start=_i(th_raw, "off_hours_start", 22),
        off_hours_end=_i(th_raw, "off_hours_end", 6),
    )
    if not (0 <= thresholds.off_hours_start <= 23):
        raise FraudInputError("off_hours_start outside [0, 23]")
    if not (0 <= thresholds.off_hours_end <= 23):
        raise FraudInputError("off_hours_end outside [0, 23]")
    if thresholds.duplicate_window_days < 0:
        raise FraudInputError("duplicate_window_days must be >= 0")

    return FraudInput(
        company_name=str(d.get("company_name") or "Untitled Company Ltd").strip()[:120],
        period_label=str(d.get("period_label") or "2026-03").strip()[:32],
        base_currency=base,
        transactions=transactions,
        thresholds=thresholds,
        notes=str(d.get("notes") or "").strip()[:500],
    )
