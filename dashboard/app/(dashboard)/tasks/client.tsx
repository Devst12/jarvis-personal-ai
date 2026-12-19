"use client";

import { CalendarClock, Clock3, History, Play, Plus, Trash2 } from "lucide-react";
import { FormEvent, useCallback, useState } from "react";
import { api, JarvisTask, jsonBody, PageResult, TaskRun } from "@/lib/api";
import { EmptyState, ErrorState, formatDate, LoadingState, PageHeader, Panel, StatusBadge } from "@/components/ui";

const presets: Record<string, string> = {
  every3: "interval: hours=3", daily: "cron: 0 7 * * *", weekday: "cron: 0 9 * * 1-5", weekly: "cron: 0 9 * * 0",
};
const taskKinds = ["collect_news", "daily_briefing", "cleanup", "research", "developer_discovery", "framework_updates"];

export default function TasksPage({ initialTasks }: { initialTasks: JarvisTask[] }) {
  const [tasks, setTasks] = useState<JarvisTask[]>(initialTasks);
  const [runs, setRuns] = useState<TaskRun[]>([]);
  const [historyTask, setHistoryTask] = useState<JarvisTask | null>(null);
  const [formOpen, setFormOpen] = useState(false);
  const [name, setName] = useState("");
  const [kind, setKind] = useState("research");
  const [schedule, setSchedule] = useState(presets.weekly);
  const [paramsText, setParamsText] = useState('{"topic":"Weekly AI updates","depth":"normal"}');
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);

  const refresh = useCallback(async () => {
    try { setTasks(await api<JarvisTask[]>("tasks?limit=100&offset=0")); setError(""); }
    catch (cause) { setError(cause instanceof Error ? cause.message : "Could not load tasks."); }
    finally { setLoading(false); }
  }, []);
  async function updateTask(task: JarvisTask, body: Record<string, unknown>) {
    try { await api(`tasks/${task.id}`, { method: "PATCH", body: jsonBody(body) }); await refresh(); }
    catch (cause) { setError(cause instanceof Error ? cause.message : "Task update failed."); }
  }

  async function runNow(task: JarvisTask) {
    setBusy(true); setNotice("");
    try { const result = await api<{ status: string; summary?: string; error?: string }>(`tasks/${task.id}/run-now`, { method: "POST" }); setNotice(result.summary || result.error || `Task ${result.status}.`); await refresh(); }
    catch (cause) { setError(cause instanceof Error ? cause.message : "Task run failed."); }
    finally { setBusy(false); }
  }

  async function showHistory(task: JarvisTask) {
    setHistoryTask(task); setRuns([]);
    try { const result = await api<PageResult<TaskRun>>(`tasks/${task.id}/runs?limit=20&offset=0`); setRuns(result.items); }
    catch (cause) { setError(cause instanceof Error ? cause.message : "Could not load run history."); }
  }

  async function createTask(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); setBusy(true); setError(""); setNotice("");
    try {
      const params = JSON.parse(paramsText) as Record<string, unknown>;
      await api<JarvisTask>("tasks", { method: "POST", body: jsonBody({ name: name.trim(), kind, schedule, enabled: true, params }) });
      setNotice("Scheduled task created."); setFormOpen(false); setName(""); await refresh();
    } catch (cause) { setError(cause instanceof Error ? cause.message : "Could not create task."); }
    finally { setBusy(false); }
  }

  async function remove(task: JarvisTask) {
    if (!window.confirm(`Delete the scheduled task “${task.name}”?`)) return;
    try { await api(`tasks/${task.id}`, { method: "DELETE" }); setNotice("Task deleted."); await refresh(); }
    catch (cause) { setError(cause instanceof Error ? cause.message : "Could not delete task."); }
  }

  return <>
    <PageHeader title="Scheduled tasks" subtitle="Manage automations, review run history, or run a task now."
      action={<button className="button primary" onClick={() => setFormOpen(!formOpen)}><Plus size={14} /> New task</button>} />
    {notice && <div className="notice">{notice}</div>}{error && <ErrorState message={error} retry={() => { setLoading(true); void refresh(); }} />}
    {formOpen && <Panel title="Create a scheduled task" subtitle="Choose a preset, then adjust the cron schedule if needed.">
      <form className="form-grid" onSubmit={createTask}>
        <label className="form-field">Task name<input className="field" value={name} onChange={(event) => setName(event.target.value)} required maxLength={200} placeholder="Weekly research" /></label>
        <label className="form-field">Task kind<select className="select" value={kind} onChange={(event) => setKind(event.target.value)}>{taskKinds.map((value) => <option key={value}>{value}</option>)}</select></label>
        <label className="form-field">Schedule preset<select className="select" onChange={(event) => setSchedule(presets[event.target.value])} defaultValue="weekly"><option value="every3">Every 3 hours</option><option value="daily">Daily at 07:00</option><option value="weekday">Weekdays at 09:00</option><option value="weekly">Sunday at 09:00</option></select></label>
        <label className="form-field">Schedule<input className="field" value={schedule} onChange={(event) => setSchedule(event.target.value)} required /></label>
        <label className="form-field full-width">Task parameters (JSON)<textarea className="textarea" value={paramsText} onChange={(event) => setParamsText(event.target.value)} /></label>
        <div className="form-actions full-width"><button className="button primary" disabled={busy}>Create task</button></div>
      </form>
    </Panel>}
    <div className="dashboard-grid">
      <Panel title="Your tasks" subtitle={`${tasks.length} scheduled task${tasks.length === 1 ? "" : "s"}`}>
        {loading && tasks.length === 0 ? <LoadingState /> : tasks.length === 0 ? <EmptyState title="No tasks configured" detail="Create an automation to get started." /> : tasks.map((task) => <article className="task-card" key={task.id}>
          <div className="card-top"><div><div className="card-title">{task.name}</div><div className="card-subtitle">{task.kind.replaceAll("_", " ")} · {task.schedule || "No schedule"}</div></div><button className={`toggle ${task.enabled ? "on" : ""}`} aria-label={`${task.enabled ? "Disable" : "Enable"} ${task.name}`} aria-pressed={task.enabled} onClick={() => void updateTask(task, { enabled: !task.enabled })} /></div>
          <div className="list-row-detail"><CalendarClock size={12} /> Next run: {formatDate(task.next_run_at)}</div>
          {task.last_run && <div className="list-row-detail">Last run: {task.last_run.error || task.last_run.result_summary || task.last_run.status} · {formatDate(task.last_run.started_at)}</div>}
          <div className="inline-actions"><button className="button primary" disabled={busy} onClick={() => void runNow(task)}><Play size={12} /> Run now</button><button className="button subtle" onClick={() => void showHistory(task)}><History size={13} /> Run history</button><button className="button danger" onClick={() => void remove(task)}><Trash2 size={13} /> Delete</button></div>
        </article>)}
      </Panel>
      <Panel title={historyTask ? `Run history · ${historyTask.name}` : "Run history"} subtitle="Recent executions and errors">
        {!historyTask ? <EmptyState title="Select a task" detail="Open the run history for a task to inspect its recent executions." /> : runs.length === 0 ? <EmptyState title="No runs recorded" detail="Run the task to create its first history entry." /> : <div className="row-list">{runs.map((run) => <div className="list-row" key={run.id}><div className="list-row-main"><div className="list-row-title"><Clock3 size={12} /> {formatDate(run.started_at)}</div><div className="list-row-detail">{run.error || run.result_summary || "No run details"}</div></div><StatusBadge status={run.status} /></div>)}</div>}
      </Panel>
    </div>
  </>;
}
