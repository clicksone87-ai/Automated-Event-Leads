// Organizers ranked by lead score, with needs, contacts and an inline status update.
// TODO: organizer detail drawer (events list, score breakdown, notes editor).
import Link from "next/link";
import { isSupportedCountry, parsePhoneNumberFromString } from "libphonenumber-js";

import { Filters } from "@/components/Filters";
import { api, LEAD_STATUSES, NEEDS, pickParams, toQueryString } from "@/lib/api";
import { formatDate, humanize, nf } from "@/lib/format";

import { setDoNotContact } from "@/app/organizers/actions";
import { ContactButton, LeadStatusForm } from "@/components/LeadControls";

const statusOptions = LEAD_STATUSES.map((s) => ({ value: s, label: humanize(s) }));

const PARAMS = [
  "q",
  "country",
  "status",
  "has_contact",
  "has_email",
  "has_phone",
  "need",
  "sort",
  "order",
  "offset",
] as const;

export default async function OrganizersPage({
  searchParams,
  view = "organizers",
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
  view?: "organizers" | "leads" | "drafts" | "phone-leads";
}) {
  const path = `/${view}`;
  const allLeads = view === "leads";
  const drafted = view === "drafts";
  const rawParams = await searchParams;
  const directory = view === "organizers" && rawParams.view === "all";
  const emailQueue = view === "organizers" && !directory;
  const phoneQueue = view === "phone-leads";
  const selectedId = directory && typeof rawParams.organizer_id === "string" &&
    /^[1-9]\d{0,9}$/.test(rawParams.organizer_id) ? rawParams.organizer_id : undefined;
  const resetHref = directory ? "/organizers?view=all" : path;
  const title = {
    leads: "All leads",
    organizers: "Organizers",
    drafts: "Drafts created",
    "phone-leads": "Phone leads",
  }[view];
  const params = pickParams(rawParams, PARAMS);
  if (emailQueue || phoneQueue) {
    params.status = undefined;
    params.has_contact = undefined;
    if (emailQueue) params.has_email = undefined;
    if (phoneQueue) params.has_phone = undefined;
  }
  params.sort ||= "score";
  params.order ||= "desc";
  const query = { ...params };
  if (allLeads) query.has_lead = "true";
  else if (directory) query.organizer_id = selectedId;
  else if (phoneQueue) query.phone_ready = "true";
  else query.drafted = String(drafted);
  const [page, countries, allowance] = await Promise.all([
    api.organizers({ ...query, limit: "50" }),
    api.organizerCountries(allLeads),
    drafted ? api.draftAllowance() : null,
  ]);
  const href = (changes: Record<string, string | undefined>) =>
    `${path}${toQueryString({ ...params, view: directory ? "all" : undefined, ...changes })}`;
  const to = Math.min(page.offset + page.limit, page.total);

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-xl font-semibold tracking-tight">{title}</h1>
        {view === "organizers" && (
          <nav aria-label="Organizer views" className="my-3 flex flex-wrap gap-2 text-sm">
            <Link href="/organizers" className="view-link" aria-current={emailQueue ? "page" : undefined}>Email queue</Link>
            <Link href="/organizers?view=all" className="view-link" aria-current={directory && !selectedId ? "page" : undefined}>All organizers</Link>
          </nav>
        )}
        {drafted && <Link className="text-accent underline" href="/drafts/events">View draft events</Link>}
        {allowance && <p className="text-sm text-ink-2">
          {allowance.used} of {allowance.limit} daily Gmail draft slots used. Resets at midnight Karachi time.
        </p>}
        <p className="text-sm text-ink-2">
          {allLeads ? (
            <>{nf.format(page.total)} leads. Includes past events, recorded drafts and leads without contact details.</>
          ) : emailQueue ? (
            <>{nf.format(page.total)} new organizers with email, an upcoming event and no recorded draft.{" "}
              <Link className="text-accent underline" href="/leads">View all leads</Link>
            </>
          ) : drafted ? (
            <>{nf.format(page.total)} lead records in draft history. Includes shared inboxes and drafts already sent.</>
          ) : selectedId ? "Organizer for the selected event" : <>{nf.format(page.total)} organizers.</>}
        </p>
      </div>
      <Filters
        action={path}
        resetHref={resetHref}
        preserve={{ view: directory ? "all" : undefined }}
        values={params}
        fields={[
          { name: "q", label: "Search", type: "search", placeholder: "Organizer name" },
          {
            name: "country",
            label: "Country",
            type: "select",
            options: countries.map((c) => ({ value: c, label: c })),
          },
          ...(!emailQueue && !phoneQueue ? [{
            name: "status",
            label: "Lead status",
            type: "select" as const,
            options: statusOptions,
          }, {
            name: "has_contact",
            label: "Contact info",
            type: "select" as const,
            options: [
              { value: "true", label: "Has email or phone" },
              { value: "false", label: "No contact" },
            ],
          }] : []),
          ...(emailQueue ? [] : [{
            name: "has_email",
            label: "Email",
            type: "select" as const,
            options: [
              { value: "true", label: "Has email" },
              { value: "false", label: "No email" },
            ],
          }]),
          ...(phoneQueue ? [] : [{
            name: "has_phone",
            label: "Phone",
            type: "select" as const,
            options: [
              { value: "true", label: "Has phone" },
              { value: "false", label: "No phone" },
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
          <table className="organizer-table w-full min-w-[980px] text-sm">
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
                  <td className="max-w-[260px] px-3 py-2 [overflow-wrap:anywhere]">
                    <div className="font-medium">{o.name}</div>
                    {allLeads && o.lead?.notes && !o.do_not_contact && (
                      <details className="text-xs text-ink-2">
                        <summary className="cursor-pointer">Lead notes</summary>
                        <p className="whitespace-pre-wrap break-words">{o.lead.notes}</p>
                      </details>
                    )}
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
                  <td data-label="Country" className="px-3 py-2">{o.country}</td>
                  <td data-label="Events" className="tabular px-3 py-2 text-right">{nf.format(o.event_count)}</td>
                  <td data-label="Next event" className="tabular whitespace-nowrap px-3 py-2">
                    {o.next_event_date ? formatDate(o.next_event_date) : "–"}
                  </td>
                  <td data-label="Score" className="tabular px-3 py-2 text-right font-medium">
                    {o.lead ? Math.round(o.lead.score) : "–"}
                  </td>
                  <td data-label="Needs" className="px-3 py-2">
                    <div className="flex flex-wrap gap-1">
                      {(o.lead?.needs ?? []).map((n) => (
                        <span key={n} className="rounded bg-surface-2 px-1.5 py-0.5 text-xs text-ink-2">
                          {humanize(n)}
                        </span>
                      ))}
                    </div>
                  </td>
                  <td data-label="Contact" className="min-w-[178px] max-w-[220px] px-3 py-2 text-ink-2 [overflow-wrap:anywhere]">
                    {o.do_not_contact ? (
                      <span className="font-medium">Do not contact</span>
                    ) : (
                      <div className="space-y-0.5">
                        {!o.emails.length && !o.phones.length && "–"}
                        {o.emails.map((email) => <div key={email} className="select-all">{email}</div>)}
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
                      <ContactButton name={o.name} blocked={o.do_not_contact} />
                    </form>
                    {o.lead?.gmail_draft_id ? (
                      <span className="ml-1 text-xs text-muted">(draft recorded)</span>
                    ) : null}
                  </td>
                  <td data-label="Lead status" className="px-3 py-2">
                    {o.lead ? (
                      <LeadStatusForm id={o.lead.id} name={o.name} status={o.lead.status} options={statusOptions} />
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
