'use client';

import { useEffect, useState } from 'react';
import ChartCanvas from '@/components/ChartCanvas';
import ErrorBoundary from '@/components/ErrorBoundary';
import { useParams } from 'next/navigation';
import Link from 'next/link';

interface WalkthroughStep {
  step_number: number;
  title: string;
  narration: string;
  candles_to_show: number;
}

interface HistoricalSetup {
  id: string;
  symbol: string;
  date: string;
  outcome: string;
  notes: string;
  priceData: Array<{
    time: string;
    open: number;
    high: number;
    low: number;
    close: number;
  }>;
}

// Validate setup ID format
// Supports both CUID format (from Prisma auto-generation) and legacy IDs (like 'setup-001')
function isValidSetupId(id: string): boolean {
  if (!id || id.length === 0 || id.length > 50) return false;
  
  // CUID format: starts with 'c' followed by alphanumeric characters
  const isCuid = /^c[a-z0-9]{20,30}$/i.test(id);
  // Legacy format: 'setup-' followed by digits
  const isLegacy = /^setup-\d{3}$/i.test(id);
  // Allow any alphanumeric ID with hyphens (safe characters only)
  const isSafe = /^[a-zA-Z0-9_-]+$/.test(id);
  
  return isCuid || isLegacy || isSafe;
}

export default function WalkthroughDetailPage() {
  const params = useParams();
  const id = params.id as string;

  // Validate ID format to prevent injection attacks
  const isValidId = id && typeof id === 'string' && isValidSetupId(id);

  const [setup, setSetup] = useState<HistoricalSetup | null>(null);
  const [steps, setSteps] = useState<WalkthroughStep[]>([]);
  const [currentStep, setCurrentStep] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  useEffect(() => {
    async function loadSetupAndWalkthrough() {
      try {
        setLoading(true);
        setError('');

        // Validate ID before making requests
        if (!isValidId) {
          throw new Error('Invalid setup ID format');
        }

        const setupRes = await fetch(`/api/historical-setups/${encodeURIComponent(id)}`);
        if (!setupRes.ok) {
          const errorText = await setupRes.text().catch(() => '');
          throw new Error(errorText || `Failed to load setup (${setupRes.status})`);
        }
        const setupData = await setupRes.json();
        
        // Validate setup data structure
        if (!setupData || !setupData.priceData || !Array.isArray(setupData.priceData)) {
          throw new Error('Invalid setup data format');
        }
        setSetup(setupData);

        const apiUrl = process.env.NEXT_PUBLIC_API_URL;
        if (!apiUrl) {
          throw new Error('Walkthrough service is not configured. Set NEXT_PUBLIC_API_URL.');
        }
        
        // Add timeout for walkthrough generation (60s - AI calls can take time)
        let timeoutId: ReturnType<typeof setTimeout> | null = null;
        const controller = new AbortController();
        try {
          timeoutId = setTimeout(() => controller.abort(), 60000);
          
          const walkthroughRes = await fetch(`${apiUrl}/api/walkthrough`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
              setup_id: setupData.id,
              symbol: setupData.symbol,
              date: setupData.date,
              outcome: setupData.outcome,
              notes: setupData.notes,
              price_data: setupData.priceData
            }),
            signal: controller.signal
          });

          if (!walkthroughRes.ok) {
            const errorText = await walkthroughRes.text().catch(() => '');
            throw new Error(errorText || `Failed to generate walkthrough (${walkthroughRes.status})`);
          }

          const walkthroughData = await walkthroughRes.json();
          
          // Validate walkthrough response
          if (!walkthroughData || !Array.isArray(walkthroughData.steps)) {
            throw new Error('Invalid walkthrough data format');
          }
          setSteps(walkthroughData.steps);
        } finally {
          if (timeoutId) {
            clearTimeout(timeoutId);
          }
        }
      } catch (err) {
        let errorMessage = 'Unknown error';
        if (err instanceof Error) {
          if (err.name === 'AbortError') {
            errorMessage = 'Request timed out. The walkthrough generation took too long. Please try again.';
          } else {
            errorMessage = err.message;
          }
        }
        setError(errorMessage);
      } finally {
        setLoading(false);
      }
    }

    loadSetupAndWalkthrough();
  }, [id, isValidId]);

  if (loading) {
    return (
      <div className="mx-auto max-w-6xl px-4 py-10">
        <div className="text-center">
          <div className="inline-flex items-center gap-3">
            <svg className="animate-spin h-6 w-6 text-[color:var(--accent)]" fill="none" viewBox="0 0 24 24">
              <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
              <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z" />
            </svg>
            <p className="text-lg">Generating AI-powered walkthrough...</p>
          </div>
          <p className="text-sm text-[color:var(--foreground-muted)] mt-2">This may take a few seconds</p>
        </div>
      </div>
    );
  }

  if (error || !setup) {
    return (
      <div className="mx-auto max-w-6xl px-4 py-10">
        <div className="bg-red-50 border border-red-200 rounded-2xl p-6">
          <div className="flex items-start gap-3">
            <svg className="w-6 h-6 text-red-500 flex-shrink-0 mt-0.5" fill="none" viewBox="0 0 24 24" stroke="currentColor">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M12 8v4m0 4h.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z" />
            </svg>
            <div>
              <p className="text-red-800 font-medium">Error loading walkthrough</p>
              <p className="text-red-700 text-sm mt-1">{error || 'Setup not found'}</p>
              <div className="flex gap-3 mt-4">
                <button
                  onClick={() => window.location.reload()}
                  className="px-4 py-2 bg-red-600 text-white rounded-lg hover:bg-red-700 transition-colors text-sm font-medium"
                >
                  Try Again
                </button>
                <Link href="/walkthroughs" className="px-4 py-2 bg-gray-200 text-gray-800 rounded-lg hover:bg-gray-300 transition-colors text-sm font-medium">
                  Back to List
                </Link>
              </div>
            </div>
          </div>
        </div>
      </div>
    );
  }

  const hasSteps = steps.length > 0;
  const currentStepData = hasSteps ? steps[currentStep] : null;
  // candles_to_show is the actual count, not a percentage
  // Ensure we show at least 1 candle and at most the full dataset
  const candlesToShow = currentStepData
    ? Math.min(Math.max(1, currentStepData.candles_to_show), setup.priceData.length)
    : setup.priceData.length;
  const visibleData = setup.priceData.slice(0, candlesToShow);

  return (
    <div className="mx-auto max-w-6xl px-4 py-10 sm:py-12">
      <div className="mb-6">
        <h1 className="text-3xl font-semibold font-display text-[color:var(--foreground)] mb-2">
          {setup.symbol} - {new Date(setup.date).toLocaleDateString()}
        </h1>
        <div className="flex items-center gap-4">
          <span
            className={`px-3 py-1 rounded-full text-sm font-medium ${
              setup.outcome === 'win'
                ? 'bg-emerald-100 text-emerald-800'
                : setup.outcome === 'loss'
                ? 'bg-red-100 text-red-800'
                : 'bg-amber-100 text-amber-800'
            }`}
          >
            {setup.outcome.toUpperCase()}
          </span>
          {hasSteps ? (
            <span className="text-[color:var(--text-muted)]">
              Step {currentStep + 1} of {steps.length}
            </span>
          ) : (
            <span className="text-[color:var(--text-muted)]">Walkthrough pending</span>
          )}
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <div className="lg:col-span-2">
          <div className="bg-white/90 rounded-2xl border border-[color:var(--border)] shadow-sm p-4">
            <ErrorBoundary componentName="WalkthroughChart">
              <ChartCanvas data={visibleData} interactive={false} />
            </ErrorBoundary>
          </div>
        </div>

        <div className="lg:col-span-1">
          <div className="bg-white/90 rounded-2xl border border-[color:var(--border)] shadow-sm p-6">
            {currentStepData ? (
              <>
                <h2 className="text-xl font-semibold mb-4">
                  {currentStepData.title}
                </h2>
                <p className="text-[color:var(--text-muted)] mb-6">{currentStepData.narration}</p>

                <div className="flex gap-3">
                  <button
                    onClick={() => setCurrentStep((prev) => Math.max(0, prev - 1))}
                    disabled={currentStep === 0}
                    className="flex-1 px-4 py-2 bg-[color:var(--surface-muted)] hover:bg-white disabled:bg-gray-100 disabled:text-gray-400 rounded-lg font-medium transition-colors"
                  >
                    Previous
                  </button>
                  <button
                    onClick={() =>
                      setCurrentStep((prev) => Math.min(steps.length - 1, prev + 1))
                    }
                    disabled={currentStep === steps.length - 1}
                    className="flex-1 px-4 py-2 bg-[color:var(--accent)] hover:bg-[color:var(--accent-strong)] disabled:bg-gray-100 disabled:text-gray-400 text-white rounded-lg font-medium transition-colors"
                  >
                    Next
                  </button>
                </div>

                <div className="mt-6 pt-6 border-t">
                  <h3 className="font-semibold mb-2">Progress</h3>
                  <div className="w-full bg-gray-200 rounded-full h-2">
                    <div
                      className="bg-[color:var(--accent)] h-2 rounded-full transition-all"
                      style={{
                        width: `${steps.length > 0 ? ((currentStep + 1) / steps.length) * 100 : 0}%`
                      }}
                    />
                  </div>
                </div>

                {currentStep === steps.length - 1 && (
                  <div className="mt-6 p-4 bg-emerald-50 border border-emerald-200 rounded-lg">
                    <h3 className="font-semibold text-emerald-900 mb-2">
                      Setup Complete
                    </h3>
                    <p className="text-sm text-emerald-800">{setup.notes}</p>
                  </div>
                )}
              </>
            ) : (
              <div className="space-y-3">
                <p className="text-[color:var(--foreground)] font-medium">Walkthrough steps are not available yet.</p>
                <p className="text-[color:var(--text-muted)] text-sm">
                  Try reloading this setup in a moment or return to the list.
                </p>
                <Link
                  href="/walkthroughs"
                  className="inline-flex items-center gap-2 text-sm font-medium text-[color:var(--accent)] hover:text-[color:var(--accent-strong)]"
                >
                  Back to walkthroughs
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
                      d="M9 5l7 7-7 7"
                    />
                  </svg>
                </Link>
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
