"""
dexter_runner.py — Run the Dexter headless agent and manage checkpoints.

This module handles:
    1. Building the YouTube signal context string that Dexter uses to
       validate creator claims against real financial data.
    2. Spawning dexter_analyze.ts as a subprocess (via Bun) for each stock.
    3. Checkpoint save/load so that a crash at stock #17 doesn't lose
       stocks #1-16 — they reload instantly on re-run.
    4. Progress reporting with timing and tool counts.

Architecture:
    Jupyter notebook
      -> run_all_stocks(stock_list, ...)
        -> for each stock:
             -> build_signal_context(stock)     # YouTube claims as text
             -> write context to temp file
             -> subprocess: bun run dexter_analyze.ts <ticker> <company> <ctx_file>
             -> parse JSON result from stdout
             -> save_checkpoint() after each stock
"""

import json
import os
import subprocess
import tempfile
import time
from datetime import datetime
from pathlib import Path


# ── Result validation ─────────────────────────────────────────

def is_valid_result(r: dict) -> bool:
    """
    Check if a Dexter result has a usable analysis.

    A valid result must:
      - Not be empty
      - Have an 'answer' field with >200 characters (real analysis, not just an error message)
      - Not have an 'error' field set

    Args:
        r: Dexter result dict (from subprocess or checkpoint)

    Returns:
        True if the result contains a usable analysis.
    """
    return bool(r) and len(r.get("answer", "")) > 200 and not r.get("error")


# ── Signal context builder ────────────────────────────────────

def build_signal_context(stock: dict) -> str:
    """
    Build the YouTube signal context string for Dexter's synthesis turn.

    This context is passed to dexter_analyze.ts via a temp file. The agent
    uses it in Turn 2 (Synthesis) to validate creator claims against
    the real financial data it gathered in Turn 1 (Gather).

    The context includes:
      - Stock identity and signal scores
      - Mention counts and sentiment breakdown
      - Top 3 bullish claims with theme, confidence, and creator
      - Top 3 bearish claims with theme, confidence, and creator

    Args:
        stock: Enriched stock dict from stock_loader.load_stocks()

    Returns:
        Multi-line string suitable for LLM consumption.
    """
    t, co = stock["ticker"], stock["company"]
    lb = stock.get("label", "unknown")
    sc = stock.get("rank_score", 0)
    ns = stock.get("net_signal", 0)
    m = stock.get("mentions", 0)
    cr = stock.get("unique_creators", 0)
    bc = stock.get("bull_count", 0)
    brc = stock.get("bear_count", 0)
    nc = stock.get("neutral_count", 0)
    bp = stock.get("bull_pct", 0)

    lines = [
        f"Ticker: {t} -- {co}",
        f"Label: {lb.upper()} | Score: {sc:.2f} | Net: {ns:.2f}",
        f"Mentions: {m} | Creators: {cr}",
        f"Bull: {bc} ({bp}%) | Bear: {brc} | Neutral: {nc}",
    ]

    # Append top bullish claims with attribution
    if stock.get("top_bull_insights"):
        lines.append("\nBULLISH CLAIMS:")
        for i, ins in enumerate(stock["top_bull_insights"][:3], 1):
            conf = ins.get("confidence", 0)
            theme = ins.get("theme", "general")
            creator = ins.get("creator", "unknown")
            stmt = ins.get("statement", "")[:300]
            lines.append(f"  {i}. [{theme}] (conf={conf:.0%}) {creator}: {stmt}")

    # Append top bearish claims with attribution
    if stock.get("top_bear_insights"):
        lines.append("\nBEARISH CLAIMS:")
        for i, ins in enumerate(stock["top_bear_insights"][:3], 1):
            conf = ins.get("confidence", 0)
            theme = ins.get("theme", "general")
            creator = ins.get("creator", "unknown")
            stmt = ins.get("statement", "")[:300]
            lines.append(f"  {i}. [{theme}] (conf={conf:.0%}) {creator}: {stmt}")

    return "\n".join(lines)


# ── Dexter subprocess runner ──────────────────────────────────

def run_dexter(
    stock: dict,
    bun_path: Path,
    dexter_script: Path,
    dexter_root: Path,
    timeout: int = 900,
    model: str = "deepseek-chat",
) -> dict:
    """
    Run the Dexter headless agent for a single stock via subprocess.

    Spawns: bun run dexter_analyze.ts <ticker> <company> <context_file>

    The subprocess:
      - Turn 1: Calls ~15 financial tools (income, balance sheet, filings, etc.)
      - Turn 2: Writes structured DD report with verdict

    Progress goes to stderr, JSON result on the last line of stdout.

    Args:
        stock:         Stock dict with 'ticker', 'company', and signal fields
        bun_path:      Absolute path to the bun executable
        dexter_script: Absolute path to dexter_analyze.ts
        dexter_root:   Absolute path to the Dexter project root (for CWD)
        timeout:       Max seconds before killing the subprocess (default: 900s = 15min)
        model:         LLM model identifier (default: deepseek-chat)

    Returns:
        dict with keys: answer, tool_calls, total_tools, total_time_ms, error (if any)
    """
    t = stock["ticker"]
    co = stock["company"]

    # Write the YouTube signal context to a temp file that dexter_analyze.ts reads
    ctx = build_signal_context(stock)
    ctx_file = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", suffix=".txt", delete=False, encoding="utf-8") as f:
            f.write(ctx)
            ctx_file = f.name

        # Run dexter_analyze.ts via Bun
        proc = subprocess.run(
            [str(bun_path), "run", str(dexter_script), t, co, ctx_file],
            capture_output=True,
            text=True,
            timeout=timeout,
            cwd=str(dexter_root),
            env={**os.environ, "DEXTER_MODEL": model},
        )

        # Show last 5 lines of stderr (tool progress)
        if proc.stderr:
            for line in proc.stderr.strip().split("\n")[-5:]:
                print(f"    {line}")

        # Parse the JSON result from the last line of stdout
        if proc.stdout.strip():
            last_line = proc.stdout.strip().split("\n")[-1]
            return json.loads(last_line)
        else:
            return {"answer": "No output from Dexter.", "tool_calls": [], "total_tools": 0, "error": "empty_output"}

    except subprocess.TimeoutExpired:
        return {"answer": f"Timed out after {timeout}s", "tool_calls": [], "total_tools": 0, "error": "timeout"}
    except json.JSONDecodeError as e:
        return {"answer": "Invalid JSON output", "tool_calls": [], "total_tools": 0, "error": f"json_parse: {e}"}
    except Exception as e:
        return {"answer": str(e), "tool_calls": [], "total_tools": 0, "error": str(e)}
    finally:
        # Always clean up the temp file
        if ctx_file:
            try:
                os.unlink(ctx_file)
            except OSError:
                pass


# ── Checkpoint helpers ────────────────────────────────────────

def load_checkpoint(checkpoint_file: Path) -> dict:
    """
    Load previously saved results from the checkpoint file.

    The checkpoint file stores all completed analyses so that a crash
    or restart doesn't lose progress. Format:
        {"saved_at": "...", "date": "...", "count": N, "results": {ticker: result}}

    Args:
        checkpoint_file: Path to checkpoint.json

    Returns:
        dict of ticker -> result (empty dict if no checkpoint exists)
    """
    if checkpoint_file.exists():
        try:
            return json.loads(checkpoint_file.read_text(encoding="utf-8")).get("results", {})
        except Exception:
            return {}
    return {}


def save_checkpoint(results: dict, checkpoint_file: Path, today: str):
    """
    Save all results to the checkpoint file (overwrites previous save).

    Called after EVERY stock completes, so at most 1 stock is lost on crash.

    Args:
        results:         dict of ticker -> Dexter result dicts
        checkpoint_file: Path to checkpoint.json
        today:           Date string (YYYY-MM-DD) for metadata
    """
    checkpoint_file.write_text(
        json.dumps(
            {
                "saved_at": datetime.now().isoformat(),
                "date": today,
                "count": len(results),
                "results": results,
            },
            indent=2,
            ensure_ascii=False,
            default=str,
        ),
        encoding="utf-8",
    )


# ── Main pipeline runner ──────────────────────────────────────

def run_all_stocks(
    stock_list,
    bun_path: Path,
    dexter_script: Path,
    dexter_root: Path,
    checkpoint_file: Path,
    today: str,
    timeout: int = 900,
    model: str = "deepseek-chat",
) -> dict:
    """
    Run Dexter on all stocks with checkpoint/resume support.

    For each stock:
      1. Check if a valid result exists in the checkpoint -> skip if yes
      2. Run Dexter subprocess (build_signal_context -> dexter_analyze.ts)
      3. Save result to checkpoint immediately after completion
      4. Print progress with timing

    Args:
        stock_list:      List of stock dicts from stock_loader.load_stocks()
        bun_path:        Path to bun executable
        dexter_script:   Path to dexter_analyze.ts
        dexter_root:     Path to Dexter project root
        checkpoint_file: Path to checkpoint.json for resume support
        today:           Date string (YYYY-MM-DD)
        timeout:         Max seconds per stock (default: 900)
        model:           LLM model identifier

    Returns:
        dict of ticker -> Dexter result dicts (includes both checkpoint + fresh results)
    """
    results = load_checkpoint(checkpoint_file)
    stats = {"checkpoint": 0, "fresh": 0, "error": 0}

    # Show progress overview
    already = sum(1 for s in stock_list if is_valid_result(results.get(s["ticker"], {})))
    remaining = len(stock_list) - already
    print(f"Stocks: {len(stock_list)}  |  Done: {already}  |  Remaining: {remaining}")
    if remaining > 0:
        print(f"Est: ~{remaining * 8} min\n")
    else:
        print("All from checkpoint!\n")

    for i, stock in enumerate(stock_list, 1):
        ticker = stock["ticker"]
        n_total = len(stock_list)

        # Skip if already in checkpoint with valid result
        if ticker in results and is_valid_result(results[ticker]):
            stats["checkpoint"] += 1
            n = len(results[ticker].get("answer", ""))
            print(f"[{i:>2}/{n_total}] {ticker:<8} CHECKPOINT  ({n:,} chars)")
            continue

        # Run Dexter for this stock
        print(f"[{i:>2}/{n_total}] {ticker:<8} RUNNING...", end=" ", flush=True)
        t0 = time.time()
        result = run_dexter(stock, bun_path, dexter_script, dexter_root, timeout, model)
        dt = time.time() - t0

        if result.get("error"):
            stats["error"] += 1
            print(f"ERROR ({dt:.0f}s) -- {result['error'][:50]}")
        else:
            stats["fresh"] += 1
            nt = result.get("total_tools", 0)
            print(f"OK ({dt:.0f}s, {nt} tools)")

        # Save checkpoint after EVERY stock (crash safety)
        results[ticker] = result
        save_checkpoint(results, checkpoint_file, today)

    total_time = sum(r.get("total_time_ms", 0) for r in results.values()) / 1000
    print(f"\nDone: checkpoint={stats['checkpoint']}  fresh={stats['fresh']}  errors={stats['error']}  total={total_time:.0f}s")
    return results
