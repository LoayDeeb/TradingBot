import { redirect } from "next/navigation";
import { auth } from "@/auth";
import { prisma } from "@/lib/prisma";
import ReactMarkdown from "react-markdown";
import rehypeSanitize from "rehype-sanitize";
import Link from "next/link";
import QuizSection from "./QuizSection";
import ChatWidget from "@/components/ChatWidget";

export const dynamic = 'force-dynamic';

/**
 * Validate and sanitize video URLs to prevent XSS/injection attacks.
 * Only allows trusted video hosting domains.
 */
function getSafeVideoUrl(url: string | null): string | null {
  if (!url) return null;

  try {
    const parsed = new URL(url);
    
    // Only allow HTTPS for security
    if (parsed.protocol !== 'https:') {
      console.warn(`Blocked non-HTTPS video URL: ${url}`);
      return null;
    }

    // Allowlist of trusted video hosting domains
    const trustedDomains = [
      'www.youtube.com',
      'youtube.com',
      'www.youtube-nocookie.com',
      'youtube-nocookie.com',
      'player.vimeo.com',
      'vimeo.com',
      'www.loom.com',
      'loom.com',
    ];

    if (!trustedDomains.includes(parsed.hostname)) {
      console.warn(`Blocked untrusted video domain: ${parsed.hostname}`);
      return null;
    }

    return url;
  } catch {
    console.warn(`Invalid video URL format: ${url}`);
    return null;
  }
}

interface LessonPageProps {
  params: Promise<{ id: string }>;
}

export default async function LessonPage({ params }: LessonPageProps) {
  const { id } = await params;
  
  const session = await auth();

  if (!session?.user?.email) {
    redirect("/login");
  }

  const user = await prisma.user.findUnique({
    where: { email: session.user.email },
  });

  if (!user) {
    redirect("/login");
  }

  const lesson = await prisma.lesson.findUnique({
    where: { id },
    include: {
      module: true,
      progress: {
        where: { userId: user.id },
      },
      quizQuestions: {
        orderBy: { order: "asc" },
      },
    },
  });

  if (!lesson) {
    redirect("/lessons");
  }

  const hasQuiz = lesson.quizQuestions.length > 0;

  // Use upsert to atomically create or update progress, avoiding race conditions
  // when the same user opens the lesson in multiple tabs simultaneously
  // For lessons without quizzes, mark as completed; for lessons with quizzes,
  // only mark completed when the quiz is passed (handled by quiz-results API)
  const progress = await prisma.userProgress.upsert({
    where: {
      userId_lessonId: {
        userId: user.id,
        lessonId: lesson.id,
      },
    },
    create: {
      userId: user.id,
      lessonId: lesson.id,
      completed: !hasQuiz,
      completedAt: hasQuiz ? null : new Date(),
    },
    update: hasQuiz
      ? {} // Don't overwrite progress for quiz lessons
      : {
          // For non-quiz lessons, ensure they're marked completed
          completed: true,
          completedAt: new Date(),
        },
  });

  const allLessonsInModule = await prisma.lesson.findMany({
    where: { moduleId: lesson.moduleId },
    orderBy: { order: "asc" },
  });

  const currentIndex = allLessonsInModule.findIndex((l) => l.id === lesson.id);
  const previousLesson = currentIndex > 0 ? allLessonsInModule[currentIndex - 1] : null;
  const nextLesson = currentIndex < allLessonsInModule.length - 1 ? allLessonsInModule[currentIndex + 1] : null;

  const lessonContext = `Module: ${lesson.module.title}, Lesson: ${lesson.title}. Content: ${lesson.content.substring(0, 500)}...`;

  const isCompleted = progress.completed;
  const statusLabel = isCompleted ? "Completed" : hasQuiz ? "In progress" : "Viewed";

  return (
    <div className="min-h-screen">
      <ChatWidget lessonContext={lessonContext} />
      <div className="max-w-4xl mx-auto px-4 py-10 sm:py-12">
        <div className="mb-6">
          <Link
            href="/lessons"
            className="text-[color:var(--accent)] hover:text-[color:var(--accent-strong)] text-sm font-medium inline-flex items-center gap-1"
          >
            <svg
              className="w-4 h-4"
              fill="none"
              stroke="currentColor"
              viewBox="0 0 24 24"
            >
              <path
                strokeLinecap="round"
                strokeLinejoin="round"
                strokeWidth={2}
                d="M15 19l-7-7 7-7"
              />
            </svg>
            Back to Lessons
          </Link>
        </div>

        <div className="bg-white/90 rounded-2xl border border-[color:var(--border)] shadow-sm overflow-hidden">
          <div className="bg-gradient-to-r from-[color:var(--accent)] to-[color:var(--accent-strong)] px-8 py-6">
            <div className="text-white/80 text-sm font-medium mb-2">
              Module {lesson.module.order}: {lesson.module.title}
            </div>
            <h1 className="text-3xl font-bold text-white mb-2">
              {lesson.title}
            </h1>
            <div className="flex flex-wrap items-center gap-2 text-white/80 text-sm">
              <span>Lesson {lesson.order}</span>
              <span className="text-white/60">|</span>
              <span className="inline-flex items-center gap-1">
                {isCompleted ? (
                  <svg
                    className="w-4 h-4"
                    fill="currentColor"
                    viewBox="0 0 20 20"
                  >
                    <path
                      fillRule="evenodd"
                      d="M16.707 5.293a1 1 0 010 1.414l-8 8a1 1 0 01-1.414 0l-4-4a1 1 0 011.414-1.414L8 12.586l7.293-7.293a1 1 0 011.414 0z"
                      clipRule="evenodd"
                    />
                  </svg>
                ) : (
                  <svg
                    className="w-4 h-4"
                    fill="currentColor"
                    viewBox="0 0 20 20"
                  >
                    <path d="M10 18a8 8 0 100-16 8 8 0 000 16zm1-11V6a1 1 0 10-2 0v3c0 .265.105.52.293.707l2 2a1 1 0 101.414-1.414l-1.707-1.707z" />
                  </svg>
                )}
                {statusLabel}
              </span>
            </div>
          </div>

          {(() => {
            const safeVideoUrl = getSafeVideoUrl(lesson.videoUrl);
            return safeVideoUrl ? (
              <div className="aspect-video bg-black">
                <iframe
                  src={safeVideoUrl}
                  title={lesson.title}
                  className="w-full h-full"
                  allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture"
                  allowFullScreen
                  referrerPolicy="strict-origin-when-cross-origin"
                  sandbox="allow-scripts allow-same-origin allow-presentation"
                />
              </div>
            ) : null;
          })()}

          <div className="px-8 py-8">
            <div className="prose prose-lg max-w-none">
              <ReactMarkdown rehypePlugins={[rehypeSanitize]}>
                {lesson.content}
              </ReactMarkdown>
            </div>
          </div>

          {lesson.quizQuestions.length > 0 && (
            <div className="border-t border-[color:var(--border)] px-8 py-8">
              <QuizSection
                lessonId={lesson.id}
                questions={lesson.quizQuestions}
              />
            </div>
          )}

          <div className="border-t border-[color:var(--border)] px-8 py-6 bg-[color:var(--surface-muted)]">
            <div className="flex items-center justify-between">
              {previousLesson ? (
                <Link
                  href={`/lessons/${previousLesson.id}`}
                  className="inline-flex items-center gap-2 px-4 py-2 text-sm font-medium text-[color:var(--foreground)] bg-white border border-[color:var(--border)] rounded-lg hover:bg-white/70 transition-colors"
                >
                  <svg
                    className="w-5 h-5"
                    fill="none"
                    stroke="currentColor"
                    viewBox="0 0 24 24"
                  >
                    <path
                      strokeLinecap="round"
                      strokeLinejoin="round"
                      strokeWidth={2}
                      d="M15 19l-7-7 7-7"
                    />
                  </svg>
                  Previous Lesson
                </Link>
              ) : (
                <div />
              )}

              {nextLesson ? (
                <Link
                  href={`/lessons/${nextLesson.id}`}
                  className="inline-flex items-center gap-2 px-4 py-2 text-sm font-medium text-white bg-[color:var(--accent)] rounded-lg hover:bg-[color:var(--accent-strong)] transition-colors"
                >
                  Next Lesson
                  <svg
                    className="w-5 h-5"
                    fill="none"
                    stroke="currentColor"
                    viewBox="0 0 24 24"
                  >
                    <path
                      strokeLinecap="round"
                      strokeLinejoin="round"
                      strokeWidth={2}
                      d="M9 5l7 7-7 7"
                    />
                  </svg>
                </Link>
              ) : (
                <Link
                  href="/lessons"
                  className="inline-flex items-center gap-2 px-4 py-2 text-sm font-medium text-white bg-emerald-600 rounded-lg hover:bg-emerald-700 transition-colors"
                >
                  <svg
                    className="w-5 h-5"
                    fill="currentColor"
                    viewBox="0 0 20 20"
                  >
                    <path
                      fillRule="evenodd"
                      d="M16.707 5.293a1 1 0 010 1.414l-8 8a1 1 0 01-1.414 0l-4-4a1 1 0 011.414-1.414L8 12.586l7.293-7.293a1 1 0 011.414 0z"
                      clipRule="evenodd"
                    />
                  </svg>
                  Complete Module
                </Link>
              )}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
