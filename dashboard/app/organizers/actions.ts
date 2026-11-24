"use server";

// Server action: update a lead's status through the API (keeps API_URL/API_TOKEN server-side).
// TODO: check the signed-in user's permissions once auth exists (server actions are public
//       POST endpoints).
import { revalidatePath } from "next/cache";

import { api, LEAD_STATUSES, type LeadStatus } from "@/lib/api";

export async function updateLeadStatus(formData: FormData): Promise<void> {
  const id = Number(formData.get("leadId"));
  const status = String(formData.get("status")) as LeadStatus;
  if (!Number.isInteger(id) || id <= 0 || !LEAD_STATUSES.includes(status)) {
    throw new Error("Invalid lead update");
  }
  await api.updateLead(id, { status });
  revalidatePath("/organizers");
  revalidatePath("/");
}
