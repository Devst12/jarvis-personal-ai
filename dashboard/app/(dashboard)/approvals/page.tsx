import type { Approval } from "@/lib/api";
import { serverApi } from "@/lib/server-api";
import ApprovalsClient from "./client";

export default async function ApprovalsPage() {
  const items = await serverApi<Approval[]>("approvals?status=pending&limit=20&offset=0");
  return <ApprovalsClient initialItems={items} />;
}
