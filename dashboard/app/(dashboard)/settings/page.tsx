import type { JarvisSettings } from "@/lib/api";
import { serverApi } from "@/lib/server-api";
import SettingsClient from "./client";

export default async function SettingsPage() {
  const settings = await serverApi<JarvisSettings>("settings");
  return <SettingsClient initialSettings={settings} />;
}
