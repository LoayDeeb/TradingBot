'use client';

import { useState } from 'react';
import { useRouter } from 'next/navigation';
import Link from 'next/link';

export default function RegisterPage() {
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [name, setName] = useState('');
  const [error, setError] = useState('');
  const [isLoading, setIsLoading] = useState(false);
  const router = useRouter();

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError('');
    setIsLoading(true);

    try {
      const response = await fetch('/api/register', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({ email, password, name }),
      });

      const data = await response.json();

      if (!response.ok) {
        setError(data.error || 'Registration failed');
      } else {
        router.push('/login?registered=true');
      }
    } catch (error) {
      setError('An error occurred. Please try again.');
      console.error('Registration error:', error);
    } finally {
      setIsLoading(false);
    }
  };

  return (
    <div className="min-h-screen flex items-center justify-center py-12 px-4 sm:px-6 lg:px-8">
      <div className="w-full max-w-md space-y-8 glass-card-elevated rounded-2xl p-8 fade-up">
        <div className="text-center space-y-2">
          <h2 className="text-3xl font-semibold font-display gradient-text">
            Create your account
          </h2>
          <p className="text-sm text-[color:var(--foreground-muted)]">
            Or{' '}
            <Link href="/login" className="font-medium text-[color:var(--accent-light)] hover:text-[color:var(--accent)] transition-colors">
              sign in to existing account
            </Link>
          </p>
        </div>
        <form className="space-y-6" onSubmit={handleSubmit}>
          {error && (
            <div className="rounded-lg bg-[color:var(--bear)]/10 border border-[color:var(--bear)]/30 p-4">
              <p className="text-sm text-[color:var(--bear)]">{error}</p>
            </div>
          )}
          <div className="space-y-4">
            <div>
              <label htmlFor="name" className="block text-sm font-medium text-[color:var(--foreground-muted)] mb-1.5">
                Name <span className="text-[color:var(--foreground-subtle)]">(optional)</span>
              </label>
              <input
                id="name"
                name="name"
                type="text"
                autoComplete="name"
                className="w-full px-4 py-3 rounded-lg bg-[color:var(--surface)] border border-[color:var(--border)] text-[color:var(--foreground)] placeholder-[color:var(--foreground-subtle)] focus:outline-none focus:ring-2 focus:ring-[color:var(--primary)]/50 focus:border-[color:var(--primary)] transition-all"
                placeholder="Your name"
                value={name}
                onChange={(e) => setName(e.target.value)}
                disabled={isLoading}
              />
            </div>
            <div>
              <label htmlFor="email-address" className="block text-sm font-medium text-[color:var(--foreground-muted)] mb-1.5">
                Email address
              </label>
              <input
                id="email-address"
                name="email"
                type="email"
                autoComplete="email"
                required
                className="w-full px-4 py-3 rounded-lg bg-[color:var(--surface)] border border-[color:var(--border)] text-[color:var(--foreground)] placeholder-[color:var(--foreground-subtle)] focus:outline-none focus:ring-2 focus:ring-[color:var(--primary)]/50 focus:border-[color:var(--primary)] transition-all"
                placeholder="you@example.com"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                disabled={isLoading}
              />
            </div>
            <div>
              <label htmlFor="password" className="block text-sm font-medium text-[color:var(--foreground-muted)] mb-1.5">
                Password
              </label>
              <input
                id="password"
                name="password"
                type="password"
                autoComplete="new-password"
                required
                minLength={6}
                className="w-full px-4 py-3 rounded-lg bg-[color:var(--surface)] border border-[color:var(--border)] text-[color:var(--foreground)] placeholder-[color:var(--foreground-subtle)] focus:outline-none focus:ring-2 focus:ring-[color:var(--primary)]/50 focus:border-[color:var(--primary)] transition-all"
                placeholder="Min 6 characters"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                disabled={isLoading}
              />
            </div>
          </div>

          <div>
            <button
              type="submit"
              disabled={isLoading}
              className="btn-primary w-full flex justify-center disabled:opacity-50 disabled:cursor-not-allowed disabled:transform-none"
            >
              {isLoading ? 'Creating account...' : 'Create account'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
