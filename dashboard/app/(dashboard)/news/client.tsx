"use client";

import { ExternalLink, Search, Star } from "lucide-react";
import { FormEvent, useCallback, useEffect, useRef, useState } from "react";
import { api, Article, PageResult } from "@/lib/api";
import { EmptyState, ErrorState, formatDate, LoadingState, PageHeader, Pagination, Panel } from "@/components/ui";

const categories = [
  ["", "All stories"], ["ai_tech", "AI & technology"], ["programming_oss", "Open source"],
  ["world", "World"], ["cybersecurity", "Security"], ["nepal", "Nepal"],
  ["science_space", "Science"], ["business", "Business"],
];

export default function NewsPage({ initial }: { initial: PageResult<Article> }) {
  const [category, setCategory] = useState("");
  const [query, setQuery] = useState("");
  const [search, setSearch] = useState("");
  const [offset, setOffset] = useState(0);
  const [result, setResult] = useState<PageResult<Article> | null>(initial);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const firstRender = useRef(true);
  const refresh = useCallback(async () => {
    const params = new URLSearchParams({ limit: "24", offset: String(offset) });
    if (category) params.set("category", category);
    if (search) params.set("q", search);
    try { setResult(await api<PageResult<Article>>(`news?${params}`)); setError(""); }
    catch (cause) { setError(cause instanceof Error ? cause.message : "Could not load news."); }
    finally { setLoading(false); }
  }, [category, offset, search]);
  useEffect(() => {
    if (firstRender.current) { firstRender.current = false; return; }
    const timer = window.setTimeout(() => void refresh(), 0);
    return () => window.clearTimeout(timer);
  }, [refresh]);

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); setOffset(0); setSearch(query.trim());
  }

  return <>
    <PageHeader title="News intelligence" subtitle="Recent stories scored, summarized, and grouped by topic." />
    <Panel>
      <div className="filter-row">
        <div className="category-tabs">{categories.map(([value, label]) => <button key={value} className={`category-tab ${category === value ? "active" : ""}`} onClick={() => { setCategory(value); setOffset(0); }}>{label}</button>)}</div>
        <form className="search-form" onSubmit={submit}>
          <input className="field" value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search headlines and summaries" aria-label="Search news" />
          <button className="button primary" type="submit"><Search size={14} /> Search</button>
        </form>
      </div>
      {error && <ErrorState message={error} retry={() => { setLoading(true); void refresh(); }} />}
      {loading && !result ? <LoadingState /> : result && result.items.length === 0 ? <EmptyState title="No stories found" detail="Try another topic or category." /> : result && <>
        <div className="article-grid">{result.items.map((article) => <article key={article.id} className="article-card">
          <div className="card-top"><span className="badge">{article.category.replaceAll("_", " ")}</span>{article.importance && <span className="badge good"><Star size={11} /> {article.importance}/5</span>}</div>
          <h3>{article.title}</h3>
          <p>{article.summary || "No summary is available for this story."}</p>
          <div className="article-meta"><span>{article.source || "Unknown source"}</span><span>·</span><span>{formatDate(article.published_at)}</span><span>·</span><span>{article.cluster_count} source{article.cluster_count === 1 ? "" : "s"}</span></div>
          {article.url && <a className="article-link" href={article.url} target="_blank" rel="noreferrer"><span>Read source</span><ExternalLink size={12} /></a>}
        </article>)}</div>
        <div style={{ marginTop: 16 }}><Pagination offset={result.offset} limit={result.limit} total={result.total} onChange={setOffset} /></div>
      </>}
    </Panel>
  </>;
}
