import { Link } from "react-router-dom";
import { ArrowRight } from "lucide-react";
import type { NextMove, Overview } from "../api/types";
import type { Tone } from "../lib/status";
import { Chip } from "./ui";

const KIND: Record<NextMove["kind"], { label: string; tone: Tone }> = {
  drift: { label: "drifting", tone: "red" }, late: { label: "late", tone: "amber" }, decision: { label: "waiting on you", tone: "blue" },
  step: { label: "next step", tone: "neutral" }, done: { label: "done", tone: "green" },
};

/** Same thing to do? The reason can be reworded, and an old turn may have no move saved. */
export const sameMove = (a?: NextMove | null, b?: NextMove | null) => !!a && !!b && a.kind === b.kind && a.page === b.page && a.title === b.title;

/** Nothing to manage yet, so the Cockpit asks for documents. A plan can exist without a kickoff: the plan builder makes one. */
export const notStarted = (o: Pick<Overview, "plan" | "project" | "findings">) =>
  !o.plan.exists && !(o.project as { settings?: { kickoff?: unknown } }).settings?.kickoff && !o.findings.total;

/** The one next move, live from the server. The Cockpit, the chat and the Assignments page all show this. */
export function NextMovePanel({ projectId, v }: { projectId: string; v: { next_move: NextMove; also: NextMove[]; also_more: number } }) {
  const m = v.next_move;
  return (
    <section className={`panel stack tight next-move ${m.kind}`} aria-labelledby="next-h">
      <div className="row between"><h2 id="next-h">Do this next</h2><Chip tone={KIND[m.kind].tone}>{KIND[m.kind].label}</Chip></div>
      <p className="next-title">{m.title}</p>
      {m.why && <p className="muted">{m.why}</p>}
      <div><Link className="btn primary" to={`/p/${projectId}${m.page}`}>Go to it <ArrowRight size={15} aria-hidden /></Link></div>
      {v.also.length > 0 && <details><summary>Also waiting ({v.also.length + v.also_more})</summary>
        <ul className="pieces">{v.also.map((x) => <li key={x.page} className="piece row" style={{ padding: "8px 0" }}><Chip tone={KIND[x.kind].tone}>{KIND[x.kind].label}</Chip>
          <Link className="piece-name" to={`/p/${projectId}${x.page}`}>{x.title}</Link></li>)}</ul>
        {v.also_more > 0 && <p className="faint">And {v.also_more} more.</p>}</details>}
    </section>
  );
}
