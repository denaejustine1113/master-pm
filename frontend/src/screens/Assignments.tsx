import { Link, useParams } from "react-router-dom";
import { ShieldCheck } from "lucide-react";
import { useAssignments } from "../api/hooks";
import type { AssignmentRow } from "../api/types";
import { NextMovePanel } from "../components/NextMove";
import { AppShell } from "../components/Shell";
import { Chip, Empty, ErrorCallout, Loading, PageHead, StatusChip } from "../components/ui";
import { stepNeeds, VERDICT } from "../lib/assignments";
import { dayText } from "../lib/format";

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
      {r.due_on && r.status !== "done" && r.status !== "skipped" && <Chip tone={r.late ? "amber" : "neutral"}>{r.late ? "late, was due" : "due"} {dayText(r.due_on)}</Chip>}
      {r.drifting && r.last_verdict !== "drifting" && <Chip tone="red">on hold</Chip>}
      {r.last_verdict && r.status !== "done" && r.status !== "skipped" && <Chip tone={VERDICT[r.last_verdict].tone}>{VERDICT[r.last_verdict].label}</Chip>}
      <StatusChip domain="step" value={r.status} />
    </Link></li>
  );
}

export function Assignments() {
  const { id = "" } = useParams();
  const q = useAssignments(id);
  const v = q.data;
  const open = (v?.steps ?? []).filter((s) => s.status !== "done" && s.status !== "skipped");
  const done = (v?.steps ?? []).filter((s) => s.status === "done" || s.status === "skipped");
  const next = v?.next_move.step_key;
  return (
    <AppShell>
      <PageHead eyebrow="Assignments" title="Keep every agent on its step" sub="Give each outside AI one step of your locked plan, then check what it reports against it." />
      {q.isLoading ? <Loading /> : !v ? <ErrorCallout error={q.error} /> : v.plan !== "locked" ? (
        <Empty title={v.plan === "none" ? "You don’t have a plan yet" : "Your plan isn’t locked yet"}>
          <p>{v.plan === "none" ? "Make a plan first. Assignments come from its steps." : "Lock it when it says what you want. Assignments hold agents to a plan that can’t shift under them."}</p>
          <Link className="btn primary" to={`/p/${id}/plan`}>Open the plan</Link></Empty>
      ) : <>
        <NextMovePanel projectId={id} v={v} />
        {v.milestones.map((ms) => {
          const rows = open.filter((s) => s.milestone === ms.key);
          return rows.length > 0 && <section key={ms.key} className="panel" aria-labelledby={`as-${ms.key}`}>
            <h2 id={`as-${ms.key}`}><span className="mono faint">{ms.key}</span> {ms.title}</h2>
            <ul className="pieces">{rows.map((r) => <Row key={r.key} projectId={id} r={r} next={r.key === next} />)}</ul></section>;
        })}
        {done.length > 0 && <details className="panel"><summary>Done or skipped ({done.length})</summary>
          <ul className="pieces">{done.map((r) => <Row key={r.key} projectId={id} r={r} next={false} />)}</ul></details>}
      </>}
      <Advisory />
    </AppShell>
  );
}
