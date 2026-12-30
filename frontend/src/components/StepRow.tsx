import { Link } from "react-router-dom";
import { ShieldCheck } from "lucide-react";
import type { AssignmentRow } from "../api/types";
import { Chip, StatusChip } from "./ui";
import { stepNeeds, VERDICT } from "../lib/assignments";
import { dayText } from "../lib/format";

export function Advisory() {
  return <p className="row faint" style={{ fontSize: 14, flexWrap: "nowrap", alignItems: "flex-start" }}><ShieldCheck size={15} aria-hidden style={{ flex: "none", marginTop: 2 }} />
    <span>Co-PM never contacts your other AIs. You paste the instructions out and the report back in, and only you mark a step done.</span></p>;
}

export function StepRow({ projectId, r, next }: { projectId: string; r: AssignmentRow; next: boolean }) {
  return (
    <li className="piece"><Link className="piece-head step-link" title={`Step ${r.key}`} to={`/p/${projectId}/assignments/${r.key}`} aria-current={next ? "step" : undefined}>
      <span className="piece-name stack tight" style={{ gap: 2 }}><strong style={{ fontWeight: next ? 600 : 500 }}>{r.title}</strong>
        <span className="faint" style={{ fontSize: 14 }}>{stepNeeds(r)}</span></span>
      {next && <Chip tone="amber">do this next</Chip>}
      {r.platform && <Chip>{r.platform}</Chip>}
      {r.due_on && r.status !== "done" && r.status !== "skipped" && <Chip tone={r.late ? "amber" : "neutral"}>{r.late ? "late, was due" : "due"} {dayText(r.due_on)}</Chip>}
      {r.drifting && r.last_verdict !== "drifting" && <Chip tone="red">on hold</Chip>}
      {r.last_verdict && r.status !== "done" && r.status !== "skipped" && <Chip tone={VERDICT[r.last_verdict].tone}>{VERDICT[r.last_verdict].label}</Chip>}
      <StatusChip domain="step" value={r.status} />
    </Link></li>
  );
}
