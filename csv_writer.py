"""Day 23. CSV writers."""
from __future__ import annotations

import csv
from pathlib import Path

_DANGEROUS = ("=", "+", "-", "@", "\t", "\r")


def _safe(s: str) -> str:
    if not s:
        return s
    if s[0] in _DANGEROUS:
        return "'" + s
    return s


def write_flagged_csv(result, out_path: Path) -> Path:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["transaction_id", "date_time", "amount", "currency",
                     "counterparty", "description",
                     "aggregate_severity", "score",
                     "rules", "reasons"])
        for fl in result.flagged:
            t = fl.transaction
            rules = "; ".join(x.rule_id for x in fl.flags)
            reasons = "; ".join(x.reason for x in fl.flags)
            w.writerow([_safe(t.transaction_id), _safe(t.date_time),
                          f"{t.amount:.2f}", _safe(t.currency),
                          _safe(t.counterparty), _safe(t.description),
                          _safe(fl.aggregate_severity), fl.score,
                          _safe(rules), _safe(reasons)])
    return out_path


def write_notes_csv(investigation, out_path: Path) -> Path:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["transaction_id", "what_to_investigate",
                     "controls_implicated", "next_evidence",
                     "confidence_level"])
        if not investigation:
            return out_path
        for n in investigation.notes:
            ne = " | ".join(n.get("next_evidence") or [])
            w.writerow([_safe(str(n.get("transaction_id") or "")),
                          _safe(str(n.get("what_to_investigate") or "")),
                          _safe(str(n.get("controls_implicated") or "")),
                          _safe(ne),
                          _safe(str(n.get("confidence_level") or ""))])
    return out_path


def write_rules_csv(result, out_path: Path) -> Path:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["rule_id", "hit_count"])
        for rule_id, n in sorted(result.rule_counts.items(),
                                    key=lambda x: x[1], reverse=True):
            w.writerow([_safe(rule_id), n])
    return out_path
