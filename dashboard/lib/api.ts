export class ApiError extends Error {
  constructor(message: string, readonly status: number) {
    super(message);
    this.name = "ApiError";
  }
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const normalized = path.replace(/^\/+/, "");
  const response = await fetch(`/api/proxy/${normalized}`, {
    ...init,
    cache: "no-store",
    headers: {
      ...(init.body && !(init.body instanceof FormData)
        ? { "Content-Type": "application/json" }
        : {}),
      ...init.headers,
    },
  });
  const body: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    const detail =
      typeof body === "object" && body !== null && "detail" in body
        ? String(body.detail)
        : `Request failed (${response.status}).`;
    throw new ApiError(detail, response.status);
  }
  return body as T;
}

export function jsonBody(value: unknown): string {
  return JSON.stringify(value);
}

export type PageResult<T> = { total: number; limit: number; offset: number; items: T[] };
export type NextRun = { id: number; name: string; kind: string; next_run_at: string | null };
export type Overview = {
  articles_today: number;
  reports_total: number;
  running_tasks: number;
  failed_runs: number;
  pending_approvals: number;
  llm_requests_today: number;
  last_briefing_at: string | null;
  next_runs: NextRun[];
};
export type Activity = {
  type: string; id: number; at: string; title: string; detail: string; status: string;
};
export type Article = {
  id: number; title: string; url: string | null; source: string | null; category: string;
  published_at: string | null; summary: string | null; importance: number | null;
  importance_reason: string | null; cluster_count: number;
};
export type ReportSummary = { id: number; title: string; kind: string; created_at: string; file?: string | null };
export type ReportDetail = ReportSummary & { markdown: string; meta: Record<string, unknown> };
export type ResearchJob = {
  id: number; topic: string; depth: string; status: string; stage: string; progress: number;
  report_id: number | null; error: string | null; updated_at: string;
};
export type MemoryItem = {
  id: number; kind: string; title: string; content: string; tags: string[]; created_at: string;
};
export type JarvisTask = {
  id: number; name: string; kind: string; schedule: string | null; enabled: boolean;
  catch_up: boolean; params: Record<string, unknown>; next_run_at: string | null;
  last_run: { id: number; status: string; started_at: string; result_summary: string | null; error: string | null } | null;
};
export type TaskRun = {
  id: number; task_id: number; status: string; started_at: string; finished_at: string | null;
  duration_ms: number | null; result_summary: string | null; error: string | null;
};
export type Approval = {
  id: number; tool: string; arguments: Record<string, unknown>; requested_by: string;
  status: string; created_at: string; expires_at: string | null;
};
export type JarvisSettings = {
  quiet_hours_start: string; quiet_hours_end: string;
  feeds: { name: string; category: string; enabled: boolean }[];
  tool_allowlist: string[];
  tools: { name: string; description: string; level: number }[];
};
export type SystemStatus = {
  uptime_seconds: number; database_bytes: number; process_memory_bytes: number;
  provider: { configured: boolean; base_url: string | null; fast_model: string | null; smart_model: string | null };
  recent_errors: Activity[];
};
export type Briefing = { id: number; date: string; markdown: string; stats: Record<string, number> };
