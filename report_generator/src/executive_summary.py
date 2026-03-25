"""
executive_summary.py — Generate a CIO-style executive summary via LLM.

Uses DeepSeek (or any OpenAI-compatible API) to produce a concise investment
briefing from the verdict data. The summary covers:
    - Market overview (3 sentences)
    - Top picks (all BUY/STRONG BUY stocks with thesis)
    - Stocks to avoid (all SELL/STRONG SELL)
    - Sector themes and macro context
    - Contrarian opportunities (sentiment vs fundamentals divergence)
    - Portfolio notes (sizing, concentration, timing)

The summary is rendered as Section 1 of the PDF report with colored
section headings and bullet points.

API compatibility:
    Any OpenAI-compatible API works (DeepSeek, OpenAI, Ollama, etc.)
    Just set the base_url and model parameters accordingly.
"""

import os


def generate_executive_summary(
    stock_list,
    verdicts,
    analyses,
    today,
    api_key=None,
    base_url="https://api.deepseek.com/v1",
    model="deepseek-chat",
):
    """
    Generate an executive summary using an LLM.

    Constructs a prompt with per-stock verdict summaries and a short
    preview of each analysis, then asks the LLM to synthesize a
    CIO-style briefing.

    Args:
        stock_list:  List of stock dicts from stock_loader.load_stocks()
        verdicts:    Dict of ticker -> verdict dicts (from build_verdicts)
        analyses:    Dict of ticker -> analysis text (from build_verdicts)
        today:       Date string (YYYY-MM-DD) for the briefing header
        api_key:     LLM API key (falls back to DEEPSEEK_API_KEY env var)
        base_url:    LLM API base URL (default: DeepSeek)
        model:       Model name (default: deepseek-chat)

    Returns:
        str: Executive summary text (typically 800-1500 words).
             Returns an error message if no API key is available.
    """
    # Lazy import — only needed when actually generating the summary
    from openai import OpenAI

    key = api_key or os.environ.get("DEEPSEEK_API_KEY", "")
    if not key:
        return "Executive summary unavailable — no API key configured."

    llm = OpenAI(api_key=key, base_url=base_url)

    # ── Build per-stock summary lines for the prompt ────────
    # Each line: "TICKER (Company): VERDICT | CONVICTION | Bull% | creators"
    # Plus a 300-char preview of the first substantial paragraph
    summary_lines = []
    for stock in stock_list:
        t = stock["ticker"]
        v = verdicts.get(t, {})
        # Extract a short preview from the analysis (skip short preamble lines)
        preview = next(
            (p.strip()[:300] for p in analyses.get(t, "").split("\n\n") if len(p.strip()) > 50),
            "",
        )
        vrd = v.get("verdict", "N/A")
        conv = v.get("conviction", "N/A")
        bp = stock.get("bull_pct", 0)
        cr = stock.get("unique_creators", 0)
        co = stock.get("company", t)
        summary_lines.append(
            f"{t} ({co}): {vrd} | {conv} | Bull {bp}% | {cr} creators\n{preview}"
        )

    all_summaries = "\n\n".join(summary_lines[:30])

    # ── Construct the executive summary prompt ──────────────
    exec_prompt = (
        f"You are a Chief Investment Officer writing a weekly briefing. Date: {today}\n\n"
        f"Due diligence on {len(stock_list)} stocks (SEC filings, financials, DCF, insider trades):\n\n"
        + all_summaries
        + "\n\nWrite:\n"
        "MARKET OVERVIEW (3 sentences)\n"
        "TOP PICKS (Ticker | Verdict | 1-sentence thesis) — list all BUY/STRONG BUY\n"
        "STOCKS TO AVOID (Ticker | 1-sentence warning) — list all SELL/STRONG SELL\n"
        "SECTOR THEMES (dominant sectors, macro)\n"
        "CONTRARIAN OPPORTUNITIES (sentiment vs fundamentals divergence)\n"
        "PORTFOLIO NOTES (sizing, concentration, timing)\n\n"
        "Be specific with numbers. No disclaimers."
    )

    # ── Call the LLM ────────────────────────────────────────
    resp = llm.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": "You are a CIO. Concise, data-driven, actionable."},
            {"role": "user", "content": exec_prompt},
        ],
        temperature=0.3,   # Low temp for factual, consistent output
        max_tokens=2000,   # Enough for 6-section briefing
    )

    return resp.choices[0].message.content.strip()
