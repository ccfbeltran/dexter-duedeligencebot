"""
verdict_extractor.py — Parse Dexter analysis text into structured verdicts.

Dexter's synthesis turn produces a structured DD report with a VERDICT section
at the end. This module extracts the verdict, conviction level, and time horizon
using simple text parsing (no LLM needed — fast and deterministic).

Verdict values:  STRONG BUY | BUY | HOLD | SELL | STRONG SELL
Conviction:      HIGH | MEDIUM | LOW
Time horizon:    SHORT (0-3mo) | MEDIUM (3-12mo) | LONG (1-3yr)

Parsing strategy:
    1. Try to isolate the "VERDICT" section (between VERDICT and VERDICT REASONING)
    2. Fall back to the last 1500 characters if no section found
    3. Check for compound terms first (STRONG BUY before BUY)
    4. Default to HOLD / MEDIUM / MEDIUM if nothing found
"""

from collections import Counter


def extract_verdict(text: str) -> dict:
    """
    Parse a Dexter analysis text and extract the verdict section.

    The function looks for a section starting with "VERDICT" (but not
    "VERDICT REASONING") and extracts the rating from that section.
    If no explicit section is found, it searches the last 1500 characters
    as a fallback.

    Args:
        text: Full Dexter analysis text (typically 2000-5000 characters)

    Returns:
        dict with keys:
            verdict:      STRONG BUY | BUY | HOLD | SELL | STRONG SELL
            conviction:   HIGH | MEDIUM | LOW
            time_horizon: SHORT | MEDIUM | LONG
    """
    v = {"verdict": "HOLD", "conviction": "MEDIUM", "time_horizon": "MEDIUM"}
    upper = text.upper()

    # ── Try to isolate the VERDICT section ──────────────────
    # Skip "VERDICT REASONING" — we only want the actual verdict line
    section, capture = "", False
    for line in upper.split("\n"):
        s = line.strip()
        # Start capturing at "VERDICT" but not "VERDICT REASONING"
        if s.startswith("VERDICT") and "REASONING" not in s:
            capture = True
            continue
        if capture:
            # Stop at the next major section
            if s.startswith(("VERDICT REASONING", "CONCLUSION", "DISCLAIMER")):
                break
            section += s + " "

    # Fall back to last 1500 chars if no explicit section found
    search = section if section else upper[-1500:]

    # ── Extract verdict (compound terms first!) ─────────────
    if "STRONG BUY" in search:
        v["verdict"] = "STRONG BUY"
    elif "STRONG SELL" in search:
        v["verdict"] = "STRONG SELL"
    elif "BUY" in search:
        v["verdict"] = "BUY"
    elif "SELL" in search:
        v["verdict"] = "SELL"
    # else: defaults to "HOLD"

    # ── Extract conviction level ────────────────────────────
    if "HIGH" in search and "CONVICTION" in search:
        v["conviction"] = "HIGH"
    elif "LOW" in search and "CONVICTION" in search:
        v["conviction"] = "LOW"
    # else: defaults to "MEDIUM"

    # ── Extract time horizon ────────────────────────────────
    if "SHORT" in search and "HORIZON" in search:
        v["time_horizon"] = "SHORT"
    elif "LONG" in search and "HORIZON" in search:
        v["time_horizon"] = "LONG"
    # else: defaults to "MEDIUM"

    return v


def build_verdicts(stock_list, results):
    """
    Build verdicts and analyses dicts for all stocks.

    Iterates through each stock, extracts the analysis text from the
    Dexter results, parses the verdict, and counts the distribution
    of verdicts and conviction levels.

    Args:
        stock_list: List of stock dicts from stock_loader.load_stocks()
        results:    Dict of ticker -> Dexter result dicts
                    Each result has 'answer' (analysis text) and 'tool_calls'

    Returns:
        tuple of:
            analyses:          dict of ticker -> analysis text string
            verdicts:          dict of ticker -> verdict dict (verdict, conviction, etc.)
            verdict_counts:    Counter of verdict values (e.g., {"BUY": 5, "HOLD": 3})
            conviction_counts: Counter of conviction levels (e.g., {"HIGH": 4, "MEDIUM": 6})
    """
    analyses = {}
    verdicts = {}

    for stock in stock_list:
        t = stock["ticker"]
        r = results.get(t, {})

        # Get the analysis text (Dexter's Turn 2 output)
        analyses[t] = r.get("answer", "Analysis not available.")

        # Parse the verdict from the analysis text
        v = extract_verdict(analyses[t])
        v["ticker"] = t
        v["company"] = stock["company"]
        v["tools_used"] = r.get("total_tools", len(r.get("tool_calls", [])))
        verdicts[t] = v

    # Count distributions for the cover page dashboard
    verdict_counts = Counter(v["verdict"] for v in verdicts.values())
    conviction_counts = Counter(v["conviction"] for v in verdicts.values())

    return analyses, verdicts, verdict_counts, conviction_counts
