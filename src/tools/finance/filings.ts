import { DynamicStructuredTool } from '@langchain/core/tools';
import { z } from 'zod';
import { api } from './api.js';
import { formatToolResult } from '../types.js';

// Types for filing item metadata
export interface FilingItemType {
  name: string;        // e.g., "Item-1", "Part-1,Item-2"
  title: string;       // e.g., "Business", "MD&A"
  description: string; // e.g., "Detailed overview of the company's operations..."
}

export interface FilingItemTypes {
  '10-K': FilingItemType[];
  '10-Q': FilingItemType[];
}

let cachedItemTypes: FilingItemTypes | null = null;

/** Hardcoded fallback when the API is unreachable — covers the most common items. */
const FALLBACK_ITEM_TYPES: FilingItemTypes = {
  '10-K': [
    { name: 'Item-1', title: 'Business', description: 'Overview of the company operations' },
    { name: 'Item-1A', title: 'Risk Factors', description: 'Key risks facing the company' },
    { name: 'Item-7', title: 'MD&A', description: "Management's Discussion and Analysis" },
    { name: 'Item-8', title: 'Financial Statements', description: 'Audited financial statements' },
  ],
  '10-Q': [
    { name: 'Part-1,Item-1', title: 'Financial Statements', description: 'Unaudited financial statements' },
    { name: 'Part-1,Item-2', title: 'MD&A', description: "Management's Discussion and Analysis" },
    { name: 'Part-1,Item-3', title: 'Market Risk', description: 'Quantitative and qualitative disclosures' },
    { name: 'Part-2,Item-1A', title: 'Risk Factors', description: 'Updates to risk factors' },
  ],
};

/**
 * Fetches canonical item type names from the API.
 * Falls back to a hardcoded subset if the network call fails.
 */
export async function getFilingItemTypes(): Promise<FilingItemTypes> {
  if (cachedItemTypes) {
    return cachedItemTypes;
  }

  try {
    const { data } = await api.get('/filings/items/types/', {}, { cacheable: true, maxAgeHours: 168 });
    const itemTypes = data as unknown as FilingItemTypes;
    cachedItemTypes = itemTypes;
    return itemTypes;
  } catch {
    cachedItemTypes = FALLBACK_ITEM_TYPES;
    return FALLBACK_ITEM_TYPES;
  }
}

const FilingsInputSchema = z.object({
  ticker: z
    .string()
    .describe("The stock ticker symbol to fetch filings for. For example, 'AAPL' for Apple."),
  filing_type: z
    .array(z.enum(['10-K', '10-Q', '8-K']))
    .optional()
    .describe(
      "Optional list of filing types to filter by. Use one or more of '10-K', '10-Q', or '8-K'. If omitted, returns most recent filings of ANY type."
    ),
  limit: z
    .number()
    .default(10)
    .describe(
      'Maximum number of filings to return (default: 10). Returns the most recent N filings matching the criteria.'
    ),
});

export const getFilings = new DynamicStructuredTool({
  name: 'get_filings',
  description: `Retrieves metadata for SEC filings for a company. Returns accession numbers, filing types, and document URLs. This tool ONLY returns metadata - it does NOT return the actual text content from filings. To retrieve text content, use the specific filing items tools: get_10K_filing_items, get_10Q_filing_items, or get_8K_filing_items.`,
  schema: FilingsInputSchema,
  func: async (input) => {
    const params: Record<string, string | number | string[] | undefined> = {
      ticker: input.ticker.trim().toUpperCase(),
      limit: input.limit,
      filing_type: input.filing_type,
    };
    const { data, url } = await api.get('/filings/', params, { cacheable: true, maxAgeHours: 24 });
    return formatToolResult(data.filings || [], [url]);
  },
});

const Filing10KItemsInputSchema = z.object({
  ticker: z.string().describe("The stock ticker symbol. For example, 'AAPL' for Apple."),
  accession_number: z
    .string()
    .describe(
      "The SEC accession number for the 10-K filing. For example, '0000320193-24-000123'. Can be retrieved from the get_filings tool."
    ),
  items: z
    .array(z.string())
    .optional()
    .describe(
      "Optional list of specific item names to retrieve. If omitted, returns all items. Use exact item names from the provided list (e.g., 'Item-1', 'Item-1A', 'Item-7')."
    ),
});

export const get10KFilingItems = new DynamicStructuredTool({
  name: 'get_10K_filing_items',
  description: `Retrieves sections (items) from a company's 10-K annual report. Specify items to retrieve only specific sections, or omit to get all. Common items: Item-1 (Business), Item-1A (Risk Factors), Item-7 (MD&A), Item-8 (Financial Statements). The accession_number can be retrieved using the get_filings tool.`,
  schema: Filing10KItemsInputSchema,
  func: async (input) => {
    const params: Record<string, string | string[] | undefined> = {
      ticker: input.ticker.trim().toUpperCase(),
      filing_type: '10-K',
      accession_number: input.accession_number,
      item: input.items, // API expects 'item' not 'items'
    };
    // SEC filings are legally immutable once filed
    const { data, url } = await api.get('/filings/items/', params, { cacheable: true });
    return formatToolResult(data, [url]);
  },
});

const Filing10QItemsInputSchema = z.object({
  ticker: z.string().describe("The stock ticker symbol. For example, 'AAPL' for Apple."),
  accession_number: z
    .string()
    .describe(
      "The SEC accession number for the 10-Q filing. For example, '0000320193-24-000123'. Can be retrieved from the get_filings tool."
    ),
  items: z
    .array(z.string())
    .optional()
    .describe(
      "Optional list of specific item names to retrieve. If omitted, returns all items. Use exact item names from the provided list (e.g., 'Part-1,Item-1', 'Part-1,Item-2')."
    ),
});

export const get10QFilingItems = new DynamicStructuredTool({
  name: 'get_10Q_filing_items',
  description: `Retrieves sections (items) from a company's 10-Q quarterly report. Specify items to retrieve only specific sections, or omit to get all. Common items: Part-1,Item-1 (Financial Statements), Part-1,Item-2 (MD&A), Part-1,Item-3 (Market Risk), Part-2,Item-1A (Risk Factors). The accession_number can be retrieved using the get_filings tool.`,
  schema: Filing10QItemsInputSchema,
  func: async (input) => {
    const params: Record<string, string | string[] | undefined> = {
      ticker: input.ticker.trim().toUpperCase(),
      filing_type: '10-Q',
      accession_number: input.accession_number,
      item: input.items, // API expects 'item' not 'items'
    };
    // SEC filings are legally immutable once filed
    const { data, url } = await api.get('/filings/items/', params, { cacheable: true });
    return formatToolResult(data, [url]);
  },
});

const Filing8KItemsInputSchema = z.object({
  ticker: z.string().describe("The stock ticker symbol. For example, 'AAPL' for Apple."),
  accession_number: z
    .string()
    .describe(
      "The SEC accession number for the 8-K filing. For example, '0000320193-24-000123'. This can be retrieved from the get_filings tool."
    ),
});

export const get8KFilingItems = new DynamicStructuredTool({
  name: 'get_8K_filing_items',
  description: `Retrieves specific sections (items) from a company's 8-K current report. 8-K filings report material events such as acquisitions, financial results, management changes, and other significant corporate events. The accession_number parameter can be retrieved using the get_filings tool by filtering for 8-K filings.`,
  schema: Filing8KItemsInputSchema,
  func: async (input) => {
    const params: Record<string, string | undefined> = {
      ticker: input.ticker.trim().toUpperCase(),
      filing_type: '8-K',
      accession_number: input.accession_number,
    };
    // SEC filings are legally immutable once filed
    const { data, url } = await api.get('/filings/items/', params, { cacheable: true });
    return formatToolResult(data, [url]);
  },
});

