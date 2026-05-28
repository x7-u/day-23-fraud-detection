"""Day 23. Fraud detection server. Port 1023."""
from __future__ import annotations

import argparse
import json
import logging
import logging.handlers
import os
import re
import secrets
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from chart import render_all
from cost_log import CostLog
from csv_writer import write_flagged_csv, write_notes_csv, write_rules_csv
from excel_writer import write_workbook
from flask import Flask, abort, jsonify, make_response, render_template, request, send_file
from fraud_schema import FraudInputError
from pipeline import analyse
from run_cache import RunCache
from werkzeug.utils import safe_join, secure_filename

from shared.config import DEEPSEEK_API_KEY

HERE = Path(__file__).resolve().parent
SAMPLE_DIR = HERE / "sample_data"
OUTPUTS = HERE / "outputs"
CHART_OUTPUTS = OUTPUTS / "charts"
LOGS = HERE / "logs"

SAMPLES: dict[str, dict] = {
    "clean":    {"label": "Clean ledger. Realistic AP run with no flags."},
    "ringed":   {"label": "Ledger with round-number weekend payments. Classic skimming pattern."},
    "sequential": {"label": "Multiple rapid payments to same supplier. Possible duplicate-invoice pattern."},
    "phantom":  {"label": "First-time large counterparty + off-hours posting. Phantom-vendor signature."},
}

CSRF_COOKIE_NAME = "csrf_token"
CSRF_HEADER_NAME = "X-CSRF-Token"
MAX_REQUEST_BYTES = 1024 * 1024   # 1 MB for larger ledgers

app = Flask(__name__,
             template_folder=str(HERE / "templates"),
             static_folder=str(HERE / "static"))
app.config["MAX_CONTENT_LENGTH"] = MAX_REQUEST_BYTES

_analyse_lock = threading.Lock()
_cost_log = CostLog(OUTPUTS / "runs.jsonl")
_run_cache = RunCache(OUTPUTS / "runs")

LOGS.mkdir(parents=True, exist_ok=True)
_handler = logging.handlers.RotatingFileHandler(
    LOGS / "server.log", maxBytes=512_000, backupCount=3, encoding="utf-8",
)
_handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
logging.basicConfig(level=logging.INFO, handlers=[_handler, logging.StreamHandler()])
log = logging.getLogger("day23.server")


def _env_key_ok() -> bool:
    return bool(DEEPSEEK_API_KEY) and not DEEPSEEK_API_KEY.startswith("sk-placeholder")


def _ensure_csrf_cookie(resp):
    if not request.cookies.get(CSRF_COOKIE_NAME):
        resp.set_cookie(CSRF_COOKIE_NAME, secrets.token_urlsafe(24),
                         samesite="Strict", httponly=False,
                         secure=False, max_age=24 * 3600)
    return resp


def _csrf_check() -> bool:
    cookie = request.cookies.get(CSRF_COOKIE_NAME, "")
    header = request.headers.get(CSRF_HEADER_NAME, "")
    return bool(cookie) and secrets.compare_digest(cookie, header)


def _samples_for_template():
    return [{"id": sid, "label": meta["label"]} for sid, meta in SAMPLES.items()
            if (SAMPLE_DIR / f"sample_{sid}.json").exists()]


def _scrub_error(exc: Exception) -> str:
    raw = f"{type(exc).__name__}: {exc}".replace("\\", "/")
    raw = re.sub(r"sk-[a-zA-Z0-9_\-]{8,}", "sk-[redacted]", raw)
    raw = re.sub(r"[A-Za-z]:/[^\s]+", "[path]", raw)
    return raw[:300]


def _safe_run_id(rid: str) -> bool:
    return bool(rid) and len(rid) <= 64 and rid.replace("-", "").replace("_", "").isalnum()


@app.route("/")
def index():
    resp = make_response(render_template("index.html",
        env_key_ok=_env_key_ok(), samples=_samples_for_template()))
    return _ensure_csrf_cookie(resp)


@app.route("/api/samples/<sid>")
def api_sample(sid: str):
    sid = (sid or "").strip().lower()
    if sid not in SAMPLES:
        return jsonify(error=f"Unknown sample: {sid}"), 404
    p = SAMPLE_DIR / f"sample_{sid}.json"
    if not p.is_file():
        return jsonify(error="Sample missing"), 404
    return jsonify(json.loads(p.read_text(encoding="utf-8")))


@app.route("/api/analyse", methods=["POST"])
def api_analyse():
    if not _csrf_check():
        return jsonify(error="CSRF token missing or invalid."), 403
    if not _analyse_lock.acquire(blocking=False):
        return jsonify(error="Another analysis is already running."), 429
    try:
        body = request.get_json(silent=True) or {}
        skip_ai = bool(body.get("skip_ai") or False)
        payload = body.get("fraud") or body
        if not isinstance(payload, dict) or not payload:
            return jsonify(error="fraud payload missing"), 400
        try:
            result = analyse(payload, skip_ai=skip_ai)
        except FraudInputError as e:
            return jsonify(error=str(e)), 422
        except Exception as e:
            log.exception("analyse failed")
            return jsonify(error=f"Internal error: {_scrub_error(e)}"), 500

        try:
            render_all(result.result, CHART_OUTPUTS / result.run_id)
        except Exception:
            log.exception("chart render failed")

        out_payload = result.to_dict()
        try:
            _run_cache.save(result.run_id, out_payload)
        except Exception:
            log.exception("run cache save failed")
        try:
            inv = out_payload.get("investigation") or {}
            stats = inv.get("stats") or {}
            _cost_log.append(
                company_name=result.result.company_name,
                period_label=result.result.period_label,
                total_transactions=result.result.total_transactions,
                total_flagged=result.result.total_flagged,
                cost_usd=float(stats.get("cost_usd") or 0),
                model=stats.get("model") or "",
                elapsed_ms=result.elapsed_ms,
                skipped_ai=skip_ai,
            )
        except Exception:
            log.exception("cost log append failed")
        return jsonify(out_payload)
    finally:
        try: _analyse_lock.release()
        except RuntimeError: pass


@app.route("/api/export", methods=["POST"])
def api_export():
    if not _csrf_check():
        return jsonify(error="CSRF token missing or invalid."), 403
    rid = (request.form.get("run_id") or "").strip()
    if not _safe_run_id(rid):
        return jsonify(error="Invalid run id."), 400
    payload = _run_cache.get(rid)
    if payload is None:
        return jsonify(error="Run not cached."), 404

    from fraud_ai import CallStats, FraudInvestigation
    from fraud_engine import FlaggedTransaction, FraudResult, TransactionFlag
    from fraud_schema import FraudInput, FraudThresholds, FraudTransaction
    from pipeline import AnalysisResult

    inp_d = payload.get("inputs") or {}
    res_d = payload.get("result") or {}
    inv_d = payload.get("investigation")

    tx_in = [FraudTransaction(**t) for t in (inp_d.get("transactions") or [])]
    th_in = FraudThresholds(**(inp_d.get("thresholds") or {}))
    inp_obj = FraudInput(
        company_name=inp_d.get("company_name", ""),
        period_label=inp_d.get("period_label", ""),
        base_currency=inp_d.get("base_currency", "GBP"),
        transactions=tx_in,
        thresholds=th_in,
        notes=inp_d.get("notes", ""),
    )

    flagged = []
    for fd in (res_d.get("flagged") or []):
        tx_d = fd.get("transaction") or {}
        ft = FraudTransaction(**tx_d)
        flags = [TransactionFlag(**f) for f in (fd.get("flags") or [])]
        flagged.append(FlaggedTransaction(
            transaction=ft, flags=flags,
            aggregate_severity=fd.get("aggregate_severity", "low"),
            score=fd.get("score", 0),
        ))
    th_out = FraudThresholds(**(res_d.get("thresholds") or {}))
    res_obj = FraudResult(
        company_name=res_d.get("company_name", ""),
        period_label=res_d.get("period_label", ""),
        base_currency=res_d.get("base_currency", "GBP"),
        total_transactions=res_d.get("total_transactions", 0),
        total_flagged=res_d.get("total_flagged", 0),
        severity_counts=res_d.get("severity_counts", {}),
        rule_counts=res_d.get("rule_counts", {}),
        flagged=flagged,
        thresholds=th_out,
        warnings=res_d.get("warnings", []),
    )

    inv_obj = None
    if inv_d:
        inv_obj = FraudInvestigation(
            summary=inv_d.get("summary", ""),
            notes=inv_d.get("notes", []),
            warnings=inv_d.get("warnings", []),
            provider=inv_d.get("provider", "fallback"),
            stats=CallStats(**{k: v for k, v in (inv_d.get("stats") or {}).items()
                                if k in CallStats.__dataclass_fields__}),
        )
    analysis_obj = AnalysisResult(
        run_id=rid, inputs=inp_obj, result=res_obj, investigation=inv_obj,
        elapsed_ms=payload.get("elapsed_ms", 0),
        warnings=payload.get("warnings") or [],
    )

    chart_paths = {}
    for name in ("severity", "rules", "top"):
        p = CHART_OUTPUTS / rid / f"{name}.png"
        if p.is_file():
            chart_paths[name] = p

    try:
        xlsx = write_workbook(analysis_obj, OUTPUTS, charts=chart_paths)
        flagged_csv = write_flagged_csv(res_obj, OUTPUTS / f"flagged_{rid}.csv")
        rules_csv = write_rules_csv(res_obj, OUTPUTS / f"rules_{rid}.csv")
        notes_csv = None
        if inv_obj:
            notes_csv = write_notes_csv(inv_obj, OUTPUTS / f"notes_{rid}.csv")
    except Exception as e:
        log.exception("export failed")
        return jsonify(error=f"Export failed: {_scrub_error(e)}"), 500
    return jsonify(
        xlsx=xlsx.name, flagged_csv=flagged_csv.name,
        rules_csv=rules_csv.name,
        notes_csv=notes_csv.name if notes_csv else None,
    )


@app.route("/api/charts/<run_id>/<name>")
def api_chart(run_id: str, name: str):
    if not _safe_run_id(run_id):
        abort(400)
    if name not in {"severity.png", "rules.png", "top.png"}:
        abort(400)
    safe = safe_join(str(CHART_OUTPUTS), run_id, name)
    if not safe or not Path(safe).is_file():
        abort(404)
    return send_file(safe, mimetype="image/png")


@app.route("/api/download/<filename>")
def api_download(filename: str):
    safe = safe_join(str(OUTPUTS), secure_filename(filename))
    if not safe or not Path(safe).is_file():
        abort(404)
    return send_file(safe, as_attachment=True)


@app.errorhandler(413)
def too_large(_e):
    return jsonify(error=f"Request exceeds {MAX_REQUEST_BYTES // 1024} KB cap."), 413


@app.route("/favicon.ico")
def favicon():
    p = HERE / "static" / "favicon.svg"
    if p.is_file():
        return send_file(p)
    return ("", 204)


def main(argv=None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=int(os.getenv("DAY23_PORT", "1023")))
    p.add_argument("--debug", action="store_true")
    args = p.parse_args(argv)
    log.info("Day 23 fraud detection on http://%s:%s", args.host, args.port)
    app.run(host=args.host, port=args.port, debug=args.debug, use_reloader=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
