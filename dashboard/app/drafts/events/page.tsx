import EventList from "@/components/EventList";

export const dynamic = "force-dynamic";

export default function Page({ searchParams }: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  return <EventList searchParams={searchParams} archived />;
}
