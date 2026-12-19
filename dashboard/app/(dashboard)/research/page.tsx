import type { PageResult, ReportSummary, ResearchJob } from "@/lib/api";
import { serverApi } from "@/lib/server-api";
import ResearchClient from "./client";

export default async function ResearchPage() {
  const [reports, running, queued] = await Promise.all([
    serverApi<PageResult<ReportSummary>>("reports?kind=research&limit=12&offset=0"),
    serverApi<PageResult<ResearchJob>>("research/jobs?status=running&limit=20"),
    serverApi<PageResult<ResearchJob>>("research/jobs?status=queued&limit=20"),
  ]);
  return <ResearchClient initialReports={reports} initialJobs={[...running.items, ...queued.items]} />;
}
