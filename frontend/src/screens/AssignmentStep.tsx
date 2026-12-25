import { useState, type FormEvent } from "react";
import { Link, useParams } from "react-router-dom";
import { ArrowLeft, Check, Copy, FileUp, Loader2, Lock, Pencil, RotateCcw } from "lucide-react";
import { useAssignment, useProjectMutations } from "../api/hooks";
import type { AssignmentView, CheckInRow } from "../api/types";
import { AppShell } from "../components/Shell";
import { Chip, ErrorCallout, Loading, PageHead, StatusChip, Warn } from "../components/ui";
import { YesField } from "../components/YesField";
import { checkCost, lines, POINT, VERDICT, waitingText } from "../lib/assignments";
import { dateUtc, hhmmUtc, llmUsd, plural } from "../lib/format";
import { Advisory } from "./Assignments";

const small = { fontSize: 12.5 };

function CopyButton({ text, label }: { text: string; label: string }) {
  const [state, setState] = useState<"" | "ok" | "no">("");
  const copy = () => Promise.resolve().then(() => navigator.clipboard.writeText(text)).then(() => setState("ok"), () => setState("no"));
  return <><button type="button" className="btn primary" onClick={() => void copy()}><Copy size={15} aria-hidden /> {label}</button>
    <span role="status" className="faint" style={small}>{state === "ok" ? "Copied" : state === "no" ? "Your browser blocked copying. Select the text and copy it yourself." : ""}</span></>;
}

function AssignmentForm({ projectId, v, onDone }: { projectId: string; v: AssignmentView; onDone?: () => void }) {
  const m = useProjectMutations(projectId);
  const f = v.fields;
  const locked = v.assignment === "locked";
  const [platform, setPlatform] = useState(f.platform);
  const [goal, setGoal] = useState(f.goal);
  const [deliver, setDeliver] = useState(f.deliverables.join("\n"));
  const [off, setOff] = useState(f.off_limits.join("\n"));
  const [when, setWhen] = useState(f.done_when);
  const [makes, setMakes] = useState(f.generates);
  const [reason, setReason] = useState("");
  const missing = !goal.trim() || !when.trim() || (locked && !reason.trim());
  function submit(e: FormEvent) {
    e.preventDefault();
    if (missing) return;
    m.saveAssignment.mutateAsync({ key: v.key, platform, goal, deliverables: lines(deliver), off_limits: lines(off), done_when: when, generates: makes, reason })
      .then(() => onDone?.()).catch(() => undefined);
  }
  return (
    <form className="stack" aria-label="Assignment" onSubmit={submit}>
      <label className="field"><span>Which AI is doing this? (optional)</span><input className="input" value={platform} placeholder="ChatGPT" onChange={(e) => setPlatform(e.target.value)} /></label>
      <label className="field"><span>The goal</span><textarea className="textarea" style={{ minHeight: 90 }} value={goal} onChange={(e) => setGoal(e.target.value)} /></label>
      <div className="grid2">
        <label className="field"><span>What it hands back (one per line)</span><textarea className="textarea" value={deliver} onChange={(e) => setDeliver(e.target.value)} /></label>
        <label className="field"><span>Done when</span><textarea className="textarea" value={when} placeholder="How you’ll know it’s finished" onChange={(e) => setWhen(e.target.value)} /></label>
      </div>
      <label className="field"><span>Off limits (one per line)</span><textarea className="textarea" style={{ minHeight: 130 }} value={off} onChange={(e) => setOff(e.target.value)} /></label>
      <label className="row" style={{ alignItems: "flex-start", flexWrap: "nowrap" }}><input type="checkbox" style={{ marginTop: 4 }} checked={makes || v.fixed_generates} disabled={v.fixed_generates} onChange={(e) => setMakes(e.target.checked)} />
        <span>This step makes content, such as images, videos or posts <span className="faint" style={small}>{v.fixed_generates ? "Your plan says so." : "Co-PM holds these back until everything before them is done."}</span></span></label>
      {locked && <label className="field"><span>Why is it changing? (required)</span><input className="input" value={reason} onChange={(e) => setReason(e.target.value)} /></label>}
      <div className="row"><button className="btn primary" disabled={missing || m.saveAssignment.isPending}>{locked ? "Save as a new version" : "Save the assignment"}</button>
        {onDone && <button type="button" className="btn ghost" onClick={onDone}>Cancel</button>}
        {missing && <span className="faint" style={small}>{!goal.trim() || !when.trim() ? "Fill in the goal and “Done when”." : "Say why it’s changing."}</span>}</div>
      <ErrorCallout error={m.saveAssignment.error} />
    </form>
  );
}

function AssignmentPanel({ projectId, v }: { projectId: string; v: AssignmentView }) {
  const m = useProjectMutations(projectId);
  const [editing, setEditing] = useState(false);
  const f = v.fields;
  const showForm = v.assignment === "none" || editing;
  return (
    <section className="panel stack" aria-labelledby="as-h">
      <div className="row between"><h2 id="as-h">The assignment</h2>
        {v.assignment === "locked" && <Chip tone="green" icon={Lock}>locked, version {v.version}</Chip>}{v.assignment === "draft" && <Chip>draft</Chip>}</div>
      {v.step_changed && <Warn>The plan step changed after you locked this assignment. Check that it still says the right thing, then save it with a reason.</Warn>}
      {showForm ? <>
        {v.assignment === "none" && <p className="muted">Filled in from your plan. Change anything that isn’t right. This is free.</p>}
        <AssignmentForm key={v.version} projectId={projectId} v={v} onDone={v.assignment === "none" ? undefined : () => setEditing(false)} /></> : <>
        {v.text ? <>
          <p className="muted">Paste this into {v.platform || "the AI that’s doing this step"}. When it stops, paste its report below.</p>
          <pre className="json assignment" aria-label="Assignment text">{v.text}</pre>
          <div className="row"><CopyButton text={v.text} label="Copy the assignment" /></div>
        </> : <dl className="facts">
          <dt>Goal</dt><dd style={{ whiteSpace: "pre-wrap" }}>{f.goal}</dd>
          {f.deliverables.length > 0 && <><dt>Hands back</dt><dd>{f.deliverables.join("; ")}</dd></>}
          <dt>Done when</dt><dd>{f.done_when}</dd>
          {f.off_limits.length > 0 && <><dt>Off limits</dt><dd><ul>{f.off_limits.map((x) => <li key={x}>{x}</li>)}</ul></dd></>}
        </dl>}
        {v.held && v.assignment === "locked" && <Warn>Held back, because this step makes content and these come first: {waitingText(v.waiting_on)}. You can copy it once they’re done.</Warn>}
        {v.assignment === "draft" && <div className="decision"><p className="q">Is this exactly what the agent should do?</p>
          <YesField label="Type YES to lock it" button="Lock the assignment" icon={<Lock size={16} aria-hidden />}
            onConfirm={(typed) => m.lockAssignment.mutateAsync({ key: v.key, confirmation: typed })} />
          <p className="faint" style={small}>After this, changing it needs a reason. Reports are checked against it word for word.</p>
          <ErrorCallout error={m.lockAssignment.error} /></div>}
        <div><button className="btn sm" onClick={() => setEditing(true)}><Pencil size={14} aria-hidden /> Change it</button></div>
      </>}
      {v.changes.length > 0 && <details><summary>Earlier versions ({v.changes.length})</summary>
        <ul>{v.changes.map((c) => <li key={c.version}>Version {c.version}, changed {dateUtc(c.at)}: {c.reason}<br /><span className="faint" style={small}>Goal was: {String(c.before.goal)}</span></li>)}</ul></details>}
    </section>
  );
}

function CheckIn({ projectId, v, c, open }: { projectId: string; v: AssignmentView; c: CheckInRow; open: boolean }) {
  const m = useProjectMutations(projectId);
  const r = c.result;
  const stale = c.assignment_version !== v.version;
  const cost = checkCost(v.check_cost, c.text.length);
  return (
    <details className="panel" open={open}>
      <summary><Chip tone={VERDICT[c.verdict].tone}>{VERDICT[c.verdict].label}</Chip> <span>{dateUtc(c.created_at)}, {hhmmUtc(c.created_at)}</span>
        {c.filename && <span className="faint"> · {c.filename}</span>}{stale && <span className="faint"> · for version {c.assignment_version}</span>}</summary>
      <div className="stack" style={{ marginTop: 12 }}>
        {c.error && <Warn>This report isn’t checked yet. {c.error}</Warn>}
        {r && <>
          <p style={{ fontSize: 16 }}>{r.summary}</p>
          {r.adjusted && <Warn>{r.adjusted}</Warn>}
          <div className="callout"><div className="title">Your next move</div><p>{r.next_move}</p></div>
          {r.points.length > 0 && <ul className="pieces">{r.points.map((p, i) => (
            <li key={i} className="piece build-step stack tight"><span className="row"><Chip tone={POINT[p.kind].tone}>{POINT[p.kind].label}</Chip><span>{p.note}</span></span>
              {p.quote ? <blockquote className="quote">“{p.quote}”</blockquote> : <span className="faint" style={small}>No quote from the report backs this.</span>}</li>))}</ul>}
          {r.questions.length > 0 && <div><strong>Only you can answer</strong><ul>{r.questions.map((q) => <li key={q}>{q}</li>)}</ul></div>}
          {r.message && <div className="stack tight"><strong>Send this to {v.platform || "the agent"}</strong>
            <pre className="json assignment" aria-label="Message to the agent">{r.message}</pre><div className="row"><CopyButton text={r.message} label="Copy the message" /></div></div>}
        </>}
        <details><summary>The report</summary><pre className="json assignment">{c.text}</pre></details>
        {!stale && <div className="row"><button className={`btn${r ? " sm" : " primary"}`} disabled={m.checkReport.isPending || !v.brain_enabled} onClick={() => m.checkReport.mutate({ key: v.key, cid: c.id })}>
          {m.checkReport.isPending ? <Loader2 size={15} className="spin" aria-hidden /> : r ? <RotateCcw size={14} aria-hidden /> : <Check size={15} aria-hidden />} {m.checkReport.isPending ? "Checking" : r ? "Check it again" : "Check this report"}</button>
          <span className="faint" style={small}>{v.brain_enabled ? `Costs at most about USD ${llmUsd(cost)}.` : <>Checking uses the Brain. <Link to={`/p/${projectId}/brain`}>Turn it on</Link> first.</>}
            {c.cost > 0 && ` USD ${llmUsd(c.cost)} spent on this report.`}</span></div>}
        <ErrorCallout error={m.checkReport.error} />
      </div>
    </details>
  );
}

function NewReport({ projectId, v }: { projectId: string; v: AssignmentView }) {
  const m = useProjectMutations(projectId);
  const [text, setText] = useState("");
  const [filename, setFilename] = useState("");
  const tooLong = text.trim().length > v.max_report;
  const cost = checkCost(v.check_cost, text.length);
  const busy = m.addReport.isPending || m.checkReport.isPending;
  async function send(check: boolean) {
    try {
      const saved = await m.addReport.mutateAsync({ key: v.key, text, filename });
      setText(""); setFilename("");
      if (check) await m.checkReport.mutateAsync({ key: v.key, cid: saved.history[0].id });
    } catch { /* shown below; a saved report stays in the list */ }
  }
  async function pick(file?: File) {
    if (!file) return;
    await m.readReport.mutateAsync(file).then((r) => { setText(r.text); setFilename(r.filename); }).catch(() => undefined);
  }
  return (
    <section className="panel stack" aria-labelledby="rep-h">
      <h2 id="rep-h">Check in</h2>
      <label className="field"><span>What did {v.platform || "the agent"} report?</span>
        <textarea className="textarea" style={{ minHeight: 150 }} value={text} disabled={busy} placeholder="Paste its whole reply here" onChange={(e) => setText(e.target.value)} /></label>
      {tooLong && <Warn>That’s {text.trim().length.toLocaleString("en-US")} characters, and one check-in takes {v.max_report.toLocaleString("en-US")}. Ask the agent for the short report format in its assignment.</Warn>}
      <div className="row">
        <button className="btn primary" disabled={!text.trim() || tooLong || busy || !v.brain_enabled} onClick={() => void send(true)}>
          {busy ? <Loader2 size={15} className="spin" aria-hidden /> : <Check size={15} aria-hidden />} {m.checkReport.isPending ? "Checking" : "Check it against the assignment"}</button>
        <button className="btn" disabled={!text.trim() || tooLong || busy} onClick={() => void send(false)}>Save without checking</button>
        <label className={`btn${busy || m.readReport.isPending ? " disabled" : ""}`}><FileUp size={15} aria-hidden /> Use a file
          <input type="file" className="sr-only" accept=".md,.txt,.pdf,.docx,.html,.json,.csv" onChange={(e) => { void pick(e.target.files?.[0]); e.target.value = ""; }} /></label>
      </div>
      <p className="faint" style={small}>{v.brain_enabled ? `A check costs at most about USD ${llmUsd(cost)}. USD ${llmUsd(v.llm_remaining)} is left in the Brain budget.`
        : <>Checking uses the Brain. <Link to={`/p/${projectId}/brain`}>Turn it on</Link> with a budget first. Saving is free.</>} Claude sees only this text, not the work itself.</p>
      <ErrorCallout error={m.readReport.error ?? m.addReport.error ?? m.checkReport.error} />
    </section>
  );
}

function Finish({ projectId, v }: { projectId: string; v: AssignmentView }) {
  const m = useProjectMutations(projectId);
  const [sure, setSure] = useState(false);
  const done = v.status === "done";
  const doubt = !done && v.assignment === "locked" && v.last_verdict !== "on_track";
  const set = (status: "todo" | "done") => m.progress.mutateAsync({ key: v.key, status }).then(() => setSure(false)).catch(() => undefined);
  return (
    <section className="panel stack tight" aria-labelledby="fin-h">
      <h2 id="fin-h">{done ? "This step is done" : "Finished?"}</h2>
      {done ? <div><button className="btn sm" disabled={m.progress.isPending} onClick={() => void set("todo")}><RotateCcw size={14} aria-hidden /> Reopen it</button></div>
        : sure ? <><p>{v.last_verdict === "drifting" ? "The last check says the agent is drifting." : "No check says this step is on track."} Mark it done anyway?</p>
          <div className="row"><button className="btn primary" disabled={m.progress.isPending} onClick={() => void set("done")}>Yes, mark it done</button><button className="btn ghost" onClick={() => setSure(false)}>Not yet</button></div></>
          : <><p className="muted">Look at the work yourself first.</p>
            <div><button className="btn" disabled={m.progress.isPending} onClick={() => (doubt ? setSure(true) : void set("done"))}><Check size={15} aria-hidden /> Mark this step done</button></div></>}
      <ErrorCallout error={m.progress.error} />
    </section>
  );
}

export function AssignmentStep() {
  const { id = "", key = "" } = useParams();
  const q = useAssignment(id, key);
  const v = q.data;
  const [give, setGive] = useState(false);
  const mine = !!v && v.assignment === "none" && v.owner !== "tool" && !give;
  return (
    <AppShell>
      <PageHead eyebrow={`Assignments · ${key}`} title={v?.title ?? "Step"} right={v && <StatusChip domain="step" value={v.status} />} />
      <div><Link className="btn ghost sm" to={`/p/${id}/assignments`}><ArrowLeft size={15} aria-hidden /> All steps</Link></div>
      {q.isLoading ? <Loading /> : !v ? <ErrorCallout error={q.error} /> : v.plan !== "locked"
        ? <Warn>Lock the plan first. <Link to={`/p/${id}/plan`}>Open the plan</Link>.</Warn> : <>
          {v.description && <p className="muted" style={{ whiteSpace: "pre-wrap" }}>{v.description}</p>}
          {v.status !== "done" && v.waiting_on.length > 0 && !(v.held && v.assignment === "locked") && <Warn>{plural(v.waiting_on.length, "earlier step")} still open: {waitingText(v.waiting_on)}.</Warn>}
          {mine ? v.status !== "done" && <section className="panel stack tight"><h2>This step is {v.owner === "me" ? "yours" : "for Co-PM and you"}</h2>
            <p className="muted">You don’t need an assignment unless an outside AI is doing it.</p>
            <div><button className="btn sm" onClick={() => setGive(true)}>Give it to an outside AI</button></div></section>
            : (v.status !== "done" || v.assignment !== "none") && <AssignmentPanel projectId={id} v={v} />}
          {v.assignment === "locked" && v.status !== "done" && <NewReport projectId={id} v={v} />}
          {v.history.length > 0 && <section className="stack" aria-label="Check-ins">{v.history.map((c, i) => <CheckIn key={c.id} projectId={id} v={v} c={c} open={i === 0} />)}</section>}
          <Finish projectId={id} v={v} />
        </>}
      <Advisory />
    </AppShell>
  );
}
