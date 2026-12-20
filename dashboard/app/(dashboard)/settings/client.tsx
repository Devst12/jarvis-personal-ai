"use client";

import { Save, ShieldCheck, Rss } from "lucide-react";
import { useState } from "react";
import { AutostartPanel } from "@/components/autostart-panel";
import { api, JarvisSettings, jsonBody } from "@/lib/api";
import { ErrorState, PageHeader, Panel } from "@/components/ui";

export default function SettingsPage({ initialSettings }: { initialSettings: JarvisSettings }) {
  const [settings, setSettings] = useState<JarvisSettings | null>(initialSettings);
  const [start, setStart] = useState(initialSettings.quiet_hours_start);
  const [end, setEnd] = useState(initialSettings.quiet_hours_end);
  const [allowlist, setAllowlist] = useState<string[]>(initialSettings.tool_allowlist);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);

  async function save() {
    setBusy(true); setNotice(""); setError("");
    try {
      const result = await api<JarvisSettings>("settings", {
        method: "PATCH", body: jsonBody({ quiet_hours_start: start, quiet_hours_end: end, tool_allowlist: allowlist }),
      });
      setSettings(result); setNotice("Settings saved. Quiet hours and permissions apply immediately.");
    } catch (cause) { setError(cause instanceof Error ? cause.message : "Could not save settings."); }
    finally { setBusy(false); }
  }

  async function toggleFeed(name: string, enabled: boolean) {
    if (!settings) return;
    const previous = settings;
    setSettings({ ...settings, feeds: settings.feeds.map((feed) => feed.name === name ? { ...feed, enabled } : feed) });
    try {
      const result = await api<JarvisSettings>("settings", { method: "PATCH", body: jsonBody({ feed_enabled: { [name]: enabled } }) });
      setSettings(result); setNotice(`${name} ${enabled ? "enabled" : "paused"}.`); setError("");
    } catch (cause) { setSettings(previous); setError(cause instanceof Error ? cause.message : "Could not update feed."); }
  }

  function toggleTool(name: string) {
    setAllowlist((current) => current.includes(name) ? current.filter((item) => item !== name) : [...current, name]);
  }

  return <>
    <PageHeader title="Settings" subtitle="Tune quiet hours, news sources, and which tools can execute automatically."
      action={<button className="button primary" disabled={busy || !settings} onClick={() => void save()}><Save size={14} /> {busy ? "Saving…" : "Save changes"}</button>} />
    {notice && <div className="notice">{notice}</div>}{error && <ErrorState message={error} />}
    {settings && <div className="dashboard-grid">
      <div className="stack">
        <Panel title="Quiet hours" subtitle="Scheduled notifications are held during this local time window.">
          <div className="form-grid">
            <label className="form-field">Start<input className="field" type="time" value={start} onChange={(event) => setStart(event.target.value)} /></label>
            <label className="form-field">End<input className="field" type="time" value={end} onChange={(event) => setEnd(event.target.value)} /></label>
          </div>
        </Panel>
        <Panel title="RSS feeds" subtitle="Paused feeds are skipped the next time collection runs." action={<Rss size={16} color="#75d6a6" />}>
          <div className="row-list">{settings.feeds.map((feed) => <div className="toggle-row" key={feed.name}><div className="list-row-main"><div className="list-row-title">{feed.name}</div><div className="list-row-detail">{feed.category.replaceAll("_", " ")}</div></div><button className={`toggle ${feed.enabled ? "on" : ""}`} aria-label={`${feed.enabled ? "Pause" : "Enable"} ${feed.name}`} aria-pressed={feed.enabled} onClick={() => void toggleFeed(feed.name, !feed.enabled)} /></div>)}</div>
        </Panel>
        <AutostartPanel />
      </div>
      <div className="stack">
        <Panel title="Execute allowlist" subtitle="Level 3 tools run automatically only when enabled here." action={<ShieldCheck size={16} color="#83deb3" />}>
          {settings.tools.filter((tool) => tool.level === 3).length === 0 ? <p className="muted small">No level 3 tools are currently registered.</p> : settings.tools.filter((tool) => tool.level === 3).map((tool) => <div className="toggle-row" key={tool.name}><div className="list-row-main"><div className="list-row-title">{tool.name}</div><div className="list-row-detail">{tool.description}</div></div><button className={`toggle ${allowlist.includes(tool.name) ? "on" : ""}`} aria-label={`Allow ${tool.name}`} aria-pressed={allowlist.includes(tool.name)} onClick={() => toggleTool(tool.name)} /></div>)}
          <div className="notice">Level 4 tools always require your approval. This setting cannot bypass that review.</div>
        </Panel>
        <Panel title="Permission overview" subtitle="Registered tools and their permission levels.">
          {settings.tools.map((tool) => <div className="list-row" key={tool.name}><div className="list-row-main"><div className="list-row-title">{tool.name}</div><div className="list-row-detail">{tool.description}</div></div><span className={`badge ${tool.level === 4 ? "bad" : tool.level === 3 ? "neutral" : "good"}`}>Level {tool.level}</span></div>)}
        </Panel>
      </div>
    </div>}
  </>;
}
