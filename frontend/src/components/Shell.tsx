import type { ReactNode } from "react";
import { Link, useLocation, useParams } from "react-router-dom";
import { Check, FolderOpen, House, ListChecks, Settings as Gear } from "lucide-react";
import { useBrain, useOverview } from "../api/hooks";
import type { Budget } from "../api/types";
import { money } from "../lib/format";
import { sectionOf, type Section } from "../lib/nav";
import { useNeedsOk } from "../lib/needsOk";
import { LiveIndicator, LiveProvider } from "../live/LiveProvider";
import { LlmLine } from "./Brain";
import { OutboundBanner, OutboundToggle } from "./Outbound";

/** Project money, always in view. Money waiting on a YES is shown apart, because it isn't spent yet. */
export function BudgetMeter({ budget, awaiting, projectId }: { budget: Budget; awaiting: number; projectId: string }) {
  if (!budget.ceiling) return (
    <div className="budget"><span>Project money</span><Link to={`/p/${projectId}/settings`}>Set a spending limit</Link></div>
  );
  const pct = (x: number) => `${Math.min(100, Math.max(0, (x / budget.ceiling) * 100))}%`;
  return (
    <div className="budget" aria-label="Project money">
      <span>Project money</span>
      <strong className="figs">{money(budget.remaining, budget.currency)} of {money(budget.ceiling, budget.currency)} left</strong>
      <div className="bar" aria-hidden>
        <span style={{ width: pct(budget.spent), background: "var(--green)" }} />
        <span style={{ width: pct(budget.committed + awaiting), background: "var(--needs-you)" }} />
      </div>
      {awaiting > 0 && <span>{money(awaiting, budget.currency)} waiting for your OK</span>}
    </div>
  );
}

const NAV: Array<[Section, string, string, typeof House]> = [
  ["home", "", "Home", House], ["plan", "plan", "Plan", ListChecks], ["files", "kickoff", "Files", FolderOpen], ["ok", "approvals", "Needs your OK", Check],
];

export function AppShell({ children }: { children: ReactNode }) {
  const { id = "" } = useParams();
  const here = sectionOf(useLocation().pathname);
  const ov = useOverview(id);
  const brain = useBrain(id);
  const waiting = useNeedsOk(id);
  const item = ([section, path, label, Icon]: (typeof NAV)[number]) => (
    <Link key={section} to={`/p/${id}${path && `/${path}`}`} aria-current={here === section ? "page" : undefined}>
      <Icon size={20} aria-hidden /> <span>{label}</span>
      {section === "ok" && waiting.count > 0 && <span className="count" aria-label={`${waiting.count} waiting`}>{waiting.count}</span>}
    </Link>
  );
  return (
    <LiveProvider projectId={id}>
      <div className="shell with-side">
        <aside className="side">
          <div className="side-top">
            <Link to="/" className="all-projects">All projects</Link>
            <strong className="project-name">{(ov.data?.project as { name?: string } | undefined)?.name ?? ""}</strong>
          </div>
          <nav className="nav" aria-label="Project">{NAV.map(item)}</nav>
          <div className="side-foot">
            {ov.data && <BudgetMeter budget={ov.data.budget} awaiting={waiting.cost} projectId={id} />}
            {brain.data?.enabled && <LlmLine b={brain.data} />}
            <LiveIndicator />
            <nav className="nav" aria-label="Settings">{item(["settings", "settings", "Settings", Gear])}</nav>
            <OutboundToggle />
          </div>
        </aside>
        <div className="content">
          <OutboundBanner />
          <main className="main" id="main">{children}</main>
        </div>
      </div>
    </LiveProvider>
  );
}
