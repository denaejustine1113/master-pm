/** What you asked Co-PM to change, shown before and after. Nothing changes until "Yes, change it", and it can be undone. */
import { Link } from "react-router-dom";
import { ArrowRight, Check, Undo2 } from "lucide-react";
import { useProjectMutations } from "../api/hooks";
import type { Proposal } from "../api/types";
import { Chip, ErrorCallout, Warn } from "./ui";

export function ChangeCard({ projectId, turnId, proposal }: { projectId: string; turnId: string; proposal: Proposal }) {
  const m = useProjectMutations(projectId).answerChanges;
  const answer = (a: "yes" | "no" | "undo") => m.mutate({ turn: turnId, answer: a });
  const { status, changes } = proposal;
  const can = changes.filter((c) => !c.blocked);
  return (
    <section className="stack change" aria-label="What will change">
      <h2>{{ waiting: "Got it. Here’s what I’ll change:", changed: "Changed", declined: "Left as it was", undone: "Undone. It’s back the way it was.", blocked: "I can’t change this right now" }[status]}</h2>
      {changes.map((c, i) => (
        <div key={i} className="stack tight"><strong>{c.label}</strong>
          <dl className="before-after"><div><dt>Before</dt><dd>{c.before_text || "Nothing yet"}</dd></div><div className="after"><dt>After</dt><dd>{c.after_text || "Nothing"}</dd></div></dl>
          {c.blocked && <Warn>{c.blocked} {c.page && <Link to={`/p/${projectId}${c.page}`}>Go there <ArrowRight size={14} aria-hidden /></Link>}</Warn>}
          {c.error && <Warn>{c.error}</Warn>}</div>))}
      {proposal.left_out > 0 && <p className="muted">I left out {proposal.left_out === 1 ? "one change" : `${proposal.left_out} changes`} that didn’t match anything in this project.</p>}
      {status === "waiting" && can.length > 0 && <div className="row"><button className="btn primary" disabled={m.isPending} onClick={() => answer("yes")}><Check size={16} aria-hidden /> Yes, change it</button>
        <button className="btn" disabled={m.isPending} onClick={() => answer("no")}>Not quite</button></div>}
      {status === "changed" && <div className="row"><Chip tone="green" icon={Check}>Changed</Chip><button className="btn sm" disabled={m.isPending} onClick={() => answer("undo")}><Undo2 size={15} aria-hidden /> Undo</button></div>}
      {status === "declined" && <p className="muted">Tell me what to do differently.</p>}
      <ErrorCallout error={m.error} />
    </section>
  );
}
