import { useState, type FormEvent, type ReactNode } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { ArrowLeft, ArrowRight, Check, Loader2, Lock, RotateCcw, ShieldCheck, Square } from "lucide-react";
import { useBrain, useDocuments, usePlan, usePlanBuild, useProjectMutations } from "../api/hooks";
import type { PlanBuild as Build } from "../api/types";
import { ConnectClaude } from "../components/ConnectClaude";
import { AppShell } from "../components/Shell";
import { Chip, ErrorCallout, Loading, PageHead, StatusChip, Warn } from "../components/ui";
import { YesField } from "../components/YesField";
import { docName, llmUsd, plural } from "../lib/format";
import { buildingText, failedWithoutKey, isBuilding, isOpen, mediaFiles, MODES, ORIGIN, QUESTIONS, suggestedCap, unreadSummary, type BuildMode } from "../lib/planBuild";

type Names = Record<string, string>;
const Sources = ({ ids, names }: { ids: string[]; names: Names }) => <>{ids.map((d) => <Chip key={d} mono>{docName(names, d)}</Chip>)}</>;

function Setup({ projectId, onCancel }: { projectId: string; onCancel?: () => void }) {
  const docs = useDocuments(projectId);
  const m = useProjectMutations(projectId);
  const [mode, setMode] = useState<BuildMode>("documents");
  const [skipped, setSkipped] = useState<string[]>([]);
  const [answers, setAnswers] = useState<Record<string, string>>({});
  const [planDoc, setPlanDoc] = useState("");
  const [planText, setPlanText] = useState("");
  const all = docs.data ?? [];
  const readable = all.filter((d) => d.word_count > 0);
  const hidden = all.length - readable.length;
  const existing = mode === "existing_plan";
  const offered = readable.filter((d) => !(existing && d.id === planDoc));
  const picked = offered.filter((d) => !skipped.includes(d.id));
  const missing = existing ? !planDoc && !planText.trim() : !picked.length;

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (missing || m.proposeBuild.isPending) return;
    // Files Co-PM can't read are sent along too, so the build can list them as not read.
    const doc_ids = [...picked, ...all.filter((d) => d.word_count === 0)].map((d) => d.id);
    await m.proposeBuild.mutateAsync({ mode, doc_ids, answers, plan_doc_id: existing ? planDoc : "", plan_text: existing && !planDoc ? planText : "" })
      .catch(() => undefined);
  }

  return (
    <form className="panel stack" aria-label="Build a plan" onSubmit={(e) => void submit(e)}>
      <div className="row between"><h2>What are you starting with?</h2>{onCancel && <button type="button" className="btn ghost sm" onClick={onCancel}>Cancel</button>}</div>
      <fieldset className="side-grid mode-grid"><legend className="sr-only">What are you starting with?</legend>
        {MODES.map((x) => (
          <label key={x.id} className={`side-opt${mode === x.id ? " on" : ""}`}>
            <input type="radio" name="mode" checked={mode === x.id} onChange={() => setMode(x.id)} />
            <span className="stack tight"><strong>{x.label}</strong><small className="faint">{x.help}</small></span></label>
        ))}</fieldset>

      {existing && <div className="stack tight">
        <label className="field"><span>Where is your plan?</span>
          <select className="select" value={planDoc} onChange={(e) => setPlanDoc(e.target.value)}>
            <option value="">I’ll paste it below</option>{readable.map((d) => <option key={d.id} value={d.id}>{d.filename}</option>)}</select></label>
        {!planDoc && <label className="field"><span>Your plan</span>
          <textarea className="textarea" style={{ minHeight: 160 }} value={planText} onChange={(e) => setPlanText(e.target.value)} /></label>}
      </div>}

      <div className="stack tight">
        <h3>{existing ? "Other files to use (optional)" : "Files to read"}</h3>
        {docs.isLoading ? <Loading /> : !readable.length
          ? <p className="faint">No files Co-PM can read yet. <Link to={`/p/${projectId}/kickoff`}>Add them</Link> and come back.</p>
          : <fieldset className="pick-list"><legend className="sr-only">Documents</legend>
            <label className="row"><input type="checkbox" checked={picked.length === offered.length}
              onChange={(e) => setSkipped(e.target.checked ? [] : offered.map((d) => d.id))} /> <strong>All {offered.length}</strong></label>
            {offered.map((d) => (
              <label key={d.id} className="row"><input type="checkbox" checked={!skipped.includes(d.id)}
                onChange={(e) => setSkipped(e.target.checked ? skipped.filter((x) => x !== d.id) : [...skipped, d.id])} />
                <span className="pick-name">{d.filename}</span> <span className="faint">{plural(d.word_count, "word")}</span></label>
            ))}</fieldset>}
        {hidden > 0 && <p className="faint" style={{ fontSize: 14 }}>{plural(hidden, "file")} with no text to read, such as pictures, audio or video, {hidden === 1 ? "isn’t" : "aren’t"} shown here.</p>}
      </div>

      <div className="stack tight">
        <h3>A few answers that help</h3>
        <p className="faint" style={{ fontSize: 14 }}>All optional. Leave out anything you haven’t decided, and Co-PM will say what it assumed.</p>
        <div className="grid2">{QUESTIONS.map((q) => (
          <label key={q.id} className="field"><span>{q.label}</span>
            <textarea className="textarea" style={{ minHeight: 60 }} maxLength={2000} placeholder={q.hint} value={answers[q.id] ?? ""}
              onChange={(e) => setAnswers({ ...answers, [q.id]: e.target.value })} /></label>
        ))}</div>
      </div>
      <div className="row"><button className="btn primary" disabled={missing || m.proposeBuild.isPending}><ArrowRight size={16} aria-hidden /> See the cost</button>
        <span className="faint" style={{ fontSize: 14 }}>{missing ? existing ? "Paste your plan or pick its file." : "Pick at least one file." : "Free. Nothing is sent to Claude yet."}</span></div>
      <ErrorCallout error={m.proposeBuild.error} />
    </form>
  );
}

/** Spending cap + typed YES: the first start, and any later one that needs a new go-ahead. */
function GoAhead({ projectId, b, question, children, button }: { projectId: string; b: Build; question: string; children: ReactNode; button: string }) {
  const m = useProjectMutations(projectId);
  const [cap, setCap] = useState(suggestedCap(b));
  const ok = Number(cap) > b.spent;
  return (
    <div className="decision stack tight">
      <p className="q">{question}</p>
      <p className="muted">{children}</p>
      <label className="field" style={{ maxWidth: 260 }}><span>Spending cap for the whole build (USD)</span>
        <input className="input mono" inputMode="decimal" value={cap} onChange={(e) => setCap(e.target.value)} /></label>
      {!ok && <p className="faint">Set a cap above {b.spent ? `the $${llmUsd(b.spent)} already spent` : "0"}.</p>}
      {b.warnings.map((w) => <Warn key={w}>{w} <Link to={`/p/${projectId}/brain`}>Change it in Settings</Link>.</Warn>)}
      {!b.brain.enabled && <Warn>This uses Claude. <Link to={`/p/${projectId}/brain`}>Turn it on</Link> with a budget first.</Warn>}
      <YesField label="Type YES to go ahead" button={button} blocked={!ok || !b.brain.enabled || b.brain.connected === false}
        onConfirm={(typed) => m.startBuild.mutateAsync({ bid: b.id, confirmation: typed, llm_cap: Number(cap) })} />
      <ErrorCallout error={m.startBuild.error} />
    </div>
  );
}

function Unread({ projectId, b }: { projectId: string; b: Build }) {
  const m = useProjectMutations(projectId);
  const go = (retry: boolean) => m.buildUnread.mutate({ bid: b.id, retry });
  if (failedWithoutKey(b)) return (
    <div className="decision stack tight">
      <p className="q">Claude is connected now. Read your files?</p>
      <p className="muted">It wasn’t connected when you tried before, so nothing was read. Your files are fine.</p>
      <div><button className="btn primary" disabled={m.buildUnread.isPending} onClick={() => go(true)}><ArrowRight size={16} aria-hidden /> Read my files</button></div>
      <p className="faint" style={{ fontSize: 14 }}>This stays within the ${llmUsd(b.llm_cap)} cap you set.</p>
      <ErrorCallout error={m.buildUnread.error} />
    </div>
  );
  const nothing = b.reading.done === 0 && b.mode !== "existing_plan";
  return (
    <div className="decision stack tight">
      <p className="q">{plural(b.reading.failed.length, "section")} couldn’t be read. What next?</p>
      <ul>{b.reading.failed.slice(0, 12).map((f) => <li key={f.label}>{f.label}: <span className="muted">{f.error}</span></li>)}
        {b.reading.failed.length > 12 && <li>and {b.reading.failed.length - 12} more</li>}</ul>
      <div className="row"><button className="btn primary" disabled={m.buildUnread.isPending} onClick={() => go(true)}><RotateCcw size={15} aria-hidden /> Try those again</button>
        {!nothing && <button className="btn" disabled={m.buildUnread.isPending} onClick={() => go(false)}>Go on without them</button>}</div>
      <p className="faint" style={{ fontSize: 14 }}>This stays within your ${llmUsd(b.llm_cap)} cap. The plan will list what wasn’t read.</p>
      <ErrorCallout error={m.buildUnread.error} />
    </div>
  );
}

function Directions({ projectId, b, names }: { projectId: string; b: Build; names: Names }) {
  const m = useProjectMutations(projectId);
  const d = b.directions!;
  const [pick, setPick] = useState<number | null>(b.chosen ?? d.recommended);
  const [note, setNote] = useState(b.comment);
  const own = pick === -1;
  return (
    <section className="panel stack" aria-labelledby="dir-h">
      <h2 id="dir-h">Pick a direction</h2>
      {b.fell_back && <p>Your files don’t say what you want, so Co-PM worked out where they point instead of guessing.</p>}
      <p className="muted"><strong>Recommended: {d.directions[d.recommended].title}.</strong> {d.why_recommended}</p>
      <fieldset className="stack" style={{ border: 0, margin: 0, padding: 0 }}><legend className="sr-only">Direction</legend>
        {d.directions.map((x, i) => (
          <label key={x.title} className={`side-opt${pick === i ? " on" : ""}`}><input type="radio" name="direction" checked={pick === i} onChange={() => setPick(i)} />
            <span className="stack tight" style={{ minWidth: 0 }}>
              <span className="row"><strong>{x.title}</strong>{i === d.recommended && <Chip tone="green" icon={Check}>recommended</Chip>}</span>
              <span>{x.summary}</span>
              <span><strong>Why:</strong> <span className="muted">{x.why}</span></span>
              {x.earns && <span><strong>How it makes money:</strong> <span className="muted">{x.earns}</span></span>}
              <span><strong>Downside:</strong> <span className="muted">{x.tradeoffs}</span></span>
              {x.first_moves.length > 0 && <span><strong>First moves:</strong> <span className="muted">{x.first_moves.join("; ")}</span></span>}
              <span className="row">{x.sources.length ? <Sources ids={x.sources} names={names} /> : <span className="faint">No file cited</span>}</span>
            </span></label>
        ))}
        <label className={`side-opt${own ? " on" : ""}`}><input type="radio" name="direction" checked={own} onChange={() => setPick(-1)} />
          <span><strong>Something else</strong> <span className="muted">Describe it below.</span></span></label>
      </fieldset>
      <label className="field"><span>{own ? "What do you want instead?" : "Anything to change or add? (optional)"}</span>
        <textarea className="textarea" maxLength={2000} value={note} onChange={(e) => setNote(e.target.value)} /></label>
      {d.disagreements.length > 0 && <details open><summary>Where your files disagree ({d.disagreements.length})</summary>
        <ul>{d.disagreements.map((x) => <li key={x.topic}><strong>{x.topic}:</strong> {x.positions.map((p) => `${docName(names, p.source)} says ${p.says}`).join("; ")}</li>)}</ul></details>}
      {d.dated.length > 0 && <details open><summary>What looks out of date ({d.dated.length})</summary>
        <ul>{d.dated.map((x) => <li key={x.text}>{x.text} <Sources ids={x.sources} names={names} /></li>)}</ul></details>}
      {d.assumptions.length > 0 && <details><summary>What Co-PM assumed ({d.assumptions.length})</summary><ul>{d.assumptions.map((x) => <li key={x}>{x}</li>)}</ul></details>}
      <p className="faint" style={{ fontSize: 14 }}>This comes only from the files you added. Co-PM didn’t look anything up.</p>
      <div className="row"><button className="btn primary" disabled={pick === null || (own && !note.trim()) || m.chooseDirection.isPending}
        onClick={() => m.chooseDirection.mutate({ bid: b.id, index: own ? null : pick, comment: note })}><ArrowRight size={16} aria-hidden /> Plan this direction</button>
        <span className="faint" style={{ fontSize: 14 }}>Costs at most about ${llmUsd(b.estimate)}, within your ${llmUsd(b.llm_cap)} cap.</span></div>
      <ErrorCallout error={m.chooseDirection.error} />
    </section>
  );
}

function Proposal({ projectId, b, names }: { projectId: string; b: Build; names: Names }) {
  const m = useProjectMutations(projectId);
  const nav = useNavigate();
  const p = b.proposal!;
  const [replace, setReplace] = useState(false);
  const use = () => m.applyBuild.mutateAsync({ bid: b.id, replace }).then(() => nav(`/p/${projectId}/plan`)).catch(() => undefined);
  const asked = [...p.questions, ...p.stages.flatMap((st) => st.steps).filter((x) => x.asks)];
  const picks = asked.every((x) => x.options?.length) ? "Each one has suggested answers to pick from." : "Claude can suggest answers to pick from.";
  const useIt = <>
    {b.has_draft_plan && <label className="row" style={{ alignItems: "flex-start", flexWrap: "nowrap" }}><input type="checkbox" checked={replace} onChange={(e) => setReplace(e.target.checked)} style={{ marginTop: 4 }} />
      <span>Replace my current draft plan and any edits in it</span></label>}
    <div className="row"><button className="btn primary" disabled={(b.has_draft_plan && !replace) || m.applyBuild.isPending} onClick={() => void use()}><Check size={16} aria-hidden /> Use this as my draft plan</button>
      <span className="faint" style={{ fontSize: 14 }}>Nothing is locked yet. You can edit every step first.</span></div>
    <ErrorCallout error={m.applyBuild.error} />
  </>;
  return (
    <>
      <section className="panel stack next-move" aria-labelledby="todo-h">
        <h2 id="todo-h">Your plan is ready. What to do next</h2>
        <p>There’s nothing to fill in on this page. Read the plan below, and if it looks right:</p>
        <ol className="stack tight" style={{ margin: 0, paddingLeft: 22 }}>
          <li>Press <strong>Use this as my draft plan</strong>.</li>
          <li>{asked.length ? `Answer ${plural(asked.length, "question")} on the next page. ${picks}` : "Decide what’s yours to decide on the next page. Claude can suggest answers to pick from."}</li>
          <li>Change any step you want, then lock the plan so the work can start.</li>
        </ol>
        {useIt}
      </section>
      <section className="panel stack" aria-labelledby="prop-h">
        <h2 id="prop-h">Proposed plan</h2>
        <p>{p.summary}</p>
        {p.earns ? <p><strong>How it makes money:</strong> {p.earns}</p>
          : <Warn>This plan doesn’t say how it makes money. Settle that before you lock it.</Warn>}
        {p.questions.length > 0 && <div className="callout amber stack tight"><strong>{plural(p.questions.length, "question")} only you can answer</strong>
          <ul>{p.questions.map((q) => <li key={q.question}>{q.question} <span className="muted">{q.why}</span></li>)}</ul>
          <span className="faint">You’ll answer these on the next page.</span></div>}
        {p.not_placed.length > 0 && <Warn>Didn’t fit from your plan: {p.not_placed.join("; ")}</Warn>}
        {p.moved.length > 0 && <Warn>Held until after the first checkpoint, because {p.moved.length === 1 ? "it makes" : "they make"} the final work, spend{p.moved.length === 1 ? "s" : ""} money or can’t be undone: {p.moved.join("; ")}</Warn>}
        {p.assumptions.length > 0 && <details><summary>What Co-PM assumed ({p.assumptions.length})</summary><ul>{p.assumptions.map((x) => <li key={x}>{x}</li>)}</ul></details>}
      </section>
      {p.stages.map((st, i) => (
        <section key={i} className="panel stack tight" aria-labelledby={`st-${i}`}>
          <h2 id={`st-${i}`} style={{ fontSize: 19 }}><span className="faint mono">{i + 1}</span> {st.title}</h2>
          {st.description && <p className="muted">{st.description}</p>}
          <ol className="pieces">{st.steps.map((x, n) => (
            <li key={n} className="piece build-step stack tight">
              <span className="row"><strong>{x.title}</strong><StatusChip domain="owner" value={x.owner} />
                {x.generates && <Chip tone="orange">waits for earlier steps</Chip>}
                <span className="faint" style={{ fontSize: 14 }}>{ORIGIN[x.origin]}</span><Sources ids={x.sources} names={names} /></span>
              {x.description && <span className="muted">{x.description}</span>}
              {x.asks && <span><strong>You’ll decide:</strong> <span className="muted">{x.asks}</span></span>}
              {x.done_when && <span><strong>Done when:</strong> <span className="muted">{x.done_when}</span></span>}
            </li>
          ))}</ol>
          {st.gate && <p className="row"><Lock size={14} aria-hidden /> <strong>Checkpoint {st.gate}:</strong> {st.gate_title}</p>}
        </section>
      ))}
      <section className="panel stack tight" aria-label="Use this plan">{useIt}</section>
      {b.directions && <details className="panel"><summary>Try another direction instead</summary><div style={{ marginTop: 12 }}><Directions projectId={projectId} b={b} names={names} /></div></details>}
    </>
  );
}

function Coverage({ b }: { b: Build }) {
  const planned = b.status === "proposed";
  const gaps = unreadSummary(planned ? b.coverage.filter((c) => c.state === "unreadable") : b.coverage);
  const readable = b.coverage.filter((c) => c.state !== "unreadable").length;
  const media = mediaFiles(b.coverage);
  const full = b.coverage.filter((c) => c.state === "full").length;
  return (
    <section className="panel stack tight" aria-labelledby="cov-h">
      <h2 id="cov-h" style={{ fontSize: 18 }}>{planned ? "What Co-PM will read" : "What Co-PM read"}</h2>
      <p>{planned ? `${plural(readable, "file")}, every part of each one.` : `${full} of ${plural(readable, "file")} read in full.`}</p>
      {!isBuilding(b) && gaps.map((g) => <Warn key={g}>{g}</Warn>)}
      {media.length > 0 && <details><summary>{plural(media.length, "file")} with no text to read, such as pictures, audio or video. That’s fine.</summary>
        <p className="faint">{media.join(", ")}</p></details>}
      {b.not_picked.length > 0 && <p className="faint">You left out: {b.not_picked.join(", ")}</p>}
    </section>
  );
}

function Status({ projectId, b, names }: { projectId: string; b: Build; names: Names }) {
  const m = useProjectMutations(projectId);
  const building = isBuilding(b);
  const pct = b.reading.total ? Math.round((b.reading.done / b.reading.total) * 100) : 0;
  const stop = <button className="btn danger" disabled={m.cancelBuild.isPending || b.cancel_requested} onClick={() => m.cancelBuild.mutate(b.id)}>
    <Square size={14} aria-hidden /> {building ? "Stop" : "Discard and start over"}</button>;
  const waiting = b.brain.connected === false && !building && b.status !== "proposed";   // nothing can go on until there is a key
  return (
    <>
      {!building && <ConnectClaude projectId={projectId} tried={b.reading.failed.length > 0 || b.status === "interrupted"} />}
      {b.status !== "draft_ready" && b.status !== "directions_ready" && !waiting && <section className="panel stack">
        {building && <div className="stack tight" role="status">
          <p className="row"><Loader2 size={16} className="spin" aria-hidden /> <strong>{buildingText(b)}</strong></p>
          {b.stage === "read" && <div className="bar" aria-hidden><span style={{ width: `${pct}%`, background: "var(--violet)" }} /></div>}
          <p className="muted">You can leave this page. A large set can take several minutes.</p></div>}
        {b.status === "proposed" && <GoAhead projectId={projectId} b={b} question="Build the plan?" button="Build the plan">
          Co-PM will read {b.reading.total ? plural(b.reading.total, "section") : "your plan"} and write a plan. This costs at most about ${llmUsd(b.estimate)}, usually much less.</GoAhead>}
        {b.status === "read_review" && <Unread projectId={projectId} b={b} />}
        {(b.status === "interrupted" || b.status === "budget_stopped") && <GoAhead key={b.status} projectId={projectId} b={b} question="Continue building the plan?" button="Continue">
          {b.error || "The build was interrupted."} What’s already read is kept. The rest costs at most about ${llmUsd(b.estimate)}.</GoAhead>}
        <div className="row">{stop}{b.spent > 0 && <span className="faint mono" style={{ fontSize: 14 }}>${llmUsd(b.spent)} of ${llmUsd(b.llm_cap)} cap spent</span>}</div>
        <ErrorCallout error={m.cancelBuild.error} />
      </section>}
      {b.status === "directions_ready" && <Directions projectId={projectId} b={b} names={names} />}
      {b.status === "draft_ready" && <Proposal key={b.spent} projectId={projectId} b={b} names={names} />}
      <Coverage b={b} />
      {(waiting || b.status === "directions_ready" || b.status === "draft_ready") && <div className="row">{stop}
        <span className="faint mono" style={{ fontSize: 14 }}>${llmUsd(b.spent)} of ${llmUsd(b.llm_cap)} cap spent</span></div>}
    </>
  );
}

export function PlanBuild() {
  const { id = "" } = useParams();
  const build = usePlanBuild(id);
  const docs = useDocuments(id);
  const plan = usePlan(id);
  useBrain(id);
  const names = Object.fromEntries((docs.data ?? []).map((d) => [d.id, d.filename]));
  const locked = plan.data?.plan.status === "locked";
  return (
    <AppShell>
      <PageHead title="Build a plan from what you have" sub="Bring files, research or a plan you already wrote. Co-PM writes the steps, and you change and lock them." />
      <div><Link className="btn ghost sm" to={`/p/${id}/plan`}><ArrowLeft size={15} aria-hidden /> Back to the plan</Link></div>
      {locked ? <Warn>This project’s plan is locked. Change its steps there, or start a new project for a new plan.</Warn>
        : build.isLoading || plan.isLoading ? <Loading /> : build.error ? <ErrorCallout error={build.error} />
          : isOpen(build.data) ? <Status projectId={id} b={build.data!} names={names} /> : <><ConnectClaude projectId={id} /><Setup projectId={id} /></>}
      <p className="row faint" style={{ fontSize: 14, flexWrap: "nowrap", alignItems: "flex-start" }}><ShieldCheck size={15} aria-hidden style={{ flex: "none", marginTop: 2 }} />
        <span>Co-PM only reads and proposes here. It can’t start work, contact other tools or lock the plan.</span></p>
    </AppShell>
  );
}
