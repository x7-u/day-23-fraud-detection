"""Day 23. AI investigation-note writer.

For each flagged transaction (top N by score), DeepSeek V4 writes
the kind of investigation note an internal auditor would dictate:
   - What is unusual about the transaction
   - What controls are usually in place to prevent it
   - What evidence to collect next
   - A confidence rating

The AI never invents data. It takes the rule output and writes
prose. Deterministic fallback covers the offline case.
"""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field

log = logging.getLogger(__name__)


SYSTEM_PROMPT = """You are a senior internal auditor reviewing a list
of flagged transactions and writing the short investigation note that
goes alongside each one. Plain English, factual tone. Cite the rule
that flagged it. No legal language.

For each transaction you are given the date, amount, counterparty,
description, and the rule(s) that fired. You do NOT invent data.

Return STRICT JSON only. Shape:

{
  "summary": "one sentence covering how many transactions need review and what the main theme is",
  "notes": [
    {
      "transaction_id": "string",
      "what_to_investigate": "one or two sentences on what to check",
      "controls_implicated": "the control that should have prevented this if it is genuinely fraudulent",
      "next_evidence": ["string", "string"],
      "confidence_level": "low | medium | high"
    }
  ],
  "warnings": ["string"]
}

The notes list should cover every transaction provided. If more than
20 are supplied, focus on the highest-severity ones.
"""


@dataclass
class CallStats:
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    model: str = ""
    cache_hit_tokens: int = 0
    latency_ms: int = 0


@dataclass
class FraudInvestigation:
    summary: str = ""
    notes: list[dict] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    stats: CallStats = field(default_factory=CallStats)
    provider: str = "fallback"

    def to_dict(self) -> dict:
        return {
            "summary": self.summary,
            "notes": self.notes,
            "warnings": self.warnings,
            "provider": self.provider,
            "stats": {
                "input_tokens": self.stats.input_tokens,
                "output_tokens": self.stats.output_tokens,
                "cost_usd": self.stats.cost_usd,
                "model": self.stats.model,
                "cache_hit_tokens": self.stats.cache_hit_tokens,
                "latency_ms": self.stats.latency_ms,
            },
        }


def _digest(result, max_items: int = 20) -> str:
    """Digest the top-N flagged transactions for the AI."""
    items = result.flagged[:max_items]
    lines = [
        f"Company: {result.company_name}",
        f"Period: {result.period_label}",
        f"Currency: {result.base_currency}",
        f"Transactions in ledger: {result.total_transactions}",
        f"Flagged: {result.total_flagged} "
        f"(high {result.severity_counts.get('high', 0)} / "
        f"medium {result.severity_counts.get('medium', 0)} / "
        f"low {result.severity_counts.get('low', 0)})",
        "",
        "Top flagged transactions:",
    ]
    for f in items:
        t = f.transaction
        rules = "; ".join(fl.rule_label + ": " + fl.reason for fl in f.flags)
        lines.append(
            f"- {t.transaction_id} | {t.date_time} | "
            f"{result.base_currency} {t.amount:,.2f} | "
            f"{t.counterparty} | {t.description} | "
            f"severity={f.aggregate_severity} | RULES: {rules}"
        )
    return "\n".join(lines)


_TRANSACTION_CONTROL_MAP = {
    "R1_round": "amount approval threshold ladder",
    "R2_duplicate": "duplicate-payment detection in the AP system",
    "R3_off_hours": "out-of-hours posting authorisation",
    "R4_rapid_sequential": "vendor-payment frequency limit",
    "R5_first_time_large": "new-vendor onboarding + KYC",
}


def fallback_investigation(result, max_items: int = 20) -> FraudInvestigation:
    items = result.flagged[:max_items]
    notes: list[dict] = []
    for f in items:
        t = f.transaction
        rules = [fl.rule_id for fl in f.flags]
        controls = ", ".join(_TRANSACTION_CONTROL_MAP.get(r, r) for r in rules)
        prim_rule = f.flags[0].rule_id if f.flags else "unknown"
        wt = (f"This {result.base_currency} {t.amount:,.0f} payment to "
              f"{t.counterparty} on {t.date_time} flagged on "
              f"{', '.join(rules)}. Check whether it ties back to a "
              "valid PO and an approved-vendor record, and confirm "
              "the posting user is authorised at that amount.")
        next_evid = [
            "Pull the source invoice and PO from the AP system.",
            f"Confirm the {t.counterparty} record is on the approved-vendor list with a current KYC.",
            "Trace the authorisation trail in the posting log.",
        ]
        notes.append({
            "transaction_id": t.transaction_id,
            "what_to_investigate": wt,
            "controls_implicated": controls,
            "next_evidence": next_evid,
            "confidence_level": (
                "high" if f.aggregate_severity == "high"
                else ("medium" if f.aggregate_severity == "medium"
                       else "low")
            ),
        })
    s_high = result.severity_counts.get("high", 0)
    s_med = result.severity_counts.get("medium", 0)
    summary = (
        f"{result.total_flagged} transactions flagged out of "
        f"{result.total_transactions} ({s_high} high severity, "
        f"{s_med} medium). The dominant rule was "
        f"{max(result.rule_counts, key=result.rule_counts.get, default='n/a')}."
        if result.flagged else
        "No flags raised. The ledger looks clean against the configured rules.")
    return FraudInvestigation(
        summary=summary, notes=notes,
        warnings=["Deterministic fallback. No DEEPSEEK_API_KEY set; "
                   "the live AI would tailor each note to the specific "
                   "facts of the transaction."],
        provider="fallback",
    )


def investigate(result, *, api_key: str | None = None,
                model: str | None = None, max_items: int = 20,
                timeout: float = 30.0) -> FraudInvestigation:
    if not result.flagged:
        return fallback_investigation(result)
    key = api_key or os.getenv("DEEPSEEK_API_KEY", "")
    if not key:
        return fallback_investigation(result, max_items=max_items)
    try:
        import sys
        from pathlib import Path
        root = Path(__file__).resolve().parent
        if str(root) not in sys.path:
            sys.path.insert(0, str(root))
        from shared.deepseek_client import ask_deepseek_json_with_stats
    except ImportError as e:
        log.warning("deepseek client unavailable: %s; falling back.", e)
        out = fallback_investigation(result, max_items=max_items)
        out.warnings.insert(0, f"deepseek client import failed: {e}")
        return out

    user_prompt = (
        f"Flagged-transactions digest:\n\n{_digest(result, max_items)}\n\n"
        "Write the investigation note per the system instructions."
    )

    try:
        data, stats = ask_deepseek_json_with_stats(
            user_prompt, system=SYSTEM_PROMPT, max_tokens=2400,
            model=model, api_key=key, timeout=timeout,
        )
    except Exception as e:  # noqa: BLE001
        log.warning("DeepSeek call failed: %s; falling back.", e)
        out = fallback_investigation(result, max_items=max_items)
        out.warnings.insert(0, f"AI call failed: {e}")
        return out

    call_stats = CallStats(
        input_tokens=getattr(stats, "input_tokens", 0),
        output_tokens=getattr(stats, "output_tokens", 0),
        cost_usd=getattr(stats, "cost_usd", 0.0),
        model=getattr(stats, "model", model or ""),
        cache_hit_tokens=getattr(stats, "cache_hit_tokens", 0),
        latency_ms=getattr(stats, "latency_ms", 0),
    )
    return FraudInvestigation(
        summary=str(data.get("summary") or "").strip(),
        notes=list(data.get("notes") or []),
        warnings=list(data.get("warnings") or []),
        stats=call_stats,
        provider="deepseek",
    )
