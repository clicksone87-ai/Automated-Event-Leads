// Sortable, paginated events table. Sorting and paging are links that rewrite the query
// string, so the server does the work and the URL is always the source of truth.
// TODO: column visibility toggle + CSV export.
import Link from "next/link";

import { toQueryString, type EventItem, type Page, type Query } from "@/lib/api";
import { formatDate, formatDateTime, humanize, nf } from "@/lib/format";

const COLUMNS: { key: string; label: string; sortable: boolean; numeric?: boolean }[] = [
  { key: "start_date", label: "Date", sortable: true },
  { key: "title", label: "Event", sortable: true },
  { key: "city", label: "City", sortable: true },
  { key: "country", label: "Country", sortable: true },
  { key: "keyword", label: "Keyword", sortable: true },
  { key: "organizer", label: "Organizer", sortable: false },
  { key: "status", label: "Lead", sortable: false },
  { key: "score", label: "Score", sortable: true, numeric: true },
];

export function EventsTable({ page, params, path }: { page: Page<EventItem>; params: Query; path: string }) {
  const sort = params.sort ?? "start_date";
  const order = params.order ?? "asc";
  const href = (changes: Query) => `${path}${toQueryString({ ...params, ...changes })}`;
  const from = page.total ? page.offset + 1 : 0;
  const to = Math.min(page.offset + page.limit, page.total);

  return (
    <div className="overflow-hidden rounded-lg border border-line bg-surface">
      <div className="overflow-x-auto">
        <table className="w-full min-w-[900px] text-sm">
          <thead className="border-b border-line text-left text-xs text-ink-2">
            <tr>
              {COLUMNS.map((col) => {
                const active = sort === col.key;
                const nextOrder = active && order === "asc" ? "desc" : "asc";
                return (
                  <th
                    key={col.key}
                    scope="col"
                    aria-sort={active ? (order === "asc" ? "ascending" : "descending") : undefined}
                    className={`px-3 py-2 font-medium ${col.numeric ? "text-right" : ""}`}
                  >
                    {col.sortable ? (
                      <Link
                        href={href({ sort: col.key, order: nextOrder, offset: undefined })}
                        className="hover:text-ink"
                      >
                        {col.label}
                        {active ? (order === "asc" ? " ↑" : " ↓") : ""}
                      </Link>
                    ) : (
                      col.label
                    )}
                  </th>
                );
              })}
            </tr>
          </thead>
          <tbody>
            {page.items.map((e) => (
              <tr key={e.id} className="border-b border-line last:border-0 hover:bg-surface-2">
                <td className="tabular whitespace-nowrap px-3 py-2">
                  {e.date_tba ? (
                    <span className="rounded bg-surface-2 px-1.5 py-0.5 text-xs text-ink-2">
                      TBA
                    </span>
                  ) : (
                    formatDate(e.start_date)
                  )}
                </td>
                <td className="max-w-[320px] px-3 py-2 [overflow-wrap:anywhere]">
                  <a href={e.url} target="_blank" rel="noreferrer" className="hover:underline">
                    {e.title}
                  </a>
                  {params.view === "latest" && (
                    <div className="mt-1 text-xs text-muted">Added {formatDateTime(e.created_at)}</div>
                  )}
                </td>
                <td className="px-3 py-2">{e.city ?? "–"}</td>
                <td className="px-3 py-2">{e.country}</td>
                <td className="px-3 py-2 text-ink-2">{e.keyword}</td>
                <td className="max-w-[220px] px-3 py-2 [overflow-wrap:anywhere]">
                  {e.organizer_id ? (
                    <Link href={`/organizers?view=all&organizer_id=${e.organizer_id}`}
                      className="text-accent hover:underline">
                      {e.organizer_name || "View contact"}
                    </Link>
                  ) : "–"}
                </td>
                <td className="px-3 py-2 text-ink-2">
                  {e.lead_status ? humanize(e.lead_status) : "–"}
                </td>
                <td className="tabular px-3 py-2 text-right">
                  {e.lead_score != null ? nf.format(Math.round(e.lead_score)) : "–"}
                </td>
              </tr>
            ))}
            {!page.items.length ? (
              <tr>
                <td colSpan={COLUMNS.length} className="px-3 py-10 text-center text-muted">
                  No events match these filters.
                </td>
              </tr>
            ) : null}
          </tbody>
        </table>
      </div>
      <div className="flex items-center justify-between gap-2 border-t border-line px-3 py-2 text-sm text-ink-2">
        <span className="tabular">
          {nf.format(from)}–{nf.format(to)} of {nf.format(page.total)}
        </span>
        <div className="flex gap-2">
          {page.offset > 0 ? (
            <Link
              href={href({ offset: String(Math.max(0, page.offset - page.limit)) })}
              className="rounded-md px-2 py-1 hover:bg-surface-2"
            >
              Previous
            </Link>
          ) : null}
          {to < page.total ? (
            <Link
              href={href({ offset: String(page.offset + page.limit) })}
              className="rounded-md px-2 py-1 hover:bg-surface-2"
            >
              Next
            </Link>
          ) : null}
        </div>
      </div>
    </div>
  );
}
