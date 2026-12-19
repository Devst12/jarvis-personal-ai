"use client";

import { Check, RefreshCw, ShieldAlert, X } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, Approval } from "@/lib/api";
import { EmptyState, ErrorState, formatDate, LoadingState, PageHeader, Panel, StatusBadge } from "@/components/ui";

export default function ApprovalsPage({ initialItems }: { initialItems: Approval[] }) {
  const [items, setItems] = useState<Approval[]>(initialItems);
  const [status, setStatus] = useState("pending");
  const [offset, setOffset] = useState(0);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [loading, setLoading] = useState(false);
  const [busyId, setBusyId] = useState<number | null>(null);
  const firstRender = useRef(true);

  const refresh = useCallback(async () => {
    const params = new URLSearchParams({ limit: "20", offset: String(offset) });
    if (status) params.set("status", status);
    try { setItems(await api<Approval[]>(`approvals?${params}`)); setError(""); }
    catch (cause) { setError(cause instanceof Error ? cause.message : "Could not load approvals."); }
    finally { setLoading(false); }
  }, [offset, status]);
  useEffect(() => {
    if (firstRender.current) { firstRender.current = false; return; }
    const timer = window.setTimeout(() => void refresh(), 0);
    return () => window.clearTimeout(timer);
  }, [refresh]);

  async function review(item: Approval, action: "approve" | "reject") {
    const prompt = action === "approve"
      ? `Run the sensitive tool ${item.tool} with these arguments?\n\n${JSON.stringify(item.arguments, null, 2)}`
      : `Reject the pending ${item.tool} request?\n\n${JSON.stringify(item.arguments, null, 2)}`;
    if (!window.confirm(prompt)) return;
    setBusyId(item.id); setError(""); setNotice("");
    try { await api(`approvals/${item.id}/${action}`, { method: "POST" }); setNotice(`Request ${action === "approve" ? "approved" : "rejected"}.`); await refresh(); }
    catch (cause) { setError(cause instanceof Error ? cause.message : "Could not review request."); }
    finally { setBusyId(null); }
  }

  return <>
    <PageHeader title="Approvals" subtitle="Level 4 actions wait for your review before they run."
      action={<button className="button subtle" onClick={() => { setLoading(true); void refresh(); }}><RefreshCw size={13} /> Refresh</button>} />
    {notice && <div className="notice">{notice}</div>}{error && <ErrorState message={error} retry={() => { setLoading(true); void refresh(); }} />}
    <Panel title="Approval requests" subtitle="Review the tool and its complete arguments before deciding.">
      <div className="filter-row"><ShieldAlert size={16} color="#e7b76d" /><select className="select" value={status} onChange={(event) => { setStatus(event.target.value); setOffset(0); }}><option value="pending">Pending</option><option value="approved">Approved</option><option value="rejected">Rejected</option><option value="completed">Completed</option><option value="failed">Failed</option><option value="expired">Expired</option><option value="">All requests</option></select></div>
      {loading && items.length === 0 ? <LoadingState /> : items.length === 0 ? <EmptyState title="Nothing waiting for review" detail="Sensitive actions will be listed here before execution." /> : items.map((item) => <article className="approval-card" key={item.id}>
        <div className="card-top"><div><div className="card-title">{item.tool}</div><div className="card-subtitle">Requested by {item.requested_by} · {formatDate(item.created_at)}</div></div><StatusBadge status={item.status} /></div>
        <pre>{JSON.stringify(item.arguments, null, 2)}</pre>
        {item.status === "pending" && <div className="inline-actions"><button className="button primary" disabled={busyId === item.id} onClick={() => void review(item, "approve")}><Check size={13} /> Approve and run</button><button className="button danger" disabled={busyId === item.id} onClick={() => void review(item, "reject")}><X size={13} /> Reject</button></div>}
      </article>)}
      {items.length === 20 && <div className="pagination"><span>Page {Math.floor(offset / 20) + 1}</span><div><button className="button subtle" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - 20))}>Previous</button><button className="button subtle" onClick={() => setOffset(offset + 20)}>Next</button></div></div>}
    </Panel>
  </>;
}
