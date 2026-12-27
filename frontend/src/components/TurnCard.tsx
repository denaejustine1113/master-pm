import { useState } from "react";
import { Link } from "react-router-dom";
import { AlertTriangle, ArrowRight, ChevronRight, CircleDollarSign, Clock, Lock, Send } from "lucide-react";
import { api, P } from "../api/client";
import { useProjectMutations } from "../api/hooks";
import type { Turn, TurnDecision } from "../api/types";
import { hhmmUtc } from "../lib/format";
import { BrainErrorNotice, BrainReply, WhyToggle } from "./Brain";
import { Chip, ErrorCallout, RuleList, StatusChip } from "./ui";
import { YesField } from "./YesField";

export function DecisionBlock({ projectId, decision, page, onChoice }: { projectId: string; decision: TurnDecision; page?: string; onChoice?: (option: string) => void }) {
  const m = useProjectMutations(projectId);
  const [text, setText] = useState("");
  const [err, setErr] = useState<unknown>(null);
  const run = async (p: Promise<unknown>) => { setErr(null); try { await p; } catch (e) { setErr(e); throw e; } };
  return (
    <div className="decision" role="group" aria-label="The one decision">
      <div className="row"><span className="sec-num">4</span><span className="label">The one decision</span><Chip tone="blue" mono>{decision.kind}</Chip></div>
      <p className="q">{decision.question}</p>
      {decision.kind === "open" && page && <div><Link className="btn primary" to={`/p/${projectId}${page}`}>Go to it <ArrowRight size={15} aria-hidden /></Link></div>}
      {decision.kind === "choice" && (
        <div className="row">{decision.options.map((o, i) => (
          <button key={o} className={`btn${i === 0 ? " primary" : ""}`} onClick={() => onChoice ? onChoice(o) : void run(m.turn.mutateAsync(o))}>{o}</button>
        ))}</div>
      )}
      {decision.kind === "input" && (
        <form className="row" onSubmit={(e) => { e.preventDefault(); if (text.trim()) void run(m.turn.mutateAsync(text)).then(() => setText("")); }}>
          <label className="sr-only" htmlFor="decision-input">Your answer</label>
          <input id="decision-input" className="input" style={{ flex: 1, minWidth: 220 }} value={text} onChange={(e) => setText(e.target.value)} />
          <button className="btn primary" disabled={!text.trim()}><Send size={15} aria-hidden /> Send</button>
        </form>
      )}
      {decision.kind === "approve_action" && (
        <YesField onConfirm={(typed) => run(m.approveAction.mutateAsync({ aid: decision.ref, confirmation: typed }))}
          extra={<Link className="btn" to={`/p/${projectId}/approvals?card=${decision.ref}`}><ArrowRight size={15} aria-hidden /> Open card</Link>} />
      )}
      {decision.kind === "approval_gate" && (
        <YesField button={`Pass ${decision.ref}`} label="Type YES"
          onConfirm={(typed) => run(m.approveGate.mutateAsync({ key: decision.ref, confirmation: typed }))}
          extra={<Link to={`/p/${projectId}/gates#${decision.ref}`}>Open {decision.ref} checklist</Link>} />
      )}
      {decision.kind === "approve_job" && (
        <YesField button="Confirm" label="Type YES to confirm this job step (exact, case-sensitive)"
          onConfirm={(typed) => run(api(P(projectId, `/jobs/${decision.ref}/${decision.question.includes("remaining items") ? "approve-full" : decision.question.includes("resume") ? "resume" : "start"}`),
            { body: { confirmation: typed } }))}
          extra={<Link className="btn" to={`/p/${projectId}/jobs?job=${decision.ref}`}><ArrowRight size={15} aria-hidden /> Open job</Link>} />
      )}
      <ErrorCallout error={err} />
    </div>
  );
}

/** stale: the project has moved on since this turn, so its decision is no longer offered.
 *  preview: reply, section 2 and the checks only, with no decision controls (used on the Brain page). */
export function TurnCard({ projectId, turn, index, preview, stale }: { projectId: string; turn: Turn; index?: number; preview?: boolean; stale?: boolean }) {
  const c = turn.checks;
  return (
    <article className="turn" aria-label={`Turn ${index ?? ""}`}>
      {turn.reply && <BrainReply reply={turn.reply} />}
      {turn.brain_error && <BrainErrorNotice message={turn.brain_error} />}
      {!preview && <section>
        <div className="sec-label"><span className="sec-num">1</span>Milestone & state</div>
        <h2 style={{ fontSize: 18 }}>{turn.state.milestone}</h2>
        <p className="muted" style={{ marginTop: 4 }}>{turn.state.summary}</p>
        <div className="row" style={{ marginTop: 8 }}>
          {turn.state.locked.map((x) => <Chip key={x} tone="green" icon={Lock}>{x}</Chip>)}
          {turn.state.pending.map((x) => <Chip key={x} tone="amber" icon={Clock}>{x}</Chip>)}
        </div>
      </section>}
      <section>
        <div className="sec-label"><span className="sec-num">2</span>Action / deliverable</div>
        <div className="row"><h2 style={{ fontSize: 17 }}>{turn.action.title}</h2>
          {turn.action.step_key && <span className="mono faint">{turn.action.step_key}</span>}
          {turn.action.deliverable && <Chip tone="grey">deliverable · {turn.action.deliverable}</Chip>}</div>
        {turn.action.body && <p className="muted" style={{ marginTop: 6 }}>{turn.action.body}</p>}
        {(turn.action.reasoning || turn.brain_context) && <WhyToggle reasoning={turn.action.reasoning ?? ""} context={turn.brain_context as any} />}
      </section>
      <section>
        <div className="sec-label"><span className="sec-num">3</span>Cost · risk · rules · effort</div>
        <div className="stack tight">
          <div className="row" style={{ alignItems: "flex-start", flexWrap: "nowrap" }}><CircleDollarSign size={16} aria-hidden style={{ marginTop: 3, flex: "none" }} /><span className="mono" style={{ fontSize: 12.5 }}>{c.cost}</span></div>
          {c.risks.map((r, i) => <div key={i} className="row" style={{ color: "var(--amber)", flexWrap: "nowrap", alignItems: "flex-start" }}><AlertTriangle size={16} aria-hidden style={{ marginTop: 3, flex: "none" }} /><span>{r}</span></div>)}
          {c.rules.length > 0 && <RuleList rules={c.rules} onlyFailing />}
          {c.effort.mode === "ultracode_single_task" ? <UltracodeChecks effort={c.effort} /> :
            <div className="row"><StatusChip domain="effort" value={c.effort.mode} mono /><span className="faint" style={{ fontSize: 12 }}>{c.effort.note}</span></div>}
        </div>
      </section>
      {preview
        ? <p className="faint" style={{ fontSize: 12.5 }}>Sections 1 and 4 (state, the one decision) render exactly as on the <Link to={`/p/${projectId}/copm`}>Co-PM board</Link>.</p>
        : stale ? <div className="callout amber"><div className="title">The project has moved on since this answer. “Do this next” is up to date.</div></div>
          : <DecisionBlock projectId={projectId} decision={turn.next_decision} page={turn.next_move?.page} />}
    </article>
  );
}

/** Effort checks when the next step is a wide text job: single-task ultracode, confirmed explicitly, slice-tested first. */
export function UltracodeChecks({ effort }: { effort: Turn["checks"]["effort"] }) {
  return (
    <div className="ultra stack tight" aria-label="Effort: ultracode single task">
      <div className="label">Checks · effort · ultracode</div>
      <div className="row"><StatusChip domain="effort" value={effort.mode} mono />
        {effort.requires_confirmation && <Chip tone="magenta" icon={AlertTriangle}>needs confirmation</Chip>}
        {effort.slice_test_first && <Chip tone="amber" icon={Clock}>slice test first</Chip>}</div>
      {effort.keyword && <p className="mono" style={{ fontSize: 12 }}>{effort.keyword}</p>}
      {(effort.recommendations ?? []).length > 0 && <ul style={{ margin: 0, paddingLeft: 18 }}>{effort.recommendations!.map((r) => <li key={r}>{r}</li>)}</ul>}
      <p className="faint" style={{ fontSize: 12 }}>{effort.note} Text-only, single task. Never session-wide, never paid connectors. The slice test starts only after you type YES on the job.</p>
    </div>
  );
}

export function CollapsedTurn({ turn, n, onOpen }: { turn: Turn; n: number; onOpen: () => void }) {
  return (
    <button className="turn-collapsed" onClick={onOpen} aria-expanded="false">
      <ChevronRight size={15} aria-hidden /><span className="mono">Turn {n}</span> · <span>{turn.state.milestone}</span> ·
      <span style={{ flex: 1, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{turn.user_message ? `“${turn.user_message}” · ` : ""}{turn.state.summary}</span>
      <span className="faint">{hhmmUtc(turn.at)}</span>
    </button>
  );
}
