"use server";

// Server action: update a lead's status through the API (keeps API_URL/API_TOKEN server-side).
// The API rejects the call without a valid session, so this action needs no check of its own.
import { revalidatePath } from "next/cache";

import { api, LEAD_STATUSES, type LeadStatus } from "@/lib/api";

function refreshLists() {
  for (const path of ["/leads", "/drafts", "/organizers", "/phone-leads", "/events", "/drafts/events", "/"]) {
    revalidatePath(path);
  }
}

export async function updateLeadStatus(formData: FormData): Promise<void> {
  const id = Number(formData.get("leadId"));
  const status = String(formData.get("status")) as LeadStatus;
  if (!Number.isInteger(id) || id <= 0 || !LEAD_STATUSES.includes(status)) {
    throw new Error("Invalid lead update");
  }
  await api.updateLead(id, { status });
  refreshLists();
}

export async function setDoNotContact(formData: FormData): Promise<void> {
  const id = Number(formData.get("organizerId"));
  const value = formData.get("value");
  if (!Number.isInteger(id) || id <= 0 || (value !== "true" && value !== "false")) {
    throw new Error("Invalid contact update");
  }
  await api.setDoNotContact(id, value === "true");
  refreshLists();
}
