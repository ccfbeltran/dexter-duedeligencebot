"""
pdf_report.py — Professional PDF report generator for Deep DD Reports.

Produces a multi-page A4 PDF with:
    - Cover page with KPI dashboard, verdict distribution bar, and pipeline overview
    - Table of Contents with verdict badges per stock
    - Executive Summary (Section 1) with colored section headings
    - Verdict Summary table (Section 2) with color-coded verdicts
    - Individual stock pages (Section 3+) containing:
        * Header bar with ticker, company, and verdict badge
        * Metrics dashboard (conviction, horizon, quality, freshness, consensus)
        * Activity bar (days active, mentions, creators, tools used)
        * Sentiment bar (bull/bear percentage)
        * Theme tags with mention counts
        * Sentiment timeline bar chart (daily bull/bear over 14 days)
        * Theme breakdown table with CONTESTED/BULLISH/BEARISH status
        * YouTube creator insight cards with evidence badges
        * Creator list and representative quotes
        * Full Dexter AI analysis with rich formatting
    - Methodology appendix with data sources and disclaimer

Design system:
    - Slate/navy colour palette (DARK, ACCENT, SUBTLE)
    - Green for bullish, Red for bearish, Orange for contested/hold
    - Indigo for data tags, Blue for market/fundamental badges
    - All text latin-1 safe via safe() method (unicode -> ASCII fallbacks)
    - Auto page breaks with check_page() for content-aware pagination

Dependencies: fpdf2 (pip install fpdf2), textwrap, re
"""

from pathlib import Path
from fpdf import FPDF
import textwrap
import re

# ── Colour palette ──────────────────────────────────────────────
DARK       = (30, 41, 59)
WHITE      = (255, 255, 255)
GREEN      = (22, 163, 74)
GREEN_SOFT = (220, 252, 231)
RED        = (220, 38, 38)
RED_SOFT   = (254, 226, 226)
ORANGE     = (234, 88, 12)
ORANGE_SOFT = (255, 237, 213)
GRAY       = (148, 163, 184)
LIGHT      = (241, 245, 249)
ACCENT     = (15, 23, 42)
SUBTLE     = (100, 116, 139)
DIVIDER    = (226, 232, 240)
INDIGO     = (99, 102, 241)
INDIGO_SOFT = (238, 242, 255)
BLUE       = (37, 99, 235)
BLUE_SOFT  = (219, 234, 254)

VC = {
    "STRONG BUY": GREEN, "BUY": (34, 197, 94),
    "HOLD": ORANGE, "SELL": RED, "STRONG SELL": (185, 28, 28),
}
VC_BG = {
    "STRONG BUY": GREEN_SOFT, "BUY": GREEN_SOFT,
    "HOLD": ORANGE_SOFT, "SELL": RED_SOFT, "STRONG SELL": RED_SOFT,
}

# Map section titles to colors for visual variety
SECTION_COLORS = {
    "MARKET OVERVIEW":          (BLUE, BLUE_SOFT),
    "TOP PICKS":                (GREEN, GREEN_SOFT),
    "STOCKS TO AVOID":          (RED, RED_SOFT),
    "SECTOR THEMES":            (INDIGO, INDIGO_SOFT),
    "CONTRARIAN OPPORTUNITIES": (ORANGE, ORANGE_SOFT),
    "PORTFOLIO NOTES":          (ACCENT, LIGHT),
    "COMPANY OVERVIEW":         (BLUE, BLUE_SOFT),
    "FINANCIAL HEALTH SCORECARD": (INDIGO, INDIGO_SOFT),
    "BULL CASE":                (GREEN, GREEN_SOFT),
    "BEAR CASE":                (RED, RED_SOFT),
    "BEAR CASE / RISKS":        (RED, RED_SOFT),
    "SEC FILING HIGHLIGHTS":    (ACCENT, LIGHT),
    "NEWS & CATALYSTS":         (BLUE, BLUE_SOFT),
    "INSIDER ACTIVITY":         (ORANGE, ORANGE_SOFT),
    "VALUATION":                (INDIGO, INDIGO_SOFT),
    "VERDICT":                  (ACCENT, LIGHT),
    "VERDICT REASONING":        (ACCENT, LIGHT),
}


def strip_md(text):
    """Strip markdown bold markers **text** and *text*."""
    text = re.sub(r'\*\*(.+?)\*\*', r'\1', text)
    text = re.sub(r'\*(.+?)\*', r'\1', text)
    return text


def strip_stars(text):
    """Replace unicode stars with [N/5] text."""
    text = text.replace("★", "#").replace("☆", "-")
    m = re.match(r'^(.+?):\s*([#\-]+)\s*(.*)$', text)
    if m:
        label, stars, rest = m.groups()
        score = stars.count('#')
        return f"{label}: [{score}/5] {rest.lstrip('— -')}"
    return text


class DDReport(FPDF):

    def __init__(self, today, **kwargs):
        super().__init__(**kwargs)
        self._today = today

    def header(self):
        if self.page_no() <= 1:
            return
        self.set_font("Helvetica", "I", 7)
        self.set_text_color(*SUBTLE)
        self.cell(0, 4, f"Deep Due Diligence Report  |  {self._today}", align="L")
        self.cell(0, 4, f"Page {self.page_no()}", align="R")
        self.ln(3)
        self.set_draw_color(*DIVIDER)
        self.set_line_width(0.3)
        self.line(10, self.get_y(), 200, self.get_y())
        self.ln(4)

    def footer(self):
        self.set_y(-12)
        self.set_draw_color(*DIVIDER)
        self.set_line_width(0.3)
        self.line(10, self.get_y(), 200, self.get_y())
        self.set_y(-10)
        self.set_font("Helvetica", "I", 6)
        self.set_text_color(*SUBTLE)
        self.cell(0, 4, "Stock DD Bot + Dexter AI  |  Not financial advice  |  Verify independently", align="C")

    def safe(self, t):
        if not isinstance(t, str):
            t = str(t)
        # Convert star ratings ★★★☆☆ -> [3/5] before anything else
        t = re.sub(r'[★☆]{2,}', lambda m: f"[{m.group().count('★')}/{len(m.group())}]", t)
        for old, new in {
            "\u2022": "-", "\u2023": "-", "\u25cf": "-", "\u25cb": "-",
            "\u2605": "*", "\u2606": "-",  # lone stars
            "\u2013": "-", "\u2014": "--", "\u2015": "--",
            "\u2018": "'", "\u2019": "'", "\u02bc": "'",
            "\u201c": '"', "\u201d": '"',
            "\u2026": "...", "\u2192": "->", "\u2190": "<-",
            "\u2713": "[x]", "\u2714": "[x]", "\u2717": "[ ]",
            "\u00a0": " ", "\u200b": "", "\u200c": "", "\u200d": "", "\ufeff": "",
        }.items():
            t = t.replace(old, new)
        return t.encode("latin-1", errors="replace").decode("latin-1")

    def check_page(self, need=20):
        if self.get_y() > 297 - 18 - need:
            self.add_page()

    # ── Section & heading primitives ────────────────────────────

    def section_title(self, num, title):
        self.ln(2)
        self.set_fill_color(*ACCENT)
        self.rect(10, self.get_y(), 3, 10, "F")
        self.set_x(16)
        self.set_font("Helvetica", "B", 16)
        self.set_text_color(*ACCENT)
        self.cell(0, 10, f"{num}. {title}" if num else title)
        self.ln(12)
        self.set_draw_color(*DIVIDER)
        self.set_line_width(0.4)
        self.line(10, self.get_y(), 200, self.get_y())
        self.ln(6)

    def colored_heading(self, title, fg=ACCENT, bg=LIGHT):
        """Section heading with colored background band."""
        self.check_page(15)
        self.ln(3)
        y0 = self.get_y()
        self.set_fill_color(*bg)
        self.rect(12, y0, 186, 7, "F")
        self.set_fill_color(*fg)
        self.rect(12, y0, 2.5, 7, "F")
        self.set_xy(17, y0 + 0.5)
        self.set_font("Helvetica", "B", 9.5)
        self.set_text_color(*fg)
        self.cell(0, 6, self.safe(strip_md(title)))
        self.set_y(y0 + 9)

    # ── Text primitives ─────────────────────────────────────────

    def body_text(self, text, indent=12):
        if not text:
            return
        text = self.safe(strip_md(text))
        self.set_font("Helvetica", "", 8.5)
        self.set_text_color(*DARK)
        for paragraph in text.strip().split("\n"):
            paragraph = paragraph.strip()
            if not paragraph:
                self.ln(2)
                continue
            for line in textwrap.fill(paragraph, width=108).split("\n"):
                self.check_page(6)
                self.set_x(indent)
                self.cell(0, 3.8, line)
                self.ln(3.8)
        self.ln(1)

    def bullet_text(self, text, indent=16, color=None):
        clean = strip_md(text.strip().lstrip("-*>").strip())
        clean = strip_stars(clean)
        clean = self.safe(clean)
        self.set_font("Helvetica", "", 8.5)
        self.set_text_color(*(color or DARK))

        # Check for CONFIRMED/UNCONFIRMED markers
        conf_color = None
        if "CONFIRMED" in clean.upper():
            if "PARTIALLY" in clean.upper():
                conf_color = ORANGE
            elif "UNCONFIRMED" in clean.upper():
                conf_color = RED
            else:
                conf_color = GREEN

        for i, line in enumerate(textwrap.fill(clean, width=95).split("\n")):
            self.check_page(6)
            if i == 0:
                self.set_x(indent)
                # Colored bullet dot
                if conf_color:
                    self.set_fill_color(*conf_color)
                    self.rect(self.get_x(), self.get_y() + 1, 2, 2, "F")
                    self.cell(4, 3.8, "")
                else:
                    self.set_text_color(*SUBTLE)
                    self.cell(4, 3.8, "-")
                self.set_text_color(*(color or DARK))
                self.cell(0, 3.8, line)
            else:
                self.set_x(indent + 6)
                self.cell(0, 3.8, line)
            self.ln(3.8)

    def _is_section_header(self, text):
        clean = strip_md(text).strip()
        if not (3 < len(clean) < 80) or not clean.isupper():
            return False
        if clean.startswith(("-", "*", ">")):
            return False
        alpha = sum(1 for c in clean if c.isalpha())
        return alpha / max(len(clean.replace(" ", "")), 1) > 0.6

    def _get_section_colors(self, title):
        clean = strip_md(title).strip().upper()
        for key, colors in SECTION_COLORS.items():
            if key in clean:
                return colors
        return (ACCENT, LIGHT)

    def write_analysis(self, text):
        """Write analysis with rich formatting: colored headers, smart bullets, confirmation markers."""
        if not text or not isinstance(text, str):
            self.body_text("Analysis not available.")
            return
        text = self.safe(text)

        # Skip preamble lines (e.g., "I'll synthesize...")
        lines = text.split("\n")
        start = 0
        for i, line in enumerate(lines):
            stripped = strip_md(line).strip()
            if self._is_section_header(stripped) or stripped.startswith(("-", "*")):
                start = i
                break
        if start > 0:
            lines = lines[start:]

        for paragraph in lines:
            para = paragraph.rstrip()
            if not para:
                self.ln(2)
                continue

            stripped = strip_md(para).strip()

            if self._is_section_header(stripped):
                fg, bg = self._get_section_colors(stripped)
                self.colored_heading(stripped, fg, bg)
            elif stripped.startswith(("-", "*", ">")):
                self.bullet_text(stripped)
            elif len(stripped) > 2 and stripped[0].isdigit() and stripped[1] in ".):":
                self.bullet_text(stripped)
            else:
                self.body_text(stripped, indent=14)

    # ── Graphical components ────────────────────────────────────

    def kpi_box(self, x, y, w, h, value, label, color=ACCENT):
        self.set_fill_color(*LIGHT)
        self.set_draw_color(*DIVIDER)
        self.set_line_width(0.3)
        self.rect(x, y, w, h, "DF")
        self.set_fill_color(*color)
        self.rect(x, y, w, 1.5, "F")
        self.set_xy(x, y + 4)
        self.set_font("Helvetica", "B", 20)
        self.set_text_color(*color)
        self.cell(w, 9, str(value), align="C")
        self.set_xy(x, y + 15)
        self.set_font("Helvetica", "", 7)
        self.set_text_color(*SUBTLE)
        self.cell(w, 5, label, align="C")

    def mini_metric(self, x, y, label, value, color=DARK):
        self.set_xy(x, y)
        self.set_font("Helvetica", "", 5.5)
        self.set_text_color(*SUBTLE)
        self.cell(22, 3, label, align="C")
        self.set_xy(x, y + 3)
        self.set_font("Helvetica", "B", 9)
        self.set_text_color(*color)
        self.cell(22, 5, str(value), align="C")

    def sentiment_bar(self, x, y, w, bull_pct):
        bear_pct = 100 - bull_pct
        bull_w = (bull_pct / 100) * w
        bear_w = w - bull_w
        if bull_w > 0:
            self.set_fill_color(*GREEN)
            self.rect(x, y, bull_w, 4, "F")
        if bear_w > 0:
            self.set_fill_color(*RED)
            self.rect(x + bull_w, y, bear_w, 4, "F")
        self.set_font("Helvetica", "B", 5.5)
        if bull_w > 15:
            self.set_xy(x, y)
            self.set_text_color(*WHITE)
            self.cell(bull_w, 4, f"{bull_pct}% Bull", align="C")
        if bear_w > 15:
            self.set_xy(x + bull_w, y)
            self.set_text_color(*WHITE)
            self.cell(bear_w, 4, f"{bear_pct}% Bear", align="C")

    def sentiment_timeline(self, daily_sentiment):
        """Draw a daily bull/bear stacked bar chart for the past N days."""
        if not daily_sentiment:
            return
        self.check_page(35)

        dates = sorted(daily_sentiment.keys())[-14:]  # Last 14 days
        if len(dates) < 2:
            return

        self.set_x(14)
        self.set_font("Helvetica", "B", 8)
        self.set_text_color(*ACCENT)
        self.cell(0, 5, "SENTIMENT TIMELINE")
        self.ln(5)

        y0 = self.get_y()
        chart_w = 180
        chart_h = 22
        bar_w = min(10, (chart_w - 4) / len(dates) - 1)
        max_count = max(
            sum(daily_sentiment[d].values()) for d in dates
        ) or 1

        # Background
        self.set_fill_color(*LIGHT)
        self.rect(14, y0, chart_w, chart_h + 10, "F")

        # Draw bars
        for i, date in enumerate(dates):
            counts = daily_sentiment[date]
            bull = counts.get("bullish", 0)
            bear = counts.get("bearish", 0)
            total = bull + bear + counts.get("neutral", 0)
            if total == 0:
                continue

            x = 16 + i * ((chart_w - 4) / len(dates))
            bar_max_h = chart_h

            # Bull bar (green, bottom-up)
            bull_h = (bull / max_count) * bar_max_h
            if bull_h > 0.5:
                self.set_fill_color(*GREEN)
                self.rect(x, y0 + chart_h - bull_h, bar_w, bull_h, "F")

            # Bear bar (red, stacked on top of bull)
            bear_h = (bear / max_count) * bar_max_h
            if bear_h > 0.5:
                self.set_fill_color(*RED)
                self.rect(x, y0 + chart_h - bull_h - bear_h, bar_w, bear_h, "F")

            # Date label (show only every 2-3 days to avoid overlap)
            if i % max(1, len(dates) // 7) == 0 or i == len(dates) - 1:
                self.set_xy(x - 1, y0 + chart_h + 1)
                self.set_font("Helvetica", "", 4.5)
                self.set_text_color(*SUBTLE)
                short_date = date[5:]  # MM-DD
                self.cell(bar_w + 2, 3, short_date, align="C")

        # Legend
        self.set_y(y0 + chart_h + 5)
        self.set_x(16)
        self.set_fill_color(*GREEN)
        self.rect(self.get_x(), self.get_y() + 1, 3, 3, "F")
        self.cell(5, 4, "")
        self.set_font("Helvetica", "", 6)
        self.set_text_color(*DARK)
        self.cell(14, 4, "Bullish")
        self.set_fill_color(*RED)
        self.rect(self.get_x(), self.get_y() + 1, 3, 3, "F")
        self.cell(5, 4, "")
        self.cell(14, 4, "Bearish")
        # Summary
        total_bull = sum(d.get("bullish", 0) for d in daily_sentiment.values())
        total_bear = sum(d.get("bearish", 0) for d in daily_sentiment.values())
        self.set_font("Helvetica", "", 5.5)
        self.set_text_color(*SUBTLE)
        self.cell(0, 4, f"  ({len(dates)} days shown, {total_bull} bull / {total_bear} bear total)")
        self.ln(6)

    def theme_table(self, theme_breakdown, contested_themes=None):
        """Draw a theme breakdown table with bull/bear counts."""
        if not theme_breakdown:
            return
        contested = set(contested_themes or [])

        self.check_page(20)
        self.set_x(14)
        self.set_font("Helvetica", "B", 8)
        self.set_text_color(*ACCENT)
        self.cell(0, 5, "THEME BREAKDOWN")
        self.ln(5)

        # Sort by total descending
        sorted_themes = sorted(theme_breakdown.items(), key=lambda x: -x[1].get("total", 0))[:8]

        # Header
        cols = [45, 20, 20, 20, 25]
        hdrs = ["Theme", "Bull", "Bear", "Total", "Status"]
        self.set_fill_color(*ACCENT)
        self.set_text_color(*WHITE)
        self.set_font("Helvetica", "B", 6.5)
        self.set_draw_color(*DIVIDER)
        self.set_x(14)
        for h, w in zip(hdrs, cols):
            self.cell(w, 6, h, border=1, fill=True, align="C")
        self.ln()

        # Rows
        for i, (theme, counts) in enumerate(sorted_themes):
            bull = counts.get("bullish", 0)
            bear = counts.get("bearish", 0)
            total = counts.get("total", 0)
            is_contested = theme in contested

            if i % 2 == 0:
                self.set_fill_color(248, 250, 252)
            else:
                self.set_fill_color(*WHITE)

            self.set_x(14)
            # Theme name
            self.set_font("Helvetica", "B" if is_contested else "", 6.5)
            self.set_text_color(*DARK)
            self.cell(cols[0], 5, self.safe(theme.title()), border=1, fill=True)
            # Bull count
            self.set_text_color(*GREEN)
            self.set_font("Helvetica", "B", 6.5)
            self.cell(cols[1], 5, str(bull), border=1, fill=True, align="C")
            # Bear count
            self.set_text_color(*RED)
            self.cell(cols[2], 5, str(bear), border=1, fill=True, align="C")
            # Total
            self.set_text_color(*DARK)
            self.set_font("Helvetica", "", 6.5)
            self.cell(cols[3], 5, str(total), border=1, fill=True, align="C")
            # Status
            if is_contested:
                self.set_fill_color(*ORANGE_SOFT)
                self.set_text_color(*ORANGE)
                self.set_font("Helvetica", "B", 6)
                self.cell(cols[4], 5, "CONTESTED", border=1, fill=True, align="C")
            elif bull > bear:
                self.set_fill_color(*GREEN_SOFT)
                self.set_text_color(*GREEN)
                self.set_font("Helvetica", "B", 6)
                self.cell(cols[4], 5, "BULLISH", border=1, fill=True, align="C")
            elif bear > bull:
                self.set_fill_color(*RED_SOFT)
                self.set_text_color(*RED)
                self.set_font("Helvetica", "B", 6)
                self.cell(cols[4], 5, "BEARISH", border=1, fill=True, align="C")
            else:
                self.set_text_color(*SUBTLE)
                self.set_font("Helvetica", "", 6)
                self.cell(cols[4], 5, "MIXED", border=1, fill=True, align="C")
            self.ln()

        self.ln(3)

    def insight_card(self, insight, side="bull", contested_themes=None):
        color = GREEN if side == "bull" else RED
        bg = GREEN_SOFT if side == "bull" else RED_SOFT
        contested = set(contested_themes or [])
        conf = insight.get("confidence", 0)
        raw_theme = str(insight.get("theme", "general"))
        theme = self.safe(strip_md(raw_theme))
        is_contested = raw_theme in contested
        creator = self.safe(strip_md(str(insight.get("creator", "Unknown"))))
        stmt = self.safe(strip_md(str(insight.get("statement", ""))[:350]))
        snippet = self.safe(strip_md(str(insight.get("source_snippet", ""))[:250]))
        evidence = insight.get("evidence_type", "")
        date = insight.get("date", "")

        self.check_page(22)
        y0 = self.get_y()

        # Calculate height
        stmt_lines = textwrap.fill(stmt, width=92).split("\n")[:4]
        snippet_lines = textwrap.fill(snippet, width=95).split("\n")[:2] if snippet else []
        card_h = 7 + len(stmt_lines) * 3.5 + (len(snippet_lines) * 3 + 2 if snippet_lines else 0) + 2

        # Card background — use orange tint if contested
        if is_contested:
            self.set_fill_color(*ORANGE)
            self.rect(14, y0, 2, card_h, "F")
            self.set_fill_color(*ORANGE_SOFT)
            self.rect(16, y0, 182, card_h, "F")
        else:
            self.set_fill_color(*color)
            self.rect(14, y0, 2, card_h, "F")
            self.set_fill_color(*bg)
            self.rect(16, y0, 182, card_h, "F")

        # Row 1: sentiment | theme | CONTESTED? | evidence badge | confidence | date | creator
        self.set_xy(18, y0 + 1)
        self.set_font("Helvetica", "B", 6.5)
        self.set_text_color(*(ORANGE if is_contested else color))
        tag = ("BULL" if side == "bull" else "BEAR") + f" | {theme.upper()}"
        if is_contested:
            tag += " | CONTESTED"
        self.cell(0, 3.5, tag)

        # Evidence type badge
        if evidence:
            ev_short = {"quantitative": "DATA", "company_fundamental": "FUNDAMENTAL",
                        "market_data": "MARKET", "management_commentary": "MGMT",
                        "macro_context": "MACRO", "opinion": "OPINION"}.get(evidence, evidence.upper()[:8])
            ev_col = BLUE if evidence in ("quantitative", "company_fundamental", "market_data") else SUBTLE
            bx = 80
            self.set_xy(bx, y0 + 0.8)
            self.set_fill_color(*ev_col)
            tw = self.set_font("Helvetica", "B", 5) or (len(ev_short) * 1.6 + 4)
            self.set_text_color(*WHITE)
            self.cell(tw, 3, ev_short, fill=True, align="C")

        # Confidence bar
        cx = 100
        bar_w = 16
        self.set_fill_color(*DIVIDER)
        self.rect(cx, y0 + 1.5, bar_w, 2, "F")
        self.set_fill_color(*color)
        self.rect(cx, y0 + 1.5, bar_w * conf, 2, "F")
        self.set_xy(cx + bar_w + 1, y0 + 0.5)
        self.set_font("Helvetica", "", 5.5)
        self.set_text_color(*SUBTLE)
        self.cell(8, 3.5, f"{conf:.0%}")

        # Date
        if date:
            self.set_xy(130, y0 + 0.5)
            self.set_font("Helvetica", "", 5.5)
            self.set_text_color(*SUBTLE)
            self.cell(16, 3.5, date)

        # Creator
        self.set_xy(150, y0 + 0.5)
        self.set_font("Helvetica", "I", 6)
        self.set_text_color(*SUBTLE)
        self.cell(0, 3.5, creator)

        # Statement
        self.set_xy(18, y0 + 5.5)
        self.set_font("Helvetica", "", 7.5)
        self.set_text_color(*DARK)
        for line in stmt_lines:
            self.set_x(18)
            self.cell(0, 3.5, line)
            self.ln(3.5)

        # Source snippet (transcript quote)
        if snippet_lines:
            self.set_x(18)
            self.set_font("Helvetica", "I", 6.5)
            self.set_text_color(*SUBTLE)
            self.cell(4, 3, '"')
            for line in snippet_lines:
                self.set_x(20)
                self.cell(0, 3, line)
                self.ln(3)

        self.set_y(y0 + card_h + 1.5)

    def quote_block(self, quote):
        """Render a representative quote with attribution."""
        stmt = self.safe(strip_md(str(quote.get("statement", ""))[:300]))
        creator = self.safe(str(quote.get("creator", "")))
        sentiment = quote.get("sentiment", "neutral")
        conf = quote.get("confidence", 0)
        date = quote.get("date", "")
        color = GREEN if sentiment == "bullish" else (RED if sentiment == "bearish" else SUBTLE)

        self.check_page(14)
        y0 = self.get_y()
        lines = textwrap.fill(stmt, width=95).split("\n")[:3]
        h = 4 + len(lines) * 3.5 + 4

        # Quote bar
        self.set_fill_color(*color)
        self.rect(16, y0, 2, h, "F")
        self.set_fill_color(*LIGHT)
        self.rect(18, y0, 178, h, "F")

        # Quote text
        self.set_xy(22, y0 + 2)
        self.set_font("Helvetica", "I", 7.5)
        self.set_text_color(*DARK)
        for line in lines:
            self.set_x(22)
            self.cell(0, 3.5, f'"{line}"' if lines.index(line) == 0 else line)
            self.ln(3.5)

        # Attribution
        self.set_x(22)
        self.set_font("Helvetica", "", 6)
        self.set_text_color(*SUBTLE)
        attr = f"-- {creator}"
        if date:
            attr += f" ({date})"
        attr += f"  [{conf:.0%} conf]"
        self.cell(0, 3.5, attr)

        self.set_y(y0 + h + 1.5)


# ════════════════════════════════════════════════════════════════
def build_report(
    stock_list, verdicts, analyses, executive_summary,
    verdict_counts, conviction_counts, today, output_dir,
):
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    pdf = DDReport(today=today, orientation="P", unit="mm", format="A4")
    pdf.set_auto_page_break(auto=True, margin=18)
    pdf.set_left_margin(12)
    pdf.set_right_margin(12)

    # ══════════════════════════════════════════════════════════
    # COVER PAGE
    # ══════════════════════════════════════════════════════════
    pdf.add_page()
    pdf.set_fill_color(*ACCENT)
    pdf.rect(0, 0, 210, 105, "F")
    pdf.set_fill_color(*INDIGO)
    pdf.rect(0, 105, 210, 2, "F")

    pdf.set_y(25)
    pdf.set_font("Helvetica", "B", 38)
    pdf.set_text_color(*WHITE)
    pdf.cell(0, 14, "DEEP DUE DILIGENCE", align="C")
    pdf.ln(15)
    pdf.set_font("Helvetica", "", 18)
    pdf.set_text_color(148, 163, 184)
    pdf.cell(0, 8, "Investment Research Report", align="C")
    pdf.ln(12)
    pdf.set_draw_color(*INDIGO)
    pdf.set_line_width(0.8)
    pdf.line(75, pdf.get_y(), 135, pdf.get_y())
    pdf.ln(6)
    pdf.set_font("Helvetica", "", 11)
    pdf.set_text_color(148, 163, 184)
    pdf.cell(0, 5, today, align="C")
    pdf.ln(4)
    pdf.set_font("Helvetica", "I", 8)
    pdf.cell(0, 5, "Powered by Dexter Financial Intelligence Agent", align="C")

    # KPI dashboard
    pdf.set_y(118)
    n_buy = verdict_counts.get("STRONG BUY", 0) + verdict_counts.get("BUY", 0)
    n_hold = verdict_counts.get("HOLD", 0)
    n_sell = verdict_counts.get("SELL", 0) + verdict_counts.get("STRONG SELL", 0)
    n_high = conviction_counts.get("HIGH", 0)
    kpis = [
        (str(len(stock_list)), "Stocks Analyzed", ACCENT),
        (str(n_buy), "Buy Signals", GREEN),
        (str(n_hold), "Hold", ORANGE),
        (str(n_sell), "Sell Signals", RED),
        (str(n_high), "High Conviction", INDIGO),
    ]
    box_w, gap = 34, 3
    total_w = len(kpis) * box_w + (len(kpis) - 1) * gap
    sx = (210 - total_w) / 2
    for i, (val, lbl, col) in enumerate(kpis):
        pdf.kpi_box(sx + i * (box_w + gap), 118, box_w, 22, val, lbl, col)

    # Verdict bar
    pdf.set_y(150)
    pdf.set_font("Helvetica", "B", 8)
    pdf.set_text_color(*DARK)
    pdf.set_x(20)
    pdf.cell(0, 5, "VERDICT DISTRIBUTION")
    pdf.ln(6)
    bar_x, bar_y = 20, pdf.get_y()
    bar_total = max(sum(verdict_counts.values()), 1)
    for vn in ["STRONG BUY", "BUY", "HOLD", "SELL", "STRONG SELL"]:
        c = verdict_counts.get(vn, 0)
        if c == 0:
            continue
        w = (c / bar_total) * 170
        pdf.set_fill_color(*VC.get(vn, GRAY))
        pdf.rect(bar_x, bar_y, w, 8, "F")
        if w > 16:
            pdf.set_xy(bar_x, bar_y + 1)
            pdf.set_font("Helvetica", "B", 6)
            pdf.set_text_color(*WHITE)
            pdf.cell(w, 6, f"{vn} ({c})", align="C")
        bar_x += w

    # Legend
    pdf.set_y(bar_y + 12)
    pdf.set_x(20)
    for vn in ["STRONG BUY", "BUY", "HOLD", "SELL", "STRONG SELL"]:
        c = verdict_counts.get(vn, 0)
        if c == 0:
            continue
        pdf.set_fill_color(*VC.get(vn, GRAY))
        pdf.rect(pdf.get_x(), pdf.get_y() + 1.5, 3, 3, "F")
        pdf.cell(5, 5, "")
        pdf.set_font("Helvetica", "", 7)
        pdf.set_text_color(*DARK)
        pct = round(c / bar_total * 100)
        pdf.cell(30, 5, f"{vn}: {c} ({pct}%)")

    # Pipeline
    pdf.set_y(185)
    pdf.set_font("Helvetica", "B", 8)
    pdf.set_text_color(*ACCENT)
    pdf.set_x(20)
    pdf.cell(0, 5, "PIPELINE")
    pdf.ln(5)
    for label, desc, col in [
        ("1. Signal Discovery", "40+ YouTube channels -> transcript analysis -> sentiment -> ranking", BLUE),
        ("2. Due Diligence", "Dexter agent runs ~15 tools per stock (financials, SEC filings, DCF)", GREEN),
        ("3. Synthesis", "Agent writes structured DD validating creator claims with hard data", ORANGE),
        ("4. Report", f"{len(stock_list)} analyses + verdicts compiled into this PDF + JSON", INDIGO),
    ]:
        pdf.set_x(20)
        pdf.set_fill_color(*col)
        pdf.rect(20, pdf.get_y() + 1, 2, 3, "F")
        pdf.cell(4, 5, "")
        pdf.set_font("Helvetica", "B", 7.5)
        pdf.set_text_color(*col)
        pdf.cell(28, 5, label)
        pdf.set_font("Helvetica", "", 7)
        pdf.set_text_color(*SUBTLE)
        pdf.cell(0, 5, desc)
        pdf.ln(5)

    # ══════════════════════════════════════════════════════════
    # TABLE OF CONTENTS
    # ══════════════════════════════════════════════════════════
    pdf.add_page()
    pdf.section_title("", "Table of Contents")

    toc = [("1", "Executive Summary", ""), ("2", "Verdict Summary", "")]
    for stock in stock_list:
        v = verdicts.get(stock["ticker"], {}).get("verdict", "N/A")
        toc.append(("", f"{stock['ticker']}  {stock['company'][:32]}", v))
    toc.append(("A", "Methodology", ""))

    for num, title, desc in toc:
        if num.strip().isdigit() or num.strip() == "A":
            pdf.set_font("Helvetica", "B", 10)
            pdf.set_text_color(*ACCENT)
            pdf.set_x(14)
            pdf.cell(8, 6, num.strip())
            pdf.cell(0, 6, pdf.safe(title))
            pdf.ln(7)
        else:
            pdf.set_font("Helvetica", "", 8)
            pdf.set_text_color(*DARK)
            pdf.set_x(24)
            pdf.cell(65, 5, pdf.safe(title))
            color = VC.get(desc, GRAY)
            bg = VC_BG.get(desc, LIGHT)
            pdf.set_fill_color(*bg)
            pdf.set_draw_color(*color)
            pdf.set_text_color(*color)
            pdf.set_font("Helvetica", "B", 7)
            pdf.cell(28, 5, desc, border=1, fill=True, align="C")
            pdf.ln(6)
            if pdf.get_y() > 275:
                pdf.add_page()

    # ══════════════════════════════════════════════════════════
    # 1. EXECUTIVE SUMMARY
    # ══════════════════════════════════════════════════════════
    pdf.add_page()
    pdf.section_title("1", "Executive Summary")
    pdf.write_analysis(executive_summary)

    # ══════════════════════════════════════════════════════════
    # 2. VERDICT TABLE
    # ══════════════════════════════════════════════════════════
    pdf.add_page()
    pdf.section_title("2", "Verdict Summary")

    cols = [8, 15, 48, 26, 20, 14, 14, 14, 16]
    hdrs = ["#", "Ticker", "Company", "Verdict", "Conv.", "Bull%", "Ment.", "Crtrs", "Score"]

    def draw_table_header():
        pdf.set_fill_color(*ACCENT)
        pdf.set_text_color(*WHITE)
        pdf.set_font("Helvetica", "B", 6.5)
        pdf.set_draw_color(*DIVIDER)
        for h, w in zip(hdrs, cols):
            pdf.cell(w, 7, h, border=1, fill=True, align="C")
        pdf.ln()

    draw_table_header()

    for rank, stock in enumerate(stock_list, 1):
        t = stock["ticker"]
        v = verdicts.get(t, {"verdict": "N/A", "conviction": "N/A"})
        if rank % 2 == 0:
            pdf.set_fill_color(248, 250, 252)
        else:
            pdf.set_fill_color(*WHITE)
        row = [
            str(rank), t, pdf.safe(stock["company"][:28]),
            v.get("verdict", "N/A"), v.get("conviction", "N/A"),
            f"{stock.get('bull_pct', 0)}%",
            str(stock.get("mentions", 0)), str(stock.get("unique_creators", 0)),
            f"{stock.get('rank_score', 0):.1f}",
        ]
        for ci, (val, w) in enumerate(zip(row, cols)):
            if ci == 3:
                pdf.set_text_color(*VC.get(val, GRAY))
                pdf.set_font("Helvetica", "B", 6.5)
            elif ci == 4:
                pdf.set_text_color(*(GREEN if val == "HIGH" else RED if val == "LOW" else ORANGE))
                pdf.set_font("Helvetica", "B", 6.5)
            else:
                pdf.set_text_color(*DARK)
                pdf.set_font("Helvetica", "", 6.5)
            pdf.cell(w, 5.5, val, border=1, fill=True, align="C")
        pdf.ln()
        if pdf.get_y() > 270:
            pdf.add_page()
            draw_table_header()

    # ══════════════════════════════════════════════════════════
    # 3. INDIVIDUAL STOCK PAGES
    # ══════════════════════════════════════════════════════════
    for rank, stock in enumerate(stock_list, 1):
        t = stock["ticker"]
        v = verdicts.get(t, {"verdict": "N/A", "conviction": "N/A", "time_horizon": "N/A", "tools_used": 0})

        try:
            pdf.add_page()

            # ── Header bar ──
            pdf.set_fill_color(*ACCENT)
            pdf.rect(10, 15, 190, 16, "F")
            pdf.set_xy(14, 16)
            pdf.set_font("Helvetica", "B", 13)
            pdf.set_text_color(*WHITE)
            pdf.cell(110, 13, pdf.safe(f"#{rank}  {t}  |  {stock['company']}"))
            # Badge
            verdict_str = v.get("verdict", "N/A")
            bg = VC_BG.get(verdict_str, LIGHT)
            fg = VC.get(verdict_str, GRAY)
            pdf.set_fill_color(*bg)
            pdf.set_draw_color(*fg)
            pdf.set_text_color(*fg)
            pdf.set_font("Helvetica", "B", 9)
            bw = pdf.get_string_width(f" {verdict_str} ") + 6
            pdf.set_xy(200 - bw - 4, 18)
            pdf.cell(bw, 9, verdict_str, border=1, fill=True, align="C")

            # ── Metrics row 1: Verdict + Signal ──
            pdf.set_y(34)
            y0 = pdf.get_y()
            pdf.set_fill_color(*LIGHT)
            pdf.rect(10, y0, 190, 12, "F")

            conviction = v.get("conviction", "N/A")
            conv_col = GREEN if conviction == "HIGH" else RED if conviction == "LOW" else ORANGE
            metrics_r1 = [
                ("CONVICTION", conviction, conv_col),
                ("HORIZON", v.get("time_horizon", "N/A"), DARK),
                ("SCORE", f"{stock.get('rank_score', 0):.1f}", INDIGO),
                ("QUALITY", f"{stock.get('quality_score', 0):.0%}", BLUE),
                ("FRESHNESS", f"{stock.get('freshness_score', 0):.0%}", GREEN),
                ("CONSENSUS", f"{stock.get('consensus_score', 0):.0%}", ORANGE),
            ]
            for i, (lbl, val, col) in enumerate(metrics_r1):
                pdf.mini_metric(14 + i * 31, y0 + 1, lbl, val, col)

            # ── Metrics row 2: Activity ──
            y1 = y0 + 13
            pdf.set_fill_color(*WHITE)
            pdf.rect(10, y1, 190, 10, "F")
            pdf.set_draw_color(*DIVIDER)
            pdf.set_line_width(0.2)
            pdf.line(10, y1, 200, y1)

            days_active = stock.get("days_active", 0)
            mentions = stock.get("mentions", 0)
            creators_n = stock.get("unique_creators", 0)
            tools_used = v.get("tools_used", 0)

            pdf.set_xy(14, y1 + 2)
            pdf.set_font("Helvetica", "", 7)
            pdf.set_text_color(*SUBTLE)
            activity_text = f"Discussed over {days_active} days by {creators_n} creators  |  {mentions} mentions  |  {tools_used} Dexter tools used"
            pdf.cell(0, 5, activity_text)

            # ── Sentiment bar + signal ──
            pdf.set_y(y1 + 12)
            label = stock.get("label", "").upper()
            label_color = GREEN if label == "BULLISH" else (RED if label == "BEARISH" else ORANGE)
            pdf.set_x(14)
            pdf.set_font("Helvetica", "B", 7.5)
            pdf.set_text_color(*label_color)
            pdf.cell(40, 4, f"SIGNAL: {label}")
            pdf.set_font("Helvetica", "", 7)
            pdf.set_text_color(*SUBTLE)
            pdf.cell(20, 4, f"Consensus: {stock.get('consensus', 0):.0%}")
            pdf.sentiment_bar(110, pdf.get_y(), 88, stock.get("bull_pct", 50))
            pdf.ln(5)

            # ── Themes tags ──
            theme_breakdown = stock.get("theme_breakdown", {})
            if theme_breakdown:
                pdf.set_x(14)
                pdf.set_font("Helvetica", "", 6.5)
                pdf.set_text_color(*SUBTLE)
                pdf.cell(12, 3.5, "Themes:")
                sorted_th = sorted(theme_breakdown.items(), key=lambda x: -x[1].get("total", 0))[:6]
                for theme_name, counts in sorted_th:
                    total = counts.get("total", 0)
                    pdf.set_fill_color(*INDIGO_SOFT)
                    tag = f" {theme_name} ({total}) "
                    tw = pdf.get_string_width(tag) + 2
                    pdf.set_text_color(*INDIGO)
                    pdf.set_font("Helvetica", "", 6)
                    pdf.cell(tw, 3.5, tag, fill=True)
                    pdf.cell(1.5, 3.5, "")
                pdf.ln(5)

            # ── Sentiment timeline ──
            daily_sentiment = stock.get("daily_sentiment", {})
            if daily_sentiment and len(daily_sentiment) >= 2:
                pdf.sentiment_timeline(daily_sentiment)

            # ── Theme breakdown table ──
            theme_breakdown = stock.get("theme_breakdown", {})
            contested_themes = stock.get("contested_themes", [])
            if theme_breakdown:
                pdf.theme_table(theme_breakdown, contested_themes)

            # ── YouTube insights ──
            bull_insights = stock.get("top_bull_insights", [])
            bear_insights = stock.get("top_bear_insights", [])
            if bull_insights or bear_insights:
                pdf.check_page(20)
                pdf.set_x(14)
                pdf.set_font("Helvetica", "B", 8)
                pdf.set_text_color(*ACCENT)
                pdf.cell(0, 5, "YOUTUBE CREATOR INSIGHTS")
                pdf.ln(4)
                for ins in bull_insights[:3]:
                    pdf.insight_card(ins, "bull", contested_themes)
                for ins in bear_insights[:3]:
                    pdf.insight_card(ins, "bear", contested_themes)

            # ── Creators list ──
            creators = stock.get("creators", [])
            if creators:
                pdf.check_page(10)
                pdf.set_x(14)
                pdf.set_font("Helvetica", "B", 7)
                pdf.set_text_color(*ACCENT)
                pdf.cell(18, 4, "CREATORS:")
                pdf.set_font("Helvetica", "", 6.5)
                pdf.set_text_color(*SUBTLE)
                creator_text = ", ".join(creators[:12])
                if len(creators) > 12:
                    creator_text += f" +{len(creators) - 12} more"
                for line in textwrap.fill(creator_text, width=100).split("\n"):
                    pdf.set_x(32)
                    pdf.cell(0, 3.5, pdf.safe(line))
                    pdf.ln(3.5)
                pdf.ln(2)

            # ── Representative quotes ──
            rep_quotes = stock.get("representative_quotes", [])
            if rep_quotes:
                pdf.check_page(20)
                pdf.set_x(14)
                pdf.set_font("Helvetica", "B", 8)
                pdf.set_text_color(*ACCENT)
                pdf.cell(0, 5, "KEY QUOTES FROM CREATORS")
                pdf.ln(5)
                for q in rep_quotes[:3]:
                    pdf.quote_block(q)

            # ── Separator ──
            pdf.ln(1)
            pdf.set_draw_color(*ACCENT)
            pdf.set_line_width(0.5)
            pdf.line(12, pdf.get_y(), 198, pdf.get_y())
            pdf.ln(4)
            pdf.set_x(12)
            pdf.set_font("Helvetica", "B", 9)
            pdf.set_text_color(*ACCENT)
            pdf.cell(0, 5, "DEXTER AI ANALYSIS")
            pdf.ln(5)

            # ── Full analysis ──
            pdf.write_analysis(analyses.get(t, ""))

        except Exception as e:
            print(f"  [!] Error rendering {t}: {e}")
            pdf.set_font("Helvetica", "I", 9)
            pdf.set_text_color(*RED)
            pdf.set_x(12)
            pdf.cell(0, 5, f"Error rendering {t}: {str(e)[:80]}")
            pdf.ln(6)

    # ══════════════════════════════════════════════════════════
    # METHODOLOGY
    # ══════════════════════════════════════════════════════════
    pdf.add_page()
    pdf.section_title("A", "Methodology")

    pdf.colored_heading("STAGE 1: SIGNAL DISCOVERY", BLUE, BLUE_SOFT)
    pdf.body_text(
        "Videos from 40+ investment-focused YouTube channels are fetched, filtered, "
        "and transcribed using OpenAI Whisper. Each transcript is analyzed to extract "
        "per-company insights with sentiment, confidence, and thematic tags. "
        "Over 300 tickers are scored and ranked; the top stocks are selected for deep analysis."
    )

    pdf.colored_heading("STAGE 2: DEEP DUE DILIGENCE (DEXTER AGENT)", GREEN, GREEN_SOFT)
    pdf.body_text("Each stock is analyzed in a 2-turn autonomous agent workflow:")
    for tool_desc in [
        "get_financials: income statements, balance sheet, cash flow, ratios, estimates, earnings, segments",
        "read_filings: SEC 10-K/10-Q risk factors (Item 1A), MD&A (Item 7)",
        "get_market_data: current price, 1-year history, news, insider trades",
        "skill dcf-valuation: 8-step DCF with sector WACC + sensitivity matrix",
    ]:
        pdf.bullet_text(tool_desc, indent=18)

    pdf.colored_heading("STAGE 3: SYNTHESIS & VALIDATION", ORANGE, ORANGE_SOFT)
    pdf.body_text(
        "The agent writes a structured DD report with financial scorecard, bull/bear cases, "
        "SEC filing highlights, valuation analysis, and a final verdict. Creator claims are validated "
        "against real financial data with CONFIRMED / PARTIALLY CONFIRMED / UNCONFIRMED markers."
    )

    pdf.colored_heading("DATA SOURCES", INDIGO, INDIGO_SOFT)
    for src in [
        "Financial Datasets API (financialdatasets.ai) -- fundamentals, prices, earnings, estimates, insider trades, news, SEC filings",
        "SEC EDGAR -- 10-K annual reports and 10-Q quarterly reports",
        "YouTube Investment Channels -- signal discovery via Stock DD Bot",
        "LLM Providers -- DeepSeek, OpenAI, Anthropic, Google (multi-provider)",
    ]:
        pdf.bullet_text(src, indent=18)

    pdf.ln(4)
    pdf.check_page(20)
    y0 = pdf.get_y()
    pdf.set_fill_color(*RED_SOFT)
    pdf.rect(12, y0, 186, 16, "F")
    pdf.set_fill_color(*RED)
    pdf.rect(12, y0, 2, 16, "F")
    pdf.set_xy(18, y0 + 2)
    pdf.set_font("Helvetica", "B", 8)
    pdf.set_text_color(*RED)
    pdf.cell(0, 4, "DISCLAIMER: This report is auto-generated by AI. It is NOT financial advice.")
    pdf.set_xy(18, y0 + 6)
    pdf.set_font("Helvetica", "", 7.5)
    pdf.set_text_color(*DARK)
    pdf.cell(0, 4, "Always verify independently and consult a licensed financial advisor before making investment decisions.")
    pdf.set_xy(18, y0 + 10)
    pdf.set_text_color(*SUBTLE)
    pdf.set_font("Helvetica", "I", 7)
    pdf.cell(0, 4, "Past performance does not guarantee future results. All investments carry risk of loss.")

    # ── SAVE ──
    pdf_path = output_dir / f"Deep_DD_Report_{today}.pdf"
    pdf.output(str(pdf_path))
    print(f"PDF saved: {pdf_path.name}  ({pdf.page_no()} pages, {pdf_path.stat().st_size // 1024} KB)")
    return pdf_path
