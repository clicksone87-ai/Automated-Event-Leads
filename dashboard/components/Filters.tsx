// One row of filters above the data. A plain GET form, so filters live in the URL
// (shareable, back-button friendly) and no client JS is needed.
// TODO: auto-submit on change with a small client wrapper (keep the form as fallback).
import Link from "next/link";

import type { Query } from "@/lib/api";

export type FilterField = { name: string; label: string } & (
  | { type: "select"; options: { value: string; label: string }[]; noAll?: boolean }
  | { type: "date" }
  | { type: "search"; placeholder?: string }
);

const control =
  "h-9 rounded-md border border-line bg-surface px-2 text-sm text-ink focus:outline-2 focus:outline-accent";

export function Filters({
  action,
  fields,
  values,
  preserve = {},
  resetHref = action,
}: {
  action: string;
  fields: FilterField[];
  values: Query;
  preserve?: Query;
  resetHref?: string;
}) {
  return (
    <form
      // Remount uncontrolled fields when Reset or browser navigation changes the query.
      key={JSON.stringify(values)}
      action={action}
      method="get"
      className="flex flex-wrap items-end gap-3 rounded-lg border border-line bg-surface p-3"
    >
      {Object.entries(preserve).map(([name, value]) =>
        value ? <input key={name} type="hidden" name={name} value={value} /> : null,
      )}
      {fields.map((field) => (
        <label key={field.name} className="flex min-w-0 flex-col gap-1 text-xs text-ink-2">
          {field.label}
          {field.type === "select" ? (
            <select name={field.name} defaultValue={values[field.name] ?? ""} className={control}>
              {field.noAll ? null : <option value="">All</option>}
              {field.options.map((o) => (
                <option key={o.value} value={o.value}>
                  {o.label}
                </option>
              ))}
            </select>
          ) : (
            <input
              type={field.type}
              maxLength={field.type === "search" ? 200 : undefined}
              name={field.name}
              defaultValue={values[field.name] ?? ""}
              placeholder={field.type === "search" ? field.placeholder : undefined}
              className={`${control} ${field.type === "search" ? "w-48" : ""}`}
            />
          )}
        </label>
      ))}
      <div className="flex gap-2">
        <button
          type="submit"
          className="h-9 rounded-md bg-accent px-3 text-sm font-medium text-accent-ink"
        >
          Apply
        </button>
        <Link
          href={resetHref}
          className="flex h-9 items-center rounded-md px-3 text-sm text-ink-2 hover:bg-surface-2"
        >
          Reset
        </Link>
      </div>
    </form>
  );
}
