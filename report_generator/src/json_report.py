"""
json_report.py — Save structured JSON report data.

Produces a machine-readable JSON file alongside the PDF report.
Useful for:
    - Programmatic consumption by dashboards or alerting systems
    - Archival and diffing between report runs
    - Feeding into downstream analysis pipelines

Output format:
    {
        "generated_at": "2026-03-25T10:30:00",
        "date": "2026-03-25",
        "mode": "production" | "test",
        "executive_summary": "...",
        "verdict_distribution": {"BUY": 5, "HOLD": 3, ...},
        "conviction_distribution": {"HIGH": 4, "MEDIUM": 6},
        "stocks": [
            {
                "rank": 1, "ticker": "NVDA", "company": "NVIDIA",
                "verdict": "STRONG BUY", "conviction": "HIGH",
                "signal": {...}, "analysis": "...", "tools_used": 15
            },
            ...
        ]
    }
"""

import json
from datetime import datetime
from pathlib import Path


def save_json_report(
    stock_list,
    verdicts,
    analyses,
    results,
    executive_summary,
    verdict_counts,
    conviction_counts,
    today,
    output_dir,
    mode="production",
):
    """
    Save a structured JSON report.

    Args:
        stock_list:         List of stock dicts from stock_loader
        verdicts:           Dict of ticker -> verdict dicts
        analyses:           Dict of ticker -> analysis text
        results:            Dict of ticker -> raw Dexter results (with tool_calls, timing)
        executive_summary:  Executive summary text
        verdict_counts:     Counter of verdict values
        conviction_counts:  Counter of conviction levels
        today:              Date string (YYYY-MM-DD)
        output_dir:         Directory to save the JSON file
        mode:               "production" or "test" (affects filename prefix)

    Returns:
        Path: Path to the saved JSON file.
    """
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    # ── Build the report structure ──────────────────────────
    report_data = {
        "generated_at": datetime.now().isoformat(),
        "date": today,
        "mode": mode,
        "executive_summary": executive_summary,
        "verdict_distribution": dict(verdict_counts),
        "conviction_distribution": dict(conviction_counts),
        "stocks": [],
    }

    for i, s in enumerate(stock_list):
        t = s["ticker"]
        v = verdicts.get(t, {})
        r = results.get(t, {})
        report_data["stocks"].append({
            "rank": i + 1,
            "ticker": t,
            "company": s.get("company", t),
            "verdict": v.get("verdict", "N/A"),
            "conviction": v.get("conviction", "N/A"),
            "horizon": v.get("time_horizon", "N/A"),
            "signal": {
                "label": s.get("label", ""),
                "score": s.get("rank_score", 0),
                "bull_pct": s.get("bull_pct", 0),
                "mentions": s.get("mentions", 0),
                "creators": s.get("unique_creators", 0),
            },
            "analysis": analyses.get(t, ""),
            "tools_used": r.get("total_tools", 0),
            "time_ms": r.get("total_time_ms", 0),
        })

    # ── Save to disk ────────────────────────────────────────
    prefix = "Deep_DD_Test" if mode == "test" else "Deep_DD_Report"
    json_path = output_dir / f"{prefix}_{today}.json"
    json_path.write_text(
        json.dumps(report_data, indent=2, ensure_ascii=False, default=str),
        encoding="utf-8",
    )

    return json_path
