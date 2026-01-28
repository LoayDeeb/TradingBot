import { NextResponse, NextRequest } from 'next/server';
import bcrypt from 'bcryptjs';
import { z } from 'zod';
import { prisma } from '@/lib/prisma';
import { headers } from 'next/headers';

export const dynamic = 'force-dynamic';

// Simple in-memory rate limiter for registration (prevents brute force attacks)
// Note: This is a single-process solution. For multi-instance deployments,
// use Redis or a distributed rate limiter.
const registrationAttempts = new Map<string, { count: number; resetTime: number }>();
const MAX_REGISTRATION_ATTEMPTS = 5;
const WINDOW_MS = 15 * 60 * 1000; // 15 minutes
const MAX_TRACKED_IPS = 10000; // Prevent unbounded memory growth
let lastCleanup = Date.now();
const CLEANUP_INTERVAL = 5 * 60 * 1000; // Cleanup every 5 minutes

function cleanupStaleEntries(): void {
  const now = Date.now();
  if (now - lastCleanup < CLEANUP_INTERVAL) return;

  lastCleanup = now;
  for (const [ip, record] of registrationAttempts.entries()) {
    if (now > record.resetTime) {
      registrationAttempts.delete(ip);
    }
  }

  // If still too many entries, remove oldest
  if (registrationAttempts.size > MAX_TRACKED_IPS) {
    const entries = Array.from(registrationAttempts.entries());
    entries.sort((a, b) => a[1].resetTime - b[1].resetTime);
    const toRemove = entries.slice(0, entries.length - MAX_TRACKED_IPS);
    for (const [ip] of toRemove) {
      registrationAttempts.delete(ip);
    }
  }
}

/**
 * Atomically check and increment rate limit counter.
 * Returns true if the request should be blocked.
 * 
 * Note: This implementation uses check-then-act pattern which is safe
 * in Node.js single-threaded event loop for synchronous operations.
 * The entire function executes atomically without yielding to other code.
 */
function isRateLimited(ip: string): boolean {
  const now = Date.now();

  // Periodic cleanup to prevent memory leak (synchronous, safe)
  cleanupStaleEntries();

  const record = registrationAttempts.get(ip);

  // Case 1: No record or expired - create new record with count=1
  if (!record || now > record.resetTime) {
    registrationAttempts.set(ip, { count: 1, resetTime: now + WINDOW_MS });
    return false;
  }

  // Case 2: Already at or over limit - block immediately (don't increment)
  if (record.count >= MAX_REGISTRATION_ATTEMPTS) {
    return true;
  }

  // Case 3: Under limit - atomically increment and allow
  // Mutate in place to ensure atomic update
  record.count += 1;
  return false;
}

const registerSchema = z.object({
  email: z.string().email().max(255),
  password: z.string().min(6).max(128),
  name: z.string().max(100).optional(),
});

export async function POST(request: NextRequest) {
  try {
    // Get client IP for rate limiting
    const headersList = await headers();
    const forwardedFor = headersList.get('x-forwarded-for');
    const clientIp = forwardedFor?.split(',')[0]?.trim() || 'unknown';

    // Check rate limit
    if (isRateLimited(clientIp)) {
      return NextResponse.json(
        { error: 'Too many registration attempts. Please try again later.' },
        { status: 429 }
      );
    }

    const body = await request.json();
    const validatedData = registerSchema.parse(body);

    const normalizedEmail = validatedData.email.trim().toLowerCase();
    const normalizedName = validatedData.name?.trim();

    const existingUser = await prisma.user.findFirst({
      where: { email: { equals: normalizedEmail, mode: 'insensitive' } },
    });

    if (existingUser) {
      return NextResponse.json(
        { error: 'User already exists' },
        { status: 400 }
      );
    }

    const hashedPassword = await bcrypt.hash(validatedData.password, 10);

    const user = await prisma.user.create({
      data: {
        email: normalizedEmail,
        password: hashedPassword,
        name: normalizedName,
      },
    });

    return NextResponse.json(
      { 
        user: { 
          id: user.id, 
          email: user.email, 
          name: user.name 
        } 
      },
      { status: 201 }
    );
  } catch (error) {
    if (error instanceof z.ZodError) {
      return NextResponse.json(
        { error: 'Invalid input', details: error.issues },
        { status: 400 }
      );
    }
    console.error('Registration error:', error);
    return NextResponse.json(
      { error: 'Internal server error' },
      { status: 500 }
    );
  }
}
