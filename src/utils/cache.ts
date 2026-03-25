/**
 * Local file cache for API responses.
 *
 * Pure storage layer — knows HOW to cache, not WHAT to cache.
 * Callers opt in by passing `{ cacheable: true }` to API calls;
 * the cache module unconditionally stores and retrieves keyed JSON.
 *
 * Cache files live in .dexter/cache/ (already gitignored via .dexter/*).
 */
import { existsSync, readFileSync, writeFileSync, mkdirSync, unlinkSync, renameSync } from 'fs';
import { join, dirname } from 'path';
import { createHash } from 'crypto';
import { logger } from './logger.js';
import { dexterPath } from './paths.js';

// ============================================================================
// Types
// ============================================================================

/**
 * A persisted cache entry.
 * Stores enough context to validate freshness and aid debugging.
 */
interface CacheEntry {
  endpoint: string;
  params: Record<string, unknown>;
  data: Record<string, unknown>;
  url: string;
  cachedAt: string;
}

const CACHE_DIR = dexterPath('cache');

// ============================================================================
// Helpers
// ============================================================================

/**
 * Build a human-readable label for log messages.
 * If params contains a 'ticker' field, includes it for readability.
 * Also appends all other defined params as key=value pairs.
 * Example: "/prices/ (AAPL) interval=day limit=30" or "/search/ query=earnings"
 */
export function describeRequest(
  endpoint: string,
  params: Record<string, string | number | string[] | undefined>
): string {
  const ticker = typeof params.ticker === 'string' ? params.ticker.toUpperCase() : null;
  const base = ticker ? `${endpoint} (${ticker})` : endpoint;
  const extraParams = Object.entries(params)
    .filter(([key, value]) => key !== 'ticker' && value !== undefined && value !== null)
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([key, value]) => `${key}=${Array.isArray(value) ? value.join(',') : String(value)}`);
  return extraParams.length > 0 ? `${base} ${extraParams.join(' ')}` : base;
}

/**
 * Generate a deterministic cache key from endpoint + params.
 * Params are sorted alphabetically so insertion order doesn't matter.
 *
 * If params contains a 'ticker' field, it's used as a prefix for human-readable filenames.
 * Resulting path:  {clean_endpoint}/{TICKER_}{hash}.json (if ticker present)
 *                  {clean_endpoint}/{hash}.json (otherwise)
 * Example:         prices/AAPL_a1b2c3d4e5f6.json
 */
export function buildCacheKey(
  endpoint: string,
  params: Record<string, string | number | string[] | undefined>
): string {
  // Build a canonical string from sorted, non-empty params
  const sortedParams = Object.entries(params)
    .filter(([, v]) => v !== undefined && v !== null)
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([k, v]) => `${k}=${Array.isArray(v) ? [...v].sort().join(',') : v}`)
    .join('&');

  const raw = `${endpoint}?${sortedParams}`;
  const hash = createHash('md5').update(raw).digest('hex').slice(0, 12);

  // Turn "/prices/" → "prices", stripping any path-traversal characters
  const cleanEndpoint = endpoint
    .replace(/^\//, '')
    .replace(/\/$/, '')
    .replace(/\.\./g, '')     // strip path traversal
    .replace(/[^a-zA-Z0-9_\-/]/g, '_')  // only safe chars
    .replace(/\//g, '_');

  // Prefix with ticker when available for human-readable filenames (optional)
  const ticker = typeof params.ticker === 'string' ? params.ticker.toUpperCase() : null;
  const safeTicker = ticker ? ticker.replace(/[^A-Z0-9.]/g, '') : null;
  const prefix = safeTicker ? `${safeTicker}_` : '';

  return `${cleanEndpoint}/${prefix}${hash}.json`;
}

/**
 * Validate that a parsed object has the shape of a CacheEntry.
 * Guards against truncated writes, schema changes, or manual edits.
 */
function isValidCacheEntry(value: unknown): value is CacheEntry {
  if (typeof value !== 'object' || value === null) return false;
  const obj = value as Record<string, unknown>;
  return (
    typeof obj.endpoint === 'string' &&
    typeof obj.url === 'string' &&
    typeof obj.cachedAt === 'string' &&
    typeof obj.data === 'object' &&
    obj.data !== null
  );
}

/**
 * Safely remove a cache file (e.g. when it's corrupted).
 * Logs on failure but never throws.
 */
function removeCacheFile(filepath: string): void {
  try {
    unlinkSync(filepath);
  } catch {
    // Best-effort cleanup — not critical
  }
}

// ============================================================================
// Public API
// ============================================================================

/**
 * Read a cached API response if it exists.
 * Returns null on cache miss, expiry, or any read/parse error.
 *
 * @param maxAgeHours  Optional TTL in hours. If set and the cached entry is older
 *                     than this, it's treated as a cache miss (stale data is NOT deleted
 *                     — it serves as a fallback if the network call fails later).
 *                     If omitted, cached data never expires (original behaviour for
 *                     truly immutable data like SEC filings).
 */
export function readCache(
  endpoint: string,
  params: Record<string, string | number | string[] | undefined>,
  maxAgeHours?: number
): { data: Record<string, unknown>; url: string } | null {
  const cacheKey = buildCacheKey(endpoint, params);
  const filepath = join(CACHE_DIR, cacheKey);
  const label = describeRequest(endpoint, params);

  if (!existsSync(filepath)) {
    return null;
  }

  try {
    const content = readFileSync(filepath, 'utf-8');
    const parsed: unknown = JSON.parse(content);

    // Validate entry structure
    if (!isValidCacheEntry(parsed)) {
      logger.warn(`Cache corrupted (invalid structure): ${label}`, { filepath });
      removeCacheFile(filepath);
      return null;
    }

    // TTL check — return null (cache miss) if entry is older than maxAgeHours
    if (maxAgeHours !== undefined) {
      const cachedAt = new Date(parsed.cachedAt).getTime();
      const ageMs = Date.now() - cachedAt;
      const maxAgeMs = maxAgeHours * 60 * 60 * 1000;
      if (ageMs > maxAgeMs) {
        return null;  // Stale — keep file as fallback, but treat as miss
      }
    }

    return { data: parsed.data, url: parsed.url };
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error);
    logger.warn(`Cache read error: ${label} — ${message}`, { filepath });
    // Remove corrupted file so subsequent calls don't hit the same error
    removeCacheFile(filepath);
    return null;
  }
}

/**
 * Try to read a stale cache entry (ignoring TTL) as a fallback when the API fails.
 * Returns null if no cached file exists at all.
 */
export function readCacheStale(
  endpoint: string,
  params: Record<string, string | number | string[] | undefined>
): { data: Record<string, unknown>; url: string } | null {
  return readCache(endpoint, params);  // No maxAgeHours = never expires
}

/**
 * Write an API response to the cache.
 * Logs on I/O errors but never throws — cache writes must not
 * break the application.
 */
export function writeCache(
  endpoint: string,
  params: Record<string, string | number | string[] | undefined>,
  data: Record<string, unknown>,
  url: string
): void {
  const cacheKey = buildCacheKey(endpoint, params);
  const filepath = join(CACHE_DIR, cacheKey);
  const label = describeRequest(endpoint, params);

  const entry: CacheEntry = {
    endpoint,
    params,
    data,
    url,
    cachedAt: new Date().toISOString(),
  };

  try {
    const dir = dirname(filepath);
    if (!existsSync(dir)) {
      mkdirSync(dir, { recursive: true });
    }
    // Atomic write: write to temp file then rename to prevent corruption on crash
    const tmpPath = `${filepath}.tmp`;
    writeFileSync(tmpPath, JSON.stringify(entry, null, 2));
    renameSync(tmpPath, filepath);
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error);
    logger.warn(`Cache write error: ${label} — ${message}`, { filepath });
    // Clean up temp file if rename failed
    try { unlinkSync(`${filepath}.tmp`); } catch { /* best-effort */ }
  }
}
