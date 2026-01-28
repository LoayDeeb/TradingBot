import { NextResponse } from 'next/server';
import { headers } from 'next/headers';
import { prisma } from '@/lib/prisma';
import { auth } from '@/auth';

export const dynamic = 'force-dynamic';

// Simple in-memory rate limiter for historical setups endpoint
// Note: This is a single-process solution. For multi-instance deployments,
// use Redis or a distributed rate limiter.
const requestCounts = new Map<string, { count: number; resetTime: number }>();
const MAX_REQUESTS_PER_MINUTE = 30;
const WINDOW_MS = 60 * 1000; // 1 minute
const MAX_TRACKED_USERS = 10000;
let lastCleanup = Date.now();
const CLEANUP_INTERVAL = 5 * 60 * 1000; // Cleanup every 5 minutes

function cleanupStaleEntries(): void {
  const now = Date.now();
  if (now - lastCleanup < CLEANUP_INTERVAL) return;

  lastCleanup = now;
  for (const [key, record] of requestCounts.entries()) {
    if (now > record.resetTime) {
      requestCounts.delete(key);
    }
  }

  // If still too many entries, remove oldest
  if (requestCounts.size > MAX_TRACKED_USERS) {
    const entries = Array.from(requestCounts.entries());
    entries.sort((a, b) => a[1].resetTime - b[1].resetTime);
    const toRemove = entries.slice(0, entries.length - MAX_TRACKED_USERS);
    for (const [key] of toRemove) {
      requestCounts.delete(key);
    }
  }
}

function isRateLimited(userId: string): boolean {
  const now = Date.now();
  cleanupStaleEntries();

  const record = requestCounts.get(userId);

  if (!record || now > record.resetTime) {
    requestCounts.set(userId, { count: 1, resetTime: now + WINDOW_MS });
    return false;
  }

  if (record.count >= MAX_REQUESTS_PER_MINUTE) {
    return true;
  }

  record.count += 1;
  return false;
}

// Validate setup ID format to prevent injection
// Supports both CUID format and legacy IDs
function isValidSetupId(id: string): boolean {
  if (!id || id.length === 0 || id.length > 50) return false;
  // Allow alphanumeric IDs with hyphens and underscores (safe characters only)
  return /^[a-zA-Z0-9_-]+$/.test(id);
}

export async function GET(
  request: Request,
  context: { params: Promise<{ id: string }> }
) {
  try {
    // Verify the user is authenticated
    const session = await auth();
    if (!session?.user?.id) {
      return NextResponse.json(
        { error: 'Unauthorized' },
        { status: 401 }
      );
    }

    // Rate limiting by authenticated user ID
    if (isRateLimited(session.user.id)) {
      return NextResponse.json(
        { error: 'Too many requests. Please wait before trying again.' },
        { status: 429 }
      );
    }

    const { id } = await context.params;

    // Validate ID format before querying database
    if (!id || !isValidSetupId(id)) {
      return NextResponse.json(
        { error: 'Invalid setup ID format' },
        { status: 400 }
      );
    }

    const setup = await prisma.historicalSetup.findUnique({
      where: { id }
    });

    if (!setup) {
      return NextResponse.json(
        { error: 'Historical setup not found' },
        { status: 404 }
      );
    }

    // Validate priceData structure before returning to frontend
    // This prevents malformed data from crashing the frontend chart
    const priceData = setup.priceData;
    if (!Array.isArray(priceData)) {
      console.error(`Invalid priceData for setup ${id}: not an array`);
      return NextResponse.json(
        { error: 'Setup has invalid price data format' },
        { status: 500 }
      );
    }

    // Validate each candle has required OHLC fields
    const validatedPriceData = priceData.filter((candle: unknown) => {
      if (typeof candle !== 'object' || candle === null) return false;
      const c = candle as Record<string, unknown>;
      return (
        typeof c.open === 'number' &&
        typeof c.high === 'number' &&
        typeof c.low === 'number' &&
        typeof c.close === 'number' &&
        (typeof c.time === 'string' || typeof c.time === 'number')
      );
    });

    if (validatedPriceData.length === 0) {
      console.error(`No valid candles in priceData for setup ${id}`);
      return NextResponse.json(
        { error: 'Setup has no valid price data' },
        { status: 500 }
      );
    }

    const sortedPriceData = validatedPriceData
      .map((candle) => {
        const timeValue = candle.time;
        let sortTime: number | null = null;
        if (typeof timeValue === 'number' && Number.isFinite(timeValue)) {
          sortTime = timeValue;
        } else if (typeof timeValue === 'string') {
          const parsed = Date.parse(timeValue);
          if (!Number.isNaN(parsed)) {
            sortTime = parsed;
          }
        }
        if (sortTime === null) {
          return null;
        }
        return { ...candle, sortTime };
      })
      .filter((candle): candle is (typeof validatedPriceData)[number] & { sortTime: number } => candle !== null)
      .sort((a, b) => a.sortTime - b.sortTime)
      .map(({ sortTime, ...candle }) => candle);

    return NextResponse.json({
      ...setup,
      priceData: sortedPriceData
    });
  } catch (error) {
    console.error('Error fetching historical setup:', error);
    return NextResponse.json(
      { error: 'Failed to fetch historical setup' },
      { status: 500 }
    );
  }
}
