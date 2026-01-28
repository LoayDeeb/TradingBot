import { redirect } from "next/navigation";
import { auth } from "@/auth";
import { prisma } from "@/lib/prisma";
import Link from "next/link";

export const dynamic = 'force-dynamic';

export default async function LessonsPage() {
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

  const modules = await prisma.module.findMany({
    orderBy: { order: "asc" },
    include: {
      lessons: {
        orderBy: { order: "asc" },
        include: {
          progress: {
            where: { userId: user.id },
          },
        },
      },
    },
  });

  const userProgress = await prisma.userProgress.findMany({
    where: { userId: user.id },
  });

  const completedLessonIds = new Set(
    userProgress.filter((p) => p.completed).map((p) => p.lessonId)
  );

  const allLessons = modules.flatMap((m) => m.lessons);
  const totalLessons = allLessons.length;
  const completedCount = allLessons.filter((l) =>
    completedLessonIds.has(l.id)
  ).length;
  const progressPercent =
    totalLessons > 0 ? Math.round((completedCount / totalLessons) * 100) : 0;

  function isLessonUnlocked(
    moduleOrder: number,
    lessonOrder: number
  ): boolean {
    if (moduleOrder === 1 && lessonOrder === 1) {
      return true;
    }

    const currentModule = modules.find((m) => m.order === moduleOrder);
    if (!currentModule) return false;

    if (lessonOrder === 1) {
      const previousModule = modules.find((m) => m.order === moduleOrder - 1);
      if (!previousModule) return false;

      const allPreviousCompleted = previousModule.lessons.every((l) =>
        completedLessonIds.has(l.id)
      );
      return allPreviousCompleted;
    }

    const previousLesson = currentModule.lessons.find(
      (l) => l.order === lessonOrder - 1
    );
    if (!previousLesson) return false;

    return completedLessonIds.has(previousLesson.id);
  }

  return (
    <div className="min-h-screen pt-24 pb-20">
      <div className="max-w-6xl mx-auto px-4 sm:px-6 lg:px-8">
        {/* Header Section */}
        <div className="mb-12 fade-up">
          <div className="flex items-center gap-2 mb-4">
            <div className="w-1 h-6 bg-gradient-to-b from-[color:var(--primary)] to-[color:var(--accent)] rounded-full" />
            <span className="text-sm font-mono uppercase tracking-wider text-[color:var(--foreground-subtle)]">
              Your Learning Path
            </span>
          </div>
          <h1 className="font-display text-4xl sm:text-5xl lg:text-6xl font-bold text-[color:var(--foreground)] mb-4">
            SMC Trading
            <span className="block gradient-text mt-1">Mastery Course</span>
          </h1>
          <p className="text-lg text-[color:var(--foreground-muted)] max-w-2xl">
            Progress through our structured curriculum, from foundational concepts to advanced institutional strategies
          </p>
        </div>

        {/* Progress Card */}
        <div className="glass-card-elevated rounded-3xl p-8 sm:p-10 mb-12 fade-up-delay-1 hover-lift">
          <div className="flex flex-col lg:flex-row items-start lg:items-center gap-8">
            {/* Circular Progress */}
            <div className="relative flex-shrink-0">
              <svg className="w-32 h-32 sm:w-40 sm:h-40 transform -rotate-90" viewBox="0 0 160 160">
                {/* Background Circle */}
                <circle
                  cx="80"
                  cy="80"
                  r="70"
                  fill="none"
                  stroke="rgba(75, 85, 99, 0.2)"
                  strokeWidth="12"
                />
                {/* Progress Circle */}
                <circle
                  cx="80"
                  cy="80"
                  r="70"
                  fill="none"
                  stroke="url(#progressGradient)"
                  strokeWidth="12"
                  strokeLinecap="round"
                  strokeDasharray={`${(progressPercent / 100) * 440} 440`}
                  className="transition-all duration-1000 ease-out"
                  style={{ filter: 'drop-shadow(0 0 8px var(--primary-glow))' }}
                />
                <defs>
                  <linearGradient id="progressGradient" x1="0%" y1="0%" x2="100%" y2="100%">
                    <stop offset="0%" stopColor="var(--primary)" />
                    <stop offset="100%" stopColor="var(--accent)" />
                  </linearGradient>
                </defs>
              </svg>
              <div className="absolute inset-0 flex items-center justify-center">
                <div className="text-center">
                  <div className="font-display text-3xl sm:text-4xl font-bold gradient-text">
                    {progressPercent}%
                  </div>
                  <div className="text-xs text-[color:var(--foreground-subtle)] mt-1">
                    Complete
                  </div>
                </div>
              </div>
            </div>

            {/* Progress Details */}
            <div className="flex-1 w-full">
              <h2 className="font-display text-2xl sm:text-3xl font-semibold text-[color:var(--foreground)] mb-4">
                Overall Progress
              </h2>
              <div className="grid sm:grid-cols-3 gap-4 mb-6">
                <div className="glass-card-subtle rounded-2xl p-4">
                  <div className="text-[color:var(--foreground-subtle)] text-sm mb-1">Total Lessons</div>
                  <div className="font-mono text-2xl font-bold text-[color:var(--foreground)]">{totalLessons}</div>
                </div>
                <div className="glass-card-subtle rounded-2xl p-4 glow-primary">
                  <div className="text-[color:var(--foreground-subtle)] text-sm mb-1">Completed</div>
                  <div className="font-mono text-2xl font-bold gradient-text">{completedCount}</div>
                </div>
                <div className="glass-card-subtle rounded-2xl p-4">
                  <div className="text-[color:var(--foreground-subtle)] text-sm mb-1">Remaining</div>
                  <div className="font-mono text-2xl font-bold text-[color:var(--foreground)]">{totalLessons - completedCount}</div>
                </div>
              </div>
              <div className="relative h-3 bg-[color:var(--background-elevated)] rounded-full overflow-hidden progress-bar">
                <div
                  className="h-full bg-gradient-to-r from-[color:var(--primary)] to-[color:var(--accent)] rounded-full transition-all duration-1000 ease-out"
                  style={{ width: `${progressPercent}%` }}
                />
              </div>
            </div>
          </div>
        </div>

        {/* Modules */}
        <div className="space-y-8">
          {modules.map((module, moduleIndex) => {
            const moduleLessons = module.lessons;
            const completedInModule = moduleLessons.filter((l) =>
              completedLessonIds.has(l.id)
            ).length;
            const moduleProgress = moduleLessons.length > 0
              ? Math.round((completedInModule / moduleLessons.length) * 100)
              : 0;

            return (
              <div
                key={module.id}
                className="glass-card rounded-3xl overflow-hidden fade-up"
                style={{
                  animationDelay: `${Math.min(moduleIndex + 2, 4) * 0.1}s`,
                }}
              >
                {/* Module Header */}
                <div className="relative bg-gradient-to-br from-[color:var(--primary)] via-[color:var(--accent)] to-[color:var(--primary)] p-8">
                  {/* Decorative Pattern */}
                  <div className="absolute inset-0 opacity-10">
                    <div className="absolute inset-0" style={{
                      backgroundImage: `url("data:image/svg+xml,%3Csvg width='60' height='60' viewBox='0 0 60 60' xmlns='http://www.w3.org/2000/svg'%3E%3Cg fill='none' fill-rule='evenodd'%3E%3Cg fill='%23ffffff' fill-opacity='1'%3E%3Cpath d='M36 34v-4h-2v4h-4v2h4v4h2v-4h4v-2h-4zm0-30V0h-2v4h-4v2h4v4h2V6h4V4h-4zM6 34v-4H4v4H0v2h4v4h2v-4h4v-2H6zM6 4V0H4v4H0v2h4v4h2V6h4V4H6z'/%3E%3C/g%3E%3C/g%3E%3C/svg%3E")`,
                    }} />
                  </div>

                  <div className="relative flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4">
                    <div className="flex-1">
                      <div className="flex items-center gap-3 mb-2">
                        <span className="inline-flex items-center justify-center w-10 h-10 rounded-xl bg-white/20 backdrop-blur-sm border border-white/30 text-white font-bold font-mono">
                          {module.order}
                        </span>
                        <h2 className="font-display text-2xl sm:text-3xl font-bold text-white">
                          {module.title}
                        </h2>
                      </div>
                      {module.description && (
                        <p className="text-white/90 text-sm sm:text-base mt-2 ml-13">
                          {module.description}
                        </p>
                      )}
                    </div>

                    <div className="flex flex-col items-end gap-2">
                      <div className="text-right">
                        <div className="font-mono text-2xl font-bold text-white">
                          {moduleProgress}%
                        </div>
                        <div className="text-xs text-white/80 mt-0.5">
                          {completedInModule} of {moduleLessons.length}
                        </div>
                      </div>
                    </div>
                  </div>

                  {/* Module Progress Bar */}
                  <div className="mt-4 h-2 bg-white/20 rounded-full overflow-hidden">
                    <div
                      className="h-full bg-white rounded-full transition-all duration-1000 ease-out"
                      style={{ width: `${moduleProgress}%` }}
                    />
                  </div>
                </div>

                {/* Lessons List */}
                <div className="p-6 space-y-3">
                  {moduleLessons.map((lesson, lessonIndex) => {
                    const isCompleted = completedLessonIds.has(lesson.id);
                    const isUnlocked = isLessonUnlocked(
                      module.order,
                      lesson.order
                    );

                    return (
                      <div
                        key={lesson.id}
                        className={`group relative rounded-2xl transition-all duration-300 ${
                          !isUnlocked
                            ? "opacity-60"
                            : "hover:scale-[1.02]"
                        }`}
                      >
                        <div className={`glass-card-subtle rounded-2xl p-5 ${
                          isUnlocked && "hover:glass-card"
                        }`}>
                          <div className="flex items-center gap-4">
                            {/* Status Icon */}
                            <div
                              className={`flex-shrink-0 w-12 h-12 rounded-xl flex items-center justify-center font-bold transition-all duration-300 ${
                                isCompleted
                                  ? "bg-gradient-to-br from-[color:var(--bull)] to-emerald-600 text-white glow-bull scale-in"
                                  : isUnlocked
                                  ? "bg-gradient-to-br from-[color:var(--primary)] to-[color:var(--accent)] text-white glow-primary"
                                  : "bg-[color:var(--background-elevated)] text-[color:var(--foreground-subtle)] border border-[color:var(--border)]"
                              }`}
                            >
                              {isCompleted ? (
                                <svg
                                  className="w-6 h-6"
                                  fill="currentColor"
                                  viewBox="0 0 20 20"
                                >
                                  <path
                                    fillRule="evenodd"
                                    d="M16.707 5.293a1 1 0 010 1.414l-8 8a1 1 0 01-1.414 0l-4-4a1 1 0 011.414-1.414L8 12.586l7.293-7.293a1 1 0 011.414 0z"
                                    clipRule="evenodd"
                                  />
                                </svg>
                              ) : isUnlocked ? (
                                <span className="font-mono text-lg">
                                  {lesson.order}
                                </span>
                              ) : (
                                <svg
                                  className="w-5 h-5"
                                  fill="currentColor"
                                  viewBox="0 0 20 20"
                                >
                                  <path
                                    fillRule="evenodd"
                                    d="M5 9V7a5 5 0 0110 0v2a2 2 0 012 2v5a2 2 0 01-2 2H5a2 2 0 01-2-2v-5a2 2 0 012-2zm8-2v2H7V7a3 3 0 016 0z"
                                    clipRule="evenodd"
                                  />
                                </svg>
                              )}
                            </div>

                            {/* Lesson Info */}
                            <div className="flex-1 min-w-0">
                              {isUnlocked ? (
                                <Link
                                  href={`/lessons/${lesson.id}`}
                                  className="block"
                                >
                                  <h3 className="font-display text-lg sm:text-xl font-semibold text-[color:var(--foreground)] group-hover:gradient-text transition-all duration-300 truncate">
                                    {lesson.title}
                                  </h3>
                                  {isCompleted && (
                                    <p className="text-sm text-[color:var(--bull)] mt-1 flex items-center gap-1">
                                      <svg className="w-4 h-4" fill="currentColor" viewBox="0 0 20 20">
                                        <path d="M9 2a1 1 0 000 2h2a1 1 0 100-2H9z" />
                                        <path fillRule="evenodd" d="M4 5a2 2 0 012-2 3 3 0 003 3h2a3 3 0 003-3 2 2 0 012 2v11a2 2 0 01-2 2H6a2 2 0 01-2-2V5zm9.707 5.707a1 1 0 00-1.414-1.414L9 12.586l-1.293-1.293a1 1 0 00-1.414 1.414l2 2a1 1 0 001.414 0l4-4z" clipRule="evenodd" />
                                      </svg>
                                      Completed
                                    </p>
                                  )}
                                </Link>
                              ) : (
                                <>
                                  <h3 className="font-display text-lg sm:text-xl font-semibold text-[color:var(--foreground-subtle)] truncate">
                                    {lesson.title}
                                  </h3>
                                  <p className="text-sm text-[color:var(--foreground-subtle)] mt-1 flex items-center gap-1">
                                    <svg className="w-4 h-4" fill="currentColor" viewBox="0 0 20 20">
                                      <path fillRule="evenodd" d="M5 9V7a5 5 0 0110 0v2a2 2 0 012 2v5a2 2 0 01-2 2H5a2 2 0 01-2-2v-5a2 2 0 012-2zm8-2v2H7V7a3 3 0 016 0z" clipRule="evenodd" />
                                    </svg>
                                    Complete previous lessons to unlock
                                  </p>
                                </>
                              )}
                            </div>

                            {/* Action Button */}
                            {isUnlocked && (
                              <Link
                                href={`/lessons/${lesson.id}`}
                                className={`flex-shrink-0 px-6 py-3 rounded-xl font-semibold text-sm transition-all duration-300 ${
                                  isCompleted
                                    ? "glass-card-subtle text-[color:var(--foreground)] hover:glass-card"
                                    : "btn-primary"
                                }`}
                              >
                                {isCompleted ? "Review" : "Start"}
                                <svg className="w-4 h-4 ml-2 inline-block" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M9 5l7 7-7 7" />
                                </svg>
                              </Link>
                            )}
                          </div>
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}
