import { DynamicStructuredTool, StructuredToolInterface } from '@langchain/core/tools';
import type { RunnableConfig } from '@langchain/core/runnables';
import { AIMessage, ToolCall } from '@langchain/core/messages';
import { z } from 'zod';
import { callLlm } from '../../model/llm.js';
import { formatToolResult } from '../types.js';
import { getCurrentDate } from '../../agent/prompts.js';

/**
 * Rich description for the get_market_data tool.
 * Used in the system prompt to guide the LLM on when and how to use this tool.
 */
export const GET_MARKET_DATA_DESCRIPTION = `
Intelligent meta-tool for retrieving market data including prices, news, and insider activity. Takes a natural language query and automatically routes to appropriate market data sources.

## When to Use

- Current stock price snapshots (price, market cap, volume, 52-week high/low)
- Historical stock prices over date ranges
- Available stock ticker lookup
- Current cryptocurrency price snapshots
- Historical cryptocurrency prices over date ranges
- Available crypto ticker lookup
- Multi-asset price comparisons
- Company news and recent headlines
- Insider trading activity
- Price move explanations ("why did X go up/down" → combines price + news)

## When NOT to Use

- Company financials like income statements, balance sheets, cash flow (use get_financials)
- Financial metrics and key ratios (use get_financials)
- Analyst estimates (use get_financials)
- SEC filings (use read_filings)
- Stock screening by criteria (use stock_screener)
- General web searches (use web_search)

## Usage Notes

- Call ONCE with the complete natural language query - the tool handles complexity internally
- Handles ticker resolution automatically (Apple -> AAPL, Bitcoin -> BTC)
- Handles date inference (e.g., "last month", "past year", "YTD")
- For "what ticker is X?" queries, this tool can look up available tickers
- Returns structured JSON data with source URLs for verification
`.trim();

/** Format snake_case tool name to Title Case for progress messages */
function formatSubToolName(name: string): string {
  return name.split('_').map(w => w.charAt(0).toUpperCase() + w.slice(1)).join(' ');
}

// Import market data tools directly (avoid circular deps with index.ts)
import { getStockPrice, getStockPrices, getStockTickers } from './stock-price.js';
import { getCryptoPriceSnapshot, getCryptoPrices, getCryptoTickers } from './crypto.js';
import { getCompanyNews } from './news.js';
import { getInsiderTrades } from './insider_trades.js';

// All market data tools available for routing
const MARKET_DATA_TOOLS: StructuredToolInterface[] = [
  // Stock Prices
  getStockPrice,
  getStockPrices,
  getStockTickers,
  // Crypto Prices
  getCryptoPriceSnapshot,
  getCryptoPrices,
  getCryptoTickers,
  // News & Activity
  getCompanyNews,
  getInsiderTrades,
];

// Create a map for quick tool lookup by name
const MARKET_DATA_TOOL_MAP = new Map(MARKET_DATA_TOOLS.map(t => [t.name, t]));

// Build the router system prompt for market data
function buildRouterPrompt(): string {
  return `You are a market data routing assistant.
Current date: ${getCurrentDate()}

Given a user's natural language query about market data, call the appropriate tool(s).

## Guidelines

1. **Ticker Resolution**: Convert company/crypto names to ticker symbols:
   - Apple → AAPL, Tesla → TSLA, Microsoft → MSFT, Amazon → AMZN
   - Google/Alphabet → GOOGL, Meta/Facebook → META, Nvidia → NVDA
   - Bitcoin → BTC, Ethereum → ETH, Solana → SOL

2. **Date Inference**: Use schema-supported filters for date ranges:
   - "last month" → start_date 1 month ago, end_date today
   - "past year" → start_date 1 year ago, end_date today
   - "YTD" → start_date Jan 1 of current year, end_date today
   - "2024" → start_date 2024-01-01, end_date 2024-12-31

3. **Tool Selection**:
   - For a current stock quote/snapshot (price, market cap, volume) → get_stock_price
   - For historical stock prices over a date range → get_stock_prices
   - For "what stocks are available" or ticker lookup → get_stock_tickers
   - For a current crypto price/snapshot → get_crypto_price_snapshot
   - For historical crypto prices over a date range → get_crypto_prices
   - For "what cryptos are available" or crypto ticker lookup → get_crypto_tickers
   - For news, catalysts, recent announcements → get_company_news
   - For insider buying/selling activity → get_insider_trades
   - For "why did X go up/down" → combine get_stock_price + get_company_news

4. **Efficiency**:
   - For current/latest price, use snapshot tools (not historical with limit 1)
   - For comparisons between assets, call the same tool for each ticker
   - Use the smallest date range that answers the question

Call the appropriate tool(s) now.`;
}

// Input schema for the get_market_data tool
const GetMarketDataInputSchema = z.object({
  query: z.string().describe('Natural language query about market data, prices, news, or insider activity'),
});

/**
 * Create a get_market_data tool configured with the specified model.
 * Uses native LLM tool calling for routing queries to market data tools.
 */
export function createGetMarketData(model: string): DynamicStructuredTool {
  return new DynamicStructuredTool({
    name: 'get_market_data',
    description: `Intelligent meta-tool for retrieving market data including prices, news, and insider activity. Takes a natural language query and automatically routes to appropriate market data tools. Use for:
- Current and historical stock prices
- Current and historical cryptocurrency prices
- Stock and crypto ticker lookup
- Company news and recent headlines
- Insider trading activity`,
    schema: GetMarketDataInputSchema,
    func: async (input, _runManager, config?: RunnableConfig) => {
      const onProgress = config?.metadata?.onProgress as ((msg: string) => void) | undefined;

      // 1. Call LLM with market data tools bound (native tool calling)
      onProgress?.('Fetching market data...');
      const { response } = await callLlm(input.query, {
        model,
        systemPrompt: buildRouterPrompt(),
        tools: MARKET_DATA_TOOLS,
      });

      // 2. Safely extract tool calls with runtime checks
      const aiMessage = response as AIMessage;
      const toolCalls: ToolCall[] = Array.isArray(aiMessage?.tool_calls) ? aiMessage.tool_calls : [];
      if (toolCalls.length === 0) {
        return formatToolResult({ error: 'No tools selected for query' }, []);
      }

      // 3. Execute tool calls in parallel — use allSettled so one failure doesn't kill the rest
      const toolNames = [...new Set(toolCalls.map(tc => formatSubToolName(tc.name)))];
      onProgress?.(`Fetching from ${toolNames.join(', ')}...`);

      const settled = await Promise.allSettled(
        toolCalls.map(async (tc) => {
          const tool = MARKET_DATA_TOOL_MAP.get(tc.name);
          if (!tool) {
            throw new Error(`Tool '${tc.name}' not found`);
          }
          const rawResult = await tool.invoke(tc.args);
          const resultStr = typeof rawResult === 'string' ? rawResult : JSON.stringify(rawResult);
          let parsed: Record<string, unknown>;
          try {
            parsed = JSON.parse(resultStr);
          } catch {
            throw new Error(`Invalid JSON from tool '${tc.name}'`);
          }
          return {
            tool: tc.name,
            args: tc.args,
            data: parsed.data,
            sourceUrls: (parsed.sourceUrls as string[]) || [],
          };
        })
      );

      // 4. Combine results — separate successes from failures
      const allUrls: string[] = [];
      const combinedData: Record<string, unknown> = {};
      const errors: Array<{ tool: string; error: string }> = [];

      for (let i = 0; i < settled.length; i++) {
        const outcome = settled[i];
        const tc = toolCalls[i];
        if (outcome.status === 'fulfilled') {
          const { data, sourceUrls } = outcome.value;
          allUrls.push(...sourceUrls);
          const args = tc.args as Record<string, unknown> | undefined;
          const ticker = typeof args?.ticker === 'string' ? args.ticker : undefined;
          const key = ticker ? `${tc.name}_${ticker}` : tc.name;
          combinedData[key] = data;
        } else {
          errors.push({
            tool: tc.name,
            error: outcome.reason instanceof Error ? outcome.reason.message : String(outcome.reason),
          });
        }
      }

      if (errors.length > 0) {
        combinedData._errors = errors;
      }

      return formatToolResult(combinedData, allUrls);
    },
  });
}
