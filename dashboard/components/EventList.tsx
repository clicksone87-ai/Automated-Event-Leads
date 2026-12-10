// Events: filter by region / country / keyword / date range / lead status, sort, paginate.
// TODO: saved views ("EU conferences next 90 days") stored per user.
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
  const params = pickParams(await searchParams, PARAMS);
  const [page, facets] = await Promise.all([
    api.events({ ...params, moved_to_drafts: String(archived), limit: "50" }),
    api.facets(),
  ]);
  const opts = (values: string[], label: (v: string) => string = (v) => v) =>
    values.map((v) => ({ value: v, label: label(v) }));

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-xl font-semibold tracking-tight">{archived ? "Draft events" : "Events"}</h1>
        <p className="text-sm text-ink-2">{nf.format(page.total)} events match</p>
      </div>
      <Filters
        action={path}
        values={params}
        preserve={{ sort: params.sort, order: params.order }}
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
      <EventsTable page={page} params={params} path={path} />
    </div>
  );
}
