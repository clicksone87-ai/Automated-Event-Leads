"use server";

// Server action: update a lead's status through the API (keeps API_URL/API_TOKEN server-side).
// The API rejects the call without a valid session, so this action needs no check of its own.
import { revalidatePath } from "next/cache";

import { api, LEAD_STATUSES, type LeadStatus } from "@/lib/api";

export async function updateLeadStatus(formData: FormData): Promise<void> {
  const id = Number(formData.get("leadId"));
  const status = String(formData.get("status")) as LeadStatus;
  if (!Number.isInteger(id) || id <= 0 || !LEAD_STATUSES.includes(status)) {
    throw new Error("Invalid lead update");
  }
  await api.updateLead(id, { status });
  revalidatePath("/drafts");
  revalidatePath("/organizers");
  revalidatePath("/");
}

export async function setDoNotContact(formData: FormData): Promise<void> {
  const id = Number(formData.get("organizerId"));
  if (!Number.isInteger(id) || id <= 0) throw new Error("Invalid organizer");
  await api.setDoNotContact(id, formData.get("value") === "true");
  revalidatePath("/drafts");
  revalidatePath("/organizers");
}
