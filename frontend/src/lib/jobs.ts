/** Jobs helpers: plain-words labels and the small decisions the Jobs screen makes from a job card. */
import type { JobCard, JobItem } from "../api/types";

export const JOB_KINDS: Array<{ id: string; label: string; help: string }> = [
  { id: "doc_reconciliation", label: "Read documents", help: "Read each document on its own and report what you ask for. No agent sees two documents at once." },
  { id: "bulk_compilation", label: "Write or summarize in bulk", help: "Do the same writing task for every piece, such as a summary of each one." },
  { id: "competing_options", label: "Work through options", help: "Assess each option separately, so you can compare them side by side." },
  { id: "codebase_audit", label: "Review files", help: "Check each file against your instructions and list the problems." },
];
export const kindLabel = (kind: string) => JOB_KINDS.find((k) => k.id === kind)?.label ?? kind.replace(/_/g, " ");

export const isRunning = (c: JobCard) => c.job.status === "slice_running" || c.job.status === "full_running";
export const isOver = (c: JobCard) => ["completed", "cancelled", "failed"].includes(c.job.status);

/** Pasted text becomes one piece per block; blocks are separated by a blank line. */
export function splitPieces(text: string): Array<{ key: string; label: string; text: string }> {
  return text.split(/\n[ \t\r]*\n/).map((x) => x.trim()).filter(Boolean).map((t, i) => {
    const first = t.split("\n")[0];
    return { key: `P${String(i + 1).padStart(3, "0")}`, label: first.length > 60 ? `${first.slice(0, 59)}…` : first, text: t };
  });
}

export function progress(c: JobCard) {
  let total = 0, done = 0, failed = 0;
  for (const phase of Object.values(c.counts)) for (const [status, n] of Object.entries(phase)) {
    total += n;
    if (status === "succeeded") done += n;
    if (status === "failed") failed += n;
  }
  return { total, done, failed, left: total - done - failed };
}

/** Test-batch pieces the server will hold the full run for (same rule as approve_full on the server). */
export const problems = (c: JobCard, items: JobItem[]) =>
  items.filter((i) => i.phase === "slice" && (i.status !== "succeeded" || (c.job.critic && !i.critic?.passes)));

/** After a budget stop: false when this job's own (fixed) cap can't fit a typical remaining piece, so resuming would just stop again. */
export function resumeCanHelp(c: JobCard): boolean {
  const { left } = progress(c);
  if (!left) return false;
  return c.job.llm_cap - c.job.spent >= Number(c.estimate.remaining_upper_bound ?? 0) / left;
}
