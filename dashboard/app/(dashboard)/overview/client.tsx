"use client";

import { ArrowRight, BookOpen, Cpu, FileText, Newspaper, RefreshCw, ShieldAlert, Zap } from "lucide-react";
import Link from "next/link";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { useCallback, useEffect, useState } from "react";
import { Activity, api, Briefing, NextRun, Overview } from "@/lib/api";
import { EmptyState, ErrorState, formatDate, LoadingState, PageHeader, Panel, StatCard, StatusBadge } from "@/components/ui";

const activityIcon: Record<string, typeof Zap> = {
  task_run: Zap, tool: Cpu, report: FileText, alert: ShieldAlert,
};

export default function OverviewPage({ initialOverview, initialActivity, initialBriefing }: {
  initialOverview: Overview; initialActivity: Activity[]; initialBriefing: Briefing | null;
}) {
  const [overview, setOverview] = useState<Overview | null>(initialOverview);
  const [activity, setActivity] = useState<Activity[]>(initialActivity);
  const [briefing, setBriefing] = useState<Briefing | null>(initialBriefing);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const refresh = useCallback(async () => {
    try {
      const [summary, recent, briefings] = await Promise.all([
        api<Overview>("overview"), api<{ items: Activity[] }>("activity?limit=12"),
        api<{ items: { id: number }[] }>("briefings?limit=1&offset=0"),
      ]);
      const latestBriefing = briefings.items[0]
        ? await api<Briefing>(`briefings/${briefings.items[0].id}`)
        : null;
      setOverview(summary);
      setActivity(recent.items);
      setBriefing(latestBriefing);
      setError("");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not load overview.");
    } finally { setLoading(false); }
  }, []);

  useEffect(() => {
    const timer = window.setInterval(() => void refresh(), 15_000);
    return () => window.clearInterval(timer);
  }, [refresh]);

  return <>
    <PageHeader title="Good to see you." subtitle="Your personal assistant is ready when you are."
      action={<button className="button subtle" onClick={() => { setLoading(true); void refresh(); }}><RefreshCw size={14} /> Refresh</button>} />
    {error && <ErrorState message={error} retry={() => { setLoading(true); void refresh(); }} />}
    {loading && !overview ? <LoadingState /> : overview && <>
      <div className="stats-grid">
        <StatCard label="ARTICLES TODAY" value={overview.articles_today} detail="Unique stories collected" icon={<Newspaper size={16} />} />
        <StatCard label="REPORTS SAVED" value={overview.reports_total} detail="Briefings and research" icon={<FileText size={16} />} tone="blue" />
        <StatCard label="RUNNING TASKS" value={overview.running_tasks} detail={`${overview.failed_runs} failed runs recorded`} icon={<Zap size={16} />} tone={overview.failed_runs ? "amber" : "green"} />
        <StatCard label="NEEDS YOUR REVIEW" value={overview.pending_approvals} detail="Sensitive actions wait for you" icon={<ShieldAlert size={16} />} tone="purple" />
      </div>
      <div className="dashboard-grid">
        <Panel title="Recent activity" subtitle="A live view of what JARVIS has been doing"
          action={<span className="badge good">Refreshing every 15 sec</span>}>
          {activity.length === 0 ? <EmptyState title="A quiet workspace" detail="New tasks, reports, and alerts will show up here." /> :
            <div className="row-list">{activity.map((item) => {
              const Icon = activityIcon[item.type] || Zap;
              return <div className="list-row" key={`${item.type}-${item.id}`}>
                <div className="stat-icon blue"><Icon size={15} /></div>
                <div className="list-row-main"><div className="list-row-title">{item.title}</div><div className="list-row-detail">{item.detail}</div></div>
                <div className="list-row-time"><StatusBadge status={item.status} /><div style={{ marginTop: 6 }}>{formatDate(item.at)}</div></div>
              </div>;
            })}</div>}
        </Panel>
        <div className="stack">
          <Panel title="Up next" subtitle="Your next scheduled runs" action={<Link className="article-link" href="/tasks">All tasks <ArrowRight size={13} /></Link>}>
            {overview.next_runs.length === 0 ? <EmptyState title="Nothing scheduled" detail="Create a task when you want JARVIS to run on a schedule." /> :
              <div className="row-list">{overview.next_runs.map((run: NextRun) => <div className="list-row" key={run.id}><div className="list-row-main"><div className="list-row-title">{run.name}</div><div className="list-row-detail">{run.kind.replaceAll("_", " ")}</div></div><div className="list-row-time">{formatDate(run.next_run_at)}</div></div>)}</div>}
          </Panel>
          <Panel title="Assistant snapshot">
            <div className="list-row"><div className="list-row-main"><div className="list-row-title">LLM requests today</div><div className="list-row-detail">Provider calls recorded</div></div><strong>{overview.llm_requests_today}</strong></div>
            <div className="list-row"><div className="list-row-main"><div className="list-row-title">Last briefing</div><div className="list-row-detail">Most recent daily digest</div></div><span className="list-row-time">{formatDate(overview.last_briefing_at)}</span></div>
            <Link href="/research" className="list-row article-link">Open research library <BookOpen size={14} /></Link>
          </Panel>
        </div>
      </div>
      <div style={{ marginTop: 16 }}>
        <Panel title="Latest daily briefing" subtitle={briefing ? `Briefing for ${briefing.date} · ${briefing.stats.articles_collected ?? 0} articles collected` : "Your most recent news digest"}>
          {briefing ? <div className="markdown-body"><ReactMarkdown remarkPlugins={[remarkGfm]}>{briefing.markdown}</ReactMarkdown></div> : <EmptyState title="No briefing yet" detail="Run a briefing or wait for its scheduled task to create one." />}
        </Panel>
      </div>
    </>}
  </>;
}
