"""Day 23. Fraud detection engine.

Runs five anomaly rules over the transaction ledger. Every flag
carries a rule_id, a severity, a one-line reason, and the
contributing transaction(s). Multiple rules can fire on the same
transaction; we surface the aggregate flag score.

Rules:
    R1 Round-number: amount % 1000 == 0 AND amount >= round_threshold
    R2 Duplicate amount: same amount + same counterparty within N days
    R3 Off-hours: weekend, or hour >= off_hours_start, or hour < off_hours_end
    R4 Rapid sequential: 3+ payments to same counterparty within window
    R5 First-time counterparty over threshold: first time we see this
       counterparty AND amount >= first_time_min_amount
"""
from __future__ import annotations

import datetime as dt
from collections import defaultdict
from dataclasses import dataclass, field

from fraud_schema import FraudInput, FraudThresholds, FraudTransaction


SEVERITY_BY_RULE = {
    "R1_round": "medium",
    "R2_duplicate": "high",
    "R3_off_hours": "low",
    "R4_rapid_sequential": "high",
    "R5_first_time_large": "high",
}

RULE_LABELS = {
    "R1_round": "Round-number payment",
    "R2_duplicate": "Duplicate amount + counterparty",
    "R3_off_hours": "Off-hours timestamp",
    "R4_rapid_sequential": "Rapid sequential payments",
    "R5_first_time_large": "First-time counterparty, large amount",
}


@dataclass
class TransactionFlag:
    transaction_id: str
    rule_id: str
    rule_label: str
    severity: str               # low / medium / high
    reason: str                 # one-line explanation
    extra: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "transaction_id": self.transaction_id,
            "rule_id": self.rule_id,
            "rule_label": self.rule_label,
            "severity": self.severity,
            "reason": self.reason,
            "extra": self.extra,
        }


@dataclass
class FlaggedTransaction:
    """A transaction with the flags that hit it."""
    transaction: FraudTransaction
    flags: list[TransactionFlag] = field(default_factory=list)
    aggregate_severity: str = "low"
    score: int = 0              # higher = riskier (high=3, medium=2, low=1)

    def to_dict(self) -> dict:
        return {
            "transaction": self.transaction.to_dict(),
            "flags": [f.to_dict() for f in self.flags],
            "aggregate_severity": self.aggregate_severity,
            "score": self.score,
        }


@dataclass
class FraudResult:
    company_name: str
    period_label: str
    base_currency: str
    total_transactions: int
    total_flagged: int
    severity_counts: dict        # {high: n, medium: n, low: n}
    rule_counts: dict            # {R1_round: n, ...}
    flagged: list[FlaggedTransaction] = field(default_factory=list)
    thresholds: FraudThresholds = field(default_factory=FraudThresholds)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "company_name": self.company_name,
            "period_label": self.period_label,
            "base_currency": self.base_currency,
            "total_transactions": self.total_transactions,
            "total_flagged": self.total_flagged,
            "severity_counts": self.severity_counts,
            "rule_counts": self.rule_counts,
            "flagged": [f.to_dict() for f in self.flagged],
            "thresholds": self.thresholds.to_dict(),
            "warnings": self.warnings,
        }


def _parse_dt(s: str) -> dt.datetime:
    """Parse an ISO date-time. Tolerates 'T' or ' ' separator."""
    s = (s or "").strip()
    if not s:
        return dt.datetime.min
    s = s.replace(" ", "T")
    try:
        return dt.datetime.fromisoformat(s[:19])
    except ValueError:
        try:
            return dt.datetime.fromisoformat(s[:10] + "T00:00:00")
        except ValueError:
            return dt.datetime.min


def _is_round(amount: float, threshold: float) -> bool:
    if amount < threshold:
        return False
    return (amount % 1000) == 0


def _is_off_hours(when: dt.datetime, th: FraudThresholds) -> bool:
    """Off-hours = weekend, or hour >= off_hours_start (e.g. 22 onwards),
    or hour < off_hours_end (e.g. before 06)."""
    if when.weekday() >= 5:    # 5 = Sat, 6 = Sun
        return True
    h = when.hour
    if h >= th.off_hours_start or h < th.off_hours_end:
        return True
    return False


def detect(inp: FraudInput) -> FraudResult:
    """Run the five rules and aggregate flags per transaction."""
    th = inp.thresholds
    tx = inp.transactions
    warnings: list[str] = []
    flags_by_tx: dict[str, list[TransactionFlag]] = defaultdict(list)

    # Build sorted-by-time index, plus counterparty lookups
    by_counterparty: dict[str, list[FraudTransaction]] = defaultdict(list)
    for t in tx:
        by_counterparty[t.counterparty.lower().strip()].append(t)
    for cp_tx in by_counterparty.values():
        cp_tx.sort(key=lambda t: _parse_dt(t.date_time))

    # First-seen tracking (for R5)
    first_seen_counterparty: dict[str, FraudTransaction] = {}
    for t in sorted(tx, key=lambda x: _parse_dt(x.date_time)):
        cp = t.counterparty.lower().strip()
        if cp not in first_seen_counterparty:
            first_seen_counterparty[cp] = t

    # R1, R3 on each transaction
    for t in tx:
        amt = t.amount
        when = _parse_dt(t.date_time)
        # R1 Round
        if _is_round(amt, th.round_threshold):
            flags_by_tx[t.transaction_id].append(TransactionFlag(
                transaction_id=t.transaction_id, rule_id="R1_round",
                rule_label=RULE_LABELS["R1_round"],
                severity=SEVERITY_BY_RULE["R1_round"],
                reason=(f"Amount {inp.base_currency} {amt:,.2f} is an "
                          f"exact multiple of 1,000 above the "
                          f"{inp.base_currency} {th.round_threshold:,.0f} "
                          "threshold."),
                extra={"amount": amt},
            ))
        # R3 Off-hours
        if _is_off_hours(when, th):
            day = when.strftime("%a")
            hh = f"{when.hour:02d}:{when.minute:02d}"
            flags_by_tx[t.transaction_id].append(TransactionFlag(
                transaction_id=t.transaction_id, rule_id="R3_off_hours",
                rule_label=RULE_LABELS["R3_off_hours"],
                severity=SEVERITY_BY_RULE["R3_off_hours"],
                reason=(f"Posted on {day} at {hh} -- outside business hours."),
                extra={"weekday": when.weekday(), "hour": when.hour},
            ))

    # R2 Duplicates: same amount + same counterparty within window
    dup_window = dt.timedelta(days=th.duplicate_window_days)
    for cp, cp_tx in by_counterparty.items():
        for i, t in enumerate(cp_tx):
            for j in range(i + 1, len(cp_tx)):
                t2 = cp_tx[j]
                d1 = _parse_dt(t.date_time)
                d2 = _parse_dt(t2.date_time)
                if (d2 - d1) > dup_window:
                    break  # sorted, so later ones are even further
                if abs(t.amount - t2.amount) < 0.005:
                    reason = (
                        f"Same amount ({inp.base_currency} {t.amount:,.2f}) "
                        f"to counterparty {t.counterparty} within "
                        f"{th.duplicate_window_days} days "
                        f"(TX {t.transaction_id} and {t2.transaction_id})."
                    )
                    for tx_obj in (t, t2):
                        flags_by_tx[tx_obj.transaction_id].append(
                            TransactionFlag(
                                transaction_id=tx_obj.transaction_id,
                                rule_id="R2_duplicate",
                                rule_label=RULE_LABELS["R2_duplicate"],
                                severity=SEVERITY_BY_RULE["R2_duplicate"],
                                reason=reason,
                                extra={"partner_tx_id": (t2.transaction_id
                                                         if tx_obj is t
                                                         else t.transaction_id)},
                            )
                        )

    # R4 Rapid sequential: 3+ within window_hours
    seq_window = dt.timedelta(hours=th.sequential_window_hours)
    for cp, cp_tx in by_counterparty.items():
        if len(cp_tx) < th.sequential_min_count:
            continue
        # sliding window
        i = 0
        for j in range(len(cp_tx)):
            while (_parse_dt(cp_tx[j].date_time)
                   - _parse_dt(cp_tx[i].date_time)) > seq_window:
                i += 1
            window_n = j - i + 1
            if window_n >= th.sequential_min_count:
                tx_ids = [cp_tx[k].transaction_id for k in range(i, j + 1)]
                reason = (
                    f"{window_n} payments to {cp_tx[j].counterparty} "
                    f"within {th.sequential_window_hours}h "
                    f"({', '.join(tx_ids)})."
                )
                # Tag only the latest one (j) so we don't double-count
                flags_by_tx[cp_tx[j].transaction_id].append(
                    TransactionFlag(
                        transaction_id=cp_tx[j].transaction_id,
                        rule_id="R4_rapid_sequential",
                        rule_label=RULE_LABELS["R4_rapid_sequential"],
                        severity=SEVERITY_BY_RULE["R4_rapid_sequential"],
                        reason=reason,
                        extra={"window_count": window_n, "tx_ids": tx_ids},
                    )
                )
                # Slide one forward so we don't redundantly flag every j
                i = j

    # R5 First-time counterparty with large amount
    for cp, first_tx in first_seen_counterparty.items():
        if first_tx.amount >= th.first_time_min_amount:
            flags_by_tx[first_tx.transaction_id].append(TransactionFlag(
                transaction_id=first_tx.transaction_id,
                rule_id="R5_first_time_large",
                rule_label=RULE_LABELS["R5_first_time_large"],
                severity=SEVERITY_BY_RULE["R5_first_time_large"],
                reason=(
                    f"First payment to {first_tx.counterparty}; amount "
                    f"{inp.base_currency} {first_tx.amount:,.2f} above the "
                    f"{inp.base_currency} {th.first_time_min_amount:,.0f} "
                    "first-time threshold."),
                extra={"counterparty": first_tx.counterparty},
            ))

    # Aggregate per transaction
    flagged_list: list[FlaggedTransaction] = []
    severity_score = {"high": 3, "medium": 2, "low": 1}
    severity_counts = {"high": 0, "medium": 0, "low": 0}
    rule_counts: dict[str, int] = defaultdict(int)
    for t in tx:
        flags = flags_by_tx.get(t.transaction_id) or []
        if not flags:
            continue
        # Aggregate severity = highest seen on this tx
        agg = max(flags, key=lambda f: severity_score[f.severity]).severity
        score = sum(severity_score[f.severity] for f in flags)
        flagged_list.append(FlaggedTransaction(
            transaction=t, flags=flags, aggregate_severity=agg, score=score,
        ))
        severity_counts[agg] += 1
        for f in flags:
            rule_counts[f.rule_id] += 1

    # Sort flagged by score descending so the worst is at the top
    flagged_list.sort(key=lambda x: x.score, reverse=True)

    if not tx:
        warnings.append("Empty transaction ledger.")
    elif not flagged_list:
        warnings.append("No anomalies detected by any rule.")

    return FraudResult(
        company_name=inp.company_name,
        period_label=inp.period_label,
        base_currency=inp.base_currency,
        total_transactions=len(tx),
        total_flagged=len(flagged_list),
        severity_counts=severity_counts,
        rule_counts=dict(rule_counts),
        flagged=flagged_list,
        thresholds=th,
        warnings=warnings,
    )
