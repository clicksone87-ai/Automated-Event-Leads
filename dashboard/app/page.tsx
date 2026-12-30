// Overview: KPI tiles, events by month, top cities. Each chart has a table view.
// TODO: region/date filters on this page (the /events/stats endpoint already accepts them).
import Link from "next/link";
import { EventsByMonthChart, TopCitiesChart } from "@/components/Charts";
import { KpiCard } from "@/components/KpiCard";
import { LiveOverview } from "@/components/LiveOverview";
import { api } from "@/lib/api";
import { formatDateTime, formatMonth, nf } from "@/lib/format";

export const dynamic = "force-dynamic";

function ChartCard({
  title,
  subtitle,
  children,
  table,
}: {
  title: string;
  subtitle: string;
  children: React.ReactNode;
  table: React.ReactNode;
}) {
  return (
    <section className="rounded-lg border border-line bg-surface p-4">
      <h2 className="font-semibold">{title}</h2>
      <p className="mb-3 text-sm text-ink-2">{subtitle}</p>
      {children}
      <details className="mt-3 text-sm">
        <summary className="cursor-pointer text-ink-2">Show as table</summary>
        <div className="mt-2 max-h-64 overflow-auto">{table}</div>
      </details>
    </section>
  );
}

function SimpleTable({ head, rows }: { head: [string, string]; rows: [string, number][] }) {
  return (
    <table className="w-full">
      <thead className="text-left text-xs text-ink-2">
        <tr>
          <th className="py-1 font-medium">{head[0]}</th>
          <th className="py-1 text-right font-medium">{head[1]}</th>
        </tr>
      </thead>
      <tbody>
        {rows.map(([label, value]) => (
          <tr key={label} className="border-t border-line">
            <td className="py-1">{label}</td>
            <td className="tabular py-1 text-right">{nf.format(value)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export default async function OverviewPage() {
  const stats = await api.stats();
  const { kpis } = stats;

  return (
    <div className="space-y-6">
      <LiveOverview />
      <div>
        <h1 className="text-xl font-semibold tracking-tight">Overview</h1>
        <p className="text-sm text-ink-2">
          Last pipeline run: {formatDateTime(kpis.last_run_at)}
          {kpis.last_run_status ? ` (${kpis.last_run_status})` : ""}
          {kpis.last_run_new != null && (
            <> · {nf.format(kpis.last_run_new)} events added, {nf.format(kpis.last_run_updated ?? 0)} updated</>
          )}
        </p>
        <div className="mt-3 flex flex-wrap gap-2 text-sm">
          <Link className="view-link" href="/events?view=latest">Latest events</Link>
          <Link className="view-link" href="/events?view=upcoming">All upcoming</Link>
          <Link className="view-link" href="/leads?has_email=true">Leads with email</Link>
          <Link className="view-link" href="/leads?has_phone=true">Leads with phone</Link>
        </div>
      </div>

      <div className="grid grid-cols-2 gap-3 md:grid-cols-3 lg:grid-cols-6">
        <KpiCard label="Events" value={nf.format(kpis.total_events)} />
        <KpiCard label="Upcoming events" value={nf.format(kpis.upcoming_events)} />
        <KpiCard label="Organizers with events" value={nf.format(kpis.organizers)} />
        <KpiCard
          label="New leads"
          value={nf.format(kpis.leads_by_status.new ?? 0)}
          hint="Marked as new in the CRM"
        />
        <KpiCard
          label="Contacted / replied"
          value={`${nf.format(kpis.leads_by_status.contacted ?? 0)} / ${nf.format(kpis.leads_by_status.replied ?? 0)}`}
        />
        <KpiCard
          label="Average lead score"
          value={kpis.avg_lead_score != null ? kpis.avg_lead_score.toFixed(1) : "–"}
          hint="Out of 100"
        />
      </div>

      <div className="grid gap-4 lg:grid-cols-5">
        <div className="lg:col-span-3">
          <ChartCard
            title="Events by month"
            subtitle="Number of events, by start month"
            table={
              <SimpleTable
                head={["Month", "Events"]}
                rows={stats.events_by_month.map((m) => [formatMonth(m.month), m.count])}
              />
            }
          >
            <EventsByMonthChart data={stats.events_by_month} />
          </ChartCard>
        </div>
        <div className="lg:col-span-2">
          <ChartCard
            title="Top cities"
            subtitle="The 10 cities with the most events"
            table={
              <SimpleTable
                head={["City", "Events"]}
                rows={stats.top_cities.map((c) => [`${c.city}, ${c.country}`, c.count])}
              />
            }
          >
            <TopCitiesChart data={stats.top_cities} />
          </ChartCard>
        </div>
      </div>
    </div>
  );
}
