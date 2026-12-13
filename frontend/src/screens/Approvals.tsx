import { useState } from "react";
import { useParams, useSearchParams } from "react-router-dom";
import { useActions, useInbox, useProject, useProjectMutations } from "../api/hooks";
import { AppShell } from "../components/Shell";
import { ApprovalCard, ApprovalCardById } from "../components/ApprovalCard";
import { Empty, ErrorCallout, Loading, PageHead, StatusChip } from "../components/ui";
import { hhmmUtc, num2, parseUtc } from "../lib/format";

const FILTERS = ["all", "awaiting_approval", "blocked", "succeeded", "failed", "rejected", "expired", "superseded"] as const;

function BudgetSettings({ projectId }: { projectId: string }) {
  const project = useProject(projectId);
  const m = useProjectMutations(projectId);
  const [v, setV] = useState("");
  const st = project.data?.settings;
  if (!st) return null;
  return (
    <form className="panel row" onSubmit={(e) => { e.preventDefault(); void m.settings.mutateAsync({ budget_ceiling: Number(v) }).then(() => setV("")); }}>
      <span className="muted">Budget ceiling</span><span className="mono">{st.currency} {num2(st.budget_ceiling)}</span>
      <label className="sr-only" htmlFor="ceiling">New ceiling</label>
      <input id="ceiling" className="input" style={{ width: 140 }} inputMode="decimal" placeholder="New ceiling" value={v} onChange={(e) => setV(e.target.value)} />
      <button className="btn sm" disabled={!v || Number.isNaN(Number(v))}>Set</button>
      <span className="faint" style={{ fontSize: 12 }}>Retry cap {st.retry_cap} · approvals expire after {st.approval_ttl_minutes} min</span>
      <ErrorCallout error={m.settings.error} />
    </form>
  );
}

export function Approvals() {
  const { id = "" } = useParams();
  const [sp, setSp] = useSearchParams();
  const tab = sp.get("tab") === "history" ? "history" : "inbox";
  const focus = sp.get("card");
  const inbox = useInbox(id);
  const actions = useActions(id);
  const project = useProject(id);
  const [filter, setFilter] = useState<(typeof FILTERS)[number]>("all");
  const cards = inbox.data?.cards ?? [];
  const hist = (actions.data ?? []).filter((a) => filter === "all" || a.status === filter);
  const blocked = (actions.data ?? []).filter((a) => a.status === "blocked");
  const readyToRun = (actions.data ?? []).filter((a) => a.status === "approved" || a.status === "executing");
  const recent = (actions.data ?? []).filter((a) => ["succeeded", "failed", "rejected", "expired", "superseded"].includes(a.status)
    && Date.now() - parseUtc(a.updated_at).getTime() < 15 * 60_000);

  return (
    <AppShell>
      <PageHead eyebrow="Approvals" title="Approval cards" sub="Nothing paid, external or destructive runs until you type YES on its card."
        right={<div className="tabs" role="tablist">
          <button role="tab" className="tab" aria-selected={tab === "inbox"} onClick={() => setSp({})}>Inbox · {cards.length}</button>
          <button role="tab" className="tab" aria-selected={tab === "history"} onClick={() => setSp({ tab: "history" })}>History · {(actions.data ?? []).length}</button>
        </div>} />
      <BudgetSettings projectId={id} />
      <ErrorCallout error={inbox.error || actions.error} />
      {focus && <ApprovalCardById projectId={id} actionId={focus} />}
      {tab === "inbox" && (
        <div className="grid2" style={{ alignItems: "start" }}>
          <div className="stack">
            {inbox.isLoading && <Loading what="Loading inbox" />}
            {!inbox.isLoading && cards.length === 0 && readyToRun.length === 0 && <div className="panel"><Empty title="Inbox clear">Nothing waits on your YES.</Empty></div>}
            {cards.filter((c) => c.action.id !== focus).map((c) => <ApprovalCard key={c.action.id} projectId={id} card={c} retryCap={project.data?.settings.retry_cap} />)}
            {readyToRun.filter((a) => a.id !== focus).map((a) => <ApprovalCardById key={a.id} projectId={id} actionId={a.id} />)}
            {recent.length > 0 && <div className="label">Recently handled</div>}
            {recent.filter((a) => a.id !== focus).map((a) => <ApprovalCardById key={a.id} projectId={id} actionId={a.id} />)}
          </div>
          <div className="stack">
            {blocked.length > 0 && <div className="label">Blocked · waits on later gates or budget</div>}
            {blocked.map((a) => <ApprovalCardById key={a.id} projectId={id} actionId={a.id} />)}
          </div>
        </div>
      )}
      {tab === "history" && (
        <section className="panel">
          <div className="panel-head"><h2>History</h2>
            <div className="tabs">{FILTERS.map((f) => <button key={f} className="tab" aria-selected={filter === f} onClick={() => setFilter(f)}>{f === "all" ? "All" : f.replace("_", " ")}</button>)}</div></div>
          <div className="table-wrap"><table className="t">
            <thead><tr><th>Tool</th><th>Status</th><th className="num">{inbox.data?.budget.currency ?? "USD"}</th><th>Detail</th><th>When</th></tr></thead>
            <tbody>{hist.map((a) => (
              <tr key={a.id}>
                <td><button className="btn ghost sm mono" onClick={() => setSp({ card: a.id })}>{a.tool}</button></td>
                <td><StatusChip domain="action" value={a.status} mono label={a.status} /></td>
                <td className="num">{num2(a.estimated_cost)}</td>
                <td className="muted">{a.status === "blocked" ? a.blocked_reasons[0] : a.status === "succeeded" ? "Ran once" : a.status === "approved" ? "YES given · single use" : a.note || a.connector_name}</td>
                <td className="mono faint">{hhmmUtc(a.updated_at)}</td>
              </tr>
            ))}</tbody>
          </table></div>
        </section>
      )}
    </AppShell>
  );
}
