"use client";

import { Activity, Cpu, Database, Gauge, ServerCog } from "lucide-react";
import { Activity as ActivityItem, SystemStatus } from "@/lib/api";
import { EmptyState, ErrorState, formatDate, LoadingState, PageHeader, Panel, StatCard, StatusBadge } from "@/components/ui";

function bytes(value: number): string {
  if (value < 1024) return `${value} B`;
  const units = ["KB", "MB", "GB"];
  let size = value / 1024;
  let index = 0;
  while (size >= 1024 && index < units.length - 1) { size /= 1024; index += 1; }
  return `${size.toFixed(1)} ${units[index]}`;
}

function duration(seconds: number): string {
  const days = Math.floor(seconds / 86400);
  const hours = Math.floor((seconds % 86400) / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  return days ? `${days}d ${hours}h` : hours ? `${hours}h ${minutes}m` : `${minutes}m`;
}

export default function SystemPage({ initialStatus, initialActivity }: {
  initialStatus: SystemStatus; initialActivity: ActivityItem[];
}) {
  const status = initialStatus;
  const activity = initialActivity;
  const error = "";
  const loading = false;

  return <>
    <PageHeader title="System health" subtitle="Local service status, resource use, provider configuration, and recent logs." />
    {error && <ErrorState message={error} />}{loading && !status ? <LoadingState /> : status && <>
      <div className="stats-grid">
        <StatCard label="PROCESS UPTIME" value={duration(status.uptime_seconds)} detail="Since the API started" icon={<Gauge size={16} />} />
        <StatCard label="DATABASE SIZE" value={bytes(status.database_bytes)} detail="SQLite database and WAL" icon={<Database size={16} />} tone="blue" />
        <StatCard label="PROCESS MEMORY" value={bytes(status.process_memory_bytes)} detail="Resident memory in use" icon={<Cpu size={16} />} tone="purple" />
        <StatCard label="LLM PROVIDER" value={status.provider.configured ? "Configured" : "Missing setup"} detail={status.provider.fast_model || "No fast model set"} icon={<ServerCog size={16} />} tone={status.provider.configured ? "green" : "amber"} />
      </div>
      <div className="dashboard-grid">
        <Panel title="Recent errors" subtitle="Failed task runs and tool calls from recent activity">
          {status.recent_errors.length === 0 ? <EmptyState title="No recent errors" detail="Failed task and tool executions will appear here." /> : <div className="row-list">{status.recent_errors.map((item) => <div className="list-row" key={`${item.type}-${item.id}`}><div className="list-row-main"><div className="list-row-title">{item.title}</div><div className="list-row-detail">{item.detail}</div><div className="card-subtitle">{formatDate(item.at)}</div></div><StatusBadge status={item.status} /></div>)}</div>}
        </Panel>
        <Panel title="Provider details" subtitle="Configuration state only; secrets are never shown.">
          <div className="list-row"><span className="list-row-title">Base URL</span><span className="list-row-time">{status.provider.base_url || "Not configured"}</span></div>
          <div className="list-row"><span className="list-row-title">Fast model</span><span className="list-row-time">{status.provider.fast_model || "Not configured"}</span></div>
          <div className="list-row"><span className="list-row-title">Smart model</span><span className="list-row-time">{status.provider.smart_model || "Not configured"}</span></div>
        </Panel>
      </div>
      <Panel title="Recent tool and task log" subtitle="Most recent task runs, registered tool executions, reports, and alerts.">
        {activity.length === 0 ? <EmptyState title="No activity recorded" detail="JARVIS activity will be listed here." /> : <div className="row-list">{activity.map((item) => <div className="list-row" key={`${item.type}-${item.id}`}><Activity size={15} color="#70cda0" /><div className="list-row-main"><div className="list-row-title">{item.title}</div><div className="list-row-detail">{item.detail}</div></div><div className="list-row-time"><StatusBadge status={item.status} /><div style={{ marginTop: 6 }}>{formatDate(item.at)}</div></div></div>)}</div>}
      </Panel>
    </>}
  </>;
}
