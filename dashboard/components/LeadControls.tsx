"use client";

import { useState } from "react";
import { useFormStatus } from "react-dom";
import { updateLeadStatus } from "@/app/organizers/actions";

export function ContactButton({ blocked, name }: { blocked: boolean; name: string }) {
  const { pending } = useFormStatus();
  return (
    <button type="submit" disabled={pending}
      aria-label={`${blocked ? "Allow contact with" : "Mark do not contact:"} ${name}`}
      className="min-h-8 text-xs text-muted hover:underline">
      {pending ? "Updating…" : blocked ? "Allow contact" : "Mark do not contact"}
    </button>
  );
}

export function LeadStatusForm({ id, name, status, options }: {
  id: number;
  name: string;
  status: string;
  options: { value: string; label: string }[];
}) {
  const [value, setValue] = useState(status);
  const [feedback, setFeedback] = useState("");
  const pending = feedback === "Saving…";
  async function submit(data: FormData) {
    setFeedback("Saving…");
    try {
      await updateLeadStatus(data);
      setFeedback("Saved");
    } catch {
      setFeedback("Save failed. Try again.");
    }
  }
  return (
    <form action={submit}>
      <input type="hidden" name="leadId" value={id} />
      <div className="flex gap-1">
        <select name="status" value={value} disabled={pending}
          onChange={(event) => { setValue(event.target.value); setFeedback(""); }}
          aria-label={`Lead status for ${name}`}
          className="h-9 rounded-md border border-line bg-surface px-1 text-sm">
          {options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
        </select>
        <button type="submit" disabled={pending}
          className="h-9 rounded-md border border-line px-2 text-xs hover:bg-surface-2">
          Save
        </button>
      </div>
      <span className="text-xs text-accent" role="status">{feedback}</span>
    </form>
  );
}
