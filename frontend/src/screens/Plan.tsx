import { useState } from "react";
import { useParams } from "react-router-dom";
import { GripVertical, Lock, Plus, Scissors } from "lucide-react";
import { ApiError } from "../api/client";
import { usePlan, useProjectMutations } from "../api/hooks";
import type { PlanStep, PlanView } from "../api/types";
import { AppShell } from "../components/Shell";
import { Chip, Empty, ErrorCallout, Label, Loading, PageHead, StatusChip } from "../components/ui";
import { YesField } from "../components/YesField";
import { hhmmUtc } from "../lib/format";

type Pending = { key: string; changes?: Record<string, unknown>; cut?: boolean } | null;

function AmendDialog({ pending, onCancel, onConfirm }: { pending: Pending; onCancel: () => void; onConfirm: (reason: string) => void }) {
  const [reason, setReason] = useState("");
  if (!pending) return null;
  return (
    <>
      <div className="drawer-backdrop" onClick={onCancel} />
      <div className="dialog" role="dialog" aria-modal="true" aria-labelledby="amend-title">
        <h2 id="amend-title">Amend the locked plan</h2>
        <p className="muted">The plan is locked (Milestone 1). This change to <span className="mono">{pending.key}</span> is recorded as an amendment and bumps the version.</p>
        <label className="field"><span>Reason (required)</span><input className="input" autoFocus value={reason} onChange={(e) => setReason(e.target.value)} /></label>
        <div className="row"><button className="btn primary" disabled={!reason.trim()} onClick={() => onConfirm(reason)}>Record amendment</button><button className="btn ghost" onClick={onCancel}>Cancel</button></div>
      </div>
    </>
  );
}

function PlanTable({ milestone, steps, locked, onEdit, onCut, onDrop, error }: {
  milestone: PlanStep; steps: PlanStep[]; locked: boolean; error?: unknown;
  onEdit: (key: string, changes: Record<string, unknown>) => void; onCut: (key: string) => void; onDrop: (dragKey: string, overKey: string) => void;
}) {
  const [drag, setDrag] = useState<string | null>(null);
  const [over, setOver] = useState<string | null>(null);
  return (
    <section className="panel" aria-labelledby={`m-${milestone.key}`}>
      <div className="panel-head"><h2 id={`m-${milestone.key}`}><span className="mono faint">{milestone.key}</span> {milestone.title}</h2><StatusChip domain="step" value={milestone.status} /></div>
      <div className="table-wrap"><table className="t plan">
        <colgroup><col className="c-drag" /><col className="c-key" /><col /><col className="c-owner" /><col className="c-effort" /><col className="c-appr" /><col className="c-prio" /><col className="c-status" /><col className="c-act" /></colgroup>
        <thead><tr><th aria-label="Drag" /><th>Key</th><th>Step</th><th>Owner</th><th>Effort</th><th>Approval</th><th>Priority</th><th>Status</th><th aria-label="Actions" /></tr></thead>
        <tbody>
          {steps.map((s) => {
            const isGate = s.kind === "gate";
            const fromKickoff = /^M\d+\.(P|R)\d+$/.test(s.key);
            return (
              <tr key={s.key} className={`${isGate ? "gate-row" : ""}${s.status === "cut" ? " cut" : ""}${over === s.key ? " drag-over" : ""}`}
                draggable={!isGate && !locked} onDragStart={() => setDrag(s.key)} onDragEnd={() => { setDrag(null); setOver(null); }}
                onDragOver={(e) => { if (drag && !isGate) { e.preventDefault(); setOver(s.key); } }}
                onDrop={(e) => { e.preventDefault(); if (drag && drag !== s.key) onDrop(drag, s.key); setDrag(null); setOver(null); }}>
                <td>{!isGate && !locked && <GripVertical size={14} aria-hidden className="faint" />}{isGate && <Lock size={13} aria-hidden className="faint" />}</td>
                <td className="mono">{s.key}</td>
                <td><span className="title" style={{ fontWeight: isGate ? 600 : 500 }}>{s.title}</span>
                  {s.mandatory && !isGate && <Lock size={12} aria-label="mandatory" style={{ marginLeft: 6 }} className="faint" />}
                  {fromKickoff && <> <Chip tone="amber">from kickoff</Chip></>}
                  {s.deliverables.length > 0 && <div className="faint" style={{ fontSize: 12 }}>{s.deliverables.join(" · ")}</div>}</td>
                <td>{isGate ? <StatusChip domain="owner" value="me" /> : (
                  <select className="select" aria-label={`Owner of ${s.key}`} value={s.owner} onChange={(e) => onEdit(s.key, { owner: e.target.value })}>
                    <option value="me">Me</option><option value="pm_agent">PM Agent</option><option value="tool">Tool</option></select>)}</td>
                <td><StatusChip domain="effort" value={s.effort} mono /></td>
                <td>{s.approval ? <Chip tone="blue" mono>{s.approval}</Chip> : <span className="faint">—</span>}</td>
                <td>{isGate ? "—" : (
                  <select className="select" aria-label={`Priority of ${s.key}`} value={s.priority} onChange={(e) => onEdit(s.key, { priority: e.target.value })}>
                    <option value="high">high</option><option value="normal">normal</option><option value="low">low</option></select>)}</td>
                <td><StatusChip domain="step" value={s.status} /></td>
                <td>{!isGate && <button className="btn ghost sm" disabled={s.mandatory || s.status === "cut"} title={s.mandatory ? "Mandatory steps can’t be cut" : "Cut"} onClick={() => onCut(s.key)}><Scissors size={14} aria-hidden /><span className="sr-only">Cut {s.key}</span></button>}</td>
              </tr>
            );
          })}
        </tbody>
      </table></div>
      <ErrorCallout error={error} />
    </section>
  );
}

export function Plan() {
  const { id = "" } = useParams();
  const plan = usePlan(id);
  const m = useProjectMutations(id);
  const [pending, setPending] = useState<Pending>(null);
  const [errs, setErrs] = useState<Record<string, unknown>>({});
  const [order, setOrder] = useState<string[] | null>(null);
  const [adding, setAdding] = useState<string | null>(null);
  const [newTitle, setNewTitle] = useState("");
  const notFound = plan.error instanceof ApiError && plan.error.status === 404;

  if (plan.isLoading) return <AppShell><Loading what="Loading plan" /></AppShell>;
  if (notFound || !plan.data) {
    return (
      <AppShell><PageHead eyebrow="Plan" title="Master Execution Plan" />
        <div className="panel"><Empty title="No plan yet"><p className="muted">Run the kickoff first; then draft a plan tailored from its findings.</p>
          <button className="btn primary" onClick={() => void m.draftPlan.mutateAsync()}>Draft the plan</button></Empty>
          <ErrorCallout error={m.draftPlan.error || (!notFound && plan.error)} /></div>
      </AppShell>
    );
  }
  const view: PlanView = plan.data;
  const locked = view.plan.status === "locked";
  const byKey = Object.fromEntries(view.steps.map((s) => [s.key, s]));
  const keys = order ?? view.steps.map((s) => s.key);
  const steps = keys.map((k) => byKey[k]).filter(Boolean);
  const milestones = steps.filter((s) => s.kind === "milestone");

  const setErr = (mk: string, e: unknown) => setErrs((x) => ({ ...x, [mk]: e }));
  const mk = (key: string) => byKey[key]?.parent_key || key;
  const edit = (key: string, changes: Record<string, unknown>) => {
    if (locked) { setPending({ key, changes }); return; }
    m.patchStep.mutateAsync({ key, changes }).then(() => setErr(mk(key), null), (e) => setErr(mk(key), e));
  };
  const cut = (key: string) => {
    if (locked) { setPending({ key, cut: true }); return; }
    m.cutStep.mutateAsync({ key }).then(() => setErr(mk(key), null), (e) => setErr(mk(key), e));
  };
  const drop = (dragKey: string, overKey: string) => {
    const next = keys.filter((k) => k !== dragKey);
    next.splice(next.indexOf(overKey), 0, dragKey);
    setOrder(next);                                            // optimistic
    m.reorder.mutateAsync({ keys: next, reason: locked ? "reordered" : undefined })
      .then(() => { setOrder(null); setErr(mk(overKey), null); }, (e) => { setOrder(null); setErr(mk(overKey), e); });
  };

  return (
    <AppShell>
      <PageHead eyebrow="Plan" title="Master Execution Plan"
        sub={<>v{view.plan.version} · {locked ? <>locked {hhmmUtc(view.plan.locked_at)}</> : "draft · co-authoring"} · {view.steps.filter((s) => s.kind !== "milestone").length} rows</>}
        right={!locked ? <button className="btn" onClick={() => void m.draftPlan.mutateAsync()}>Re-draft from findings</button> : undefined} />
      <div className="stack">
        <div className="stack">
          {milestones.map((ms) => (
            <div key={ms.key} className="stack tight">
              <PlanTable milestone={ms} steps={steps.filter((s) => s.parent_key === ms.key)} locked={locked} error={errs[ms.key]}
                onEdit={edit} onCut={cut} onDrop={drop} />
              {adding === ms.key ? (
                <form className="row" onSubmit={(e) => { e.preventDefault(); void m.addStep.mutateAsync({ parent_key: ms.key, title: newTitle, reason: locked ? "added step" : undefined })
                  .then(() => { setAdding(null); setNewTitle(""); }, (er) => setErr(ms.key, er)); }}>
                  <label className="sr-only" htmlFor={`add-${ms.key}`}>New step title</label>
                  <input id={`add-${ms.key}`} className="input" style={{ flex: 1 }} autoFocus value={newTitle} onChange={(e) => setNewTitle(e.target.value)} placeholder="New step title" />
                  <button className="btn primary" disabled={!newTitle.trim()}>Add</button><button type="button" className="btn ghost" onClick={() => setAdding(null)}>Cancel</button>
                </form>
              ) : <div><button className="btn ghost sm" onClick={() => setAdding(ms.key)}><Plus size={14} aria-hidden /> Add step to {ms.key}</button></div>}
            </div>
          ))}
          {!locked ? (
            <section className="panel lockbar">
              <div><h2>Lock Milestone 1</h2><p className="muted">After locking, every change is an amendment with a reason.</p></div>
              <YesField button="Lock plan" label="Type YES to lock the plan (exact, case-sensitive)" onConfirm={(typed) => m.lockPlan.mutateAsync(typed)} />
              <ErrorCallout error={m.lockPlan.error} />
            </section>
          ) : (
            <div className="callout green"><div className="title"><Lock size={16} aria-hidden /> Plan v{view.plan.version} is locked. Edits open an amendment dialog.</div></div>
          )}
        </div>
        <aside className="panel stack tight">
          <Label>Versions & amendments</Label>
          <p>v{view.plan.version} · {view.plan.status}</p>
          {view.plan.amendments.length === 0 && <p className="faint">No amendments.</p>}
          {view.plan.amendments.map((a, i) => (
            <div key={i} className="card" style={{ fontSize: 13 }}><div className="mono faint">{hhmmUtc(String(a.at))} · {String(a.by)}</div><div>{String(a.change)}</div><div className="muted">Reason: {String(a.reason)}</div></div>
          ))}
        </aside>
      </div>
      <AmendDialog pending={pending} onCancel={() => setPending(null)} onConfirm={(reason) => {
        const p = pending!;
        const done = () => { setPending(null); setErr(mk(p.key), null); };
        const fail = (e: unknown) => { setPending(null); setErr(mk(p.key), e); };
        (p.cut ? m.cutStep.mutateAsync({ key: p.key, reason }) : m.patchStep.mutateAsync({ key: p.key, changes: p.changes!, reason })).then(done, fail);
      }} />
    </AppShell>
  );
}
