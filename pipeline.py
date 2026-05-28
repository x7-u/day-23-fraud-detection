"""Day 23. Fraud detection pipeline."""
from __future__ import annotations

import hashlib
import json
import logging
import time
from dataclasses import dataclass, field
from typing import Any

from fraud_ai import FraudInvestigation, investigate as draft_investigation
from fraud_engine import FraudResult, detect
from fraud_schema import FraudInput, parse_inputs

log = logging.getLogger(__name__)


@dataclass
class AnalysisResult:
    run_id: str
    inputs: FraudInput
    result: FraudResult
    investigation: FraudInvestigation | None = None
    elapsed_ms: int = 0
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "run_id": self.run_id,
            "inputs": self.inputs.to_dict(),
            "result": self.result.to_dict(),
            "investigation": self.investigation.to_dict() if self.investigation else None,
            "elapsed_ms": self.elapsed_ms,
            "warnings": self.warnings,
        }


def _deterministic_run_id(inp: FraudInput) -> str:
    d = inp.to_dict()
    d.pop("notes", None)
    blob = json.dumps(d, sort_keys=True, default=str).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()[:12]


def analyse(raw: dict[str, Any] | FraudInput, *,
            skip_ai: bool = False,
            api_key: str | None = None,
            model: str | None = None,
            run_id: str | None = None) -> AnalysisResult:
    t0 = time.monotonic()
    inp = raw if isinstance(raw, FraudInput) else parse_inputs(raw)
    rid = run_id or _deterministic_run_id(inp)
    res = detect(inp)

    inv: FraudInvestigation | None = None
    if skip_ai:
        from fraud_ai import fallback_investigation
        inv = fallback_investigation(res)
    else:
        inv = draft_investigation(res, api_key=api_key, model=model)

    elapsed = int((time.monotonic() - t0) * 1000)
    warnings = list(res.warnings)
    if inv and inv.warnings:
        warnings.extend(inv.warnings)
    return AnalysisResult(
        run_id=rid, inputs=inp, result=res, investigation=inv,
        elapsed_ms=elapsed, warnings=warnings,
    )
