"""Day 23. Forensic-console palette. Dark background, red/amber/green
flag colours."""
from __future__ import annotations

import logging
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

log = logging.getLogger(__name__)

PAPER  = "#0E0F12"
INK    = "#E8E9EE"
RED    = "#E54B4B"
AMBER  = "#E0A235"
GREEN  = "#3FB984"
PURPLE = "#9F6BD0"
GREY   = "#5A5F6A"
GREY_L = "#1F2128"

plt.rcParams.update({
    "font.family": ["Inter", "Helvetica Neue", "Arial", "DejaVu Sans"],
    "font.size": 10,
    "axes.edgecolor": INK,
    "axes.labelcolor": INK,
    "axes.titlesize": 11,
    "xtick.color": INK,
    "ytick.color": INK,
    "grid.color": GREY_L,
    "grid.linewidth": 0.6,
    "axes.spines.top": False,
    "axes.spines.right": False,
    "figure.facecolor": PAPER,
    "axes.facecolor": PAPER,
    "text.color": INK,
})


def _save(fig, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=160, bbox_inches="tight", facecolor=PAPER)
    plt.close(fig)
    return path


def _sev_color(sev: str) -> str:
    return {"high": RED, "medium": AMBER, "low": GREEN}.get(sev, GREY)


def render_severity_breakdown(result, out_path: Path) -> Path:
    """Donut chart of high / medium / low severity flagged transactions."""
    fig, ax = plt.subplots(figsize=(7.0, 4.0))
    counts = [
        result.severity_counts.get("high", 0),
        result.severity_counts.get("medium", 0),
        result.severity_counts.get("low", 0),
    ]
    labels = ["HIGH", "MEDIUM", "LOW"]
    colors = [RED, AMBER, GREEN]
    total_flagged = sum(counts)
    if total_flagged == 0:
        counts = [0.001]; labels = ["No flags"]; colors = [GREEN]
    ax.pie(counts, labels=labels, colors=colors,
            startangle=90, wedgeprops={"width": 0.4, "edgecolor": PAPER,
                                         "linewidth": 1.5},
            textprops={"color": INK, "fontsize": 10, "fontweight": "bold"})
    ax.set_title(f"Severity breakdown ({result.total_flagged} / "
                  f"{result.total_transactions} flagged)",
                  loc="left", color=INK)
    centre = ax.text(0, 0, f"{result.total_flagged}",
                       ha="center", va="center",
                       fontsize=28, color=INK, fontweight="bold")
    return _save(fig, out_path)


def render_rule_distribution(result, out_path: Path) -> Path:
    """Bar chart of which rules fired how often."""
    if not result.rule_counts:
        fig, ax = plt.subplots(figsize=(7.0, 3.0))
        ax.text(0.5, 0.5, "No rules fired.", ha="center", va="center",
                color=GREY, transform=ax.transAxes)
        ax.set_xticks([]); ax.set_yticks([])
        return _save(fig, out_path)
    items = sorted(result.rule_counts.items(), key=lambda x: x[1], reverse=True)
    labels = [k for k, _ in items]
    values = [v for _, v in items]
    fig, ax = plt.subplots(figsize=(8.5, 4.0))
    ys = np.arange(len(labels))
    palette = [RED, AMBER, GREEN, PURPLE, GREY] * 3
    ax.barh(ys, values, color=palette[:len(labels)],
            edgecolor=INK, linewidth=0.6)
    ax.set_yticks(ys); ax.set_yticklabels(labels)
    ax.invert_yaxis()
    ax.set_xlabel("Hits", color=INK)
    ax.set_title("Rule hit count", loc="left", color=INK)
    ax.grid(axis="x", linewidth=0.5)
    for y, v in zip(ys, values):
        ax.annotate(f"{v}", (v, y), va="center", color=INK,
                     fontsize=10, fontweight="bold",
                     xytext=(4, 0), textcoords="offset points")
    return _save(fig, out_path)


def render_top_flagged(result, out_path: Path, *, top: int = 10) -> Path:
    """Bar chart of top-N flagged transactions by score."""
    items = result.flagged[:top]
    if not items:
        fig, ax = plt.subplots(figsize=(8.5, 2.5))
        ax.text(0.5, 0.5, "No flagged transactions.",
                ha="center", va="center",
                color=GREY, transform=ax.transAxes)
        ax.set_xticks([]); ax.set_yticks([])
        return _save(fig, out_path)
    labels = [f"{f.transaction.transaction_id}\n{f.transaction.counterparty[:22]}"
              for f in items]
    values = [f.transaction.amount for f in items]
    colors = [_sev_color(f.aggregate_severity) for f in items]
    fig, ax = plt.subplots(figsize=(8.5, 4.6))
    ys = np.arange(len(labels))
    ax.barh(ys, values, color=colors, edgecolor=INK, linewidth=0.6)
    ax.set_yticks(ys); ax.set_yticklabels(labels, fontsize=8)
    ax.invert_yaxis()
    ax.set_xlabel(f"Amount ({result.base_currency})", color=INK)
    ax.set_title(f"Top {len(items)} flagged by score",
                  loc="left", color=INK)
    ax.grid(axis="x", linewidth=0.5)
    for y, v, f in zip(ys, values, items):
        ax.annotate(f"{result.base_currency} {v:,.0f}", (v, y),
                     va="center", color=INK,
                     fontsize=9, fontweight="bold",
                     xytext=(4, 0), textcoords="offset points")
    return _save(fig, out_path)


def render_all(result, out_dir: Path) -> dict[str, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    out: dict[str, Path] = {}
    for name, fn in (("severity", render_severity_breakdown),
                       ("rules", render_rule_distribution),
                       ("top", render_top_flagged)):
        try:
            out[name] = fn(result, out_dir / f"{name}.png")
        except Exception as e:  # noqa: BLE001
            log.warning("%s chart failed: %s", name, e)
    return out
