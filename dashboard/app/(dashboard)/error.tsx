"use client";

import { ErrorState, PageHeader } from "@/components/ui";

export default function DashboardError({ error, reset }: { error: Error; reset: () => void }) {
  return <main className="page-content">
    <PageHeader title="Dashboard unavailable" subtitle="JARVIS could not load this page right now." />
    <ErrorState message={error.message || "Check that the JARVIS backend is running."} retry={reset} />
  </main>;
}
