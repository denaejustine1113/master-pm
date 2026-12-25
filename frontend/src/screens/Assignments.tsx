import { Link, useParams } from "react-router-dom";
import { ArrowRight, ShieldCheck } from "lucide-react";
import { useAssignments } from "../api/hooks";
import type { AssignmentRow } from "../api/types";
import { AppShell } from "../components/Shell";
import { Chip, Empty, ErrorCallout, Loading, PageHead, StatusChip, Warn } from "../components/ui";
import { stepNeeds, VERDICT } from "../lib/assignments";

export function Advisory() {
  return <p className="row faint" style={{ fontSize: 12.5, flexWrap: "nowrap", alignItems: "flex-start" }}><ShieldCheck size={15} aria-hidden style={{ flex: "none", marginTop: 2 }} />
    <span>Co-PM never contacts your agents. You paste the assignment out and the report back in, and only you mark a step done.</span></p>;
}

function Row({ projectId, r, next }: { projectId: string; r: AssignmentRow; next: boolean }) {
  return (
    <li className="piece"><Link className="piece-head step-link" to={`/p/${projectId}/assignments/${r.key}`} aria-current={next ? "step" : undefined}>
      <span className="mono faint" style={{ minWidth: 52 }}>{r.key}</span>
      <span className="piece-name stack tight" style={{ gap: 2 }}><strong style={{ fontWeight: next ? 600 : 500 }}>{r.title}</strong>
        <span className="faint" style={{ fontSize: 12.5 }}>{stepNeeds(r)}</span></span>
      {next && <Chip tone="blue">next</Chip>}
      {r.platform && <Chip>{r.platform}</Chip>}
      {r.last_verdict && r.status !== "done" && <Chip tone={VERDICT[r.last_verdict].tone}>{VERDICT[r.last_verdict].label}</Chip>}
      <StatusChip domain="step" value={r.status} />
    </Link></li>
  );
}

export function Assignments() {
  const { id = "" } = useParams();
  const q = useAssignments(id);
  const v = q.data;
  const open = (v?.steps ?? []).filter((s) => s.status !== "done");
  const done = (v?.steps ?? []).filter((s) => s.status === "done");
  const drifting = open.filter((s) => s.last_verdict === "drifting");
  const next = v?.next;
  return (
    <AppShell>
      <PageHead eyebrow="Assignments" title="Keep every agent on its step" sub="Give each outside AI one step of your locked plan, then check what it reports against it." />
      {q.isLoading ? <Loading /> : !v ? <ErrorCallout error={q.error} /> : v.plan !== "locked" ? (
        <Empty title={v.plan === "none" ? "You don’t have a plan yet" : "Your plan isn’t locked yet"}>
          <p>{v.plan === "none" ? "Make a plan first. Assignments come from its steps." : "Lock it when it says what you want. Assignments hold agents to a plan that can’t shift under them."}</p>
          <Link className="btn primary" to={`/p/${id}/plan`}>Open the plan</Link></Empty>
      ) : <>
        {drifting.length > 0 && <Warn>Drifting: {drifting.map((s, i) => <span key={s.key}>{i > 0 && ", "}<Link to={`/p/${id}/assignments/${s.key}`}>{s.key} {s.title}</Link></span>)}</Warn>}
        <section className="panel stack tight" aria-labelledby="next-h">
          <h2 id="next-h">{next ? "Do this next" : "Every step is done"}</h2>
          {next && <><p style={{ fontSize: 16 }}><span className="mono faint">{next.key}</span> {next.title}</p>
            <div>{next.kind === "gate"
              ? <Link className="btn primary" to={`/p/${id}/gates#${next.key}`}>Open this checkpoint <ArrowRight size={15} aria-hidden /></Link>
              : <Link className="btn primary" to={`/p/${id}/assignments/${next.key}`}>Open this step <ArrowRight size={15} aria-hidden /></Link>}</div></>}
        </section>
        {v.milestones.map((ms) => {
          const rows = open.filter((s) => s.milestone === ms.key);
          return rows.length > 0 && <section key={ms.key} className="panel" aria-labelledby={`as-${ms.key}`}>
            <h2 id={`as-${ms.key}`}><span className="mono faint">{ms.key}</span> {ms.title}</h2>
            <ul className="pieces">{rows.map((r) => <Row key={r.key} projectId={id} r={r} next={r.key === next?.key} />)}</ul></section>;
        })}
        {done.length > 0 && <details className="panel"><summary>Done ({done.length})</summary>
          <ul className="pieces">{done.map((r) => <Row key={r.key} projectId={id} r={r} next={false} />)}</ul></details>}
      </>}
      <Advisory />
    </AppShell>
  );
}
