import { redirect } from 'next/navigation';
import Link from 'next/link';
import { auth } from '@/auth';
import { prisma } from '@/lib/prisma';

export const dynamic = 'force-dynamic';

export default async function WalkthroughsPage() {
  // Require authentication to view walkthroughs
  const session = await auth();
  if (!session?.user?.email) {
    redirect('/login');
  }

  const setups = await prisma.historicalSetup.findMany({
    orderBy: {
      date: 'desc'
    }
  });

  return (
    <div className="mx-auto max-w-6xl px-4 py-10 sm:py-12">
      <div className="mb-8">
        <h1 className="text-3xl font-semibold font-display text-[color:var(--foreground)] mb-2">
          Historical Setup Walkthroughs
        </h1>
        <p className="text-[color:var(--text-muted)]">
          Learn from real historical setups with step-by-step AI narrated analysis.
        </p>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
        {setups.map((setup) => (
          <Link 
            key={setup.id} 
            href={`/walkthroughs/${setup.id}`}
            className="block bg-white/90 rounded-2xl border border-[color:var(--border)] shadow-sm hover:shadow-lg transition-shadow p-6"
          >
            <div className="flex justify-between items-start mb-4">
              <div>
                <h2 className="text-xl font-semibold text-[color:var(--foreground)]">{setup.symbol}</h2>
                <p className="text-sm text-[color:var(--text-muted)]">
                  {new Date(setup.date).toLocaleDateString()}
                </p>
              </div>
              <span
                className={`px-3 py-1 rounded-full text-xs font-semibold uppercase tracking-wide ${
                  setup.outcome === 'win'
                    ? 'bg-emerald-100 text-emerald-800'
                    : setup.outcome === 'loss'
                    ? 'bg-red-100 text-red-800'
                    : 'bg-amber-100 text-amber-800'
                }`}
              >
                {setup.outcome}
              </span>
            </div>
            <p className="text-[color:var(--text-muted)] text-sm line-clamp-3">{setup.notes}</p>
            <div className="mt-4 flex items-center text-[color:var(--accent)] text-sm font-medium">
              View Walkthrough
              <svg
                className="w-4 h-4 ml-1"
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
            </div>
          </Link>
        ))}
      </div>

      {setups.length === 0 && (
        <div className="text-center py-12">
          <p className="text-[color:var(--text-muted)]">No historical setups available yet.</p>
        </div>
      )}
    </div>
  );
}
