// Typed client for the FastAPI backend. Server-side only: it reads API_URL / API_TOKEN from
// the server environment, so never import it from a "use client" component.
// TODO: generate these types from the API's OpenAPI schema (openapi-typescript).

const API_URL = process.env.API_URL ?? "http://localhost:8000";
const API_TOKEN = process.env.API_TOKEN;

export type LeadStatus = "new" | "contacted" | "replied" | "closed";
export const LEAD_STATUSES: LeadStatus[] = ["new", "contacted", "replied", "closed"];

export type Query = Record<string, string | undefined>;

export interface Page<T> {
  items: T[];
  total: number;
  limit: number;
  offset: number;
}

export interface EventItem {
  id: number;
  source: string;
  url: string;
  title: string;
  start_date: string | null;
  end_date: string | null;
  date_tba: boolean;
  city: string | null;
  country: string;
  region: string;
  venue: string | null;
  keyword: string;
  lang: string;
  organizer_id: number | null;
  organizer_name: string | null;
  lead_status: LeadStatus | null;
  lead_score: number | null;
}

export interface Lead {
  id: number;
  organizer_id: number;
  status: LeadStatus;
  score: number;
  needs: string[];
  score_breakdown: Record<string, number>;
  gmail_draft_id: string | null;
  contacted_at: string | null;
  notes: string | null;
  updated_at: string;
}

export interface Organizer {
  id: number;
  name: string;
  country: string;
  website: string | null;
  domain: string | null;
  profile_url: string | null;
  socials: Record<string, string>;
  emails: string[];
  event_count: number;
  next_event_date: string | null;
  lead: Lead | null;
}

export interface MonthCount {
  month: string;
  count: number;
}

export interface CityCount {
  city: string;
  country: string;
  count: number;
}

export interface Stats {
  kpis: {
    total_events: number;
    upcoming_events: number;
    organizers: number;
    leads_by_status: Record<LeadStatus, number>;
    avg_lead_score: number | null;
    last_run_at: string | null;
    last_run_status: string | null;
  };
  events_by_month: MonthCount[];
  top_cities: CityCount[];
  by_region: { region: string; count: number }[];
}

export interface Facets {
  regions: string[];
  countries: string[];
  keywords: string[];
  statuses: LeadStatus[];
}

export function toQueryString(params: Query): string {
  const sp = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) if (value) sp.set(key, value);
  const s = sp.toString();
  return s ? `?${s}` : "";
}

/** Pick known string params out of Next's searchParams object. */
export function pickParams(
  searchParams: Record<string, string | string[] | undefined>,
  keys: readonly string[],
): Query {
  const out: Query = {};
  for (const key of keys) {
    const value = searchParams[key];
    out[key] = Array.isArray(value) ? value[0] : value;
  }
  return out;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_URL}${path}`, {
    ...init,
    cache: "no-store",
    headers: {
      "Content-Type": "application/json",
      ...(API_TOKEN ? { Authorization: `Bearer ${API_TOKEN}` } : {}),
      ...init?.headers,
    },
  });
  if (!res.ok) throw new Error(`API ${res.status} on ${path.split("?")[0]}`);
  return (await res.json()) as T;
}

export const api = {
  stats: (q: Query = {}) => request<Stats>(`/events/stats${toQueryString(q)}`),
  facets: () => request<Facets>("/events/facets"),
  events: (q: Query = {}) => request<Page<EventItem>>(`/events${toQueryString(q)}`),
  organizers: (q: Query = {}) => request<Page<Organizer>>(`/organizers${toQueryString(q)}`),
  updateLead: (id: number, body: { status?: LeadStatus; notes?: string }) =>
    request<Lead>(`/leads/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
};
