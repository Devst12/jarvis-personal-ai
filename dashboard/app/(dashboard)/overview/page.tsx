import { serverApi } from "@/lib/server-api";
import type { Activity, Briefing, Overview } from "@/lib/api";
import OverviewClient from "./client";

export default async function OverviewPage() {
  const [overview, activity, briefings] = await Promise.all([
    serverApi<Overview>("overview"),
    serverApi<{ items: Activity[] }>("activity?limit=12"),
    serverApi<{ items: { id: number }[] }>("briefings?limit=1&offset=0"),
  ]);
  const briefing = briefings.items[0]
    ? await serverApi<Briefing>(`briefings/${briefings.items[0].id}`)
    : null;
  return <OverviewClient initialOverview={overview} initialActivity={activity.items} initialBriefing={briefing} />;
}
