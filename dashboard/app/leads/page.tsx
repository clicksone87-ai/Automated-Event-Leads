import OrganizerList from "@/components/OrganizerList";

export const dynamic = "force-dynamic";

export default function LeadsPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  return <OrganizerList searchParams={searchParams} view="leads" />;
}
