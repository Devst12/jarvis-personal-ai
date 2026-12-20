"use client";

import { useEffect, useState } from "react";
import { api, jsonBody } from "@/lib/api";
import { Panel } from "@/components/ui";

type AutostartStatus = {
  installed: boolean;
  task_name: string;
  message?: string;
};

export function AutostartPanel() {
  const [status, setStatus] = useState<AutostartStatus | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  useEffect(() => {
    async function load() {
      const data = await api<AutostartStatus>("autostart");
      setStatus(data);
      setError("");
    }
    void load();
  }, []);

  async function toggle() {
    if (!status || busy) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const next = await api<AutostartStatus>("autostart", {
        method: "POST",
        body: jsonBody({ action: status.installed ? "uninstall" : "install" }),
      });
      setStatus(next);
      setNotice(
        next.installed
          ? "JARVIS will start hidden at sign-in."
          : "JARVIS will not start at sign-in.",
      );
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not change autostart.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Panel
      title="Autostart at sign-in"
      subtitle="Start JARVIS hidden every time this laptop signs in."
      action={
        <span className={`badge ${status?.installed ? "good" : "neutral"}`}>
          {status ? (status.installed ? "On" : "Off") : "…"}
        </span>
      }
    >
      {error && <div className="notice error">{error}</div>}
      {notice && <div className="notice">{notice}</div>}
      {status ? (
        <div className="toggle-row">
          <div className="list-row-main">
            <div className="list-row-title">
              {status.installed ? "Scheduled logon task installed" : "No logon task"}
            </div>
            <div className="list-row-detail">Task: {status.task_name}</div>
          </div>
          <button
            type="button"
            className={`toggle${status.installed ? " on" : ""}`}
            role="switch"
            aria-checked={status.installed}
            aria-label={status.installed ? "Disable autostart" : "Enable autostart"}
            disabled={busy}
            onClick={toggle}
          />
        </div>
      ) : (
        <p className="muted small">Loading…</p>
      )}
    </Panel>
  );
}