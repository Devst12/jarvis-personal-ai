"use client";

import { Pencil, Plus, Search, Trash2, X } from "lucide-react";
import { FormEvent, useCallback, useEffect, useRef, useState } from "react";
import { api, jsonBody, MemoryItem } from "@/lib/api";
import { EmptyState, ErrorState, formatDate, LoadingState, PageHeader, Panel, StatusBadge } from "@/components/ui";

const kinds = ["preference", "project", "decision", "research", "note"] as const;
type Draft = { kind: string; title: string; content: string; tags: string };
const emptyDraft: Draft = { kind: "note", title: "", content: "", tags: "" };

export default function MemoryPage({ initialItems }: { initialItems: MemoryItem[] }) {
  const [items, setItems] = useState<MemoryItem[]>(initialItems);
  const [kind, setKind] = useState("");
  const [query, setQuery] = useState("");
  const [search, setSearch] = useState("");
  const [offset, setOffset] = useState(0);
  const [draft, setDraft] = useState<Draft>(emptyDraft);
  const [editing, setEditing] = useState<number | null>(null);
  const [formOpen, setFormOpen] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const firstRender = useRef(true);

  const refresh = useCallback(async () => {
    const params = new URLSearchParams({ limit: "20", offset: String(offset) });
    if (kind) params.set("kind", kind);
    if (search) params.set("q", search);
    try { setItems(await api<MemoryItem[]>(`memory?${params}`)); setError(""); }
    catch (cause) { setError(cause instanceof Error ? cause.message : "Could not load memory."); }
    finally { setLoading(false); }
  }, [kind, offset, search]);
  useEffect(() => {
    if (firstRender.current) { firstRender.current = false; return; }
    const timer = window.setTimeout(() => void refresh(), 0);
    return () => window.clearTimeout(timer);
  }, [refresh]);

  function beginEdit(item: MemoryItem) {
    setEditing(item.id);
    setDraft({ kind: item.kind, title: item.title, content: item.content, tags: item.tags.join(", ") });
    setFormOpen(true);
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); setBusy(true); setError(""); setNotice("");
    const payload = { kind: draft.kind, title: draft.title.trim(), content: draft.content.trim(), tags: draft.tags.split(",").map((tag) => tag.trim()).filter(Boolean) };
    try {
      await api(editing ? `memory/${editing}` : "memory", { method: editing ? "PUT" : "POST", body: jsonBody(payload) });
      setNotice(editing ? "Memory updated." : "Memory saved."); setFormOpen(false); setEditing(null); setDraft(emptyDraft); await refresh();
    } catch (cause) { setError(cause instanceof Error ? cause.message : "Could not save memory."); }
    finally { setBusy(false); }
  }

  async function remove(item: MemoryItem) {
    if (!window.confirm(`Delete “${item.title}” from memory?`)) return;
    try { await api(`memory/${item.id}`, { method: "DELETE" }); setNotice("Memory item deleted."); await refresh(); }
    catch (cause) { setError(cause instanceof Error ? cause.message : "Could not delete memory."); }
  }

  return <>
    <PageHeader title="Saved memory" subtitle="Preferences, projects, decisions, and notes JARVIS can recall."
      action={<button className="button primary" onClick={() => { setEditing(null); setDraft(emptyDraft); setFormOpen(!formOpen); }}><Plus size={14} /> Add memory</button>} />
    {notice && <div className="notice">{notice}</div>}{error && <ErrorState message={error} retry={() => { setLoading(true); void refresh(); }} />}
    {formOpen && <Panel title={editing ? "Edit memory" : "Add memory"} action={<button className="button icon-button subtle" onClick={() => setFormOpen(false)} aria-label="Close form"><X size={16} /></button>}>
      <form className="form-grid" onSubmit={save}>
        <label className="form-field">Kind<select className="select" value={draft.kind} onChange={(event) => setDraft({ ...draft, kind: event.target.value })}>{kinds.map((value) => <option key={value}>{value}</option>)}</select></label>
        <label className="form-field">Tags<input className="field" value={draft.tags} onChange={(event) => setDraft({ ...draft, tags: event.target.value })} placeholder="work, personal" /></label>
        <label className="form-field full-width">Title<input className="field" value={draft.title} onChange={(event) => setDraft({ ...draft, title: event.target.value })} required maxLength={200} /></label>
        <label className="form-field full-width">Content<textarea className="textarea" value={draft.content} onChange={(event) => setDraft({ ...draft, content: event.target.value })} required maxLength={10000} /></label>
        <div className="form-actions full-width"><button className="button primary" disabled={busy}>{busy ? "Saving…" : editing ? "Save changes" : "Save memory"}</button></div>
      </form>
    </Panel>}
    <Panel title="Memory items" subtitle="Search full text or filter by kind.">
      <div className="filter-row">
        <form className="search-form" onSubmit={(event) => { event.preventDefault(); setOffset(0); setSearch(query.trim()); }}><input className="field" value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search saved memory" /><button className="button subtle"><Search size={14} /> Search</button></form>
        <select className="select" aria-label="Filter memory by kind" value={kind} onChange={(event) => { setKind(event.target.value); setOffset(0); }}><option value="">All kinds</option>{kinds.map((value) => <option key={value}>{value}</option>)}</select>
      </div>
      {loading && items.length === 0 ? <LoadingState /> : items.length === 0 ? <EmptyState title="No matching memories" detail="Save a preference or note to give JARVIS useful context." /> : <>
        <div className="row-list">{items.map((item) => <article className="memory-card" key={item.id}>
          <div className="card-top"><div><div className="card-title">{item.title}</div><div className="card-subtitle">{formatDate(item.created_at)}</div></div><StatusBadge status={item.kind} /></div>
          <p className="list-row-detail">{item.content}</p><div className="article-meta">{item.tags.map((tag) => <span key={tag} className="badge">{tag}</span>)}</div>
          <div className="inline-actions"><button className="button subtle" onClick={() => beginEdit(item)}><Pencil size={13} /> Edit</button><button className="button danger" onClick={() => void remove(item)}><Trash2 size={13} /> Delete</button></div>
        </article>)}</div>
        <div className="pagination"><span>Page {Math.floor(offset / 20) + 1}</span><div><button className="button subtle" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - 20))}>Previous</button><button className="button subtle" disabled={items.length < 20} onClick={() => setOffset(offset + 20)}>Next</button></div></div>
      </>}
    </Panel>
  </>;
}
