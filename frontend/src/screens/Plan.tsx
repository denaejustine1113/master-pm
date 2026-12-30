import { Fragment, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { Check, GripVertical, Lock, Pencil, Plus, Scissors, Shield, Sparkles } from "lucide-react";
import { ApiError } from "../api/client";
import { useAssignments, useDocuments, useGates, useOverview, usePlan, useProjectMutations, useQuestions } from "../api/hooks";
import type { AssignmentRow, PlanStep, PlanView } from "../api/types";
import { QuestionsPanel } from "../components/Questions";
import { NextMovePanel } from "../components/NextMove";
import { AppShell } from "../components/Shell";
import { Advisory, StepRow } from "../components/StepRow";
import { Chip, Empty, ErrorCallout, Loading, PageHead, StatusChip, Warn } from "../components/ui";
import { YesField } from "../components/YesField";
import { clock, dayText, docName, words } from "../lib/format";
import { ORIGIN, unreadSummary } from "../lib/planBuild";
import type { Tone } from "../lib/status";

type Pending = { key: string; changes?: Record<string, unknown>; cut?: boolean } | null;

function AmendDialog({ pending, onCancel, onConfirm }: { pending: Pending; onCancel: () => void; onConfirm: (reason: string) => void }) {
  const [reason, setReason] = useState("");
  if (!pending) return null;
  return (
    <>
      <div className="drawer-backdrop" onClick={onCancel} />
      <div className="dialog" role="dialog" aria-modal="true" aria-labelledby="amend-title">
        <h2 id="amend-title">Change the locked plan</h2>
        <p className="muted">Your plan is locked, so Co-PM keeps a note of what changed and why.</p>
        <label className="field"><span>Why? (required)</span><input className="input" autoFocus value={reason} onChange={(e) => setReason(e.target.value)} /></label>
        <div className="row"><button className="btn primary" disabled={!reason.trim()} onClick={() => onConfirm(reason)}>Save the change</button><button className="btn ghost" onClick={onCancel}>Cancel</button></div>
      </div>
    </>
  );
}

/** What the plan builder recorded about a step: where it came from, and whether it is held back until earlier steps are done. */
type About = Record<string, { origin: string; sources: string[]; generates: boolean }>;

function EditDialog({ step, locked, onCancel, onSave }: { step: PlanStep; locked: boolean; onCancel: () => void; onSave: (changes: Record<string, unknown>) => void }) {
  const [title, setTitle] = useState(step.title);
  const [description, setDescription] = useState(step.description);
  const [deliver, setDeliver] = useState(step.deliverables.join("\n"));
  return (
    <>
      <div className="drawer-backdrop" onClick={onCancel} />
      <form className="dialog" role="dialog" aria-modal="true" aria-labelledby="edit-title" onKeyDown={(e) => { if (e.key === "Escape") onCancel(); }}
        onSubmit={(e) => { e.preventDefault(); onSave({ title: title.trim(), description: description.trim(), deliverables: deliver.split("\n").map((x) => x.trim()).filter(Boolean) }); }}>
        <h2 id="edit-title">Edit this step</h2>
        <label className="field"><span>Step</span><input className="input" autoFocus value={title} onChange={(e) => setTitle(e.target.value)} /></label>
        <label className="field"><span>What to do, and when it’s done</span><textarea className="textarea" style={{ minHeight: 140 }} value={description} onChange={(e) => setDescription(e.target.value)} /></label>
        <label className="field"><span>What it delivers (one per line)</span><textarea className="textarea" value={deliver} onChange={(e) => setDeliver(e.target.value)} /></label>
        <div className="row"><button className="btn primary" disabled={!title.trim()}>{locked ? "Next: give a reason" : "Save step"}</button><button type="button" className="btn ghost" onClick={onCancel}>Cancel</button></div>
      </form>
    </>
  );
}

function PlanTable({ milestone, steps, locked, onEdit, onOpen, onCut, onDrop, error, about, names }: {
  about: About; names: Record<string, string>; onOpen: (s: PlanStep) => void;
  milestone: PlanStep; steps: PlanStep[]; locked: boolean; error?: unknown;
  onEdit: (key: string, changes: Record<string, unknown>) => void; onCut: (key: string) => void; onDrop: (dragKey: string, overKey: string) => void;
}) {
  const [drag, setDrag] = useState<string | null>(null);
  const [over, setOver] = useState<string | null>(null);
  return (
    <section className="panel" aria-labelledby={`m-${milestone.key}`}>
      <div className="panel-head"><h2 id={`m-${milestone.key}`}>{milestone.title}</h2><StatusChip domain="step" value={milestone.status} /></div>
      <div className="table-wrap"><table className="t plan">
        <colgroup><col className="c-drag" /><col className="c-key" /><col /><col className="c-owner" /><col className="c-prio" /><col className="c-status" /><col className="c-act" /></colgroup>
        <thead><tr><th aria-label="Drag" /><th>No.</th><th>Step</th><th>Who does it</th><th>How urgent</th><th>Status</th><th aria-label="Actions" /></tr></thead>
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
                  {s.mandatory && !isGate && <Lock size={12} aria-label="can’t be cut" style={{ marginLeft: 6 }} className="faint" />}
                  {s.approval && !isGate && <> <Chip tone="blue">{words(s.approval)}</Chip></>}
                  {s.effort !== "standard_high" && <> <StatusChip domain="effort" value={s.effort} /></>}
                  {fromKickoff && <> <Chip tone="amber">from your files</Chip></>}
                  {about[s.key]?.generates && <> <Chip tone="orange">waits for earlier steps</Chip></>}
                  {about[s.key] && <span className="faint" style={{ fontSize: 14 }}> · {ORIGIN[about[s.key].origin]}{about[s.key].sources.length > 0 && `: ${about[s.key].sources.map((d) => docName(names, d)).join(", ")}`}</span>}
                  {about[s.key] && s.description && <details style={{ fontSize: 15 }}><summary>Details</summary><p className="muted" style={{ whiteSpace: "pre-wrap" }}>{s.description}</p></details>}
                  {s.due_on && <div className="faint" style={{ fontSize: 14 }}>Due {dayText(s.due_on)}</div>}
                  {s.deliverables.length > 0 && <div className="faint" style={{ fontSize: 14 }}>{s.deliverables.join(" · ")}</div>}</td>
                <td>{isGate ? <StatusChip domain="owner" value="me" /> : (
                  <select className="select" aria-label={`Owner of ${s.key}`} value={s.owner} onChange={(e) => onEdit(s.key, { owner: e.target.value })}>
                    <option value="me">You</option><option value="pm_agent">Co-PM</option><option value="tool">An outside AI</option></select>)}</td>
                <td>{isGate ? "—" : (
                  <select className="select" aria-label={`Priority of ${s.key}`} value={s.priority} onChange={(e) => onEdit(s.key, { priority: e.target.value })}>
                    <option value="high">high</option><option value="normal">normal</option><option value="low">low</option></select>)}</td>
                <td><StatusChip domain="step" value={s.status} /></td>
                <td className="acts">{!isGate && s.status !== "cut" && <button className="btn ghost sm" title="Edit" onClick={() => onOpen(s)}><Pencil size={14} aria-hidden /><span className="sr-only">Edit {s.key}</span></button>}
                  {!isGate && <button className="btn ghost sm" disabled={s.mandatory || s.status === "cut"} title={s.mandatory ? "This step can’t be cut" : "Cut"} onClick={() => onCut(s.key)}><Scissors size={14} aria-hidden /><span className="sr-only">Cut {s.key}</span></button>}</td>
              </tr>
            );
          })}
        </tbody>
      </table></div>
      <ErrorCallout error={error} />
    </section>
  );
}

/** The locked plan to work through: stages in order, the steps in each, and the checkpoint that ends it. */
function Stages({ projectId, view }: { projectId: string; view: PlanView }) {
  const q = useAssignments(projectId);
  const gates = useGates(projectId);
  const ov = useOverview(projectId);
  const build = ov.data?.stages.build, run = ov.data?.stages.running;
  const v = q.data;
  if (!v) return q.isLoading ? <Loading what="Opening your plan" /> : <ErrorCallout error={q.error} />;
  const over = (r: AssignmentRow) => r.status === "done" || r.status === "skipped";
  const stages = view.steps.filter((s) => s.kind === "milestone" && s.status !== "cut");
  const rowsOf = (key: string) => v.steps.filter((r) => r.milestone === key);
  const gateOf = (key: string) => {
    const step = view.steps.find((s) => s.kind === "gate" && s.parent_key === key);
    return step && (gates.data ?? []).find((g) => g.key === step.key);
  };
  const finished = (key: string) => rowsOf(key).every(over) && (gateOf(key)?.status ?? "PASSED") === "PASSED";
  const here = stages.find((s) => !finished(s.key))?.key;
  return (
    <>
      <NextMovePanel projectId={projectId} v={v} />
      <QuestionsPanel projectId={projectId} locked />
      {stages.map((ms, i) => {
        const rows = rowsOf(ms.key);
        const open = rows.filter((r) => !over(r));
        const done = rows.filter(over);
        const gate = gateOf(ms.key);
        const list = (xs: AssignmentRow[]) => <ul className="pieces">{xs.map((r) => <StepRow key={r.key} projectId={projectId} r={r} next={r.key === v.next_move.step_key} />)}</ul>;
        return (
          <Fragment key={ms.key}>
            <section className={`panel stack tight stage${ms.key === here ? " current" : ""}`} aria-labelledby={`st-${ms.key}`}>
              <div className="row"><span className="stage-num" aria-hidden>{i + 1}</span><h2 id={`st-${ms.key}`} style={{ flex: 1 }}>{ms.title}</h2>
                {finished(ms.key) ? <Chip tone="green" icon={Check}>Done</Chip> : ms.key === here ? <Chip tone="amber">You’re here</Chip> : <Chip>Later</Chip>}</div>
              {open.length > 0 && list(open)}
              {done.length > 0 && <details><summary>Done or skipped ({done.length})</summary>{list(done)}</details>}
            </section>
            {gate && <div className="stage-gate"><Shield size={18} aria-hidden style={{ flex: "none" }} /><Link to={`/p/${projectId}/gates#${gate.key}`}>Checkpoint: {gate.title}</Link><StatusChip domain="gate" value={gate.status} /></div>}
          </Fragment>
        );
      })}
      {ov.data && <>
        <LastStage n={stages.length + 1} title="Build it" page={`/p/${projectId}/build`} text="Make each part, join them, try the whole thing, turn it on."
          chip={build!.phase === "on" ? ["It’s on", "green"] : build!.parts ? [`${build!.working} of ${build!.parts} parts work`, "blue"] : ["No parts yet", "neutral"]} />
        <LastStage n={stages.length + 2} title="Keep it running" page={`/p/${projectId}/running`} text="What has to keep happening once it’s finished, and whether income is going up. Or close the project."
          chip={{ none: ["Later", "neutral"], running: ["Running", "green"], closed: ["Closed", "neutral"] }[run!.status] as [string, Tone]} />
      </>}
      <Advisory />
    </>
  );
}

function LastStage({ n, title, text, page, chip }: { n: number; title: string; text: string; page: string; chip: [string, Tone] }) {
  return <section className="panel stack tight stage" aria-labelledby={`ls-${n}`}><div className="row"><span className="stage-num" aria-hidden>{n}</span><h2 id={`ls-${n}`} style={{ flex: 1 }}><Link to={page}>{title}</Link></h2><Chip tone={chip[1]}>{chip[0]}</Chip></div>
    <p className="muted">{text}</p></section>;
}

export function Plan() {
  const { id = "" } = useParams();
  const [sp] = useSearchParams();
  const plan = usePlan(id);
  const asked = useQuestions(id).data?.questions.filter((q) => !q.answered && q.kind !== "question").length ?? 0;
  const m = useProjectMutations(id);
  const [pending, setPending] = useState<Pending>(null);
  const [errs, setErrs] = useState<Record<string, unknown>>({});
  const [order, setOrder] = useState<string[] | null>(null);
  const [adding, setAdding] = useState<string | null>(null);
  const [newTitle, setNewTitle] = useState("");
  const [editing, setEditing] = useState<PlanStep | null>(null);
  const docs = useDocuments(id);
  const names = Object.fromEntries((docs.data ?? []).map((d) => [d.id, d.filename]));
  const notFound = plan.error instanceof ApiError && plan.error.status === 404;

  if (plan.isLoading) return <AppShell><Loading what="Opening your plan" /></AppShell>;
  if (notFound || !plan.data) {
    return (
      <AppShell><PageHead title="Your plan" />
        <div className="panel"><Empty title="No plan yet"><p className="muted">Build one from your files, your research or a plan you already wrote. Or start from the general one, which is the same for every project.</p>
          <div className="row"><Link className="btn primary" to={`/p/${id}/plan/build`}><Sparkles size={15} aria-hidden /> Build a plan from what I have</Link>
            <button className="btn" onClick={() => void m.draftPlan.mutateAsync()}>Use the general plan</button></div></Empty>
          <ErrorCallout error={m.draftPlan.error || (!notFound && plan.error)} /></div>
      </AppShell>
    );
  }
  const view: PlanView = plan.data;
  const locked = view.plan.status === "locked";
  const about = (view.plan.source.steps ?? {}) as About;
  const built = view.plan.source.built_from as undefined | { summary: string; earns?: string; direction: string; assumptions: string[]; not_placed: string[]; coverage: Parameters<typeof unreadSummary>[0] };
  const unread = built ? unreadSummary(built.coverage) : [];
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

  const changing = !locked || sp.has("edit");                        // a draft is all about changing it; a locked plan is for working through

  return (
    <AppShell>
      <PageHead title="Your plan"
        sub={built?.earns ? <><strong>How it earns:</strong> {built.earns}</> : locked ? "Work through it one step at a time." : "This is a draft. Change anything, then lock it."}
        right={locked ? <Link className="btn" to={changing ? `/p/${id}/plan` : `/p/${id}/plan?edit`}>{changing ? "Done changing" : <><Pencil size={16} aria-hidden /> Change the plan</>}</Link>
          : <div className="row"><Link className="btn" to={`/p/${id}/plan/build`}><Sparkles size={16} aria-hidden /> Build from what I have</Link>
            {!built && <button className="btn" onClick={() => void m.draftPlan.mutateAsync()}>Start the draft over</button>}</div>} />
      <div className="stack" style={{ gap: 20 }}>
        {!changing ? <Stages projectId={id} view={view} /> : <>
        {built && <section className="panel stack tight">
          {built.direction && <p><strong>Direction:</strong> {built.direction}</p>}
          <p>{built.summary}</p>
          {unread.map((x) => <Warn key={x}>{x}</Warn>)}
          {built.not_placed.length > 0 && <Warn>Didn’t fit from your plan: {built.not_placed.join("; ")}</Warn>}
          {built.assumptions.length > 0 && <details><summary>What Co-PM assumed ({built.assumptions.length})</summary><ul>{built.assumptions.map((x) => <li key={x}>{x}</li>)}</ul></details>}
        </section>}
        <QuestionsPanel projectId={id} locked={locked} />
        <div className="stack">
          {milestones.map((ms) => (
            <div key={ms.key} className="stack tight">
              <PlanTable milestone={ms} steps={steps.filter((s) => s.parent_key === ms.key)} locked={locked} error={errs[ms.key]}
                about={about} names={names} onOpen={setEditing} onEdit={edit} onCut={cut} onDrop={drop} />
              {adding === ms.key ? (
                <form className="row" onSubmit={(e) => { e.preventDefault(); void m.addStep.mutateAsync({ parent_key: ms.key, title: newTitle, reason: locked ? "added step" : undefined })
                  .then(() => { setAdding(null); setNewTitle(""); }, (er) => setErr(ms.key, er)); }}>
                  <label className="sr-only" htmlFor={`add-${ms.key}`}>New step title</label>
                  <input id={`add-${ms.key}`} className="input" style={{ flex: 1 }} autoFocus value={newTitle} onChange={(e) => setNewTitle(e.target.value)} placeholder="New step title" />
                  <button className="btn primary" disabled={!newTitle.trim()}>Add</button><button type="button" className="btn ghost" onClick={() => setAdding(null)}>Cancel</button>
                </form>
              ) : <div><button className="btn ghost sm" onClick={() => setAdding(ms.key)}><Plus size={14} aria-hidden /> Add a step here</button></div>}
            </div>
          ))}
          {!locked ? (
            <section className="panel lockbar">
              <div><h2>Happy with it?</h2><p className="muted">Lock it and the work can start. You can still change it later, with a reason.</p>
                {asked > 0 && <p>{asked === 1 ? "1 question at the top still needs" : `${asked} questions at the top still need`} your answer. Your answers shape the work, so give them first if you can.</p>}</div>
              <YesField button="Lock plan" label="Type YES to lock the plan" onConfirm={(typed) => m.lockPlan.mutateAsync(typed)} />
              <ErrorCallout error={m.lockPlan.error} />
            </section>
          ) : (
            <div className="callout green"><div className="title"><Lock size={16} aria-hidden /> Your plan is locked. Each change asks you for a reason.</div></div>
          )}
        </div>
        </>}
        <details className="panel"><summary>Past changes ({view.plan.amendments.length})</summary>
          <div className="stack" style={{ marginTop: 14 }}>
            <p className="muted">This is version {view.plan.version}{locked && `, locked ${clock(view.plan.locked_at)}`}.</p>
            {view.plan.amendments.map((a, i) => (
              <div key={i} className="card"><div>{String(a.change)}</div><div className="muted">Why: {String(a.reason)}</div><div className="faint">{clock(String(a.at))}</div></div>
            ))}
          </div></details>
      </div>
      {editing && <EditDialog step={editing} locked={locked} onCancel={() => setEditing(null)} onSave={(changes) => { edit(editing.key, changes); setEditing(null); }} />}
      <AmendDialog pending={pending} onCancel={() => setPending(null)} onConfirm={(reason) => {
        const p = pending!;
        const done = () => { setPending(null); setErr(mk(p.key), null); };
        const fail = (e: unknown) => { setPending(null); setErr(mk(p.key), e); };
        (p.cut ? m.cutStep.mutateAsync({ key: p.key, reason }) : m.patchStep.mutateAsync({ key: p.key, changes: p.changes!, reason })).then(done, fail);
      }} />
    </AppShell>
  );
}
