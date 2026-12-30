/** Everything that is waiting for a typed YES: approval cards, jobs and the checkpoint that is ready. */
import { useGates, useInbox, useJobs } from "../api/hooks";
import type { Gate, JobCard } from "../api/types";

const JOB_WAITS = new Set(["proposed", "slice_review", "interrupted"]);
export const jobsWaiting = (jobs: JobCard[]) => jobs.filter((c) => JOB_WAITS.has(c.job.status));
export const gateWaiting = (gates: Gate[]) => {
  const next = gates.find((g) => g.status !== "PASSED");
  return next?.status === "READY" ? next : undefined;
};

export function useNeedsOk(id: string) {
  const inbox = useInbox(id);
  const jobs = useJobs(id);
  const gates = useGates(id);
  const cards = inbox.data?.cards ?? [];
  const waitingJobs = jobsWaiting(jobs.data ?? []);
  const gate = gateWaiting(gates.data ?? []);
  return {
    cards, jobs: waitingJobs, gate, loading: inbox.isLoading, error: inbox.error,
    count: cards.length + waitingJobs.length + (gate ? 1 : 0),
    cost: cards.filter((c) => c.action.side_effect === "paid").reduce((s, c) => s + c.cost.estimate, 0),
  };
}
