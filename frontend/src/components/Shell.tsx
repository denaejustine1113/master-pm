import type { ReactNode } from "react";
import { Link, NavLink, useParams } from "react-router-dom";
import {
  Boxes, Braces, ClipboardList, FileText, FolderOpen, Gauge, Inbox, MessageSquare, Plug, ScrollText, Shield, Sparkles,
} from "lucide-react";
import { useBrain, useInbox, useOverview } from "../api/hooks";
import { LlmLine } from "./Brain";
import { SignOut } from "../auth/Auth";
import { OutboundBanner, OutboundToggle } from "./Outbound";
import type { Budget, Overview } from "../api/types";
import { money, num2 } from "../lib/format";
import { LiveIndicator, LiveProvider } from "../live/LiveProvider";
import { StatusChip } from "./ui";

export function GateRail({ gates, projectId }: { gates: Overview["gates"]; projectId: string }) {
  return (
    <nav className="gate-rail" aria-label="Gates">
      {gates.map((g) => (
        <Link key={g.key} to={`/p/${projectId}/gates#${g.key}`} title={g.title}>
          <StatusChip domain="gate" value={g.status} label={`${g.key} · ${statusLabel(g.status)}`} />
        </Link>
      ))}
    </nav>
  );
}
const statusLabel = (s: string) => ({ PASSED: "Passed", READY: "Ready", NOT_READY: "Not ready", BLOCKED: "Blocked" } as Record<string, string>)[s] || s;

export function BudgetMeter({ budget, awaiting, llm }: { budget: Budget; awaiting: number; llm?: ReactNode }) {
  if (!budget.ceiling) {
    return <div className="budget"><span className="chip" style={{ ["--c" as any]: "var(--amber)" }}>No budget ceiling · paid actions blocked</span>{llm}</div>;
  }
  const pct = (x: number) => `${Math.min(100, Math.max(0, (x / budget.ceiling) * 100))}%`;
  return (
    <div className="budget" aria-label="Budget">
      <div className="row between">
        <span>Budget</span>
        <span className="figs">{money(budget.spent, budget.currency)} / {num2(budget.ceiling)}</span>
      </div>
      <div className="bar" aria-hidden>
        <span style={{ width: pct(budget.spent), background: "var(--green)" }} />
        <span style={{ width: pct(budget.committed + awaiting), background: "var(--amber)" }} />
      </div>
      <span>{num2(budget.remaining)} remaining{awaiting ? ` · ${num2(awaiting)} awaiting YES` : ""}</span>
      {llm}
    </div>
  );
}

export function ApprovalsBadge({ count, projectId }: { count: number; projectId: string }) {
  return (
    <Link to={`/p/${projectId}/approvals`} className="btn sm" style={count ? { borderColor: "rgba(110,168,255,.55)", color: "var(--blue)" } : undefined}>
      <Inbox size={16} aria-hidden /> {count ? `${count} awaiting YES` : "Inbox clear"}
    </Link>
  );
}

const NAV = [
  ["", "Cockpit", Gauge], ["copm", "Co-PM", MessageSquare], ["kickoff", "Kickoff", FolderOpen], ["plan", "Plan", ClipboardList],
  ["gates", "Gates", Shield], ["approvals", "Approvals", Inbox], ["assets", "Assets", Boxes], ["state", "State", Braces],
  ["connectors", "Connectors", Plug], ["brain", "Brain", Sparkles], ["audit", "Audit log", ScrollText],
] as const;

export function AppShell({ children, rail }: { children: ReactNode; rail?: ReactNode }) {
  const { id = "" } = useParams();
  const ov = useOverview(id);
  const inbox = useInbox(id);
  const brain = useBrain(id);
  const cards = inbox.data?.cards ?? [];
  const awaiting = cards.length;
  const awaitingCost = cards.filter((c) => c.action.side_effect === "paid").reduce((s, c) => s + c.cost.estimate, 0);
  return (
    <LiveProvider projectId={id}>
      <div className="shell">
        <div className="top-stack">
        <header className="topbar">
          <div className="brand">
            <Link to="/" className="logo" aria-label="All projects">CP</Link>
            <div className="brand-name"><small>Co-PM</small><strong>{(ov.data?.project as any)?.name ?? id}</strong></div>
            <LiveIndicator />
          </div>
          {ov.data && <GateRail gates={ov.data.gates} projectId={id} />}
          {ov.data && <BudgetMeter budget={ov.data.budget} awaiting={awaitingCost} llm={brain.data?.enabled ? <LlmLine b={brain.data} /> : undefined} />}
          <ApprovalsBadge count={awaiting} projectId={id} />
          <OutboundToggle />
          <SignOut compact />
        </header>
        <OutboundBanner />
        </div>
        <div className={`body${rail ? " with-rail" : ""}`}>
          <nav className="nav" aria-label="Project">
            {NAV.map(([path, label, Icon]) => (
              <NavLink key={label} to={`/p/${id}${path ? `/${path}` : ""}`} end={path === ""}>
                <Icon size={16} aria-hidden /> {label}
                {label === "Approvals" && awaiting > 0 && <span className="count">{awaiting}</span>}
              </NavLink>
            ))}
            <div className="nav-later"><strong>Coming later</strong>Jobs · parallel text-only runs</div>
          </nav>
          <main className="main" id="main">{children}</main>
          {rail && <aside className="rail" aria-label="Approvals inbox">{rail}</aside>}
        </div>
      </div>
    </LiveProvider>
  );
}

export function FileIcon() { return <FileText size={16} aria-hidden />; }
