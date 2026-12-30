import { useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { useActions, useProject } from "../api/hooks";
import type { Gate, JobCard } from "../api/types";
import { AppShell } from "../components/Shell";
import { ApprovalCard, ApprovalCardById } from "../components/ApprovalCard";
import { Chip, Empty, ErrorCallout, Loading, PageHead, StatusChip } from "../components/ui";
import { clock, money, parseUtc, plural, words } from "../lib/format";
import { useNeedsOk } from "../lib/needsOk";
import { statusDef } from "../lib/status";

const FILTERS = ["all", "pending_approval", "blocked", "succeeded", "failed", "rejected", "expired", "superseded"] as const;

/** Jobs and the ready checkpoint also wait for a typed YES. It is typed on their own page, next to what it covers. */
function AlsoWaiting({ id, jobs, gate }: { id: string; jobs: JobCard[]; gate?: Gate }) {
  const card = (chip: string, title: string, text: string, to: string, label: string) => (
    <article key={to} className="panel stack tight next-move"><div><Chip tone="amber">{chip}</Chip></div><h2>{title}</h2><p className="muted">{text}</p>
      <div><Link className="btn primary" to={`/p/${id}${to}`}>{label}</Link></div></article>
  );
  return (
    <>
      {jobs.map((c) => c.job.status === "slice_review"
        ? card("Test batch ready", `Run the rest of “${c.job.title}”?`, "The first few pieces are done. Read them, then say if the rest should run.", `/jobs?job=${c.job.id}`, "Read the results")
        : c.job.status === "proposed" ? card("Big job", `Start “${c.job.title}”?`, "It does a small test batch first.", `/jobs?job=${c.job.id}`, "Look at the job")
          : card("Big job", `Continue “${c.job.title}”?`, "It was interrupted. Finished pieces are kept.", `/jobs?job=${c.job.id}`, "Look at the job"))}
      {gate && card("Checkpoint", gate.title, gate.open_steps.length ? `Its checks are done, but ${plural(gate.open_steps.length, "earlier step")} ${gate.open_steps.length === 1 ? "is" : "are"} still open.` : "Everything it needs is done.",
        `/gates#${gate.key}`, "Open the checkpoint")}
    </>
  );
}

export function Approvals() {
  const { id = "" } = useParams();
  const [sp, setSp] = useSearchParams();
  const tab = sp.get("tab") === "history" ? "history" : "inbox";
  const focus = sp.get("card");
  const waiting = useNeedsOk(id);
  const actions = useActions(id);
  const project = useProject(id);
  const [filter, setFilter] = useState<(typeof FILTERS)[number]>("all");
  const cards = waiting.cards;
  const hist = (actions.data ?? []).filter((a) => filter === "all" || a.status === filter);
  const blocked = (actions.data ?? []).filter((a) => a.status === "blocked");
  const readyToRun = (actions.data ?? []).filter((a) => a.status === "approved" || a.status === "executing");
  const recent = (actions.data ?? []).filter((a) => ["succeeded", "failed", "rejected", "expired", "superseded"].includes(a.status)
    && Date.now() - parseUtc(a.updated_at).getTime() < 15 * 60_000);

  return (
    <AppShell>
      <PageHead title={waiting.loading ? "Needs your OK" : waiting.count === 0 ? "Nothing needs your OK" : waiting.count === 1 ? "1 thing needs your OK" : `${waiting.count} things need your OK`}
        sub="Nothing gets spent, sent or made for real until you say YES here."
        right={<div className="tabs" role="tablist">
          <button role="tab" className="tab" aria-selected={tab === "inbox"} onClick={() => setSp({})}>Waiting ({waiting.count})</button>
          <button role="tab" className="tab" aria-selected={tab === "history"} onClick={() => setSp({ tab: "history" })}>Past answers ({(actions.data ?? []).length})</button>
        </div>} />
      <ErrorCallout error={waiting.error || actions.error} />
      {focus && <ApprovalCardById projectId={id} actionId={focus} />}
      {tab === "inbox" && (
        <div className="stack" style={{ gap: 20 }}>
            {waiting.loading && <Loading what="Looking for anything that needs you" />}
            {!waiting.loading && waiting.count === 0 && readyToRun.length === 0 && <div className="panel"><Empty title="You’re all caught up">When something needs your YES, it shows up here.</Empty></div>}
            {cards.filter((c) => c.action.id !== focus).map((c) => <ApprovalCard key={c.action.id} projectId={id} card={c} retryCap={project.data?.settings.retry_cap} />)}
            {readyToRun.filter((a) => a.id !== focus).map((a) => <ApprovalCardById key={a.id} projectId={id} actionId={a.id} />)}
            <AlsoWaiting id={id} jobs={waiting.jobs} gate={waiting.gate} />
            {recent.length > 0 && <div className="label">Just answered</div>}
            {recent.filter((a) => a.id !== focus).map((a) => <ApprovalCardById key={a.id} projectId={id} actionId={a.id} />)}
            {blocked.length > 0 && <div className="label">Can’t go ahead yet</div>}
            {blocked.map((a) => <ApprovalCardById key={a.id} projectId={id} actionId={a.id} />)}
        </div>
      )}
      {tab === "history" && (
        <section className="panel">
          <div className="panel-head"><h2>Past answers</h2>
            <div className="tabs">{FILTERS.map((f) => <button key={f} className="tab" aria-selected={filter === f} onClick={() => setFilter(f)}>{f === "all" ? "All" : statusDef("action", f).label}</button>)}</div></div>
          <div className="table-wrap"><table className="t">
            <thead><tr><th>What</th><th>Answer</th><th className="num">Cost</th><th>More</th><th>When</th></tr></thead>
            <tbody>{hist.map((a) => (
              <tr key={a.id}>
                <td><button className="btn ghost sm" onClick={() => setSp({ card: a.id })}>{words(a.tool)}</button></td>
                <td><StatusChip domain="action" value={a.status} /></td>
                <td className="num">{money(a.estimated_cost, project.data?.settings.currency)}</td>
                <td className="muted">{a.status === "blocked" ? a.blocked_reasons[0] : a.status === "succeeded" ? "Ran once" : a.status === "approved" ? "You said YES. Not run yet." : a.note || a.connector_name}</td>
                <td className="mono faint">{clock(a.updated_at)}</td>
              </tr>
            ))}</tbody>
          </table></div>
        </section>
      )}
    </AppShell>
  );
}
