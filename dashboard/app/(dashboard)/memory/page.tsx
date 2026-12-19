import type { MemoryItem } from "@/lib/api";
import { serverApi } from "@/lib/server-api";
import MemoryClient from "./client";

export default async function MemoryPage() {
  const items = await serverApi<MemoryItem[]>("memory?limit=20&offset=0");
  return <MemoryClient initialItems={items} />;
}
