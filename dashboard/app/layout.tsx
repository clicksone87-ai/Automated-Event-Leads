// Root layout: top navigation + page container.
// Pages redirect to /login when the API answers 401 (lib/api.ts).
import type { Metadata } from "next";
import { cookies } from "next/headers";
import Link from "next/link";
import { signOut } from "./login/actions";
import { loginEnabled, SESSION_COOKIE } from "@/lib/api";
import "./globals.css";

export const metadata: Metadata = {
  title: "Event leads",
  description: "Event organisers who may need posters, carousels, landing pages or websites.",
};

const NAV = [
  { href: "/", label: "Overview" },
  { href: "/events", label: "Events" },
  { href: "/organizers", label: "Organizers" },
  { href: "/drafts", label: "Drafts created" },
];

export default async function RootLayout({ children }: { children: React.ReactNode }) {
  const signedIn = loginEnabled && (await cookies()).has(SESSION_COOKIE);
  return (
    <html lang="en">
      <body className="min-h-screen">
        <header className="border-b border-line bg-surface">
          <div className="mx-auto flex max-w-7xl flex-wrap items-center gap-x-8 gap-y-2 px-4 py-3">
            <Link href="/" className="font-semibold tracking-tight">
              Event leads
            </Link>
            <nav className="flex gap-1 text-sm" aria-label="Main">
              {NAV.map((item) => (
                <Link
                  key={item.href}
                  href={item.href}
                  className="rounded-md px-3 py-1.5 text-ink-2 hover:bg-surface-2 hover:text-ink"
                >
                  {item.label}
                </Link>
              ))}
            </nav>
            {signedIn && (
              <form action={signOut} className="ml-auto">
                <button type="submit" className="rounded-md px-3 py-1.5 text-sm text-ink-2 hover:bg-surface-2">
                  Sign out
                </button>
              </form>
            )}
          </div>
        </header>
        <main className="mx-auto max-w-7xl px-4 py-6">{children}</main>
        <footer className="mx-auto max-w-7xl px-4 py-6 text-sm text-ink-2">
          City data from{" "}
          <a className="underline" href="https://www.geonames.org">
            GeoNames
          </a>{" "}
          (CC BY 4.0)
        </footer>
      </body>
    </html>
  );
}
