import Link from "next/link";

export default function Home() {
  return (
    <div className="min-h-screen pt-20">
      {/* Hero Section */}
      <section className="relative overflow-hidden">
        {/* Floating Background Elements */}
        <div className="absolute top-20 right-10 w-96 h-96 bg-gradient-to-br from-[color:var(--primary-glow)] to-transparent rounded-full blur-3xl opacity-30 animate-pulse" style={{ animationDuration: '4s' }} />
        <div className="absolute bottom-20 left-10 w-80 h-80 bg-gradient-to-tr from-[color:var(--accent-glow)] to-transparent rounded-full blur-3xl opacity-20 animate-pulse" style={{ animationDuration: '6s' }} />

        <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8 py-16 sm:py-24 lg:py-32 relative z-10">
          <div className="grid lg:grid-cols-2 gap-12 lg:gap-20 items-center">
            {/* Left Column - Main Content */}
            <div className="fade-up">
              <div className="inline-flex items-center gap-2 px-4 py-2 rounded-full glass-card-subtle mb-6">
                <div className="w-2 h-2 rounded-full bg-[color:var(--bull)] animate-pulse" />
                <span className="text-xs font-mono uppercase tracking-wider text-[color:var(--foreground-muted)]">
                  Smart Money Concepts
                </span>
              </div>

              <h1 className="font-display text-5xl sm:text-6xl lg:text-7xl font-bold text-[color:var(--foreground)] leading-[1.1] mb-6">
                Master Trading
                <span className="block mt-2 gradient-text">
                  Like Institutions
                </span>
              </h1>

              <p className="text-lg sm:text-xl text-[color:var(--foreground-muted)] leading-relaxed mb-8 max-w-xl">
                Build unshakeable confidence through structured SMC lessons, real-time chart practice,
                and AI-powered coaching that adapts to your learning pace.
              </p>

              <div className="flex flex-col sm:flex-row gap-4 mb-10">
                <Link
                  href="/lessons"
                  className="btn-primary inline-flex items-center justify-center gap-2 text-base px-8 py-4"
                >
                  <svg className="w-5 h-5" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M13 10V3L4 14h7v7l9-11h-7z" />
                  </svg>
                  Start Learning Now
                </Link>
                <Link
                  href="/practice"
                  className="btn-secondary inline-flex items-center justify-center gap-2 text-base px-8 py-4"
                >
                  <svg className="w-5 h-5" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M9 19v-6a2 2 0 00-2-2H5a2 2 0 00-2 2v6a2 2 0 002 2h2a2 2 0 002-2zm0 0V9a2 2 0 012-2h2a2 2 0 012 2v10m-6 0a2 2 0 002 2h2a2 2 0 002-2m0 0V5a2 2 0 012-2h2a2 2 0 012 2v14a2 2 0 01-2 2h-2a2 2 0 01-2-2z" />
                  </svg>
                  Try Practice Mode
                </Link>
              </div>

              {/* Stats */}
              <div className="grid grid-cols-3 gap-6">
                <div className="fade-up-delay-1">
                  <div className="font-display text-3xl font-bold gradient-text">5</div>
                  <div className="text-sm text-[color:var(--foreground-subtle)] mt-1">Core Modules</div>
                </div>
                <div className="fade-up-delay-2">
                  <div className="font-display text-3xl font-bold gradient-text">24/7</div>
                  <div className="text-sm text-[color:var(--foreground-subtle)] mt-1">AI Coaching</div>
                </div>
                <div className="fade-up-delay-3">
                  <div className="font-display text-3xl font-bold gradient-text">100+</div>
                  <div className="text-sm text-[color:var(--foreground-subtle)] mt-1">Practice Charts</div>
                </div>
              </div>
            </div>

            {/* Right Column - Feature Cards */}
            <div className="relative">
              {/* Decorative Chart Lines */}
              <div className="absolute inset-0 opacity-10">
                <svg className="w-full h-full" viewBox="0 0 400 400" fill="none">
                  <path d="M0 300 L100 250 L200 280 L300 200 L400 220" stroke="url(#chartGradient)" strokeWidth="2" />
                  <defs>
                    <linearGradient id="chartGradient" x1="0%" y1="0%" x2="100%" y2="0%">
                      <stop offset="0%" stopColor="var(--primary)" />
                      <stop offset="100%" stopColor="var(--accent)" />
                    </linearGradient>
                  </defs>
                </svg>
              </div>

              <div className="space-y-4 relative z-10">
                {/* Feature Card 1 */}
                <div className="glass-card rounded-3xl p-6 hover-lift fade-up-delay-1">
                  <div className="flex items-start gap-4">
                    <div className="flex-shrink-0 w-12 h-12 rounded-2xl bg-gradient-to-br from-[color:var(--primary)] to-[color:var(--accent)] flex items-center justify-center glow-primary">
                      <svg className="w-6 h-6 text-white" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                        <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M12 6.253v13m0-13C10.832 5.477 9.246 5 7.5 5S4.168 5.477 3 6.253v13C4.168 18.477 5.754 18 7.5 18s3.332.477 4.5 1.253m0-13C13.168 5.477 14.754 5 16.5 5c1.747 0 3.332.477 4.5 1.253v13C19.832 18.477 18.247 18 16.5 18c-1.746 0-3.332.477-4.5 1.253" />
                      </svg>
                    </div>
                    <div className="flex-1">
                      <h3 className="font-display text-xl font-semibold text-[color:var(--foreground)] mb-2">
                        Structured Curriculum
                      </h3>
                      <p className="text-[color:var(--foreground-muted)] text-sm leading-relaxed">
                        Progressive path from market structure fundamentals to advanced institutional execution models
                      </p>
                    </div>
                  </div>
                </div>

                {/* Feature Card 2 */}
                <div className="glass-card rounded-3xl p-6 hover-lift fade-up-delay-2 ml-8">
                  <div className="flex items-start gap-4">
                    <div className="flex-shrink-0 w-12 h-12 rounded-2xl bg-gradient-to-br from-[color:var(--accent)] to-[color:var(--bull)] flex items-center justify-center glow-accent">
                      <svg className="w-6 h-6 text-white" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                        <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M7 12l3-3 3 3 4-4M8 21l4-4 4 4M3 4h18M4 4h16v12a1 1 0 01-1 1H5a1 1 0 01-1-1V4z" />
                      </svg>
                    </div>
                    <div className="flex-1">
                      <h3 className="font-display text-xl font-semibold text-[color:var(--foreground)] mb-2">
                        Interactive Practice
                      </h3>
                      <p className="text-[color:var(--foreground-muted)] text-sm leading-relaxed">
                        Mark live charts, identify zones, and receive instant AI feedback on your technical analysis
                      </p>
                    </div>
                  </div>
                </div>

                {/* Feature Card 3 */}
                <div className="glass-card rounded-3xl p-6 hover-lift fade-up-delay-3">
                  <div className="flex items-start gap-4">
                    <div className="flex-shrink-0 w-12 h-12 rounded-2xl bg-gradient-to-br from-[color:var(--bull)] to-[color:var(--primary)] flex items-center justify-center glow-bull">
                      <svg className="w-6 h-6 text-white" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                        <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M9.663 17h4.673M12 3v1m6.364 1.636l-.707.707M21 12h-1M4 12H3m3.343-5.657l-.707-.707m2.828 9.9a5 5 0 117.072 0l-.548.547A3.374 3.374 0 0014 18.469V19a2 2 0 11-4 0v-.531c0-.895-.356-1.754-.988-2.386l-.548-.547z" />
                      </svg>
                    </div>
                    <div className="flex-1">
                      <h3 className="font-display text-xl font-semibold text-[color:var(--foreground)] mb-2">
                        AI Learning Coach
                      </h3>
                      <p className="text-[color:var(--foreground-muted)] text-sm leading-relaxed">
                        Context-aware teaching assistant that answers questions and guides you through concepts
                      </p>
                    </div>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* Features Section */}
      <section className="relative py-20 sm:py-32">
        <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
          <div className="text-center mb-16 fade-up">
            <h2 className="font-display text-4xl sm:text-5xl font-bold text-[color:var(--foreground)] mb-4">
              Everything You Need to
              <span className="block gradient-text mt-2">Excel in SMC Trading</span>
            </h2>
            <p className="text-lg text-[color:var(--foreground-muted)] max-w-2xl mx-auto">
              A complete learning ecosystem designed to transform beginners into confident SMC traders
            </p>
          </div>

          <div className="grid md:grid-cols-2 lg:grid-cols-3 gap-6 lg:gap-8">
            {[
              {
                icon: "M13 10V3L4 14h7v7l9-11h-7z",
                title: "Order Blocks",
                description: "Master institutional order placement zones and understand where smart money enters positions",
                delay: "fade-up-delay-1"
              },
              {
                icon: "M7 12l3-3 3 3 4-4M8 21l4-4 4 4M3 4h18M4 4h16v12a1 1 0 01-1 1H5a1 1 0 01-1-1V4z",
                title: "Fair Value Gaps",
                description: "Identify and trade imbalances in price action where institutions will return to fill orders",
                delay: "fade-up-delay-2"
              },
              {
                icon: "M9 19v-6a2 2 0 00-2-2H5a2 2 0 00-2 2v6a2 2 0 002 2h2a2 2 0 002-2zm0 0V9a2 2 0 012-2h2a2 2 0 012 2v10m-6 0a2 2 0 002 2h2a2 2 0 002-2m0 0V5a2 2 0 012-2h2a2 2 0 012 2v14a2 2 0 01-2 2h-2a2 2 0 01-2-2z",
                title: "Market Structure",
                description: "Learn to read trend direction, breaks of structure, and institutional manipulation patterns",
                delay: "fade-up-delay-3"
              },
              {
                icon: "M13 7h8m0 0v8m0-8l-8 8-4-4-6 6",
                title: "Liquidity Zones",
                description: "Spot where retail stops cluster and how institutions hunt liquidity before trending",
                delay: "fade-up-delay-1"
              },
              {
                icon: "M12 8v4l3 3m6-3a9 9 0 11-18 0 9 9 0 0118 0z",
                title: "Entry Models",
                description: "Execute precision entries using optimal trade entries and risk-to-reward setups",
                delay: "fade-up-delay-2"
              },
              {
                icon: "M9 12l2 2 4-4m6 2a9 9 0 11-18 0 9 9 0 0118 0z",
                title: "Graded Practice",
                description: "Submit chart analysis and receive detailed AI feedback on accuracy and improvements",
                delay: "fade-up-delay-3"
              }
            ].map((feature, index) => (
              <div key={index} className={`glass-card rounded-3xl p-8 hover-lift ${feature.delay}`}>
                <div className="w-14 h-14 rounded-2xl bg-gradient-to-br from-[color:var(--primary)] to-[color:var(--accent)] flex items-center justify-center mb-6 glow-primary">
                  <svg className="w-7 h-7 text-white" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d={feature.icon} />
                  </svg>
                </div>
                <h3 className="font-display text-2xl font-semibold text-[color:var(--foreground)] mb-3">
                  {feature.title}
                </h3>
                <p className="text-[color:var(--foreground-muted)] leading-relaxed">
                  {feature.description}
                </p>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* CTA Section */}
      <section className="relative py-20 sm:py-32">
        <div className="mx-auto max-w-5xl px-4 sm:px-6 lg:px-8">
          <div className="glass-card-elevated rounded-[2.5rem] p-12 sm:p-16 text-center relative overflow-hidden fade-up">
            {/* Decorative Elements */}
            <div className="absolute top-0 left-0 w-64 h-64 bg-gradient-to-br from-[color:var(--primary-glow)] to-transparent rounded-full blur-3xl opacity-30" />
            <div className="absolute bottom-0 right-0 w-64 h-64 bg-gradient-to-tl from-[color:var(--accent-glow)] to-transparent rounded-full blur-3xl opacity-30" />

            <div className="relative z-10">
              <h2 className="font-display text-4xl sm:text-5xl lg:text-6xl font-bold text-[color:var(--foreground)] mb-6">
                Ready to Trade Like
                <span className="block gradient-text mt-2">The Smart Money?</span>
              </h2>
              <p className="text-xl text-[color:var(--foreground-muted)] mb-10 max-w-2xl mx-auto">
                Join thousands of traders mastering institutional concepts through our structured curriculum
              </p>
              <Link
                href="/lessons"
                className="btn-primary inline-flex items-center gap-2 text-lg px-10 py-5"
              >
                <svg className="w-6 h-6" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M13 10V3L4 14h7v7l9-11h-7z" />
                </svg>
                Begin Your Journey
              </Link>
            </div>
          </div>
        </div>
      </section>
    </div>
  );
}
