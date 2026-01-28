'use client';

import { useState, useRef, useEffect, useCallback } from 'react';

interface Message {
  role: 'user' | 'assistant';
  content: string;
}

interface ChatWidgetProps {
  lessonContext: string;
}

// Maximum message length to prevent abuse
const MAX_MESSAGE_LENGTH = 5000;

// Maximum number of messages to keep in history (prevents unbounded memory growth)
const MAX_MESSAGE_HISTORY = 100;

// Validate text is a string (for type safety)
function validateText(text: unknown): string {
  if (typeof text !== 'string') return '';
  return text;
}

export default function ChatWidget({ lessonContext }: ChatWidgetProps) {
  const [isOpen, setIsOpen] = useState(false);
  const [messages, setMessages] = useState<Message[]>([]);
  const [input, setInput] = useState('');
  const [isLoading, setIsLoading] = useState(false);
  const messagesEndRef = useRef<HTMLDivElement>(null);
  const apiUrl = process.env.NEXT_PUBLIC_API_URL;

  const scrollToBottom = () => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  };

  useEffect(() => {
    scrollToBottom();
  }, [messages]);

  const handleSubmit = useCallback(async (e: React.FormEvent) => {
    e.preventDefault();
    
    const trimmedInput = input.trim();
    if (!trimmedInput || isLoading) return;

    // Validate input length
    if (trimmedInput.length > MAX_MESSAGE_LENGTH) {
      setMessages((prev) => {
        const updated = [
          ...prev,
          {
            role: 'assistant' as const,
            content: `Message is too long. Please limit your message to ${MAX_MESSAGE_LENGTH} characters.`,
          },
        ];
        return updated.length > MAX_MESSAGE_HISTORY 
          ? updated.slice(-MAX_MESSAGE_HISTORY) 
          : updated;
      });
      return;
    }

    const userMessage: Message = { role: 'user', content: trimmedInput };
    setMessages((prev) => {
      const updated = [...prev, userMessage];
      // Trim to max history to prevent unbounded memory growth
      return updated.length > MAX_MESSAGE_HISTORY 
        ? updated.slice(-MAX_MESSAGE_HISTORY) 
        : updated;
    });
    setInput('');
    setIsLoading(true);

    let timeoutId: ReturnType<typeof setTimeout> | null = null;

    try {
      if (!apiUrl) {
        setMessages((prev) => {
          const updated = [
            ...prev,
            {
              role: 'assistant' as const,
              content: 'Chat service is not configured. Set NEXT_PUBLIC_API_URL and try again.',
            },
          ];
          return updated.length > MAX_MESSAGE_HISTORY 
            ? updated.slice(-MAX_MESSAGE_HISTORY) 
            : updated;
        });
        return;
      }

      const controller = new AbortController();
      timeoutId = setTimeout(() => controller.abort(), 30000); // 30s timeout

      const response = await fetch(`${apiUrl}/api/chat`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({
          message: trimmedInput,
          lesson_context: lessonContext,
        }),
        signal: controller.signal,
      });

      if (!response.ok) {
        const errorText = await response.text().catch(() => 'Unknown error');
        throw new Error(`Failed to get response: ${response.status} - ${errorText}`);
      }

      const data = await response.json();
      
      // Validate response structure and sanitize content
      const responseContent = data?.response;
      if (typeof responseContent !== 'string') {
        throw new Error('Invalid response format from server');
      }

      const assistantMessage: Message = {
        role: 'assistant',
        content: responseContent,
      };
      setMessages((prev) => {
        const updated = [...prev, assistantMessage];
        return updated.length > MAX_MESSAGE_HISTORY 
          ? updated.slice(-MAX_MESSAGE_HISTORY) 
          : updated;
      });
    } catch (error) {
      console.error('Error sending message:', error);
      
      let errorContent = 'Sorry, I encountered an error. Please try again.';
      if (error instanceof Error) {
        if (error.name === 'AbortError') {
          errorContent = 'Request timed out. The AI service is taking too long. Please try again.';
        } else if (error.message.includes('Failed to fetch') || error.message.includes('NetworkError')) {
          errorContent = 'Network error. Please check your internet connection and try again.';
        } else if (error.message.includes('429')) {
          errorContent = 'Too many requests. Please wait a moment before trying again.';
        } else if (error.message.includes('503') || error.message.includes('500')) {
          errorContent = 'The AI service is temporarily unavailable. Please try again in a moment.';
        }
      }
      
      const errorMessage: Message = {
        role: 'assistant',
        content: errorContent,
      };
      setMessages((prev) => {
        const updated = [...prev, errorMessage];
        return updated.length > MAX_MESSAGE_HISTORY 
          ? updated.slice(-MAX_MESSAGE_HISTORY) 
          : updated;
      });
    } finally {
      if (timeoutId) {
        clearTimeout(timeoutId);
      }
      setIsLoading(false);
    }
  }, [input, isLoading, apiUrl, lessonContext]);

  return (
    <>
      {!isOpen && (
        <button
          onClick={() => setIsOpen(true)}
          className="fixed bottom-4 right-4 sm:bottom-6 sm:right-6 bg-[color:var(--accent)] text-white p-4 rounded-full shadow-lg hover:bg-[color:var(--accent-strong)] transition-all hover:scale-105 z-50"
          aria-label="Open AI Teacher Chat"
        >
          <svg
            className="w-6 h-6"
            fill="none"
            stroke="currentColor"
            viewBox="0 0 24 24"
          >
            <path
              strokeLinecap="round"
              strokeLinejoin="round"
              strokeWidth={2}
              d="M8 10h.01M12 10h.01M16 10h.01M9 16H5a2 2 0 01-2-2V6a2 2 0 012-2h14a2 2 0 012 2v8a2 2 0 01-2 2h-5l-5 5v-5z"
            />
          </svg>
        </button>
      )}

      {isOpen && (
        <div className="fixed bottom-4 right-4 sm:bottom-6 sm:right-6 w-[calc(100%-2rem)] max-w-sm sm:max-w-md h-[70vh] max-h-[640px] bg-white/95 rounded-2xl border border-[color:var(--border)] shadow-2xl backdrop-blur flex flex-col z-50">
          <div className="bg-[linear-gradient(120deg,_#1f5f54,_#11443b)] text-white p-4 rounded-t-2xl flex items-center justify-between">
            <div className="flex items-center gap-2">
              <svg
                className="w-5 h-5"
                fill="currentColor"
                viewBox="0 0 20 20"
              >
                <path d="M10 9a3 3 0 100-6 3 3 0 000 6zm-7 9a7 7 0 1114 0H3z" />
              </svg>
              <span className="font-semibold">AI Teacher</span>
            </div>
            <button
              onClick={() => setIsOpen(false)}
              className="text-white hover:text-gray-200 transition-colors"
              aria-label="Close chat"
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
                  d="M6 18L18 6M6 6l12 12"
                />
              </svg>
            </button>
          </div>

          <div className="flex-1 overflow-y-auto p-4 space-y-4">
            {messages.length === 0 && (
              <div className="text-center text-gray-500 mt-8">
                <p className="text-sm">
                  Ask me anything about Smart Money Concepts!
                </p>
                <p className="text-xs mt-2">
                  I&apos;m here to help you understand the lesson material.
                </p>
              </div>
            )}

            {messages.map((message, index) => (
              <div
                key={index}
                className={`flex ${
                  message.role === 'user' ? 'justify-end' : 'justify-start'
                }`}
              >
                <div
                  className={`max-w-[80%] rounded-lg px-4 py-2 ${
                    message.role === 'user'
                      ? 'bg-[color:var(--accent)] text-white'
                      : 'bg-[color:var(--surface-muted)] text-[color:var(--foreground)]'
                  }`}
                >
                    {/* Use regular text content - React automatically escapes HTML for XSS protection */}
                  <p className="text-sm whitespace-pre-wrap">
                    {validateText(message.content)}
                  </p>
                </div>
              </div>
            ))}

            {isLoading && (
              <div className="flex justify-start">
              <div className="bg-[color:var(--surface-muted)] rounded-lg px-4 py-2">
                <div className="flex space-x-2">
                  <div className="w-2 h-2 bg-gray-400 rounded-full animate-bounce"></div>
                    <div className="w-2 h-2 bg-gray-400 rounded-full animate-bounce" style={{ animationDelay: '0.1s' }}></div>
                    <div className="w-2 h-2 bg-gray-400 rounded-full animate-bounce" style={{ animationDelay: '0.2s' }}></div>
                  </div>
                </div>
              </div>
            )}

            <div ref={messagesEndRef} />
          </div>

          <form onSubmit={handleSubmit} className="border-t border-[color:var(--border)] p-4">
            <div className="flex gap-2">
              <input
                type="text"
                value={input}
                onChange={(e) => setInput(e.target.value)}
                placeholder="Type your question..."
                className="flex-1 px-3 py-2 border border-[color:var(--border)] rounded-lg focus:outline-none focus:ring-2 focus:ring-[color:var(--ring)] text-sm"
                disabled={isLoading}
              />
              <button
                type="submit"
                disabled={!input.trim() || isLoading}
                className="bg-[color:var(--accent)] text-white px-4 py-2 rounded-lg hover:bg-[color:var(--accent-strong)] transition-colors disabled:bg-gray-300 disabled:cursor-not-allowed"
                aria-label="Send message"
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
                    d="M12 19l9 2-9-18-9 18 9-2zm0 0v-8"
                  />
                </svg>
              </button>
            </div>
          </form>
        </div>
      )}
    </>
  );
}
