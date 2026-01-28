import { NextRequest, NextResponse } from "next/server";
import { prisma } from "@/lib/prisma";
import { auth } from "@/auth";

export const dynamic = 'force-dynamic';

// Simple in-memory rate limiter for quiz submissions
// Note: This is a single-process solution. For multi-instance deployments,
// use Redis or a distributed rate limiter.
const quizAttempts = new Map<string, { count: number; resetTime: number }>();
const MAX_QUIZ_ATTEMPTS_PER_MINUTE = 10; // Prevent rapid quiz spam
const WINDOW_MS = 60 * 1000; // 1 minute
const MAX_TRACKED_USERS = 10000;
let lastCleanup = Date.now();
const CLEANUP_INTERVAL = 5 * 60 * 1000; // Cleanup every 5 minutes

function cleanupStaleEntries(): void {
  const now = Date.now();
  if (now - lastCleanup < CLEANUP_INTERVAL) return;

  lastCleanup = now;
  for (const [userId, record] of quizAttempts.entries()) {
    if (now > record.resetTime) {
      quizAttempts.delete(userId);
    }
  }

  // If still too many entries, remove oldest
  if (quizAttempts.size > MAX_TRACKED_USERS) {
    const entries = Array.from(quizAttempts.entries());
    entries.sort((a, b) => a[1].resetTime - b[1].resetTime);
    const toRemove = entries.slice(0, entries.length - MAX_TRACKED_USERS);
    for (const [userId] of toRemove) {
      quizAttempts.delete(userId);
    }
  }
}

function isRateLimited(userId: string): boolean {
  const now = Date.now();
  cleanupStaleEntries();

  const record = quizAttempts.get(userId);

  if (!record || now > record.resetTime) {
    quizAttempts.set(userId, { count: 1, resetTime: now + WINDOW_MS });
    return false;
  }

  if (record.count >= MAX_QUIZ_ATTEMPTS_PER_MINUTE) {
    return true;
  }

  record.count += 1;
  return false;
}

export async function POST(request: NextRequest) {
  try {
    // Verify the user is authenticated
    const session = await auth();
    if (!session?.user?.id) {
      return NextResponse.json(
        { error: "Unauthorized" },
        { status: 401 }
      );
    }

    // Rate limiting by authenticated user ID
    if (isRateLimited(session.user.id)) {
      return NextResponse.json(
        { error: "Too many quiz attempts. Please wait before trying again." },
        { status: 429 }
      );
    }

    const body = await request.json();
    const { lessonId, score, passed, answers } = body;

    // Validate required fields
    if (!lessonId || score === undefined || passed === undefined || !answers) {
      return NextResponse.json(
        { error: "Missing required fields" },
        { status: 400 }
      );
    }

    // Validate score is within valid range
    if (typeof score !== 'number' || score < 0 || score > 100) {
      return NextResponse.json(
        { error: "Invalid score value" },
        { status: 400 }
      );
    }

    // Validate lessonId is a non-empty string
    if (typeof lessonId !== 'string' || lessonId.trim().length === 0) {
      return NextResponse.json(
        { error: "Invalid lesson ID" },
        { status: 400 }
      );
    }

    // Validate answers is an object with string keys and string values
    if (typeof answers !== 'object' || answers === null || Array.isArray(answers)) {
      return NextResponse.json(
        { error: "Invalid answers format - must be an object" },
        { status: 400 }
      );
    }

    // Validate answers structure (prevent oversized payloads)
    const answerKeys = Object.keys(answers);
    if (answerKeys.length > 100) {
      return NextResponse.json(
        { error: "Too many answers provided" },
        { status: 400 }
      );
    }

    for (const [key, value] of Object.entries(answers)) {
      if (typeof key !== 'string' || typeof value !== 'string') {
        return NextResponse.json(
          { error: "Invalid answers format - keys and values must be strings" },
          { status: 400 }
        );
      }
      if (key.length > 100 || value.length > 1000) {
        return NextResponse.json(
          { error: "Answer key or value too long" },
          { status: 400 }
        );
      }
    }

    // Verify the lesson exists before creating the quiz result
    const lesson = await prisma.lesson.findUnique({
      where: { id: lessonId },
    });

    if (!lesson) {
      return NextResponse.json(
        { error: "Lesson not found" },
        { status: 404 }
      );
    }

    // Use authenticated user's ID, not from request body
    const quizResult = await prisma.quizResult.create({
      data: {
        userId: session.user.id,
        lessonId,
        score,
        passed: Boolean(passed),
        answers,
      },
    });

    if (passed) {
      await prisma.userProgress.upsert({
        where: {
          userId_lessonId: {
            userId: session.user.id,
            lessonId,
          },
        },
        update: {
          completed: true,
          completedAt: new Date(),
        },
        create: {
          userId: session.user.id,
          lessonId,
          completed: true,
          completedAt: new Date(),
        },
      });
    }

    return NextResponse.json({ success: true, quizResult }, { status: 201 });
  } catch (error) {
    console.error("Error saving quiz result:", error);
    return NextResponse.json(
      { error: "Failed to save quiz result" },
      { status: 500 }
    );
  }
}
