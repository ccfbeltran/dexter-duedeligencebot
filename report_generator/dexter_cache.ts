/**
 * dexter_cache.ts — Financial data caching layer
 *
 * Saves all Dexter tool outputs (financials, filings, market data, DCF) to disk
 * so they can be retrieved without re-calling expensive APIs (Financial Datasets).
 *
 * Cache structure:
 * ~/.dexter/cache/financial_data/<ticker>/
 *   ├── financials.json      (income, balance, cash flow, ratios, estimates, earnings)
 *   ├── filings.json         (10-K, 10-Q sections: risks, MD&A)
 *   ├── market_data.json     (price, news, insider trades)
 *   ├── dcf.json             (DCF valuation result)
 *   └── metadata.json        (timestamp, dexter_version, timestamp)
 */

import { homedir } from 'os';
import { existsSync, readFileSync, writeFileSync, mkdirSync } from 'fs';
import { join } from 'path';

const CACHE_ROOT = join(homedir(), '.dexter', 'cache', 'financial_data');

export interface CachedToolResult {
  tool: string;
  timestamp: string;
  data: any;
}

export interface FinancialDataCache {
  ticker: string;
  financials?: CachedToolResult;
  filings?: CachedToolResult;
  market_data?: CachedToolResult;
  dcf?: CachedToolResult;
  metadata?: {
    cached_at: string;
    dexter_version: string;
    last_updated: string;
  };
}

export function getCacheDir(ticker: string): string {
  return join(CACHE_ROOT, ticker.toUpperCase());
}

export function getCacheMetadataPath(ticker: string): string {
  return join(getCacheDir(ticker), 'metadata.json');
}

export function isCacheValid(ticker: string, maxAgeHours: number = 24): boolean {
  const metaPath = getCacheMetadataPath(ticker);
  if (!existsSync(metaPath)) return false;

  try {
    const meta = JSON.parse(readFileSync(metaPath, 'utf-8'));
    const cachedAt = new Date(meta.cached_at);
    const ageHours = (Date.now() - cachedAt.getTime()) / (1000 * 60 * 60);
    return ageHours < maxAgeHours;
  } catch {
    return false;
  }
}

export function loadCache(ticker: string): FinancialDataCache {
  const dir = getCacheDir(ticker);
  const cache: FinancialDataCache = { ticker };

  const files = ['financials', 'filings', 'market_data', 'dcf'];
  for (const file of files) {
    const path = join(dir, `${file}.json`);
    if (existsSync(path)) {
      try {
        cache[file as keyof Omit<FinancialDataCache, 'ticker' | 'metadata'>] =
          JSON.parse(readFileSync(path, 'utf-8'));
      } catch (e) {
        // Corrupted file, skip
      }
    }
  }

  const metaPath = getCacheMetadataPath(ticker);
  if (existsSync(metaPath)) {
    try {
      cache.metadata = JSON.parse(readFileSync(metaPath, 'utf-8'));
    } catch {}
  }

  return cache;
}

export function saveToolResult(
  ticker: string,
  toolName: 'financials' | 'filings' | 'market_data' | 'dcf',
  data: any
): void {
  const dir = getCacheDir(ticker);
  mkdirSync(dir, { recursive: true });

  const result: CachedToolResult = {
    tool: toolName,
    timestamp: new Date().toISOString(),
    data,
  };

  const path = join(dir, `${toolName}.json`);
  writeFileSync(path, JSON.stringify(result, null, 2));

  // Update metadata
  const metaPath = getCacheMetadataPath(ticker);
  const metadata = {
    cached_at: new Date().toISOString(),
    dexter_version: '2026.3.21',
    last_updated: new Date().toISOString(),
  };
  writeFileSync(metaPath, JSON.stringify(metadata, null, 2));
}

export function getCachedToolResult(
  ticker: string,
  toolName: 'financials' | 'filings' | 'market_data' | 'dcf'
): any | null {
  const cache = loadCache(ticker);
  const result = cache[toolName as keyof Omit<FinancialDataCache, 'ticker' | 'metadata'>];
  return result?.data || null;
}

export function clearCache(ticker: string): boolean {
  const dir = getCacheDir(ticker);
  if (!existsSync(dir)) return true;

  try {
    const files = ['financials.json', 'filings.json', 'market_data.json', 'dcf.json', 'metadata.json'];
    for (const f of files) {
      const p = join(dir, f);
      if (existsSync(p)) require('fs').unlinkSync(p);
    }
    require('fs').rmdirSync(dir);
    return true;
  } catch {
    return false;
  }
}

export function getCacheStats(ticker: string): { size: number; age_hours: number; valid: boolean } {
  const metaPath = getCacheMetadataPath(ticker);
  if (!existsSync(metaPath)) {
    return { size: 0, age_hours: Infinity, valid: false };
  }

  try {
    const meta = JSON.parse(readFileSync(metaPath, 'utf-8'));
    const cachedAt = new Date(meta.cached_at);
    const ageHours = (Date.now() - cachedAt.getTime()) / (1000 * 60 * 60);

    // Calculate cache size
    const dir = getCacheDir(ticker);
    let size = 0;
    const files = ['financials.json', 'filings.json', 'market_data.json', 'dcf.json', 'metadata.json'];
    for (const f of files) {
      const p = join(dir, f);
      if (existsSync(p)) {
        size += require('fs').statSync(p).size;
      }
    }

    return { size, age_hours: ageHours, valid: ageHours < 24 };
  } catch {
    return { size: 0, age_hours: Infinity, valid: false };
  }
}
