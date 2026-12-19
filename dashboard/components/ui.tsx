import { AlertCircle, LoaderCircle, Sparkles } from "lucide-react";
import { ReactNode } from "react";

export function PageHeader({ title, subtitle, action }: { title: string; subtitle: string; action?: ReactNode }) {
  return <div className="page-header"><div><p className="eyebrow">JARVIS WORKSPACE</p><h1>{title}</h1><p className="muted">{subtitle}</p></div>{action && <div className="page-header-action">{action}</div>}</div>;
}

export function Panel({ title, subtitle, action, children, className = "" }: {
  title?: string; subtitle?: string; action?: ReactNode; children: ReactNode; className?: string;
}) {
  return <section className={`panel ${className}`}>
    {(title || subtitle || action) && <div className="panel-heading"><div>{title && <h2>{title}</h2>}{subtitle && <p className="muted small">{subtitle}</p>}</div>{action}</div>}
    {children}
  </section>;
}

export function StatCard({ label, value, detail, icon, tone = "green" }: {
  label: string; value: string | number; detail: string; icon: ReactNode; tone?: string;
}) {
  return <div className="stat-card"><div className={`stat-icon ${tone}`}>{icon}</div><span className="stat-label">{label}</span><strong>{value}</strong><small>{detail}</small></div>;
}

export function LoadingState({ label = "Loading JARVIS data…" }: { label?: string }) {
  return <div className="state-box"><LoaderCircle className="spin" size={19} /><span>{label}</span></div>;
}

export function ErrorState({ message, retry }: { message: string; retry?: () => void }) {
  return <div className="state-box error-state"><AlertCircle size={19} /><span>{message}</span>{retry && <button className="button subtle" onClick={retry}>Try again</button>}</div>;
}

export function EmptyState({ title, detail }: { title: string; detail: string }) {
  return <div className="empty-state"><Sparkles size={21} /><strong>{title}</strong><span>{detail}</span></div>;
}

export function StatusBadge({ status }: { status: string }) {
  const normalized = status.toLowerCase();
  const tone = ["completed", "success", "sent", "approved"].includes(normalized)
    ? "good" : ["failed", "error", "rejected"].includes(normalized) ? "bad" : "neutral";
  return <span className={`badge ${tone}`}>{status.replaceAll("_", " ")}</span>;
}

export function formatDate(value: string | null | undefined): string {
  if (!value) return "Not available";
  const date = new Date(value);
  return Number.isNaN(date.valueOf()) ? "Not available" : date.toLocaleString();
}

export function Pagination({ offset, limit, total, onChange }: {
  offset: number; limit: number; total: number; onChange: (offset: number) => void;
}) {
  if (total <= limit) return null;
  return <div className="pagination"><span>{offset + 1}-{Math.min(offset + limit, total)} of {total}</span>
    <div><button className="button subtle" disabled={offset === 0} onClick={() => onChange(Math.max(0, offset - limit))}>Previous</button>
    <button className="button subtle" disabled={offset + limit >= total} onClick={() => onChange(offset + limit)}>Next</button></div>
  </div>;
}
