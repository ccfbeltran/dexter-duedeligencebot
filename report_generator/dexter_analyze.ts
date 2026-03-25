/**
 * dexter_analyze.ts — Headless Dexter Agent Runner (2-Turn)
 *
 * Turn 1: Data gathering — agent calls ALL tools (financials, filings, market, DCF)
 * Turn 2: Synthesis — agent uses full context to write structured DD report
 *
 * This is faster than 5 turns because the agent makes parallel tool calls
 * within a single turn, and we avoid 3 extra LLM round-trips.
 *
 * Usage: bun run dexter_analyze.ts <ticker> <company> [context_file]
 * Output: JSON to stdout, progress to stderr
 */

import 'dotenv/config';
import { Agent } from '../src/agent/agent.js';
import type { DoneEvent } from '../src/agent/types.js';
import { readFileSync } from 'fs';
import { saveToolResult, getCachedToolResult, isCacheValid } from './dexter_cache.js';

const ticker = process.argv[2];
const company = process.argv[3];
const contextFile = process.argv[4];

if (!ticker || !company) {
  console.error(JSON.stringify({ error: "Usage: bun run dexter_analyze.ts <TICKER> <COMPANY> [context_file]" }));
  process.exit(1);
}

let signalContext = "";
if (contextFile) {
  try { signalContext = readFileSync(contextFile, "utf-8"); } catch { signalContext = ""; }
}

// ─── TURN 1: Gather ALL data in one shot ───
const gatherQuery = `I need comprehensive data on ${ticker} (${company}) for a deep due diligence report.
Execute ALL of the following — do not skip any:

1. FINANCIALS: Call get_financials for:
   - Income statements (last 4 quarters)
   - Balance sheet (latest)
   - Cash flow statements (last 4 quarters)
   - Key financial ratios and metrics snapshot
   - Analyst estimates (forward EPS, revenue, price targets)
   - Segmented revenue breakdown
   - Latest earnings (beat/miss, surprise %)

2. SEC FILINGS: Call read_filings to read:
   - Latest 10-K: Risk Factors (Item 1A) and MD&A (Item 7)
   - Latest 10-Q if more recent than 10-K

3. MARKET DATA: Call get_market_data for:
   - Current stock price snapshot
   - Price history for past year
   - Company news (10 recent articles)
   - Insider trades (last 6 months)

4. VALUATION: Run the DCF valuation skill for ${ticker}

Gather everything. I will synthesize in the next step.`;

// ─── TURN 2: Synthesize into DD report ───
const synthesisQuery = `Now synthesize ALL the data you gathered on ${ticker} (${company}) into a structured due diligence report.

${signalContext ? `YOUTUBE CREATOR SIGNALS to validate against real data:\n${signalContext}\n` : ""}
Write the report in this EXACT format:

COMPANY OVERVIEW
2-3 sentences: What the company does, market position, competitive moat.

FINANCIAL HEALTH SCORECARD
Rate each 1-5 stars with specific numbers:
- Revenue Growth: [stars] — [specific growth rate and trend]
- Profitability: [stars] — [margins, EPS trend]
- Balance Sheet: [stars] — [debt/equity, current ratio, cash]
- Cash Flow: [stars] — [FCF trend, FCF yield]
- Valuation: [stars] — [P/E vs sector, EV/EBITDA, DCF vs price]

BULL CASE
3-4 bullet points with SPECIFIC numbers from the data.${signalContext ? "\nFor each creator thesis: CONFIRMED / PARTIALLY CONFIRMED / UNCONFIRMED." : ""}

BEAR CASE / RISKS
3-4 bullet points. Reference risk factors from the 10-K filing.

SEC FILING HIGHLIGHTS
Top 3 findings from the 10-K/10-Q (risk factors, guidance, MD&A).

NEWS & CATALYSTS
Most impactful recent news and upcoming catalysts.

INSIDER ACTIVITY
Interpret the insider trading pattern.

VALUATION
- DCF Fair Value: $X per share (or N/A with relative valuation alternative)
- Current Price: $X
- Upside/Downside: X%

VERDICT
One of: STRONG BUY | BUY | HOLD | SELL | STRONG SELL
Conviction: HIGH | MEDIUM | LOW
Time Horizon: SHORT (0-3mo) | MEDIUM (3-12mo) | LONG (1-3yr)
One-sentence thesis.

VERDICT REASONING
3-4 sentences with the key data points that drove the decision.`;

// ─── Run ───

interface TurnResult {
  name: string;
  answer: string;
  toolCalls: Array<{ tool: string; duration?: number }>;
  iterations: number;
  timeMs: number;
  tokens: any;
}

async function runTurn(agent: any, name: string, query: string): Promise<TurnResult> {
  process.stderr.write(`  [${ticker}] Turn: ${name}\n`);

  let answer = '';
  let toolCalls: Array<{ tool: string; duration?: number }> = [];
  let iterations = 0;
  let timeMs = 0;
  let tokens: any = {};

  try {
    for await (const event of agent.run(query)) {
      if (event.type === 'tool_start') {
        process.stderr.write(`    [${ticker}/${name}] Tool: ${event.tool}\n`);
      }
      if (event.type === 'tool_end') {
        toolCalls.push({ tool: event.tool, duration: event.duration });

        // Cache tool results from Turn 1 (gather) to avoid re-fetching
        if (name === 'gather') {
          const result = event.result;
          if (event.tool === 'get_financials' && result) {
            saveToolResult(ticker, 'financials', JSON.parse(result));
          } else if (event.tool === 'read_filings' && result) {
            saveToolResult(ticker, 'filings', JSON.parse(result));
          } else if (event.tool === 'get_market_data' && result) {
            saveToolResult(ticker, 'market_data', JSON.parse(result));
          } else if (event.tool === 'skill' && event.args?.skillId === 'dcf-valuation' && result) {
            saveToolResult(ticker, 'dcf', JSON.parse(result));
          }
        }
      }
      if (event.type === 'done') {
        const done = event as DoneEvent;
        answer = done.answer;
        iterations = done.iterations;
        timeMs = done.totalTime;
        tokens = done.tokenUsage || {};
      }
    }
  } catch (err: any) {
    answer = `Turn ${name} failed: ${err.message}`;
    process.stderr.write(`    [${ticker}/${name}] ERROR: ${err.message}\n`);
  }

  process.stderr.write(`    [${ticker}/${name}] Done (${(timeMs / 1000).toFixed(1)}s, ${toolCalls.length} tools)\n`);
  return { name, answer, toolCalls, iterations, timeMs, tokens };
}

async function runAnalysis(): Promise<void> {
  try {
    const agent = await Agent.create({
      model: process.env.DEXTER_MODEL || 'deepseek-chat',
      maxIterations: 20,      // More room — single turn does ALL tool calls
      memoryEnabled: false,
      requestToolApproval: async () => 'allow-session' as const,
      sessionApprovedTools: new Set<string>(),
    });

    // Turn 1: Gather all data
    const gather = await runTurn(agent, 'gather', gatherQuery);

    // Turn 2: Synthesize (has full context from Turn 1 via conversation history)
    const synthesis = await runTurn(agent, 'synthesis', synthesisQuery);

    const allTurns = [gather, synthesis];
    const allTools = [...gather.toolCalls, ...synthesis.toolCalls];

    console.log(JSON.stringify({
      ticker,
      company,
      answer: synthesis.answer,
      turns: allTurns.map(t => ({
        name: t.name,
        tool_calls: t.toolCalls,
        iterations: t.iterations,
        time_ms: t.timeMs,
        tokens: t.tokens,
        answer_preview: t.answer.substring(0, 300),
      })),
      tool_calls: allTools,
      total_tools: allTools.length,
      total_time_ms: gather.timeMs + synthesis.timeMs,
      total_tokens: allTurns.reduce((s, t) => s + ((t.tokens as any)?.totalTokens || 0), 0),
    }));

  } catch (err: any) {
    console.log(JSON.stringify({
      ticker, company,
      answer: `Analysis failed: ${err.message}`,
      turns: [], tool_calls: [], total_tools: 0,
      total_time_ms: 0, total_tokens: 0, error: err.message,
    }));
  }
}

runAnalysis();
