import { useState } from "react";
import { Link } from "react-router-dom";
import { AlertTriangle, ArrowRight, ChevronRight, CircleDollarSign, Clock, Lock, Send } from "lucide-react";
import { api, P } from "../api/client";
import { useProjectMutations } from "../api/hooks";
import type { Turn, TurnDecision } from "../api/types";
import { clock } from "../lib/format";
import { ChangeCard } from "./ChangeCard";
import { BrainErrorNotice, BrainReply, WhyToggle } from "./Brain";
import { Chip, Details, ErrorCallout, Label, RuleList, StatusChip } from "./ui";
import { YesField } from "./YesField";

export function DecisionBlock({ projectId, decision, page, onChoice }: { projectId: string; decision: TurnDecision; page?: string; onChoice?: (option: string) => void }) {
  const m = useProjectMutations(projectId);
  const [text, setText] = useState("");
  const [err, setErr] = useState<unknown>(null);
  const run = async (p: Promise<unknown>) => { setErr(null); try { await p; } catch (e) { setErr(e); throw e; } };
  return (
    <div className="decision" role="group" aria-label="The one decision">
      <p className="q">{decision.question}</p>
      {decision.kind === "open" && page && <div><Link className="btn primary" to={`/p/${projectId}${page}`}>Go to it <ArrowRight size={15} aria-hidden /></Link></div>}
      {decision.kind === "choice" && (
        <div className="row">{decision.options.map((o, i) => i === 0 && page ? <Link key={o} className="btn primary" to={`/p/${projectId}${page}`}>{o}</Link> : (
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
          extra={<Link className="btn" to={`/p/${projectId}/approvals?card=${decision.ref}`}><ArrowRight size={15} aria-hidden /> See it in full</Link>} />
      )}
      {decision.kind === "approval_gate" && (
        <YesField button="Pass this checkpoint" label="Type YES to pass it"
          onConfirm={(typed) => run(m.approveGate.mutateAsync({ key: decision.ref, confirmation: typed }))}
          extra={<Link to={`/p/${projectId}/gates#${decision.ref}`}>Open its checklist</Link>} />
      )}
      {decision.kind === "approve_job" && (
        <YesField button="Confirm" label="Type YES to confirm this job step"
          onConfirm={(typed) => run(api(P(projectId, `/jobs/${decision.ref}/${/remaining items\b[^“”]*$/.test(decision.question) ? "approve-full" : decision.question.endsWith("Type YES to resume it.") ? "resume" : "start"}`),
            { body: { confirmation: typed } }))}
          extra={<Link className="btn" to={`/p/${projectId}/jobs?job=${decision.ref}`}><ArrowRight size={15} aria-hidden /> Open job</Link>} />
      )}
      <ErrorCallout error={err} />
    </div>
  );
}

/** One exchange in the chat: what you said, what Co-PM answered, and the one decision if there is one.
 *  stale: the project has moved on since, so its decision is no longer offered.
 *  covered: "Do this next" is on the same page, so a decision that only opens that page isn't repeated.
 *  preview: the answer only, with no decision controls (used on the Claude page). */
export function TurnCard({ projectId, turn, preview, stale, covered }: { projectId: string; turn: Turn; preview?: boolean; stale?: boolean; covered?: boolean }) {
  const c = turn.checks;
  const kind = turn.next_decision.kind;
  const repeats = covered && !!turn.next_move?.page && (kind === "open" || kind === "choice");
  return (
    <article className="stack" aria-label="Answer from Co-PM">
      {turn.user_message && !preview && <p className="bubble">{turn.user_message}</p>}
      <div className="turn stack">
        {turn.reply && <BrainReply reply={turn.reply} />}
        {!turn.reply && /money|budget|spen[dt]|cost/i.test(turn.user_message ?? "") && <p>{c.cost}</p>}
        {!turn.reply && /where are we|progress|status/i.test(turn.user_message ?? "") && <p>{turn.state.milestone}. {turn.state.summary}</p>}
        {turn.brain_error && <BrainErrorNotice message={turn.brain_error} />}
        {turn.proposal && !preview && <ChangeCard projectId={projectId} turnId={turn.turn_id} proposal={turn.proposal} />}
        {!turn.proposal && <div>
          <h2>{turn.action.title}</h2>
          {turn.action.body && <p className="muted" style={{ marginTop: 6 }}>{turn.action.body}</p>}
          {(turn.action.reasoning || turn.brain_context) && <WhyToggle reasoning={turn.action.reasoning ?? ""} context={turn.brain_context as any} />}
        </div>}
        {!preview && !turn.proposal && (stale ? <p className="faint">The project has moved on since this answer. “Do this next” is up to date.</p>
          : !repeats && <DecisionBlock projectId={projectId} decision={turn.next_decision} page={turn.next_move?.page} />)}
        <Details>
          <div className="stack tight"><Label>Where the project stood</Label><strong>{turn.state.milestone}</strong><p className="muted">{turn.state.summary}</p>
            <div className="row">{turn.state.locked.map((x) => <Chip key={x} tone="green" icon={Lock}>{x}</Chip>)}
              {turn.state.pending.map((x) => <Chip key={x} tone="amber" icon={Clock}>{x}</Chip>)}</div></div>
          {(turn.action.step_key || turn.action.deliverable) && <p className="muted">{turn.action.step_key && `Step ${turn.action.step_key}. `}{turn.action.deliverable && `Hands over: ${turn.action.deliverable}`}</p>}
          <div className="row" style={{ alignItems: "flex-start", flexWrap: "nowrap" }}><CircleDollarSign size={18} aria-hidden style={{ marginTop: 3, flex: "none" }} /><span>{c.cost}</span></div>
          {c.risks.map((r, i) => <div key={i} className="row" style={{ color: "var(--amber)", flexWrap: "nowrap", alignItems: "flex-start" }}><AlertTriangle size={18} aria-hidden style={{ marginTop: 3, flex: "none" }} /><span>{r}</span></div>)}
          {c.rules.length > 0 && <RuleList rules={c.rules} onlyFailing />}
          {c.effort.mode === "ultracode_single_task" ? <UltracodeChecks effort={c.effort} /> :
            <div className="row"><StatusChip domain="effort" value={c.effort.mode} /><span className="faint">{c.effort.note}</span></div>}
          <span className="faint">{clock(turn.at)}</span>
        </Details>
      </div>
    </article>
  );
}

/** When the next step is a very large reading job: confirmed explicitly, a small test first. */
export function UltracodeChecks({ effort }: { effort: Turn["checks"]["effort"] }) {
  return (
    <div className="ultra stack tight" aria-label="Big reading job">
      <div className="row"><StatusChip domain="effort" value={effort.mode} />
        {effort.requires_confirmation && <Chip tone="magenta" icon={AlertTriangle}>needs your YES</Chip>}
        {effort.slice_test_first && <Chip tone="amber" icon={Clock}>small test first</Chip>}</div>
      {effort.keyword && <p>{effort.keyword}</p>}
      {(effort.recommendations ?? []).length > 0 && <ul style={{ margin: 0, paddingLeft: 18 }}>{effort.recommendations!.map((r) => <li key={r}>{r}</li>)}</ul>}
      <p className="faint">{effort.note} It only reads and writes text, for this one task, and never uses paid tools. The test starts only after you type YES on the job.</p>
    </div>
  );
}

export function CollapsedTurn({ turn, onOpen }: { turn: Turn; onOpen: () => void }) {
  return (
    <button className="turn-collapsed" onClick={onOpen} aria-expanded="false">
      <ChevronRight size={17} aria-hidden />
      <span style={{ flex: 1, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{turn.user_message ? `You: “${turn.user_message}”` : turn.action.title}</span>
      <span className="faint">{clock(turn.at)}</span>
    </button>
  );
}
