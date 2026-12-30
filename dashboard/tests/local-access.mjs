// Run against the local Compose dashboard with node --test tests/local-access.mjs.
// Set API_TEST_URL to the matching API base URL to check every saved lead across pages.
import assert from "node:assert/strict";
import test from "node:test";

const base = process.env.DASHBOARD_TEST_URL ?? "http://localhost:3000";

for (const [path, heading] of [
  ["/", "Overview"],
  ["/leads", "All leads"],
  ["/events", "Events"],
  ["/events?view=latest", "Events"],
  ["/events?view=upcoming", "Events"],
  ["/organizers", "Organizers"],
  ["/organizers?view=all", "Organizers"],
  ["/drafts", "Drafts created"],
  ["/drafts/events", "Draft events"],
  ["/phone-leads", "Phone leads"],
]) {
  test(`anonymous GET ${path} renders ${heading}`, async () => {
    const response = await fetch(new URL(path, base), { redirect: "manual" });
    assert.equal(response.status, 200);
    const html = await response.text();
    assert.match(html, new RegExp(`<h1[^>]*>${heading}</h1>`));
    assert.doesNotMatch(html, />\s*Sign (in|out)\s*</i);
    assert.equal(response.headers.get("set-cookie"), null);
  });
}

const apiBase = process.env.API_TEST_URL;

for (const [path, endpoint, unit] of [
  ["/events?view=latest", "/events", "events match"],
  ["/events?view=upcoming", "/events?upcoming_only=true", "events match"],
  ["/events", "/events?moved_to_drafts=false", "events match"],
  ["/drafts/events", "/events?moved_to_drafts=true", "events match"],
  ["/leads?has_phone=true", "/organizers?has_lead=true&has_phone=true", "leads"],
  ["/leads?has_email=true", "/organizers?has_lead=true&has_email=true", "leads"],
  ["/organizers?view=all", "/organizers", "organizers"],
]) {
  test(`${path} shows the API total`, { skip: !apiBase }, async () => {
    const url = new URL(endpoint, apiBase);
    url.searchParams.set("limit", "1");
    const [api, dashboard] = await Promise.all([fetch(url), fetch(new URL(path, base))]);
    assert.equal(api.status, 200);
    assert.equal(dashboard.status, 200);
    const { total } = await api.json();
    const text = (await dashboard.text()).replace(/<!--.*?-->/gs, "");
    assert.match(text, new RegExp(`>${total.toLocaleString("en")} ${unit}\\b`));
  });
}

test("All leads shows every API lead exactly once", { skip: !apiBase }, async () => {
  const expected = [];
  let total;
  do {
    const response = await fetch(new URL(`/leads?limit=500&offset=${expected.length}`, apiBase));
    assert.equal(response.status, 200);
    const page = await response.json();
    total = page.total;
    assert.ok(page.items.length || !total, "Missing API page");
    expected.push(...page.items.map((lead) => lead.id));
  } while (expected.length < total);

  const rendered = [];
  do {
    const response = await fetch(new URL(`/leads?offset=${rendered.length}`, base));
    assert.equal(response.status, 200);
    const html = await response.text();
    const ids = [...html.matchAll(/<input\b[^>]*name="leadId"[^>]*value="(\d+)"/g)];
    assert.ok(ids.length || !total, "Missing dashboard page");
    rendered.push(...ids.map((match) => Number(match[1])));
  } while (rendered.length < total);
  assert.equal(rendered.length, total);
  assert.equal(new Set(rendered).size, total);
  assert.deepEqual(new Set(rendered), new Set(expected));
});

test("local login redirects to Overview", async () => {
  const response = await fetch(new URL("/login", base), { redirect: "manual" });
  assert.equal(response.status, 307);
  assert.equal(new URL(response.headers.get("location"), base).pathname, "/");
});

test("unknown local routes have no authentication controls", async () => {
  const response = await fetch(new URL("/missing-local-route", base));
  assert.equal(response.status, 404);
  assert.doesNotMatch(await response.text(), />\s*Sign (in|out)\s*</i);
});
