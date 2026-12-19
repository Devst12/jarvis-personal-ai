import type { JarvisTask } from "@/lib/api";
import { serverApi } from "@/lib/server-api";
import TasksClient from "./client";

export default async function TasksPage() {
  const tasks = await serverApi<JarvisTask[]>("tasks?limit=100&offset=0");
  return <TasksClient initialTasks={tasks} />;
}
