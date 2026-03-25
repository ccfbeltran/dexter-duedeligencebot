"""
stock_loader.py — Load and normalize stock data from ticker_scores.json + insights.json.

This module is the single entry point for loading stock data in both
the test notebook (Deep_DD_Test.ipynb) and the production notebook
(Deep_DD_Report.ipynb). It ensures consistent data shape across both.

Data sources:
    ticker_scores.json  — Ranked stock list from the YouTube Signal Bot
                           (exported by Stock_Due_Diligence_bot)
    insights.json       — Per-ticker, per-date claim-level data
                           (optional but needed for full analytics)

Output: List of enriched stock dicts containing:
    - Core identity (ticker, company, label)
    - Scoring metrics (rank_score, quality, freshness, consensus)
    - Mention counts & percentages
    - Daily sentiment timeline (for bar chart in PDF)
    - Theme breakdown by sentiment (for theme table in PDF)
    - Contested themes (themes with both bull + bear claims)
    - Representative quotes (top-confidence claims with attribution)
    - Full insight lists for insight cards
"""

import json
from pathlib import Path
from collections import defaultdict


def load_stocks(ticker_scores_path, insights_path=None, top_n=30):
    """
    Load stock data from ticker_scores.json and optionally enrich with insights.json.

    Args:
        ticker_scores_path: Path to ticker_scores.json (required).
                            Must contain {"rankings": [...]} with ranked stock objects.
        insights_path:      Path to insights.json (optional).
                            Contains {ticker: {date: [insight, ...]}} for deep analytics.
        top_n:              Maximum number of stocks to return (default: 30).

    Returns:
        List[dict]: Enriched stock dicts ready for the PDF/JSON report pipeline.
                    Each dict has ~25 keys covering identity, scores, insights,
                    sentiment timeline, theme breakdown, and contested themes.
    """
    # ── Load primary ranking data ───────────────────────────
    raw = json.loads(Path(ticker_scores_path).read_text(encoding="utf-8"))
    rankings = raw["rankings"]

    # ── Optionally load full insights for deep analytics ────
    # insights.json is keyed by ticker -> date -> list of claim objects
    all_insights = {}
    if insights_path and Path(insights_path).exists():
        all_insights = json.loads(Path(insights_path).read_text(encoding="utf-8"))

    stock_list = []
    for r in rankings[:top_n]:
        ticker = r["ticker"]
        ticker_insights = all_insights.get(ticker, {})

        # ── Flatten all insights into a single list ─────────
        # Also collect unique creator names across all dates
        all_creators = set()
        all_insight_list = []
        for date_key, date_insights in sorted(ticker_insights.items()):
            for ins in date_insights:
                all_creators.add(ins.get("creator", ""))
                # Ensure each insight has a date field for later use
                ins.setdefault("date", date_key)
                all_insight_list.append(ins)

        # ── Build daily sentiment timeline ──────────────────
        # Used by pdf_report.sentiment_timeline() to draw the bar chart.
        # Format: {date_str: {"bullish": N, "bearish": N, "neutral": N}}
        daily_sentiment = {}
        for date_key in sorted(ticker_insights.keys()):
            counts = {"bullish": 0, "bearish": 0, "neutral": 0}
            for ins in ticker_insights[date_key]:
                s = ins.get("sentiment", "neutral")
                counts[s] = counts.get(s, 0) + 1
            daily_sentiment[date_key] = counts

        # ── Build theme breakdown by sentiment ──────────────
        # Used by pdf_report.theme_table() to show the theme x sentiment matrix.
        # Format: {theme: {"bullish": N, "bearish": N, "neutral": N, "total": N}}
        theme_breakdown = defaultdict(lambda: {"bullish": 0, "bearish": 0, "neutral": 0, "total": 0})
        for ins in all_insight_list:
            theme = ins.get("theme", "other")
            sentiment = ins.get("sentiment", "neutral")
            theme_breakdown[theme][sentiment] += 1
            theme_breakdown[theme]["total"] += 1

        # Fallback: build simple theme counts from top insights
        # (used when insights.json is absent — e.g., in minimal test data)
        themes_from_top = {}
        for ins in r.get("top_bullish_insights", []) + r.get("top_bearish_insights", []):
            t = ins.get("theme", "other")
            themes_from_top[t] = themes_from_top.get(t, 0) + 1

        # ── Identify contested themes ───────────────────────
        # A theme is "contested" when BOTH bullish AND bearish claims exist.
        # Contested themes get orange highlighting in the PDF insight cards.
        contested_themes = set()
        for theme, counts in theme_breakdown.items():
            if counts["bullish"] > 0 and counts["bearish"] > 0:
                contested_themes.add(theme)

        # ── Build representative quotes ─────────────────────
        # Top 5 highest-confidence claims with full attribution.
        # Displayed in the "KEY QUOTES FROM CREATORS" section of the PDF.
        sorted_insights = sorted(all_insight_list, key=lambda x: -x.get("confidence", 0))
        representative_quotes = []
        seen_statements = set()
        for ins in sorted_insights[:5]:
            stmt = ins.get("statement", "")[:200]
            if stmt and stmt not in seen_statements:
                seen_statements.add(stmt)
                representative_quotes.append({
                    "statement": ins.get("statement", ""),
                    "source_snippet": ins.get("source_snippet", ""),
                    "sentiment": ins.get("sentiment", "neutral"),
                    "creator": ins.get("creator", "Unknown"),
                    "confidence": ins.get("confidence", 0),
                    "date": ins.get("date", ""),
                    "source": ins.get("source", ""),
                })

        # ── Days active (how many distinct dates have claims) ─
        days_active = len(ticker_insights)

        # ── Assemble the final stock dict ───────────────────
        stock = {
            # --- Core identity ---
            "ticker":          ticker,
            "company":         r.get("primary_company", ticker),
            "label":           r.get("label", "mixed"),     # bullish / bearish / mixed

            # --- Scoring (from Stock DD Bot ranking algorithm) ---
            "rank_score":      r.get("rank_score", 0),      # Composite rank score
            "net_signal":      r.get("net_signal", 0),       # Bull - Bear signal strength
            "quality_score":   r.get("quality_score", 0),    # Signal quality (0-1)
            "freshness_score": r.get("freshness_score", 0),  # Recency weight (0-1)
            "consensus_score": r.get("consensus_score", 0),  # Creator agreement (0-1)
            "creator_diversity": r.get("creator_diversity", 0),

            # --- Mention counts ---
            "mentions":        r.get("mentions", 0),
            "unique_creators": r.get("unique_creators", 0),
            "bull_count":      r.get("bullish_mentions", 0),
            "bear_count":      r.get("bearish_mentions", 0),
            "neutral_count":   r.get("neutral_mentions", 0),
            "bull_pct":        round(r.get("bullish_mentions", 0) / max(r.get("mentions", 1), 1) * 100),

            # --- Temporal ---
            "days_active":     days_active or r.get("days_active", 0),

            # --- Creator info ---
            "creators":        sorted(all_creators - {""}) or r.get("creators", []),

            # --- Themes (for tag display — uses theme_breakdown totals) ---
            "themes":          dict(theme_breakdown) if theme_breakdown else themes_from_top,

            # --- Analytics (for charts and tables in PDF) ---
            "daily_sentiment":   daily_sentiment,       # Sentiment timeline chart
            "theme_breakdown":   dict(theme_breakdown), # Theme x sentiment table
            "contested_themes":  sorted(contested_themes),  # Orange-flagged themes

            # --- Full insight lists (for insight cards) ---
            "top_bull_insights": r.get("top_bullish_insights", []),
            "top_bear_insights": r.get("top_bearish_insights", []),

            # --- Representative quotes (for quote blocks) ---
            "representative_quotes": representative_quotes,
        }
        stock_list.append(stock)

    return stock_list
