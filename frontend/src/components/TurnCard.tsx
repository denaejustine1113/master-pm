import { useState } from "react";
import { Link } from "react-router-dom";
import { AlertTriangle, ArrowRight, ChevronRight, CircleDollarSign, Clock, Lock, Send } from "lucide-react";
import { api, P } from "../api/client";
import { useProjectMutations } from "../api/hooks";
import type { Turn, TurnDecision } from "../api/types";
import { hhmmUtc } from "../lib/format";
import { Chip, ErrorCallout, RuleList, StatusChip } from "./ui";
import { YesField } from "./YesField";

export function DecisionBlock({ projectId, decision, onChoice }: { projectId: string; decision: TurnDecision; onChoice?: (option: string) => void }) {
  const m = useProjectMutations(projectId);
  const [text, setText] = useState("");
  const [err, setErr] = useState<unknown>(null);
  const run = async (p: Promise<unknown>) => { setErr(null); try { await p; } catch (e) { setErr(e); throw e; } };
  return (
    <div className="decision" role="group" aria-label="The one decision">
      <div className="row"><span className="sec-num">4</span><span className="label">The one decision</span><Chip tone="blue" mono>{decision.kind}</Chip></div>
      <p className="q">{decision.question}</p>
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
        <YesField button="Pass gate" label={`Type YES to pass ${decision.ref} (exact, case-sensitive)`}
          onConfirm={(typed) => run(m.approveGate.mutateAsync({ key: decision.ref, confirmation: typed }))}
          extra={<Link className="btn" to={`/p/${projectId}/gates#${decision.ref}`}><ArrowRight size={15} aria-hidden /> Open gate</Link>} />
      )}
      {decision.kind === "approve_job" && (
        <YesField button="Confirm" label="Type YES to confirm this job step (exact, case-sensitive)"
          onConfirm={(typed) => run(api(P(projectId, `/jobs/${decision.ref}/${decision.question.includes("remaining items") ? "approve-full" : decision.question.includes("resume") ? "resume" : "start"}`),
            { body: { confirmation: typed } }))} />
      )}
      <ErrorCallout error={err} />
    </div>
  );
}

export function TurnCard({ projectId, turn, index }: { projectId: string; turn: Turn; index?: number }) {
  const c = turn.checks;
  return (
    <article className="turn" aria-label={`Turn ${index ?? ""}`}>
      {turn.reply && <div className="reply" style={{ marginBottom: 16 }}><div className="label" style={{ marginBottom: 4 }}>Co-PM</div>{turn.reply}</div>}
      <section>
        <div className="sec-label"><span className="sec-num">1</span>Milestone & state</div>
        <h2 style={{ fontSize: 18 }}>{turn.state.milestone}</h2>
        <p className="muted" style={{ marginTop: 4 }}>{turn.state.summary}</p>
        <div className="row" style={{ marginTop: 8 }}>
          {turn.state.locked.map((x) => <Chip key={x} tone="green" icon={Lock}>{x}</Chip>)}
          {turn.state.pending.map((x) => <Chip key={x} tone="amber" icon={Clock}>{x}</Chip>)}
        </div>
      </section>
      <section>
        <div className="sec-label"><span className="sec-num">2</span>Action / deliverable</div>
        <div className="row"><h2 style={{ fontSize: 17 }}>{turn.action.title}</h2>
          {turn.action.step_key && <span className="mono faint">{turn.action.step_key}</span>}
          {turn.action.deliverable && <Chip tone="grey">deliverable · {turn.action.deliverable}</Chip>}</div>
        {turn.action.body && <p className="muted" style={{ marginTop: 6 }}>{turn.action.body}</p>}
        {turn.action.reasoning && (
          <details style={{ marginTop: 8 }}><summary className="muted" style={{ cursor: "pointer" }}>Why</summary><p style={{ marginTop: 6 }}>{turn.action.reasoning}</p></details>
        )}
      </section>
      <section>
        <div className="sec-label"><span className="sec-num">3</span>Cost · risk · rules · effort</div>
        <div className="stack tight">
          <div className="row" style={{ alignItems: "flex-start", flexWrap: "nowrap" }}><CircleDollarSign size={16} aria-hidden style={{ marginTop: 3, flex: "none" }} /><span className="mono" style={{ fontSize: 12.5 }}>{c.cost}</span></div>
          {c.risks.map((r, i) => <div key={i} className="row" style={{ color: "var(--amber)", flexWrap: "nowrap", alignItems: "flex-start" }}><AlertTriangle size={16} aria-hidden style={{ marginTop: 3, flex: "none" }} /><span>{r}</span></div>)}
          {c.rules.length > 0 && <RuleList rules={c.rules} onlyFailing />}
          <div className="row"><StatusChip domain="effort" value={c.effort.mode} mono />{c.effort.requires_confirmation && <Chip tone="magenta">needs confirmation</Chip>}<span className="faint" style={{ fontSize: 12 }}>{c.effort.note}</span></div>
          {turn.brain_error && <p className="faint" style={{ fontSize: 12 }}>Brain: {turn.brain_error}</p>}
        </div>
      </section>
      <DecisionBlock projectId={projectId} decision={turn.next_decision} />
    </article>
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
