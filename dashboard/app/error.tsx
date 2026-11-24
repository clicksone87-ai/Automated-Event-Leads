"use client";

// Error boundary for every route. Usually means the API is down or unreachable.
// TODO: report to Sentry (or similar) once deployed.
export default function ErrorPage({ reset }: { error: Error; reset: () => void }) {
  return (
    <div className="rounded-lg border border-line bg-surface p-6">
      <h1 className="text-lg font-semibold">Couldn&apos;t load data</h1>
      <p className="mt-2 text-sm text-ink-2">
        The dashboard couldn&apos;t reach the API. Check that it&apos;s running (
        <code>docker compose ps</code>) and that <code>API_URL</code> points at it.
      </p>
      <button
        type="button"
        onClick={reset}
        className="mt-4 rounded-md bg-accent px-3 py-1.5 text-sm font-medium text-accent-ink"
      >
        Try again
      </button>
    </div>
  );
}
