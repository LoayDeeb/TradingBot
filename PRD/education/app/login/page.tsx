'use client';

import { useState } from 'react';
import { signIn } from 'next-auth/react';
import { useRouter } from 'next/navigation';
import Link from 'next/link';

export default function LoginPage() {
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [isLoading, setIsLoading] = useState(false);
  const router = useRouter();

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError('');
    setIsLoading(true);

    try {
      const result = await signIn('credentials', {
        email,
        password,
        redirect: false,
      });

      if (result?.error) {
        setError('Invalid email or password');
      } else if (result?.ok) {
        router.push('/lessons');
        router.refresh();
      }
    } catch (error) {
      setError('An error occurred. Please try again.');
      console.error('Login error:', error);
    } finally {
      setIsLoading(false);
    }
  };

  return (
    <div className="min-h-screen flex items-center justify-center py-12 px-4 sm:px-6 lg:px-8">
      <div className="w-full max-w-md space-y-8 glass-card-elevated rounded-2xl p-8 fade-up">
        <div className="text-center space-y-2">
          <h2 className="text-3xl font-semibold font-display gradient-text">
            Sign in to your account
          </h2>
          <p className="text-sm text-[color:var(--foreground-muted)]">
            Or{' '}
            <Link href="/register" className="font-medium text-[color:var(--accent-light)] hover:text-[color:var(--accent)] transition-colors">
              create a new account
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
                autoComplete="current-password"
                required
                className="w-full px-4 py-3 rounded-lg bg-[color:var(--surface)] border border-[color:var(--border)] text-[color:var(--foreground)] placeholder-[color:var(--foreground-subtle)] focus:outline-none focus:ring-2 focus:ring-[color:var(--primary)]/50 focus:border-[color:var(--primary)] transition-all"
                placeholder="Enter your password"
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
              {isLoading ? 'Signing in...' : 'Sign in'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
