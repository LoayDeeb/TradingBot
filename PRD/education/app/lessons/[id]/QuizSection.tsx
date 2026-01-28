"use client";

import Quiz from "@/components/Quiz";
import ErrorBoundary from "@/components/ErrorBoundary";
import { useState, useMemo } from "react";

interface PrismaQuizQuestion {
  id: string;
  question: string;
  options: unknown;
  correctAnswer: string;
  explanation: string;
  order: number;
  lessonId: string;
  createdAt: Date;
  updatedAt: Date;
}

interface QuizSectionProps {
  lessonId: string;
  questions: PrismaQuizQuestion[];
}

/**
 * Safely parse quiz options from database JSON.
 * Returns an empty array if options are malformed.
 */
function parseQuizOptions(options: unknown): string[] {
  if (!options) return [];
  if (Array.isArray(options)) {
    // Filter to only valid string options
    return options.filter(
      (opt): opt is string => typeof opt === "string" && opt.trim().length > 0
    );
  }
  // If it's a string, try to parse as JSON
  if (typeof options === "string") {
    try {
      const parsed = JSON.parse(options);
      if (Array.isArray(parsed)) {
        return parsed.filter(
          (opt): opt is string =>
            typeof opt === "string" && opt.trim().length > 0
        );
      }
    } catch {
      // Invalid JSON, return empty
      return [];
    }
  }
  return [];
}

export default function QuizSection({ lessonId, questions }: QuizSectionProps) {
  const [isSaving, setIsSaving] = useState(false);

  const handleQuizComplete = async (
    score: number,
    passed: boolean,
    answers: Record<string, string>
  ) => {
    setIsSaving(true);
    try {
      // Note: userId is not sent - the API extracts it from the session for security
      const response = await fetch("/api/quiz-results", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          lessonId,
          score,
          passed,
          answers,
        }),
      });

      if (!response.ok) {
        console.error("Failed to save quiz result");
      }
    } catch (error) {
      console.error("Error saving quiz result:", error);
    } finally {
      setIsSaving(false);
    }
  };

  // Memoize formatted questions to avoid re-parsing on every render
  const formattedQuestions = useMemo(() => {
    return questions
      .map((q) => {
        const options = parseQuizOptions(q.options);
        // Skip questions with no valid options or missing correctAnswer
        if (options.length === 0 || !q.correctAnswer) {
          console.warn(`Quiz question ${q.id} has invalid options or missing correctAnswer`);
          return null;
        }
        return {
          id: q.id,
          question: q.question || "Question text missing",
          options,
          correctAnswer: q.correctAnswer,
          explanation: q.explanation || "",
        };
      })
      .filter((q): q is NonNullable<typeof q> => q !== null);
  }, [questions]);

  if (formattedQuestions.length === 0) {
    return (
      <div className="text-center py-8 text-gray-500">
        No valid quiz questions available for this lesson.
      </div>
    );
  }

  return (
    <ErrorBoundary componentName="Quiz">
      <Quiz questions={formattedQuestions} onComplete={handleQuizComplete} />
      {isSaving && (
        <div className="text-center text-sm text-gray-600 mt-4">
          Saving your quiz results...
        </div>
      )}
    </ErrorBoundary>
  );
}
