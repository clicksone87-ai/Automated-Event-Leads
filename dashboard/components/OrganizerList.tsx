// Organizers ranked by lead score, with needs, contacts and an inline status update.
// TODO: organizer detail drawer (events list, score breakdown, notes editor).
import Link from "next/link";
import { isSupportedCountry, parsePhoneNumberFromString } from "libphonenumber-js";

import { Filters } from "@/components/Filters";
import { api, LEAD_STATUSES, NEEDS, pickParams, toQueryString } from "@/lib/api";
import { formatDate, humanize, nf } from "@/lib/format";

import { setDoNotContact, updateLeadStatus } from "@/app/organizers/actions";

const PARAMS = [
  "q",
  "country",
  "status",
  "has_contact",
  "has_email",
  "need",
  "sort",
  "order",
  "offset",
] as const;

export default async function OrganizersPage({
  searchParams,
  drafted = false,
  phoneReady = false,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
  drafted?: boolean;
  phoneReady?: boolean;
}) {
  const path = phoneReady ? "/phone-leads" : drafted ? "/drafts" : "/organizers";
  const rawParams = await searchParams;
  const params = pickParams(rawParams, PARAMS);
  const emailQueue = !drafted && !phoneReady;
  if (emailQueue) {
    params.has_contact = undefined;
    params.has_email = "true";
  } else if (rawParams.has_contact === undefined) params.has_contact = "true";
  params.sort ||= "score";
  params.order ||= "desc";
  const [page, facets, allowance] = await Promise.all([
    api.organizers({ ...params, ...(phoneReady ? { phone_ready: "true" } : { drafted: String(drafted) }), limit: "50" }),
    api.facets(),
    drafted ? api.draftAllowance() : null,
  ]);
  const href = (changes: Record<string, string | undefined>) =>
    `${path}${toQueryString({ ...params, ...changes })}`;
  const to = Math.min(page.offset + page.limit, page.total);

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-xl font-semibold tracking-tight">{phoneReady ? "Phone leads" : drafted ? "Drafts created" : "Organizers"}</h1>
        {drafted && <Link className="text-accent underline" href="/drafts/events">View draft events</Link>}
        {allowance && <p className="text-sm text-ink-2">
          {allowance.used} of {allowance.limit} daily Gmail draft slots used. Resets at midnight Karachi time.
        </p>}
        <p className="text-sm text-ink-2">
          {emailQueue ? (
            <>{nf.format(page.total)} organizers with an email and no recorded draft.{" "}
              <Link className="text-accent underline" href="/drafts">View prepared drafts</Link>
            </>
          ) : <>{nf.format(page.total)} organizers.</>}
        </p>
      </div>
      <Filters
        action={path}
        values={params}
        fields={[
          { name: "q", label: "Search", type: "search", placeholder: "Organizer name" },
          {
            name: "country",
            label: "Country",
            type: "select",
            options: facets.countries.map((c) => ({ value: c, label: c })),
          },
          {
            name: "status",
            label: "Lead status",
            type: "select",
            options: LEAD_STATUSES.map((s) => ({ value: s, label: humanize(s) })),
          },
          ...(emailQueue ? [] : [{
            name: "has_contact",
            label: "Contact info",
            type: "select" as const,
            options: [
              { value: "true", label: "Has email or phone" },
              { value: "false", label: "No contact" },
            ],
          },
          {
            name: "has_email",
            label: "Email",
            type: "select" as const,
            options: [
              { value: "true", label: "Has email" },
              { value: "false", label: "No email" },
            ],
          }]),
          {
            name: "need",
            label: "Needs",
            type: "select",
            options: [
              { value: "design", label: "Any design" },
              { value: "it", label: "Any IT service" },
              { value: "asked", label: "Asked for services" },
              ...NEEDS.map((n) => ({ value: n, label: humanize(n) })),
            ],
          },
          {
            name: "sort",
            label: "Sort by",
            type: "select",
            noAll: true,
            options: [
              { value: "score", label: "Score" },
              { value: "events", label: "Events" },
              { value: "next_event", label: "Next event" },
              { value: "name", label: "Name" },
            ],
          },
          {
            name: "order",
            label: "Order",
            type: "select",
            noAll: true,
            options: [
              { value: "asc", label: "Ascending" },
              { value: "desc", label: "Descending" },
            ],
          },
        ]}
      />

      <div className="overflow-hidden rounded-lg border border-line bg-surface">
        <div className="overflow-x-auto">
          <table className="w-full min-w-[980px] text-sm">
            <thead className="border-b border-line text-left text-xs text-ink-2">
              <tr>
                <th scope="col" className="px-3 py-2 font-medium">Organizer</th>
                <th scope="col" className="px-3 py-2 font-medium">Country</th>
                <th scope="col" className="px-3 py-2 text-right font-medium">Events</th>
                <th scope="col" className="px-3 py-2 font-medium">Next event</th>
                <th scope="col" className="px-3 py-2 text-right font-medium">Score</th>
                <th scope="col" className="px-3 py-2 font-medium">Needs</th>
                <th scope="col" className="px-3 py-2 font-medium">Contact</th>
                <th scope="col" className="px-3 py-2 font-medium">Lead status</th>
              </tr>
            </thead>
            <tbody>
              {page.items.map((o) => (
                <tr key={o.id} className="border-b border-line last:border-0 hover:bg-surface-2">
                  <td className="max-w-[260px] px-3 py-2">
                    <div className="truncate font-medium">{o.name}</div>
                    {o.request_url ? (
                      <a
                        href={o.request_url}
                        target="_blank"
                        rel="noreferrer"
                        className="block text-xs font-medium text-accent hover:underline"
                      >
                        Asked for IT services
                      </a>
                    ) : null}
                    {o.website ? (
                      <a
                        href={o.website}
                        target="_blank"
                        rel="noreferrer"
                        className="block truncate text-xs text-ink-2 hover:underline"
                      >
                        {o.domain ?? o.website}
                      </a>
                    ) : (
                      <span className="text-xs text-muted">No website</span>
                    )}
                    {o.site_issues.map((issue) => (
                      <div key={issue} className="text-xs text-ink-2">
                        {issue}
                      </div>
                    ))}
                  </td>
                  <td className="px-3 py-2">{o.country}</td>
                  <td className="tabular px-3 py-2 text-right">{nf.format(o.event_count)}</td>
                  <td className="tabular whitespace-nowrap px-3 py-2">
                    {o.next_event_date ? formatDate(o.next_event_date) : "–"}
                  </td>
                  <td className="tabular px-3 py-2 text-right font-medium">
                    {o.lead ? Math.round(o.lead.score) : "–"}
                  </td>
                  <td className="px-3 py-2">
                    <div className="flex flex-wrap gap-1">
                      {(o.lead?.needs ?? []).map((n) => (
                        <span key={n} className="rounded bg-surface-2 px-1.5 py-0.5 text-xs text-ink-2">
                          {humanize(n)}
                        </span>
                      ))}
                    </div>
                  </td>
                  <td className="max-w-[200px] truncate px-3 py-2 text-ink-2">
                    {o.do_not_contact ? (
                      <span className="font-medium">Do not contact</span>
                    ) : (
                      <div className="space-y-0.5">
                        <div>{o.emails[0] ?? (o.phones[0] ? "" : "–")}</div>
                        {o.phones.map((phone) => {
                          const number = parsePhoneNumberFromString(
                            phone.replace(/^00/, "+"),
                            isSupportedCountry(o.country) ? o.country : undefined,
                          );
                          const message = o.whatsapp_message;
                          return <div key={phone} className="text-xs whitespace-normal">
                            {phone}{" "}
                            {message && number?.isValid() && (
                              <a className="whatsapp-action" target="_blank" rel="noreferrer" aria-label={`Message ${o.name} on WhatsApp at ${phone}`}
                                href={`https://wa.me/${number.number.slice(1)}?text=${encodeURIComponent(message)}`}>
                                <img src="/whatsapp.svg" width="20" height="20" alt="" /> WhatsApp
                              </a>
                            )}
                          </div>;
                        })}
                        {o.whatsapp_message && <details className="whitespace-normal text-xs">
                          <summary>Prepared WhatsApp message</summary>
                          <p>{o.whatsapp_message}</p>
                        </details>}
                      </div>
                    )}
                    <form action={setDoNotContact}>
                      <input type="hidden" name="organizerId" value={o.id} />
                      <input type="hidden" name="value" value={String(!o.do_not_contact)} />
                      <button
                        type="submit"
                        aria-label={`${o.do_not_contact ? "Allow contact with" : "Mark do not contact:"} ${o.name}`}
                        className="text-xs text-muted hover:underline"
                      >
                        {o.do_not_contact ? "Allow contact" : "Mark do not contact"}
                      </button>
                    </form>
                    {o.lead?.gmail_draft_id ? (
                      <span className="ml-1 text-xs text-muted">(draft ready)</span>
                    ) : null}
                  </td>
                  <td className="px-3 py-2">
                    {o.lead ? (
                      <form action={updateLeadStatus} className="flex gap-1">
                        <input type="hidden" name="leadId" value={o.lead.id} />
                        <select
                          name="status"
                          defaultValue={o.lead.status}
                          aria-label={`Lead status for ${o.name}`}
                          className="h-8 rounded-md border border-line bg-surface px-1 text-sm"
                        >
                          {LEAD_STATUSES.map((s) => (
                            <option key={s} value={s}>
                              {humanize(s)}
                            </option>
                          ))}
                        </select>
                        <button
                          type="submit"
                          className="h-8 rounded-md border border-line px-2 text-xs hover:bg-surface-2"
                        >
                          Save
                        </button>
                      </form>
                    ) : (
                      "–"
                    )}
                  </td>
                </tr>
              ))}
              {!page.items.length ? (
                <tr>
                  <td colSpan={8} className="px-3 py-10 text-center text-muted">
                    No organizers match these filters.
                  </td>
                </tr>
              ) : null}
            </tbody>
          </table>
        </div>
        <div className="flex items-center justify-between border-t border-line px-3 py-2 text-sm text-ink-2">
          <span className="tabular">
            {nf.format(page.total ? page.offset + 1 : 0)}–{nf.format(to)} of {nf.format(page.total)}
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
    </div>
  );
}
