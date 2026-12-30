import type { ReactNode } from "react";
import { Link, useParams } from "react-router-dom";
import { useBrain, useConnectors, useOverview, useProject } from "../api/hooks";
import { SignOut } from "../auth/Auth";
import { BudgetForm } from "../components/BudgetForm";
import { AppShell } from "../components/Shell";
import { ErrorCallout, PageHead } from "../components/ui";
import { llmUsd, money, plural } from "../lib/format";

export function Settings() {
  const { id = "" } = useParams();
  const project = useProject(id);
  const brain = useBrain(id);
  const connectors = useConnectors(id);
  const ov = useOverview(id);
  const st = project.data?.settings;
  const budget = ov.data?.budget;
  const b = brain.data;
  const list = connectors.data?.connectors ?? [];
  const unsorted = list.reduce((n, c) => n + (c.needs_classification?.length ?? 0), 0);
  const row = (title: string, text: ReactNode, page: string) => (
    <div className="set-row"><div><strong>{title}</strong><p className="muted">{text}</p></div>
      <Link className="btn" to={`/p/${id}/${page}`} aria-label={`Open ${title}`}>Open</Link></div>
  );
  return (
    <AppShell>
      <PageHead title="Settings" sub="You won’t need these day to day. Everything Co-PM can do is still here." />
      <ErrorCallout error={project.error} />
      <section className="panel"><h2>Money</h2>
        {budget && <div className="set-row" style={{ flexWrap: "wrap" }}><div><strong>Project spending limit</strong>
          <p className="muted">{budget.ceiling ? `${money(budget.ceiling, budget.currency)}. Co-PM can’t go over it.` : "Not set, so nothing that costs money can run."}</p></div>
          <BudgetForm projectId={id} ceiling={budget.ceiling} currency={budget.currency} /></div>}
        {row("Claude", b?.connected === false ? "Not connected yet. It needs a key before it can read your files or write a plan." : b?.enabled ? `On. $${llmUsd(b.llm_remaining)} of $${llmUsd(b.llm_budget)} left. Pick the model, change the limit or turn it off.` : "Off. Turn it on, pick the model and set its limit.", "brain")}
      </section>
      <section className="panel"><h2>Outside tools</h2>
        {row("Connected tools", <>{plural(list.length, "tool set")} connected{unsorted ? `, ${unsorted} waiting for you to sort` : ""}. Add one, or set what each may do and what it costs. Your own graphics computer and practice mode are here too.</>, "connectors")}
      </section>
      <section className="panel"><h2>Under the hood</h2>
        {row("Full history", "Everything that happened, who did it, and proof that nothing was altered.", "audit")}
        {row("Project records", "What Co-PM goes by in full, with older versions and the raw data.", "state")}
        {row("Checkpoint rules", "What each checkpoint tests, what it locks, and how to reopen one.", "gates")}
        {st && <div className="set-row"><div><strong>Limits on what you approve</strong><p className="muted">A YES lasts {plural(st.approval_ttl_minutes, "minute")}. Something that failed can be tried again {plural(st.retry_cap, "time")}.</p></div></div>}
      </section>
      <div><SignOut /></div>
    </AppShell>
  );
}
