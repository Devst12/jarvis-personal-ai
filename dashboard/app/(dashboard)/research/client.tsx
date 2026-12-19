"use client";

import { ArrowUpRight, BookOpenCheck, Plus, RefreshCw } from "lucide-react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { FormEvent, useCallback, useEffect, useRef, useState } from "react";
import { api, jsonBody, PageResult, ReportDetail, ReportSummary, ResearchJob } from "@/lib/api";
import { EmptyState, ErrorState, formatDate, LoadingState, PageHeader, Panel, StatusBadge } from "@/components/ui";

export default function ResearchPage({ initialReports, initialJobs }: {
  initialReports: PageResult<ReportSummary>; initialJobs: ResearchJob[];
}) {
  const [reports, setReports] = useState<PageResult<ReportSummary> | null>(initialReports);
  const [jobs, setJobs] = useState<ResearchJob[]>(initialJobs);
  const [selected, setSelected] = useState<ReportDetail | null>(null);
  const [topic, setTopic] = useState("");
  const [depth, setDepth] = useState("normal");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const firstRender = useRef(true);
  const [offset, setOffset] = useState(0);

  const refresh = useCallback(async () => {
    try {
      const [reportPage, running, queued] = await Promise.all([
        api<PageResult<ReportSummary>>(`reports?kind=research&limit=12&offset=${offset}`),
        api<PageResult<ResearchJob>>("research/jobs?status=running&limit=20"),
        api<PageResult<ResearchJob>>("research/jobs?status=queued&limit=20"),
      ]);
      setReports(reportPage);
      setJobs([...running.items, ...queued.items]);
      setError("");
    } catch (cause) { setError(cause instanceof Error ? cause.message : "Could not load research."); }
    finally { setLoading(false); }
  }, [offset]);

  useEffect(() => {
    if (firstRender.current) { firstRender.current = false; return; }
    const timer = window.setTimeout(() => void refresh(), 0);
    return () => window.clearTimeout(timer);
  }, [refresh]);
  useEffect(() => {
    if (!jobs.some((job) => job.status === "running" || job.status === "queued")) return;
    const timer = window.setInterval(() => void refresh(), 15_000);
    return () => window.clearInterval(timer);
  }, [jobs, refresh]);

  async function openReport(id: number) {
    setSelected(null);
    try { setSelected(await api<ReportDetail>(`reports/${id}`)); setError(""); }
    catch (cause) { setError(cause instanceof Error ? cause.message : "Could not open report."); }
  }

  async function startResearch(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); setBusy(true); setNotice(""); setError("");
    try {
      const result = await api<{ job_id: number; status: string }>("research", {
        method: "POST", body: jsonBody({ topic: topic.trim(), depth }),
      });
      setNotice(`Research job #${result.job_id} ${result.status}.`);
      setTopic(""); await refresh();
    } catch (cause) { setError(cause instanceof Error ? cause.message : "Could not start research."); }
    finally { setBusy(false); }
  }

  const sources = selected ? [...new Set(selected.markdown.match(/https?:\/\/[^\s)\]>]+/g) || [])] : [];
  return <>
    <PageHeader title="Research library" subtitle="Sourced reports, active investigations, and new questions."
      action={<button className="button subtle" onClick={() => { setLoading(true); void refresh(); }}><RefreshCw size={13} /> Refresh</button>} />
    {notice && <div className="notice">{notice}</div>}{error && <ErrorState message={error} retry={() => { setLoading(true); void refresh(); }} />}
    <div className="dashboard-grid">
      <div className="stack">
        <Panel title="Start research" subtitle="JARVIS searches sources and prepares a cited report.">
          <form onSubmit={startResearch} className="form-grid">
            <label className="form-field full-width">Research question<input className="field" value={topic} onChange={(event) => setTopic(event.target.value)} required maxLength={1000} placeholder="What would you like to understand?" /></label>
            <label className="form-field">Depth<select className="select" value={depth} onChange={(event) => setDepth(event.target.value)}><option value="normal">Normal</option><option value="deep">Deep</option></select></label>
            <div className="form-actions full-width"><button className="button primary" disabled={busy}><Plus size={14} /> {busy ? "Starting…" : "Start research"}</button></div>
          </form>
        </Panel>
        <Panel title="In progress" subtitle="Running research refreshes every 15 seconds">
          {jobs.length === 0 ? <EmptyState title="No active research" detail="New jobs will appear here with their progress." /> : <div className="row-list">
            {jobs.map((job) => <div className="list-row" key={job.id}><div className="list-row-main"><div className="list-row-title">{job.topic}</div><div className="list-row-detail">{job.stage.replaceAll("_", " ")} · {job.depth}</div><div className="progress-track"><span style={{ width: `${Math.max(2, Math.min(job.progress, 100))}%` }} /></div></div><StatusBadge status={job.status} /></div>)}
          </div>}
        </Panel>
        <Panel title="Saved reports" subtitle={reports ? `${reports.total} research reports` : "Sourced research"}>
          {loading && !reports ? <LoadingState /> : reports?.items.length ? reports.items.map((report) => <button key={report.id} className={`selectable-row ${selected?.id === report.id ? "selected" : ""}`} onClick={() => void openReport(report.id)}><div className="card-top"><span className="card-title">{report.title}</span><BookOpenCheck size={15} /></div><div className="card-subtitle">{formatDate(report.created_at)}</div></button>) : <EmptyState title="No reports yet" detail="When a research job completes, its report will appear here." />}
          {reports && reports.total > reports.limit && <div className="pagination"><span>{reports.offset + 1}-{Math.min(reports.offset + reports.limit, reports.total)} of {reports.total}</span><div><button className="button subtle" disabled={!offset} onClick={() => setOffset(Math.max(0, offset - 12))}>Previous</button><button className="button subtle" disabled={offset + 12 >= reports.total} onClick={() => setOffset(offset + 12)}>Next</button></div></div>}
        </Panel>
      </div>
      <Panel title={selected?.title || "Report reader"} subtitle={selected ? formatDate(selected.created_at) : "Choose a saved research report to read it here."}>
        {selected ? <><div className="markdown-body"><ReactMarkdown remarkPlugins={[remarkGfm]}>{selected.markdown}</ReactMarkdown></div>{sources.length > 0 && <div style={{ marginTop: 20 }}><h3 className="card-title">Sources panel</h3><ol className="source-list">{sources.slice(0, 30).map((source) => <li key={source}><a href={source} target="_blank" rel="noreferrer">{source}<ArrowUpRight size={11} /></a></li>)}</ol></div>}</> : <EmptyState title="Ready when you are" detail="Select a report from the library to view its full text and source links." />}
      </Panel>
    </div>
  </>;
}
