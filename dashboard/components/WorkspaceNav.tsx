"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

const NAV = [
  { href: "/", label: "Overview" },
  { href: "/leads", label: "All leads" },
  { href: "/events", label: "Events" },
  { href: "/organizers", label: "Organizers" },
  { href: "/drafts", label: "Drafts created" },
  { href: "/phone-leads", label: "Phone leads" },
];

export function WorkspaceNav() {
  const path = usePathname();
  return (
    <nav className="flex flex-wrap gap-1 text-sm" aria-label="Main">
              {NAV.map((item) => (
                <Link
                  key={item.href}
                  href={item.href}
                  aria-current={(item.href === "/" ? path === "/" : path.startsWith(item.href)) ? "page" : undefined}
                  className="rounded-md px-3 py-1.5 text-ink-2 hover:bg-surface-2 hover:text-ink"
                >
                  {item.label}
                </Link>
              ))}
            </nav>
  );
}
