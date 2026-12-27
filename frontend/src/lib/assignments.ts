/** Assignment and check-in helpers: plain-words labels and small decisions the screens make. */
import type { AssignmentRow, AssignmentView } from "../api/types";
import type { Tone } from "./status";

export const VERDICT: Record<string, { label: string; tone: Tone }> = {
  "": { label: "not checked", tone: "neutral" }, on_track: { label: "on track", tone: "green" },
  drifting: { label: "drifting", tone: "red" }, cant_tell: { label: "can’t tell", tone: "amber" },
};

/** What gets a step held back until everything before it is done. */
export const HELD_KIND = "makes the final work, spends money or can’t be undone";

export const POINT: Record<string, { label: string; tone: Tone }> = {
  matches: { label: "fits", tone: "green" }, outside: { label: "outside the assignment", tone: "red" },
  missing: { label: "missing", tone: "amber" }, unclear: { label: "unclear", tone: "amber" },
};

export const lines = (text: string) => text.split("\n").map((x) => x.trim()).filter(Boolean);

/** Upper bound for checking a report of this length. */
export const checkCost = (c: AssignmentView["check_cost"], chars: number) => c.base + (c.per_1000_chars * chars) / 1000;

export const waitingText = (xs: AssignmentRow["waiting_on"], max = 4) => {
  const names = xs.slice(0, max).map((x) => (x.kind === "gate" ? `checkpoint ${x.key}` : `${x.key} ${x.title}`));
  return names.join("; ") + (xs.length > max ? `; and ${xs.length - max} more` : "");
};

/** The one line that says what a step needs from the director next. */
export function stepNeeds(r: AssignmentRow): string {
  if (r.status === "done") return "Done";
  if (r.status === "skipped") return "Skipped when you passed the checkpoint after it";
  if (r.drifting) return r.last_verdict === "drifting" ? "The agent is drifting. Correct it, accept it or cut the step." : "On hold for drift until a new report checks out";
  if (r.last_verdict === "drifting") return "You accepted the change. Look at the work, then mark it done.";
  if (r.last_verdict === "cant_tell") return "The last report was too thin to judge";
  if (r.last_verdict === "on_track") return "On track. Look at the work, then mark it done.";
  if (r.assignment === "none") return r.owner === "tool" ? "Needs an assignment" : "Yours to do";
  if (r.assignment === "draft") return "Assignment not locked yet";
  if (r.held) return "Held until earlier steps are done";
  return r.check_ins ? "Report saved, not checked" : "Waiting for the agent’s report";
}
