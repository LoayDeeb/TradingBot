'use client'

import { useState, useCallback } from 'react'
import ChartCanvas, { Rectangle, HorizontalLine } from '@/components/ChartCanvas'
import ErrorBoundary from '@/components/ErrorBoundary'
import { sampleChartData } from '@/lib/sampleChartData'

interface GradingResponse {
  score: number
  feedback: string
  detected_zones: {
    order_blocks: Array<{ top: number; bottom: number; type: string }>
    fvgs: Array<{ top: number; bottom: number; type: string }>
    liquidity: Array<{ level: number; type: string }>
  }
}

export default function PracticePage() {
  const [rectangles, setRectangles] = useState<Rectangle[]>([])
  const [lines, setLines] = useState<HorizontalLine[]>([])
  const [grading, setGrading] = useState<GradingResponse | null>(null)
  const [isLoading, setIsLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const apiUrl = process.env.NEXT_PUBLIC_API_URL

  // Memoize callback to prevent ChartCanvas re-renders
  const handleDrawingsChange = useCallback((rects: Rectangle[], horizontalLines: HorizontalLine[]) => {
    setRectangles(rects)
    setLines(horizontalLines)
  }, [])

  const handleSubmit = async () => {
    setIsLoading(true)
    setError(null)
    setGrading(null)

    let timeoutId: ReturnType<typeof setTimeout> | null = null

    try {
      if (!apiUrl) {
        setError('Grading service is not configured. Set NEXT_PUBLIC_API_URL and try again.')
        return
      }
      const controller = new AbortController()
      timeoutId = setTimeout(() => controller.abort(), 30000) // 30s timeout

      const response = await fetch(`${apiUrl}/api/grade-markup`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({
          chart_data: sampleChartData,
          rectangles: rectangles.map((rect) => ({
            x1: rect.time1,
            y1: rect.price1,
            x2: rect.time2,
            y2: rect.price2,
          })),
          lines: lines.map((line) => ({
            y: line.price,
          })),
        }),
        signal: controller.signal,
      })

      if (!response.ok) {
        // Safely parse error response
        const errorText = await response.text().catch(() => 'Unknown error')
        let errorMessage = 'Failed to grade markup'
        try {
          const errorData = JSON.parse(errorText)
          errorMessage = errorData.detail || errorMessage
        } catch {
          errorMessage = `Server error (${response.status})`
        }
        throw new Error(errorMessage)
      }

      const result: GradingResponse = await response.json()
      
      // Validate response structure
      if (!result || typeof result.score !== 'number' || !result.detected_zones) {
        throw new Error('Invalid response format from grading service')
      }
      
      setGrading(result)
    } catch (err) {
      let errorMessage = 'An error occurred'
      if (err instanceof Error) {
        if (err.name === 'AbortError') {
          errorMessage = 'Request timed out. Please try again.'
        } else {
          errorMessage = err.message
        }
      }
      setError(errorMessage)
    } finally {
      if (timeoutId) {
        clearTimeout(timeoutId)
      }
      setIsLoading(false)
    }
  }

  return (
    <div className="min-h-screen pt-24 pb-20">
      <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
        {/* Header */}
        <div className="mb-10 fade-up">
          <div className="flex items-center gap-2 mb-4">
            <div className="w-1 h-6 bg-gradient-to-b from-[color:var(--primary)] to-[color:var(--accent)] rounded-full" />
            <span className="text-sm font-mono uppercase tracking-wider text-[color:var(--foreground-subtle)]">
              Interactive Practice
            </span>
          </div>
          <div className="flex flex-col lg:flex-row lg:items-end lg:justify-between gap-4">
            <div>
              <h1 className="font-display text-4xl sm:text-5xl lg:text-6xl font-bold text-[color:var(--foreground)] mb-3">
                Chart Markup
                <span className="block gradient-text mt-1">Practice Arena</span>
              </h1>
              <p className="text-lg text-[color:var(--foreground-muted)] max-w-2xl">
                Mark zones, identify structures, and receive instant AI-powered feedback on your technical analysis
              </p>
            </div>
            <div className="flex items-center gap-3">
              <div className="glass-card-subtle rounded-2xl px-4 py-3">
                <div className="text-xs text-[color:var(--foreground-subtle)] mb-1">Zones Marked</div>
                <div className="font-mono text-2xl font-bold gradient-text">{rectangles.length + lines.length}</div>
              </div>
            </div>
          </div>
        </div>

        {/* Chart Container */}
        <div className="glass-card-elevated rounded-3xl p-6 sm:p-8 mb-8 fade-up-delay-1">
          <div className="mb-6 flex items-center justify-between">
            <div className="flex items-center gap-3">
              <div className="w-10 h-10 rounded-xl bg-gradient-to-br from-[color:var(--primary)] to-[color:var(--accent)] flex items-center justify-center">
                <svg className="w-5 h-5 text-white" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M9 19v-6a2 2 0 00-2-2H5a2 2 0 00-2 2v6a2 2 0 002 2h2a2 2 0 002-2zm0 0V9a2 2 0 012-2h2a2 2 0 012 2v10m-6 0a2 2 0 002 2h2a2 2 0 002-2m0 0V5a2 2 0 012-2h2a2 2 0 012 2v14a2 2 0 01-2 2h-2a2 2 0 01-2-2z" />
                </svg>
              </div>
              <div>
                <h2 className="font-display text-xl font-semibold text-[color:var(--foreground)]">Live Chart</h2>
                <p className="text-sm text-[color:var(--foreground-subtle)]">Mark your zones and submit for grading</p>
              </div>
            </div>
          </div>

          <div className="rounded-2xl overflow-hidden border border-[color:var(--border)] shadow-2xl">
            <ErrorBoundary componentName="ChartCanvas">
              <ChartCanvas data={sampleChartData} height={600} onDrawingsChange={handleDrawingsChange} />
            </ErrorBoundary>
          </div>
        </div>

        {/* Action Bar */}
        <div className="glass-card rounded-3xl p-6 mb-8 fade-up-delay-2">
          <div className="flex flex-col sm:flex-row items-center justify-between gap-4">
            <div className="flex items-center gap-3">
              <div className="flex items-center gap-2">
                <div className="w-3 h-3 rounded bg-blue-500" />
                <span className="text-sm text-[color:var(--foreground-muted)]">Order Blocks / FVGs</span>
              </div>
              <div className="flex items-center gap-2">
                <div className="w-8 border-t-2 border-dashed border-orange-500" />
                <span className="text-sm text-[color:var(--foreground-muted)]">Liquidity Levels</span>
              </div>
            </div>
            <div className="flex items-center gap-3">
              <button
                onClick={handleSubmit}
                disabled={isLoading || (rectangles.length === 0 && lines.length === 0)}
                className="btn-primary inline-flex items-center gap-2 disabled:opacity-50 disabled:cursor-not-allowed"
              >
                {isLoading ? (
                  <>
                    <svg className="animate-spin h-5 w-5" fill="none" viewBox="0 0 24 24">
                      <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
                      <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z" />
                    </svg>
                    Analyzing...
                  </>
                ) : (
                  <>
                    <svg className="w-5 h-5" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                      <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M9 12l2 2 4-4m6 2a9 9 0 11-18 0 9 9 0 0118 0z" />
                    </svg>
                    Submit for AI Grading
                  </>
                )}
              </button>
              <p className="text-sm text-[color:var(--foreground-subtle)] hidden sm:block">
                {rectangles.length === 0 && lines.length === 0
                  ? "Mark zones to enable grading"
                  : `${rectangles.length + lines.length} zone${rectangles.length + lines.length !== 1 ? 's' : ''} ready`}
              </p>
            </div>
          </div>
        </div>

        {/* Error State */}
        {error && (
          <div className="glass-card-elevated rounded-3xl p-6 mb-8 border-l-4 border-[color:var(--bear)] fade-up-delay-3">
            <div className="flex items-start gap-4">
              <div className="flex-shrink-0 w-12 h-12 rounded-2xl bg-gradient-to-br from-[color:var(--bear)] to-red-600 flex items-center justify-center">
                <svg className="w-6 h-6 text-white" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M12 8v4m0 4h.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z" />
                </svg>
              </div>
              <div className="flex-1">
                <h3 className="font-display text-xl font-bold text-[color:var(--bear)] mb-2">Grading Error</h3>
                <p className="text-[color:var(--foreground-muted)]">{error}</p>
              </div>
            </div>
          </div>
        )}

        {/* Grading Results */}
        {grading && (
          <div className="glass-card-elevated rounded-3xl p-8 sm:p-10 mb-8 fade-up-delay-3">
            {/* Score Header */}
            <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-6 mb-8 pb-8 border-b border-[color:var(--border)]">
              <div className="flex-1">
                <div className="flex items-center gap-3 mb-3">
                  <div className={`w-12 h-12 rounded-2xl bg-gradient-to-br flex items-center justify-center ${
                    grading.score >= 80 ? 'from-[color:var(--bull)] to-emerald-600 glow-bull' :
                    grading.score >= 60 ? 'from-[color:var(--warning)] to-yellow-600' :
                    'from-[color:var(--bear)] to-red-600 glow-bear'
                  }`}>
                    <svg className="w-7 h-7 text-white" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                      <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M9 12l2 2 4-4m6 2a9 9 0 11-18 0 9 9 0 0118 0z" />
                    </svg>
                  </div>
                  <h2 className="font-display text-3xl font-bold text-[color:var(--foreground)]">AI Grading Results</h2>
                </div>
                <p className="text-lg text-[color:var(--foreground-muted)] leading-relaxed">{grading.feedback}</p>
              </div>

              {/* Score Circle */}
              <div className="relative flex-shrink-0">
                <svg className="w-32 h-32 transform -rotate-90" viewBox="0 0 120 120">
                  <circle cx="60" cy="60" r="50" fill="none" stroke="rgba(75, 85, 99, 0.2)" strokeWidth="10" />
                  <circle
                    cx="60"
                    cy="60"
                    r="50"
                    fill="none"
                    stroke={grading.score >= 80 ? 'var(--bull)' : grading.score >= 60 ? 'var(--warning)' : 'var(--bear)'}
                    strokeWidth="10"
                    strokeLinecap="round"
                    strokeDasharray={`${(grading.score / 100) * 314} 314`}
                    className="transition-all duration-1000"
                  />
                </svg>
                <div className="absolute inset-0 flex items-center justify-center">
                  <div className="text-center">
                    <div className={`font-display text-4xl font-bold ${
                      grading.score >= 80 ? 'text-[color:var(--bull)]' :
                      grading.score >= 60 ? 'text-[color:var(--warning)]' :
                      'text-[color:var(--bear)]'
                    }`}>
                      {grading.score.toFixed(0)}
                    </div>
                    <div className="text-xs text-[color:var(--foreground-subtle)] mt-1">Score</div>
                  </div>
                </div>
              </div>
            </div>

            {/* Detected Zones */}
            <div className="grid grid-cols-1 md:grid-cols-3 gap-6 mb-8">
              <div className="glass-card-subtle rounded-2xl p-6 hover-lift">
                <div className="flex items-center gap-3 mb-4">
                  <div className="w-10 h-10 rounded-xl bg-gradient-to-br from-blue-500 to-blue-600 flex items-center justify-center">
                    <span className="font-mono text-lg font-bold text-white">{grading.detected_zones.order_blocks.length}</span>
                  </div>
                  <h3 className="font-display text-lg font-semibold text-[color:var(--foreground)]">Order Blocks</h3>
                </div>
                {grading.detected_zones.order_blocks.length > 0 ? (
                  <ul className="space-y-2">
                    {grading.detected_zones.order_blocks.map((ob, idx) => (
                      <li key={idx} className="flex items-center justify-between p-2 rounded-lg glass-card-subtle text-sm">
                        <span className="text-[color:var(--foreground-muted)]">Zone {idx + 1}</span>
                        <span className="font-mono text-[color:var(--foreground)]">
                          {ob.bottom.toFixed(2)} - {ob.top.toFixed(2)}
                        </span>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="text-[color:var(--foreground-subtle)] text-sm italic">No order blocks detected</p>
                )}
              </div>

              <div className="glass-card-subtle rounded-2xl p-6 hover-lift">
                <div className="flex items-center gap-3 mb-4">
                  <div className="w-10 h-10 rounded-xl bg-gradient-to-br from-cyan-500 to-cyan-600 flex items-center justify-center">
                    <span className="font-mono text-lg font-bold text-white">{grading.detected_zones.fvgs.length}</span>
                  </div>
                  <h3 className="font-display text-lg font-semibold text-[color:var(--foreground)]">Fair Value Gaps</h3>
                </div>
                {grading.detected_zones.fvgs.length > 0 ? (
                  <ul className="space-y-2">
                    {grading.detected_zones.fvgs.map((fvg, idx) => (
                      <li key={idx} className="flex items-center justify-between p-2 rounded-lg glass-card-subtle text-sm">
                        <span className="text-[color:var(--foreground-muted)]">FVG {idx + 1}</span>
                        <span className="font-mono text-[color:var(--foreground)]">
                          {fvg.bottom.toFixed(2)} - {fvg.top.toFixed(2)}
                        </span>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="text-[color:var(--foreground-subtle)] text-sm italic">No FVGs detected</p>
                )}
              </div>

              <div className="glass-card-subtle rounded-2xl p-6 hover-lift">
                <div className="flex items-center gap-3 mb-4">
                  <div className="w-10 h-10 rounded-xl bg-gradient-to-br from-orange-500 to-orange-600 flex items-center justify-center">
                    <span className="font-mono text-lg font-bold text-white">{grading.detected_zones.liquidity.length}</span>
                  </div>
                  <h3 className="font-display text-lg font-semibold text-[color:var(--foreground)]">Liquidity Levels</h3>
                </div>
                {grading.detected_zones.liquidity.length > 0 ? (
                  <ul className="space-y-2">
                    {grading.detected_zones.liquidity.map((liq, idx) => (
                      <li key={idx} className="flex items-center justify-between p-2 rounded-lg glass-card-subtle text-sm">
                        <span className="text-[color:var(--foreground-muted)]">Level {idx + 1}</span>
                        <span className="font-mono text-[color:var(--foreground)]">{liq.level.toFixed(2)}</span>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="text-[color:var(--foreground-subtle)] text-sm italic">No liquidity levels detected</p>
                )}
              </div>
            </div>

            {/* Tips */}
            <div className="glass-card-subtle rounded-2xl p-6">
              <div className="flex items-center gap-3 mb-4">
                <div className="w-10 h-10 rounded-xl bg-gradient-to-br from-[color:var(--primary)] to-[color:var(--accent)] flex items-center justify-center">
                  <svg className="w-5 h-5 text-white" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M9.663 17h4.673M12 3v1m6.364 1.636l-.707.707M21 12h-1M4 12H3m3.343-5.657l-.707-.707m2.828 9.9a5 5 0 117.072 0l-.548.547A3.374 3.374 0 0014 18.469V19a2 2 0 11-4 0v-.531c0-.895-.356-1.754-.988-2.386l-.548-.547z" />
                  </svg>
                </div>
                <h3 className="font-display text-lg font-semibold text-[color:var(--foreground)]">Pro Tips</h3>
              </div>
              <ul className="space-y-2 text-[color:var(--foreground-muted)]">
                <li className="flex items-start gap-2">
                  <svg className="w-5 h-5 text-[color:var(--bull)] flex-shrink-0 mt-0.5" fill="currentColor" viewBox="0 0 20 20">
                    <path fillRule="evenodd" d="M10 18a8 8 0 100-16 8 8 0 000 16zm3.707-9.293a1 1 0 00-1.414-1.414L9 10.586 7.707 9.293a1 1 0 00-1.414 1.414l2 2a1 1 0 001.414 0l4-4z" clipRule="evenodd" />
                  </svg>
                  <span>Order blocks form before strong price moves - find the last opposing candle before rallies or drops</span>
                </li>
                <li className="flex items-start gap-2">
                  <svg className="w-5 h-5 text-[color:var(--bull)] flex-shrink-0 mt-0.5" fill="currentColor" viewBox="0 0 20 20">
                    <path fillRule="evenodd" d="M10 18a8 8 0 100-16 8 8 0 000 16zm3.707-9.293a1 1 0 00-1.414-1.414L9 10.586 7.707 9.293a1 1 0 00-1.414 1.414l2 2a1 1 0 001.414 0l4-4z" clipRule="evenodd" />
                  </svg>
                  <span>Fair value gaps are three-candle patterns with no overlap between first and third candles</span>
                </li>
                <li className="flex items-start gap-2">
                  <svg className="w-5 h-5 text-[color:var(--bull)] flex-shrink-0 mt-0.5" fill="currentColor" viewBox="0 0 20 20">
                    <path fillRule="evenodd" d="M10 18a8 8 0 100-16 8 8 0 000 16zm3.707-9.293a1 1 0 00-1.414-1.414L9 10.586 7.707 9.293a1 1 0 00-1.414 1.414l2 2a1 1 0 001.414 0l4-4z" clipRule="evenodd" />
                  </svg>
                  <span>Liquidity rests at swing highs and lows where retail stops cluster - institutions hunt these zones</span>
                </li>
              </ul>
            </div>
          </div>
        )}

        {/* Instructions */}
        <div className="glass-card rounded-3xl p-8 fade-up-delay-4">
          <div className="flex items-center gap-3 mb-6">
            <div className="w-12 h-12 rounded-2xl bg-gradient-to-br from-[color:var(--primary)] to-[color:var(--accent)] flex items-center justify-center glow-primary">
              <svg className="w-6 h-6 text-white" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z" />
              </svg>
            </div>
            <h2 className="font-display text-2xl font-bold text-[color:var(--foreground)]">How to Use Practice Mode</h2>
          </div>

          <div className="grid sm:grid-cols-2 gap-6">
            <div className="glass-card-subtle rounded-2xl p-6">
              <div className="flex items-center gap-3 mb-3">
                <div className="w-8 h-8 rounded-lg bg-blue-500/20 flex items-center justify-center">
                  <div className="w-4 h-4 rounded bg-blue-500" />
                </div>
                <h3 className="font-display text-lg font-semibold text-[color:var(--foreground)]">Order Blocks & FVGs</h3>
              </div>
              <p className="text-[color:var(--foreground-muted)] text-sm leading-relaxed">
                Use blue rectangles to mark institutional order zones and fair value gaps where price is likely to return
              </p>
            </div>

            <div className="glass-card-subtle rounded-2xl p-6">
              <div className="flex items-center gap-3 mb-3">
                <div className="w-8 h-8 rounded-lg bg-orange-500/20 flex items-center justify-center">
                  <div className="w-6 h-0.5 bg-orange-500" />
                </div>
                <h3 className="font-display text-lg font-semibold text-[color:var(--foreground)]">Liquidity Levels</h3>
              </div>
              <p className="text-[color:var(--foreground-muted)] text-sm leading-relaxed">
                Use orange horizontal lines to mark swing highs and lows where liquidity pools accumulate
              </p>
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}
