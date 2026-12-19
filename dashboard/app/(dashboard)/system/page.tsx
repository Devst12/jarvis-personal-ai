import type { Activity, SystemStatus } from "@/lib/api";
import { serverApi } from "@/lib/server-api";
import SystemClient from "./client";

export default async function SystemPage() {
  const [status, activity] = await Promise.all([
    serverApi<SystemStatus>("system"),
    serverApi<{ items: Activity[] }>("activity?limit=60"),
  ]);
  return <SystemClient initialStatus={status} initialActivity={activity.items} />;
}
