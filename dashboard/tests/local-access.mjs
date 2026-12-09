// Run against the local Compose dashboard with node --test tests/local-access.mjs.
import assert from "node:assert/strict";
import test from "node:test";

const base = process.env.DASHBOARD_TEST_URL ?? "http://localhost:3000";

for (const [path, heading] of [["/", "Overview"], ["/events", "Events"], ["/organizers", "Organizers"], ["/drafts", "Drafts created"]]) {
  test(`anonymous GET ${path} renders ${heading}`, async () => {
    const response = await fetch(new URL(path, base), { redirect: "manual" });
    assert.equal(response.status, 200);
    const html = await response.text();
    assert.match(html, new RegExp(`<h1[^>]*>${heading}</h1>`));
    assert.doesNotMatch(html, />\s*Sign (in|out)\s*</i);
    assert.equal(response.headers.get("set-cookie"), null);
  });
}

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
