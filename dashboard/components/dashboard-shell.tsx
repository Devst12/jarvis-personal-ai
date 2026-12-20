"use client";

import {
  Activity, BookOpen, CheckCheck, Cpu, FileText, FolderHeart, LayoutDashboard,
  LogOut, Menu, Mic, Newspaper, Settings2, ShieldCheck, X,
} from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { ReactNode, useState } from "react";
import { VoiceButton } from "@/components/voice-button";

const navigation = [
  { href: "/overview", label: "Overview", icon: LayoutDashboard },
  { href: "/voice", label: "Voice", icon: Mic },
  { href: "/news", label: "News", icon: Newspaper },
  { href: "/research", label: "Research", icon: BookOpen },
  { href: "/tasks", label: "Tasks", icon: Activity },
  { href: "/memory", label: "Memory", icon: FolderHeart },
  { href: "/approvals", label: "Approvals", icon: ShieldCheck },
  { href: "/system", label: "System", icon: Cpu },
  { href: "/settings", label: "Settings", icon: Settings2 },
];

const titles: Record<string, string> = {
  overview: "Overview", news: "News intelligence", research: "Research library",
  tasks: "Scheduled tasks", memory: "Saved memory", approvals: "Approvals",
  system: "System health", settings: "Settings", voice: "Voice",
};

export function DashboardShell({ children, initialOnline }: { children: ReactNode; initialOnline: boolean }) {
  const pathname = usePathname();
  const router = useRouter();
  const online = initialOnline;
  const [menuOpen, setMenuOpen] = useState(false);

  async function signOut() {
    await fetch("/api/logout", { method: "POST" });
    router.replace("/login");
  }

  const section = pathname.split("/")[1] || "overview";
  return (
    <div className="app-frame">
      <button className="mobile-menu button icon-button" onClick={() => setMenuOpen(true)} aria-label="Open navigation">
        <Menu size={19} />
      </button>
      {menuOpen && <button className="mobile-scrim" aria-label="Close navigation" onClick={() => setMenuOpen(false)} />}
      <aside className={`sidebar ${menuOpen ? "sidebar-open" : ""}`}>
        <div className="brand-row">
          <div className="brand-mark">J</div>
          <div><strong>JARVIS</strong><span>PERSONAL ASSISTANT</span></div>
          <button className="mobile-close button icon-button" onClick={() => setMenuOpen(false)} aria-label="Close navigation"><X size={18} /></button>
        </div>
        <div className="nav-label">WORKSPACE</div>
        <nav className="side-nav">
          {navigation.map(({ href, label, icon: Icon }) => (
            <Link key={href} href={href} onClick={() => setMenuOpen(false)} className={`nav-link ${section === href.slice(1) ? "active" : ""}`}>
              <Icon size={18} strokeWidth={1.8} /><span>{label}</span>
              {label === "Approvals" && <span className="nav-dot" />}
            </Link>
          ))}
        </nav>
        <div className="sidebar-bottom">
          <div className="local-card"><span className="local-orb" /><div><b>Local and private</b><small>Running on this device</small></div></div>
          <button className="signout-button" onClick={signOut}><LogOut size={16} /> Sign out</button>
        </div>
      </aside>
      <div className="main-column">
        <header className="topbar">
          <div className="breadcrumb"><FileText size={15} /><span>Workspace</span><span className="crumb-sep">/</span><strong>{titles[section] || "JARVIS"}</strong></div>
          <div className="topbar-right">
            <span className={`status-pill ${online ? "is-online" : online === false ? "is-offline" : ""}`}><span />{online ? "All systems online" : online === false ? "API unavailable" : "Checking status"}</span>
            <div className="avatar">J</div>
          </div>
        </header>
        <main className="page-content">{children}</main>
        <footer className="footer-note"><CheckCheck size={14} /> JARVIS local workspace <span>•</span> Private by design</footer>
        <VoiceButton />
      </div>
    </div>
  );
}
