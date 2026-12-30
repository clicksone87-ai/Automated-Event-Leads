// Events: filter by region / country / keyword / date range / lead status, sort, paginate.
// TODO: saved views ("EU conferences next 90 days") stored per user.
import Link from "next/link";
import { EventsTable } from "@/components/EventsTable";
import { Filters } from "@/components/Filters";
import { api, pickParams } from "@/lib/api";
import { humanize, nf } from "@/lib/format";

const PARAMS = [
  "region",
  "country",
  "keyword",
  "from",
  "to",
  "status",
  "q",
  "sort",
  "order",
  "offset",
] as const;

export default async function EventsPage({
  searchParams,
  archived = false,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
  archived?: boolean;
}) {
  const path = archived ? "/drafts/events" : "/events";
  const raw = await searchParams;
  const params = pickParams(raw, PARAMS);
  const view = archived ? undefined : raw.view === "latest" || raw.view === "upcoming" ? raw.view : undefined;
  if (view === "latest" && !params.sort) {
    params.sort = "created_at";
    params.order = "desc";
  }
  const resetHref = view ? `${path}?view=${view}` : path;
  const [page, facets] = await Promise.all([
    api.events({
      ...params,
      moved_to_drafts: view ? undefined : String(archived),
      upcoming_only: view === "upcoming" ? "true" : undefined,
      limit: "50",
    }),
    api.facets(),
  ]);
  const opts = (values: string[], label: (v: string) => string = (v) => v) =>
    values.map((v) => ({ value: v, label: label(v) }));

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-xl font-semibold tracking-tight">{archived ? "Draft events" : "Events"}</h1>
        <p className="text-sm text-ink-2">
          {nf.format(page.total)} events match.{" "}
          {archived ? "Used in a recorded draft." : view === "latest"
            ? "All saved events including past dates and draft history."
            : view === "upcoming" ? "Includes events used in drafts." : "Upcoming events still in the inbox."}
        </p>
        <nav aria-label="Event views" className="mt-3 flex flex-wrap gap-2 text-sm">
          {[
            ["/events", "Inbox"],
            ["/events?view=latest", "Latest events"],
            ["/events?view=upcoming", "All upcoming"],
            ["/drafts/events", "Draft events"],
          ].map(([url, label]) => (
            <Link key={url} className="view-link" href={url} aria-current={resetHref === url ? "page" : undefined}>
              {label}
            </Link>
          ))}
        </nav>
      </div>
      <Filters
        action={path}
        values={params}
        resetHref={resetHref}
        preserve={{ view, sort: params.sort, order: params.order }}
        fields={[
          { name: "q", label: "Search", type: "search", placeholder: "Event title" },
          { name: "region", label: "Region", type: "select", options: opts(facets.regions) },
          { name: "country", label: "Country", type: "select", options: opts(facets.countries) },
          { name: "keyword", label: "Keyword", type: "select", options: opts(facets.keywords) },
          { name: "from", label: "From", type: "date" },
          { name: "to", label: "To", type: "date" },
          {
            name: "status",
            label: "Lead status",
            type: "select",
            options: opts(facets.statuses, humanize),
          },
        ]}
      />
      <EventsTable page={page} params={{ ...params, view }} path={path} />
    </div>
  );
}
