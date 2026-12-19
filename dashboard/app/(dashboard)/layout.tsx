import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { DashboardShell } from "@/components/dashboard-shell";
import { serverApi } from "@/lib/server-api";
import { SystemStatus } from "@/lib/api";

export default async function DashboardLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  if (!(await cookies()).has("jarvis_token")) redirect("/login");
  const status = await serverApi<SystemStatus>("system").catch(() => null);
  return <DashboardShell initialOnline={status !== null}>{children}</DashboardShell>;
}
